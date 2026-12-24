"""The Flask front end. `create_blueprint` is what a hosting app mounts;
`create_local_app` wraps it with the `az login` credential and a loopback guard."""
import hmac
import logging
import re
import secrets
import subprocess
import threading
from pathlib import Path
from urllib.parse import urlsplit

from flask import Blueprint, Flask, abort, g, jsonify, redirect, request
from werkzeug.exceptions import HTTPException

from ..core import eventlog, jobs
from ..core.arm import AccessDenied, ArmClient, ArmError, Throttled, WriteBlocked
from ..core.credentials import AzureCliTokenProvider, CredentialError
from ..core.localfiles import private_dir, read_private_text, write_private_text
from ..signin import AzLogin, SignInError, accounts as signin_accounts_read, logout as signin_logout
from .console import Console
from .routes import FEATURES
from .shared import HERE, SCRIPTS

__all__ = ["SCRIPTS", "create_blueprint", "create_local_app", "launch_url"]
logger = logging.getLogger(__name__)

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CROSS_SITE = {"cross-site", "same-site"}  # same-site includes another port on 127.0.0.1
LOCAL_OPEN_PATHS = ("/static/", "/integrations/servicenow/callback")
# The audit's kind for each action: change (settings, connections, keychain, lists), sensitive (a read about people or
# secrets); every other POST starts a read. Client errors are logged as errors, not as actions.
AUDIT_CHANGES = {"settings_save", "settings_reload", "integrations_servicenow", "integrations_monitors",
                 "integrations_move_legacy", "integrations_secret", "servicenow_sign_in", "watchlist_add",
                 "watchlist_remove", "alerts_save", "alerts_acknowledge", "alerts_snooze", "alerts_dismiss",
                 "saved_scopes_save", "open_with_save", "saved_scopes_move_legacy", "cache_clear", "path_link_save",
                 "signin_start", "signin_cancel", "signout"}
AUDIT_SENSITIVE = {"access_user", "access_app", "access_app_permissions", "secrets_scan", "secrets_tenant_apps", "access_audit_start"}
AUDIT_SKIP = {"client_errors"}


def refuse_other_sites(api_prefix):
    """Only the page itself calls the API: another site's request (a form, a link, a page on another port) is refused,
    whatever cookie the browser would send with it; actions take JSON only, which a plain form can't send."""
    if request.path.startswith(api_prefix) and request.headers.get("Sec-Fetch-Site") in CROSS_SITE:
        abort(403, "The console's API answers only its own page.")
    if request.method not in SAFE_METHODS:
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            abort(403, "The console's API answers only its own page.")
        if not request.is_json:
            abort(415, "Send JSON.")


def create_blueprint(client_for, settings, url_prefix="", config_file=None, start_alerts=False, alert_session_ttl=None, *,
                     authorize):
    """`authorize()` is the host's own check of the caller, run before every request: None lets it through, a
    response refuses it (required: the blueprint has no sign-in of its own). `client_for(tenant_id)` returns an
    ArmClient for the current viewer and tenant. `settings` is
    updated in place when the Settings tab saves, so every request sees the current values. `start_alerts` runs
    alert rules in the background from now on (local: the default sign-in's too); `alert_session_ttl` (seconds,
    hosted) stops a viewer's rules once their page stops asking, since their delegated token is gone with it."""
    if not callable(authorize):
        raise TypeError("create_blueprint needs authorize=: the host's check of the caller (None lets a request through).")
    blueprint = Blueprint("healthconsole", __name__, url_prefix=url_prefix,
                          template_folder=str(HERE / "templates"),
                          static_folder=str(HERE / "static"))

    @blueprint.before_request
    def caller_checked():
        refuse_other_sites(f"{url_prefix}/api/")
        return authorize()

    console = Console(client_for, settings, url_prefix, config_file, start_alerts, alert_session_ttl)
    blueprint.alert_runner = console.alert_runner
    add_error_handlers(blueprint, console.who)

    @blueprint.after_request
    def audit_action(response):
        action = (request.endpoint or "").rsplit(".", 1)[-1]
        if request.method not in SAFE_METHODS and request.path.startswith(f"{url_prefix}/api/") and action not in AUDIT_SKIP:
            name, user_id = console.who()
            eventlog.audit(action, kind="change" if action in AUDIT_CHANGES else "sensitive" if action in AUDIT_SENSITIVE
                           else "read", outcome=response.status_code, user=name, user_id=user_id,
                           detail=g.get("audit_detail"))
        return response

    if start_alerts:
        console.start_alert_rules()
    for feature in FEATURES:
        feature.register(blueprint, console)
    return blueprint


def add_error_handlers(blueprint, who):
    """Every failure reaches the page as JSON with a `kind` it can act on; `who()` names the viewer in the log."""

    @blueprint.errorhandler(CredentialError)
    def credential_error(error):
        return jsonify(error=str(error), kind="credential", reason=getattr(error, "reason", "signed_out"),
                       command=getattr(error, "command", "az login")), 401

    @blueprint.errorhandler(AccessDenied)
    def access_denied(error):
        return jsonify(error=str(error), kind="access", **error.to_dict()), 403

    @blueprint.errorhandler(Throttled)
    def throttled(error):
        return jsonify(error=str(error), kind="throttled", retry_after=error.retry_after), 429

    @blueprint.errorhandler(jobs.TooManyJobs)
    def too_many_jobs(error):
        return jsonify(error=str(error), kind="busy"), 429

    @blueprint.errorhandler(WriteBlocked)
    def write_blocked(error):
        return jsonify(error=str(error), kind="blocked"), 500

    @blueprint.errorhandler(ArmError)
    def arm_error(error):
        return jsonify(error=str(error), kind="azure"), 502

    @blueprint.errorhandler(HTTPException)
    def request_error(error):
        """`abort(400, "why")` reaches the page as that reason, not Flask's HTML page."""
        return jsonify(error=error.description, kind="request"), error.code

    @blueprint.errorhandler(Exception)
    def unexpected(error):
        """A bug in the console, not an answer from Azure: logged with an ID the page shows."""
        name, user_id = who()
        error_id = eventlog.record_error(str(error), source="server", error=error, user=name, user_id=user_id,
                                         context={"method": request.method, "path": request.path})
        logger.error("unexpected error on %s %s", request.method, request.path, exc_info=error, extra={"recorded": True})
        where = f" Error ID {error_id}: Settings → Logs has the details." if error_id else ""
        return jsonify(error=f"Something went wrong inside the console (not in Azure).{where}", kind="internal",
                       error_id=error_id), 500


def add_signin(app, login):
    """Local only: the page's Sign in buttons run `az login` through `login`. A hosted app never calls this, so it has no
    /api/signin and the page hides the buttons."""

    @app.get("/api/signin")
    def signin_state():
        return jsonify(available=True, **login.state())

    @app.post("/api/signin")
    def signin_start():
        body = request.get_json(silent=True) or {}
        try:
            return jsonify(available=True, **login.start(str(body.get("tenant") or "").strip() or None,
                                                         body.get("device_code") is True))
        except SignInError as error:
            return jsonify(error=str(error)), 400

    @app.post("/api/signin/cancel")
    def signin_cancel():
        return jsonify(available=True, **login.cancel())

    @app.get("/api/signin/accounts")
    def signin_accounts():
        try:
            return jsonify(tenants=signin_accounts_read())
        except (SignInError, ValueError, OSError, subprocess.SubprocessError) as error:
            return jsonify(tenants=[], error=str(error)[:300])

    @app.post("/api/signout")
    def signout():
        body = request.get_json(silent=True) or {}
        try:
            signin_logout(str(body.get("username") or "").strip())
        except (SignInError, OSError, subprocess.SubprocessError) as error:
            return jsonify(error=str(error)[:300]), 400
        login.refresh_clients()
        return jsonify(ok=True)


LAUNCH_HEADER = "X-AHC-Key"
LAUNCH_COOKIE = "ahc_key"  # 1.1.x kept the key in a cookie; a browser still holding it is handed the key once
NO_KEY_TEXT = ("Open the console from the address azure-health-console printed when it started: it carries a key, so "
               "only your browser can use it. Once opened that way, this address keeps working in this browser.")


LAUNCH_KEY_SHAPE = re.compile(r"^[A-Za-z0-9_-]{32,128}$")


def _launch_key(path):
    """This user's key: read from `path`, or made and saved there the first time. Only a private regular file of this
    user's in a folder only they can write is trusted; anything else is replaced. Unsaveable: a key for this start."""
    try:
        private_dir(path.parent)
        key = read_private_text(path).strip()
        if LAUNCH_KEY_SHAPE.match(key):
            return key
    except OSError:
        pass
    key = secrets.token_urlsafe(32)
    try:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            path.unlink()
        write_private_text(path, key)
    except OSError:
        pass
    return key


def launch_url(app, port):
    """The address to open: the key is in the fragment, which the browser never sends; the page keeps it and cleans
    the address."""
    return f"http://127.0.0.1:{port}/#key={app.config['AHC_LAUNCH_KEY']}"


def create_local_app(settings, port, config_file=None, start_alerts=False):
    app = Flask(__name__)
    clients = {}
    lock = threading.Lock()

    def client_for(tenant_id):
        key = (tenant_id or settings.get("default_tenant") or "").lower()
        with lock:
            if key not in clients:
                clients[key] = ArmClient(AzureCliTokenProvider(tenant_id=key or None))
            return clients[key]

    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    # Only a page holding this key (from `launch_url`, once) can use the console, not another user or program on
    # 127.0.0.1. Kept in a private file so bookmarks survive restarts; the page sends it as `LAUNCH_HEADER`.
    launch_key = _launch_key(Path(settings["cache_dir"]).expanduser() / "launch-key")
    app.config["AHC_LAUNCH_KEY"] = launch_key

    @app.before_request
    def launch_key_holder():
        # Blocks DNS rebinding: a page elsewhere can't reach this server under another name.
        if request.host not in allowed_hosts:
            abort(403)
        if hmac.compare_digest(request.headers.get(LAUNCH_HEADER, ""), launch_key):
            refuse_other_sites("/api/")  # the sign-in routes are the app's own, not the blueprint's
            return None
        if request.path == "/":
            if hmac.compare_digest(request.cookies.get(LAUNCH_COOKIE, ""), launch_key):
                response = redirect(f"/#key={launch_key}")
                response.delete_cookie(LAUNCH_COOKIE, path="/")
                return response
            return None  # the page carries no data; without a key its first call gets the message below
        if request.method == "GET" and request.path.startswith(LOCAL_OPEN_PATHS):
            return None  # static files; ServiceNow's sign-in comes back here and is checked by its one-time state
        if request.path.startswith("/api/"):  # another program or browser without the key: worth knowing
            eventlog.audit("no_launch_key", kind="refused", outcome=401, detail={"path": request.path})
        return jsonify(error=NO_KEY_TEXT, kind="launch-key"), 401

    @app.after_request
    def audit_signin(response):
        if request.method == "POST" and request.endpoint in ("signin_start", "signin_cancel", "signout"):
            eventlog.audit(request.endpoint, kind="change", outcome=response.status_code)
        return response

    add_signin(app, AzLogin(on_success=lambda: [c.refresh() for c in list(clients.values())]))
    app.register_blueprint(create_blueprint(client_for, settings, config_file=config_file, start_alerts=start_alerts,
                                            authorize=lambda: None))  # every request already passed launch_key_holder
    return app
