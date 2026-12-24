"""Access: your roles, PIM and another user's access: its routes, registered on the console's blueprint by `create_blueprint`."""
import io
import json
from operator import attrgetter

from flask import abort, g, jsonify, request, send_file

from ...core import graph, pim, user_access
from ...core import app_identities, requirements
from ...core.arm import ArmError
from ...core.explore import identity_roles


def register(blueprint, shared):
    (client, owner, required_scope, reusable_job, reused_jobs, scope_args, start_job, stored_app_roles) = attrgetter(
        "client", "owner", "required_scope", "reusable_job", "reused_jobs", "scope_args", "start_job",
        "stored_app_roles")(shared)

    def my_roles():
        """Your PIM roles, with the roles you already hold so they aren't offered as eligible; `refresh=1` rereads."""
        session = client()
        refresh = request.args.get("refresh") == "1"
        return pim.roles(session, refresh=refresh,
                         standing=user_access.standing(session, getattr(session, "token_provider", None), refresh=refresh))

    @blueprint.get("/api/pim/hints")
    def pim_hints():
        """Eligible PIM roles that would cover `id`, for a "no access" message. Read-only; never activates."""
        target = request.args.get("id", "")
        if not target.startswith("/"):
            abort(400, "id must be an Azure resource or scope ID")
        found = my_roles()
        return jsonify(pim.hints(found, target, request.args.get("required", "")))

    @blueprint.get("/api/pim")
    def pim_list():
        """Eligible and active PIM roles; `subscription`/`group` (the scope in use) mark what each one covers."""
        found = my_roles()
        subscriptions, groups = scope_args(request.args)
        group_ids = [f"/subscriptions/{g.split('/', 1)[0]}/resourcegroups/{g.split('/', 1)[1]}" for g in groups] if groups is not None else None
        return jsonify(pim.listing(found, request.args.get("q", ""), subscriptions, group_ids,
                                   request.args.get("scope_only") == "1"))

    @blueprint.get("/api/access/groups")
    def access_groups():
        """The groups you're in now (activated PIM groups included), from Microsoft Graph; read-only."""
        provider = getattr(client(), "token_provider", None)
        if provider is None:
            return jsonify(groups=[], error="This session has no Azure CLI sign-in to read Microsoft Graph with.")
        try:
            return jsonify(groups=graph.my_groups(provider, refresh=request.args.get("refresh") == "1"))
        except ArmError as error:
            return jsonify(groups=[], error=str(error).splitlines()[0])

    @blueprint.get("/api/access/users")
    def access_users():
        """Users, apps and managed identities with a word starting with each word of `q` (2+ characters): 10 of each,
        and how many match in all."""
        provider = getattr(client(), "token_provider", None)
        if provider is None:
            return jsonify(users=[], error="This session has no Azure CLI sign-in to read Microsoft Graph with.")
        text, tenant, out = request.args.get("q", ""), app_identities.tenant_of(provider), {}
        try:
            out["users"], out["users_total"] = graph.search_users(provider, text, with_total=True)
        except ArmError as error:
            out.update(users=[], error=str(error).splitlines()[0])
        try:  # apps and managed identities too: their roles are checked the same way
            sps, out["apps_total"] = graph.search_service_principals(provider, text, with_total=True)
            out["apps"] = [app_identities.describe(sp, tenant) for sp in sps]
        except ArmError as error:
            out.update(apps=[], apps_error=str(error).splitlines()[0])
        return jsonify(out)

    @blueprint.get("/api/access/here")
    def access_here():
        """Your roles that apply to one resource, resource group or subscription, and what you could activate there."""
        target = request.args.get("id", "")
        if not target.lower().startswith("/subscriptions/"):
            abort(400, "id must be a subscription, resource group or resource ID")
        arm_client = client()
        return jsonify(user_access.my_access(arm_client, getattr(arm_client, "token_provider", None), target))

    @blueprint.post("/api/access/user")
    def access_user():
        """Another user's groups, active and eligible roles in the scope's subscriptions, as a job (reused 5 min)."""
        body = request.get_json(silent=True) or {}
        user = body.get("user") or {}
        if not isinstance(user, dict) or not graph.GUID.match(str(user.get("id", ""))):
            abort(400, "Pick a user from the search first.")
        subscriptions, _groups = required_scope(body, " in the Scope bar: roles are read for the subscriptions in scope")
        arm_client = client()
        provider = getattr(arm_client, "token_provider", None)
        if provider is None:
            abort(400, "This session has no Azure CLI sign-in to read Microsoft Graph with.")
        if len(subscriptions) > user_access.MAX_SUBSCRIPTIONS and not body.get("force"):
            return jsonify(too_many=len(subscriptions), limit=user_access.MAX_SUBSCRIPTIONS)
        person = {k: str(user.get(k) or "") for k in ("id", "name", "upn", "mail")}
        g.audit_detail = {"looked_up": person["upn"] or person["name"], "looked_up_id": person["id"],
                          "subscriptions": len(subscriptions)}
        key = (owner(arm_client), person["id"].lower(), tuple(sorted(subscriptions)))
        reused = None if body.get("again") else reusable_job(("user access",) + key, arm_client)
        if reused:
            return jsonify(job_id=reused, cached=True)

        def work(bound, progress, publish):
            return user_access.check(bound, provider, person, subscriptions, progress, publish)

        job_id = start_job(arm_client, work, kind="user-access", replace=True)
        reused_jobs.put(("user access",) + key, job_id)
        return jsonify(job_id=job_id)

    def picked_app(app):
        """(client, token provider, service principal) for {id} or {app_id}: Secrets' rows know only the app ID."""
        object_id, app_id = str(app.get("id") or ""), str(app.get("app_id") or "")
        if not graph.GUID.match(object_id) and not graph.GUID.match(app_id):
            abort(400, "Pick an app from the search first.")
        arm_client = client()
        provider = getattr(arm_client, "token_provider", None)
        if provider is None:
            abort(400, "This session has no Azure CLI sign-in to read Microsoft Graph with.")
        if graph.GUID.match(object_id):
            sp = graph.service_principals(provider, {object_id}).get(object_id.lower())
        else:
            sp = next((x for x in graph.search_service_principals(provider, app_id) if x["app_id"] == app_id.lower()), None)
        if not sp:
            abort(404, "Microsoft Graph doesn't have that app (deleted, or hidden from your sign-in).")
        return arm_client, provider, sp

    @blueprint.post("/api/access/app/permissions")
    def access_app_permissions():
        """What an app or managed identity may do through Microsoft Graph and other APIs, outside Azure roles."""
        body = request.get_json(silent=True) or {}
        _, provider, sp = picked_app(body.get("app") if isinstance(body.get("app"), dict) else {})
        g.audit_detail = {"looked_up": sp["name"], "looked_up_id": sp["id"]}
        permissions, notes = identity_roles.api_permissions(provider, [{"name": sp["name"], "principal": sp["id"]}])
        return jsonify(name=sp["name"], permissions=permissions, notes=notes)

    @blueprint.post("/api/access/app")
    def access_app():
        """An app's or managed identity's groups and every Azure role it holds in the tenant (the kept app roles)."""
        body = request.get_json(silent=True) or {}
        arm_client, provider, sp = picked_app(body.get("app") if isinstance(body.get("app"), dict) else {})
        g.audit_detail = {"looked_up": sp["name"], "looked_up_id": sp["id"]}
        key = (owner(arm_client), sp["id"])
        reused = None if body.get("again") else reusable_job(("app access",) + key, arm_client)
        if reused:
            return jsonify(job_id=reused, cached=True)

        def work(bound, progress, publish):
            return app_identities.app_access(bound, provider, sp, stored_app_roles(bound, provider, progress, bool(body.get("again"))))

        job_id = start_job(arm_client, work, kind="user-access", replace=True)
        reused_jobs.put(("app access",) + key, job_id)
        return jsonify(job_id=job_id)

    @blueprint.get("/api/access/needs")
    def access_needs():
        """What each feature needs, and whether your roles give it in the scope (standing, or eligible through PIM)."""
        subscriptions, _groups = scope_args(request.args)
        arm_client = client()
        return jsonify(requirements.check(arm_client, getattr(arm_client, "token_provider", None), subscriptions))

    @blueprint.get("/api/access/custom-role")
    def access_custom_role():
        """A custom role definition with everything the console reads, to edit (AssignableScopes) and create yourself."""
        body = json.dumps(requirements.CUSTOM_ROLE, indent=2) + "\n"
        return send_file(io.BytesIO(body.encode()), as_attachment=True, download_name="azure-health-console-reader.json",
                         mimetype="application/json")
