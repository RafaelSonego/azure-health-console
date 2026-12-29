"""Capacity planning (AKS): the form, its advice and its exports."""
import json
import re
from operator import attrgetter

from flask import abort, jsonify, request

from ...core.explore import capacity_advice, capacity_fit, capacity_fix, capacity_pool, capacity_practices, workload_detail


def register(blueprint, shared):
    (client, cluster_arg, export_table, monitor_tool, settings, workload_args) = attrgetter(
        "client", "cluster_arg", "export_table", "monitor_tool", "settings", "workload_args")(shared)

    def capacity_model(cluster):
        model = capacity_pool.load(client(), cluster, settings)
        if not model.get("available"):
            abort(409, model.get("reason") or "The cluster couldn't be read.")
        return model

    def capacity_plan(cluster, raw):
        """(the checked values, what they'd need with the practices' suggestions and, for a change, before against
        after), or 400 naming the field that's wrong."""
        try:
            spec = capacity_fit.parse_inputs(raw)
        except ValueError as error:
            abort(400, str(error))
        model = capacity_model(cluster)
        result = capacity_fit.plan(model, spec)
        result["practices"] = capacity_practices.check(model, spec, result)
        w = spec["workload"] and capacity_advice.workload(model, spec["workload"]["namespace"], spec["workload"]["kind"],
                                                          spec["workload"]["name"])
        if w:
            busy_now = (raw or {}).get("busy_now")  # from Fix an API: the busy hour as it runs today
            before = capacity_fit.parse_inputs({**capacity_advice.prefill(w), "busy": busy_now or spec["busy"]})
            result["compare"] = capacity_fix.compare(capacity_fit.plan(model, before), result)
        return spec, result

    def capacity_workload(args):
        """(the model, one running workload's view, its usage history) for Fix an API and Size it like."""
        target = workload_args(args)
        model = capacity_model(target["cluster_id"])
        w = capacity_advice.workload(model, target["namespace"], target["kind"], target["name"])
        if w is None:
            abort(404, "That workload isn't in the cluster now.")
        source, can = monitor_tool()
        targets = {r: (w["hpa"] or {}).get(f"target_{r}") for r in ("cpu", "memory") if (w["hpa"] or {}).get(f"target_{r}")}
        return model, w, workload_detail.history(client(), target, targets, source, can)

    @blueprint.get("/api/explore/capacity")
    def capacity_tab():
        """Capacity planning's first read: room on each node, quota, and the workloads that need attention."""
        return jsonify(capacity_pool.tab(client(), cluster_arg(request.args.get("id")), settings))

    @blueprint.post("/api/capacity/plan")
    def capacity_plan_read():
        """What the form's workload would need on the cluster: placed node by node, what runs out first, the rollout."""
        body = request.get_json(silent=True) or {}
        _spec, result = capacity_plan(cluster_arg(body.get("cluster")), body.get("inputs"))
        return jsonify(result)

    @blueprint.get("/api/capacity/workload")
    def capacity_workload_read():
        """One running workload's values for the form, with Workloads' findings and the suggestions for it."""
        target = workload_args(request.args)
        found = capacity_advice.one(capacity_model(target["cluster_id"]), target["namespace"], target["kind"], target["name"],
                                    capacity_pool.headroom(settings))
        if found is None:
            abort(404, "That workload isn't in the cluster now.")
        return jsonify(found)

    @blueprint.get("/api/capacity/diagnose")
    def capacity_diagnose_read():
        """Fix an API: why it's at its maximum or short, in its numbers (busy hour from the usage history), and each
        fix worked through to pods, nodes and cost; `format` (md, pdf) saves it as a file."""
        model, w, history = capacity_workload(request.args)
        spare = capacity_pool.headroom(settings)
        found = capacity_advice.one(model, w["namespace"], w["kind"], w["name"], spare) or {}
        answer = capacity_fix.diagnose(model, w, history, spare, found.get("findings") or [])
        if request.args.get("format"):
            return export_table(capacity_pool.diagnosis_doc(request.args["cluster"], answer))
        return jsonify(answer)

    @blueprint.get("/api/capacity/like")
    def capacity_like_read():
        """Plan a new API: the form's values started from a running API's real use."""
        _model, w, history = capacity_workload(request.args)
        return jsonify(capacity_fix.sized_like(w, history, capacity_pool.headroom(settings)))

    @blueprint.post("/api/capacity/yaml")
    def capacity_yaml_read():
        """The form's values from pasted manifests (a Deployment or StatefulSet, and its HPA); nothing is applied."""
        try:
            return jsonify(capacity_fit.from_yaml(str((request.get_json(silent=True) or {}).get("text") or "")))
        except ValueError as error:
            abort(400, str(error))

    @blueprint.post("/api/capacity/pool")
    def capacity_pool_read():
        """A pool's pods on another VM size or maximum: nodes needed, room left, quota and list price."""
        body = request.get_json(silent=True) or {}
        cluster = cluster_arg(body.get("cluster"))
        vm_size, top = str(body.get("vm_size") or ""), body.get("max_nodes")
        if not re.fullmatch(r"[A-Za-z0-9_]{3,64}", vm_size):
            abort(400, "vm_size must be a VM size name, e.g. Standard_D8s_v5")
        if top not in (None, "") and (not str(top).isdigit() or not 1 <= int(top) <= 5000):
            abort(400, "max_nodes must be a whole number from 1 to 5000")
        try:
            return jsonify(capacity_pool.what_if(capacity_model(cluster), str(body.get("pool") or ""), vm_size,
                                                 int(top) if top not in (None, "") else None))
        except ValueError as error:
            abort(400, str(error))

    @blueprint.get("/api/capacity/export")
    def capacity_export():
        """The form's answer as one file (`format` md, pdf or csv); `plan` is the form's values as JSON."""
        cluster = cluster_arg(request.args.get("cluster"))
        try:
            raw = json.loads(request.args.get("plan") or "{}")
        except ValueError:
            abort(400, "plan must be JSON")
        spec, result = capacity_plan(cluster, raw)
        return export_table(capacity_pool.to_doc(cluster, spec, result))
