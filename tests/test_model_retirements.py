"""Triage's AI model retirements card: every Azure OpenAI account in scope by Details' own rules, its calls read only
where something was found, and what couldn't be read said."""
from healthconsole.core.arm import AccessDenied
from healthconsole.core.explore import model_retirements
from healthconsole.core.model import CRITICAL, WARNING

from tests.conftest import FakeClient, rid, timed_metrics
from tests.test_openai_details import deployment, model, when

REQUESTS = ("ModelRequests", "PT5M")


def account(name):
    return {"id": rid("ai", "Microsoft.CognitiveServices/accounts", name), "name": name, "kind": "OpenAI",
            "type": "microsoft.cognitiveservices/accounts", "resourceGroup": "ai", "subscriptionId": "S1"}


def scan(accounts, gets, retire_days=60):
    asked = []

    def answer(path_marker, value):
        def read(params=None):
            asked.append(path_marker)
            if value == "refused":
                raise AccessDenied("needs Reader")
            return value(params) if callable(value) else value
        return read
    client = FakeClient(gets={m: answer(m, v) for m, v in gets.items()},
                        query_handlers=[("microsoft.cognitiveservices/accounts", lambda kql: list(accounts))])
    return model_retirements.retirements(client, ["s1"], "", retire_days), asked, client


def test_accounts_with_a_retired_or_retiring_deployment_with_their_calls_red_first():
    busy, fine, locked = account("busy"), account("fine"), account("locked")
    calls = timed_metrics({REQUESTS: {("ptu",): [25] * 288}}, ("ModelDeploymentName",))
    gets = {"/busy/deployments": {"value": [  # Azure's order: the yellow one first, shown after the red
                deployment("ptu", "gpt-4o", "1", sku="ProvisionedManaged", upgrade="OnceNewDefaultVersionAvailable"),
                deployment("old", "gpt-4", "0613", state="Disabled")]},
            "/busy/models": {"value": [model("gpt-4o", "1", ProvisionedManaged=when(24))]},
            "/busy/providers/Microsoft.Insights/metrics": calls,
            "/fine/deployments": {"value": [deployment("chat", "gpt-4o", "2")]},
            "/fine/models": {"value": [model("gpt-4o", "2", when(300))]},
            "/fine/providers/Microsoft.Insights/metrics": calls,
            "/locked/deployments": "refused", "/locked/models": "refused",
            "/aaa/deployments": {"value": [deployment("chat", "gpt-4o", "3")]},
            "/aaa/models": {"value": [model("gpt-4o", "3", Standard=when(40))]}}
    out, asked, client = scan([account("aaa"), busy, fine, locked], gets)
    assert out["key"] == "ai_models" and out["status"] == CRITICAL and (out["checked"], out["total"]) == (4, 4)
    assert [(i["name"], i["status"]) for i in out["items"]] == [("busy", CRITICAL), ("aaa", WARNING)]  # red first
    row = out["items"][0]
    assert row["status"] == CRITICAL and row["display_type"] and row["subscription_id"] == "s1"
    assert row["detail"] == f"1 deployment failing now, 1 deployment retiring by {when(24)[:10]}"
    old, ptu = row["lines"]
    assert old == {"status": CRITICAL, "text": "old: gpt-4 0613 was retired: Azure disabled the deployment and calls to it "
                                               "fail; no calls in the last 24 h"}
    assert ptu["status"] == WARNING and ptu["text"].startswith("ptu: gpt-4o 1 retires ") and ptu["text"].endswith(
        "calls fail from that date: Azure doesn't upgrade a provisioned deployment; 7,200 calls in the last 24 h")
    assert "/fine/providers/Microsoft.Insights/metrics" not in asked  # calls read only where something was found
    assert out["error"] == "1 account(s) couldn't be read (no access to their deployments)."
    assert "kind in~ ('AIServices', 'OpenAI')" in client.queries[0]


def test_a_yellow_only_account_no_metrics_and_the_cap():
    soon = account("soon")
    gets = {"/soon/deployments": {"value": [deployment("chat", "gpt-4o", "1")]},
            "/soon/models": {"value": [model("gpt-4o", "1", Standard=when(40))]},
            "/soon/providers/Microsoft.Insights/metrics": "refused"}
    out, _, _ = scan([soon], gets)
    assert out["status"] == WARNING and out["items"][0]["detail"] == f"1 deployment retiring by {when(40)[:10]}"
    assert out["items"][0]["lines"][0]["text"].endswith("set not to move to a newer version by itself")
    assert scan([soon], gets, retire_days=30)[0]["items"] == []  # the setting's window
    gets["/soon/deployments"]["value"].append(deployment("old", "gpt-4", "0613", state="Disabled"))
    narrow = scan([soon], gets, retire_days=30)[0]["items"][0]
    assert narrow["detail"] == "1 deployment failing now" and [l["text"][:4] for l in narrow["lines"]] == ["old:"]
    assert scan([], gets)[0]["total"] == 0  # none in scope: the page drops the card
    many = [account(f"a{i:03}") for i in range(model_retirements.MAX_ACCOUNTS + 2)]
    capped = scan(many, {})[0]
    assert capped["checked"] == model_retirements.MAX_ACCOUNTS and "Checked 300 of 302 accounts" in capped["error"]
