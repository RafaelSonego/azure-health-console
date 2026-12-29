"""A workload over time (AKS): its history, What happened and What changed, and the export that has them all."""
import re
from operator import attrgetter

from flask import abort, jsonify, request

from ...core.integrations.provider import REQUESTS
from ...core.explore import (cluster_changes, time_compare, workload_detail, workload_export, workload_incident, workload_memory,
                             workload_names)


def register(blueprint, shared):
    (client, cluster_arg, export_table, monitor_tool, settings, workload_args) = attrgetter(
        "client", "cluster_arg", "export_table", "monitor_tool", "settings", "workload_args")(shared)

    def app_names(source, can):
        """What gives the tool's app names when it can, to find the one a workload reports to; None when it can't."""
        return (lambda: source.app_names()["names"]) if source is not None and REQUESTS in can else None

    @blueprint.get("/api/workload/history")
    def workload_history_read():
        """Its CPU and memory over 30 days and its runtime's memory; `target_cpu` and `target_memory` are its HPA's %."""
        workload = workload_args(request.args)
        targets = {}
        for resource in ("cpu", "memory"):
            value = request.args.get(f"target_{resource}", "")
            if value:
                if not value.isdigit() or not 0 < int(value) <= 1000:
                    abort(400, f"target_{resource} must be a whole percent")
                targets[resource] = int(value)
        source, can = monitor_tool()
        return jsonify(workload_detail.history(client(), workload, targets, source, can, app_names(source, can)))

    @blueprint.get("/api/workload/memory")
    def workload_memory_read():
        """Its pods' memory hour by hour over 7 days, growth per hour, restarts and OOM kills, and the 24 hours either
        side of `rollout` (an ISO time, its last rollout) when given."""
        workload = workload_args(request.args)
        rollout = request.args.get("rollout") or None
        if rollout and not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|[+-]\d\d:\d\d)", rollout):
            abort(400, "rollout must be an ISO time")
        source, can = monitor_tool()
        return jsonify(workload_memory.read(client(), workload, rollout, source, can))

    def incident_args():
        """(the time asked for, the share of a limit called near it) for a look at what happened."""
        try:
            span = workload_incident.window(int(request.args.get("hours") or 1), request.args.get("end") or "")
        except ValueError as error:
            abort(400, str(error))
        return span, {"cpu": settings["aks"]["cpu_near_limit_percent"] / 100, "memory": settings["aks"]["memory_near_limit_percent"] / 100}

    def compared_with(span):
        """The other time `with` names (time_compare.other_span), or None when nothing is compared."""
        choice = request.args.get("with") or ""
        if not choice:
            return None
        try:
            return time_compare.other_span(int(request.args.get("hours") or 1), span, choice)
        except ValueError as error:
            abort(400, str(error))

    def pod_names(field):
        pods = [p for p in (request.args.get(field) or "").split(",") if p]
        if not all(workload_names.K8S_NAME.match(p) for p in pods):
            abort(400, f"{field} must be pod names, separated by commas")
        return pods

    @blueprint.get("/api/workload/incident")
    def workload_incident_read():
        """What happened: its pods' CPU and memory over `hours` ending at `end` (now when empty), restarts, OOM kills;
        against another time in `then` when `with` names one."""
        workload, (span, near), (source, can) = workload_args(request.args), incident_args(), monitor_tool()
        return jsonify(time_compare.pods(client(), workload, span, compared_with(span), source, can, near))

    @blueprint.get("/api/workload/hpa-history")
    def workload_hpa_history_read():
        """Its HPA (`hpa`, by name) over the same time: pods, pods asked for, minimum and maximum."""
        workload, (span, _), (source, can) = workload_args(request.args), incident_args(), monitor_tool()
        name = request.args.get("hpa") or ""
        if not workload_names.K8S_NAME.match(name):
            abort(400, "hpa must be an HPA's name")
        return jsonify(workload_incident.hpa(workload, name, span, source, can))

    @blueprint.get("/api/explore/cluster-changes")
    def cluster_changes_read():
        """Every workload in a cluster over `hours` against another time (`with`), what moved first."""
        (span, _), (source, can) = incident_args(), monitor_tool()
        other = compared_with(span) or abort(400, "with is required")
        return jsonify(cluster_changes.read(client(), cluster_arg(request.args.get("id")), span, other,
                                            settings["health"]["baseline_change_percent"] / 100, source, can))

    @blueprint.get("/api/workload/traffic")
    def workload_traffic_read():
        """What each of `pods` (comma-separated names) served over the same time, to compare them; with `with` and `then_pods`,
        the same for the pods that ran in the other time."""
        workload, (span, _), (source, can) = workload_args(request.args), incident_args(), monitor_tool()
        pods, then_pods = pod_names("pods"), pod_names("then_pods")
        if not pods:
            abort(400, "pods is required")
        return jsonify(time_compare.traffic(client(), workload, (span, pods), (compared_with(span), then_pods), source, can))

    @blueprint.get("/api/workload/export")
    def workload_export_read():
        """A workload's details as one file (`format` md, pdf or csv): read again now, the same reads its tabs make.
        Without the Kubernetes API it still has what Container Insights or the monitoring tool give, and says so."""
        workload = workload_args(request.args)
        detail = workload_detail.read(client(), workload["cluster_id"], workload["namespace"], workload["kind"], workload["name"],
                                      kube_settings=settings["aks"])
        targets = {m["resource"]: m["target"] for m in (detail.get("hpa") or {}).get("metrics") or []
                   if m["type"] == "Utilization" and isinstance(m["target"], (int, float))}
        source, can = monitor_tool()
        history = workload_detail.history(client(), workload, targets, source, can, app_names(source, can))
        memory = workload_memory.read(client(), workload, detail.get("last_rollout"), source, can)
        span, near = incident_args()
        other = compared_with(span)
        incident = time_compare.pods(client(), workload, span, other, source, can, near)
        served = time_compare.traffic(client(), workload, (span, [p["pod"] for p in incident["pods"]]),
                                      (other, list((incident.get("then") or {}).get("peaks") or {})), source, can) if incident["found"] else None
        hpa_name = (detail.get("hpa") or {}).get("name")
        scaled = workload_incident.hpa(workload, hpa_name, span, source, can) if hpa_name else None
        return export_table(workload_export.to_doc(workload, detail, history, memory, incident, served=served, scaled=scaled))
