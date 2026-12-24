"""A Key Vault's Details beyond expiry, from what Reader can see: how it's set up and who it lets in, in words; what
its callers were refused, couldn't find or were throttled on; and, from its audit log, who that was, for which item,
and why. Names only: never a secret's value, a key or a certificate."""
from datetime import timedelta

from .. import graph, ids
from ..access_audit import policy_level
from ..arm import ArmError
from ..model import CRITICAL, HEALTHY, WARNING
from .details_parts import ago, directory_objects, fact, log_section, moment, principal, Reads, workspace_rows

BUSY, FULL = 80, 100  # % of the vault's request limit; at 100 Azure throttles (429)
SHOWN = 30
SPLIT = "StatusCode eq '*' and ActivityName eq '*'"
PORTAL_NOISE = {"certificatecontactsget"}  # the portal asks on every visit; 404 when no contacts are set
# (bucket, label, colour when it happened in the last hour): 401 is the normal sign-in challenge, never coloured.
BUCKETS = [("403", "Refused (403)", WARNING), ("404", "Not found (404)", WARNING), ("429", "Throttled (429)", WARNING),
           ("5xx", "Server errors (5xx)", WARNING), ("400", "Bad requests (400)", None),
           ("401", "Sign-in challenges (401)", None)]
OPERATIONS = {"secretget": "read a secret", "secretlist": "list secrets", "secretset": "write a secret",
              "secretdelete": "delete a secret", "secretgetdeleted": "read a deleted secret",
              "secretresourceget": "read a secret's details", "keyget": "read a key", "keylist": "list keys",
              "keysign": "sign with a key", "keyverify": "verify with a key", "keyencrypt": "encrypt with a key",
              "keydecrypt": "decrypt with a key", "keywrap": "wrap with a key", "keyunwrap": "unwrap with a key",
              "keyresourcelist": "list keys' details", "certificateget": "read a certificate",
              "certificatelist": "list certificates", "vaultget": "read the vault", "authentication": "sign in"}
AREAS = {"secrets": "secret", "keys": "key", "certificates": "certificate", "deletedsecrets": "deleted secret",
         "deletedkeys": "deleted key", "deletedcertificates": "deleted certificate"}
LEVELS = {"credentials": "reads secret values or releases keys", "data_write": "changes secrets, keys or certificates",
          "data_read": "uses keys (encrypt, sign …)", "": "sees names and settings only"}
LEVEL_ORDER = ["credentials", "data_write", "data_read", ""]
AZURE_USES = [("enabledForDeployment", "virtual machines (certificates when they're deployed)"),
              ("enabledForTemplateDeployment", "ARM template deployments (secrets)"),
              ("enabledForDiskEncryption", "disk encryption (keys)")]
AUDIT_QUERY = """AzureDiagnostics
| where ResourceProvider == "MICROSOFT.KEYVAULT" and httpStatusCode_d in (403, 404) and OperationName != "CertificateContactsGet"
| extend upn = tostring(column_ifexists("identity_claim_http_schemas_xmlsoap_org_ws_2005_05_identity_claims_upn_s", "")),
    mi = tostring(column_ifexists("identity_claim_xms_mirid_s", "")), app = tostring(column_ifexists("identity_claim_appid_g", "")),
    why = tostring(column_ifexists("ResultDescription", "")), area = tostring(split(id_s, "/")[3]),
    item = tostring(split(id_s, "/")[4])
| summarize hits = count(), newest = max(TimeGenerated), ip = take_any(CallerIPAddress), why = take_any(why)
    by code = toint(httpStatusCode_d), op = OperationName, area, item, upn, mi, app
| top 30 by hits desc"""
AUDIT_CATEGORIES = {"auditevent", "audit", "alllogs"}


def sections(client, row, tolerant):
    """Vault, Requests, Who was refused (only when the metrics saw refusals) and Access policies."""
    hour, day = Reads(client, row, tolerant), Reads(client, row, tolerant, window=timedelta(hours=24))
    props = row.get("properties") or {}
    day_series, hour_series, saturation = Reads.all(
        lambda: day.series("ServiceApiResult", "Count", "PT1H", SPLIT, 50),
        lambda: hour.series("ServiceApiResult", "Count", "PT5M", SPLIT, 50),
        lambda: hour.series("SaturationShoebox", "Maximum", "PT5M"))
    last_day, last_hour = _counts(day_series), _counts(hour_series)
    out = [_vault(props), _requests(last_day, last_hour, saturation)]
    if sum(last_day.get("403", {}).values()) or sum(last_day.get("404", {}).values()):
        out.append(_refused(client, hour, props.get("enableRbacAuthorization")))
    policies = props.get("accessPolicies") or []
    if policies:
        out.append(_policies(client, policies, props.get("enableRbacAuthorization")))
    return out


def _vault(props):
    rbac, days = props.get("enableRbacAuthorization"), props.get("softDeleteRetentionInDays") or 90
    soft, purge = props.get("enableSoftDelete"), props.get("enablePurgeProtection")
    uses = [words for key, words in AZURE_USES if props.get(key)]
    policies = len(props.get("accessPolicies") or [])
    sku = ((props.get("sku") or {}).get("name") or "").lower()
    return {"title": "Vault", "facts": [
        fact("Permission model", "Azure RBAC: roles decide who reads or changes secrets, keys and certificates (Who can "
             "act on it lists them)" if rbac else "access policies: the list below decides; roles on the vault only "
             "manage the vault itself"),
        *([fact("Access policies", f"{policies} set, ignored: the vault uses Azure RBAC")] if rbac and policies else []),
        fact("Soft delete", f"on: a deleted item can be recovered for {days} days" if soft
             else "off: a deleted item is gone at once" if soft is False else None),
        fact("Purge protection", f"on: a deleted item can't be removed for good before its {days} days are up" if purge
             else "off: anyone allowed to purge can remove a deleted item for good"),
        fact("Azure may read it for", ", ".join(uses) or "nothing beyond your own callers"),
        fact("SKU", "premium (keys can be HSM-protected)" if sku == "premium" else sku)]}


def _counts(series):
    """{bucket: {operation: requests}}; 5xx together, the portal's contacts look-up left out."""
    out = {}
    for s in series:
        code, op = s["dims"].get("statuscode") or "", (s["dims"].get("activityname") or "").lower()
        if code == "404" and op in PORTAL_NOISE:
            continue
        bucket = "5xx" if code.startswith("5") else code
        found = sum(v or 0 for _, v in s["points"])
        if found:
            out.setdefault(bucket, {})[op] = out.get(bucket, {}).get(op, 0) + found
    return out


def _operations(by_op):
    top = sorted(by_op.items(), key=lambda x: (-x[1], x[0]))[:3]
    return ", ".join(f"{OPERATIONS.get(op, op)} {n:,.0f}" for op, n in top)


def _requests(last_day, last_hour, saturation):
    facts = []
    for bucket, label, colour in BUCKETS:
        day_total, hour_total = sum(last_day.get(bucket, {}).values()), sum(last_hour.get(bucket, {}).values())
        if day_total:
            facts.append(fact(label, f"{day_total:,.0f} in 24 h, {hour_total:,.0f} in the last hour: "
                                     f"{_operations(last_day[bucket])}", colour if hour_total else None))
    if not any(last_day.get(b) for b, _, colour in BUCKETS if colour):
        facts.insert(0, fact("Requests", "nothing refused, missing, throttled or failing in 24 h", HEALTHY))
    answered = sum(n for bucket, ops in last_day.items() if bucket.startswith("2") for n in ops.values())
    peak = max((v for s in saturation for _, v in s["points"] if v is not None), default=None)
    facts += [fact("Answered", f"{answered:,.0f} in 24 h"), fact(
        "Busiest share of its request limit", "no data" if peak is None else f"{peak:.1f}%",
        None if peak is None else CRITICAL if peak >= FULL else WARNING if peak >= BUSY else HEALTHY)]
    return {"title": "Requests", "facts": facts, "note": (
        "From Azure Monitor. Yellow when it happened in the last hour; the 24-hour count says for how long. Sign-in "
        "challenges (401) are normal: a client asks once without a token, then signs in. The portal's look-up of "
        f"certificate contacts is left out. The request limit: yellow from {BUSY}%, throttled at 100%.")}


def _refused(client, reads, rbac):
    """Who was refused or asked for something missing, from the vault's audit log in its workspace."""
    found = workspace_rows(reads, AUDIT_CATEGORIES, AUDIT_QUERY, "the vault's diagnostic settings don't send its "
                           "AuditEvent log to a workspace")
    return log_section("Who was refused or not found", found, fact("Audit log", "nothing refused or not found in 24 h "
                       "(a vault that sends it to its own AZKVAuditLogs table isn't read here)"),
                       lambda rows: _refusals(client, rows, rbac, reads.now))


def _refusals(client, rows, rbac, now):
    names = _app_names(client, {r.get("app") for r in rows if r.get("app") and not (r.get("upn") or r.get("mi"))})
    return {"note": (
        "The last 24 hours, from the vault's audit log (AuditEvent in its workspace), names only. The reason is Azure's: the firewall, "
        "public access, or no role or access policy."), "table": {
        "columns": ["Who", "Asked to", "Item", "Why", "Times", "Last"],
        "rows": [[_who(r, names), OPERATIONS.get(str(r.get("op")).lower(), r.get("op")),
                  f"{AREAS.get(r.get('area'), r.get('area') or '')} {r.get('item') or ''}".strip() or None,
                  _why(r, rbac), f"{r.get('hits') or 0:,.0f}", ago(moment(r.get("newest")), now)] for r in rows[:SHOWN]]}}


def _app_names(client, app_ids):
    provider = getattr(client, "token_provider", None)
    if not app_ids or provider is None:
        return {}
    try:
        return graph.service_principals_by_app(provider, app_ids)
    except (ArmError, ValueError):
        return {}


def _who(r, names):
    if r.get("upn"):
        return r["upn"]
    if r.get("mi"):
        return f"{ids.name_of(r['mi'])} (managed identity)"
    app = str(r.get("app") or "").lower()
    if app:
        return f"{names[app]['name']} (app)" if app in names else f"app {app}"
    return "unknown caller"


def _why(r, rbac):
    text = str(r.get("why") or "").lower()
    if r.get("code") == 404:
        return "isn't among the deleted items" if str(r.get("op")).lower().endswith("getdeleted") else "doesn't exist"
    if "client address is not authorized" in text:
        return f"blocked by the vault's firewall: {r.get('ip') or 'its address'} isn't allowed"
    if "public network access is disabled" in text:
        return "public access is off and it didn't come through a private endpoint"
    if "disabled" in text and "public network" not in text:
        return "the item is disabled"
    if "not authorized to perform" in text:
        return "no role on the vault allows this" if rbac else "no access policy allows this"
    return str(r.get("why") or "refused").splitlines()[0]


def _policies(client, policies, rbac):
    """Each access policy: who (Microsoft Graph), its permissions and what they allow, widest first."""
    names = directory_objects(client, [p.get("objectId") for p in policies])
    found = [names.get(p.get("objectId")) for p in policies]
    storage = any((p.get("permissions") or {}).get("storage") for p in policies)
    rows = []
    for policy, who in zip(policies, found):
        perms = policy.get("permissions") or {}
        level = policy_level(perms.get("secrets"), perms.get("keys"), perms.get("certificates"), perms.get("storage"))
        kinds = ("secrets", "keys", "certificates", *(("storage",) if storage else ()))
        rows.append((LEVEL_ORDER.index(level), [principal(policy.get("objectId"), who),
                                                *[_permissions(perms.get(kind)) for kind in kinds], LEVELS[level]]))
    columns = ["Who", "Secrets", "Keys", "Certificates", *(["Storage"] if storage else []), "What it allows"]
    return {"title": f"Access policies ({len(policies)})", "note": (
        "Ignored: this vault uses Azure RBAC, so only roles let anyone in; these are left from before."
        if rbac else "These decide who reads or changes the vault's secrets, keys and certificates; they have no PIM "
                     "and no expiry."), "table": {"columns": columns, "rows": [r for _, r in sorted(rows, key=lambda x: x[0])]}}


def _permissions(found):
    return ", ".join(sorted(str(x).lower() for x in found or [])) or None

