"""One workload's page (AKS): what it is now, and one pod's or object's details and YAML."""
from operator import attrgetter

from flask import abort, jsonify, request

from ...core.explore import kube_yaml, pod_detail, workload_detail, workload_yaml


def register(blueprint, shared):
    (client, cluster_arg, settings, workload_args) = attrgetter(
        "client", "cluster_arg", "settings", "workload_args")(shared)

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
        cluster = cluster_arg(request.args.get("cluster"))
        try:
            return jsonify(pod_detail.read(client(), cluster, request.args.get("namespace", ""), request.args.get("pod", ""),
                                           kube_settings=settings["aks"]))
        except ValueError as error:
            abort(400, str(error))

    @blueprint.get("/api/kube/yaml")
    def kube_yaml_read():
        """One object's YAML read now; env values only with values=1 (Show values), never in the page's first read."""
        cluster = cluster_arg(request.args.get("cluster"))
        try:
            return jsonify(kube_yaml.read(client(), cluster, request.args.get("namespace", ""), request.args.get("kind", ""),
                                          request.args.get("name", ""), values=request.args.get("values") == "1",
                                          kube_settings=settings["aks"]))
        except ValueError as error:
            abort(400, str(error))
