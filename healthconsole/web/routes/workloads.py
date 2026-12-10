"""A workload's details (AKS): its routes, registered on the console's blueprint by `create_blueprint`."""
import re
from operator import attrgetter

from flask import abort, jsonify, request

from ...core.guarded import ServiceError
from ...core.integrations.provider import OOM_KILLS, REQUESTS, WARNING_EVENTS, WORKLOADS
from ...core.integrations import monitors
from ...core.explore import (aks, dependencies, kube_yaml, pod_detail, workload_detail, workload_memory, workload_names, workload_problems,
                             workload_export, workload_yaml, workloads_export)


def register(blueprint, shared):
    (_resource_id, chosen_monitor, client, export_table, investigate_answer, required_scope, settings) = attrgetter(
        "_resource_id", "chosen_monitor", "client", "export_table", "investigate_answer", "required_scope",
        "settings")(shared)

    def monitor_cluster_read(capability, what, default_hours, read):
        """A cluster read from the scope's monitoring connection (`connection=`) by capability, whichever tool it is:
        (monitor, source, hours, found) or (None, None, None, the answer to send)."""
        resource_id = _resource_id()
        hours = request.args.get("ci_hours") or str(default_hours)
        if not hours.isdigit() or int(hours) not in aks.CI_HOURS:
            abort(400, f"ci_hours must be one of {list(aks.CI_HOURS)}")
        monitor, blocked = chosen_monitor()
        if blocked:
            return None, None, None, jsonify(blocked)
        source = monitors.provider_for(monitor)
        if source is None or capability not in source.capabilities:
            return None, None, None, jsonify(available=False, reason=f"{monitor['name']} can't give a cluster's {what} here yet.")
        try:
            found = read(source, resource_id.rstrip("/").split("/")[-1], int(hours),
                         bool(getattr(client(), "is_fresh", False)))
        except ServiceError as error:
            return None, None, None, jsonify(available=False, reason=str(error).splitlines()[0][:400])
        return monitor, source, int(hours), found

    @blueprint.get("/api/explore/oom-kills-monitor")
    def explore_oom_kills_monitor():
        """A cluster's OOM kills from the scope's monitoring connection (`connection=`), for clusters whose Container
        Insights has none: the same rows and causes as Workloads' OOMKilled."""
        monitor, source, hours, found = monitor_cluster_read(
            OOM_KILLS, "OOM kills", settings["aks"]["oom_look_back_hours"],
            lambda source, cluster, hours, fresh: source.oom_kills(cluster, hours, refresh=fresh))
        if monitor is None:
            return found
        rows = aks.oom_rows(found["rows"], aks.oom_thresholds(settings["aks"]))
        by_workload = [{"namespace": o["Namespace"], "workload": workload_problems.workload_of(o["OwnerKind"], o["Owner"]),
                        "pods": o["Pods"], "kills": o["Kills"]} for o in found.get("by_owner") or []]
        return jsonify(available=True, connection=monitor["name"], label=source.label, hours=hours,
                       found=found["found"], rows=rows, total=found.get("total", len(rows)), by_workload=by_workload,
                       detailed=found.get("detailed", len(rows)), queries=found["queries"], notes=found["notes"])

    @blueprint.get("/api/explore/warning-events-monitor")
    def explore_warning_events_monitor():
        """A cluster's Kubernetes Warning events from the scope's monitoring connection, any tool with WARNING_EVENTS:
        rows shaped like Container Insights' warning events."""
        monitor, source, hours, found = monitor_cluster_read(
            WARNING_EVENTS, "warning events", settings["aks"].get("events_look_back_hours", 1),
            lambda source, cluster, hours, fresh: source.warning_events(cluster, hours, refresh=fresh))
        if monitor is None:
            return found
        return jsonify(available=True, connection=monitor["name"], label=source.label, hours=hours, found=found["found"],
                       rows=found["rows"], total=found.get("total", len(found["rows"])), queries=found["queries"],
                       notes=found["notes"])

    def workload_args(source):
        """The AKS workload a request names (cluster, namespace, kind, workload): {name, cluster_id, namespace, kind};
        400 when it isn't one."""
        cluster, namespace = (source.get("cluster") or "").rstrip("/"), source.get("namespace") or ""
        kind, name = source.get("kind") or "", source.get("workload") or ""
        try:
            workload_names.check_workload(cluster, namespace, kind, name)
        except ValueError as error:
            abort(400, str(error))
        return {"name": name, "cluster_id": cluster, "namespace": namespace, "kind": kind}

    def monitor_tool():
        """(the Scope bar's monitoring tool as a provider, its capabilities) for this request."""
        monitor, blocked = chosen_monitor()
        source = None if blocked else monitors.provider_for(monitor)
        return source, (getattr(source, "capabilities", ()) if source else ())

    @blueprint.get("/api/workload/detail")
    def workload_detail_read():
        """One workload's details from the Kubernetes API, read when its line is opened on the Workloads tab."""
        workload = workload_args(request.args)
        return jsonify(workload_detail.read(client(), workload["cluster_id"], workload["namespace"], workload["kind"],
                                            workload["name"], kube_settings=settings["aks"]))

    @blueprint.get("/api/workload/yaml")
    def workload_yaml_read():
        """A workload's YAML tab: it and what decides how it runs, its revision changes, the Services in front of it."""
        workload = workload_args(request.args)
        return jsonify(workload_yaml.read(client(), workload["cluster_id"], workload["namespace"], workload["kind"],
                                          workload["name"], kube_settings=settings["aks"]))

    @blueprint.get("/api/pod/detail")
    def pod_detail_read():
        """One pod as `kubectl describe pod` and `-o yaml` show it: the Kubernetes API, else Container Insights."""
        cluster = (request.args.get("cluster") or "").rstrip("/")
        if not workload_names.CLUSTER_ID.match(cluster):
            abort(400, "cluster must be an AKS cluster ID")
        try:
            return jsonify(pod_detail.read(client(), cluster, request.args.get("namespace", ""), request.args.get("pod", ""),
                                           kube_settings=settings["aks"]))
        except ValueError as error:
            abort(400, str(error))

    @blueprint.get("/api/kube/yaml")
    def kube_yaml_read():
        """One object's YAML read now; env values only with values=1 (Show values), never in the page's first read."""
        cluster = (request.args.get("cluster") or "").rstrip("/")
        if not workload_names.CLUSTER_ID.match(cluster):
            abort(400, "cluster must be an AKS cluster ID")
        try:
            return jsonify(kube_yaml.read(client(), cluster, request.args.get("namespace", ""), request.args.get("kind", ""),
                                          request.args.get("name", ""), values=request.args.get("values") == "1",
                                          kube_settings=settings["aks"]))
        except ValueError as error:
            abort(400, str(error))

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
        names = (lambda: source.app_names()["names"]) if source is not None and REQUESTS in can else None
        return jsonify(workload_detail.history(client(), workload, targets, source, can, names))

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
        names = (lambda: source.app_names()["names"]) if source is not None and REQUESTS in can else None
        history = workload_detail.history(client(), workload, targets, source, can, names)
        memory = workload_memory.read(client(), workload, detail.get("last_rollout"), source, can)
        return export_table(workload_export.to_doc(workload, detail, history, memory))

    @blueprint.get("/api/explore/memory-scaling")
    def memory_scaling_read():
        """A cluster's week per workload (restarts, OOM kills; memory and HPA time at max from the monitoring tool)."""
        cluster = (request.args.get("id") or "").rstrip("/")
        if not workload_names.CLUSTER_ID.match(cluster):
            abort(400, "id must be an AKS cluster ID")
        source, can = monitor_tool()
        return jsonify(workload_memory.cluster_week(client(), cluster, source, can))

    @blueprint.get("/api/explore/workloads/export")
    def workloads_export_read():
        """Every workload in a cluster as one file (`format` md, pdf or csv), read again now: All workloads and
        Memory & scaling, the same reads the Workloads tab makes."""
        cluster = (request.args.get("id") or "").rstrip("/")
        if not workload_names.CLUSTER_ID.match(cluster):
            abort(400, "id must be an AKS cluster ID")
        data = aks.workloads(client(), cluster, include_system=request.args.get("system") == "1", kube_settings=settings["aks"])
        source, can = monitor_tool()
        week = workload_memory.cluster_week(client(), cluster, source, can)
        return export_table(workloads_export.to_doc(cluster, data.get("kubernetes") or {}, week))

    @blueprint.get("/api/explore/workload-names")
    def explore_workload_names():
        """One namespace's Deployments, StatefulSets and DaemonSets for Dependencies' pickers, when Workloads' cluster-wide
        lists couldn't be read: the Kubernetes API in that namespace, Container Insights, then the scope's monitoring
        connection (`connection=`, optional)."""
        resource_id = _resource_id()
        namespace = request.args.get("namespace", "")
        if not aks.NAMESPACE.fullmatch(namespace):
            abort(400, "namespace isn't a Kubernetes namespace name")
        arm_client = client()
        result = aks.namespace_workloads(arm_client, resource_id, namespace, kube_settings=settings["aks"])
        if result["workloads"] or not request.args.get("connection"):
            return jsonify(result)
        monitor, blocked = chosen_monitor()
        source = None if blocked else monitors.provider_for(monitor)
        if source is None or WORKLOADS not in source.capabilities:
            return jsonify(result)
        try:
            found = source.workload_names(resource_id.rstrip("/").split("/")[-1], namespace,
                                          refresh=bool(getattr(arm_client, "is_fresh", False)))
        except ServiceError as error:
            return jsonify({**result, "notes": result["notes"] + [str(error).splitlines()[0][:200]]})
        if found["found"]:
            return jsonify({"source": monitor["name"], "workloads": found["workloads"], "notes": result["notes"]})
        return jsonify({**result, "notes": result["notes"] + [f"{monitor['name']} has nothing for {namespace} in the last hour."]})

    @blueprint.get("/api/explore/dependencies")
    def explore_dependencies():
        """What an AKS workload depends on in Azure: host names in its env and ConfigMaps (Kubernetes API) and its
        workload identity's roles (Azure). `pod=`, or `kind=` and `workload=`; values are never returned."""
        cluster_id = _resource_id()
        subscriptions, _ = required_scope()
        pod, name = request.args.get("pod") or None, request.args.get("workload") or None
        if not (pod or name):
            abort(400, "pod or workload is required")
        workload = (request.args.get("kind") or "Deployment", name) if name and not pod else None
        return investigate_answer(lambda: dependencies.dependencies(
            client(), subscriptions, cluster_id, request.args.get("namespace", ""), pod, workload, settings["aks"]))
