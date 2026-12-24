"""The scope: search, subscriptions, groups and saved scopes: its routes, registered on the console's blueprint by `create_blueprint`."""
from operator import attrgetter

from flask import abort, jsonify, request

from ...core import config, inventory, search, settings_file, triage
from ...core.arm import ArmError
from ...core.health import service_health_events


def register(blueprint, shared):
    (alert_runner, client, config_error, save_for_tenant, scope_args, scope_payload, settings, tenant_of) = attrgetter(
        "alert_runner", "client", "config_error", "save_for_tenant", "scope_args", "scope_payload", "settings",
        "tenant_of")(shared)

    @blueprint.get("/api/search")
    def find():
        arm_client = client()
        subscriptions, groups = scope_args(request.args)
        return jsonify(search.search(arm_client, request.args.get("q", ""), subscriptions=subscriptions or None,
                                     groups=groups, only_scope=request.args.get("only_scope") == "1"))

    @blueprint.get("/api/subscriptions")
    def subscriptions():
        return jsonify(inventory.list_subscriptions(client()))

    @blueprint.get("/api/resource-groups")
    def resource_groups():
        return jsonify(inventory.list_resource_groups(client(), request.args.getlist("subscription")))

    @blueprint.get("/api/resources")
    def resources():
        groups = []
        for value in request.args.getlist("group"):
            subscription_id, _, name = value.partition("/")
            if subscription_id and name:
                groups.append((subscription_id, name))
        return jsonify(inventory.list_resources(client(), groups))

    @blueprint.get("/api/service-health")
    def service_health():
        """The strip under the scope bar: active Azure service issues and maintenance in the scope's subscriptions."""
        subscriptions, _ = scope_args(request.args)
        try:
            return jsonify(events=service_health_events(client(), subscriptions))
        except ArmError as error:
            return jsonify(events=[], error=str(error).splitlines()[0])

    @blueprint.get("/api/scope-size")
    def scope_size():
        subscriptions, groups = scope_args(request.args)
        limits = settings["triage"]
        try:
            size = inventory.scope_size(client(), subscriptions, groups, limits["big_scope_subscriptions"],
                                        limits["big_scope_resources"])
            return jsonify({**size, "per_card": triage.MAX_ITEMS})
        except ArmError as error:  # only a notice: a failed count shows nothing
            return jsonify(big=False, error=str(error).splitlines()[0])

    @blueprint.get("/api/resources/find")
    def resources_find():
        """Browse's filter: resources in scope by name or type, across every group in it."""
        subscriptions, groups = scope_args(request.args)
        return jsonify(inventory.find_resources(client(), request.args.get("q", ""), subscriptions, groups))

    @blueprint.post("/api/saved-scopes")
    def saved_scopes_save():
        """Replaces the current tenant's saved scopes (the page sends the whole list)."""
        body = request.get_json(silent=True) or {}
        scopes = body.get("scopes")
        if not isinstance(scopes, list):
            abort(400, "scopes must be a list")
        tenant, _ = tenant_of(client())
        stored = [s for s in scopes if not (isinstance(s, dict) and s.get("legacy"))]  # those live in the old keys until Move
        failed = save_for_tenant(settings_file.apply_saved_scopes, stored, tenant=tenant)
        if failed:
            return failed
        alert_runner.wake()  # a rule on an updated scope closes its alerts and reads the new scope now
        return jsonify(scope_payload(tenant))

    @blueprint.post("/api/open-with")
    def open_with_save():
        """What this tenant's page opens with: none, all or a saved scope's name."""
        value = str((request.get_json(silent=True) or {}).get("open_with") or "").strip()
        tenant, _ = tenant_of(client())
        if value not in config.OPEN_WITH and config.find_scope(settings, tenant, value) is None:
            return config_error(f"No saved scope is called '{value}'.")
        return save_for_tenant(settings_file.apply_open_with, value, tenant=tenant) or jsonify(scope_payload(tenant))

    @blueprint.post("/api/saved-scopes/move-legacy")
    def saved_scopes_move_legacy():
        """Turns this tenant's old favourites, default tag filters and triage.scope into saved scopes and Open with."""
        tenant, _ = tenant_of(client())
        legacy = config.legacy_scope(settings, tenant)
        if not legacy:
            return config_error("Nothing to move: this tenant has no favourites or default filters left.")
        return save_for_tenant(settings_file.move_legacy_scope, legacy, tenant=tenant) or jsonify(scope_payload(tenant))
