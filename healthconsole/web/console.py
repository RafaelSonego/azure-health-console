"""What every feature's routes share: the viewer's client, jobs, scope arguments, files kept per viewer, settings and
connections. One per blueprint; routes/ take what they need from it by name."""
import io
import threading
from functools import partial
from pathlib import Path

from flask import abort, jsonify, request, send_file

from ..core import alerts, config, cost, inventory, jobs, profiles, tables
from ..core import access_audit, app_roles, audit_store, keyvault_store, integrations, investigate, summary_history
from ..core import eventlog
from ..core import watchlist
from ..core.watchlist import Watchlist
from ..core.cache import TtlCache
from ..core.discovery import DiscoveryOptions
from ..core.explore import workload_names
from ..core.health import HealthOptions
from ..core.integrations import monitors
from .alert_records import monitor_records, servicenow_records
from .shared import SECRET_CACHE_SECONDS


class Console:
    def __init__(self, client_for, settings, url_prefix, config_file, start_alerts, alert_session_ttl):
        self.client_for, self.settings, self.url_prefix, self.start_alerts = client_for, settings, url_prefix, start_alerts
        self.config_file = Path(config_file).expanduser() if config_file else config.path()
        self.runner = jobs.JobRunner()
        # A running or finished job per viewer and scope, reused for a while instead of starting the same work again.
        self.reused_jobs = TtlCache("reused jobs", SECRET_CACHE_SECONDS)
        self.live = {}
        self.reload_live()
        self.alert_runner = alerts.AlertRunner(session_ttl=alert_session_ttl,
                                               history_hours=lambda: settings["alerts"]["history_hours"])

    def reload_live(self):
        self.live["profiles"] = profiles.load(self.settings.get("profiles_dir"))
        self.live["watchlist"] = Watchlist(self.settings["watchlist_file"])

    # ---------------------------------------------------------------- the viewer and their jobs

    def client(self):
        """The viewer's client; with `fresh=1` (a Refresh button) one that skips the request cache."""
        arm_client = self.client_for(request.args.get("tenant") or (request.get_json(silent=True) or {}).get("tenant"))
        return arm_client.fresh() if request.args.get("fresh") == "1" and hasattr(arm_client, "fresh") else arm_client

    @staticmethod
    def owner(arm_client):
        identity = arm_client.identity
        return f"{identity.tenant_id}/{identity.object_id}"

    def who(self):
        """(name, id) of the person behind this request, for the log; ("", "") when signed out."""
        try:
            arm_client = self.client()
            return arm_client.identity.name, self.owner(arm_client)
        except Exception:  # signed out, or no tenant yet: the event is still written
            return "", ""

    def start_job(self, arm_client, work, kind=None, replace=False):
        """`work(client, progress, publish)` gets a client bound to the job, so cancelling the job
        stops its Azure calls; `replace` cancels the owner's running job of the same kind."""
        cancel = threading.Event()
        bound = arm_client.bound(cancel) if hasattr(arm_client, "bound") else arm_client
        return self.runner.start(self.owner(arm_client), lambda progress, publish: work(bound, progress, publish),
                                 kind=kind, replace=replace, cancel=cancel)

    def reusable_job(self, key, arm_client):
        job_id = self.reused_jobs.get(key)
        job = job_id and self.runner.get(job_id, self.owner(arm_client))
        return job_id if job and job["status"] in (jobs.RUNNING, jobs.DONE) else None

    def _job(self, job_id):
        job = self.runner.get(job_id, self.owner(self.client()))
        if not job:
            abort(404)
        return job

    def tenant_of(self, arm_client):
        tenant_id = arm_client.identity.tenant_id
        tenants = inventory.list_tenants(arm_client)
        return next((t for t in tenants if t["id"] == tenant_id), {"id": tenant_id}), tenants

    def sub_names(self, arm_client):
        return {sub["id"]: sub["name"] for sub in inventory.list_subscriptions(arm_client)}

    # ---------------------------------------------------------------- scope

    @staticmethod
    def scope_args(source):
        """Subscriptions and optional tag-filtered resource groups ("sub/rg") from a request."""
        subscriptions = [s.lower() for s in source.getlist("subscription")] if hasattr(source, "getlist") \
            else [s.lower() for s in source.get("subscriptions") or []]
        groups = source.getlist("group") if hasattr(source, "getlist") else source.get("groups")
        filtered = (source.get("filtered") in ("1", True)) if hasattr(source, "get") else False
        return subscriptions, (groups if filtered else None)

    def required_scope(self, source=None, why=""):
        """`scope_args` of this request's query (or `source`, a JSON body), refused (400) without a subscription."""
        subscriptions, groups = self.scope_args(request.args if source is None else source)
        if not subscriptions:
            abort(400, f"Pick at least one subscription{why}.")
        return subscriptions, groups

    def scope_payload(self, tenant):
        """Saved scopes (old favourites last, as `legacy` ones until moved), what the page opens with, and what's left
        of the old settings for the Move notice."""
        settings = self.settings
        legacy = config.legacy_scope(settings, tenant)
        return {"saved_scopes": config.saved_scopes(settings, tenant), "open_with": config.open_with(settings, tenant),
                "reserved_names": list(config.OPEN_WITH), "scoped_tenants": config.tenants_with_scopes(settings),
                "legacy_scope": {"keys": legacy["keys"], "open_with": legacy["open_with"],
                                 "scopes": [s["name"] for s in legacy["scopes"]]} if legacy else None}

    # ---------------------------------------------------------------- what's kept per viewer, on this machine

    def _kept(self, store, arm_client):
        identity = arm_client.identity
        return store.path_for(self.settings["cache_dir"], identity.tenant_id, identity.object_id)

    def audit_path(self, arm_client):
        return self._kept(audit_store, arm_client)

    def vaults_path(self, arm_client):
        return self._kept(keyvault_store, arm_client)

    def app_roles_path(self, arm_client):
        return self._kept(app_roles, arm_client)

    def summary_path(self, arm_client):
        return self._kept(summary_history, arm_client)

    def stored_app_roles(self, arm_client, provider, progress=None, force=False):
        """Apps' roles across the tenant: the kept snapshot while fresh, else read now (one read at a time)."""
        ignore = list(self.settings["audit"]["ignore_actions"])
        return app_roles.ensure(
            self.app_roles_path(arm_client),
            lambda: app_roles.read(arm_client, provider, lambda c, ids: access_audit.role_levels(c, ids, ignore), ignore, progress),
            self.settings["app_roles"]["refresh_hours"], ignore, force)

    def cost_store_of(self, arm_client, cost_type="actual"):
        return cost.store_for(arm_client, self.settings["cache_dir"], cost_type)

    def watchlist_check(self, arm_client, items, health_options=None, options=None, progress=None):
        settings = self.settings
        health_options = health_options or HealthOptions(**{**settings["health"], "detectors": False, "aks_leftover_hours": settings["aks"]["leftover_hours"]})
        options = options or DiscoveryOptions(**{**settings["graph"], "depth": 0, "inbound": False})
        return watchlist.check(arm_client, items, options, health_options, self.live["profiles"], progress)

    def export_table(self, doc):
        fmt = request.args.get("format", "md")
        if fmt not in tables.FORMATS:
            abort(400, f"format must be one of {tables.FORMATS}")
        mimetypes = {"md": "text/markdown", "csv": "text/csv", "pdf": "application/pdf"}
        return send_file(io.BytesIO(tables.render(doc, fmt, self.settings.get("pdf_font"))), as_attachment=True,
                         download_name=tables.filename(doc, fmt), mimetype=mimetypes[fmt])

    # ---------------------------------------------------------------- alerts (phase 13)

    def alert_source(self, arm_client):
        settings = self.settings
        tenant, _ = self.tenant_of(arm_client)
        tenant_id = arm_client.identity.tenant_id
        return alerts.Source(
            client=arm_client, rules=lambda: config.alert_rules(settings, tenant),
            saved_scope=lambda name: config.find_scope(settings, tenant, name),
            watchlist_items=lambda: self.live["watchlist"].items(tenant_id),
            triage_options=lambda: {**settings["health"], **settings["triage"], **settings["network"], **settings["security"]},
            check_watchlist=lambda bound, items: self.watchlist_check(bound, items),
            servicenow_records=partial(servicenow_records, self), monitor_records=partial(monitor_records, self))

    def start_alert_rules(self):
        """Local: the default sign-in's rules run in the background from now on."""
        def adopt():
            default = self.client_for(None)
            return self.owner(default), self.alert_source(default)
        self.alert_runner.start(adopt)

    # ---------------------------------------------------------------- settings and connections

    def apply_settings(self, new):
        settings = self.settings
        logs_before = dict(settings.get("logs") or {})
        settings.clear()
        settings.update(new)
        self.reload_live()
        if eventlog.enabled() and settings["logs"] != logs_before:  # a new folder or keep_days applies at once
            eventlog.configure(settings["logs"]["dir"], settings["logs"]["keep_days"])

    def tenant_integrations(self, arm_client=None):
        """(tenant, key it's saved under or None, its integrations with monitors bound to it)."""
        tenant, _ = self.tenant_of(arm_client or self.client())
        key, found = config.tenant_integrations(self.settings, tenant)
        return tenant, key, integrations.bind(found, tenant["id"])

    @staticmethod
    def config_error(error):
        return jsonify(error=str(error), kind="config"), 400

    def save_for_tenant(self, writer, *args, tenant=None, **kwargs):
        """Writes this tenant's part of config.yaml with a settings_file function (file, tenant key, …) and applies it.
        Returns the error response when the result wouldn't validate, else None: `return save_for_tenant(…) or …`."""
        tenant = tenant or self.tenant_of(self.client())[0]
        try:
            self.apply_settings(writer(self.config_file, config.tenant_key(self.settings, tenant), *args, **kwargs))
        except config.ConfigError as error:
            return self.config_error(error)
        return None

    def chosen_connection(self, found_in, kind_label):
        """(tenant, the connection named in ?connection=, or None with what to tell the user)."""
        tenant, _, integ = self.tenant_integrations()
        name = request.args.get("connection", "")
        cfg = found_in(integ, name)
        tenant_name = tenant.get("name") or tenant["id"]
        if not name:
            return None, {"available": False, "reason": f"No {kind_label} connection is selected.", "problems": [],
                          "fix": f"Pick one in the Scope bar, or add one in Settings → Integrations for {tenant_name}."}
        if not cfg:
            return None, {"available": False, "reason": f"{tenant_name} has no {kind_label} connection called {name}.",
                          "problems": [], "fix": "Pick another in the Scope bar; it may have been renamed or removed."}
        return cfg, None

    @staticmethod
    def servicenow_unavailable(cfg):
        return integrations.unavailable(cfg["name"], integrations.servicenow_status(cfg)["problems"], cfg["enabled"])

    def chosen_monitor(self):
        monitor, blocked = self.chosen_connection(integrations.find_monitor, "monitoring")
        if not blocked and not monitor.get("enabled"):
            blocked = {"available": False, "reason": f"{monitor['name']} is turned off.", "problems": [],
                       "fix": "Turn it on in Settings → Integrations."}
        return monitor, blocked

    # ---------------------------------------------------------------- request arguments

    @staticmethod
    def cluster_arg(value):
        """The AKS cluster ID a request names; 400 when it isn't one."""
        cluster = (value or "").rstrip("/")
        if not workload_names.CLUSTER_ID.match(cluster):
            abort(400, "cluster must be an AKS cluster ID")
        return cluster

    @staticmethod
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

    def monitor_tool(self):
        """(the Scope bar's monitoring tool as a provider, its capabilities) for this request."""
        monitor, blocked = self.chosen_monitor()
        source = None if blocked else monitors.provider_for(monitor)
        return source, (getattr(source, "capabilities", ()) if source else ())

    @staticmethod
    def cost_type_arg(body=None):
        """The cost type a page asks for: `cost_type` actual (the default) or amortized."""
        try:
            return cost.cost_type_of((body or {}).get("cost_type") if body is not None else request.args.get("cost_type"))
        except ValueError as error:
            abort(400, str(error))

    @staticmethod
    def _resource_id():
        resource_id = request.args.get("id", "")
        if not resource_id.lower().startswith("/subscriptions/") or ".." in resource_id:
            abort(400, "id must be an Azure resource ID")
        return resource_id

    @staticmethod
    def investigate_at(required=True):
        text = request.args.get("at", "")
        if not text and not required:
            return None
        try:
            return investigate.parse_time(text)
        except ValueError as error:
            abort(400, str(error))

    @staticmethod
    def log_spread():
        """Minutes either side of `at` that a pod's logs cover (Investigate 2; an OOM kill 5)."""
        spread = request.args.get("spread", "2")
        if not spread.isdigit() or not 1 <= int(spread) <= 30:
            abort(400, "spread must be 1 to 30 minutes")
        return int(spread)

    @staticmethod
    def investigate_answer(read):
        try:
            return jsonify(read())
        except ValueError as error:
            abort(400, str(error))
