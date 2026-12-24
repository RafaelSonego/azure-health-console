"""A container app's Details for an incident (its scale rules are on Scaling, its environment's network on Network):
its revisions and replicas, requests and resources over 24 hours, why it restarted (its environment's system logs)
and how it's set up. Reads only; a revision's template (it holds environment variables) is dropped as it's read."""
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, WARNING
from . import container_logs
from .app_gateway import error_level, threshold_words
from .container_setup import setup
from .details_parts import Reads, ago, counted, fact, limit_colour, moment, newest, peak, split_counts, summed
from .scale_rules import plural

SHOWN = 5
BROKEN = {"Failed": CRITICAL, "Degraded": WARNING}


def sections(client, row, tolerant, limits):
    """Revisions and replicas, Requests and resources, Why it restarted, How it's set up."""
    props = row.get("properties") or {}
    day = Reads(client, row, tolerant, window=timedelta(hours=24))
    hour_start = day.now - timedelta(hours=1)
    env_id = props.get("managedEnvironmentId") or props.get("environmentId")
    codes, by_revision, restarts, cpu, memory, latency, revisions, env = Reads.all(
        lambda: day.series("Requests", "Total", "PT5M", "statusCodeCategory eq '*'"),
        lambda: day.series("Requests", "Total", "PT1H", "statusCodeCategory eq '5xx' and revisionName eq '*'", 10),
        lambda: day.series("RestartCount", "Total", "PT5M", "revisionName eq '*'", 10),
        lambda: day.series("CpuPercentage", "Maximum", "PT5M"),
        lambda: day.series("MemoryPercentage", "Maximum", "PT5M"),
        lambda: day.series("ResponseTime", "Average", "PT1H"),
        lambda: day.list(f"{row['id']}/revisions", max_pages=2),
        lambda: day.get(env_id) if env_id else {})
    revisions = [_bare(r) for r in revisions[0]]
    active = sorted((r for r in revisions if r["properties"].get("active")),
                    key=lambda r: -(r["properties"].get("trafficWeight") or 0))[:SHOWN]
    replicas = Reads.all(*[lambda r=r: day.list(f"{row['id']}/revisions/{r['name']}/replicas")[0] for r in active])
    by_code, recent = split_counts(codes, ("statuscodecategory",), hour_start)
    restarted = summed(restarts)
    out = [_revisions(props, revisions, active, replicas, day.now),
           _requests(by_code, recent, by_revision, restarts, cpu, memory, latency, hour_start, limits)]
    if restarted or by_code.get(("5xx",)) or _troubled(active, replicas):
        env_reads = Reads(client, {"id": env_id}, tolerant, window=timedelta(hours=24)) if env_id else None
        destination = ((env.get("properties") or {}).get("appLogsConfiguration") or {}).get("destination")
        if env_reads:
            out.append(container_logs.section(env_reads, destination, "Why it restarted or failed", "rev",
                                              {"app": row.get("name")}))
    return out + [setup(props)]


def _bare(revision):
    """A revision without its template: the template repeats the app's environment variables, values included."""
    props = {k: v for k, v in (revision.get("properties") or {}).items() if k != "template"}
    return {"name": revision.get("name"), "properties": props}


def _troubled(active, replicas):
    return any(BROKEN.get(r["properties"].get("runningState")) or r["properties"].get("healthState") == "Unhealthy"
               for r in active) or any(not c.get("ready") for reps in replicas for rep in reps for c in _containers(rep))


def _containers(replica):
    return ((replica.get("properties") or {}).get("containers") or []) + \
        ((replica.get("properties") or {}).get("initContainers") or [])


def _revisions(props, revisions, active, replicas, now):
    """What serves its traffic now, each revision's state, and every replica's containers."""
    facts = app_state(props, revisions)
    low = ((props.get("template") or {}).get("scale") or {}).get("minReplicas")
    rows = []
    for revision, reps in zip(active, replicas):
        facts += _revision_facts(revision, reps, low)
        rows += _replica_rows(revision, reps, now)
    if not facts:
        facts.append(fact("Revisions", f"{plural(len(active), 'active revision')}, every replica ready", HEALTHY
                          if active else None))
    return {"title": "Revisions and replicas", "facts": facts, "note": (
        "From Azure. A revision is one version of the app; traffic goes to the active ones by their share. A revision "
        "with traffic and no ready replica is red, one with some replicas not ready yellow; one scaled to zero by its "
        "rules is fine. Restarts are counted since each replica started."),
        "table": {"columns": ["Revision", "Traffic", "Replica", "Container", "Ready", "State", "Restarts", "Started"],
                  "rows": rows}}


def app_state(props, revisions):
    facts = []
    if props.get("provisioningState") == "Failed":
        facts.append(fact("App", "its last change failed to deploy", CRITICAL))
    if props.get("runningStatus") in ("Stopped", "Suspended"):
        facts.append(fact("App", f"{props['runningStatus'].lower()}: it serves nothing until started"))
    latest, ready = props.get("latestRevisionName"), props.get("latestReadyRevisionName")
    if latest and latest != ready:
        found = next((r["properties"] for r in revisions if r["name"] == latest), {})
        if found.get("provisioningState") == "Failed" or found.get("runningState") == "Failed":
            serves = f"{ready} still serves its traffic" if ready else "no revision is ready to serve its traffic"
            why = (found.get("provisioningError") or "Azure gave no reason").rstrip(".")
            facts.append(fact("Latest revision", f"{latest} failed to deploy: {why}; {serves}",
                              WARNING if ready else CRITICAL))
        elif found.get("provisioningState") == "Provisioning":
            facts.append(fact("Latest revision", f"{latest} is still deploying"))
    return facts


def _revision_facts(revision, reps, low):
    p, name = revision["properties"], revision["name"]
    weight, facts = p.get("trafficWeight") or 0, []
    state = BROKEN.get(p.get("runningState")) or (CRITICAL if p.get("healthState") == "Unhealthy" else None)
    if state:
        facts.append(fact(f"Revision {name}", f"{(p.get('runningState') or 'unhealthy').lower()}; gets {weight}% of "
                          "its traffic", state if weight else WARNING))
    if weight and not reps and low != 0:
        facts.append(fact(f"Revision {name} replicas", f"none running; gets {weight}% of its traffic", CRITICAL))
    containers = {}
    for rep in reps:
        for c in _containers(rep):
            containers.setdefault(c.get("name"), []).append(c)
    for container, found in containers.items():
        down = [c for c in found if not c.get("ready")]
        if down:
            details = sorted({c.get("runningStateDetails") or c.get("runningState") or "not ready" for c in down})
            facts.append(fact(f"Container {container} in {name}", f"not ready in {len(down)} of {plural(len(found), 'replica')}"
                              f" ({', '.join(details)}); restarted {sum(c.get('restartCount') or 0 for c in found):,} times",
                              CRITICAL if weight and len(down) == len(found) else WARNING))
    return facts


def _replica_rows(revision, reps, now):
    p = revision["properties"]
    traffic = f"{p.get('trafficWeight') or 0}%"
    if not reps:
        return [[revision["name"], traffic, "none running", None, None, None, None, None]]
    rows = []
    for rep in reps:
        started = ago(moment((rep.get("properties") or {}).get("createdTime")), now)
        for c in _containers(rep):
            rows.append([revision["name"], traffic, rep.get("name"), c.get("name"), "yes" if c.get("ready") else "no",
                         c.get("runningStateDetails") or c.get("runningState"), str(c.get("restartCount") or 0), started])
    return rows


def _requests(by_code, recent, by_revision, restarts, cpu, memory, latency, hour_start, limits):
    all_day, all_hour = sum(by_code.values()), sum(recent.values())
    errors, errors_hour = by_code.get(("5xx",), 0), recent.get(("5xx",), 0)
    if all_day:
        facts = [fact("Requests", f"{all_day:,.0f} in 24 h, {all_hour:,.0f} in the last hour")]
        facts.append(fact("Server errors (5xx)", f"{errors_hour:,.0f} in the last hour, {errors:,.0f} in 24 h",
                          error_level(errors_hour, all_hour, limits) if errors_hour else None) if errors else
                     fact("Server errors (5xx)", "none in 24 h", HEALTHY))
    else:
        facts = [fact("Requests", "none in 24 h: no ingress, or nothing called it")]
    top = counted(by_revision, "revisionname")[:SHOWN]
    if top:
        facts.append(fact("Revisions with the most 5xx", ", ".join(f"{r} {n:,.0f}" for r, n in top)))
    restarted, restarted_hour = summed(restarts), summed(restarts, hour_start)
    if restarted:
        facts.append(fact("Restarts", f"{restarted_hour:,.0f} in the last hour, {restarted:,.0f} in 24 h",
                          WARNING if restarted_hour else None))
    facts += [_usage(label, series, hour_start) for label, series in (("CPU", cpu), ("Memory", memory)) if series]
    whole = newest(latency)
    if whole is not None and all_hour:
        facts.append(fact("Average time, last hour", f"{whole:,.0f} ms to answer"))
    return {"title": "Requests and resources", "facts": facts, "note": (
        f"From Azure Monitor over 24 hours. A 5xx is {threshold_words(limits)}. Restarts in the last hour are yellow. "
        "CPU and memory are each replica's busiest 5 minutes against its containers' limits, yellow from 80% and red from "
        "95% in the last hour: a container that reaches its memory limit is killed.")}


def _usage(label, series, hour_start):
    hour, whole = peak(series, hour_start), peak(series)
    return fact(f"{label}, busiest replica", f"{hour or 0:.0f}% of its limit in the last hour, {whole or 0:.0f}% over 24 h",
                limit_colour(hour))
