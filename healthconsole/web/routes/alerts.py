"""The console's alerts and Is this alert right?: its routes, registered on the console's blueprint by `create_blueprint`."""
import json
from operator import attrgetter

from flask import abort, jsonify, request

from ...core import alerts, config, settings_file
from ...core import alert_check, azure_alerts
from ...core.guarded import ServiceError
from ...core.integrations.provider import ALERT_HISTORY
from ...core.integrations import monitors
from ...core.cache import TtlCache
from ...core.arm import ArmError
from ..shared import ALERT_CHECK_SECONDS


def register(blueprint, shared):
    (alert_runner, alert_source, chosen_monitor, client, export_table, owner, save_for_tenant, settings,
     start_alerts, tenant_of) = attrgetter(
        "alert_runner", "alert_source", "chosen_monitor", "client", "export_table", "owner",
        "save_for_tenant", "settings", "start_alerts", "tenant_of")(shared)

    def alert_owner(arm_client):
        """Registers the viewer's rules the first time they're asked about, then just reads their state."""
        key = owner(arm_client)
        if not alert_runner.has(key):
            alert_runner.register(key, alert_source(arm_client))
        return key

    def alerts_payload(arm_client):
        tenant, _ = tenant_of(arm_client)
        return {**alert_runner.state(alert_owner(arm_client)),
                "saved_scopes": [s["name"] for s in config.saved_scopes(settings, tenant)],
                "scope_connections": {s["name"]: s["connections"] for s in config.saved_scopes(settings, tenant)},
                "signals": config.ALERT_SIGNALS, "signals_by_kind": config.ALERT_SIGNALS_BY_KIND,
                "default_signals": config.ALERT_DEFAULT_SIGNALS,
                "minutes": config.ALERT_MINUTES, "background": start_alerts}

    @blueprint.get("/api/alerts")
    def alerts_view():
        return jsonify(alerts_payload(client()))

    @blueprint.post("/api/alerts/rules")
    def alerts_save():
        """Replaces the current tenant's alert rules (the page sends the whole list)."""
        body = request.get_json(silent=True) or {}
        rules = body.get("rules")
        if not isinstance(rules, list):
            abort(400, "rules must be a list")
        arm_client = client()
        failed = save_for_tenant(settings_file.apply_alert_rules, rules, tenant=tenant_of(arm_client)[0])
        if failed:
            return failed
        alert_runner.wake()
        return jsonify(alerts_payload(arm_client))

    @blueprint.post("/api/alerts/run")
    def alerts_run():
        body = request.get_json(silent=True) or {}
        arm_client = client()
        if not alert_runner.run_now(alert_owner(arm_client), str(body.get("name", ""))):
            abort(404, "No enabled rule by that name has been set up yet.")
        if not start_alerts:
            alert_runner.tick()  # nothing runs in the background (mounted without it): check in this request
        return jsonify(alerts_payload(arm_client))

    @blueprint.post("/api/alerts/acknowledge")
    def alerts_acknowledge():
        body = request.get_json(silent=True) or {}
        arm_client = client()
        if not alert_runner.acknowledge(alert_owner(arm_client), _seq(body)):
            abort(404, "That alert isn't in the history any more.")
        return jsonify(alerts_payload(arm_client))

    @blueprint.post("/api/alerts/snooze")
    def alerts_snooze():
        """{"seq": n} snoozes one alert, {"rule": name} a whole rule; "minutes": 60 by default, 0 ends it."""
        body = request.get_json(silent=True) or {}
        arm_client = client()
        minutes = body.get("minutes", 60)
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 0 <= minutes <= 24 * 60:
            abort(400, "minutes must be 0 to 1440")
        key = alert_owner(arm_client)
        done = (alert_runner.snooze_rule(key, str(body["rule"]), minutes * 60) if body.get("rule")
                else alert_runner.snooze(key, _seq(body), minutes * 60))
        if not done:
            abort(404, "Nothing to snooze by that name or number.")
        return jsonify(alerts_payload(arm_client))

    @blueprint.get("/api/alerts/export")
    def alerts_export():
        """The kept alerts (`alerts.history_hours`) as Markdown, CSV or PDF (13c)."""
        arm_client = client()
        events = alert_runner.history(alert_owner(arm_client))

        def state_of(e):
            parts = []
            if e.get("resolved_at"):
                parts.append(f"resolved {e['resolved_at'][11:16]} UTC ({e.get('resolved_note', '')})")
            if e.get("acknowledged_at"):
                parts.append(f"acknowledged {e['acknowledged_at'][11:16]} UTC")
            return "; ".join(parts) or ("" if e["signal"] in alerts.RECOVERY_SIGNALS else "open")

        rows = [[e["at"][:16].replace("T", " "), e["status"], e["title"], e["rule"], e["detail"], state_of(e),
                 e.get("resource_id", "")] for e in events]
        return export_table({
            "title": "Alert history",
            "subtitle": f"The last {settings['alerts']['history_hours']} hours of alerts for {arm_client.identity.name}, "
                        "newest first, times in UTC. Kept in "
                        "the console's memory: a restart clears it.",
            "sections": [{"heading": f"{len(rows)} alert(s)", "columns": ["When (UTC)", "Status", "Alert", "Rule",
                                                                          "Detail", "State", "Resource"],
                          "rows": rows, "status_column": 1}],
        })

    def _seq(body):
        try:
            return int(body.get("seq", 0))
        except (TypeError, ValueError):
            abort(400, "seq must be a number")

    @blueprint.post("/api/alerts/dismiss")
    def alerts_dismiss():
        body = request.get_json(silent=True) or {}
        arm_client = client()
        try:
            seq = int(body.get("seq", 0))
        except (TypeError, ValueError):
            abort(400, "seq must be a number")
        alert_runner.dismiss(alert_owner(arm_client), seq)
        return jsonify(alerts_payload(arm_client))

    alert_checks = TtlCache("alert checks", ALERT_CHECK_SECONDS)

    @blueprint.get("/api/alert-check")
    def alert_check_view():
        """Is this alert right? One alert's rule, its history and the verdicts (`core/alert_check.py`), from Azure Monitor
        (`source=azure&id=` an alert or metric alert rule) or a monitoring tool (`source=monitor&connection=&account=
        &condition=&priority=`, from an open issue). Only when asked; kept 15 minutes, Refresh reads again."""
        args, arm_client = request.args, client()
        if args.get("source") == "azure":
            ref = args.get("id", "")
            if not ref.lower().startswith("/subscriptions/") or ".." in ref:
                abort(400, "id must be an Azure alert or alert rule ID")
            source, key = azure_alerts.AzureMetricAlerts(arm_client), ref.lower()
        elif args.get("source") == "monitor":
            monitor, blocked = chosen_monitor()
            if blocked:
                return jsonify(blocked)
            source = monitors.provider_for(monitor)
            if source is None or ALERT_HISTORY not in source.capabilities:
                return jsonify(available=False, reason=f"{monitor['name']} can't give an alert's rule and history, "
                                                       "so its alerts can't be checked here yet.")
            # the tool's own scope (New Relic: an account ID), as text: each provider reads its own kind
            ref = {"account_id": (args.get("account") or "").strip()[:128], "condition": args.get("condition", ""),
                   "policy": args.get("policy", ""), "priority": args.get("priority", "")}
            key = f"{monitor['name']}|{json.dumps(ref, sort_keys=True)}"
        else:
            abort(400, "source must be azure or monitor")
        identity = arm_client.identity
        cache_key = (identity.tenant_id, identity.object_id, args.get("source"), key, json.dumps(settings["alert_check"], sort_keys=True))

        def run():
            try:
                return {"available": True, **alert_check.check(source, ref, settings["alert_check"])}
            except (ArmError, ServiceError) as error:
                return {"available": False, "reason": str(error).splitlines()[0][:400]}
        return jsonify(alert_checks.get_or_load(cache_key, run, refresh=bool(getattr(arm_client, "is_fresh", False))))
