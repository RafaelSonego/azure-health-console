"""What the Details tab's handlers share: a fact as the page draws it, one resource's reads that can fail without
sinking the tab, and Azure timestamps said the way the console says them ("40 min ago", "on 2026-10-01")."""
import contextvars
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from .. import graph
from ..diagnostic_settings import workspace_logs
from ..arm import ArmError
from ..model import CRITICAL, HEALTHY, WARNING
from . import metrics
from .aks import resource_logs
from .keyvault import days_text

CERT_WARN_DAYS, CERT_CRIT_DAYS = 30, 7
LOG_TIMEOUT_SECONDS = 10
GIB = 1024 ** 3
UNREAD = object()
KINDS = {"user": "person", "group": "group", "servicePrincipal": "app"}
# A Service Bus queue's or an event hub's status when it isn't Active.
ENTITY_STATUS_MEANS = {"Disabled": "nothing can send to it or read from it", "SendDisabled": "senders are refused",
                       "ReceiveDisabled": "nothing can read from it"}


def fact(label, value, status=None, setting=False):
    """`setting`: a colour about how it's set up, not something wrong now, so Overview's Needs attention skips it."""
    return {"label": label, "value": "–" if value in (None, "") else value, "status": status,
            **({"setting": True} if setting else {})}


def expiry_fact(label, value, prefix="", warn_days=CERT_WARN_DAYS):
    """An expiry date with how long is left: red under 7 days or expired, yellow under `warn_days` (30)."""
    found = moment(value)
    if found is None:
        return fact(label, f"{prefix}{value}" if value else None)
    days = (found - datetime.now(timezone.utc)).days
    status = CRITICAL if days < CERT_CRIT_DAYS else WARNING if days < warn_days else HEALTHY
    return fact(label, f"{prefix}{str(value)[:10]} ({days_text(days)})", status)


class Reads:
    """A resource's GETs and its last hour of metrics for a Details handler; `tolerant(read, empty)` (details._tolerant)
    names a refused read and returns `empty`, so the rest still shows."""

    def __init__(self, client, row, tolerant, now=None, window=timedelta(hours=1)):
        self.client, self.id, self.tolerant = client, row["id"], tolerant
        self.version, self.now, self.window = client.api_version(row["id"]), now or datetime.now(timezone.utc), window

    def get(self, path, unreadable=None, **params):
        """The answer ({} when there's none); `unreadable` (default {}) when the read was refused or failed."""
        found = self.tolerant(lambda: [self.client.get(path, self.version, tolerate=(400, 404, 409), **params)], None)
        return (found[0] or {}) if found else ({} if unreadable is None else unreadable)

    def query(self, kql):
        """Resource Graph rows, or None when the query was refused or failed (so it isn't read as "none")."""
        found = self.tolerant(lambda: [self.client.query(kql)], None)
        return found[0] if found else None

    def get_all(self, *paths):
        """`get` for each path at once, answers in order."""
        return self.all(*[lambda path=path: self.get(path) for path in paths])

    @staticmethod
    def all(*reads):
        """Each read (a no-argument function) at once, answers in order; each keeps the caller's context (its error
        list), copied here in the caller's thread."""
        with ThreadPoolExecutor(max_workers=len(reads) or 1) as pool:
            return list(pool.map(lambda read: read[0].run(read[1]), [(contextvars.copy_context(), r) for r in reads]))

    def series(self, name, aggregation, grain, metric_filter=None, top=None, resource=None, refused=()):
        """Its series (or a sub-resource's, e.g. `blobServices/default`); each has `dims` ({dimension in lower case, as
        Azure doesn't keep one case: value}) when split. `refused` is returned when the read was refused."""
        target = f"{self.id}/{resource}" if resource else self.id
        found = self.tolerant(lambda: [metrics.read(self.client, target, name, aggregation, self.now - self.window,
                                                    self.now, grain, metric_filter=metric_filter, top=top)[1]], None)
        return found[0] if found else [] if refused == () else refused  # wrapped: no data isn't a refusal

    def list(self, path, max_pages=5, params=None, unreadable=([], False)):
        """(items, whether pages were left) of a list read; `unreadable` when it was refused or failed."""
        found = self.tolerant(lambda: [self.client.get_pages(path, self.version, params, max_pages=max_pages)], None)
        return found[0] if found else unreadable

    def logs(self, query, timespan="P1D"):
        """Rows of a KQL query over the logs it sends to a workspace, or UNREAD when refused or slower than
        LOG_TIMEOUT_SECONDS."""
        found = self.tolerant(lambda: [resource_logs(self.client, self.id, query, timespan,
                                                     timeout=LOG_TIMEOUT_SECONDS)], UNREAD)
        return found if found is UNREAD else found[0]


def unread_fact():
    return fact("Logs", f"not readable within {LOG_TIMEOUT_SECONDS} s, or refused: Refresh asks again")


def workspace_rows(reads, categories, query, not_sent, resources=None):
    """(rows, None), or (None, the fact saying why there are none): logs of `categories` sent from none of `resources`
    (default: the resource itself; no categories: not checked), or the query refused or slower than LOG_TIMEOUT_SECONDS."""
    if categories:
        sent = Reads.all(*[lambda r=r: reads.tolerant(lambda: workspace_logs(reads.client, r, categories), (None, None))[0]
                           for r in resources or [reads.id]])
        if all(s is False for s in sent):
            return None, fact("Logs", f"not sent: {not_sent}")
    rows = reads.logs(query)
    return (None, unread_fact()) if rows is UNREAD else (rows, None)


def log_section(title, found, empty, build):
    """A section from workspace logs: `found` is workspace_rows' answer. Why there are none, else `empty` (a fact) when
    nothing matched, else {"title": title, **build(rows)}. `explains`: the page keeps it with the problem it explains."""
    rows, why = found
    if why or not rows:
        return {"title": title, "explains": True, "facts": [why or empty]}
    return {"title": title, "explains": True, **build(rows)}


def directory_objects(client, object_ids):
    """{object ID: Microsoft Graph's answer, {"deleted": True} on a 404, or None when unreadable}, read side by side."""
    provider, wanted = getattr(client, "token_provider", None), sorted({i for i in object_ids if i})

    def look(object_id):
        try:
            return graph.directory_object(provider, object_id) if provider else None
        except ArmError as error:
            return {"deleted": True} if error.status == 404 else None
        except ValueError:
            return None
    return dict(zip(wanted, Reads.all(*[lambda i=i: look(i) for i in wanted])))


def principal(object_id, who):
    """"Ana (person)", "deleted (<id>)", or the bare ID when Graph couldn't say."""
    if who and who.get("deleted"):
        return f"deleted ({object_id})"
    if not who:
        return object_id
    kind = KINDS.get(who.get("type"), who.get("type"))
    return f"{who.get('name') or object_id} ({kind})" if kind else who.get("name") or object_id


def size_text(used):
    """"640.0 MiB", "16.8 GiB", "100.0 TiB"."""
    if used >= 1024 * GIB:
        return f"{used / (1024 * GIB):,.1f} TiB"
    return f"{used / GIB:,.1f} GiB" if used >= GIB / 10 or not used else f"{used / 1024 ** 2:,.1f} MiB"


def latest(series):
    """{series label: its newest reported value}."""
    out = {}
    for s in series:
        points = [v for _, v in s["points"] if v is not None]
        if points:
            out[s["label"]] = points[-1]
    return out


def total(series):
    return sum(v or 0 for s in series for _, v in s["points"])


def limit_colour(recent, warn_at=80, critical_at=95):
    """A limit's colour from its peak share in the last hour; None without data."""
    return None if recent is None else CRITICAL if recent >= critical_at else WARNING if recent >= warn_at else HEALTHY


def peak(series, since=None):
    """The highest point (from `since` on, when given); None without data."""
    return max((v for s in series for t, v in s["points"] if v is not None and (since is None or _after(t, since))),
               default=None)


def summed(series, since=None):
    """The sum of the points (from `since` on, when given)."""
    return sum(v or 0 for s in series for t, v in s["points"] if since is None or _after(t, since))


def split_counts(series, keys, since, keep_case=False):
    """({(dimension values, lower case): 24 h total}, {...: total from `since`}): Azure spells 5xx and 5XX by metric.
    `keep_case` keeps names as Azure gives them (a pipeline's), for showing."""
    day, recent = {}, {}
    for s in series:
        key = tuple((s["dims"].get(k) or "") if keep_case else (s["dims"].get(k) or "").lower() for k in keys)
        day[key], recent[key] = day.get(key, 0) + summed([s]), recent.get(key, 0) + summed([s], since)
    return day, recent


def newest(series):
    """The newest value reported across `series`; None without data."""
    points = [v for s in series for _, v in s["points"] if v is not None]
    return points[-1] if points else None


def _after(stamp, since):
    found = moment(stamp)
    return found is not None and found >= since


def counted(series, key):
    """[(value of dimension `key`, its total)], largest first, zeros left out."""
    found = {}
    for s in series:
        name = s["dims"].get(key) or s["label"]
        found[name] = found.get(name, 0) + total([s])
    return sorted(((n, v) for n, v in found.items() if v), key=lambda x: (-x[1], x[0]))


def moment(value):
    """An Azure timestamp as an aware datetime; None when missing, unreadable or one of Azure's "never" placeholders
    (year 1, or 1970-01-01 for a Service Bus entity nothing has used)."""
    try:
        found = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if found.year < 2000:
        return None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


def age(moment, now):
    """"40 min", "3 h", "2 days"; None under a minute."""
    minutes = int((now - moment).total_seconds() // 60)
    if minutes < 1:
        return None
    if minutes < 120:
        return f"{minutes} min"
    return f"{minutes // 60} h" if minutes < 48 * 60 else f"{minutes // 1440} days"


def ago(moment, now):
    """"just now", "40 min ago", "12 days ago"; past 60 days the day itself, which reads better than a count."""
    if moment is None:
        return "never"
    if (now - moment).days > 60:
        return f"on {moment.date().isoformat()}"
    text = age(moment, now)
    return f"{text} ago" if text else "just now"
