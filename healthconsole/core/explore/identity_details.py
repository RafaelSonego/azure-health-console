"""A user-assigned managed identity's Details: what uses it (resources that attach it, AKS clusters whose nodes run as
it) and its federated credentials in words (an AKS service account, an Azure DevOps service connection, a GitHub
repo). Used by nothing at all is said without colour. Its roles are further down Details, under "Identities and the Azure roles they hold"."""
from .. import ids, taxonomy
from ..arm import kql_string
from ..federated import credential_words
from .dependencies import FEDERATED_API
from .details_parts import Reads, fact

SHOWN = 30


def sections(client, row, tolerant):
    """What uses it, Federated credentials, Identity: three reads side by side."""
    lowered = kql_string(ids.normalise(row["id"]))
    reads = Reads(client, row, tolerant)
    attached, credentials, clusters = Reads.all(
        lambda: reads.query("Resources | where isnotempty(identity.userAssignedIdentities)"
                            " | mv-expand key = bag_keys(identity.userAssignedIdentities)"
                            f" | where tolower(tostring(key)) == {lowered} | project id, name, type = tolower(type), kind"),
        lambda: _credentials_read(client, row["id"], tolerant),
        lambda: reads.query("Resources | where type =~ 'microsoft.containerservice/managedclusters'"
                            " | project id, name, issuer = tostring(properties.oidcIssuerProfile.issuerURL),"
                            " kubelet = tolower(tostring(properties.identityProfile.kubeletidentity.resourceId))"))
    kubelets = [{"id": c["id"], "name": c["name"], "type": "kubelet"} for c in clusters or []
                if c.get("kubelet") == ids.normalise(row["id"])]
    users = None if attached is None or clusters is None else attached + kubelets
    return [_users(users, credentials), _credentials(credentials, [c for c in clusters or [] if c.get("issuer")]), _identity(row)]


def _credentials_read(client, identity_id, tolerant):
    """Its federated credentials, or None when the read was refused."""
    found = tolerant(lambda: [client.get(f"{identity_id}/federatedIdentityCredentials", FEDERATED_API, tolerate=(404,))], None)
    return None if found is None else (found[0] or {}).get("value") or []


def _kind(user):
    if user["type"] == "kubelet":
        return "AKS cluster (its nodes)"
    return taxonomy.display_name(user["type"], user.get("kind"))


def _users(users, credentials):
    if users is None:
        return {"title": "What uses it", "facts": [fact("Resources", "not readable")]}
    facts = [{**fact(u["name"], "its nodes pull images and reach Azure as this identity" if u["type"] == "kubelet"
                     else "attached: it can act as this identity"), "kind": _kind(u)}
             for u in sorted(users, key=lambda u: (_kind(u).lower(), u["name"].lower()))[:SHOWN]]
    if not users and not credentials:
        facts = [fact("Resources", "none: no resource attaches it and nothing outside Azure signs in as it. A leftover? "
                                   "Check its roles below before deleting it")]
    elif not users:
        facts = [fact("Resources", "none attach it: it is used only through its federated credentials")]
    return {"title": f"What uses it ({len(users)})", "facts": facts, "note": (
        "From Resource Graph: resources that list it among their identities and AKS clusters whose nodes run as it, "
        "in every subscription you can read. Code elsewhere using its client ID isn't seen.")}


def _credentials(credentials, clusters):
    if credentials is None:
        return {"title": "Federated credentials", "facts": [fact("Credentials", "not readable")]}
    facts = [fact(c.get("name"), credential_words((c.get("properties") or {}).get("issuer"),
                                                  (c.get("properties") or {}).get("subject"), clusters))
             for c in credentials[:SHOWN]]
    return {"title": f"Federated credentials ({len(credentials)})", "facts": facts or [fact("Credentials", "none")],
            "note": ("From Azure: who outside Azure can sign in as this identity without a secret, each by its issuer "
                     "and subject. A credential for a cluster that no longer exists is left over.")}


def _identity(row):
    p = row.get("properties") or {}
    return {"title": "Identity", "facts": [fact("Client ID", p.get("clientId")), fact("Principal (object) ID", p.get("principalId")),
                                           fact("Tenant", p.get("tenantId"))],
            "note": "Its roles are below, under Identities and the Azure roles they hold."}
