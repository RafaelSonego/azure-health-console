"""What the ports in a Network tab's NSG rules are: a table after each NSG's rules (ports.Book), inbound rules that let
the internet reach a risky port in yellow, and what an AKS cluster behind the NSG runs on its ports, asked from the
cluster itself. Reads only, when the tab opens."""
from .. import exposure, ids, ports, security
from ..arm import kql_list
from ..model import WARNING
from . import aks
from .network_reads import line, props, read, ref, section

COLUMNS = ["Port", "What it is", "Where from"]
MAX_CLUSTERS = 2  # an NSG shared by more clusters names the first two
LISTS = {"services": "/api/v1/services", "pods": "/api/v1/pods"}


def annotate(client, out, nsgs, settings, errors):
    """Adds the ports to the NSG tables in `out` (the tab's result). `nsgs`: {ID: NSG row} on the page; `settings`:
    {"names": network.port_names, "risky": security.risky_ports, "aks": the aks settings}."""
    groups = [out["sections"], *(s["sections"] for s in out.get("subnets") or [])]
    if not any(s.get("nsg") for group in groups for s in group):
        return
    cluster, note = cluster_ports(client, nsgs, settings.get("aks"), errors)
    book = ports.Book(settings.get("names"), cluster)
    for group in groups:
        group[:] = with_ports(group, book, settings.get("risky"), note)


def with_ports(sections, book, risky, note=""):
    """The sections with each NSG's inbound rules judged and its ports table after its outbound rules."""
    out, rules = [], {}
    for s in sections:
        out.append(s)
        if not s.get("nsg"):
            continue
        if s["direction"] == "Inbound":
            for row in s["rows"]:
                _judge(row, risky)
        rules.setdefault(s["nsg"], []).extend(s["rows"])
        if s["direction"] == "Outbound":
            out.append(_ports_section(s, rules.pop(s["nsg"]), book, note))
    return out


def _judge(row, risky):
    """An Allow rule from the internet to a risky port turns yellow, saying which ports."""
    if not row["allow"] or not any(src.lower() in security.INTERNET for src in row["sources"]):
        return
    named = security.risky_named(row["ports"], risky)
    if named:
        row["status"] = WARNING
        row["note"] = (f"{', '.join(named)} open to the internet: limit the source to known addresses, or reach it "
                       "through Bastion or a VPN.")


def _ports_section(outbound, rows, book, note):
    let_in = {p for r in rows if r["inbound"] and r["allow"] for p in r["ports"]}
    found = [book.describe(p) for p in dict.fromkeys(p for r in rows for p in r["ports"])]
    found = sorted((f for f in found if f), key=lambda f: ports.span(f["port"]))
    lines = [line(f["port"], f["what"], f["source"], note=f["note"],
                  status=WARNING if f["sensitive"] and f["port"] in let_in else None) for f in found]
    name = outbound["title"].split(" · ", 1)[1]
    return section("ports", f"What these ports are · {name}", COLUMNS, lines, note, setting=True)


def cluster_ports(client, nsgs, kube_settings, errors):
    """({port: ["namespace/name (how)"]}, note) from the AKS clusters whose nodes these NSGs cover (on the nodes'
    subnet or in the node resource group); None for the ports when none does or none could be asked."""
    subnets = sorted({ref(s) for n in nsgs.values() for s in props(n).get("subnets") or []} - {""})
    groups = sorted({ids.resource_group_of(i).lower() for i in nsgs})
    where = " or ".join(x for x in (f"subnet in ({kql_list(subnets)})" if subnets else "",
                                    f"nodeGroup in ({kql_list(groups)})" if groups else "") if x)
    if not where:
        return None, ""
    found = read(errors, "Resource Graph", lambda: client.query(
        f"Resources | where type =~ '{exposure.AKS_TYPE}' | mv-expand pool = properties.agentPoolProfiles"
        " | extend subnet = tolower(tostring(pool.vnetSubnetID)), nodeGroup = tolower(tostring(properties.nodeResourceGroup))"
        f" | where {where} | project id, name"), [])
    clusters = list({r["id"].lower(): r for r in found}.values())[:MAX_CLUSTERS]
    if not clusters:
        return None, ""
    index, why = {}, []
    for c in clusters:
        failed = _read_cluster(client, c["id"], kube_settings, index)
        if failed:
            why.append(f"{c['name']}: {failed}")
    note = f"Couldn't ask {'; '.join(why)}" if why else ""
    return (None if len(why) == len(clusters) else index), note  # None: no cluster answered


def _read_cluster(client, cluster_id, kube_settings, index):
    """Adds what the cluster runs on each port to `index`; why it couldn't, or ""."""
    k, why = aks._connect(client, cluster_id, kube_settings)
    if k is None:
        return why
    try:
        services, pods = k.items(LISTS["services"]), k.items(LISTS["pods"])
    except Exception as error:  # a list the identity can't read: the table still shows, without the cluster
        return str(error).splitlines()[0][:200]
    for port, user in [*service_ports(services), *pod_ports(pods)]:
        index.setdefault(port, []).append(user)
    return ""


def service_ports(services):
    """(port, "namespace/name (how)") for each Service's port, NodePort and target port."""
    for s in services:
        meta, spec = s.get("metadata") or {}, s.get("spec") or {}
        who = f"{meta.get('namespace')}/{meta.get('name')}"
        for p in spec.get("ports") or []:
            yield p.get("port"), f"{who} (Service)"
            if p.get("nodePort"):
                yield p["nodePort"], f"{who} (NodePort)"
            if isinstance(p.get("targetPort"), int) and p["targetPort"] != p.get("port"):
                yield p["targetPort"], f"{who} (Service's pods)"


def pod_ports(pods):
    """(port, "namespace/owner (how)") for each container port; on the node itself for host ports and host network."""
    for pod in pods:
        meta, spec = pod.get("metadata") or {}, pod.get("spec") or {}
        who = f"{meta.get('namespace')}/{_owner(meta)}"
        for c in spec.get("containers") or []:
            for p in c.get("ports") or []:
                if p.get("hostPort"):
                    yield p["hostPort"], f"{who} (on the node)"
                elif p.get("containerPort"):
                    yield p["containerPort"], f"{who} ({'on the node' if spec.get('hostNetwork') else 'pod'})"


def _owner(meta):
    """The workload a pod belongs to: its owner, without a ReplicaSet's hash."""
    owner = next(iter(meta.get("ownerReferences") or []), {})
    name = owner.get("name") or meta.get("name") or "?"
    return name.rsplit("-", 1)[0] if owner.get("kind") == "ReplicaSet" else name
