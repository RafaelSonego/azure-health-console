"""Cost: its routes, registered on the console's blueprint by `create_blueprint`."""
from operator import attrgetter

from flask import abort, jsonify, request

from ...core import cost, inventory, jobs
from ...core import cost_store
from ...core.cache import TtlCache
from ...core.arm import rg_clause


def register(blueprint, shared):
    (_job, client, cost_store_of, cost_type_arg, export_table, owner, required_scope, settings, start_job,
     sub_names) = attrgetter(
        "_job", "client", "cost_store_of", "cost_type_arg", "export_table", "owner", "required_scope",
        "settings", "start_job", "sub_names")(shared)

    @blueprint.get("/api/cost/summary")
    def cost_summary():
        """A subscription's or resource group's month, last 30 days, services, top parts and budgets."""
        scope = request.args.get("id", "").rstrip("/")
        parts = scope.strip("/").split("/")
        if not (len(parts) in (2, 4) and parts[0].lower() == "subscriptions" and (len(parts) == 2 or parts[2].lower() == "resourcegroups")):
            abort(400, "id must be a subscription or resource group ID")
        arm_client = client()
        return jsonify(cost.summary(arm_client, scope, cost_store_of(arm_client, cost_type_arg()),
                                    refresh=bool(getattr(arm_client, "is_fresh", False))))

    @blueprint.post("/api/cost")
    def cost_overview():
        """Every subscription in scope by resource group, as a job that publishes as each subscription answers."""
        body = request.get_json(silent=True) or {}
        subscriptions, _groups = required_scope(body)
        arm_client = client()
        store, refresh = cost_store_of(arm_client, cost_type_arg(body)), bool(getattr(arm_client, "is_fresh", False))
        ask = None if body.get("force") else cost.ask_first(store, subscriptions,
                                                            settings["triage"]["big_scope_subscriptions"])
        if ask:
            return jsonify(ask)
        everything = [s["id"] for s in inventory.list_subscriptions(arm_client)
                      if (s.get("state") or "").lower() in cost_store.ACTIVE_STATES]
        spike = settings["cost"]["spike_percent"] / 100

        def work(bound, progress, publish):
            result = cost.overview(bound, subscriptions, store, everything, progress, publish, refresh=refresh,
                                   spike_factor=spike)
            return {**result, "fresh_hours": cost_store.FRESH_SECONDS // 3600}  # the page asks again after this
        return jsonify(job_id=start_job(arm_client, work, kind="cost", replace=True)), 202

    budgets_cache = TtlCache("budgets", cost.SCOPE_SECONDS)

    @blueprint.get("/api/cost/budgets")
    def cost_budgets():
        """Every budget on the subscriptions in scope, one read each; kept an hour, Refresh reads again."""
        subscriptions, _groups = required_scope()
        arm_client = client()
        key = (owner(arm_client), tuple(sorted(subscriptions)))
        return jsonify(budgets_cache.get_or_load(key, lambda: cost.budgets_for(arm_client, subscriptions),
                                                 refresh=bool(getattr(arm_client, "is_fresh", False))))

    @blueprint.get("/api/cost/totals")
    def cost_totals():
        """The scope's costs in one management-group query, when readable; {"available": false} otherwise."""
        subscriptions, _groups = required_scope()
        arm_client = client()
        kind = cost_type_arg()
        found = cost.totals(arm_client, subscriptions, cost_store_of(arm_client, kind), cost_type=kind,
                            spike_factor=settings["cost"]["spike_percent"] / 100)
        return jsonify({**found, "fresh_hours": cost_store.FRESH_SECONDS // 3600} if found else {"available": False})

    @blueprint.get("/api/cost/<job_id>/export")
    def cost_export(job_id):
        job = _job(job_id)
        if job["status"] != jobs.DONE:
            abort(409, "The costs aren't finished reading yet.")
        return export_table(cost.to_doc(job["result"], sub_names(client())))

    @blueprint.get("/api/cost/waste")
    def cost_waste():
        subscriptions, groups = required_scope()
        return jsonify(cost.waste(client(), subscriptions, rg_clause(groups)))
