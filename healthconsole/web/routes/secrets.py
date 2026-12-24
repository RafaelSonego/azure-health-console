"""Secrets & certificates and app registrations: its routes, registered on the console's blueprint by `create_blueprint`."""
from operator import attrgetter

from flask import abort, jsonify, request

from ...core import checks, inventory, jobs
from ...core import access_audit, app_identities, app_roles, keyvault_store
from ...core.explore import keyvault
from ..audit_export import audit_doc, audit_kept


def register(blueprint, shared):
    (_job, app_roles_path, client, export_table, owner, required_scope,
     reusable_job, reused_jobs, runner, scope_args, settings, start_job, stored_app_roles, sub_names,
     vaults_path) = attrgetter(
        "_job", "app_roles_path", "client", "export_table", "owner",
        "required_scope", "reusable_job", "reused_jobs", "runner", "scope_args", "settings", "start_job",
        "stored_app_roles", "sub_names", "vaults_path")(shared)

    def app_roles_job(arm_client, provider, force=False):
        """The read as a job, reused while it runs, so pages show its progress and can wait for it."""
        key = ("app roles", owner(arm_client))
        running = reused_jobs.get(key)
        job = running and runner.get(running, owner(arm_client))
        if job and job["status"] == jobs.RUNNING:
            return running

        def work(bound, progress, publish):
            snapshot = stored_app_roles(bound, provider, progress, force)
            return {"at": snapshot["at"]}
        job_id = start_job(arm_client, work, kind="app-roles")
        reused_jobs.put(key, job_id)
        return job_id

    @blueprint.post("/api/app-roles/apps")
    def app_roles_apps():
        """Access audit → Apps & identities → whole tenant. The kept list straight away (a stale one too, while a
        newer one is read: `job_id`); none kept yet: just `job_id`, and the page asks again when it finishes."""
        body = request.get_json(silent=True) or {}
        arm_client = client()
        provider = getattr(arm_client, "token_provider", None)
        if provider is None:
            abort(400, "This session has no Azure CLI sign-in to read Microsoft Graph with.")
        snapshot, ignore = app_roles.load(app_roles_path(arm_client)), list(settings["audit"]["ignore_actions"])
        stale = body.get("refresh") or app_roles.is_stale(snapshot, settings["app_roles"]["refresh_hours"], ignore)
        out = {"job_id": app_roles_job(arm_client, provider, force=bool(body.get("refresh"))) if stale else None,
               "refresh_hours": settings["app_roles"]["refresh_hours"]}
        if snapshot:
            out.update(at=snapshot["at"], subscriptions=snapshot["subscriptions"], refused=len(snapshot["refused"]),
                       deleted=snapshot["deleted"], labels=access_audit.LEVEL_LABELS,
                       apps=app_roles.apps(snapshot, app_identities.tenant_of(provider), inventory.scope_names(arm_client)))
        return jsonify(out)

    @blueprint.post("/api/secrets")
    def secrets_scan():
        """The Secrets tab: one vault scan per identity and scope, reused for 10 minutes. Vault lists come from the
        kept ones (keyvault_store) while fresh; `rescan` reads every vault again."""
        body = request.get_json(silent=True) or {}
        subscriptions, groups = required_scope(body)
        arm_client = client()
        key = (owner(arm_client), tuple(sorted(subscriptions)), tuple(sorted(groups)) if groups is not None else None)
        reused = None if body.get("rescan") else reusable_job(("secrets",) + key, arm_client)
        if reused:
            return jsonify(job_id=reused, cached=True)
        vaults = checks.count_vaults(arm_client, subscriptions, groups)
        limit = settings["triage"]["secret_scan_max_vaults"]
        if vaults > limit and not body.get("force"):
            return jsonify(too_many=vaults, limit=limit)
        health = settings["health"]

        provider = getattr(arm_client, "token_provider", None)

        store = keyvault_store.VaultStore(vaults_path(arm_client), settings["secrets"]["refresh_hours"])
        force = bool(body.get("rescan"))

        def work(bound, progress, publish):
            result = checks.keyvault_scan(bound, subscriptions, health["expiry_warning_days"], groups, progress,
                                          health["expiry_critical_days"], store=store, force=force, publish=publish)
            result["errors"] = checks.summarise_errors(result["errors"])
            if provider is not None:
                rows, errors = app_identities.app_registration_expiry(
                    bound, provider, subscriptions, health["expiry_warning_days"], health["expiry_critical_days"], groups, progress)
                checks.add_rows(result, rows, errors)
                result["app_registrations"] = len({r["app_id"] for r in rows})
            return result

        job_id = start_job(arm_client, work, kind="secrets", replace=True)  # a new scope replaces the old scan
        reused_jobs.put(("secrets",) + key, job_id)
        return jsonify(job_id=job_id, vaults=vaults)

    @blueprint.post("/api/secrets/tenant-apps")
    def secrets_tenant_apps():
        """Secrets → App registrations → all in the tenant: one Graph read (kept 10 minutes), each app tagged with
        its roles anywhere in the tenant (the kept app roles). Shaped like the scan, so its export works the same."""
        body = request.get_json(silent=True) or {}
        subscriptions, groups = scope_args(body)
        arm_client = client()
        provider = getattr(arm_client, "token_provider", None)
        if provider is None:
            abort(400, "This session has no Azure CLI sign-in to read Microsoft Graph with.")
        key = (owner(arm_client), tuple(sorted(subscriptions)), tuple(sorted(groups)) if groups is not None else None)
        reused = None if body.get("rescan") else reusable_job(("tenant apps",) + key, arm_client)
        if reused:
            return jsonify(job_id=reused, cached=True)
        health = settings["health"]

        def work(bound, progress, publish):
            roles = stored_app_roles(bound, provider, progress)
            rows, errors = app_identities.tenant_app_expiry(provider, health["expiry_warning_days"], health["expiry_critical_days"],
                                                            app_roles.held_by_app(roles), progress)
            result = {"vaults": 0, "rows": [], "counts": {}, "errors": [], "warn_days": health["expiry_warning_days"],
                      "critical_days": health["expiry_critical_days"], "tenant": True, "roles_at": roles["at"], "labels": access_audit.LEVEL_LABELS,
                      "app_registrations": len({r["app_id"] for r in rows})}
            return checks.add_rows(result, rows, errors)

        job_id = start_job(arm_client, work, kind="tenant-apps", replace=True)
        reused_jobs.put(("tenant apps",) + key, job_id)
        return jsonify(job_id=job_id)

    @blueprint.route("/api/secrets/<job_id>/export", methods=["GET", "POST"])
    def secrets_export(job_id):
        """The scan as a file; a POST's `keep` (places in the result's rows) is exactly what the page lists, in its order."""
        job = _job(job_id)
        if job["status"] != jobs.DONE:
            abort(409, "The scan isn't finished yet.")
        result, names, body = job["result"], sub_names(client()), request.get_json(silent=True) or {}
        keep = body.get("keep")
        apps = (body.get("view") or request.args.get("view")) == "apps"  # the page's Key Vaults | App registrations switch
        if keep is not None:
            every = result["rows"]
            rows = [every[i] for i in keep if isinstance(i, int) and 0 <= i < len(every)
                    and (every[i]["source"] in app_identities.APP_SOURCES) == apps]
            heading = f"{len(rows)} item(s) the page listed"
        else:
            wanted = set(request.args.getlist("status")) or {"critical", "warning"}
            include_old = request.args.get("include_old") == "1"
            which = request.args.get("which") if apps else ""  # App registrations' Show pick: role, owned or all (tenant job)
            which = which if which in ("role", "owned") else ""
            rows = [r for r in result["rows"] if r["status"] in wanted and (r["source"] in app_identities.APP_SOURCES) == apps
                    and (not which or r.get("owned" if which == "owned" else "role_in_scope", True))
                    and (include_old or r["days_left"] is None or r["days_left"] >= -keyvault.LONG_EXPIRED_DAYS)]
            rows.sort(key=checks.urgency)
            heading = f"{len(rows)} item(s): {', '.join(sorted(wanted))}"
        sections = [{
            "heading": heading,
            "columns": ["Status", "Subscription", "Resource group", "App" if apps else "Vault", "Type", "Name",
                        "Expires", "When", "Note"] + (["Owners", "Yours"] if apps else []),
            "widths": [7, 11, 9, 13, 8, 14, 8, 6, 11, 9, 4] if apps else [7, 14, 14, 13, 8, 16, 8, 6, 14], "status_column": 0,
            # Same words and colours as the tab: expired red, critical (not yet expired) orange.
            "tones": {"expired": "critical", "critical": "soon"},
            "icons": {"expired": "🔴", "critical": "🟠", "warning": "🟡", "no expiry": "⚪"},
            "rows": [[secret_label(r), names.get(r["subscription_id"], r["subscription_id"]), r["resource_group"],
                      r["vault"],
                      r["kind"], r["name"], r["expires"], keyvault.days_text(r["days_left"]), r["note"]]
                     + ([r.get("owners") or "", "yes" if r.get("owned") else ""] if apps else [])
                     for r in rows]}]
        if result["errors"]:
            sections.append({"heading": "Not readable", "columns": ["Reason"], "rows": [[e] for e in result["errors"]]})
        return export_table({
            "title": "App registration secrets and certificates expiry" if apps else "Secrets and certificates expiry",
            "subtitle": ((f"Every app registration in the tenant: {result.get('app_registrations', 0)} with a secret or "
                          "certificate." if result.get("tenant") else
                          f"{result.get('app_registrations', 0)} app registration(s): their app holds a role in scope, "
                          "or you own them."
                          if apps else f"{result['vaults']} Key Vault(s) and App Service certificates in scope.")
                         + f" Red: expired; orange: within {result['critical_days']} days; yellow: within "
                         f"{result['warn_days']} days. Names and dates only; values are never read."),
            "sections": sections,
        })

    def secret_label(row):
        if row["status"] == "critical":
            return "expired" if row["days_left"] is not None and row["days_left"] < 0 else "critical"
        return "no expiry" if row["status"] == "info" else row["status"]

    @blueprint.post("/api/app-roles/export")
    def app_roles_export():
        """Access audit → Apps & identities → whole tenant, as a file: the kept list, limited by `keep` like the audit's."""
        body = request.get_json(silent=True) or {}
        arm_client = client()
        provider = getattr(arm_client, "token_provider", None)
        snapshot = app_roles.load(app_roles_path(arm_client))
        if provider is None or not snapshot:
            abort(409, "The whole-tenant list isn't read yet.")
        apps = app_roles.apps(snapshot, app_identities.tenant_of(provider), inventory.scope_names(arm_client))
        apps = audit_kept(apps, body.get("keep"))
        notes = [f"{snapshot['deleted']} app(s) or identities with a role no longer exist in Microsoft Graph (deleted); left out."] \
            if snapshot.get("deleted") else []
        subtitle = (f"Apps and managed identities with an Azure role across the whole tenant ({snapshot['subscriptions']} "
                    f"subscription(s)), read {snapshot['at'][:16].replace('T', ' ')} UTC. Read-only, with your own access.")
        return export_table(audit_doc([], apps, [], notes, subtitle, "apps", body.get("keep") is not None))
