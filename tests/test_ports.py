"""What a port in an NSG rule is: the team's names, then the cluster behind the NSG, then the well-known table, and a
plain "not known" with where to name it; risky ports open to the internet in yellow."""
import pytest

from healthconsole.core import config, port_table, ports, security
from healthconsole.core.explore import aks, network_path, network_ports
from healthconsole.core.model import WARNING

from tests.conftest import FakeClient, rid

VNET = rid("net", "Microsoft.Network/virtualNetworks", "spoke")
NODES = f"{VNET}/subnets/aks-nodes"
NSG = rid("net", "Microsoft.Network/networkSecurityGroups", "nodes-nsg")
CLUSTER = rid("app", "Microsoft.ContainerService/managedClusters", "shop-aks")


def rule(name, direction, priority, ports_, access="Allow", source="VirtualNetwork"):
    many = {"destinationPortRanges": ports_} if isinstance(ports_, list) else {"destinationPortRange": ports_}
    return {"name": name, "properties": {"priority": priority, "direction": direction, "access": access,
                                         "protocol": "Tcp", "sourceAddressPrefix": source, **many}}


def nsg(*rules):
    return {"id": NSG, "name": "nodes-nsg", "type": "microsoft.network/networksecuritygroups",
            "properties": {"subnets": [{"id": NODES}], "securityRules": list(rules)}}


def tab(*rules, settings=None, handlers=None):
    out = network_path.network_path(FakeClient([nsg(*rules)], query_handlers=handlers), NSG, port_settings=settings)
    return out["sections"]


def by_port(sections):
    found = next(s for s in sections if s["kind"] == "ports")
    return {r["cells"][0]: r for r in found["rows"]}


def test_the_team_names_come_first_then_the_cluster_then_the_well_known_table():
    book = ports.Book({"9449": "Payments API", 3000: "Our dashboard"}, {3000: ["web/front (Service)"],
                                                                        8080: ["shop/cart (pod)"]})
    assert book.describe("9449")["what"] == "Payments API" and book.describe("9449")["source"] == ports.TEAM
    team = book.describe("3000")  # the team's name wins, the cluster's users still show
    assert team["what"] == "Our dashboard" and team["source"] == "Your settings; This cluster: web/front (Service)"
    cluster = book.describe("8080")
    assert cluster["what"] == "In this cluster: shop/cart (pod)" and cluster["note"].startswith("Usually HTTP alternate")
    known = book.describe("22")
    assert (known["what"], known["source"], known["sensitive"]) == ("SSH", ports.WELL_KNOWN, False)


def test_a_port_nothing_knows_says_so_and_where_to_name_it():
    unknown = ports.Book().describe("24321")
    assert unknown["what"] == "Not a well-known port" and unknown["source"] == "–"
    assert "Settings (Port names)" in unknown["note"] and ports.IANA_SEARCH.format(24321) in unknown["note"]
    assert "cluster" not in unknown["note"]  # no cluster was asked
    assert ports.Book(cluster={}).describe("24321")["note"].startswith("Nothing in the cluster uses it either.")


def test_ranges_are_named_whole_by_their_ports_or_by_what_they_include():
    book = ports.Book(cluster={31321: ["shop/payments (NodePort)"]})
    nodeports = book.describe("30000-32767")
    assert nodeports["what"] == "Kubernetes NodePorts" and "shop/payments (NodePort)" in nodeports["source"]
    assert book.describe("15020-15021")["what"] == "Istio: merged metrics (15020), Istio: health (15021)"
    wide = book.describe("10240-10260")
    assert wide["what"] == "A range of 21 ports" and "kubelet API (10250)" in wide["note"] and wide["sensitive"]
    assert "worth guarding: kubelet API (10250)" in wide["note"]
    assert book.describe("41000-41010")["what"] == "A range of 11 ports"
    assert book.describe("*") is None and book.describe("web") is None


def test_the_narrowest_entry_names_a_port_inside_a_known_range():
    assert ports.name(11500) == "Azure SQL redirect" and ports.name(27018) == "MongoDB" and ports.name(9449) == ""
    wanted = [(50, 50, "narrow", ""), (1, 100, "wide", "")]
    assert ports.table({"1-100": "wide", "50": "narrow", "x": "bad", "0": "bad"}) == wanted
    assert all(ports.span(k) for k in port_table.KNOWN) and set(port_table.SENSITIVE) <= {
        p for low, high, *_ in ports.WELL_KNOWN_TABLE for p in range(low, high + 1)}


def test_security_names_risky_ports_from_the_shared_table():
    assert security.risky_named(["20-25"], [22, 3389]) == ["SSH (22)"]
    assert security.risky_named(["*"]) == ["all ports"] and security.risky_named(["443"]) == []
    assert security.risky_named(["9000-9500"], [9449]) == ["port (9449)"]


def test_an_nsg_gets_its_ports_table_after_its_outbound_rules_and_internet_ssh_turns_yellow():
    sections = tab(rule("ssh", "Inbound", 100, "22", source="Internet"), rule("kubelet", "Inbound", 110, ["10250", "24321"]),
                   rule("ro-out", "Outbound", 100, "10255"), settings={"risky": [22]})
    kinds = [s["kind"] for s in sections]
    assert kinds[:3] == ["nsg", "nsg", "ports"] and sections[2]["title"] == "What these ports are · nodes-nsg"
    inbound = {r["cells"][1]: r for r in sections[0]["rows"]}
    assert inbound["ssh"]["status"] == WARNING and inbound["ssh"]["note"].startswith("SSH (22) open to the internet")
    assert inbound["kubelet"]["status"] is None  # from inside the network
    rows = by_port(sections)
    assert list(rows) == ["22", "10250", "10255", "24321"]
    assert rows["10250"]["status"] == WARNING  # sensitive and let in
    assert rows["10255"]["status"] is None  # sensitive, but only in an outbound rule


def test_a_deny_rule_from_the_internet_is_not_an_opening():
    sections = tab(rule("no-ssh", "Inbound", 100, "22", access="Deny", source="Internet"), settings={"risky": [22]})
    assert sections[0]["rows"][0]["note"] == "" and sections[0]["rows"][0]["status"] == WARNING  # a deny, as before


def test_the_cluster_behind_the_nsg_names_the_ports_it_uses(monkeypatch):
    class Kube:
        def items(self, path):
            return {"/api/v1/services": [{"metadata": {"namespace": "shop", "name": "payments"},
                                          "spec": {"ports": [{"port": 24321, "targetPort": 8080, "nodePort": 31321}]}}],
                    "/api/v1/pods": [{"metadata": {"namespace": "logs", "name": "fluent-x1",
                                                   "ownerReferences": [{"kind": "DaemonSet", "name": "fluent"}]},
                                      "spec": {"hostNetwork": True, "containers": [{"ports": [{"containerPort": 24231}]}]}},
                                     {"metadata": {"namespace": "shop", "name": "cart-7d9f-abc12",
                                                   "ownerReferences": [{"kind": "ReplicaSet", "name": "cart-7d9f"}]},
                                      "spec": {"containers": [{"ports": [{"containerPort": 9449, "hostPort": 9449}]}]}}]}[path]
    asked = []
    monkeypatch.setattr(aks, "_connect", lambda client, cid, settings: (asked.append(cid), (Kube(), None))[1])
    clusters = [("managedclusters", lambda kql: [{"id": CLUSTER, "name": "shop-aks"}] if NODES.lower() in kql else [])]
    sections = tab(rule("agents", "Inbound", 100, ["24321", "24231", "9449", "8080"]), handlers=clusters)
    rows = by_port(sections)
    assert asked == [CLUSTER]
    assert rows["24321"]["cells"][1] == "In this cluster: shop/payments (Service)"
    assert rows["24231"]["cells"][1] == "In this cluster: logs/fluent (on the node)"
    assert rows["9449"]["cells"][1] == "In this cluster: shop/cart (on the node)"
    assert rows["8080"]["cells"][1] == "In this cluster: shop/payments (Service's pods)"


def test_a_cluster_that_cant_be_asked_is_named_and_the_table_still_shows(monkeypatch):
    monkeypatch.setattr(aks, "_connect", lambda *a: (None, "no network path to the API server"))
    clusters = [("managedclusters", lambda kql: [{"id": CLUSTER, "name": "shop-aks"}])]
    found = next(s for s in tab(rule("a", "Inbound", 100, "443"), handlers=clusters) if s["kind"] == "ports")
    assert found["note"] == "Couldn't ask shop-aks: no network path to the API server"
    assert found["rows"][0]["cells"][1] == "HTTPS"
    unknown = by_port(tab(rule("a", "Inbound", 100, "24321"), handlers=clusters))["24321"]
    assert "cluster" not in unknown["note"]  # it wasn't asked, so it can't say nothing there uses the port


def test_no_cluster_behind_the_nsg_reads_nothing_from_kubernetes(monkeypatch):
    monkeypatch.setattr(aks, "_connect", lambda *a: pytest.fail("asked a cluster"))
    rows = by_port(tab(rule("a", "Inbound", 100, "24321")))
    assert "cluster" not in rows["24321"]["note"]


def test_a_pod_owner_is_its_workload():
    owner = network_ports._owner
    assert owner({"name": "web-5d-x", "ownerReferences": [{"kind": "ReplicaSet", "name": "web-5d"}]}) == "web"
    assert owner({"name": "db-0", "ownerReferences": [{"kind": "StatefulSet", "name": "db"}]}) == "db"
    assert owner({"name": "solo"}) == "solo"


@pytest.mark.parametrize("value,ok", [("{9449: Payments API}", True), ('{"19100-19899": Vendor}', True),
                                      ("{70000: x}", False), ("{9449: ''}", False), ("{web: x}", False), ("[9449]", False)])
def test_the_port_names_setting_is_checked(value, ok, tmp_path):
    file = tmp_path / "c.yaml"
    file.write_text(f"network:\n  port_names: {value}\n")
    if ok:
        assert config.load(str(file))["network"]["port_names"]
    else:
        with pytest.raises(config.ConfigError, match="port_names"):
            config.load(str(file))


def test_port_names_saved_from_the_page_round_trip_through_the_file(tmp_path):
    from healthconsole.core import settings_file
    file = tmp_path / "config.yaml"
    saved = settings_file.apply(file, {"network.port_names": {"9449": "Payments API", "19100-19899": "Vendor agents"}})
    assert saved["network"]["port_names"] == {"9449": "Payments API", "19100-19899": "Vendor agents"}
    assert config.load(str(file))["network"]["port_names"]["9449"] == "Payments API"
    with pytest.raises(config.ConfigError, match="port_names"):
        settings_file.apply(file, {"network.port_names": {"bad line": ""}})
    assert config.load(str(file))["network"]["port_names"]  # a refused save writes nothing
