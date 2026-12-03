const $ = (id) => document.getElementById(id);
const h = (tag, attrs = {}, ...kids) => { const el = document.createElement(tag); for (const [k, v] of Object.entries(attrs)) { if (k === "class") el.className = v; else if (k === "text") el.textContent = v; else el.setAttribute(k, v); } for (const kid of kids.flat()) if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(String(kid))); return el; };
const n = (x) => (x == null ? "–" : Number(x).toLocaleString("en-IN", { maximumFractionDigits: 4 }));
const usd = (x) => "$" + Number(x || 0).toFixed(4);
const time = (ts) => new Date(ts * 1000).toLocaleTimeString();
function table(el, head, rows) { el.replaceChildren(h("thead", {}, h("tr", {}, ...head.map((x) => h("th", { text: x })))), h("tbody", {}, ...rows.map((r) => h("tr", {}, ...r.map((c) => (c && c.nodeType ? h("td", {}, c) : h("td", { text: c == null ? "" : String(c) }))))))); }
const get = async (path) => { const r = await fetch(path, { headers: { "X-Admin-Token": $("tok").value } }); if (!r.ok) throw new Error(path + " -> " + r.status + (r.status === 403 ? " (admin token required)" : "")); return r.json(); };
function bar(v, max) { const p = Math.min(100, (v / max) * 100); const b = h("div", { class: "bar" + (p > 80 ? " hot" : "") }); const i = h("i"); i.style.width = p + "%"; b.append(i); return b; }

async function load() {
  $("err").hidden = true; sessionStorage.setItem("ll_admin", $("tok").value);
  try {
    const hrs = $("hrs").value;
    const [u, g, ev, calls, tr] = await Promise.all([get(`/api/admin/usage?hours=${hrs}`), get(`/api/admin/guardrails?hours=${hrs}`), get("/api/admin/evals"), get("/api/admin/calls?limit=40"), get("/api/admin/traces?limit=8")]);
    $("mode").textContent = u.mock ? "MOCK MODE: token counts are estimates, no Gemini calls" : "LIVE: counts come from Gemini usage_metadata";
    const T = u.totals;
    $("kpis").replaceChildren(...[["Calls", n(T.calls)], ["Total tokens", n(T.tokens)], ["Est. cost (USD)", usd(T.cost)], ["Est. cost (INR)", "₹" + (T.cost * u.usd_inr).toFixed(2)], ["Sessions", n(T.sessions)], ["p50 latency", n(u.latency_ms.p50 && Math.round(u.latency_ms.p50)) + " ms"], ["p95 latency", n(u.latency_ms.p95 && Math.round(u.latency_ms.p95)) + " ms"]].map(([l, v]) => h("div", { class: "kpi" }, h("b", { text: v }), h("span", { text: l }))));
    const s = u.series; const svg = $("spark"); svg.replaceChildren();
    if (s.length > 1) { const max = Math.max(...s.map((x) => x.tokens), 1); const pts = s.map((x, i) => [(i / (s.length - 1)) * 600, 85 - (x.tokens / max) * 78]); const NS = "http://www.w3.org/2000/svg"; const mk = (c, d) => { const p = document.createElementNS(NS, "path"); p.setAttribute("class", c); p.setAttribute("d", d); return p; }; const line = "M" + pts.map((p) => p.join(",")).join(" L"); svg.append(mk("area", line + " L600,90 L0,90 Z"), mk("", line)); }
    const dayCost = u.today_cost_usd;
    $("budgets").replaceChildren(h("p", {}, `Today: ${usd(dayCost)} of $${u.budgets.daily_usd} daily cap`), bar(dayCost, u.budgets.daily_usd), h("p", { class: "dim", text: `Per session: ${n(u.budgets.session_tokens)} tokens / $${u.budgets.session_usd} (enforced before every Gemini call and after every Live turn)` }));
    table($("byAgent"), ["agent", "kind", "model", "calls", "input", "output", "thinking", "cached", "total", "cost $", "avg ms", "errors"], u.by_agent.map((r) => [r.agent, r.kind, r.model, n(r.calls), n(r.input_tokens), n(r.output_tokens), n(r.thinking_tokens), n(r.cached_tokens), n(r.total_tokens), usd(r.cost_usd), n(Math.round(r.avg_latency_ms)), n(r.errors)]));
    table($("topSess"), ["session", "tokens", "cost $", "calls"], u.top_sessions.map((r) => [r.session_id, n(r.tokens), usd(r.cost_usd), n(r.calls)]));
    table($("rules"), ["stage", "rule", "action", "count"], g.by_rule.map((r) => [r.stage, r.rule, r.action, n(r.n)]));
    table($("recentG"), ["time", "session", "stage", "rule", "action", "sev", "detail"], g.recent.slice(0, 40).map((r) => [time(r.ts), r.session_id, r.stage, r.rule, r.action, r.severity, r.detail]));
    table($("evals"), ["run", "mode", "result", "gates passed", "when"], ev.map((e) => { const gates = Object.values(e.metrics); const ok = gates.filter((x) => x.pass).length; return [e.run_id, e.mode, h("span", { class: e.passed ? "pass" : "fail", text: e.passed ? "PASS" : "FAIL" }), `${ok}/${gates.length}`, time(e.ts)]; }));
    table($("calls"), ["time", "session", "agent", "kind", "model", "in", "out", "think", "total", "cost $", "ms", "status"], calls.map((r) => [time(r.ts), r.session_id, r.agent, r.kind, r.model, n(r.prompt_tokens), n(r.output_tokens), n(r.thinking_tokens), n(r.total_tokens), usd(r.cost_usd), n(Math.round(r.latency_ms)), r.status]));
    $("traces").replaceChildren(...tr.map((t) => { const t0 = Math.min(...t.spans.map((s2) => s2.start)); const root = t.spans.reduce((a, b) => (b.duration_ms > a.duration_ms ? b : a), t.spans[0]); return h("details", {}, h("summary", { text: `${t.trace_id.slice(0, 12)}… ${root.name} ${Math.round(root.duration_ms)} ms (${t.spans.length} spans)` }), h("table", {}, h("tbody", {}, ...t.spans.map((s2) => h("tr", {}, h("td", { text: s2.name }), h("td", { text: "+" + Math.round((s2.start - t0) * 1000) + " ms" }), h("td", { text: Math.round(s2.duration_ms) + " ms" }), h("td", { text: s2.status })))))); }));
  } catch (e) { $("err").textContent = e.message; $("err").hidden = false; }
}
$("tok").value = sessionStorage.getItem("ll_admin") || ""; $("go").onclick = load; $("hrs").onchange = load; load();
