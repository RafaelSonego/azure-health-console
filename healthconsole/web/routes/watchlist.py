"""The watchlist: its routes, registered on the console's blueprint by `create_blueprint`."""
from operator import attrgetter

from flask import abort, jsonify, request

from ...core.discovery import DiscoveryOptions
from ...core.health import HealthOptions


def register(blueprint, shared):
    (client, live, settings, start_job, watchlist_check) = attrgetter(
        "client", "live", "settings", "start_job", "watchlist_check")(shared)

    @blueprint.get("/api/watchlist")
    def watchlist_items():
        return jsonify(live["watchlist"].items(client().identity.tenant_id))

    @blueprint.post("/api/watchlist")
    def watchlist_add():
        body = request.get_json(silent=True) or {}
        if not str(body.get("id", "")).lower().startswith("/subscriptions/"):
            abort(400, "id must be an Azure resource or resource group ID")
        return jsonify(live["watchlist"].add(body["id"], body.get("name") or body["id"].rsplit("/", 1)[-1],
                                             body.get("kind", "resource"), client().identity.tenant_id))

    @blueprint.post("/api/watchlist/remove")
    def watchlist_remove():
        body = request.get_json(silent=True) or {}
        return jsonify(live["watchlist"].remove(str(body.get("id", "")), client().identity.tenant_id))

    @blueprint.post("/api/watchlist/check")
    def watchlist_check_now():
        arm_client = client()
        items = live["watchlist"].items(arm_client.identity.tenant_id)
        health_options = HealthOptions(**{**settings["health"], "detectors": False, "aks_leftover_hours": settings["aks"]["leftover_hours"]})
        options = DiscoveryOptions(**{**settings["graph"], "depth": 0, "inbound": False})

        def work(bound, progress, publish):
            return {"rows": watchlist_check(bound, items, health_options, options, progress)}
        return jsonify(job_id=start_job(arm_client, work, kind="watchlist", replace=True)), 202
