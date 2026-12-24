"""A SQL database's deadlocks, blocking, timeouts and errors from its logs in a workspace (AzureDiagnostics): which
apps, lock modes and error numbers; never query text, and values in error messages are hidden."""
import re
import xml.etree.ElementTree as ElementTree

from ..model import CRITICAL, WARNING
from .details_parts import ago, fact, moment, workspace_rows
from .scale_rules import plural

CATEGORIES = {"errors", "deadlocks", "blocks", "timeouts", "alllogs"}
DEADLOCKS_SHOWN, ERRORS_SHOWN = 10, 20
# column_ifexists first: a workspace keeps a column of its own until it has 500, then puts the rest in AdditionalFields.
QUERY = f"""let d = AzureDiagnostics | where Category in ('Errors', 'Deadlocks', 'Blocks', 'Timeouts')
    | extend a = parse_json(AdditionalFields), hour = TimeGenerated > ago(1h);
union
 (d | where Category == 'Errors'
    | extend code = toint(coalesce(column_ifexists('error_number_d', real(null)), todouble(a.error_number))),
        sev = toint(coalesce(column_ifexists('Severity', int(null)), toint(a.severity)))
    | summarize n = count(), recent = countif(hour), seen = max(TimeGenerated), msg = take_any(substring(Message, 0, 300))
        by what = 'error', code, sev | top {ERRORS_SHOWN} by n),
 (d | where Category == 'Blocks'
    | extend mode = coalesce(column_ifexists('lock_mode_s', ''), tostring(a.lock_mode)),
        us = coalesce(column_ifexists('duration_d', real(null)), todouble(a.duration))
    | summarize n = count(), recent = countif(hour), seen = max(TimeGenerated), longest = max(us) by what = 'block', mode),
 (d | where Category == 'Timeouts'
    | extend q = coalesce(column_ifexists('query_hash_s', ''), tostring(a.query_hash))
    | summarize n = count(), recent = countif(hour), seen = max(TimeGenerated), distinct = dcount(q) by what = 'timeout'),
 (d | where Category == 'Deadlocks' | summarize n = count(), recent = countif(hour), seen = max(TimeGenerated) by what = 'deadlocks'),
 (d | where Category == 'Deadlocks' | top {DEADLOCKS_SHOWN} by TimeGenerated
    | project what = 'deadlock', seen = TimeGenerated, xml = coalesce(column_ifexists('deadlock_xml_s', ''), tostring(a.deadlock_xml)))"""
# Errors that say the database itself is in trouble: (what it means, colour while seen in the last hour).
SERIOUS = {1205: ("chosen to fail in a deadlock", WARNING), 1222: ("waited too long for a lock", WARNING),
           40501: ("service busy: Azure throttled it", WARNING), 40613: ("database not available", CRITICAL),
           40197: ("Azure failed the request (retry)", WARNING), 10928: ("worker or session limit reached", CRITICAL),
           10929: ("resource limit reached", CRITICAL), 9002: ("transaction log full: writes fail", CRITICAL),
           1105: ("out of space: writes fail", CRITICAL), 1132: ("elastic pool out of space", CRITICAL),
           8645: ("waited too long for memory", WARNING), 701: ("not enough memory for the query", WARNING)}
VALUE = re.compile(r"((?:key value is|Truncated value:|value)\s*)(\([^)]*\)|'[^']*')")
NOT_SENT = "the database's diagnostic settings don't send Errors, Deadlocks, Blocks or Timeouts to a workspace"
HIDDEN = {"", "filtered", "unknown"}  # Azure masks names in its deadlock reports


def problems(client, reads):
    """[Deadlocks, blocking and timeouts; Errors] for the last 24 hours."""
    rows, why = workspace_rows(reads, CATEGORIES, QUERY, NOT_SENT)
    if why:
        return [{"title": "Deadlocks, blocking and timeouts", "facts": [why]}]
    by = {}
    for r in rows:
        by.setdefault(r.get("what"), []).append(r)
    return [_locks(by, reads.now), _errors(by.get("error") or [], reads.now)]


def _locks(by, now):
    facts, dead = [], (by.get("deadlocks") or [{}])[0]
    if dead.get("n"):
        facts.append(fact("Deadlocks", f"{dead['n']:,} in 24 h, {dead.get('recent') or 0:,} in the last hour"))
    blocks = by.get("block") or []
    if blocks:
        n, recent = sum(b.get("n") or 0 for b in blocks), sum(b.get("recent") or 0 for b in blocks)
        worst = max(blocks, key=lambda b: b.get("longest") or 0)
        facts.append(fact("Blocking", f"{n:,} reports in 24 h, {recent:,} in the last hour; longest "
                          f"{(worst.get('longest') or 0) / 1e6:,.0f} s ({_mode(worst.get('mode'))})", WARNING if recent else None))
    for t in by.get("timeout") or []:
        facts.append(fact("Timeouts", f"{t.get('n') or 0:,} in 24 h across {plural(t.get('distinct') or 0, 'query', 'queries')}, "
                          f"{t.get('recent') or 0:,} in the last hour", WARNING if t.get("recent") else None))
    if not facts:
        facts.append(fact("Deadlocks, blocking, timeouts", "none in its logs for 24 h"))
    rows = [_deadlock(d, now) for d in by.get("deadlock") or []]
    rows = [r for r in rows if r]
    return {"title": "Deadlocks, blocking and timeouts", "facts": facts, "note": (
        "From the database's logs in its workspace. A deadlock: two requests each held what the other needed, so SQL "
        "failed one (error 1205). Blocking: a request waited over the blocked-process threshold for another's lock. "
        "Timeouts: the client gave up waiting."), "table": {
        "columns": ["When", "Chosen to fail", "The other side", "Isolation", "Locked"], "rows": rows} if rows else None}


def _mode(mode):
    return {"S": "shared lock", "X": "exclusive lock", "U": "update lock", "IX": "intent exclusive lock",
            "IS": "intent shared lock", "Sch-M": "schema lock"}.get(mode or "", f"lock {mode}" if mode else "lock")


def _deadlock(row, now):
    """[when, victim, other side, isolation, locked objects] from Azure's deadlock report; None when unreadable."""
    text = row.get("xml") or ""
    if not text or "<!DOCTYPE" in text or "<!ENTITY" in text:
        return None
    try:
        root = ElementTree.fromstring(text)
    except ElementTree.ParseError:
        return None
    victims = {v.get("id") for v in root.iter("victimProcess")}
    processes = list(root.iter("process"))
    victim = [_side(p) for p in processes if p.get("id") in victims]
    other = [_side(p) for p in processes if p.get("id") not in victims]
    objects = sorted({o for e in root.iter() for o in [_named(e.get("objectname"))] if o})
    isolation = sorted({(p.get("isolationlevel") or "").split(" (")[0] for p in processes} - {""})
    return [ago(moment(row.get("seen")), now), "; ".join(victim) or None, "; ".join(other) or None,
            ", ".join(isolation) or None, ", ".join(objects) or "names hidden by Azure"]


def _side(process):
    """"python3.12, UPDATE, shared lock": the app, what it was doing and the lock it waited for."""
    return ", ".join(x for x in (_named(process.get("clientapp")), process.get("transactionname"),
                                 _mode(process.get("lockMode"))) if x)


def _named(value):
    return None if (value or "").lower() in HIDDEN else value


def _errors(rows, now):
    facts = []
    for r in rows:
        means = SERIOUS.get(r.get("code"))
        if means and r.get("recent"):
            facts.append(fact(f"Error {r['code']}", f"{means[0]}: {r['recent']:,} in the last hour, {r.get('n') or 0:,} in 24 h",
                              means[1]))
    if not facts:
        facts.append(fact("Errors", f"{sum(r.get('n') or 0 for r in rows):,} in 24 h; none that say the database is "
                          "in trouble in the last hour" if rows else "none in its logs for 24 h"))
    table = [[str(r.get("code") or ""), (SERIOUS.get(r.get("code")) or ("",))[0] or _hide_values(r.get("msg")),
              r.get("sev"), f"{r.get('n') or 0:,}", f"{r.get('recent') or 0:,}", ago(moment(r.get("seen")), now)]
             for r in sorted(rows, key=lambda r: -(r.get("n") or 0))]
    return {"title": "Errors", "facts": facts, "note": (
        "Errors SQL returned to apps, by number, from its logs. Most come from the app's own queries (a wrong column, "
        "a duplicate key) and are the app team's to fix; the ones that say the database is in trouble are coloured "
        "while they happen. Values in messages are hidden." if rows else None), "table": {
        "columns": ["Error", "Means", "Severity", "Times (24 h)", "Last hour", "Last"], "rows": table} if table else None}


def _hide_values(message):
    return VALUE.sub(r"\1(hidden)", " ".join((message or "").split()))[:160] or None
