"""Integrations: ServiceNow and monitoring-tool connections: its routes, registered on the console's blueprint by `create_blueprint`."""
from operator import attrgetter

from flask import abort, g, jsonify, render_template, request

from ...core import config, settings_file
from ...core import integrations
from ...core.integrations import secrets as integration_secrets
from ...core.integrations import servicenow as sn
from ...core.integrations import monitors
from ...core.cache import TtlCache


def register(blueprint, shared):
    (client_for, config_error, save_for_tenant, settings, tenant_integrations, url_prefix) = attrgetter(
        "client_for", "config_error", "save_for_tenant", "settings", "tenant_integrations", "url_prefix")(shared)

    oauth_pending = TtlCache("ServiceNow sign-ins in progress", 600, access_bound=False)  # 10 minutes to finish

    def redirect_uri():
        return f"{request.host_url.rstrip('/')}{url_prefix}/integrations/servicenow/callback"

    def integrations_payload():
        tenant, key, integ = tenant_integrations()
        legacy = config.legacy_integrations(settings)
        return {**integrations.status(integ), "redirect_uri": redirect_uri(),
                "tenant": {"id": tenant["id"], "name": tenant.get("name") or tenant["id"], "key": key,
                           "save_key": config.tenant_key(settings, tenant)},
                "legacy": ({"servicenow": [c["instance"] or c["name"] for c in legacy["servicenow"]],
                            "monitors": [m["name"] for m in legacy["monitors"]]} if legacy and key is None else None),
                "servicenow_settings": integ["servicenow"], "servicenow_tables": config.SERVICENOW_TABLES,
                "servicenow_table_groups": config.SERVICENOW_TABLE_GROUPS,
                "monitor_settings": [{k: v for k, v in m.items() if k != "tenant"} for m in integ["monitors"]],
                "monitor_types": [t for t in config.MONITOR_TYPES if t in integrations.SUPPORTED_MONITORS], "monitor_capabilities": monitors.capabilities()}

    @blueprint.get("/api/integrations")
    def integrations_view():
        return jsonify(integrations_payload())

    @blueprint.post("/api/integrations/servicenow")
    def integrations_servicenow():
        """Saves the whole list of this tenant's ServiceNow connections."""
        body = request.get_json(silent=True) or {}
        connections = body.get("connections")
        if not isinstance(connections, list) or not all(isinstance(c, dict) for c in connections):
            abort(400, "connections must be a list")
        connections = [{**c, "instance": sn.normalise_instance(c["instance"])} if c.get("instance") else c
                       for c in connections]
        return save_for_tenant(settings_file.apply_integrations, servicenow=connections) or jsonify(integrations_payload())

    @blueprint.post("/api/integrations/monitors")
    def integrations_monitors():
        body = request.get_json(silent=True) or {}
        monitors = body.get("monitors")
        if not isinstance(monitors, list):
            abort(400, "monitors must be a list")
        return save_for_tenant(settings_file.apply_integrations, monitors=monitors) or jsonify(integrations_payload())

    @blueprint.post("/api/integrations/move-legacy")
    def integrations_move_legacy():
        """Moves the old global integrations (and their monitor keys) into the current tenant."""
        tenant, key, _ = tenant_integrations()
        legacy = config.legacy_integrations(settings)
        if key is not None or not legacy:
            return config_error("Nothing to move: this tenant already has its own integrations, or there are no global ones.")
        try:
            integrations.move_monitor_secrets(legacy["monitors"], tenant["id"])
        except integration_secrets.SecretStoreError as error:
            return config_error(error)
        return save_for_tenant(settings_file.move_legacy_integrations, tenant=tenant) or jsonify(integrations_payload())

    @blueprint.post("/api/integrations/secret")
    def integrations_secret():
        """Stores or removes one secret in the OS keychain; it's never sent back to the page."""
        body = request.get_json(silent=True) or {}
        _, _, integ = tenant_integrations()
        try:
            target, scope, fields = integrations.secret_target(integ, str(body.get("target") or ""))
        except ValueError as error:
            return config_error(error)
        field = body.get("field")
        if field not in fields:
            abort(400, f"field must be one of {sorted(fields)}")
        g.audit_detail = {"target": str(body.get("target") or ""), "field": field, "removed": bool(body.get("remove"))}
        try:
            if body.get("remove"):
                integration_secrets.delete(target, scope, field)
            else:
                value = str(body.get("value") or "").strip()
                if not value:
                    return config_error("Type the value first.")
                integration_secrets.put(target, scope, field, value)
        except integration_secrets.SecretStoreError as error:
            return config_error(error)
        if target == sn.TARGET:
            sn.ServiceNowClient(integrations.find_servicenow(integ, str(body["target"]).split(":", 1)[1])).forget_token()
        return jsonify(integrations_payload())

    @blueprint.post("/api/integrations/test")
    def integrations_test():
        body = request.get_json(silent=True) or {}
        _, _, integ = tenant_integrations()
        return jsonify(integrations.test(integ, str(body.get("target") or ""), body.get("values") or None,
                                         body.get("secrets") or None))

    @blueprint.post("/api/integrations/servicenow/sign-in")
    def servicenow_sign_in():
        tenant, _, integ = tenant_integrations()
        cfg = integrations.find_servicenow(integ, str((request.get_json(silent=True) or {}).get("name") or ""))
        if not cfg:
            return config_error("Save the connection first.")
        if cfg["auth"] != "oauth_browser" or not cfg["instance"] or not cfg["client_id"]:
            return config_error("Choose OAuth (your own login), set the instance URL and client ID, and save first.")
        url, state, verifier = sn.start_browser_sign_in(cfg, redirect_uri())
        oauth_pending.clear()  # one sign-in at a time
        oauth_pending.put(state, {"verifier": verifier, "tenant": tenant["id"], "connection": cfg["name"]})
        return jsonify(url=url)

    @blueprint.get("/integrations/servicenow/callback")
    def servicenow_callback():
        state, code = request.args.get("state", ""), request.args.get("code", "")
        pending = oauth_pending.pop(state, None)
        if request.args.get("error"):
            message = f"ServiceNow said: {request.args.get('error_description') or request.args.get('error')}"
        elif not pending:
            message = "This sign-in link expired or wasn't started here. Start it again from Settings."
        else:
            try:
                _, _, integ = tenant_integrations(client_for(pending["tenant"]))  # the tenant the sign-in started in
                cfg = integrations.find_servicenow(integ, pending["connection"])
                if not cfg:
                    raise sn.ServiceNowError(f"The {pending['connection']} connection was removed or renamed; start again.")
                sn.finish_browser_sign_in(cfg, code, redirect_uri(), pending["verifier"])
                return render_template("signed_in.html", ok=True, message=f"Signed in to {cfg['name']}.")
            except (sn.ServiceNowError, integration_secrets.SecretStoreError) as error:
                message = str(error)
        return render_template("signed_in.html", ok=False, message=message), 400
