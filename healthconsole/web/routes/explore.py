"""A resource's tabs (/api/explore/<view>) and App Insights spikes: its routes, registered on the console's blueprint by `create_blueprint`."""
import functools
import re
from operator import attrgetter

from flask import abort, jsonify, request

from ...core import cost, security, vulnerabilities
from ...core import access_audit, app_identities, keyvault_store
from ...core.investigate import gateway as inv_gateway
from ...core.arm import ArmError, rg_clause
from ...core.explore import (activity, advice, aks, appinsights, details, detectors, help_guides, identity_roles, metrics, model_retirements,
                             network_path, scaling, runs_on, vmss)


def register(blueprint, shared):
    (_resource_id, client, cost_type_arg, investigate_at, log_spread, monitors_resource, required_scope,
     servicenow_resource, settings, vaults_path) = attrgetter(
        "_resource_id", "client", "cost_type_arg", "investigate_at", "log_spread", "monitors_resource",
        "required_scope", "servicenow_resource", "settings", "vaults_path")(shared)

    def kept_vault(arm_client):
        """The Secrets tab's kept list of a vault by name, read from its file only when asked."""
        store = functools.lru_cache(maxsize=1)(
            lambda: keyvault_store.VaultStore(vaults_path(arm_client), settings["secrets"]["refresh_hours"]))
        return lambda name: store().by_name(name)

    def app_insights_view(arm_client, resource_id, args, now_only=False):
        """A component's own data; for a Web or Function App or an API Management service, its component's, with how
        it was found. `now_only`: just its last hour from metrics (Overview's line)."""
        lowered, link = resource_id.lower(), None
        picked = args.get("component", "")
        if picked and not appinsights.COMPONENT_ID.fullmatch(picked):
            abort(400, "component must be an Application Insights component ID")
        if f"/providers/{appinsights.SITE_TYPE}/" in lowered or f"/providers/{inv_gateway.APIM_TYPE}/" in lowered:
            gateway = f"/providers/{inv_gateway.APIM_TYPE}/" in lowered
            link = (inv_gateway.link if gateway else appinsights.link)(arm_client, resource_id, picked)
            if not link["component_id"]:
                return jsonify(available=False, link=link)
            resource_id = link["component_id"]
        elif f"/providers/{appinsights.COMPONENT_TYPE}/" not in lowered:
            abort(400, "id must be an Application Insights component, a Web or Function App or an API Management service")
        if now_only:
            now, error = appinsights.measure(arm_client, resource_id, settings["appinsights"])
            return jsonify(available=True, link=link, component_id=resource_id, now=now, errors=[error] if error else [])
        try:
            return jsonify(available=True, link=link, **appinsights.insights(arm_client, resource_id, args.get("window", "1h")))
        except ValueError as error:
            abort(400, str(error))

    @blueprint.get("/api/triage/appinsights")
    def triage_app_insights():
        subscriptions, groups = required_scope()
        return jsonify(appinsights.failing(client(), subscriptions, rg_clause(groups), settings["appinsights"]))

    @blueprint.get("/api/triage/ai-models")
    def triage_ai_models():
        subscriptions, groups = required_scope()
        return jsonify(model_retirements.retirements(client(), subscriptions, rg_clause(groups),
                                                     settings["vulnerabilities"]["model_retirement_warning_days"]))

    def metric_series(arm_client, resource_id, args):
        if not args.get("metric") or not args.get("aggregation"):
            abort(400, "metric and aggregation are required")
        return metrics.series(arm_client, resource_id, args["metric"], args["aggregation"],
                              args.get("range", "6h"), args.get("split") or None)

    def window_hours(args):
        hours = args.get("hours", "24")
        if not hours.isdigit() or int(hours) not in activity.HOURS:
            abort(400, f"hours must be one of {list(activity.HOURS)}")
        return int(hours)

    def activity_view(arm_client, resource_id, args):
        result = activity.activity(arm_client, resource_id, window_hours(args))
        health = settings["health"]
        for alert in result["alerts"]:
            sev = alert.get("severity")
            alert["status"] = ("info" if sev is None else "critical" if sev <= health["critical_max_severity"]
                               else "warning" if sev <= health["warning_max_severity"] else "info")
        return result

    def security_view(arm_client, resource_id, args):
        """Its settings, and its vulnerability totals so a clean config isn't read as all clear."""
        out = security.for_resource(arm_client, resource_id, settings["security"]["risky_ports"])
        try:
            out["vulnerabilities"] = vulnerabilities.counts_for(arm_client, resource_id)
        except ArmError as error:
            out["vulnerabilities"] = {"error": str(error).splitlines()[0]}
        return out

    def diagnostics_view(arm_client, resource_id, args):
        if args.get("detector"):
            return detectors.run_one(arm_client, resource_id, args["detector"])
        if args.get("plan") == "1":
            return detectors.plan(arm_client, resource_id, only_health=args.get("all") != "1")
        return detectors.run(arm_client, resource_id, only_health=args.get("all") != "1")

    def guides_view(arm_client, resource_id, args):
        """Microsoft's troubleshooting catalogue, one step per call: services, problems, solutions, guide."""
        for key in ("service", "problem", "guide"):
            if args.get(key) and not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", args[key]):
                abort(400, f"{key} is not an ID")
        if args.get("guide"):
            return help_guides.guide(arm_client, args["guide"])
        if args.get("problem"):
            return {"solutions": help_guides.solutions(arm_client, args["problem"])}
        if args.get("service"):
            return {"problems": help_guides.problems(arm_client, args["service"])}
        return {"services": help_guides.services(arm_client, resource_id)}

    def role_holders_view(arm_client, resource_id, args):
        """Apps and managed identities with a role on it or above, and what each allows."""
        ignore = list(settings["audit"]["ignore_actions"])
        held = app_identities.holders(arm_client, getattr(arm_client, "token_provider", None), resource_id,
                                      levels=lambda c, roles: access_audit.role_levels(c, roles, ignore))
        return {**held, "labels": access_audit.LEVEL_LABELS}

    def workloads_view(arm_client, resource_id, args):
        ci_hours = args.get("ci_hours")
        if ci_hours is not None and (not ci_hours.isdigit() or int(ci_hours) not in aks.CI_HOURS):
            abort(400, f"ci_hours must be one of {list(aks.CI_HOURS)}")
        return aks.workloads(arm_client, resource_id, include_system=args.get("system") == "1",
                             kube_settings=settings["aks"], ci_hours=int(ci_hours) if ci_hours else None)

    def scale_set_view(arm_client, resource_id, args):
        """Instances and day-by-day health, read when its tab or a Nodes pool asks."""
        if not re.fullmatch(r"/subscriptions/[^/]+/resourcegroups/[^/]+/providers/microsoft\.compute/virtualmachinescalesets/[^/]+",
                            resource_id.lower()):
            abort(400, "Only a virtual machine scale set has instances to list.")
        return vmss.health(arm_client, resource_id, settings["aks"]["host_events_days"])

    def logs_view(arm_client, resource_id, args):
        return aks.logs(arm_client, resource_id, args.get("namespace", ""), args.get("pod") or None,
                        args.get("container") or None, args.get("lines", 200),
                        args.get("source", "auto"), settings["aks"], around=investigate_at(required=False),
                        spread=log_spread(), previous=args.get("previous") == "1")

    def host_days():
        return settings["aks"]["host_events_days"]

    # Each tab's read: (client, resource ID, query) -> what the page gets as JSON.
    views = {
        "metric-definitions": lambda c, rid, args: metrics.definitions(c, rid),
        "metric-series": metric_series,
        "activity": activity_view,
        "security": security_view,
        "cost": lambda c, rid, args: cost.for_resource(c, rid, cost_type=cost_type_arg()),
        "recommendations": lambda c, rid, args: advice.recommendations(c, rid),
        "vulnerabilities": lambda c, rid, args: resource_vulnerabilities(c, rid),
        "scaling": lambda c, rid, args: scaling.scaling(c, rid),
        "diagnostics": diagnostics_view,
        "guides": guides_view,
        "role-holders": role_holders_view,
        "identity-roles": lambda c, rid, args: identity_roles.identity_roles(c, rid),
        "network": lambda c, rid, args: network_path.network_path(c, rid, window_hours(args), (
            settings["network"]["subnet_warning_percent"], settings["network"]["subnet_critical_percent"]), {
            "names": settings["network"]["port_names"], "risky": settings["security"]["risky_ports"],
            "aks": settings["aks"]}),
        "details": lambda c, rid, args: details.details(c, rid, settings["health"]["expiry_warning_days"],
                                                        settings["health"]["expiry_critical_days"], settings["servicebus"],
                                                        settings["vulnerabilities"]["eol_warning_days"],
                                                        settings["app_gateway"], kept_vault(c),
                                                        settings["vulnerabilities"]["model_retirement_warning_days"]),
        "workloads": workloads_view,
        "nodes": lambda c, rid, args: aks.nodes(c, rid, kube_settings=settings["aks"]),
        # Read after the page shows, never part of Overview's: the nodes' hosts, and what a resource runs on.
        "host-events": lambda c, rid, args: aks.host_events(c, rid, host_days()),
        "runs-on": lambda c, rid, args: runs_on.runs_on(c, rid),
        "hosted": lambda c, rid, args: runs_on.hosted(c, rid),
        "runs-on-events": lambda c, rid, args: runs_on.events(c, rid, host_days()),
        "scale-set": scale_set_view,
        "logs": logs_view,
    }

    @blueprint.get("/api/explore/<view>")
    def explore(view):
        arm_client, resource_id, args = client(), _resource_id(), request.args
        if view == "servicenow":
            return servicenow_resource()
        if view == "monitors":
            return monitors_resource()
        if view in ("appinsights", "appinsights-now"):
            return app_insights_view(arm_client, resource_id, args, now_only=view == "appinsights-now")
        if view not in views:
            abort(404)
        return jsonify(views[view](arm_client, resource_id, args))

    def resource_vulnerabilities(arm_client, resource_id):
        """One resource's Defender findings, plus the platform checks that apply to its type."""
        out = {**vulnerabilities.for_resource(arm_client, resource_id), "checks": [], "errors": []}
        if out["truncated"]:  # the list is capped: the heading still counts every finding, as Overview and Summary do
            out["totals"] = vulnerabilities.counts_for(arm_client, resource_id)
        lowered = resource_id.lower()
        sub, group = lowered.split("/")[2], lowered.split("/")[4]
        try:
            if "/providers/microsoft.web/sites/" in lowered:
                out["checks"] = vulnerabilities.site_runtime(arm_client, resource_id, eol_days=settings["vulnerabilities"]["eol_warning_days"])
            else:
                cards = vulnerabilities.platform(arm_client, [sub], [f"{sub}/{group}"], settings=settings)
                out["checks"] = [{"name": c["title"], "value": "", "status": i["status"], "detail": i["detail"]}
                                 for c in cards for i in c["items"] if i["id"].lower() == lowered]
        except ArmError as error:
            out["errors"].append(str(error).splitlines()[0])
        return out
