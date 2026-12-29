"use strict";

// ------------------------------------------------------------------ network
// How traffic reaches a resource and leaves it, for an incident: its own network settings, the network around it
// (interfaces, load balancers, private endpoints and their DNS, subnets), its firewall, and what changed on any of
// them. Red marks two values that must agree and don't, or a part of the path that is down.

const EXPOSURE_STATUS = { open: "warning", unchecked: "info" };
const portalArrow = (id) => portalLinkHtml(id, { label: "↗", title: "Open it in the Azure portal" });
const statusCell = (status) => markup(status ? pill(status) : "");

async function tabNetwork(node, body) {
  const hours = timelineWindow();
  const data = await exploreGet("network", node, { hours });
  badgeFindings(node, "network", data);
  body.innerHTML = `<p class="muted">How traffic reaches this resource and leaves it, and what changed on the way.
      <strong>Red</strong> marks two values that should agree and don't, or a part of the path that is down.</p>`
    + networkPartsHtml(data) + networkChangesHtml(data.changes, hours) + networkCommandsHtml(data.commands)
    + noticesHtml(data.errors);
  if (!body.netOpenWired) {  // once per tab body (it outlives each drawing)
    body.netOpenWired = true;
    body.addEventListener("click", (event) => {
      const open = event.target.closest("[data-net-open]");
      if (!open) return;
      const { id, tab } = JSON.parse(open.dataset.netOpen);
      openResource({ kind: "resource", id, name: id.split("/").pop() }, { tab });
    });
  }
  body.querySelector("#net-window").addEventListener("change", (event) => {
    stored.set("ahc.timelineWindow", event.target.value);
    renderTab(node, "network");
  });
}

// The parts of the path, the ones with a problem first.
function networkPartsHtml(data) {
  const parts = [[data.facts, data.facts.length ? `<h4>Its network settings</h4>${factsHtml({ facts: worstFirst(data.facts) })}` : ""],
    ...data.sections.map((s) => [s, networkSectionHtml(s, "h4")]),
    [data.endpoints, networkEndpointsHtml(worstFirst(data.endpoints), Boolean(data.firewall))],
    [data.zones, networkZonesHtml(worstFirst(data.zones), data.endpoints.length > 0)],
    ...data.subnets.map((s) => [s, networkSubnetHtml(s)]),
    [data.firewall, networkFirewallHtml(data.firewall)]];
  return worstFirst(parts, ([value]) => value).map(([, html]) => html).join("");
}

// Rules and routes are read in their own order, so theirs never changes.
const networkRows = (s) => (s.kind === "routes" || s.columns[0] === "Priority" ? s.rows : worstFirst(s.rows));

// One table from the server: its rows' cells, then a status and what it means when any row has one.
function networkSectionHtml(s, heading = "h5") {
  const judged = s.rows.some((r) => r.status || r.note);
  const head = `<${heading}>${esc(s.title)}</${heading}>${s.note ? `<p class="muted">${esc(s.note)}</p>` : ""}`;
  if (!s.rows.length) return s.note ? head : "";
  return head + table(judged ? [...s.columns, "", "What it means"] : s.columns, networkRows(s).map((r) => [
    r.open ? markup(`<button type="button" class="link" data-net-open="${esc(JSON.stringify(r.open))}"
      title="Open its ${esc(r.open.tab)} tab">${esc(r.cells[0])}</button> ${portalArrow(r.open.id)}`)
      : r.id ? markup(`${esc(r.cells[0])} ${portalArrow(r.id)}`) : r.cells[0], ...r.cells.slice(1),
    ...(judged ? [statusCell(r.status), r.note] : [])]), `net-${s.kind}`);
}

// "None" only where private endpoints are an option: what has a firewall (storage, SQL, Key Vault…).
function networkEndpointsHtml(endpoints, hasFirewall) {
  if (!endpoints.length) {
    return hasFirewall ? `<h4>Private endpoints</h4><p class="muted">None: it's reached through its public endpoint only (see Firewall).</p>` : "";
  }
  return "<h4>Private endpoints</h4>" + endpoints.map((e) => `<h5>${esc(e.name)} ${portalArrow(e.id)} ${e.state_status ? pill(e.state_status) : ""}
      <span class="muted">connection ${esc(e.state)}${e.group ? ` · ${esc(e.group)}` : ""}</span></h5>`
    + table(["Name callers use", "Endpoint's IP", "Private DNS answers", "Zone", "", "What it means"], worstFirst(e.names).map((n) => [
      n.fqdn, n.ip, n.dns_ips.join(", ") || "–", n.zone || "–", statusCell(n.status), n.note]), "net-names")).join("");
}

function networkZonesHtml(zones, withEndpoints) {
  if (!zones.length) return "";
  const links = (z) => z.links.map((l) => `${esc(l.vnet)}${l.registration ? ' <span class="muted">(auto-registration)</span>' : ""}${
    l.status !== "healthy" ? ` ${pill(l.status)} <span class="muted">${esc(l.state)}</span>` : ""}`).join("<br>") || "none";
  return `<h4>Private DNS zones</h4><p class="muted">A name answers the private IP only from a network linked to its zone,
      or one whose DNS servers forward to a linked one.</p>`
    + table(["Zone", "Linked virtual networks", ...(withEndpoints ? ["The endpoint's own network"] : []), "", "What it means"],
      zones.map((z) => [markup(`${esc(z.name)} ${portalArrow(z.id)}`), markup(links(z)),
        ...(withEndpoints ? [z.endpoint_vnet_linked ? "linked" : "not linked"] : []), statusCell(z.status), z.note]), "net-zones");
}

function networkSubnetHtml(s) {
  return `<h4>Network: ${esc(s.vnet_name)} / ${esc(s.name)} ${portalArrow(s.id)}</h4>${factsHtml({ facts: worstFirst(s.facts) })}`
    + worstFirst(s.sections).map((x) => networkSectionHtml(x)).join("");
}

function networkFirewallHtml(f) {
  if (!f) return "";
  const facts = [{ label: "Reachable from the internet", value: f.summary, status: EXPOSURE_STATUS[f.level] },
    { label: "Public network access", value: f.public_access }, { label: "Default action", value: f.default_action },
    { label: "Trusted Azure services", value: f.bypass }];
  return `<h4>Firewall</h4>${factsHtml({ facts })}` + (f.rules.length
    ? table(["Rule", "Allows", "Action", "Name"], f.rules.map((r) => [r.kind, r.value, r.action, r.name || "–"]), "net-firewall")
    : '<p class="muted">No IP or virtual network rules.</p>');
}

function networkChangesHtml(changes, hours) {
  const events = azureEvents({ alerts: [], changes, operations: [], health_history: [] });
  const span = TIMELINE_WINDOWS.find(([v]) => v === hours)[1];
  return `<h4>Changes on the path</h4><div class="table-tools"><label class="inline">Last <select id="net-window">${
    TIMELINE_WINDOWS.map(([v, l]) => `<option value="${v}" ${v === hours ? "selected" : ""}>${l}</option>`).join("")}</select></label></div>
    <p class="muted">This resource and every network resource read above: interfaces, endpoints, virtual networks, NSGs,
      route tables, load balancers and DNS zones. An incident often starts with a change.${
      Number(hours) > 336 ? " Changes go back 14 days at most." : ""}</p>`
    + (events.length ? timelineListHtml(events) : `<p class="muted">No changes on the path in the last ${esc(span)}.</p>`);
}

function networkCommandsHtml(commands) {
  if (!commands.length) return "";
  const heading = (c) => `${esc(c.names.join(", ") || c.address)} <span class="muted">${
    [c.expect && c.names.length ? `should answer ${esc(c.expect)}` : "", c.port ? `port ${c.port}` : ""].filter(Boolean).join(" · ")}</span>`;
  return `<h4>Check it from where you are</h4><p class="muted">Run these on the machine that can't connect; the console never
      runs them. Each name should answer the address shown: a different one means that machine's DNS isn't the one
      Azure's records are in. Then check that the port opens.</p>`
    + commands.map((c) => `<h5>${heading(c)}</h5>
      <p class="muted">macOS or Linux</p>${c.unix.map(cmdHtml).join("")}
      <p class="muted">Windows (PowerShell)</p>${c.windows.map(cmdHtml).join("")}`).join("");
}
