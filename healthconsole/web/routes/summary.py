"""Summary's history: its routes, registered on the console's blueprint by `create_blueprint`."""
from operator import attrgetter

from flask import abort, jsonify, request

from ...core import summary_history


def register(blueprint, shared):
    (client, required_scope, scope_args, settings, summary_path) = attrgetter(
        "client", "required_scope", "scope_args", "settings", "summary_path")(shared)

    @blueprint.post("/api/summary/changes")
    def summary_changes():
        """Keeps what this Summary listed (on this machine, for you) and answers what changed since the baseline."""
        body = request.get_json(silent=True) or {}
        subscriptions, groups = scope_args(body)
        if not subscriptions or not isinstance(body.get("items"), dict):
            abort(400, "Send the scope's subscriptions and the summary's items.")
        cfg = settings["summary"]
        return jsonify(summary_history.record(summary_path(client()), summary_history.scope_key(subscriptions, groups),
                                              body["items"], cfg["compare_hours"], cfg["keep_days"]))

    @blueprint.get("/api/summary/baseline")
    def summary_baseline():
        """What New and resolved will compare against for this scope, read before any card answers; keeps nothing."""
        subscriptions, groups = required_scope()
        cfg = settings["summary"]
        return jsonify(summary_history.baseline(summary_path(client()), summary_history.scope_key(subscriptions, groups),
                                                cfg["compare_hours"], cfg["keep_days"]))
