"""Investigate: its routes, registered on the console's blueprint by `create_blueprint`."""
import json
from operator import attrgetter

from flask import abort, jsonify, request

from ...core import investigate
from ...core.investigate import gateway as inv_gateway, pod as inv_pod
from ...core.arm import rg_clause
from ...core.explore import aks


def register(blueprint, shared):
    (_resource_id, client, investigate_answer, investigate_at, log_spread, required_scope, settings) = attrgetter(
        "_resource_id", "client", "investigate_answer", "investigate_at", "log_spread", "required_scope",
        "settings")(shared)

    # One request, step by step; each read only when asked, and each answer carries the queries it sent.

    def investigate_source():
        try:
            return investigate.source_for(client(), request.args.get("component", ""), request.args.getlist("also"))
        except ValueError as error:
            abort(400, str(error))

    @blueprint.get("/api/investigate/components")
    def investigate_components():
        subscriptions, groups = required_scope()
        return jsonify(investigate.components(client(), subscriptions, rg_clause(groups),
                                              measure_now=request.args.get("measure") != "0"))

    @blueprint.get("/api/investigate/measure")
    def investigate_measure():
        """The last hour of up to MEASURE_BATCH components, for the start list to fill in as each batch answers."""
        ids = list(dict.fromkeys(request.args.getlist("id")))
        if not ids or len(ids) > investigate.MEASURE_BATCH or not all(investigate.COMPONENT_ID.fullmatch(i) for i in ids):
            abort(400, f"id must be 1 to {investigate.MEASURE_BATCH} Application Insights component IDs")
        return jsonify(components=investigate.measure(client(), [{"id": i} for i in ids], settings["appinsights"]))

    @blueprint.get("/api/investigate/gateways")
    def investigate_gateways():
        """API Management services in scope and where each logs (reads each service's loggers and diagnostics)."""
        subscriptions, _ = required_scope()
        return jsonify(inv_gateway.gateways(client(), subscriptions))

    @blueprint.get("/api/investigate/dependencies")
    def investigate_dependencies():
        source = investigate_source()
        return investigate_answer(lambda: source.dependencies(request.args.get("window", "1h")))

    @blueprint.get("/api/investigate/recent-changes")
    def investigate_recent_changes():
        return investigate_answer(lambda: investigate.recent_changes(client(), request.args.getlist("id"),
                                                                     request.args.get("window", "1h")))

    @blueprint.get("/api/investigate/exceptions")
    def investigate_exceptions():
        source = investigate_source()
        return investigate_answer(lambda: source.exceptions(request.args.get("window", "1h")))

    @blueprint.get("/api/investigate/operations")
    def investigate_operations():
        source = investigate_source()
        return investigate_answer(lambda: source.operations(request.args.get("window", "1h")))

    @blueprint.get("/api/investigate/samples")
    def investigate_samples():
        source = investigate_source()
        return investigate_answer(lambda: source.samples(request.args.get("operation", ""), request.args.get("role", ""),
                                                         request.args.get("window", "1h"),
                                                         failed=request.args.get("all") != "1",
                                                         code=request.args.get("code") or None))

    @blueprint.get("/api/investigate/codes")
    def investigate_codes():
        source = investigate_source()
        return investigate_answer(lambda: source.codes(request.args.get("window", "1h")))

    @blueprint.get("/api/investigate/endpoint-details")
    def investigate_endpoint_details():
        """Backends and callers of the endpoints a table lists: `endpoints` is JSON [{operation, role, code}]."""
        try:
            endpoints = json.loads(request.args.get("endpoints", "[]"))
        except ValueError:
            abort(400, "endpoints must be JSON")
        if not isinstance(endpoints, list) or not all(
                isinstance(e, dict) and all(isinstance(e.get(k, ""), str) and len(e.get(k, "")) <= 500
                                            for k in ("operation", "role", "code")) for e in endpoints):
            abort(400, "endpoints must be a list of {operation, role, code} strings")
        source = investigate_source()
        return investigate_answer(lambda: source.endpoint_details(endpoints, request.args.get("window", "1h")))

    @blueprint.get("/api/investigate/trace")
    def investigate_trace():
        source, at = investigate_source(), investigate_at(required=False)
        return investigate_answer(lambda: source.trace(request.args.get("trace", "").strip(), at))

    @blueprint.get("/api/investigate/search")
    def investigate_search():
        source = investigate_source()
        severity = request.args.get("severity", "")
        if severity not in ("", "1", "2", "3", "4"):
            abort(400, "severity must be 1 to 4")
        return investigate_answer(lambda: source.search(request.args.get("text", "").strip()[:200], severity,
                                                        request.args.get("window", "1h")))

    @blueprint.get("/api/investigate/gateway-logs")
    def investigate_gateway_logs():
        """Gateway log rows around a request's time with its path: probable, since they share no ID with it."""
        service_id, at = _resource_id(), investigate_at()
        if f"/providers/{inv_gateway.APIM_TYPE}/" not in service_id.lower():
            abort(400, "id must be an API Management service")
        dedicated = {"1": True, "0": False}.get(request.args.get("dedicated", ""))
        return investigate_answer(lambda: inv_gateway.logs(client(), service_id, at, request.args.get("path", ""), dedicated))

    @blueprint.get("/api/investigate/pod")
    def investigate_pod():
        subscriptions, _ = required_scope()
        at = investigate_at()
        return investigate_answer(lambda: inv_pod.find(client(), subscriptions, request.args.get("instance", "").strip(), at))

    @blueprint.get("/api/investigate/pod-logs")
    def investigate_pod_logs():
        cluster_id, at = _resource_id(), investigate_at()
        return jsonify(aks.logs(client(), cluster_id, request.args.get("namespace", ""), request.args.get("pod") or None,
                                request.args.get("container") or None, request.args.get("lines", 200),
                                request.args.get("source", "auto"), settings["aks"], around=at, spread=log_spread(),
                                previous=request.args.get("previous") == "1"))

    @blueprint.get("/api/investigate/pod-oom")
    def investigate_pod_oom():
        cluster_id, at = _resource_id(), investigate_at()
        return investigate_answer(lambda: aks.oom_kills(client(), cluster_id, request.args.get("pod", ""), at, settings["aks"]))

    @blueprint.get("/api/investigate/changes")
    def investigate_changes():
        resource_id, at = _resource_id(), investigate_at()
        return investigate_answer(lambda: inv_pod.changes(client(), resource_id, at, request.args.get("namespace", "")))
