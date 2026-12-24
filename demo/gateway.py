"""The demo's Application Gateway: overall its 5xx are a sliver of its traffic, but one checkout backend is down and the
other answers 5xx; its WAF blocks a SQL injection probe and trips on request bodies it can't parse; the shop
certificate expires in 9 days, another comes from Key Vault; it still accepts TLS 1.1."""
import base64
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from .base import RG, metric_payload, resource, rid

GW_ID = rid(RG, "Microsoft.Network/applicationGateways", "demo-shop-agw")
POLICY_ID = rid(RG, "Microsoft.Network/ApplicationGatewayWebApplicationFirewallPolicies", "demo-shop-agw-waf")


def _certificate(days):
    """The shop certificate's public part as the gateway shows it (DER, base64), made up here."""
    key, now = ec.generate_private_key(ec.SECP256R1()), datetime.now(timezone.utc)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "shop.contoso.example")])
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number()).not_valid_before(now - timedelta(days=80))
            .not_valid_after(now + timedelta(days=days, hours=1)).sign(key, hashes.SHA256()))
    return base64.b64encode(cert.public_bytes(serialization.Encoding.DER)).decode()


def _child(kind, name, **properties):
    return {"name": name, "id": f"{GW_ID}/{kind}/{name}", "properties": properties}


RESOURCES = [
    resource(RG, "Microsoft.Network/applicationGateways", "demo-shop-agw", properties={
        "operationalState": "Running", "provisioningState": "Succeeded", "sku": {"name": "WAF_v2", "tier": "WAF_v2"},
        "autoscaleConfiguration": {"minCapacity": 2, "maxCapacity": 10}, "enableHttp2": True,
        "firewallPolicy": {"id": POLICY_ID},
        "sslPolicy": {"policyType": "Predefined", "policyName": "AppGwSslPolicy20170401"},
        "sslCertificates": [_child("sslCertificates", "shop-contoso", publicCertData=_certificate(9)),
                            _child("sslCertificates", "api-contoso",
                                   keyVaultSecretId="https://demo-shop-kv.vault.azure.net/secrets/api-contoso")],
        "httpListeners": [_child("httpListeners", "shop-https", protocol="Https", hostNames=["shop.contoso.example"],
                                 sslCertificate={"id": f"{GW_ID}/sslCertificates/shop-contoso"}),
                          _child("httpListeners", "api-https", protocol="Https", hostNames=["api.contoso.example"],
                                 sslCertificate={"id": f"{GW_ID}/sslCertificates/api-contoso"})],
        "backendAddressPools": [_child("backendAddressPools", "checkout", backendAddresses=[
            {"ipAddress": "10.20.1.4"}, {"ipAddress": "10.20.1.5"}]),
            _child("backendAddressPools", "web", backendAddresses=[{"fqdn": "demo-shop-web.azurewebsites.net"}])]}),
    resource(RG, "Microsoft.Network/ApplicationGatewayWebApplicationFirewallPolicies", "demo-shop-agw-waf", properties={
        "policySettings": {"mode": "Prevention", "state": "Enabled", "requestBodyCheck": True},
        "managedRules": {"managedRuleSets": [{"ruleSetType": "Microsoft_DefaultRuleSet", "ruleSetVersion": "2.1"}]},
        "customRules": [{"name": "geoblock", "priority": 10, "ruleType": "MatchRule", "action": "Block"}],
        "applicationGateways": [{"id": GW_ID}]}),
]


def _split(**dims):
    return tuple(dims.items())


METRICS = {
    ("HealthyHostCount", "BackendSettingsPool eq '*'"): {"checkout~https": [2] * 9 + [1, 1, 1], "web~https": [1] * 12},
    ("UnhealthyHostCount", "BackendSettingsPool eq '*'"): {"checkout~https": [0] * 9 + [1, 1, 1], "web~https": [0] * 12},
    ("ResponseStatus", "HttpStatusGroup eq '*'"): {
        _split(HttpStatusGroup="2xx"): [48000], _split(HttpStatusGroup="4xx"): [900], _split(HttpStatusGroup="5xx"): [90]},
    ("BackendResponseStatus", "BackendServer eq '*' and HttpStatusGroup eq '*'"): {
        _split(BackendServer="10.20.1.5", HttpStatusGroup="2xx"): [1410],
        _split(BackendServer="10.20.1.5", HttpStatusGroup="5xx"): [90],
        _split(BackendServer="10.20.1.4", HttpStatusGroup="2xx"): [20000]},
    ("TlsProtocol", "TlsProtocol eq '*'"): {_split(TlsProtocol="tlsv1.2"): [40000], _split(TlsProtocol="tlsv1.1"): [35]},
    ("AzwafTotalRequests", "Action eq '*'"): {_split(action="Block"): [1250], _split(action="Pass"): [47740]},
    ("AzwafSecRule", "RuleID eq '*'"): {_split(RuleID="942100"): [800], _split(RuleID="200002"): [300]},
    ("AzwafCustomRule", "CustomRuleID eq '*'"): {_split(CustomRuleID="geoblock"): [150]},
    ("AzwafTotalRequests", "CountryCode eq '*' and Action eq 'Block'"): {
        _split(CountryCode="NL", Action="Block"): [700], _split(CountryCode="US", Action="Block"): [400]},
}


def arm_get(lowered, query):
    """The gateway's metrics, or None."""
    if lowered == f"{GW_ID.lower()}/providers/microsoft.insights/metrics":
        found = METRICS.get((query.get("metricnames"), query.get("$filter")))
        return metric_payload(query.get("metricnames"), query, found) if found else {"value": []}
    return None
