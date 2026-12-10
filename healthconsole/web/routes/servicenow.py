"""ServiceNow data: its routes, registered on the console's blueprint by `create_blueprint`."""
from operator import attrgetter

from flask import jsonify, request

from ...core import integrations
from ...core.integrations import servicenow as sn
from ...core.integrations import matching, sn_data


def register(blueprint, shared):
    (_resource_id, chosen_connection, client, required_scope, servicenow_unavailable) = attrgetter(
        "_resource_id", "chosen_connection", "client", "required_scope", "servicenow_unavailable")(shared)

    @blueprint.get("/api/servicenow")
    def servicenow_view():
        cfg, blocked = chosen_connection(integrations.find_servicenow, "ServiceNow")
        blocked = blocked or servicenow_unavailable(cfg)
        if blocked:
            return jsonify(blocked)
        subscriptions, groups = required_scope()
        refresh = request.args.get("refresh") == "1"
        try:
            resources = matching.inventory(client(), subscriptions, groups, refresh)
            data = sn_data.collect(cfg, resources, refresh)
        except sn.ServiceNowError as error:
            return jsonify(integrations.failed(error))
        return jsonify(available=True, name=cfg["name"], tables=cfg["tables"], **data)

    @blueprint.get("/api/servicenow/resource")
    def servicenow_resource():
        cfg, blocked = chosen_connection(integrations.find_servicenow, "ServiceNow")
        blocked = blocked or servicenow_unavailable(cfg)
        if blocked:
            return jsonify(blocked)
        resource_id = _resource_id()
        subscription = resource_id.split("/")[2].lower()
        try:
            resources = matching.inventory(client(), [subscription])
            data = sn_data.collect(cfg, resources)
        except sn.ServiceNowError as error:
            return jsonify(integrations.failed(error))
        notes = {k: v for k, v in data["notes"].items() if "isn't available" not in v and "isn't selected" not in v}
        return jsonify(available=True, name=cfg["name"], instance=data["instance"], fetched_at=data["fetched_at"], notes=notes,
                       **sn_data.for_resource(data, resource_id))

    shared.servicenow_resource = servicenow_resource  # /api/explore/<view> answers with it
