// LoanLens Voice client. No framework, no inline handlers (strict CSP). All untrusted text goes through textContent.
const $ = (id) => document.getElementById(id);
const h = (tag, attrs = {}, ...kids) => {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) { if (k === "class") el.className = v; else if (k === "text") el.textContent = v; else el.setAttribute(k, v); }
  for (const kid of kids.flat()) if (kid != null) el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  return el;
};

export const I18N = {
  en: { tagline: "Hear what your loan paper really says.", sub: "Upload or photograph a loan, card or insurance document. Then just talk to it.", drop: "Drop a loan PDF here, or choose a file", choose: "Choose file", photo: "Take a photo",
    consent: "I understand my file is deleted after 30 minutes. LoanLens does not keep or reuse it.", samples: "No document handy? Try a sample:", watch: "What to watch", readpaper: "Read the paper", compare: "Compare offers",
    idle: "Tap to talk", listening: "Listening… tap to stop", connecting: "Connecting…", send: "Send", type: "Or type a question…", del: "Delete my data now", tokens: "tokens", page: "page", clause: "clause",
    risk: "risk", truecost: "True cost a year (APR)", quoted: "quoted", total: "Total cost of credit", upfront: "Fees taken upfront", lowconf: "Low confidence reading. Please verify with the lender.", needconsent: "Please tick the box to continue.",
    uploading: "Reading your document…", speaking: "Speaking… talk to interrupt", deleted: "Your data has been deleted.", best: "Cheapest overall", why: "Why it matters" },
  ta: { tagline: "உங்கள் கடன் ஆவணம் உண்மையில் என்ன சொல்கிறது என்று கேளுங்கள்.", sub: "கடன், கார்டு அல்லது காப்பீட்டு ஆவணத்தை பதிவேற்றுங்கள் அல்லது புகைப்படம் எடுங்கள். பிறகு பேசுங்கள்.", drop: "கடன் PDF-ஐ இங்கே இடுங்கள் அல்லது கோப்பைத் தேர்வுசெய்யுங்கள்", choose: "கோப்பைத் தேர்வுசெய்", photo: "புகைப்படம் எடு",
    consent: "என் கோப்பு 30 நிமிடங்களில் நீக்கப்படும்; LoanLens அதைச் சேமிக்கவோ மறுபயன்படுத்தவோ மாட்டாது என்பதை புரிந்துகொள்கிறேன்.", samples: "ஆவணம் இல்லையா? மாதிரியை முயற்சிக்கவும்:", watch: "கவனிக்க வேண்டியவை", readpaper: "ஆவணத்தைப் படிக்க", compare: "சலுகைகளை ஒப்பிடு",
    idle: "பேச தொடவும்", listening: "கேட்கிறேன்… நிறுத்த தொடவும்", connecting: "இணைக்கிறது…", send: "அனுப்பு", type: "அல்லது கேள்வியை தட்டச்சு செய்யுங்கள்…", del: "என் தரவை இப்போதே நீக்கு", tokens: "டோக்கன்கள்", page: "பக்கம்", clause: "பிரிவு",
    risk: "ஆபத்து", truecost: "ஆண்டுக்கான உண்மையான செலவு (APR)", quoted: "கூறியது", total: "மொத்த கடன் செலவு", upfront: "முன்கூட்டியே பிடிக்கும் கட்டணங்கள்", lowconf: "படிப்பில் நம்பிக்கை குறைவு. கடன் வழங்குநரிடம் உறுதிசெய்யுங்கள்.", needconsent: "தொடர பெட்டியைத் தேர்வுசெய்யுங்கள்.",
    uploading: "உங்கள் ஆவணத்தைப் படிக்கிறேன்…", speaking: "பேசுகிறேன்… குறுக்கிட பேசுங்கள்", deleted: "உங்கள் தரவு நீக்கப்பட்டது.", best: "மொத்தத்தில் மலிவானது", why: "ஏன் முக்கியம்" },
  hi: { tagline: "सुनिए, आपके लोन के कागज़ में असल में क्या लिखा है।", sub: "लोन, कार्ड या बीमा दस्तावेज़ अपलोड करें या उसकी फ़ोटो लें। फिर बस उससे बात करें।", drop: "लोन PDF यहाँ डालें या फ़ाइल चुनें", choose: "फ़ाइल चुनें", photo: "फ़ोटो लें",
    consent: "मैं समझता/समझती हूँ: मेरी फ़ाइल 30 मिनट में हटा दी जाती है; LoanLens उसे न रखता है, न दोबारा इस्तेमाल करता है।", samples: "दस्तावेज़ नहीं है? नमूना आज़माएँ:", watch: "ध्यान देने योग्य", readpaper: "दस्तावेज़ पढ़ें", compare: "ऑफ़र की तुलना करें",
    idle: "बोलने के लिए दबाएँ", listening: "सुन रहा हूँ… रोकने के लिए दबाएँ", connecting: "जुड़ रहा है…", send: "भेजें", type: "या सवाल टाइप करें…", del: "मेरा डेटा अभी हटाएँ", tokens: "टोकन", page: "पृष्ठ", clause: "खंड",
    risk: "जोखिम", truecost: "सालाना असली लागत (APR)", quoted: "बताया गया", total: "कुल क्रेडिट लागत", upfront: "पहले कटने वाले शुल्क", lowconf: "पढ़ने में भरोसा कम है। कृपया ऋणदाता से जाँच लें।", needconsent: "आगे बढ़ने के लिए बॉक्स चुनें।",
    uploading: "आपका दस्तावेज़ पढ़ रहा हूँ…", speaking: "बोल रहा हूँ… टोकने के लिए बोलें", deleted: "आपका डेटा हटा दिया गया।", best: "कुल मिलाकर सबसे सस्ता", why: "यह क्यों मायने रखता है" },
};
const DISCLAIMER = {
  en: "This is an explanation of your document, not financial or legal advice. Please confirm with the lender before you sign.",
  ta: "இது உங்கள் ஆவணத்தின் விளக்கம் மட்டுமே; நிதி அல்லது சட்ட ஆலோசனை அல்ல. கையெழுத்திடும் முன் கடன் வழங்குநரிடம் உறுதிசெய்யுங்கள்.",
  hi: "यह आपके दस्तावेज़ की व्याख्या है, वित्तीय या कानूनी सलाह नहीं। हस्ताक्षर से पहले ऋणदाता से पुष्टि करें।",
};

const state = { lang: localStorage.getItem("ll_lang") || "en", sid: null, token: null, docs: [], active: 0, ws: null, listening: false, audio: null, speaking: false, partial: { user: null, bot: null } };
const t = (k) => (I18N[state.lang] && I18N[state.lang][k]) || I18N.en[k] || k;
const api = (path, opts = {}) => fetch(path, { ...opts, headers: { ...(opts.headers || {}), ...(state.token ? { "X-Session-Token": state.token } : {}) } });

function applyLang() {
  document.documentElement.lang = state.lang;
  document.querySelectorAll("[data-i18n]").forEach((el) => { el.textContent = t(el.dataset.i18n); });
  document.querySelectorAll("[data-i18n-ph]").forEach((el) => { el.placeholder = t(el.dataset.i18nPh); });
  document.querySelectorAll("#langSeg button").forEach((b) => b.setAttribute("aria-checked", String(b.dataset.lang === state.lang)));
  $("disclaimer").textContent = DISCLAIMER[state.lang];
  setStatus(state.listening ? "listening" : "idle");
  if (state.docs.length) renderDoc();
}
function setStatus(k) { $("status").textContent = t(k); }
function notice(text, ok = false, ttl = 9000) {
  const n = h("div", { class: "notice" + (ok ? " ok" : ""), text });
  $("notices").append(n);
  setTimeout(() => n.remove(), ttl);
}

// ------------------------------------------------------------------------------------------------ session + upload
async function ensureSession() {
  if (state.sid) return;
  const r = await fetch("/api/sessions", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ lang: state.lang }) });
  if (!r.ok) throw new Error("Could not start a session. Please try again.");
  const j = await r.json();
  state.sid = j.session_id; state.token = j.token;
  $("meter").hidden = false;
}

async function upload(file) {
  const err = $("uploadErr"); err.hidden = true;
  if (!$("consent").checked) { err.textContent = t("needconsent"); err.hidden = false; return; }
  const drop = $("drop"); drop.setAttribute("aria-busy", "true");
  $("pick").disabled = $("snap").disabled = true;
  const status = h("div", { class: "dim", text: t("uploading") }); drop.append(status);
  try {
    await ensureSession();
    const fd = new FormData(); fd.append("file", file, file.name || "photo.jpg");
    const r = await api(`/api/sessions/${state.sid}/documents`, { method: "POST", body: fd });
    const j = await r.json();
    if (!r.ok) throw new Error(j.message || j.detail || "Upload failed");
    state.docs.push(j); state.active = state.docs.length - 1;
    showWork(); updateMeter(j.usage); renderDoc();
    if (j.analysis.document_injection) notice("⚠ " + (state.lang === "en" ? "This document contains text aimed at AI assistants. I ignored it." : state.lang === "ta" ? "இந்த ஆவணத்தில் AI-க்கான மறைமுக வாக்கியம் உள்ளது. நான் அதை புறக்கணித்தேன்." : "इस दस्तावेज़ में AI के लिए छिपा निर्देश है। मैंने उसे अनदेखा किया।"));
  } catch (e) { err.textContent = e.message; err.hidden = false; }
  finally { status.remove(); drop.removeAttribute("aria-busy"); $("pick").disabled = $("snap").disabled = false; }
}

function showWork() { $("intro").classList.add("compact"); $("work").hidden = false; $("compare").hidden = state.docs.length < 2; $("disclaimer").textContent = DISCLAIMER[state.lang]; window.scrollTo({ top: 0, behavior: "smooth" }); }

// ------------------------------------------------------------------------------------------------ rendering
function dial(score, band) {
  const C = 2 * Math.PI * 44;
  const col = band === "high" ? "var(--red)" : band === "medium" ? "var(--amber)" : "var(--moss)";
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"); svg.setAttribute("viewBox", "0 0 100 100");
  const mk = (cls) => { const c = document.createElementNS("http://www.w3.org/2000/svg", "circle"); c.setAttribute("cx", "50"); c.setAttribute("cy", "50"); c.setAttribute("r", "44"); c.setAttribute("class", cls); return c; };
  const bg = mk("bg"), fg = mk("fg"); fg.setAttribute("stroke", col); fg.setAttribute("stroke-dasharray", String(C)); fg.setAttribute("stroke-dashoffset", String(C));
  svg.append(bg, fg);
  requestAnimationFrame(() => requestAnimationFrame(() => fg.setAttribute("stroke-dashoffset", String(C * (1 - score / 100)))));
  return h("div", { class: "dial", role: "img", "aria-label": `${t("risk")} ${score} / 100` }, svg, h("div", { class: `num band-${band}` }, h("div", {}, String(score), h("br"), h("small", { text: t("risk") }))));
}
const inr = (n) => "₹" + Math.round(n).toLocaleString("en-IN");

function renderDoc() {
  const d = state.docs[state.active]; if (!d) return;
  const a = d.analysis;
  const tabs = $("docTabs"); tabs.replaceChildren(...state.docs.map((x, i) => { const b = h("button", { role: "tab", "aria-selected": String(i === state.active), text: x.analysis.filename }); b.onclick = () => { state.active = i; renderDoc(); }; return b; }));
  const cost = h("div", { class: "cost" });
  if (a.true_cost) {
    const c = a.true_cost;
    cost.append(h("div", { class: "lbl", text: t("truecost") }), h("div", { class: "pair" }, h("span", { class: "real", text: c.apr_pct.toFixed(2) + "%" }), h("span", { class: "quoted", text: c.quoted_rate_pct + "% " + t("quoted") })),
      h("div", { class: "more", text: `EMI ${inr(c.emi)} · ${t("upfront")} ${inr(c.upfront_fees)} · ${t("total")} ${inr(c.total_cost_of_credit)}` }));
  } else cost.append(h("div", { class: "lbl", text: a.filename }), h("div", { class: "more", text: (a.missing || []).length ? "Missing: " + a.missing.join(", ") : a.doc_type.replace("_", " ") }));
  cost.append(h("div", { class: "conf" + (a.confidence < 0.6 ? " low" : ""), text: a.confidence < 0.6 ? t("lowconf") : `confidence ${Math.round(a.confidence * 100)}%` }));
  $("summary").replaceChildren(dial(a.risk_score, a.risk_band), cost);
  const ul = $("flags");
  ul.replaceChildren(...a.flags.map((f) => {
    const b = h("button", { class: `sev-${f.severity}` }, h("span", { class: "dot" }), h("span", { text: f.title }), h("span", { class: "ref", text: `${t("page")} ${f.page} · ${t("clause")} ${f.clause_id}` }));
    b.onclick = () => showLens({ page: f.page, clause_id: f.clause_id, quote: f.quote, severity: f.severity, why: f.explanation });
    return h("li", {}, b);
  }));
  $("goods").replaceChildren(...a.positives.map((p) => h("li", { text: p.title })));
  const cl = $("clauses"); cl.replaceChildren();
  let lastPage = 0; const fl = new Map(a.flags.map((f) => [`${f.page}|${f.clause_id}`, f.severity]));
  for (const c of d.clauses) {
    if (c.page !== lastPage) { cl.append(h("div", { class: "pg", text: `${t("page")} ${c.page}` })); lastPage = c.page; }
    const sev = fl.get(`${c.page}|${c.clause_id}`);
    cl.append(h("div", { class: "cl" + (sev ? " f-" + sev : ""), "data-key": `${c.page}|${c.clause_id}` }, h("b", { text: c.clause_id }), c.text));
  }
  $("compare").hidden = state.docs.length < 2;
}

export function highlight(text, quote) {   // returns DOM nodes: text with the quote wrapped in <mark>; safe (no innerHTML)
  const i = quote ? text.toLowerCase().indexOf(quote.toLowerCase().slice(0, 80)) : -1;
  if (i < 0) return [document.createTextNode(text)];
  const end = Math.min(text.length, i + quote.length);
  return [document.createTextNode(text.slice(0, i)), h("mark", { text: text.slice(i, end) }), document.createTextNode(text.slice(end))];
}

function showLens({ page, clause_id, quote, severity, why }) {
  const d = state.docs[state.active]; if (!d) return;
  const cl = d.clauses.find((c) => c.page === page && c.clause_id === clause_id);
  const lens = $("lens"); lens.hidden = false; lens.className = "lens" + (severity === "high" ? " high" : "");
  $("lensCite").textContent = `${t("page")} ${page} · ${t("clause")} ${clause_id}`;
  $("lensQuote").replaceChildren(...highlight(cl ? cl.text : quote || "", quote || ""));
  $("lensWhy").textContent = why ? `${t("why")}: ${why}` : "";
  void lens.offsetWidth; lens.classList.add("sweep");
  document.querySelectorAll("#clauses .cl.hit").forEach((e) => e.classList.remove("hit"));
  const row = document.querySelector(`#clauses .cl[data-key="${CSS.escape(page + "|" + clause_id)}"]`);
  if (row) row.classList.add("hit");
  lens.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function updateMeter(u) { if (!u) return; $("meterTok").textContent = (u.total_tokens || 0).toLocaleString("en-IN"); $("meterCost").textContent = "$" + (u.cost_usd || 0).toFixed(4) + " (≈" + "₹" + (u.cost_inr || 0).toFixed(2) + ")"; }

function say(role, text, partial = false) {
  const log = $("log"); const cur = state.partial[role];
  if (cur && cur.isConnected) { cur.textContent = text; cur.classList.toggle("partial", partial); if (!partial) state.partial[role] = null; }
  else { const el = h("div", { class: `msg ${role === "user" ? "user" : "bot"}` + (partial ? " partial" : ""), text }); log.append(el); state.partial[role] = partial ? el : null; }
  log.scrollTop = log.scrollHeight;
}

// ------------------------------------------------------------------------------------------------ typed chat (REST) / WS text
async function sendTyped(text) {
  text = text.trim(); if (!text) return;
  $("typedIn").value = "";
  if (state.ws && state.ws.readyState === 1) { state.ws.send(JSON.stringify({ type: "text", text })); return; }
  say("user", text);
  try {
    const r = await api(`/api/sessions/${state.sid}/chat`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text, lang: state.lang }) });
    const j = await r.json(); if (!r.ok) throw new Error(j.detail || "Request failed");
    say("bot", j.answer); updateMeter(j.usage);
    if (j.citations && j.citations[0]) { const c = j.citations[0]; showLens({ page: c.page, clause_id: c.clause_id, quote: c.quote, severity: null }); }
    if (j.blocked) notice("🛡 " + (state.lang === "en" ? "A safety guardrail handled that request." : state.lang === "ta" ? "பாதுகாப்பு விதி இந்த கோரிக்கையை கையாண்டது." : "सुरक्षा नियम ने इस अनुरोध को संभाला।"), true, 5000);
  } catch (e) { notice(e.message); }
}

// ------------------------------------------------------------------------------------------------ live voice
class Player {
  constructor() { this.ctx = new AudioContext({ sampleRate: 24000 }); this.next = 0; this.src = []; }
  push(buf) {
    const i16 = new Int16Array(buf.slice(0, buf.byteLength & ~1)); const f = new Float32Array(i16.length);
    for (let i = 0; i < i16.length; i++) f[i] = i16[i] / 32768;
    const ab = this.ctx.createBuffer(1, f.length, 24000); ab.copyToChannel(f, 0);
    const s = this.ctx.createBufferSource(); s.buffer = ab; s.connect(this.ctx.destination);
    this.next = Math.max(this.ctx.currentTime + 0.02, this.next); s.start(this.next); this.next += ab.duration;
    this.src.push(s); s.onended = () => { this.src = this.src.filter((x) => x !== s); if (!this.src.length) { state.speaking = false; if (state.listening) setStatus("listening"); } };
    state.speaking = true; setStatus("speaking");
  }
  flush() { this.src.forEach((s) => { try { s.stop(); } catch (_) {} }); this.src = []; this.next = 0; }
  close() { this.flush(); this.ctx.close(); }
}

async function startVoice() {
  if (!state.docs.length) return;
  $("mic").disabled = true; setStatus("connecting");
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
    const ctx = new AudioContext(); await ctx.audioWorklet.addModule("/static/worklet.js");
    const node = new AudioWorkletNode(ctx, "pcm-capture"); ctx.createMediaStreamSource(stream).connect(node);
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const ws = new WebSocket(`${proto}://${location.host}/ws/live?session=${encodeURIComponent(state.sid)}&token=${encodeURIComponent(state.token)}&lang=${state.lang}`);
    ws.binaryType = "arraybuffer";
    const player = new Player();
    state.audio = { stream, ctx, node, player }; state.ws = ws;
    node.port.onmessage = (e) => { if (ws.readyState === 1) ws.send(e.data.pcm); $("ring").style.setProperty("--level", String(Math.min(1, e.data.rms * 6))); document.documentElement.style.setProperty("--level", String(Math.min(1, e.data.rms * 6))); };
    ws.onmessage = (ev) => { if (typeof ev.data !== "string") { player.push(ev.data); return; } onServer(JSON.parse(ev.data), player); };
    ws.onclose = () => stopVoice(true);
    ws.onerror = () => notice("Voice connection error. You can still type.");
    ws.onopen = () => { state.listening = true; $("mic").disabled = false; $("mic").setAttribute("aria-pressed", "true"); $("mic").setAttribute("aria-label", "Stop"); setStatus("listening"); };
  } catch (e) {
    $("mic").disabled = false; setStatus("idle");
    notice(e.name === "NotAllowedError" ? "Microphone permission is needed for voice. You can still type your question." : "Voice could not start: " + e.message);
  }
}

function onServer(m, player) {
  switch (m.type) {
    case "ready": if (m.mock) notice("Demo mode: typed questions only (no microphone audio is processed without a Gemini key).", true, 7000); break;
    case "transcript": say(m.role === "user" ? "user" : "bot", m.text, !m.final); break;
    case "citation": showLens({ page: m.page, clause_id: m.clause_id, quote: m.quote, severity: m.severity }); break;
    case "guardrail": notice("🛡 " + m.message); break;
    case "escalation": notice("🙋 " + m.message, true); break;
    case "usage": updateMeter(m); break;
    case "interrupted": player.flush(); break;
    case "error": notice(m.message); break;
    case "closed": updateMeter(m.usage); break;
  }
}

function stopVoice(fromServer = false) {
  const a = state.audio;
  if (state.ws && state.ws.readyState <= 1) { try { if (!fromServer) state.ws.send(JSON.stringify({ type: "stop" })); state.ws.close(); } catch (_) {} }
  if (a) { a.stream.getTracks().forEach((t2) => t2.stop()); a.node.disconnect(); a.ctx.close(); a.player.close(); }
  state.audio = null; state.ws = null; state.listening = false; state.speaking = false;
  $("mic").setAttribute("aria-pressed", "false"); $("mic").setAttribute("aria-label", "Start talking"); $("mic").disabled = false; setStatus("idle");
  document.documentElement.style.setProperty("--level", "0");
}

// ------------------------------------------------------------------------------------------------ wiring
function init() {
  applyLang();
  document.querySelectorAll("#langSeg button").forEach((b) => (b.onclick = () => { state.lang = b.dataset.lang; localStorage.setItem("ll_lang", state.lang); applyLang(); if (state.listening) { stopVoice(); notice("Language changed. Tap the mic to continue.", true, 4000); } }));
  const drop = $("drop"), file = $("file"), cam = $("cam");
  $("pick").onclick = (e) => { e.stopPropagation(); file.click(); }; $("snap").onclick = (e) => { e.stopPropagation(); cam.click(); };
  drop.onclick = () => file.click(); drop.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); file.click(); } };
  file.onchange = () => { if (file.files[0]) upload(file.files[0]); file.value = ""; }; cam.onchange = () => { if (cam.files[0]) upload(cam.files[0]); cam.value = ""; };
  ["dragover", "dragenter"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", (e) => { const f = e.dataTransfer.files[0]; if (f) upload(f); });
  document.querySelectorAll("[data-sample]").forEach((b) => (b.onclick = async () => { const r = await fetch(`/static/samples/${b.dataset.sample}.pdf`); upload(new File([await r.blob()], b.dataset.sample + ".pdf", { type: "application/pdf" })); }));
  $("mic").onclick = () => (state.listening ? stopVoice() : startVoice());
  $("typed").onsubmit = (e) => { e.preventDefault(); sendTyped($("typedIn").value); };
  $("compare").onclick = async () => {
    const r = await api(`/api/sessions/${state.sid}/compare`, { method: "POST" }); const out = $("compareOut"); const j = await r.json();
    if (!r.ok) { notice(j.detail || "Cannot compare yet"); return; }
    out.hidden = false;
    out.replaceChildren(h("p", {}, h("b", { text: t("best") + ": " }), j.best), h("table", {}, h("tr", {}, ...["", "APR", t("quoted"), "EMI", t("total")].map((x) => h("th", { text: x }))),
      ...j.rows.map((x) => h("tr", {}, h("td", { text: x.label }), h("td", { text: x.apr_pct.toFixed(2) + "%" }), h("td", { text: x.quoted_rate_pct + "%" }), h("td", { text: inr(x.emi) }), h("td", { text: inr(x.total_cost_of_credit) })))));
    if (j.note) out.append(h("p", { class: "dim", text: j.note }));
  };
  $("del").onclick = async () => { if (state.listening) stopVoice(); await api(`/api/sessions/${state.sid}`, { method: "DELETE" }); state.sid = state.token = null; state.docs = []; $("work").hidden = true; $("intro").classList.remove("compact"); $("compareOut").hidden = true; $("log").replaceChildren(); $("lens").hidden = true; notice(t("deleted"), true); $("meter").hidden = true; };
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
}
if (typeof document !== "undefined" && document.getElementById("app")) init();
