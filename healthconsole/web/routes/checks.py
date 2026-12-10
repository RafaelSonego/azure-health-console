"""Checks: triage, snapshots, readiness and the diagram: its routes, registered on the console's blueprint by `create_blueprint`."""
import io
from operator import attrgetter

from flask import abort, jsonify, request, send_file

from ...core import checks, jobs, readiness, report, snapshot, triage
from ...core import diagram
from ...core.discovery import DiscoveryOptions
from ...core.health import HealthOptions
from ..shared import MAX_DEPTH


def register(blueprint, shared):
    (_job, client, export_table, live, owner, required_scope, runner, settings, start_job, sub_names) = attrgetter(
        "_job", "client", "export_table", "live", "owner", "required_scope", "runner", "settings",
        "start_job", "sub_names")(shared)

    @blueprint.get("/api/triage")
    def triage_view():
        subscriptions, groups = required_scope()
        options = {**settings["health"], **settings["triage"], **settings["network"], **settings["security"]}
        return jsonify(triage.triage(client(), subscriptions, options, groups))

    @blueprint.post("/api/checks")
    def start_check():
        body = request.get_json(silent=True) or {}
        only_id = str(body.get("id") or "")
        if only_id:  # one cluster, from its own page: its resource group is the scope
            parts = only_id.lower().split("/")
            if len(parts) < 9 or parts[1] != "subscriptions":
                abort(400, "id must be an AKS cluster's resource ID")
            body = {**body, "subscriptions": [parts[2]], "groups": [f"{parts[2]}/{parts[4]}"], "filtered": True}
        subscriptions, groups = required_scope(body)
        arm_client = client()
        if body.get("check") != "aks":
            abort(400, "check must be 'aks' (Key Vault expiry is the Secrets tab: /api/secrets)")
        work = lambda bound, progress, publish: checks.aks_fleet(  # noqa: E731
            bound, subscriptions, groups, bool(body.get("detectors")), progress, only_id or None,
            settings["aks"]["leftover_hours"], settings["aks"])
        return jsonify(job_id=start_job(arm_client, work, kind="aks-one" if only_id else "aks", replace=True)), 202

    @blueprint.get("/api/checks/<job_id>")
    def check_status(job_id):
        job = _job(job_id)
        return jsonify(status=job["status"], phase=job["phase"], error=job["error"], credential=job.get("credential"),
                       result=job["result"] if job["status"] == "done" else None, partial=job["partial"])

    @blueprint.post("/api/readiness")
    def start_readiness():
        """The pre-peak readiness report, as a job; poll it at /api/checks/<job_id>."""
        body = request.get_json(silent=True) or {}
        subscriptions, groups = required_scope(body)
        try:
            peak_end = readiness.parse_peak_end(body.get("peak_end"))
        except ValueError as error:
            abort(400, str(error))
        options = {**settings["health"], **settings["network"],
                   "secret_scan_max_vaults": settings["triage"]["secret_scan_max_vaults"]}
        deep, include_secrets = bool(body.get("deep", True)), bool(body.get("include_secrets"))
        work = lambda bound, progress, publish: readiness.run(  # noqa: E731
            bound, subscriptions, options, peak_end, groups, deep, include_secrets, settings["aks"], progress)
        purpose = body.get("purpose") or "view"  # Summary's quick run must not cancel the Readiness page's
        if purpose not in ("view", "summary"):
            abort(400, "purpose must be view or summary.")
        return jsonify(job_id=start_job(client(), work, kind=f"readiness:{purpose}", replace=True)), 202

    @blueprint.get("/api/readiness/<job_id>/export")
    def readiness_export(job_id):
        job = _job(job_id)
        if job["status"] != jobs.DONE:
            abort(409, "The report isn't finished yet.")
        doc = readiness.to_doc(job["result"], sub_names(client()), request.args.get("healthy", "1") == "1")
        return export_table(doc)

    @blueprint.post("/api/snapshots")
    def start_snapshot():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or not (body.get("resource_id") or body.get("resource_group")):
            abort(400, "resource_id or resource_group (\"<subscription-id>/<name>\") is required")
        arm_client = client()
        graph = dict(settings["graph"])
        if body.get("depth") is not None:
            graph["depth"] = max(0, min(int(body["depth"]), MAX_DEPTH))
        if body.get("inbound") is not None:
            graph["inbound"] = bool(body["inbound"])
        options = DiscoveryOptions(**graph)
        health_options = HealthOptions(**settings["health"], aks_leftover_hours=settings["aks"]["leftover_hours"])
        if body.get("resource_group"):
            subscription_id, _, group = body["resource_group"].partition("/")
            if not subscription_id or not group:
                abort(400, "resource_group must be \"<subscription-id>/<name>\"")
            work = lambda bound, progress, publish: snapshot.build_group(  # noqa: E731
                bound, subscription_id, group, options, health_options, live["profiles"], progress, publish)
        else:
            resource_id = body["resource_id"]
            work = lambda bound, progress, publish: snapshot.build(  # noqa: E731
                bound, resource_id, options, health_options, live["profiles"], progress, publish)
        # One check at a time per person: starting another cancels the one still running.
        return jsonify(job_id=start_job(arm_client, work, kind="snapshot", replace=True)), 202

    @blueprint.post("/api/jobs/<job_id>/cancel")
    def cancel_job(job_id):
        job = runner.cancel(job_id, owner(client()))
        if not job:
            abort(404)
        return jsonify(status=job["status"])

    @blueprint.get("/api/snapshots/<job_id>")
    def snapshot_status(job_id):
        job = _job(job_id)
        payload = {"status": job["status"], "phase": job["phase"], "error": job["error"], "credential": job.get("credential")}
        if job["status"] == jobs.DONE:
            payload["snapshot"] = job["result"].to_dict()
        elif job["partial"] is not None:
            payload["partial"] = job["partial"].to_dict()
        return jsonify(payload)

    @blueprint.get("/api/snapshots/<job_id>/export")
    def export(job_id):
        job = _job(job_id)
        if job["status"] != "done":
            abort(409, "The snapshot isn't finished yet.")
        fmt = request.args.get("format", "md")
        if fmt not in report.FORMATS:
            abort(400, f"format must be one of {report.FORMATS}")
        content = report.render(job["result"], fmt, settings.get("pdf_font"))
        return send_file(io.BytesIO(content), as_attachment=True,
                         download_name=report.filename(job["result"], fmt),
                         mimetype="application/pdf" if fmt == "pdf" else "text/markdown")

    @blueprint.post("/api/diagram")
    def diagram_svg():
        """The diagram of the snapshot the page holds (a kept check can outlive its job). Rendering only: no Azure call."""
        body = request.get_json(silent=True) or {}
        snap = body.get("snapshot")
        if not isinstance(snap, dict) or not isinstance(snap.get("nodes"), list) or not isinstance(snap.get("edges"), list):
            abort(400, "A snapshot with nodes and edges is required.")
        title = str(body.get("title") or snap.get("title") or "Diagram")[:200]
        try:
            svg = diagram.render_svg(snap, bool(body.get("show_all")), title)
        except (KeyError, TypeError, AttributeError):
            abort(400, "The snapshot isn't one this console made.")
        return svg, 200, {"Content-Type": "image/svg+xml; charset=utf-8"}

    @blueprint.get("/api/snapshots/<job_id>/print")
    def printable(job_id):
        """The report as a page to print or "Save as PDF" from the browser; no PDF library involved."""
        job = _job(job_id)
        if job["status"] != "done":
            abort(409, "The snapshot isn't finished yet.")
        return report.to_html(job["result"], printable=True)
