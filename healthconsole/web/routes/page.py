"""The page, the session and the console's own state: its routes, registered on the console's blueprint by `create_blueprint`."""
import threading
import time
from operator import attrgetter

from flask import abort, jsonify, make_response, render_template, request, url_for

from ...core import cache, cost, personas, report
from ...core import audit_store, diagram, pypi_stats, summary_history
from ...core import eventlog
from ...core.clouds import ACTIVE
from ... import __version__
from ..shared import CLIENT_ERRORS_PER_MINUTE, HERE, SCRIPTS


def register(blueprint, shared):
    (app_roles_path, audit_path, client, client_for, config_file, cost_store_of, live, scope_payload,
     settings, summary_path, tenant_of, vaults_path, who) = attrgetter(
        "app_roles_path", "audit_path", "client", "client_for", "config_file", "cost_store_of", "live",
        "scope_payload", "settings", "summary_path", "tenant_of", "vaults_path", "who")(shared)

    client_error_times, client_error_lock = [], threading.Lock()

    @blueprint.post("/api/client-errors")
    def client_errors():
        """An error in the page itself (its JavaScript), which only the browser sees; a few a minute at most."""
        now = time.monotonic()
        with client_error_lock:
            client_error_times[:] = [t for t in client_error_times if now - t < 60]
            if len(client_error_times) >= CLIENT_ERRORS_PER_MINUTE:
                return jsonify(error_id=None, dropped=True), 202
            client_error_times.append(now)
        body = request.get_json(silent=True) or {}
        name, user_id = who()
        error_id = eventlog.record_error(str(body.get("message") or "")[:2000], source="page", user=name, user_id=user_id,
                                         context={k: str(body.get(k) or "")[:500] for k in ("where", "view", "line")},
                                         stack=str(body.get("stack") or "")[:6000])
        return jsonify(error_id=error_id), 202

    @blueprint.get("/api/logs")
    def logs_view():
        """This machine's log: errors, actions, or requests sent grouped. Locally one person sees it all."""
        kind = request.args.get("kind", "errors")
        if kind not in eventlog.KINDS:
            abort(400, f"kind must be one of {list(eventlog.KINDS)}")
        days = min(max(int(request.args.get("days") or 1), 1), settings["logs"]["keep_days"])
        return jsonify(enabled=eventlog.enabled(), folder=str(eventlog.folder() or settings["logs"]["dir"]),
                       keep_days=settings["logs"]["keep_days"], kind=kind, days=days,
                       rows=eventlog.read(kind, days=days))

    def asset(name):
        # The file's change time in its URL, so a browser never keeps an old copy after an update.
        return url_for("healthconsole.static", filename=name, v=int((HERE / "static" / name).stat().st_mtime))

    # The print tab is a blob: page, which inherits this policy: its one script is allowed too.
    page_csp = (f"script-src 'self' {diagram.script_hash(report.PRINT_JS)}; "
                "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")

    @blueprint.get("/")
    def index():
        response = make_response(render_template("index.html", asset=asset, scripts=SCRIPTS, portal=f"https://{ACTIVE['portal']}"))
        response.headers["Content-Security-Policy"] = page_csp
        return response

    @blueprint.get("/api/session")
    def session():
        """Who the Azure CLI is signed in as right now (its default tenant), read fresh from the CLI each time, so
        the page notices `az logout` / `az login` made in another terminal."""
        default = client_for(None)
        refresh_tokens = getattr(getattr(default, "token_provider", None), "refresh", None)
        if refresh_tokens:
            refresh_tokens()
        identity = default.identity
        tenant, _ = tenant_of(default)
        return jsonify(tenant_id=identity.tenant_id, tenant_name=tenant.get("name") or identity.tenant_id,
                       object_id=identity.object_id, name=identity.name)

    @blueprint.get("/api/context")
    def context():
        arm_client = client()
        if request.args.get("verify") == "1":
            # The page just loaded: ask the CLI again, so `az logout` or a new `az login` takes effect now.
            refresh_tokens = getattr(getattr(arm_client, "token_provider", None), "refresh", None)
            if refresh_tokens:
                refresh_tokens()
        identity = arm_client.identity
        tenant, tenants = tenant_of(arm_client)
        return jsonify(
            identity={"name": identity.name, "tenant_id": identity.tenant_id},
            tenants=tenants,
            **scope_payload(tenant),
            graph=settings["graph"],
            triage_refresh_minutes=settings["triage"]["auto_refresh_minutes"],
            triage_aks_pod_check=settings["triage"]["aks_pod_check"],
            summary=settings["summary"],
            page=settings["page"],
            config_path=str(config_file),
            watchlist_path=str(live["watchlist"].path),
            version=__version__,
        )

    @blueprint.get("/api/about/pypi")
    def about_pypi():  # public download counts, read when About opens; nothing about the viewer is sent
        return jsonify(pypi_stats.read(refresh=request.args.get("refresh") == "1"))

    @blueprint.get("/api/update")
    def update_check():  # a newer release on PyPI? Nothing about the viewer is sent
        return jsonify(pypi_stats.update(__version__, settings["updates"]["check"], refresh=request.args.get("refresh") == "1"))

    @blueprint.get("/api/personas")
    def persona_list():
        """The built-in personas with the config file's changes, and the one Settings opens with (`persona`; empty
        leaves it to the viewer's browser)."""
        return jsonify(personas=personas.merged(settings.get("personas")), default=personas.DEFAULT,
                       configured=settings.get("persona") or "", summary_cards=list(personas.SUMMARY))

    @blueprint.post("/api/cache/clear")
    def cache_clear():
        """The account menu's Clear cached data: your stored costs (memory and disk) and every answer kept in memory
        for your access. Nothing in Azure changes."""
        arm_client = client()
        for kind in cost.COST_TYPES:
            cost_store_of(arm_client, kind).clear()
        summary_history.clear(summary_path(arm_client))
        audit_store.clear(audit_path(arm_client))
        app_roles_path(arm_client).unlink(missing_ok=True)
        vaults_path(arm_client).unlink(missing_ok=True)
        cleared = cache.forget_access_bound()
        return jsonify(ok=True, cleared=["stored costs", "Summary's history", "saved access audits", "apps' roles",
                                         "Key Vault lists", *cleared])

    @blueprint.post("/api/refresh")
    def refresh():
        client().refresh()
        cleared = cache.forget_access_bound()  # PIM, Graph, inventory, integrations, Kubernetes clients, reused jobs...
        return jsonify(ok=True, cleared=cleared)
