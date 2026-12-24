"""Triage cards that apply a Details rule across the scope in one query: sites' domain certificates, workspaces
dropping data, and container apps whose latest revision failed (in Failed deployments)."""
from datetime import datetime, timedelta, timezone

from healthconsole.core import triage
from healthconsole.core.arm import AccessDenied
from healthconsole.core.model import CRITICAL, WARNING

from tests.conftest import FakeClient, rid


def when(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def row(type_, name, **extra):
    return {"id": rid("rg", type_, name), "name": name, "type": type_.lower(), "kind": "", "resourceGroup": "rg",
            "subscriptionId": "s1", **extra}


def binding(site, domain, thumb, state="SniEnabled"):
    return {**row("Microsoft.Web/sites", site), "domain": domain, "thumbprint": thumb, "sslState": state}


def cert(thumb, days, subject="x", managed=False):
    return {"thumb": thumb, "subject": subject, "expires": when(days), "managed": managed, "keyVault": ""}


def test_sites_with_a_domain_certificate_expired_or_expiring_red_first_one_line_a_domain():
    bindings = [binding("a-site", "soon.contoso.com", "T3"),  # Resource Graph's order: the yellow site first
                binding("b-site", "a.contoso.com", "T1"), binding("b-site", "z.contoso.com", "T2"), binding("fine", "ok.contoso.com", "T4"),
                binding("fine", "auto.contoso.com", "T5"), binding("fine", "gone.contoso.com", "T6")]
    certs = [cert("T1", 20, "a.contoso.com"), cert("T2", -2, "z.contoso.com"), cert("T3", 25), cert("T4", 200),
             cert("T5", 3, managed=True)]  # T6 isn't in scope: its expiry can't be read, so it isn't listed
    client = FakeClient(query_handlers=[("hostNameSslStates", lambda kql: bindings),
                                        ("microsoft.web/certificates", lambda kql: certs)])
    items = triage._site_certificates(client, ["s1"], "", {})
    assert [(i["name"], i["status"]) for i in items] == [("b-site", CRITICAL), ("a-site", WARNING)]
    lines = items[0]["lines"]
    assert [line["status"] for line in lines] == [CRITICAL, WARNING]  # red first within the site
    assert lines[0]["text"].startswith("z.contoso.com: certificate for z.contoso.com, expires ")
    assert items[0]["detail"] == "2 domains with a certificate expired or expiring"
    query = client.queries[0]
    assert "'.azurewebsites.net'" in query and "'Disabled'" in query and "microsoft.web/sites/slots" in query


def test_workspaces_dropping_data_red_first_with_when_the_cap_resets():
    rows = [row("Microsoft.OperationalInsights/workspaces", "near", capping={"dataIngestionStatus": "ApproachingQuota"}),
            row("Microsoft.OperationalInsights/workspaces", "full", capping={
                "dataIngestionStatus": "OverQuota", "quotaNextResetTime": "2026-12-21T05:00:00Z"}),
            row("Microsoft.OperationalInsights/workspaces", "fine", capping={"dataIngestionStatus": "RespectQuota"})]
    client = FakeClient(query_handlers=[("dataIngestionStatus", lambda kql: rows)])
    items = triage._workspace_cap(client, ["s1"], "", {})
    assert [(i["name"], i["status"], i["detail"]) for i in items] == [
        ("full", CRITICAL, "daily cap reached: new data is dropped until the cap resets (resets 2026-12-21 05:00 UTC)"),
        ("near", WARNING, "close to its daily cap")]
    assert "'overquota'" in client.queries[0] and "'respectquota'" not in client.queries[0]


def test_container_apps_whose_latest_revision_failed_join_failed_deployments():
    def app(name, ready, **props):
        return row("Microsoft.App/containerApps", name, newest=f"{name}--v2", properties={
            "latestRevisionName": f"{name}--v2", "latestReadyRevisionName": ready, **props})
    apps = [app("serving", "serving--v1", provisioningState="Failed"),  # only its revision's line is this card's
            app("down", ""), app("deploying", "deploying--v1"), app("locked", "locked--v1"),
            app("broken", ""), app("gone", "gone--v1")]  # broken: listed as itself; gone: its revision no longer exists
    failed = {"properties": {"provisioningState": "Failed", "provisioningError": "Image not found."}}
    gets = {"/serving/revisions/serving--v2": failed, "/down/revisions/down--v2": failed, "/broken/revisions/": failed,
            "/deploying/revisions/deploying--v2": {"properties": {"provisioningState": "Provisioning"}}}

    def get(path, *args, **kwargs):
        if "/locked/" in path:
            raise AccessDenied("needs Reader")
        return next((v for k, v in gets.items() if k in path), None)
    client = FakeClient(query_handlers=[("microsoft.app/containerapps", lambda kql: apps),
                                        ("state in~", lambda kql: [row("Microsoft.App/containerApps", "broken",
                                                                       state="Failed")])])
    client.get = get
    client.api_version = lambda resource_id: "2026-01-01"
    items, note = triage._failed(client, ["s1"], "", {})
    assert [(i["name"], i["status"]) for i in items] == [("broken", CRITICAL), ("down", CRITICAL), ("serving", WARNING)]
    assert items[1]["detail"] == "latest revision down--v2 failed to deploy: Image not found; no revision is ready to serve its traffic"
    assert items[2]["detail"].endswith("serving--v1 still serves its traffic")  # "broken" is listed once, as itself
    assert note == "1 container app(s)' latest revision couldn't be read."
