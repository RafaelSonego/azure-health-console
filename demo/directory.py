"""The demo's Microsoft Graph beyond names: app registrations (shop-deploy-pipeline's secret expires in 5 days and
nobody owns it; an Azure DevOps service connection signs in as it), the jobs app's identity holding Microsoft Graph
Mail.Send, the storage admins group's owner, and enterprise apps signing people in with SAML (yours expires in 12 days).
You also own shop-old-webhook: its secret expired 120 days ago, it holds no Azure role, but it can read every user."""
import base64
import hashlib
import re

from .base import DANA, JOBS_MI, STORAGE_ADMINS, TENANT_ID, TERRAFORM_SP, when

GRAPH_APP_ID = "00000003-0000-0000-c000-000000000000"
GRAPH_SP = "4d5e6f70-8192-4a3b-9c4d-5e6f70819204"
MAIL_SEND, USERS_READ = "b633e1c5-b582-4048-a93e-9f11b44c7e96", "df021288-bdef-4463-88db-98f22de89214"
OFFBOARDED = "2c3d4e5f-6a7b-4c8d-9e0f-1a2b3c4d5e70"
OLD_WEBHOOK_SP = "7d3e2f4a-5b6c-4d7e-8f9a-0b1c2d3e4f5a"
APPS = [  # app registrations: object id, the service principal's app id, name, credentials
    {"id": "1a2b3c4d-0000-4000-8000-00000000a001", "appId": "0a6d5b7c-8e9f-4a0b-b2c1-2e3f4a5b6c7d", "displayName": "shop-deploy-pipeline",
     "passwordCredentials": [{"displayName": "ci", "startDateTime": when(days=-360), "endDateTime": when(days=5)}],
     "keyCredentials": []},
    {"id": "1a2b3c4d-0000-4000-8000-00000000a002", "appId": "9f5c4a6b-7d8e-4f9a-a1b0-1d2e3f4a5b6c", "displayName": "terraform-platform",
     "passwordCredentials": [{"displayName": "plan", "startDateTime": when(days=-385), "endDateTime": when(days=-20)}],
     "keyCredentials": []},
    {"id": "1a2b3c4d-0000-4000-8000-00000000a003", "appId": "4c5d6e7f-8a9b-4c0d-9e1f-2a3b4c5d6e7f", "displayName": "shop-old-webhook",
     "passwordCredentials": [{"displayName": "webhook", "startDateTime": when(days=-485), "endDateTime": when(days=-120)}],
     "keyCredentials": []}]
APP_OWNERS = {APPS[1]["id"]: [
    {"@odata.type": "#microsoft.graph.user", "id": DANA, "displayName": "Dana Silva", "userPrincipalName": "dana@contoso.example",
     "accountEnabled": True},
    {"@odata.type": "#microsoft.graph.user", "id": OFFBOARDED, "displayName": "Former Admin", "userPrincipalName": "former@contoso.example",
     "accountEnabled": False}]}
FEDERATED = {APPS[0]["id"]: [{"name": "shop-deploy", "issuer": "https://vstoken.dev.azure.com/" + TENANT_ID,
                              "subject": "sc://contoso/shop/shop-deploy"}]}
GROUP_OWNERS = {STORAGE_ADMINS: [{"@odata.type": "#microsoft.graph.user", "id": DANA, "displayName": "Dana Silva",
                                  "userPrincipalName": "dana@contoso.example", "accountEnabled": True}]}
APP_ROLES = {JOBS_MI: [{"resourceId": GRAPH_SP, "resourceDisplayName": "Microsoft Graph", "appRoleId": MAIL_SEND},
                       {"resourceId": GRAPH_SP, "resourceDisplayName": "Microsoft Graph", "appRoleId": USERS_READ}],
             OLD_WEBHOOK_SP: [{"resourceId": GRAPH_SP, "resourceDisplayName": "Microsoft Graph", "appRoleId": USERS_READ}]}
GRANTS = {TERRAFORM_SP: [{"resourceId": GRAPH_SP, "scope": "User.Read", "consentType": "AllPrincipals"}]}
APIS = {GRAPH_SP: {"id": GRAPH_SP, "appId": GRAPH_APP_ID, "displayName": "Microsoft Graph",
                   "appRoles": [{"id": MAIL_SEND, "value": "Mail.Send"}, {"id": USERS_READ, "value": "User.Read.All"}]}}


def _signing(name, days, seed):
    """An enterprise app signing with a certificate ending in `days`: the key's SHA-1 is its thumbprint, as in Azure."""
    key = hashlib.sha256(seed.encode()).digest() * 8  # stands in for the certificate's bytes
    return {"preferredTokenSigningKeyThumbprint": hashlib.sha1(key).hexdigest().upper(),
            "keyCredentials": [{"usage": "Verify", "type": "AsymmetricX509Cert", "displayName": f"CN={name} SSO",
                                "startDateTime": when(days=days - 1095), "endDateTime": when(days=days),
                                "key": base64.b64encode(key).decode()}]}


SSO = [{"id": "3e4f5a6b-0000-4000-8000-00000000c001", "appId": "3e4f5a6b-0000-4000-8000-00000000d001", "displayName": "Contoso HR",
        "accountEnabled": True, "preferredSingleSignOnMode": "saml", **_signing("Contoso HR", 12, "hr")},
       {"id": "3e4f5a6b-0000-4000-8000-00000000c002", "appId": "3e4f5a6b-0000-4000-8000-00000000d002", "displayName": "Legacy Expenses",
        "accountEnabled": False, "preferredSingleSignOnMode": "saml", **_signing("Legacy Expenses", -200, "expenses")}]
OWNED_APPS, OWNED_SPS = [APPS[1], APPS[2]], [SSO[0]]  # the demo user owns terraform-platform, shop-old-webhook, Contoso HR
_ID = r"([0-9a-f-]{36})"


def answer(method, path, query):
    """The answer to a Graph GET this module covers, or None."""
    lowered, wanted = path.lower(), set(re.findall(r"'([0-9a-f-]{36})'", query.get("$filter") or ""))
    if method != "GET":
        return None
    if lowered == "/v1.0/applications":
        return {"value": [a for a in APPS if a["appId"] in wanted] if wanted else APPS}
    if lowered == "/v1.0/me/ownedobjects/microsoft.graph.application":
        return {"value": OWNED_APPS}
    if lowered == "/v1.0/me/ownedobjects/microsoft.graph.serviceprincipal":
        return {"value": OWNED_SPS}
    if lowered == "/v1.0/serviceprincipals" and "preferredSingleSignOnMode" in (query.get("$filter") or ""):
        return {"value": SSO}
    found = re.fullmatch(rf"/v1\.0/(applications|groups|serviceprincipals)/{_ID}(/\w+)?", lowered)
    if not found:
        return None
    kind, object_id, child = found.group(1), found.group(2), (found.group(3) or "")[1:]
    tables = {("applications", "owners"): APP_OWNERS, ("applications", "federatedidentitycredentials"): FEDERATED,
              ("groups", "owners"): GROUP_OWNERS, ("serviceprincipals", "approleassignments"): APP_ROLES,
              ("serviceprincipals", "oauth2permissiongrants"): GRANTS}
    if (kind, child) in tables:
        return {"value": tables[(kind, child)].get(object_id, [])}
    if kind == "serviceprincipals" and not child and object_id in APIS:
        return APIS[object_id]
    return None

