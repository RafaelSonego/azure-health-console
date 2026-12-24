"""An Azure OpenAI or AI Services account's Details for an incident: its deployments against their models' retirement,
requests and throttling per deployment over 24 hours, who was throttled (its request logs) and how it's set up.
Reads only: never its keys, prompts or answers."""
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, WARNING
from . import openai_logs
from .app_gateway import error_level, threshold_words
from .details_parts import Reads, expiry_fact, fact, limit_colour, newest, peak, split_counts
from .event_hubs import THROTTLED_SHARE
from .scale_rules import plural

KINDS = {"OpenAI", "AIServices"}
SERVICES = {"TextAnalytics": "Language service", "TextTranslation": "Translator", "FormRecognizer": "Document Intelligence",
            "SpeechServices": "Speech", "ComputerVision": "Computer Vision", "ContentSafety": "Content Safety",
            "Face": "Face", "CustomVision.Training": "Custom Vision (training)",
            "CustomVision.Prediction": "Custom Vision (prediction)", "CognitiveServices": "multi-service AI account"}
SHOWN = 5
NEVER = {"NoAutoUpgrade": "it's set not to move to a newer version by itself",
         "Provisioned": "Azure doesn't upgrade a provisioned deployment", "Batch": "Azure doesn't upgrade a batch deployment"}
UPGRADES = {"NoAutoUpgrade": "never by itself", "Provisioned": "never (provisioned)", "Batch": "never (batch)",
            "OnceNewDefaultVersionAvailable": "to each new default version", "OnceCurrentVersionExpired": "when this version retires"}
TROUBLE = {"429", "408", "401", "403"}


def sections(client, row, tolerant, limits, retire_days):
    """Deployments and models, Requests and throttling, Who was throttled or failed, How it's set up."""
    if row.get("kind") not in KINDS:
        return [_what_it_is(row.get("kind"))]
    day = Reads(client, row, tolerant, window=timedelta(hours=24))
    hour = Reads(client, row, tolerant, now=day.now)
    hour_start = day.now - timedelta(hours=1)
    deployments, models, codes, tokens, provisioned, latency, projects = Reads.all(
        lambda: day.list(f"{row['id']}/deployments")[0],
        lambda: day.list(f"{row['id']}/models")[0],
        lambda: day.series("ModelRequests", "Total", "PT5M", "StatusCode eq '*' and ModelDeploymentName eq '*'", 100,
                           refused=None),
        lambda: hour.series("TotalTokens", "Total", "PT1M", "ModelDeploymentName eq '*'", 50),
        lambda: day.series("AzureOpenAIProvisionedManagedUtilizationV2", "Maximum", "PT5M", "ModelDeploymentName eq '*'", 20),
        lambda: day.series("AzureOpenAITimeToResponse", "Average", "PT1H"),
        lambda: day.list(f"{row['id']}/projects")[0] if row.get("kind") == "AIServices" else [])
    by_code, recent = split_counts(codes or [], ("modeldeploymentname", "statuscode"), hour_start)
    calls = None if codes is None else split_counts(codes, ("modeldeploymentname",), hour_start)[0]
    out = [_deployments(deployments, models, retire_days, calls),
           _requests(by_code, recent, deployments, tokens, provisioned, latency, hour_start, limits)]
    if any(n for (_, code), n in by_code.items() if code in TROUBLE or code.startswith("5")):
        out.append(openai_logs.refused(client, day))
    return out + [_setup(row, projects)]


def findings(deployments, models, retire_days, calls):
    """Its deployments' red and yellow lines, as Details shows them (the Triage card's)."""
    return [f for f in _deployments(deployments, models, retire_days, calls)["facts"] if f["status"] in (CRITICAL, WARNING)]


def _what_it_is(kind):
    """Another AI service, whatever its name says: why there are no deployments to show."""
    name = f"{SERVICES[kind]} ({kind})" if kind in SERVICES else kind or "not given by Azure"
    return {"title": "What it is", "facts": [fact("What it is", f"{name}: not an Azure OpenAI account, so it has no model "
                                                                "deployments to retire or throttle")]}


def _deployments(deployments, models, retire_days, calls):
    """Each deployment's state and its model's retirement for its deployment type; problems as lines, each with its
    calls in 24 h (`calls` by lower-case deployment name; None when the metric was refused)."""
    known = {(m.get("name"), m.get("version")): m for m in models}
    facts, rows = [], []
    for d in deployments:
        p, sku = d.get("properties") or {}, (d.get("sku") or {}).get("name")
        model = p.get("model") or {}
        name, label = f"{model.get('name')} {model.get('version')}", f"Deployment {d.get('name')}"
        used = _calls_words(calls, d.get("name"))
        found = known.get((model.get("name"), model.get("version")))
        retires = _retires(found, sku)
        state = p.get("provisioningState")
        if state == "Disabled":
            facts.append(fact(label, (f"{name} was retired: Azure disabled the deployment and calls to it fail" if not found
                                      else "disabled by Azure: calls to it fail") + used, CRITICAL))
        elif state == "Failed":
            facts.append(fact(label, "its last change failed", CRITICAL))
        elif retires:
            facts += _retiring(label, name, retires, _upgrade(p, sku), retire_days, used)
        rows.append(((0 if state in ("Disabled", "Failed") else 1, retires or "~"), [
            d.get("name"), name, sku, _capacity(d), state, _retire_text(retires, found, state),
            UPGRADES.get(_upgrade(p, sku), _upgrade(p, sku)), p.get("raiPolicyName") or "Azure's default"]))
    if not deployments:
        return {"title": "Deployments and models", "facts": [fact("Deployments", "none: nothing can be called on it yet")]}
    return {"title": "Deployments and models", "facts": facts or [fact(
        "Deployments", f"{plural(len(deployments), 'deployment')}, none retired or retiring within {retire_days} days", HEALTHY)],
        "note": "From Azure. A model version retires on a date Azure sets for each deployment type; then Azure disables "
                f"the deployment and calls fail. Yellow within {retire_days} days (Settings → Thresholds → Vulnerabilities) and "
                "red within 7 when it won't move to a newer version by itself: set not to, or provisioned or batch (Azure "
                "never upgrades those); one set to upgrade is listed without colour, as Azure moves it that day. Each "
                "line says how often it was called in 24 h: if nothing calls it, its retirement breaks nothing.",
        "table": {"columns": ["Deployment", "Model", "Type", "Capacity", "State", "Retires", "Upgrades", "Content filter"],
                  "rows": [r for _, r in sorted(rows, key=lambda x: x[0])]}}


def _retiring(label, name, retires, upgrade, retire_days, used):
    """Within `retire_days`: coloured when it won't move by itself, otherwise said without colour (Azure moves it)."""
    when = expiry_fact(label, retires, warn_days=retire_days)
    if when["status"] in (HEALTHY, None):
        return []
    if upgrade in NEVER:
        return [{**when, "retires": retires,
                 "value": f"{name} retires {when['value']}; calls fail from that date: {NEVER[upgrade]}{used}"}]
    return [{**when, "status": None, "value": f"{name} retires {when['value']}; Azure moves it to the default version "
             f"that day ({UPGRADES.get(upgrade, upgrade)}): calls keep working, on a newer model{used}"}]


def _upgrade(props, sku):
    """Its upgrade setting, or Provisioned/Batch: Azure never upgrades those, whatever the setting says."""
    kind = next((k for k in ("Provisioned", "Batch") if k in (sku or "")), None)
    return kind or props.get("versionUpgradeOption")


def _calls_words(calls, deployment):
    if calls is None:
        return ""
    n = calls.get(((deployment or "").lower(),), 0)
    return f"; {plural(f'{round(n):,}', 'call')} in the last 24 h" if n else "; no calls in the last 24 h"


def _retires(found, sku):
    """The model version's retirement for this deployment type, else for the model; None when Azure set none."""
    if not found:
        return None
    for s in found.get("skus") or []:
        if s.get("name") == sku and s.get("deprecationDate"):
            return s["deprecationDate"]
    return (found.get("deprecation") or {}).get("inference")


def _retire_text(retires, found, state):
    if state == "Disabled" and not found:
        return "retired"
    return expiry_fact("", retires)["value"] if retires else "not announced"


def _capacity(d):
    limits = {(r.get("key"), r.get("renewalPeriod")): r.get("count") for r in (d.get("properties") or {}).get("rateLimits") or []}
    if limits.get(("token", 60)):
        return f"{limits[('token', 60)]:,.0f} tokens a minute"
    sku = d.get("sku") or {}
    return f"{sku.get('capacity')} PTU" if "Provisioned" in (sku.get("name") or "") else str(sku.get("capacity") or "") or None


def _token_limit(d):
    return next((r.get("count") for r in (d.get("properties") or {}).get("rateLimits") or []
                 if r.get("key") == "token" and r.get("renewalPeriod") == 60), None)


def _requests(by_code, recent, deployments, tokens, provisioned, latency, hour_start, limits):
    all_day, all_hour = sum(by_code.values()), sum(recent.values())
    if not all_day:
        return {"title": "Requests and throttling", "facts": [fact("Requests", "none in 24 h")]}
    facts = [fact("Requests", f"{all_day:,.0f} in 24 h, {all_hour:,.0f} in the last hour")]
    facts += _throttled(by_code, recent)
    errors = sum(n for (_, c), n in by_code.items() if c.startswith("5"))
    errors_hour = sum(n for (_, c), n in recent.items() if c.startswith("5"))
    facts.append(fact("Server errors (5xx)", f"{errors_hour:,.0f} in the last hour, {errors:,.0f} in 24 h",
                      error_level(errors_hour, all_hour, limits) if errors_hour else None) if errors else
                 fact("Server errors (5xx)", "none in 24 h", HEALTHY))
    refused = sum(n for (_, c), n in by_code.items() if c in ("401", "403"))
    if refused:
        facts.append(fact("Refused (401, 403)", f"{refused:,.0f} in 24 h: a wrong key or token, no role, or the network rules"))
    facts += _token_use(deployments, tokens) + _provisioned(provisioned, hour_start)
    took = newest(latency)
    if took is not None and all_hour:
        facts.append(fact("Average time to answer, last hour", f"{took:,.0f} ms"))
    return {"title": "Requests and throttling", "facts": facts, "note": (
        f"From Azure Monitor over 24 hours. A deployment is yellow when {THROTTLED_SHARE}% or more of its requests in the "
        "last hour were throttled (Azure's SDKs retry a few), and when its busiest minute used 80% of its tokens a "
        f"minute (red from 95%), or a provisioned one 80% of its capacity. A 5xx is {threshold_words(limits)}.")}


def _throttled(by_code, recent):
    """One line per deployment throttled in the last hour past THROTTLED_SHARE, else one uncoloured 24 h line."""
    deployments = {d for d, _ in by_code}
    facts = []
    for dep in sorted(deployments):
        hour_total = sum(n for (d, _), n in recent.items() if d == dep)
        hour_429, day_429 = recent.get((dep, "429"), 0), by_code.get((dep, "429"), 0)
        if hour_429 and hour_429 * 100 / hour_total >= THROTTLED_SHARE:
            facts.append(fact(f"Throttled, {dep}", f"{hour_429:,.0f} of {hour_total:,.0f} requests in the last hour "
                              f"({hour_429 * 100 / hour_total:.0f}%), {day_429:,.0f} in 24 h", WARNING))
    day_429 = sum(n for (_, c), n in by_code.items() if c == "429")
    if not facts and day_429:
        facts.append(fact("Throttled (429)", f"{sum(n for (_, c), n in recent.items() if c == '429'):,.0f} in the last "
                          f"hour, {day_429:,.0f} in 24 h"))
    return facts


def _token_use(deployments, tokens):
    """Each deployment's busiest minute in the last hour against its tokens a minute, busiest first."""
    limit_of = {(d.get("name") or "").lower(): _token_limit(d) for d in deployments}
    used = []
    for s in tokens:
        dep = s["dims"].get("modeldeploymentname") or s["label"]
        top, limit = peak([s]), limit_of.get((dep or "").lower())
        if top and limit:
            used.append((top * 100 / limit, dep, top, limit))
    return [fact(f"Tokens a minute, {dep}", f"busiest minute {top:,.0f} of its {limit:,.0f} ({share:.0f}%) in the last hour",
                 limit_colour(share)) for share, dep, top, limit in sorted(used, reverse=True)[:SHOWN]]


def _provisioned(series, hour_start):
    out = []
    for s in series:
        dep, top = s["dims"].get("modeldeploymentname") or s["label"], peak([s], hour_start)
        if top is not None:
            out.append(fact(f"Provisioned use, {dep}", f"busiest 5 minutes {top:.0f}% in the last hour, {peak([s]) or 0:.0f}% "
                            "over 24 h (at 100% requests are throttled)", limit_colour(top)))
    return out


def _setup(row, projects):
    props = row.get("properties") or {}
    facts = [fact("Key access", "off: callers sign in with Entra ID" if props.get("disableLocalAuth") else
                  "on: anyone holding one of its keys can call it, and the logs can't say who",
                  None if props.get("disableLocalAuth") else WARNING, setting=not props.get("disableLocalAuth"))]
    if props.get("customSubDomainName"):
        facts.append(fact("Address", f"{props['customSubDomainName']} (its own name, needed for Entra ID sign-in)"))
    if row.get("kind") == "AIServices":
        names = sorted(p.get("name", "").split("/")[-1] for p in projects)
        facts.append(fact("Foundry projects", f"{len(names)}: {', '.join(names[:10])}" + (", …" if len(names) > 10 else "")
                          if names else "none"))
    return {"title": "How it's set up", "facts": facts, "note": (
        "From its settings. Key access on is yellow as how it's set up: a key can't be traced to a person or app. Its "
        "keys are never read. Each deployment's content filter is in the Deployments table.")}

