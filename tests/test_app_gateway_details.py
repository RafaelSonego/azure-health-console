"""An Application Gateway's Details: backends by pool, 5xx judged by share and count, its WAF's last hour, listener
certificates (from the gateway or the Secrets tab's kept vault list) and TLS, on what Azure Monitor really answers."""
import base64
from datetime import datetime, timedelta, timezone

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.serialization import pkcs7
from cryptography.x509.oid import NameOID

from healthconsole.core import config
from healthconsole.core.explore import app_gateway, details
from healthconsole.core.model import CRITICAL, HEALTHY, WARNING
from tests.conftest import SUB, FakeClient, facts_of, monitor, series

GW = f"/subscriptions/{SUB}/resourceGroups/rg-edge/providers/Microsoft.Network/applicationGateways/shop-agw"
POLICY = f"/subscriptions/{SUB}/resourceGroups/rg-edge/providers/Microsoft.Network/ApplicationGatewayWebApplicationFirewallPolicies/shop-waf"
LIMITS = config.DEFAULTS["app_gateway"]
NOW = datetime.now(timezone.utc)


def certificate(days, name="shop.contoso.com", chain=True):
    """A served certificate's publicCertData as the gateway gives it: base64 PKCS#7 with its issuer, or bare DER."""
    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Contoso CA")])

    def build(subject, issuer, public, signer, expires):
        return (x509.CertificateBuilder().subject_name(subject).issuer_name(issuer).public_key(public)
                .serial_number(x509.random_serial_number()).not_valid_before(NOW - timedelta(days=400))
                .not_valid_after(expires).sign(signer, hashes.SHA256()))
    ca = build(ca_name, ca_name, ca_key.public_key(), ca_key, NOW + timedelta(days=3000))
    leaf = build(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]), ca_name, key.public_key(), ca_key,
                 NOW + timedelta(days=days, hours=1))
    raw = (pkcs7.serialize_certificates([ca, leaf], serialization.Encoding.DER) if chain
           else leaf.public_bytes(serialization.Encoding.DER))
    return base64.b64encode(raw).decode()


def pool(name, values):
    return ({"BackendSettingsPool": name}, values)


METRICS = {
    ("HealthyHostCount", POOLS := "BackendSettingsPool eq '*'"): series(pool("web~https", [2, 2]), pool("api~api", [1, 0]),
                                                                   pool("jobs~jobs", [3, 3])),
    ("UnhealthyHostCount", POOLS): series(pool("web~https", [0, 1]), pool("api~api", [1, 2]), pool("jobs~jobs", [0, 0])),
    ("ResponseStatus", "HttpStatusGroup eq '*'"): series(({"HttpStatusGroup": "2xx"}, [9000, 870]), ({"HttpStatusGroup": "4xx"}, [100]),
                                                         ({"HttpStatusGroup": "5xx"}, [25, 5])),
    ("BackendResponseStatus", "BackendServer eq '*' and HttpStatusGroup eq '*'"): series(
        ({"BackendServer": "10.0.1.4", "HttpStatusGroup": "2xx"}, [970]), ({"BackendServer": "10.0.1.4", "HttpStatusGroup": "5xx"}, [30]),
        ({"BackendServer": "10.0.1.5", "HttpStatusGroup": "2xx"}, [5000]), ({"BackendServer": "10.0.1.6", "HttpStatusGroup": "5xx"}, [0]),
        ({"BackendServer": "10.0.1.7", "HttpStatusGroup": "2xx"}, [95]), ({"BackendServer": "10.0.1.7", "HttpStatusGroup": "5xx"}, [5])),
    ("TlsProtocol", "TlsProtocol eq '*'"): series(({"TlsProtocol": "tlsv1.2"}, [800]), ({"TlsProtocol": "tlsv1"}, [12])),
    ("AzwafTotalRequests", "Action eq '*'"): series(({"action": "Block"}, [400]), ({"action": "Pass"}, [9000])),
    ("AzwafSecRule", "RuleID eq '*'"): series(({"RuleID": "942100"}, [300]), ({"RuleID": "200002"}, [60]), ({"RuleID": "123"}, [5])),
    ("AzwafCustomRule", "CustomRuleID eq '*'"): series(({"CustomRuleID": "blockbadbots"}, [35])),
    ("AzwafTotalRequests", "CountryCode eq '*' and Action eq 'Block'"): series(
        ({"CountryCode": "US", "Action": "Block"}, [300]), ({"CountryCode": "NL", "Action": "Block"}, [100])),
}


def gateway(**props):
    listener = lambda name, cert: {"name": name, "properties": {"sslCertificate": {"id": f"{GW}/sslCertificates/{cert}"}}}  # noqa: E731
    base = {"operationalState": "Running", "sku": {"tier": "WAF_v2"}, "firewallPolicy": {"id": POLICY},
            "autoscaleConfiguration": {"minCapacity": 2, "maxCapacity": 10},
            "httpListeners": [listener("shop-https", "shop"), listener("api-https", "kv-api"), listener("old-https", "gone")],
            "backendAddressPools": [{}, {}, {}], "sslPolicy": {"policyType": "Predefined", "policyName": "AppGwSslPolicy20150501"},
            "sslCertificates": [
                {"name": "shop", "id": f"{GW}/sslCertificates/shop", "properties": {"publicCertData": certificate(20)}},
                {"name": "kv-api", "id": f"{GW}/sslCertificates/kv-api",
                 "properties": {"keyVaultSecretId": "https://shop-kv.vault.azure.net/secrets/api-cert/abc123"}},
                {"name": "kv-other", "id": f"{GW}/sslCertificates/kv-other",
                 "properties": {"keyVaultSecretId": "https://other-kv.vault.azure.net/secrets/other"}},
                {"name": "gone", "id": f"{GW}/sslCertificates/gone", "properties": {"publicCertData": certificate(-2, chain=False)}},
                {"name": "spare", "id": f"{GW}/sslCertificates/spare", "properties": {"publicCertData": certificate(3)}}]}
    return {"id": GW, "name": "shop-agw", "type": "microsoft.network/applicationgateways", "properties": {**base, **props}}


KEPT = {"shop-kv": {"listed": {"secrets": [{"name": "API-cert", "properties": {"attributes": {
    "exp": int((NOW + timedelta(days=5, hours=1)).timestamp())}}}]}}}


def tab(row=None, metrics=None, policy_mode="Prevention", limits=None):
    asked = []
    row = row or gateway()
    client = FakeClient([row], {"/providers/Microsoft.Insights/metrics": monitor(METRICS if metrics is None else metrics, asked),
                                "applicationgatewaywebapplicationfirewallpolicies/shop-waf": {
                                    "properties": {"policySettings": {"mode": policy_mode}}}},
                        query_handlers=[("tolower(id) ==", lambda kql: [row])])
    out = details.details(client, GW, app_gateway_limits=limits, vault_entry=lambda name: KEPT.get(name))
    return {s["title"]: s for s in out["sections"]}, out["errors"], asked


def test_backends_now_by_pool_say_which_is_down_and_which_server_answers_5xx():
    sections, errors, _ = tab()
    backends = sections["Backends now"]
    facts = facts_of(backends)
    assert errors == []
    assert facts["api (via api)"] == ("none of 2 healthy: requests to it get 502 Bad Gateway", CRITICAL)  # newest 5 min
    assert facts["web (via https)"] == ("1 of 3 unhealthy", WARNING)
    assert facts["jobs (via jobs)"] == ("3 of 3 healthy", HEALTHY)
    assert facts["10.0.1.4 answered 5xx"] == ("30 of 1,000 (3.0%)", WARNING)  # 30 errors: counted by share
    assert facts["10.0.1.7 answered 5xx"] == ("5 of 100 (5.0%)", HEALTHY)  # listed, but 5 errors is under the minimum
    assert "10.0.1.5 answered 5xx" not in facts and "10.0.1.6 answered 5xx" not in facts
    assert [f["label"] for f in backends["facts"][3:]] == ["10.0.1.4 answered 5xx", "10.0.1.7 answered 5xx"]  # most first
    assert all(f["signal"] == "UnhealthyHostCount" for f in backends["facts"][:3])  # Overview lists the signal once


def test_5xx_count_by_share_only_from_the_minimum_and_by_count_at_any_volume():
    level = lambda bad, total: app_gateway.error_level(bad, total, LIMITS)  # noqa: E731
    assert level(3, 10) == HEALTHY  # 30%, but three errors in a quiet hour is noise
    assert level(19, 100) == HEALTHY and level(20, 100) == CRITICAL  # the minimum, then 20% is red
    assert level(20, 2000) == WARNING and level(20, 2001) == HEALTHY  # 1% is yellow, just under isn't
    assert level(100, 2000) == CRITICAL  # 5%
    assert level(1000, 1_000_000_000) == WARNING and level(999, 1_000_000_000) == HEALTHY  # a billion requests
    assert level(10_000, 1_000_000_000) == CRITICAL
    assert level(0, 0) is None
    sections, _, _ = tab()
    responses = facts_of(sections["Responses, last hour"])
    assert responses["Server errors (5xx)"] == ("30 of 10,000 (0.3%)", HEALTHY)
    assert responses["Requests"] == ("10,000", None) and responses["4xx"] == ("100", None)
    strict = dict(LIMITS, errors_warning_percent=0.2)
    assert facts_of(tab(limits=strict)[0]["Responses, last hour"])["Server errors (5xx)"][1] == WARNING  # the settings count
    assert "Settings → Thresholds → Server errors (5xx)" in sections["Responses, last hour"]["note"]


def test_the_waf_says_what_it_blocked_which_rules_and_from_where_without_colour():
    sections, _, asked = tab()
    waf = facts_of(sections["Web application firewall, last hour"])
    assert waf["Policy"] == ("shop-waf, Prevention mode", None)
    assert waf["Requests blocked"] == ("400", None) and waf["Requests let through"] == ("9,000", None)
    assert waf["Managed rule 942100: SQL injection"] == ("300 times", None)
    assert waf["Managed rule 200002: a request body it couldn't parse"] == ("60 times", None)
    assert waf["Managed rule 123"] == ("5 times", None)  # an ID it doesn't know: named as is
    assert waf["Custom rule blockbadbots"] == ("35 times", None)
    assert waf["Blocked requests came from"] == ("US 300 · NL 100", None)
    assert ("AzwafSecRule", "RuleID eq '*'", "5") in asked
    detection = sections_of_mode("Detection")
    assert detection["Policy"] == ("shop-waf, Detection mode", WARNING)
    policy_fact = tab(policy_mode="Detection")[0]["Web application firewall, last hour"]["facts"][0]
    assert policy_fact.get("setting") is True  # how it's set up: not on Overview


def sections_of_mode(mode):
    return facts_of(tab(policy_mode=mode)[0]["Web application firewall, last hour"])


def test_no_waf_reads_on_a_gateway_without_one_and_quiet_hours_say_so():
    row = gateway(firewallPolicy=None)
    sections, _, asked = tab(row)
    assert "Web application firewall, last hour" not in sections
    assert not [a for a in asked if a[0].startswith("Azwaf")]
    built_in = gateway(firewallPolicy=None, webApplicationFirewallConfiguration={"firewallMode": "Detection"})
    quiet = facts_of(tab(built_in, metrics={})[0]["Web application firewall, last hour"])
    assert quiet["Policy"] == ("built-in settings, Detection mode", WARNING)
    assert quiet["Requests inspected"] == ("none in the last hour", None)
    empty = tab(metrics={})[0]
    assert facts_of(empty["Backends now"]) == {"Backend hosts": ("none reported in the last hour", None)}
    assert facts_of(empty["Responses, last hour"])["Server errors (5xx)"] == ("0", None)


def test_listener_certificates_expire_from_the_gateway_or_the_kept_vault_list():
    certs = facts_of(tab()[0]["Listener certificates (5)"])
    in_20 = (NOW + timedelta(days=20, hours=1)).date().isoformat()
    assert certs["shop"] == (f"for shop-https, shop.contoso.com, expires {in_20} (in 20 days)", WARNING)  # the leaf, not its CA
    assert certs["kv-api"][1] == CRITICAL and certs["kv-api"][0].startswith("for api-https, from Key Vault shop-kv, expires ")
    assert certs["kv-other"] == ("from Key Vault other-kv: open Secrets to read its expiry", None)  # vault not kept
    assert certs["gone"][1] == CRITICAL and "expired" in certs["gone"][0]  # bare DER, not PKCS#7
    assert certs["spare"][1] is None and certs["spare"][0].endswith("· no listener uses it")  # serves nothing


def test_tls_names_its_lowest_version_as_a_setting_and_who_still_uses_old_ones():
    tls = tab()[0]["TLS"]
    facts = facts_of(tls)
    assert facts["Lowest TLS it accepts"] == ("TLS 1.0 (AppGwSslPolicy20150501): TLS 1.0 is retired by browsers", WARNING)
    assert tls["facts"][0]["setting"] is True
    assert facts["Connections on TLS 1.2"] == ("800", None) and facts["Connections on TLS 1.0"] == ("12", None)
    modern = facts_of(tab(gateway(sslPolicy={"policyType": "CustomV2", "minProtocolVersion": "TLSv1_2"}))[0]["TLS"])
    assert modern["Lowest TLS it accepts"] == ("TLS 1.2 (CustomV2)", None)


def test_the_gateway_facts_and_a_refused_metric_read_named():
    sections, errors, _ = tab()
    head = facts_of(sections["Application Gateway"])
    assert head["Capacity"] == ("autoscale 2–10 instances", None) and head["WAF policy"] == ("shop-waf", None)
    assert head["Operational state"] == ("Running", HEALTHY) and head["Listeners"] == (3, None)

    from healthconsole.core.arm import AccessDenied

    def refused(params):
        raise AccessDenied(f"{GW}/providers/Microsoft.Insights/metrics")
    row = gateway()
    client = FakeClient([row], {"/providers/Microsoft.Insights/metrics": refused},
                        query_handlers=[("tolower(id) ==", lambda kql: [row])])
    out = details.details(client, GW)
    assert out["errors"] == [str(AccessDenied(f"{GW}/providers/Microsoft.Insights/metrics"))]  # named once
    assert {s["title"] for s in out["sections"]} >= {"Backends now", "Listener certificates (5)", "TLS"}


@pytest.mark.parametrize("stored, name, found", [({"/subscriptions/s/resourcegroups/r/providers/microsoft.keyvault/vaults/shop-kv": {"at": "x"}}, "Shop-KV", True),
                                                 ({"/subscriptions/s/resourcegroups/r/providers/microsoft.keyvault/vaults/shop-kv2": {"at": "x"}}, "shop-kv", False)])
def test_a_kept_vault_is_found_by_the_name_in_a_key_vault_url(tmp_path, stored, name, found):
    from healthconsole.core import keyvault_store
    store = keyvault_store.VaultStore(tmp_path / "kv.json.gz", 3)
    store.vaults = stored
    assert (store.by_name(name) is not None) is found
