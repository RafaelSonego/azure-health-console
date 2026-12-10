"""Security: exposure, the network and the access audit: its routes, registered on the console's blueprint by `create_blueprint`."""
import logging
from operator import attrgetter

from flask import abort, jsonify, request

from ...core import jobs, network, security
from ...core import access_audit, audit_store
from ...core.cache import TtlCache
from ...core.arm import rg_clause
from ..audit_export import audit_doc, audit_kept
from ..shared import SECRET_CACHE_SECONDS

logger = logging.getLogger("healthconsole.web")


def register(blueprint, shared):
    (_job, _resource_id, audit_path, client, export_table, owner, required_scope,
     reusable_job, reused_jobs, settings, start_job) = attrgetter(
        "_job", "_resource_id", "audit_path", "client", "export_table", "owner",
        "required_scope", "reusable_job", "reused_jobs", "settings", "start_job")(shared)

    saved_jobs = TtlCache("saved audit jobs", SECRET_CACHE_SECONDS)  # job ID -> when its saved result was read

    @blueprint.get("/api/network")
    def network_overview():
        subscriptions, groups = required_scope()
        options = settings["network"]
        return jsonify(network.overview(client(), subscriptions, groups, options["subnet_warning_percent"],
                                        options["subnet_critical_percent"]))

    def vnet_detail():
        resource_id = _resource_id()
        if "/microsoft.network/virtualnetworks/" not in resource_id.lower():
            abort(400, "id must be a virtual network")
        options = settings["network"]
        return network.vnet_detail(client(), resource_id, options["subnet_warning_percent"],
                                   options["subnet_critical_percent"])

    @blueprint.get("/api/security")
    def security_posture():
        subscriptions, groups = required_scope()
        return jsonify(security.posture(client(), subscriptions, rg_clause(groups), risky_ports=settings["security"]["risky_ports"]))

    @blueprint.get("/api/network/vnet")
    def network_vnet():
        return jsonify(vnet_detail())

    @blueprint.get("/api/network/vnet/export")
    def network_vnet_export():
        v = vnet_detail()
        return export_table({
            "title": f"VNet {v['name']}",
            "subtitle": f"{v['resource_group']} - {v['location']} - address space {', '.join(s['cidr'] for s in v['spaces'])}. "
                        f"IP usage from {v['usage_source']}; Azure reserves 5 addresses in every IPv4 subnet.",
            "sections": [
                {"heading": "Subnets", "status_column": 0, "widths": [7, 14, 14, 7, 7, 7, 12, 12, 20],
                 "columns": ["Status", "Subnet", "CIDR", "Usable", "In use", "% used", "NSG", "Route table",
                             "Delegations"],
                 "rows": [[s["status"], s["name"], ", ".join(s["cidrs"]), s["usable"], s["used"], s["percent"], s["nsg"],
                           s["route_table"], s["delegations"]] for s in v["subnets"]]},
                {"heading": "Address spaces", "columns": ["Address space", "Total IPs", "Allocated", "Free", "% allocated"],
                 "rows": [[s["cidr"], s["total"], s["allocated"], s["free"], s["percent"]] for s in v["spaces"]]},
                {"heading": "Free ranges", "columns": ["Address space", "Free CIDR"],
                 "rows": [[s["cidr"], f] for s in v["spaces"] for f in s["free_ranges"]]},
                {"heading": "Sizes that still fit", "columns": ["Address space", "Size", "First free", "How many",
                                                                "Usable IPs each"],
                 "rows": [[r["address_space"], r["prefix"], r["next_cidr"], r["count"], r["usable_ips"]]
                          for r in v["sizes"]]},
            ] + ([{"heading": "Outside every address space", "columns": ["Subnet prefix"],
                   "rows": [[o] for o in v["outside"]]}] if v["outside"] else []),
        })

    @blueprint.post("/api/security/access-audit")
    def access_audit_start():
        """People who can do more than read without PIM in the scope, as a job (reused 10 min). The scope's saved
        result (`audit.keep_days`) answers first, as a finished job, without asking about many subscriptions."""
        body = request.get_json(silent=True) or {}
        subscriptions, groups = required_scope(body, " in the Scope bar: role assignments are read per subscription")
        arm_client = client()
        provider = getattr(arm_client, "token_provider", None)
        if provider is None:
            abort(400, "This session has no Azure CLI sign-in to read Microsoft Graph with.")
        ignore = list(settings["audit"]["ignore_actions"])
        keep_days = settings["audit"]["keep_days"]
        key = ("access audit", owner(arm_client), tuple(sorted(subscriptions)), tuple(sorted(groups or ())), tuple(ignore))
        reused = None if body.get("again") else reusable_job(key, arm_client)
        if reused:
            return jsonify(job_id=reused, cached=True, saved_at=saved_jobs.get(reused))
        path, saved_key = audit_path(arm_client), audit_store.scope_key(subscriptions, groups, ignore)
        saved = None if body.get("again") else audit_store.get(path, saved_key, keep_days)
        if saved:
            job_id = start_job(arm_client, lambda bound, progress, publish: saved["result"], kind="access-audit", replace=True)
            reused_jobs.put(key, job_id)
            saved_jobs.put(job_id, saved["at"])
            return jsonify(job_id=job_id, saved_at=saved["at"])
        if len(subscriptions) > access_audit.MAX_SUBSCRIPTIONS and not body.get("force"):
            return jsonify(too_many=len(subscriptions), limit=access_audit.MAX_SUBSCRIPTIONS)

        def work(bound, progress, publish):
            result = access_audit.audit(bound, provider, subscriptions, groups, ignore, progress)
            try:
                audit_store.put(path, saved_key, result, keep_days)
            except OSError as error:
                logger.warning("Access audit not saved to %s: %s", path, error)
            return result

        job_id = start_job(arm_client, work, kind="access-audit", replace=True)
        reused_jobs.put(key, job_id)
        return jsonify(job_id=job_id)

    @blueprint.route("/api/security/access-audit/<job_id>/export", methods=["GET", "POST"])
    def access_audit_export(job_id):
        """The audit as a file; a POST's `keep` (audit_kept) limits it to what the page's filters show."""
        job = _job(job_id)
        if job["status"] != jobs.DONE:
            abort(409, "The audit isn't finished yet.")
        body = request.get_json(silent=True) or {}
        result, keep, view = job["result"], body.get("keep"), body.get("view") or request.args.get("view")
        s = result["summary"]
        subtitle = (f"{s['people']} people can do more than read without PIM ({s['assignments']} role assignments, "
                    f"{s['subscriptions']} subscription(s)); {s.get('apps', 0)} apps and managed identities can too. "
                    "Read-only, with your own access.")
        people = audit_kept(result["people"], keep if view != "apps" else None)
        apps = audit_kept(result.get("apps") or [], keep if view == "apps" else None)
        return export_table(audit_doc(people, apps, result.get("orphaned") or [], result["notes"], subtitle, view,
                                      keep is not None))
