"""What a storage account holds, from Reader's management view (names, settings and counts, never data): containers
and who can read them anonymously, file shares against their quota, queues and the messages waiting in them."""
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import GIB, Reads, fact, moment, size_text

FULL_WARN, FULL = 80, 100  # % of a share's quota; at 100 writes fail
SHARE_STATS = 50  # shares whose usage is read, one read each
SHOWN = 100
ANONYMOUS = {"Blob": "blobs, by their address", "Container": "blobs, and the list of them"}


def sections(reads, row):
    """Containers, File shares and Queues, each only when the account has some; reads side by side."""
    rid = row["id"]
    (containers, more_containers), (shares, more_shares), (queues, more_queues), messages = Reads.all(
        lambda: reads.list(f"{rid}/blobServices/default/containers"),
        lambda: reads.list(f"{rid}/fileServices/default/shares"),
        lambda: reads.list(f"{rid}/queueServices/default/queues"),
        lambda: reads.series("QueueMessageCount", "Average", "PT1H", resource="queueServices/default"))
    stats = Reads.all(*[lambda s=s: reads.get(s["id"], params={"$expand": "stats"}) for s in shares[:SHARE_STATS]])
    allows = (row.get("properties") or {}).get("allowBlobPublicAccess")
    out = []
    if containers:
        out.append(_containers(containers, more_containers, allows, reads.now))
    if shares:
        out.append(_shares(shares, stats, more_shares))
    waiting = [v for s in messages for _, v in s["points"] if v is not None]
    if queues or any(waiting):
        out.append(_queues(queues, more_queues, waiting))
    return out


def _more(items, more):
    return f"{len(items):,}+" if more else f"{len(items):,}"


def _containers(items, more, allows, now):
    """Each container: who can read it without signing in (only when the account allows it), and whether it's locked."""
    def anonymous(props):
        level = props.get("publicAccess") or "None"
        if level == "None":
            return "no"
        return f"yes: {ANONYMOUS.get(level, level)}" if allows else "no (the account turns anonymous access off)"
    rows = [(c.get("name"), c.get("properties") or {}) for c in items]
    open_ = [name for name, props in rows if allows and (props.get("publicAccess") or "None") != "None"]
    facts = [fact("Anyone on the internet can read", ", ".join(open_), WARNING, setting=True)] if open_ else []
    return {"title": f"Containers ({_more(items, more)})", "facts": facts, "note": (
        "Anyone can read: a container set to public access, on an account that allows it, is open without a key or "
        "sign-in. Locked: a legal hold or an immutability policy stops changes and deletes."), "table": {
        "columns": ["Container", "Anyone can read", "Locked", "Last changed"],
        "rows": [[name, anonymous(props), _locked(props), _day(props.get("lastModifiedTime"))]
                 for name, props in rows[:SHOWN]]}}


def _locked(props):
    found = [words for key, words in (("hasLegalHold", "legal hold"), ("hasImmutabilityPolicy", "immutability policy"))
             if props.get(key)]
    return ", ".join(found) or "no"


def _day(value):
    found = moment(value)
    return found.strftime("%Y-%m-%d") if found else None


def _shares(items, stats, more):
    """Each share's use against its quota: yellow from 80%, red when full (writes fail)."""
    facts, rows = [], []
    for share, read in zip(items, stats + [{}] * (len(items) - len(stats))):
        props, used = share.get("properties") or {}, (read.get("properties") or {}).get("shareUsageBytes")
        quota = props.get("shareQuota")
        pct = used / (quota * GIB) * 100 if used is not None and quota else None
        colour = None if pct is None else CRITICAL if pct >= FULL else WARNING if pct >= FULL_WARN else None
        if colour:
            facts.append(fact(share.get("name"), f"{size_text(used)} of {quota:,} GiB ({pct:.0f}%): writes fail when it's "
                                                 "full", colour))
        rows.append([share.get("name"), size_text(used) if used is not None else "not read",
                     f"{quota:,} GiB" if quota else None, f"{pct:.0f}%" if pct is not None else None,
                     props.get("accessTier"), props.get("enabledProtocols")])
    if not facts and any(r[3] for r in rows):
        facts.append(fact("Space", f"every share read has room (under {FULL_WARN}% of its quota)", HEALTHY))
    unread = len(items) - min(len(items), SHARE_STATS)
    return {"title": f"File shares ({_more(items, more)})", "facts": facts, "note": (
        f"Use against each share's quota: yellow from {FULL_WARN}%, red when full."
        + (f" Usage is read for the first {SHARE_STATS}; {unread:,} more aren't." if unread else "")), "table": {
        "columns": ["Share", "Used", "Quota", "Use", "Tier", "Protocol"], "rows": rows[:SHOWN]}}


def _queues(items, more, waiting):
    """Messages waiting in all queues together: yellow when the count rose all day and never went down, i.e. nothing
    seems to read them."""
    facts = []
    if waiting:
        now, start, peak = waiting[-1], waiting[0], max(waiting)
        stuck = len(waiting) >= 12 and now > start and all(b >= a for a, b in zip(waiting, waiting[1:]))
        facts.append(fact("Messages waiting (all queues)", f"{now:,.0f} now, {start:,.0f} a day ago, at most {peak:,.0f}"
                          + (": the count only grew all day, so nothing seems to read them" if stuck else ""),
                          WARNING if stuck else None))
    return {"title": f"Queues ({_more(items, more)})", "facts": facts, "note": (
        "Azure counts waiting messages once an hour, for all queues together: which queue holds them isn't in Azure "
        "Monitor. Yellow when the count only grew over the day."), "table": {
        "columns": ["Queue"], "rows": [[q.get("name")] for q in items[:SHOWN]]} if items else None}
