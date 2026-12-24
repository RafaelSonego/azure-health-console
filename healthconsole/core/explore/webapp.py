"""An App Service app's Details (web or function app) for an incident, from what Reader can see: its state and
settings, which custom domain breaks when its certificate expires, what was deployed lately and whether instances
pass the health check. Runtime end of life is on Security and the Vulnerabilities tab; failed requests on Investigate."""
import json
import re
from datetime import datetime, timezone

from .. import vulnerabilities
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import Reads, ago, expiry_fact, fact, moment
from .logic_app_details import standard

DEPLOYS_SHOWN = 3
# App Service's deployment status codes (Kudu's DeployStatus).
DEPLOY_STATUS = {0: "waiting", 1: "building", 2: "deploying", 3: "failed", 4: "succeeded"}
FAILED = 3
HOST_TIMEOUT_SECONDS = 10  # live, 60 apps: median 0.8 s, p90 6.5 s, one at 30 s
SUPPORTED_MAJOR = 4  # Functions runtime and extension bundle: Microsoft supports 4.x only
FUNCTIONS_SHOWN = 40
UNREAD = {"unread": True}


def sections(client, row, tolerant, eol_days=vulnerabilities.EOL_WARN_DAYS):
    """Details sections for one app (details_parts.Reads): config, bindings, deployments and slots GETs, one
    Resource Graph query for the domains' certificates, one metric when a health check path is set."""
    reads, props = Reads(client, row, tolerant), row.get("properties") or {}
    function_app = "functionapp" in (row.get("kind") or "")
    running = props.get("state") == "Running"
    children = ("config/web", "hostNameBindings", "deployments", "slots") + (("instances",) if running else ()) \
        + (("functions",) if function_app else ())
    asked = [lambda c=c: reads.get(f"{row['id']}/{c}") for c in children]
    if function_app and running:
        asked.append(lambda: reads.get(f"{row['id']}/host/default/properties/status", unreadable=UNREAD,
                                       timeout=HOST_TIMEOUT_SECONDS))
    answers = dict(zip(children + (("host",) if function_app and running else ()), reads.all(*asked)))
    config = answers["config/web"].get("properties") or {}
    runtime = _runtime(client, tolerant, config, eol_days)
    instances = [_instances(answers["instances"].get("value"))] if running else []
    out = [{"title": "App", "facts": _app(row, props, config, runtime) + instances + _health(reads, config)}]
    if "host" in answers:
        out.append(_host(answers["host"]))
    bindings, deploys, slots = (answers[c] for c in ("hostNameBindings", "deployments", "slots"))
    domains = _domains(client, tolerant, bindings.get("value") or [])
    if domains:
        out.append(domains)
    out.append(_deployments(deploys.get("value") or [], reads.now))
    slots = slots.get("value") or []
    if slots:
        out.append({"title": "Deployment slots", "facts": [
            fact(s.get("name", "").split("/")[-1], (s.get("properties") or {}).get("state")) for s in slots]})
    if function_app:
        out.append(_functions(answers["functions"].get("value") or []))
    if "workflowapp" in (row.get("kind") or ""):
        out.append(standard(reads, row))
    return out


def _runtime(client, tolerant, config, eol_days):
    """The runtime judged as the Vulnerabilities tab judges it (Azure's runtime list): past or near end of life."""
    name = config.get("linuxFxVersion") or config.get("windowsFxVersion") or config.get("netFrameworkVersion")
    if not name:
        return fact("Runtime", None)
    stacks = tolerant(lambda: vulnerabilities.runtime_stacks(client), {})
    verdict = vulnerabilities.judge_runtime(name, "linux" if config.get("linuxFxVersion") else "windows", stacks,
                                            datetime.now(timezone.utc).date(), eol_days) if stacks else None
    return fact("Runtime", verdict[1] if verdict else name, verdict[0] if verdict else None)


def _app(row, props, config, runtime):
    state, available = props.get("state"), props.get("availabilityState")
    facts = [fact("State", state, (HEALTHY if state == "Running" else WARNING) if state else None),
             fact("Availability", available, (HEALTHY if available == "Normal" else WARNING) if available else None),
             fact("Usage state", props.get("usageState"), CRITICAL if props.get("usageState") == "Exceeded" else None),
             fact("Default host", props.get("defaultHostName")),
             fact("HTTPS only", props.get("httpsOnly"))]
    if not config:
        return facts
    always_on, path = config.get("alwaysOn"), config.get("healthCheckPath")
    return facts + [
        runtime,
        fact("Always On", always_on, WARNING if always_on is False and "functionapp" not in (row.get("kind") or "")
             else None, setting=True),
        fact("Health check path", path or "not set", None if path else WARNING, setting=True),
        fact("Pre-warmed instances", config.get("preWarmedInstanceCount")),
        fact("Minimum elastic instances", config.get("minimumElasticInstanceCount"))]


def _health(reads, config):
    """Each instance's lowest health check result in the last hour (100% = every check passed)."""
    if not config.get("healthCheckPath"):
        return []
    lowest = {s["label"]: min(v for _, v in s["points"] if v is not None)
              for s in reads.series("HealthCheckStatus", "Minimum", "PT5M", "Instance eq '*'")
              if any(v is not None for _, v in s["points"])}
    if not lowest:
        return [fact("Health check, last hour", "no data")]
    failing = {name: value for name, value in lowest.items() if value < 100}
    if not failing:
        return [fact("Health check, last hour", f"every instance passed ({len(lowest)})", HEALTHY)]
    worst = min(failing.values())
    return [fact("Health check, last hour", f"{len(failing)} of {len(lowest)} instances failed checks, lowest "
                 f"{worst:g}% ({min(failing, key=failing.get)})", CRITICAL if worst == 0 else WARNING)]


def _domains(client, tolerant, bindings):
    """Custom domains (not *.azurewebsites.net) with the certificate each one serves and when it expires."""
    custom = [{**(b.get("properties") or {}), "domain": b.get("name", "").split("/")[-1]} for b in bindings
              if not b.get("name", "").lower().endswith(".azurewebsites.net")]
    if not custom:
        return None
    certs = tolerant(lambda: certificates(client, [p.get("thumbprint") for p in custom]), {})
    return {"title": f"Custom domains ({len(custom)})", "facts": [domain_fact(p, certs) for p in custom], "note": (
        "The certificate each domain serves: yellow under 30 days, red under 7 (once it expires, browsers refuse the "
        "site). A managed certificate renews by itself; one from Key Vault is renewed there and App Service picks it "
        "up within a day.")}


def certificates(client, thumbprints, subscriptions=None):
    """{thumbprint, upper case: its App Service certificate's subject, expiry, managed, Key Vault} in one query."""
    thumbs = sorted({t.upper() for t in thumbprints if t})
    if not thumbs:
        return {}
    return {c["thumb"].upper(): c for c in client.query(
        "Resources | where type =~ 'microsoft.web/certificates'"
        f" | where toupper(tostring(properties.thumbprint)) in ({', '.join(json.dumps(t) for t in thumbs)})"
        " | project thumb = tostring(properties.thumbprint), subject = tostring(properties.subjectName),"
        " expires = tostring(properties.expirationDate),"
        " managed = isnotempty(properties.canonicalName), keyVault = tostring(properties.keyVaultId)",
        subscriptions=subscriptions)}


def domain_fact(binding, certs):
    """A custom domain's certificate as Details shows it: `binding` has domain, thumbprint, sslState."""
    name = binding["domain"]
    if not binding.get("thumbprint") or binding.get("sslState") in (None, "Disabled"):
        return fact(name, "no certificate: HTTPS to this name shows a browser warning", WARNING)
    cert = certs.get(binding["thumbprint"].upper())
    if not cert:
        return fact(name, f"certificate {binding['thumbprint'][:8]}… not found in scope: its expiry can't be read")
    if cert.get("managed") and not _expired(cert):
        return fact(name, f"managed certificate: renews by itself (expires {str(cert.get('expires'))[:10]})", HEALTHY)
    source = f"from Key Vault {cert['keyVault'].rsplit('/', 1)[-1]}, " if cert.get("keyVault") else ""
    names = [n.strip() for n in (cert.get("subject") or "").split(",") if n.strip()]
    covers = (names[0] + (f" +{len(names) - 1} more" if len(names) > 1 else "")) if names else "an unnamed subject"
    return expiry_fact(name, cert.get("expires"), prefix=f"certificate for {covers}, {source}expires ")


def _expired(cert):
    found = moment(cert.get("expires"))
    return found is not None and found <= datetime.now(timezone.utc)


def _started(deploy):
    return moment((deploy.get("properties") or {}).get("start_time"))


def _deployments(found, now):
    """The last few deployments, newest first: when, how it went, what deployed it and which one is live."""
    recent = sorted(found, key=lambda d: _started(d) or now.min.replace(tzinfo=now.tzinfo), reverse=True)
    recent = recent[:DEPLOYS_SHOWN]
    if not recent:
        return {"title": "Last deployments", "facts": [fact("Deployments", "none recorded by App Service")], "note": (
            "Container images, run-from-package URLs and some pipelines deploy without App Service recording it.")}
    facts = []
    for i, deploy in enumerate(recent):
        props = deploy.get("properties") or {}
        status, by = props.get("status"), props.get("deployer") or props.get("author")
        text = DEPLOY_STATUS.get(status, str(status)) + (f", by {by}" if by and by != "N/A" else "") + (
            ", live now" if props.get("active") else "")
        started = _started(deploy)
        facts.append(fact(ago(started, now) if started else "unknown time", text,
                          WARNING if status == FAILED and i == 0 else None))
    return {"title": "Last deployments", "facts": facts, "note": (
        "Newest first. A failed one leaves the previous deployment running.")}


def _instances(found):
    """How many instances run now, and in which zones when Azure says; their state is mostly UNKNOWN, so not shown."""
    if found is None:
        return fact("Instances now", None)
    zones = sorted({str((i.get("properties") or {}).get("physicalZone")) for i in found
                    if (i.get("properties") or {}).get("physicalZone")})
    return fact("Instances now", f"{len(found)}" + (f" (zones {', '.join(zones)})" if zones else ""))


HOST_STATES = {  # the Functions host's own state, which the app's Running doesn't show
    "running": ("running", HEALTHY),
    "error": ("in error: no function runs", CRITICAL),
    "offline": ("offline: the app is taken offline, no function runs", WARNING),
    "stopped": ("stopped: no function runs", WARNING),
    "stopping": ("stopping", WARNING),
    "default": ("not started yet: it starts on the next request or trigger", None),
    "starting": ("starting", None),
    "initialized": ("started, not running functions yet", None)}


def _major(version):
    found = re.match(r"\s*\[?\s*(\d+)", str(version or ""))
    return int(found.group(1)) if found else None


def _supported(label, version, what):
    """A version fact, yellow (a setting) below SUPPORTED_MAJOR, which Microsoft no longer supports."""
    major = _major(version)
    if major is None or major >= SUPPORTED_MAJOR:
        return fact(label, version)
    return fact(label, f"{version}: {what} {major}.x is out of support, move to {SUPPORTED_MAJOR}.x", WARNING,
                setting=True)


def _host(answer):
    """The Functions host inside the app: its state with Azure's errors, the runtime and the extension bundle."""
    note = ("The host runs the functions inside the app. Azure can report the app as Running while its host is in "
            "error, and then no function runs.")
    if answer is UNREAD or not answer:
        return {"title": "Functions host", "note": note, "facts": [fact(
            "Host state", f"Azure didn't answer within {HOST_TIMEOUT_SECONDS} s (the host may be starting); Refresh asks again")]}
    props = answer.get("properties") or {}
    state = str(props.get("state") or "")
    text, status = HOST_STATES.get(state.lower(), (state or None, None))
    errors = [str(e).strip()[:300] for e in props.get("errors") or [] if str(e).strip()]
    facts = [fact("Host state", f"{text}. Azure says: {errors[0]}" if errors and status == CRITICAL else text, status)]
    facts += [fact("Error", e) for e in errors[1 if status == CRITICAL else 0:3]]
    bundle = props.get("extensionBundle") or {}
    facts += [_supported("Functions runtime", props.get("version"), "runtime"),
              _supported("Extension bundle", bundle.get("version"), "bundle") if bundle else
              fact("Extension bundle", "not used (extensions come with the app)")]
    return {"title": "Functions host", "note": note, "facts": facts}


DURABLE = {"orchestrationtrigger": "orchestrator", "activitytrigger": "activity", "entitytrigger": "entity"}
AUTH = {"anonymous": "no key needed", "function": "needs a function key", "admin": "needs the admin key"}


SETTING_REF = re.compile(r"\s*%([^%]+)%\s*")  # a binding value kept in an app setting: %NAME%


def _named(value):
    """A binding value, or the app setting it comes from (%NAME%): Reader can't see app settings."""
    found = SETTING_REF.fullmatch(str(value or ""))
    return f"named in app setting {found.group(1)}" if found else (value or "?")


def _schedule(text):
    """A timer's NCRONTAB schedule in words for the common shapes, else as written."""
    found = SETTING_REF.fullmatch(str(text or ""))
    if found:
        return f"the schedule in app setting {found.group(1)}"
    parts = str(text or "").split()
    if len(parts) == 6 and parts[0] == "0" and parts[3:] == ["*", "*", "*"]:
        minute, hour = parts[1], parts[2]
        if minute.startswith("*/") and hour == "*":
            return f"every {minute[2:]} minutes"
        if minute == "0" and hour == "*":
            return "every hour"
        if minute == "0" and hour.startswith("*/"):
            return f"every {hour[2:]} hours"
        if minute.isdigit() and hour.isdigit():
            return f"every day at {int(hour):02d}:{int(minute):02d}"
    if re.fullmatch(r"\d{1,2}:\d\d:\d\d", str(text or "")):
        return f"every {text}"
    return text or "?"


def _trigger(bindings):
    """(trigger type in lower case, what starts the function in words) from its bindings."""
    found = next((b for b in bindings if str(b.get("direction", "")).lower() == "in"
                  and str(b.get("type", "")).lower().endswith("trigger")), None)
    if not found:
        return "", "no trigger listed"
    kind = str(found.get("type")).lower()
    if kind == "httptrigger":
        methods = ", ".join(str(m).upper() for m in found.get("methods") or []) or "any method"
        level = str(found.get("authLevel") or "function").lower()
        return kind, f"HTTP {methods}, {AUTH.get(level, level)}"
    if kind == "timertrigger":
        return kind, f"timer: {_schedule(found.get('schedule'))}"
    if kind == "servicebustrigger":
        if found.get("queueName"):
            return kind, f"Service Bus queue {_named(found.get('queueName'))}"
        return kind, (f"Service Bus topic {_named(found.get('topicName'))}, "
                      f"subscription {_named(found.get('subscriptionName'))}")
    words = {"eventhubtrigger": lambda b: f"Event Hub {_named(b.get('eventHubName'))}",
             "queuetrigger": lambda b: f"storage queue {_named(b.get('queueName'))}",
             "blobtrigger": lambda b: f"new or changed blobs in {_named(b.get('path'))}",
             "eventgridtrigger": lambda b: "Event Grid events",
             "cosmosdbtrigger": lambda b: f"changes in Cosmos DB {_named(b.get('databaseName'))}/"
                                          f"{_named(b.get('containerName') or b.get('collectionName'))}"}
    if kind in words:
        return kind, words[kind](found)
    return kind, DURABLE.get(kind, re.sub(r"trigger$", "", str(found.get("type")), flags=re.I) + " trigger")


def _functions(functions):
    """Each function with what starts it; Durable Functions' orchestrators, activities and entities counted in one
    line (a disabled one still listed), disabled ones yellow."""
    facts, durable = [], {}
    for f in functions:
        props = f.get("properties") or {}
        kind, words = _trigger((props.get("config") or {}).get("bindings") or [])
        disabled = props.get("isDisabled")
        if kind in DURABLE and not disabled:
            durable[DURABLE[kind]] = durable.get(DURABLE[kind], 0) + 1
            continue
        text = ("disabled" + (f" ({words})" if kind else "")) if disabled else words
        facts.append(fact(f.get("name", "").split("/")[-1], text, WARNING if disabled else None))
    shown = facts[:FUNCTIONS_SHOWN]
    if durable:
        shown.insert(0, fact("Durable Functions", ", ".join(
            f"{n} {name if n == 1 else {'activity': 'activities', 'entity': 'entities'}.get(name, name + 's')}"
            for name, n in sorted(durable.items()))))
    note = "What starts each function. Timer schedules are in UTC unless the app sets WEBSITE_TIME_ZONE."
    if len(facts) > FUNCTIONS_SHOWN:
        note += f" The first {FUNCTIONS_SHOWN} of {len(facts)} are listed."
    return {"title": f"Functions ({len(functions)})", "facts": shown, "note": note}
