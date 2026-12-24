"""An AI Search service's Details: its status, 24 hours of queries (throttled ones, latency, documents and skills),
replicas and partitions against what Azure guarantees, shared private links, and how it's set up. Indexes and indexer
runs need an AI Search data role, so they aren't read: Reader can't."""
from datetime import timedelta

from ..model import CRITICAL, HEALTHY, INFO, WARNING
from .details_parts import Reads, fact, peak, summed

BAD = {"degraded": "degraded: some queries or updates may fail", "disabled": "disabled: it answers no queries",
       "error": "in error", "stopped": "stopped: it answers no queries"}
LINK_OK = "Approved"


def sections(client, row, tolerant):
    """Service, Queries (24 h), Shared private links (when it has some), How it's set up."""
    reads = Reads(client, row, tolerant, window=timedelta(days=1))
    qps, throttled, latency, documents, skills, (links, _) = Reads.all(
        lambda: reads.series("SearchQueriesPerSecond", "Maximum", "PT1H"),
        lambda: reads.series("ThrottledSearchQueriesPercentage", "Maximum", "PT1H"),
        lambda: reads.series("SearchLatency", "Maximum", "PT1H"),
        lambda: reads.series("DocumentsProcessedCount", "Total", "PT1H"),
        lambda: reads.series("SkillExecutionCount", "Total", "PT1H"),
        lambda: reads.list(f"{reads.id}/sharedPrivateLinkResources"))
    out = [_service(row), _queries(qps, throttled, latency, documents, skills, reads.now - timedelta(hours=1))]
    if links:
        out.append(_links(links))
    out.append(_setup(row))
    return out


def _service(row):
    """Status (degraded, disabled or in error red); replicas against Azure's SLA, as a setting."""
    p, tier = row.get("properties") or {}, ((row.get("sku") or {}).get("name") or "").lower()
    status = (p.get("status") or "").lower()
    replicas, partitions = p.get("replicaCount") or 1, p.get("partitionCount") or 1
    facts = [fact("Status", (BAD[status] + (f" ({p['statusDetails']})" if p.get("statusDetails") else ""))
                  if status in BAD else status or "–", CRITICAL if status in BAD else HEALTHY if status == "running"
                  else None),
             fact("Tier", tier.capitalize() or None)]
    if tier == "free":
        facts.append(fact("Replicas and partitions", "shared: the Free tier has no SLA", WARNING, setting=True))
    else:
        sla = ("no SLA for queries or updates: Azure guarantees queries from 2 replicas and updates from 3"
               if replicas < 2 else "queries have an SLA, updates don't: Azure guarantees updates from 3 replicas"
               if replicas < 3 else "queries and updates have an SLA")
        facts.append(fact("Replicas and partitions", f"{replicas} replica(s), {partitions} partition(s): {sla}",
                          WARNING if replicas < 2 else None, setting=replicas < 2))
    if str(p.get("upgradeAvailable") or "").lower() == "available":
        facts.append(fact("Upgrade", "available: Azure can upgrade it to the current capacity for its tier", INFO))
    return {"title": "Service", "facts": facts, "note": (
        "Indexes, indexer runs and their failures need an AI Search data role (such as Search Service Contributor or "
        "Search Index Data Reader), so they aren't read with Reader.")}


def _queries(qps, throttled, latency, documents, skills, hour):
    """24 hours of queries: throttled ones yellow in the last hour (red from 5%)."""
    busiest, worst, worst_hour = peak(qps), peak(throttled), peak(throttled, hour)
    slowest = peak(latency)
    facts = [fact("Queries a second, busiest hour", f"{busiest or 0:g}"),
             fact("Throttled queries", f"{worst:g}% at most in 24 h, {worst_hour or 0:g}% in the last hour: Azure "
                  "refused them, the service is at its capacity" if worst else "none",
                  (CRITICAL if worst_hour >= 5 else WARNING) if worst_hour else HEALTHY if not worst else None)]
    if slowest:
        facts.append(fact("Slowest hour, query latency", f"{slowest * 1000:,.0f} ms"))
    facts += [fact("Documents indexed", f"{summed(documents):,.0f} in 24 h"),
              fact("AI skills run", f"{summed(skills):,.0f} in 24 h")]
    return {"title": "Queries, last 24 hours", "facts": facts, "note": (
        "From Azure's metrics. A throttled query got an error: add replicas for more queries, partitions for more "
        "data.")}


def _links(links):
    """Each shared private link (how its indexers reach a data source privately): not approved is red."""
    facts = []
    for link in links:
        p = link.get("properties") or {}
        target = (p.get("privateLinkResourceId") or "").rstrip("/").split("/")[-1] or "–"
        state = p.get("status") or "–"
        facts.append(fact(link.get("name"), f"{state}: to {target} ({p.get('groupId') or '–'})"
                          + ("" if state == LINK_OK else ": indexers can't reach that data source through it"),
                          HEALTHY if state == LINK_OK else CRITICAL))
    return {"title": f"Shared private links ({len(links)})", "facts": facts, "note": (
        "From Azure: the private links its indexers use to reach data sources. One the target's owner hasn't approved "
        "(pending), refused or disconnected is red.")}


def _setup(row):
    """How it's set up, in words; never coloured."""
    p = row.get("properties") or {}
    rules = (p.get("networkRuleSet") or {}).get("ipRules") or []
    options = p.get("authOptions") or {}
    keys = "off: only Entra ID sign-in" if p.get("disableLocalAuth") else (
        "keys or Entra ID" if "aadOrApiKey" in options else "keys only")
    cmk = ((p.get("encryptionWithCmk") or {}).get("enforcement") or "").lower()
    return {"title": "How it's set up", "facts": [
        fact("Sign-in", keys),
        fact("Public network access", (p.get("publicNetworkAccess") or "–") + (f", {len(rules)} IP rule(s)" if rules else "")),
        fact("Semantic ranking", p.get("semanticSearch") or "–"),
        fact("Hosting mode", "high density (many small indexes)" if p.get("hostingMode") == "highDensity" else "default"),
        fact("Your own encryption key", "required" if cmk == "enabled" else "not required")]}
