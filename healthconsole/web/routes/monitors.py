"""Monitoring tools' data: its routes, registered on the console's blueprint by `create_blueprint`."""
from operator import attrgetter

from flask import abort, jsonify, request

from ...core.integrations import matching, monitors


def register(blueprint, shared):
    (_resource_id, chosen_monitor, client, required_scope, scope_args) = attrgetter(
        "_resource_id", "chosen_monitor", "client", "required_scope", "scope_args")(shared)

    @blueprint.get("/api/monitors")
    def monitors_view():
        """The selected connection's alerts in scope, or why it can't be read."""
        monitor, blocked = chosen_monitor()
        if blocked:
            return jsonify(blocked)
        subscriptions, groups = required_scope()
        refresh = request.args.get("refresh") == "1"
        resources = matching.inventory(client(), subscriptions, groups, refresh)
        return jsonify(monitors.connection(monitor, resources, refresh))

    @blueprint.get("/api/monitors/resource")
    def monitors_resource():
        resource_id = _resource_id()
        monitor, blocked = chosen_monitor()
        if blocked:
            return jsonify(blocked)
        resources = matching.inventory(client(), [resource_id.split("/")[2].lower()])
        name = resource_id.rstrip("/").split("/")[-1]
        return jsonify(monitors.for_resource(monitor, resource_id, name, resources))

    def monitor_question(answer):
        """One resource's question to the selected monitoring connection (its plan, logs or a report): the resource from
        `id`, `minutes` as a number; `answer(monitor, resource_id, name, resources, minutes)` returns the reply."""
        resource_id = _resource_id()
        monitor, blocked = chosen_monitor()
        if blocked:
            return jsonify(blocked)
        try:
            minutes = int(request.args.get("minutes", "30"))
            resources = matching.inventory(client(), [resource_id.split("/")[2].lower()])
            return jsonify(answer(monitor, resource_id, resource_id.rstrip("/").split("/")[-1], resources, minutes))
        except ValueError as error:
            abort(400, str(error))

    def log_args():
        """The log reads' shared options: partitions, the name search (`mentions=0` leaves it out), the Azure ID match
        (`by_id=0` leaves it out), Load older's window."""
        until, since = request.args.get("until"), request.args.get("since")
        return {"partitions": request.args.getlist("partition"), "mentions": request.args.get("mentions") != "0",
                "by_id": request.args.get("by_id") != "0",
                "until": int(until) if until else None, "since": int(since) if since else None}

    @blueprint.get("/api/monitors/plan")
    def monitors_plan():
        """What the Query tab will read for one resource, before Run; nothing is queried but entities and partitions."""
        return monitor_question(lambda m, rid, name, res, minutes: monitors.plan(
            m, rid, name, res, minutes, request.args.get("mentions") != "0", request.args.get("by_id") != "0"))

    @blueprint.get("/api/monitors/logs")
    def monitors_logs():
        """Log lines for one resource from one connection; only when asked, since log queries cost."""
        return monitor_question(lambda m, rid, name, res, minutes: monitors.logs(
            m, rid, name, res, minutes, request.args.get("text", ""), **log_args()))

    @blueprint.get("/api/monitors/find")
    def monitors_find():
        """Resources and resource groups in scope whose name contains `q`, for the tool tab's query field."""
        subscriptions, groups = scope_args(request.args)
        text = request.args.get("q", "").strip().lower()
        if not subscriptions or len(text) < 2:
            return jsonify([])
        rows = [r for r in matching.inventory(client(), subscriptions, groups)
                if text in r["name"].lower() and r["type"].lower() != "microsoft.resources/subscriptions"]
        rows.sort(key=lambda r: (not r["name"].lower().startswith(text), len(r["name"]), r["name"].lower()))
        index, _ = matching.name_index(rows[:20])
        return jsonify([{"id": e["id"], "name": e["name"], "display_type": e["display_type"],
                         "resource_group": e["resource_group"], "subscription_id": e["subscription_id"]}
                        for r in rows[:20] for e in index[r["name"].lower()] if e["id"] == r["id"]])

    @blueprint.get("/api/monitors/report")
    def monitors_report():
        """Errors or slow transactions for one resource from one connection; only when asked."""
        return monitor_question(lambda m, rid, name, res, minutes: monitors.report(
            m, rid, name, res, minutes, request.args.get("kind", ""), request.args.get("text", "")))

    def entity_question(answer):
        """A question about entities picked on the page (`entity` IDs in one `account`, their `name`), to the selected
        connection; `answer(monitor, ids, account, minutes, name)` returns the reply."""
        monitor, blocked = chosen_monitor()
        if blocked:
            return jsonify(blocked)
        try:
            minutes, account = int(request.args.get("minutes", "30")), int(request.args.get("account", ""))
            return jsonify(answer(monitor, request.args.getlist("entity"), account, minutes, request.args.get("name", "")))
        except ValueError as error:
            abort(400, str(error))

    @blueprint.get("/api/monitors/entity-logs")
    def monitors_entity_logs():
        """Log lines for entities picked on a tool's tab, from the selected connection; only when asked."""
        return entity_question(lambda m, ids, account, minutes, name: monitors.entity_logs(
            m, ids, account, minutes, request.args.get("text", ""), name=name, resource_ids=request.args.getlist("resource"),
            **log_args()))

    @blueprint.get("/api/monitors/entities")
    def monitors_entities():
        """The selected connection's entities whose name contains `q`, for the Query tab (no Azure resource needed)."""
        monitor, blocked = chosen_monitor()
        if blocked:
            return jsonify([])
        return jsonify(monitors.find_entities(monitor, request.args.get("q", "")))

    @blueprint.get("/api/monitors/entity-plan")
    def monitors_entity_plan():
        """The Query tab's plan for an entity picked by name; nothing is queried but its partitions."""
        return entity_question(lambda m, ids, account, minutes, name: monitors.entity_plan(
            m, ids, account, name, request.args.get("apm") == "1", minutes, request.args.get("mentions") != "0",
            request.args.getlist("resource"), request.args.get("by_id") != "0"))

    @blueprint.get("/api/monitors/entity-report")
    def monitors_entity_report():
        """Errors or slow transactions for an entity picked by name; only when asked."""
        return entity_question(lambda m, ids, account, minutes, name: monitors.entity_report(
            m, ids, account, minutes, request.args.get("kind", ""), request.args.get("text", ""), name))

    shared.monitors_resource = monitors_resource  # /api/explore/<view> answers with it
