"""An Azure OpenAI or AI Services account's Details: deployments against their models' retirement, requests and
throttling per deployment, who was throttled (its request logs) and how it's set up."""
from datetime import datetime, timedelta, timezone

from healthconsole.core.explore import openai_logs
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING

from tests.conftest import details_tab, facts_of, rid, timed_metrics

ACCOUNT = rid("ai", "Microsoft.CognitiveServices/accounts", "shop-ai")
REQUESTS = ("ModelRequests", "PT5M", "StatusCode eq '*' and ModelDeploymentName eq '*'")
TOKENS = ("TotalTokens", "PT1M", "ModelDeploymentName eq '*'")
PTU = ("AzureOpenAIProvisionedManagedUtilizationV2", "PT5M", "ModelDeploymentName eq '*'")
DIMS = {REQUESTS: ("ModelDeploymentName", "StatusCode"), TOKENS: ("ModelDeploymentName",), PTU: ("ModelDeploymentName",)}
QUIET = [0] * 276  # 23 hours of 5-minute points before the last hour's 12 (13 points fall in the hour)
SENDS = {"value": [{"properties": {"workspaceId": "/ws", "logs": [{"category": "RequestResponse", "enabled": True}]}}]}
COLUMNS = ["code", "op", "deployment", "oid", "ip", "hits", "recent", "newest"]


def when(days):
    return (datetime.now(timezone.utc) + timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def deployment(name, model="gpt-4o", version="1", sku="Standard", upgrade="NoAutoUpgrade", tokens=1000, state="Succeeded",
               capacity=10, rai=None):
    limits = [{"key": "token", "renewalPeriod": 60, "count": tokens}] if tokens else []
    return {"name": name, "sku": {"name": sku, "capacity": capacity}, "properties": {
        "model": {"name": model, "version": version}, "provisioningState": state, "versionUpgradeOption": upgrade,
        "rateLimits": limits, **({"raiPolicyName": rai} if rai else {})}}


def model(name="gpt-4o", version="1", inference=None, **skus):
    return {"name": name, "version": version, "deprecation": {"inference": inference} if inference else {},
            "skus": [{"name": s, "deprecationDate": d} for s, d in skus.items()]}


def tab(deployments=(), models=(), by_key=None, kind="OpenAI", log_rows=(), clients=None, model_retire_days=None, refuse=(),
        **props):
    row = {"id": ACCOUNT, "name": "shop-ai", "type": "microsoft.cognitiveservices/accounts", "kind": kind,
           "location": "canadaeast", "properties": {"provisioningState": "Succeeded", **props}}
    gets = {"/deployments": {"value": list(deployments)}, "/models": {"value": list(models)},
            "/projects": {"value": [{"name": "shop-ai/agents"}, {"name": "shop-ai/search"}]},
            "/diagnosticSettings": SENDS,
            "/providers/Microsoft.Insights/metrics": timed_metrics(by_key or {}, DIMS)}
    logs = {"tables": [{"columns": [{"name": c} for c in COLUMNS], "rows": [[r.get(c) for c in COLUMNS] for r in log_rows]}]}
    return details_tab(row, gets, refuse=refuse, posts={"/providers/microsoft.insights/logs": logs}, client_out=clients,
                       **({"model_retire_days": model_retire_days} if model_retire_days else {}))


def test_other_kinds_of_ai_account_say_what_they_are():
    sections, _ = tab(kind="TextAnalytics")
    assert "Deployments and models" not in sections
    assert facts_of(sections["What it is"]) == {"What it is": (
        "Language service (TextAnalytics): not an Azure OpenAI account, so it has no model deployments to retire or "
        "throttle", None)}
    assert facts_of(tab(kind="Brand.New")[0]["What it is"])["What it is"][0].startswith("Brand.New: not an Azure OpenAI")
    assert "What it is" not in tab()[0]


def test_retired_and_retiring_deployments():
    deployments = [deployment("old", "gpt-35-turbo", "1106", state="Disabled"),
                   deployment("held", state="Disabled"),
                   deployment("broken", "x", "9", state="Failed"),
                   deployment("soon", "gpt-4o", "1"), deployment("sooner", "gpt-4o", "2"),
                   deployment("moves", "gpt-4o", "1", sku="GlobalStandard", upgrade="OnceNewDefaultVersionAvailable"),
                   deployment("later", "gpt-4o", "3"), deployment("open", "gpt-4o", "4", rai="strict"),
                   deployment("ahead", "gpt-4o", "5"),
                   deployment("ptu", "gpt-4o", "1", sku="ProvisionedManaged", upgrade="OnceNewDefaultVersionAvailable"),
                   deployment("batch", "gpt-4o", "1", sku="GlobalBatch", upgrade="OnceCurrentVersionExpired")]
    models = [model("gpt-4o", "1", when(200), Standard=when(20), GlobalStandard=when(25), ProvisionedManaged=when(22),
                    GlobalBatch=when(21)),
              model("gpt-4o", "2", None, Standard=when(5)), model("gpt-4o", "3", when(90)), model("gpt-4o", "4"),
              model("gpt-4o", "5", Standard=when(45))]
    used = {REQUESTS: {("SOON", "200"): [2] * 288, ("soon", "429"): [1] * 288, ("old", "404"): [0] * 287 + [3]}}
    section = tab(deployments, models, by_key=used)[0]["Deployments and models"]
    shown = facts_of(section)
    assert shown["Deployment old"] == ("gpt-35-turbo 1106 was retired: Azure disabled the deployment and calls to it "
                                       "fail; 3 calls in the last 24 h", CRITICAL)
    assert shown["Deployment held"] == ("disabled by Azure: calls to it fail; no calls in the last 24 h", CRITICAL)
    assert shown["Deployment broken"] == ("its last change failed", CRITICAL)
    assert shown["Deployment soon"][1] == WARNING and shown["Deployment soon"][0].endswith(
        "calls fail from that date: it's set not to move to a newer version by itself; 864 calls in the last 24 h")
    assert "(in 19 days)" in shown["Deployment soon"][0] or "(in 20 days)" in shown["Deployment soon"][0]  # its type's date
    assert shown["Deployment sooner"][1] == CRITICAL
    assert shown["Deployment moves"][1] is None and shown["Deployment moves"][0].endswith(
        "Azure moves it to the default version that day (to each new default version): calls keep working, on a newer "
        "model; no calls in the last 24 h")
    assert "(in 21 days)" in shown["Deployment ptu"][0] or "(in 22 days)" in shown["Deployment ptu"][0]  # its type's date
    assert shown["Deployment ptu"][1] == WARNING and "calls fail from that date: Azure doesn't upgrade a provisioned " \
        "deployment;" in shown["Deployment ptu"][0]
    assert shown["Deployment batch"][1] == WARNING and "Azure doesn't upgrade a batch deployment" in shown["Deployment batch"][0]
    assert "(in 24 days)" in shown["Deployment moves"][0] or "(in 25 days)" in shown["Deployment moves"][0]  # GlobalStandard's
    assert "Deployment later" not in shown and "Deployment open" not in shown
    assert shown["Deployment ahead"][1] == WARNING  # 45 days: inside the 60-day default
    assert "Yellow within 60 days" in section["note"]
    narrow = tab(deployments, models, model_retire_days=30)[0]["Deployments and models"]
    assert "Deployment ahead" not in facts_of(narrow) and "Yellow within 30 days" in narrow["note"]
    rows = section["table"]["rows"]
    assert [r[0] for r in rows] == ["held", "old", "broken", "sooner", "soon", "batch", "ptu", "moves", "ahead", "later",
                                    "open"]
    assert rows[5][6] == "never (batch)" and rows[6][6] == "never (provisioned)"
    assert rows[9][5].endswith("days)")  # no date for its type: the model's own
    assert rows[1][5] == "retired" and rows[-1][5] == "not announced" and rows[-1][7] == "strict"
    assert rows[3][3] == "1,000 tokens a minute" and rows[2][7] == "Azure's default"
    fine = facts_of(tab([deployment("a", version="3")], [model("gpt-4o", "3", when(90))])[0]["Deployments and models"])
    assert fine == {"Deployments": ("1 deployment, none retired or retiring within 60 days", HEALTHY)}
    assert facts_of(tab()[0]["Deployments and models"]) == {"Deployments": ("none: nothing can be called on it yet", None)}
    quiet = facts_of(tab(deployments, models)[0]["Deployments and models"])  # read, nothing called it
    assert quiet["Deployment soon"][0].endswith("; no calls in the last 24 h")
    once = {REQUESTS: {("soon", "200"): [0] * 287 + [1]}}
    assert facts_of(tab(deployments, models, by_key=once)[0]["Deployments and models"])["Deployment soon"][0].endswith(
        "; 1 call in the last 24 h")
    blind = facts_of(tab(deployments, models, refuse=("/providers/Microsoft.Insights/metrics",))[0]["Deployments and models"])
    assert blind["Deployment soon"][0].endswith("by itself") and blind["Deployment held"][0].endswith("calls to it fail")


def test_capacity_in_words():
    rows = tab([deployment("p", sku="ProvisionedManaged", tokens=None, capacity=50),
                deployment("b", sku="GlobalBatch", tokens=None, capacity=7)])[0]["Deployments and models"]["table"]["rows"]
    assert {r[0]: r[3] for r in rows} == {"p": "50 PTU", "b": "7"}


def test_throttling_tokens_and_errors_per_deployment():
    by_key = {REQUESTS: {("chat", "200"): [40] * 288, ("chat", "429"): QUIET + [6] * 12,
                         ("embed", "200"): [100] * 288, ("embed", "429"): [5] + [0] * 287,
                         ("embed", "403"): [2] + [0] * 287, ("chat", "500"): QUIET + [1] * 12},
              TOKENS: {("chat",): [100] * 50 + [960] * 10, ("embed",): [200] * 60, ("nolimit",): [5] * 60},
              PTU: {("ptu",): [99] * 200 + [50] * 88}, ("AzureOpenAITimeToResponse", "PT1H"): {(): [100, 900]}}
    deployments = [deployment("chat", tokens=1000), deployment("embed", tokens=10000), deployment("nolimit", tokens=None)]
    sections, _ = tab(deployments, by_key=by_key, log_rows=[])
    shown = facts_of(sections["Requests and throttling"])
    assert shown["Throttled, chat"] == ("72 of 604 requests in the last hour (12%), 72 in 24 h", WARNING)
    assert "Throttled, embed" not in shown and "Throttled (429)" not in shown  # its 5 were earlier: chat's line says it
    assert shown["Tokens a minute, chat"] == ("busiest minute 960 of its 1,000 (96%) in the last hour", CRITICAL)
    assert shown["Tokens a minute, embed"][1] == HEALTHY and "Tokens a minute, nolimit" not in shown
    assert list(shown).index("Tokens a minute, chat") < list(shown).index("Tokens a minute, embed")  # busiest first
    assert shown["Provisioned use, ptu"] == ("busiest 5 minutes 50% in the last hour, 99% over 24 h (at 100% requests are "
                                             "throttled)", HEALTHY)
    assert shown["Server errors (5xx)"][0] == "12 in the last hour, 12 in 24 h"
    assert shown["Refused (401, 403)"][0].startswith("2 in 24 h")
    assert shown["Average time to answer, last hour"] == ("900 ms", None)
    assert "Settings → Thresholds → Server errors (5xx)" in sections["Requests and throttling"]["note"]
    earlier = {REQUESTS: {("chat", "200"): [40] * 288, ("chat", "429"): [9] + [0] * 287, ("chat", "500"): [3] + [0] * 287}}
    shown = facts_of(tab([deployment("chat")], by_key=earlier, log_rows=[])[0]["Requests and throttling"])
    assert shown["Throttled (429)"] == ("0 in the last hour, 9 in 24 h", None)
    assert shown["Server errors (5xx)"] == ("0 in the last hour, 3 in 24 h", None)  # over by now: not coloured
    assert facts_of(tab()[0]["Requests and throttling"]) == {"Requests": ("none in 24 h", None)}


def test_who_was_throttled_is_read_only_after_trouble():
    clients = []
    ok = {REQUESTS: {("chat", "200"): [40] * 288}}
    assert "Who was throttled or failed" not in tab(by_key=ok, clients=clients)[0] and not clients[0].posted
    assert facts_of(tab(by_key=ok)[0]["Requests and throttling"])["Server errors (5xx)"] == ("none in 24 h", HEALTHY)
    rows = [{"code": 429, "op": "ChatCompletions_Create", "deployment": "chat", "oid": "", "ip": "20.1.1.0", "hits": 12,
             "recent": 3, "newest": when(0)},
            {"code": 503, "op": "Embeddings_Create", "deployment": "embed", "oid": "", "ip": "", "hits": 1, "recent": 0,
             "newest": when(-0.5)}]
    for code in ("429", "408", "401", "503"):
        trouble = {REQUESTS: {("chat", "200"): [40] * 288, ("chat", code): [1] + [0] * 287}}
        section = tab(by_key=trouble, log_rows=rows)[0]["Who was throttled or failed"]
        assert section["table"]["rows"][0][:4] == ["someone with a key from 20.1.1.0", "chat", "ChatCompletions_Create",
                                                   "throttled: the deployment's tokens or requests a minute were used up"]
    assert section["table"]["rows"][1][0] == "someone with a key" and section["table"]["rows"][1][3] == "Azure failed the request"
    assert openai_logs.why_words(418) == "error 418"
    assert "path" not in openai_logs.QUERY and "properties_s" in openai_logs.QUERY  # fields picked from it, no path


def test_how_it_is_set_up():
    shown = tab(customSubDomainName="shop-ai")[0]["How it's set up"]
    assert facts_of(shown)["Key access"][1] == WARNING and shown["facts"][0]["setting"] is True
    assert facts_of(shown)["Address"][0].startswith("shop-ai") and "Foundry projects" not in facts_of(shown)
    off = facts_of(tab(kind="AIServices", disableLocalAuth=True)[0]["How it's set up"])
    assert off["Key access"] == ("off: callers sign in with Entra ID", None)
    assert off["Foundry projects"] == ("2: agents, search", None)
