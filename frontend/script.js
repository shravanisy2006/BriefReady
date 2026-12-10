// BriefReady website logic — plain JavaScript, no build step. Edit freely.
// Talks to the API in app.py: /api/samples, /api/analyze, /api/answer, /api/reply.
"use strict";

const API = ""; // same server as the page. To call another backend: "http://127.0.0.1:8000"
const MAX = 4000;
const STORE_KEY = "briefready.draft.v1";
const $ = (id) => document.getElementById(id);

// Everything the page knows lives here.
const state = {
  samples: [],
  sampleId: null,
  maskMap: {},      // [EMAIL_1] -> real value (never sent to the server)
  result: null,     // latest AnalysisResult from the API
  selected: null,   // category of the clicked finding
  edits: {},        // brief fields the user typed over
  qEdits: {},       // edited question wording
  busy: false,
};

// =====================================================================
// Privacy masking (improvement 3) — runs before anything is sent
// =====================================================================
const EMAIL_RE = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g;
const PHONE_RE = /(?<![\w\[])(?:\+\d{1,3}[\s.-]?)?(?:\(?\d{2,5}\)?[\s.-]?){2,4}\d{2,5}(?![\w\]])/g;
const DATE_RE = /^(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})$/;

function maskText(text) {
  const map = state.maskMap;
  const keyFor = (value, kind) => {
    const found = Object.keys(map).find((k) => map[k] === value);
    if (found) return found;
    const n = Object.keys(map).filter((k) => k.startsWith(`[${kind}`)).length + 1;
    const k = `[${kind}_${n}]`;
    map[k] = value;
    return k;
  };
  let out = text.replace(EMAIL_RE, (m) => keyFor(m, "EMAIL"));
  out = out.replace(PHONE_RE, (m) => {
    const digits = (m.match(/\d/g) || []).length;
    if (digits < 8 || digits > 15 || DATE_RE.test(m.trim())) return m;
    return keyFor(m, "PHONE");
  });
  return out;
}
const unmask = (s) => (s || "").replace(/\[(EMAIL|PHONE)_\d+\]/g, (k) => state.maskMap[k] || k);

// =====================================================================
// Talking to the server
// =====================================================================
async function call(path, body) {
  const slowTimer = setTimeout(() => showStatus("Waking up the server — this can take about a minute the first time.", "info"), 5000);
  try {
    let res;
    try {
      res = await fetch(API + path, body
        ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
        : undefined);
    } catch {
      throw new Error("Can't reach the BriefReady server. Is app.py running?");
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "Something went wrong. Please try again.");
    return data;
  } finally {
    clearTimeout(slowTimer);
  }
}

async function runAction(fn) {
  setBusy(true);
  showStatus("");
  try {
    return await fn();
  } catch (e) {
    showStatus(e.message, "error");
    return null;
  } finally {
    setBusy(false);
  }
}

// =====================================================================
// Small helpers
// =====================================================================
function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text; // always textContent: model text is never treated as HTML
  return e;
}
function showStatus(msg, kind = "info") {
  const box = $("status");
  box.replaceChildren();
  if (msg) box.appendChild(el("p", `msg msg-${kind}`, msg));
}
let toastTimer;
function toast(msg) {
  const t = $("toast");
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), 3200);
}
function setBusy(b) {
  state.busy = b;
  document.querySelectorAll("button.btn-primary").forEach((x) => (x.disabled = b));
  $("analyze").textContent = b ? "Working…" : "Analyse request";
}
const STATUS = {
  confirmed: ["✓", "Confirmed"],
  unclear: ["?", "Unclear"],
  missing: ["!", "Missing"],
};
function badge(status) {
  const [icon, word] = STATUS[status];
  return el("span", `badge ${status}`, `${icon} ${word}`); // icon + word, never colour alone
}
function save() {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify({
      raw: $("request").value, sampleId: state.sampleId, maskMap: state.maskMap,
      result: state.result, edits: state.edits, qEdits: state.qEdits,
    }));
  } catch { /* storage blocked — drafts are only a convenience */ }
}
function load() {
  try { return JSON.parse(localStorage.getItem(STORE_KEY) || "null"); } catch { return null; }
}

// =====================================================================
// Rendering
// =====================================================================
function render() {
  const r = state.result;
  $("results").hidden = !r;
  $("reset").hidden = !r;
  if (!r) return;
  renderReadiness(r);
  renderSource(r);
  renderFindings(r);
  renderQuestions(r);
  renderBrief(r);
  const sample = state.samples.find((s) => s.id === state.sampleId);
  $("use-sample-reply").hidden = !(sample && sample.sample_reply);
  save();
}

function renderReadiness(r) {
  const { confirmed, total, score } = r.readiness;
  $("r-count").textContent = `${confirmed} / ${total}`;
  $("r-score").textContent = score;
  const bar = $("r-bar");
  bar.style.width = `${score}%`;
  bar.style.background = score >= 75 ? "#10b981" : score >= 40 ? "#f59e0b" : "#f43f5e";
  bar.parentElement.setAttribute("aria-valuenow", score);
  const names = { gemini: "Gemini", groq: "Groq", rules: "Offline keyword check", none: "Your answers" };
  $("r-provider").textContent = `Analysed by: ${names[r.provider] || r.provider}`;
  $("r-notice").textContent = r.notice;
  const w = $("r-warnings");
  w.replaceChildren(...r.warnings.map((x) => el("li", "", `⚠ ${x}`)));
}

// Client's message with the clicked evidence highlighted (improvement 1) and vague words underlined.
function renderSource(r) {
  const f = r.findings.find((x) => x.category === state.selected);
  const fromAnswer = f && f.source !== "request" && f.answer_text;
  const text = fromAnswer ? f.answer_text : r.text;
  $("source-caption").textContent = fromAnswer ? `Showing the answer for “${f.label}”` : "Client's message";

  const pieces = [];
  if (f && f.start != null) pieces.push({ s: f.start, e: f.end, kind: "mark" });
  if (!fromAnswer) r.vague_terms.forEach((v) => pieces.push({ s: v.start, e: v.end, kind: "vague", reason: v.reason }));
  pieces.sort((a, b) => a.s - b.s || (a.kind === "mark" ? -1 : 1));

  const box = $("source");
  box.replaceChildren();
  let pos = 0;
  let markEl = null;
  for (const p of pieces) {
    if (p.s < pos) continue;
    box.append(unmask(text.slice(pos, p.s)));
    const node = el(p.kind === "mark" ? "mark" : "u", p.kind === "vague" ? "vague" : "", unmask(text.slice(p.s, p.e)));
    if (p.reason) node.title = p.reason;
    if (p.kind === "mark") markEl = node;
    box.append(node);
    pos = p.e;
  }
  box.append(unmask(text.slice(pos)));
  if (markEl) markEl.scrollIntoView({ block: "nearest", behavior: "smooth" });

  $("vague-box").hidden = !r.vague_terms.length;
  $("vague").replaceChildren(...r.vague_terms.map((v) => {
    const li = el("li");
    li.append(el("b", "vague", v.term), ` — ${v.reason}`);
    return li;
  }));
}

function renderFindings(r) {
  const box = $("findings");
  box.replaceChildren();
  for (const status of ["confirmed", "unclear", "missing"]) {
    const items = r.findings.filter((f) => f.status === status);
    const group = el("section", "group");
    const title = el("div", "group-title");
    title.append(badge(status), el("span", "", String(items.length)));
    group.append(title);
    if (!items.length) group.append(el("p", "muted small", status === "confirmed" ? "Nothing is confirmed yet." : "None."));
    for (const f of items) {
      const b = el("button", "finding" + (state.selected === f.category ? " selected" : ""));
      b.type = "button";
      b.setAttribute("aria-pressed", state.selected === f.category);
      const top = el("div", "finding-top");
      top.append(el("b", "", f.label));
      if (f.source === "client_answer") top.append(el("span", "tag", "Client answer"));
      if (f.source === "user") top.append(el("span", "tag", "Entered by you"));
      if (f.start != null) top.append(el("span", "hint", "Show evidence →"));
      b.append(top);
      if (f.quote) b.append(el("p", "quote", `“${unmask(f.quote)}”`));
      if (f.note) b.append(el("p", "note", f.note));
      if (f.conflict) b.append(el("div", "conflict", `⚠ ${unmask(f.conflict)}`));
      b.addEventListener("click", () => {
        state.selected = state.selected === f.category ? null : f.category;
        if (window.innerWidth <= 900 && state.selected) switchTab("message");
        render();
      });
      group.append(b);
    }
    box.append(group);
  }
}

function questionText(q) {
  return state.qEdits[q.id] ?? unmask(q.text);
}

function renderQuestions(r) {
  const list = $("questions");
  list.replaceChildren();
  if (!r.questions.length) {
    list.append(el("li", "", "No open questions — every decision is confirmed."));
    return;
  }
  r.questions.forEach((q, i) => {
    const li = el("li");
    const body = el("div", "qbody");
    const ta = el("textarea");
    ta.rows = 2;
    ta.value = questionText(q);
    ta.setAttribute("aria-label", `Question ${i + 1}`);
    ta.addEventListener("input", () => { state.qEdits[q.id] = ta.value; save(); });

    const meta = el("div", "qmeta");
    meta.append(el("span", "", q.reason === "missing" ? "Not mentioned" : "Mentioned vaguely"));
    const toggle = el("button", "link-btn", "Add the answer");
    toggle.type = "button";
    meta.append(toggle);

    // Quick answer form (improvement 2)
    const form = el("form", "answer-form");
    const input = el("input");
    input.type = "text";
    input.placeholder = "e.g. 15 January 2027";
    input.setAttribute("aria-label", `Answer for question ${i + 1}`);
    const who = el("div", "row");
    who.innerHTML = `<label><input type="radio" name="who-${q.id}" value="client_answer" checked> The client said this</label>
                     <label><input type="radio" name="who-${q.id}" value="user"> I already know this</label>`;
    const save_ = el("button", "btn btn-primary btn-sm", "Save answer");
    save_.type = "submit";
    form.append(input, who, save_);
    toggle.addEventListener("click", () => { form.classList.toggle("open"); input.focus(); });
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!input.value.trim()) return;
      const source = form.querySelector(`input[name="who-${q.id}"]:checked`).value;
      await submitAnswer(q.category, input.value, source);
    });

    body.append(ta, meta, form);
    li.append(el("span", "qnum", String(i + 1)), body);
    list.append(li);
  });
}

function renderBrief(r) {
  $("brief-summary").textContent = unmask(r.brief.summary);
  const box = $("brief-fields");
  box.replaceChildren();
  for (const f of r.brief.fields) {
    const edited = state.edits[f.category];
    const open = !f.confirmed && edited == null;
    const row = el("div", "field");
    const label = el("label", "", f.label);
    label.htmlFor = `brief-${f.category}`;
    const right = el("div");
    const input = el("input", open ? "open" : "");
    input.type = "text";
    input.id = `brief-${f.category}`;
    input.placeholder = "To be confirmed";
    input.value = edited ?? (f.confirmed ? unmask(f.value) : "");
    input.addEventListener("change", () => {
      if (input.value.trim() === "" || (f.confirmed && input.value === unmask(f.value))) delete state.edits[f.category];
      else state.edits[f.category] = input.value;
      render();
    });
    let note;
    if (edited != null) note = el("div", "field-note edited", "Edited by you — not confirmed by the client");
    else if (f.confirmed && f.evidence) {
      const who = f.source === "client_answer" ? "Client answered" : f.source === "user" ? "You entered" : "Client wrote";
      note = el("div", "field-note", `${who}: “${unmask(f.evidence)}”`);
    } else note = el("div", "field-note open", "Open decision — ask the client before planning.");
    right.append(input, note);
    row.append(label, right);
    box.append(row);
  }
  $("checklist").replaceChildren(...r.brief.checklist.map((c) => {
    const li = el("li", c.confirmed ? "" : "open", `${c.confirmed ? "☑" : "☐"} ${unmask(c.text)}`);
    return li;
  }));
}

function briefMarkdown() {
  const r = state.result;
  const lines = ["# Project brief (draft)", "", `_${r.notice}_`, "",
    `**Readiness:** ${r.readiness.confirmed}/${r.readiness.total} decisions confirmed · ${r.readiness.score}/100`, "",
    unmask(r.brief.summary), "", "## Details", "", "| Decision | Value | Status | Evidence |", "|---|---|---|---|"];
  for (const f of r.brief.fields) {
    const edited = state.edits[f.category];
    const status = edited != null ? "Edited by you" : !f.confirmed ? "Open"
      : f.source === "client_answer" ? "Client answer" : f.source === "user" ? "Entered by you" : "Confirmed";
    lines.push(`| ${f.label} | ${unmask(edited ?? f.value)} | ${status} | ${f.evidence ? `“${unmask(f.evidence)}”` : "—"} |`);
  }
  lines.push("", "## Deliverables checklist", "");
  r.brief.checklist.forEach((c) => lines.push(`- [${c.confirmed ? "x" : " "}] ${unmask(c.text)}`));
  lines.push("", "_Not a contract. Generated with BriefReady._");
  return lines.join("\n");
}

// =====================================================================
// Actions
// =====================================================================
async function analyze() {
  const raw = $("request").value;
  if (!raw.trim()) return showStatus("Paste a project request first.", "error");
  state.maskMap = {};
  const masked = maskText(raw); // emails/phones replaced before sending
  const r = await runAction(() => call("/api/analyze", { text: masked }));
  if (!r) return;
  Object.assign(state, { result: r, selected: null, edits: {}, qEdits: {} });
  render();
  switchTab("review");
  $("review").scrollIntoView({ behavior: "smooth" });
}

async function submitAnswer(category, text, source) {
  const r0 = state.result;
  const r = await runAction(() => call("/api/answer", {
    request_text: r0.text, findings: r0.findings, category, answer: maskText(text), source,
  }));
  if (!r) return;
  state.result = r;
  state.selected = category;
  const f = r.findings.find((x) => x.category === category);
  toast(f.conflict ? "That answer conflicts with an earlier one — check the review."
    : f.status === "confirmed" ? `${f.label} is now confirmed.` : `${f.label} is still vague, so it stays unclear.`);
  render();
}

async function applyReply() {
  const text = $("reply").value;
  if (!text.trim() || !state.result) return;
  const before = state.result.readiness.confirmed;
  const r0 = state.result;
  const r = await runAction(() => call("/api/reply", { request_text: r0.text, findings: r0.findings, reply: maskText(text) }));
  if (!r) return;
  state.result = r;
  $("reply").value = "";
  toast(`Updated: ${Math.max(0, r.readiness.confirmed - before)} more decision(s) confirmed.`);
  render();
}

function switchTab(name) {
  document.querySelectorAll(".tabs button").forEach((b) => b.setAttribute("aria-selected", b.dataset.tab === name));
  document.querySelectorAll(".pane").forEach((p) => p.classList.toggle("active", p.dataset.pane === name));
}

async function copy(text, msg) {
  try { await navigator.clipboard.writeText(text); toast(msg); }
  catch { toast("Couldn't copy — select the text and copy it yourself."); }
}

// =====================================================================
// Wiring
// =====================================================================
function updateCount() {
  $("count").textContent = `${$("request").value.length.toLocaleString()} / ${MAX.toLocaleString()}`;
}
$("request").addEventListener("input", () => { state.sampleId = null; updateCount(); renderSampleButtons(); save(); });
$("analyze").addEventListener("click", analyze);
$("apply-reply").addEventListener("click", applyReply);
$("use-sample-reply").addEventListener("click", () => {
  const s = state.samples.find((x) => x.id === state.sampleId);
  if (s) $("reply").value = s.sample_reply;
});
$("copy-questions").addEventListener("click", () => {
  const qs = state.result.questions.map((q, i) => `${i + 1}. ${questionText(q)}`);
  copy(["Hi! Before I start, could you help me with a few details?", "", ...qs, "", "Thanks!"].join("\n"), "Questions copied.");
});
$("copy-brief").addEventListener("click", () => copy(briefMarkdown(), "Brief copied."));
$("download-brief").addEventListener("click", () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([briefMarkdown()], { type: "text/markdown" }));
  a.download = "project-brief.md";
  a.click();
  URL.revokeObjectURL(a.href);
});
$("reset").addEventListener("click", () => {
  try { localStorage.removeItem(STORE_KEY); } catch { /* ignore */ }
  Object.assign(state, { result: null, selected: null, edits: {}, qEdits: {}, maskMap: {}, sampleId: null });
  $("request").value = "";
  updateCount();
  renderSampleButtons();
  showStatus("");
  render();
});
document.querySelectorAll(".tabs button").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));

function renderSampleButtons() {
  const box = $("samples");
  box.querySelectorAll(".sample").forEach((b) => b.remove());
  for (const s of state.samples) {
    const b = el("button", "sample" + (state.sampleId === s.id ? " active" : ""), s.title);
    b.type = "button";
    b.addEventListener("click", () => {
      $("request").value = s.text;
      state.sampleId = s.id;
      updateCount();
      renderSampleButtons();
      save();
    });
    box.append(b);
  }
}

// Start: restore the saved draft, load samples.
(function init() {
  const d = load();
  if (d) {
    $("request").value = d.raw || "";
    Object.assign(state, { sampleId: d.sampleId, maskMap: d.maskMap || {}, result: d.result, edits: d.edits || {}, qEdits: d.qEdits || {} });
  }
  updateCount();
  render();
  call("/api/samples").then((s) => { state.samples = s; renderSampleButtons(); render(); }).catch(() => {});
})();
