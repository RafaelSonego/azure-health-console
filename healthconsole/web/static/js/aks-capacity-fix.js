"use strict";

// ----------------------------------------------------------------- capacity planning: fix an API that's struggling
// Pick an API (the ones Workloads flags first): its numbers with the busy hour from the usage history, why it's at its
// maximum or short, and each fix worked through to pods, nodes and cost (capacity_fix.py). Try it opens Check a change.

function capFixHtml(ctx) {
  const { data, form } = ctx;
  const picked = form.dx && form.dx.key;
  return `${capAttentionHtml(data)}
    <div class="cap-row"><label>Or any API that runs here <select id="cap-fix-pick"><option value="">Pick one…</option>
      ${data.workloads.map((w) => `<option value="${esc(capKey(w))}" ${capKey(w) === picked ? "selected" : ""}>${esc(w.namespace)} / ${esc(w.name)}</option>`).join("")}
      </select></label></div><div id="cap-dx" aria-live="polite"></div>`;
}

// Cards with a problem first; ones with only notes (CPU unused, say) folded under them.
function capAttentionHtml(data) {
  const card = (w, i) => `<div class="card cap-card"><h3>${esc(w.name)} <span class="muted">${esc(w.namespace)} · ${esc(w.kind)}</span>
      <button type="button" class="primary cap-look" data-cap-look="${i}">Why, and how to fix it</button></h3>
    <ul class="cap-findings">${w.findings.map((f) => `<li>${pill(SEVERITY_STATUS[f.severity])} ${esc(f.problem)}</li>`).join("")}</ul></div>`;
  const rows = data.attention.map((w, i) => [w, i]);
  const notesOnly = ([w]) => w.findings.every((f) => SEVERITY_STATUS[f.severity] === "info");
  const notes = rows.filter(notesOnly);
  const cards = rows.filter((r) => !notesOnly(r)).map(([w, i]) => card(w, i)).join("")
    + (notes.length ? `<details class="more"><summary>${notes.length} more with only notes (e.g. CPU reserved and unused)</summary>
      ${notes.map(([w, i]) => card(w, i)).join("")}</details>` : "");
  return `<p><strong>Needs attention now</strong> <span class="muted">(what Workloads flags for scaling, CPU or memory, and APIs with pods
    waiting for room)</span></p>
    ${cards || '<p class="ok">✓ No workload is flagged for scaling, CPU or memory, and no pod is waiting for room. Pick any API below to look at its numbers.</p>'}`;
}

async function capLook(ctx, key) {
  ctx.form.dx = { key, loading: true };
  if ($("cap-fix-pick")) $("cap-fix-pick").value = key;
  capDrawDx(ctx);
  if ($("cap-dx")) $("cap-dx").scrollIntoView({ behavior: "smooth", block: "start" });  // it's drawn under every card, often off screen
  try {
    ctx.form.dx = { key, answer: await api("api/capacity/diagnose", { params: capWorkloadParams(ctx, key) }) };
  } catch (error) {
    ctx.form.dx = { key, error: error.message };
  }
  if (ctx.form.path === "fix") capDrawDx(ctx);
}

function capDrawDx(ctx) {
  const box = $("cap-dx"), dx = ctx.form.dx;
  if (!box || !dx) return;
  if (dx.loading) { box.innerHTML = loading(`Reading ${dx.key.split("|")[2]}'s numbers and its last 30 days (Container Insights or your monitoring tool)…`); return; }
  if (dx.error) { box.innerHTML = `<p class="error-text" role="alert">${esc(dx.error)}</p>`; return; }
  const a = dx.answer;
  box.innerHTML = `<div class="cap-dx"><h3 class="cap-headline">${esc(a.headline)}</h3>
    <p class="muted">Suggestions worked out from its numbers, not verdicts: try a change on a non-production cluster first.</p>
    ${capDxFactsHtml(a)}${capDxCausesHtml(a)}${capDxOptionsHtml(a)}${capDxAlsoHtml(a)}
    <div class="cap-row"><span class="spacer"></span><button type="button" data-cap-dx-export="md">Export Markdown</button>
      <button type="button" data-cap-dx-export="pdf">Export PDF</button></div></div>`;
}

function capDxFactsHtml(a) {
  const source = a.source ? `The busy hour comes from ${esc(a.source)}.`
    : `No usage history${a.history_note ? ` (${esc(a.history_note)})` : ""}: the numbers are this minute's, so the busy hour may be higher.`;
  return `<p><strong>Its numbers</strong></p>${table(["", "Value", "How it's known"], a.facts, "cap-facts")}<p class="muted">${source}</p>`;
}

function capDxCausesHtml(a) {
  if (!a.causes.length) return '<p class="ok">✓ Nothing in its numbers keeps it at its maximum or short.</p>';
  return `<p><strong>Why</strong></p><ul class="cap-suggest">${a.causes.map((c) => `<li><strong>${esc(c.title)}</strong><div>${esc(c.text)}</div></li>`).join("")}</ul>
    ${a.pool ? `<p class="notice">${esc(a.pool)}</p>` : ""}`;
}

function capDxOptionsHtml(a) {
  const rows = a.options.map((o, i) => {
    const pods = o.busy_pods == null ? "–" : o.capped ? `${o.busy_pods} (wants ${o.wanted}, capped)` : String(o.busy_pods);
    const nodes = o.new_nodes == null ? "doesn't fit a node" : o.new_nodes === 0 ? "none" : `${o.new_nodes}${o.within ? "" : " (beyond the autoscaler)"}`;
    const cost = o.cost && o.cost.monthly != null ? capMoney(o.cost.monthly, o.cost.currency) : "–";
    const star = o.key === a.recommended ? ' <span class="cap-pick">Suggested</span>' : "";
    return `<tr${o.key === a.recommended ? ' class="cap-recommended"' : ""}><td><strong>${esc(o.title)}</strong>${star}
        ${o.why ? `<div class="muted">${esc(o.why)}</div>` : ""}</td><td>${esc(pods)}</td><td>${o.reads == null ? "–" : `${o.reads}%`}</td>
      <td>${o.memory == null ? "–" : memText(o.memory)}</td>
      <td>${esc(nodes)}</td><td>${cost}</td><td class="muted">${esc(o.risk)}</td>
      <td>${o.changes.length ? `<button type="button" data-cap-try="${i}">Try it</button>` : ""}</td></tr>`;
  }).join("");
  const maths = a.options.filter((o) => o.math);
  return `<p><strong>Fixes, worked out</strong> <span class="muted">(each placed on your nodes at the busy hour)</span></p>
    <div class="table-wrap"><table class="data-table cap-options"><thead><tr><th>Change</th><th>Pods at the busy hour</th>
      <th title="Its CPU as a share of what each pod requests, which the HPA compares with its target">CPU reads then</th>
      <th title="Each pod holds about the same memory whatever the traffic, so more pods hold more">Memory pods hold then</th><th>New nodes</th>
      <th>New nodes a month</th><th>Watch out</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
    ${a.reserved ? `<p class="muted">${esc(a.reserved)}</p>` : ""}
    ${maths.length ? `<details class="explain-fold"><summary>How each is worked out</summary><ul>${maths.map((o) =>
      `<li><strong>${esc(o.title)}</strong>: <code>${esc(o.math)}</code></li>`).join("")}</ul></details>` : ""}`;
}

function capDxAlsoHtml(a) {
  return a.also.length ? `<p><strong>Also worth changing</strong></p><ul class="cap-suggest">${a.also.map((s) =>
    `<li><strong>${esc(s.title)}</strong><div class="muted">${esc(s.text)}</div></li>`).join("")}</ul>` : "";
}

// Try it: the option's values in Check a change, checked straight away (now against after).
function capTryOption(ctx, index) {
  const option = ctx.form.dx.answer.options[index];
  Object.assign(ctx.form, { path: "change", inputs: structuredClone(option.inputs), result: null, error: "", note: "" });
  capDrawPath(ctx);
  capPlan(ctx, null);
  $("cap-path").scrollIntoView({ behavior: "smooth", block: "start" });
}

function capDxExport(ctx, format) {
  download("api/capacity/diagnose", { ...capWorkloadParams(ctx, ctx.form.dx.key), format }, `capacity-fix.${format}`);
}
