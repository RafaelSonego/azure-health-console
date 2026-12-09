"""Vulnerabilities: its routes, registered on the console's blueprint by `create_blueprint`."""
import json
from operator import attrgetter

from flask import abort, jsonify, request

from ...core import acr, vulnerabilities
from ...core import access as access_roles
from ...core.arm import AccessDenied, ArmError
from ...core.explore import kube


def register(blueprint, shared):
    (_resource_id, client, export_table, required_scope, settings, sub_names) = attrgetter(
        "_resource_id", "client", "export_table", "required_scope", "settings", "sub_names")(shared)

    def vuln_filters(args):
        try:
            cvss = float(args.get("cvss_min") or 0)
        except ValueError:
            abort(400, "cvss_min must be a number")
        return {"severity": args.getlist("severity"), "fixable": args.get("fixable") == "1", "cvss_min": cvss,
                "type": args.get("type") or "", "running": args.get("running") == "1", "q": (args.get("q") or "")[:300]}

    @blueprint.get("/api/vulnerabilities")
    def vulnerabilities_view():
        """Defender's findings in scope (summary, resources by priority, software), and what isn't scanned."""
        subscriptions, groups = required_scope()
        arm_client = client()
        result = vulnerabilities.findings(arm_client, subscriptions, groups, vuln_filters(request.args))
        result["coverage"] = vulnerabilities.coverage(arm_client, subscriptions, groups)
        return jsonify(result)

    @blueprint.get("/api/vulnerabilities/headline")
    def vulnerabilities_headline():
        """Summary's line: the scope's totals and its top resources."""
        subscriptions, groups = required_scope()
        return jsonify(vulnerabilities.headline(client(), subscriptions, groups, settings["summary"]["top_items"]))

    @blueprint.get("/api/vulnerabilities/platform")
    def vulnerabilities_platform():
        subscriptions, groups = required_scope()
        return jsonify(cards=vulnerabilities.platform(client(), subscriptions, groups, settings=settings))

    @blueprint.get("/api/vulnerabilities/software")
    def vulnerabilities_software():
        subscriptions, groups = required_scope()
        name = request.args.get("name", "")
        if not name:
            abort(400, "name is required")
        return jsonify(vulnerabilities.for_software(client(), subscriptions, name, groups, vuln_filters(request.args)))

    @blueprint.get("/api/vulnerabilities/image-tags")
    def vulnerabilities_image_tags():
        """Which tags point at one vulnerable image, asked of the registry itself. A refusal is an answer, not an error:
        it names the role that reads tags, so it works once that role is granted or activated through PIM."""
        registry_id = request.args.get("registry", "")
        repository, digest = request.args.get("repository", ""), request.args.get("digest", "")
        arm_client = client()
        rows = arm_client.query("Resources | where tolower(id) == {target} | project loginServer=tostring(properties.loginServer),"
                                " pna=tostring(properties.publicNetworkAccess)".format(target=json.dumps(registry_id.lower())))
        if not rows or not rows[0].get("loginServer"):
            return jsonify(error="That registry isn't visible to you in Azure, so its address isn't known.", kind="access",
                           required="Reader on the registry", registry_id=registry_id)
        provider = getattr(arm_client, "token_provider", None)
        if provider is None:
            return jsonify(error="This session has no Azure CLI sign-in to sign in to the registry with.", kind="other")
        try:
            return jsonify(acr.tags(provider, rows[0]["loginServer"], repository, digest, arm_client.identity.tenant_id))
        except acr.RegistryError as error:
            note = (" The registry's public network access is off, so only its private endpoint answers."
                    if error.kind == "network" and (rows[0].get("pna") or "").lower() == "disabled" else "")
            return jsonify(error=str(error) + note, kind=error.kind, required=error.required, registry_id=registry_id)

    @blueprint.get("/api/vulnerabilities/running")
    def vulnerabilities_running():
        """The image (with its tag) each vulnerable container in one AKS cluster is running, from the pods' specs."""
        cluster_id = _resource_id()
        arm_client = client()
        refs = [f["image"] for f in vulnerabilities.for_resource(arm_client, cluster_id)["findings"] if f["image"].get("container")]
        if not refs:
            return jsonify(containers={}, note="No finding here names a container this console can find in the cluster.")
        try:
            kube_client = kube.client_for(arm_client, cluster_id, settings["aks"])
            return jsonify(containers=vulnerabilities.running_images(kube_client, refs), source=kube_client.source)
        except AccessDenied as error:
            return jsonify(containers={}, error=str(error).splitlines()[0], kind="access", required=error.role,
                           cluster_id=cluster_id)
        except kube.KubeUnavailable as error:
            unreachable = "isn't reachable" in str(error)
            return jsonify(containers={}, error=str(error), kind="network" if unreachable else "access",
                           required="" if unreachable else access_roles.KUBERNETES_ROLE, cluster_id=cluster_id)
        except ArmError as error:
            return jsonify(containers={}, error=str(error).splitlines()[0], kind="other", cluster_id=cluster_id)

    @blueprint.get("/api/vulnerabilities/export")
    def vulnerabilities_export():
        subscriptions, groups = required_scope()
        arm_client = client()
        filters = vuln_filters(request.args)
        found = vulnerabilities.findings(arm_client, subscriptions, groups, filters)
        cards = vulnerabilities.platform(arm_client, subscriptions, groups, settings=settings)
        gaps = vulnerabilities.coverage(arm_client, subscriptions, groups)
        names = sub_names(arm_client)
        s = found["summary"]
        sections = [
            {"heading": f"Resources by priority ({len(found['resources'])})",
             "columns": ["Resource", "Type", "Resource group", "Subscription", "Findings", "High", "Medium", "Low",
                         "Worst CVSS", "With a fix", "Running", "Reachable"],
             "rows": [[r["name"], r["rtype"], r["resourceGroup"], names.get(r["subscriptionId"].lower(), r["subscriptionId"]),
                       r["findings"], r["high"], r["medium"], r["low"], r["maxCvss"], r["fixable"],
                       "yes" if r["live"] else "", ", ".join(r["exposure"])] for r in found["resources"]]},
            {"heading": f"Software ({len(found['software'])})",
             "columns": ["Software", "Resources", "Findings", "High", "Worst CVSS", "Fixed in", "Types"],
             "rows": [[r["software"], r["resources"], r["findings"], r["high"], r["maxCvss"], ", ".join(r["fixedIn"]),
                       ", ".join(r["types"])] for r in found["software"]]},
        ]
        for card in cards:
            sections.append({"heading": card["title"], "note": card.get("note") or card.get("error") or "",
                             "columns": ["Status", "Resource", "Type", "Resource group", "Detail"], "status_column": 0,
                             "rows": [[i["status"], i["name"], i["display_type"], i["resource_group"], i["detail"]]
                                      for i in card["items"]]})
        sections.append({"heading": "Not scanned for vulnerabilities", "columns": ["Machine", "Resource group", "Subscription"],
                         "note": "; ".join(f"{p['label']} is off in {len(p['subscriptions'])} subscription(s)"
                                           for p in gaps["plans_off"]),
                         "rows": [[m["name"], m["resource_group"], names.get(m["subscription_id"], m["subscription_id"])]
                                  for m in gaps["machines"]]})
        return export_table({
            "title": "Vulnerabilities",
            "subtitle": f"{s['findings']} open findings on {s['resources']} resources (High {s['high']}, Medium "
                        f"{s['medium']}, Low {s['low']}; {s['fixable']} with a fix), from Microsoft Defender for Cloud, plus "
                        "platform checks. Read-only, with your own access.",
            "sections": sections})
