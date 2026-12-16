"use strict";
/* Agent UI. No innerHTML, no inline handlers, no third-party code: every string from the server is placed with textContent (ui-and-bff.md section 4). */
const ID_RE = /^inv-[0-9a-z]{8,32}$/;
const state = { session: null, es: null, timer: null, chatPoll: null };
const $ = (s) => document.querySelector(s);

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "href" && !String(v).startsWith("#")) continue;   // only in-page links are ever created
    else if (k === "on") for (const [ev, fn] of Object.entries(v)) el.addEventListener(ev, fn);
    else if (/^(id|type|for|role|tabindex|rows|maxlength|name|value|href|disabled|required|colspan|autocomplete|aria-[a-z]+)$/.test(k)) el.setAttribute(k, v === true ? "" : String(v));
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}

/* Safe text: paragraphs, "- " lists, **bold**, `code`, and in-page references (E1, H1). Nothing else is interpreted. */
function renderText(text, known) {
  const box = h("div");
  const lines = String(text || "").split("\n");
  let list = null;
  for (const raw of lines) {
    const m = /^\s*[-*]\s+(.*)$/.exec(raw);
    if (m) { if (!list) { list = h("ul"); box.append(list); } list.append(h("li", {}, inline(m[1], known))); continue; }
    list = null;
    if (raw.trim()) box.append(h("p", {}, inline(raw, known)));
  }
  return box;
}
function inline(text, known) {
  const out = [];
  const re = /\*\*([^*]+)\*\*|`([^`]+)`|\b([EH][0-9]{1,3})\b/g;
  let last = 0, m;
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1] !== undefined) out.push(h("strong", {}, m[1]));
    else if (m[2] !== undefined) out.push(h("code", {}, m[2]));
    else if (known && known.has(m[3])) out.push(h("button", { class: "ref", type: "button", on: { click: () => jumpTo(m[3]) } }, m[3]));
    else out.push(m[3]);
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
function jumpTo(ref) { const el = document.getElementById("ref-" + ref); if (el) { el.setAttribute("tabindex", "-1"); el.focus(); el.scrollIntoView({ block: "center" }); } }

function announce(msg) { $("#live").textContent = msg; }
function fmt(ts) { if (!ts) return ""; const d = new Date(ts); return isNaN(d) ? "" : d.toLocaleString(); }

async function api(method, path, body, extra) {
  const headers = { Accept: "application/json" };
  if (method !== "GET") { headers["Content-Type"] = "application/json"; headers["X-CSRF-Token"] = state.session ? state.session.csrf_token : ""; }
  Object.assign(headers, extra || {});
  const r = await fetch(path, { method, headers, credentials: "same-origin", body: body === undefined ? undefined : JSON.stringify(body), cache: "no-store" });
  let data = null;
  try { data = await r.json(); } catch (e) { /* empty body */ }
  if (r.status === 401) { stopStreams(); state.session = null; renderLogin(); throw new Error("signed out"); }
  if (!r.ok) { const e = new Error((data && data.error) || "error"); e.status = r.status; e.requestId = data && data.request_id; throw e; }
  return data;
}
const MESSAGES = { investigation_service_unavailable: "The investigation service is not available yet. Nothing was started.", forbidden: "Your role does not allow this.",
  rate_limited: "Too many requests. Wait a moment and try again.", csrf_failed: "The page is out of date. Reload and try again.", not_found: "Not found.",
  invalid_service_hint: "That service is not available for your tenant.", request_in_progress: "That request is already being processed.",
  not_running: "The investigation is no longer running.", not_supported_yet: "This feature is not available yet.", not_finished: "Follow-up questions open when the investigation has finished.", record_stored_externally: "This record is too large to show yet." };
function errText(e) { return (MESSAGES[e.message] || "Something went wrong.") + (e.requestId ? " (request " + e.requestId + ")" : ""); }

/* ---------------------------------------------------------------- shell */
function renderHeader() {
  const hd = $("#top"); hd.replaceChildren();
  hd.append(h("span", { class: "brand" }, "SRE agent"));
  if (state.session) {
    hd.append(h("span", { class: "muted" }, state.session.tenant_name || ""), h("span", { class: "badge" }, state.session.role), h("span", { class: "sp" }),
      h("a", { class: "btn secondary", href: "#/" }, "Investigations"),
      state.session.capabilities.includes("usage.read") ? h("a", { class: "btn secondary", href: "#/usage" }, "Usage") : null,
      h("button", { type: "button", class: "secondary", on: { click: signOut } }, "Sign out"));
  }
}
async function signOut() {
  stopStreams();
  try { const r = await api("POST", "/auth/logout", {}); state.session = null; location.assign(r.logout_url); } catch (e) { renderLogin(); }
}
function renderLogin(msg) {
  renderHeader();
  const m = $("#main");
  m.replaceChildren(h("h1", {}, msg || "Sign in"), h("p", { class: "muted" }, "Sign in with your organisation account to see your investigations."),
    h("button", { type: "button", on: { click: () => location.assign("/auth/login") } }, "Continue"));
}

/* ---------------------------------------------------------------- list */
async function viewList() {
  stopChatPoll();
  const m = $("#main"); m.replaceChildren(h("h1", {}, "Investigations"));
  const bar = h("div", { class: "toolbar" });
  if (state.session.capabilities.includes("investigations.start")) bar.append(h("button", { type: "button", on: { click: viewNew } }, "Start an investigation"));
  m.append(bar);
  const holder = h("div"); m.append(holder);
  try {
    const data = await api("GET", "/api/investigations?limit=25");
    if (!data.items.length) { holder.append(h("p", { class: "muted" }, "No investigations yet.")); }
    else {
      const body = h("tbody");
      for (const it of data.items) {
        const go = () => { location.hash = "#/i/" + it.investigation_id; };
        body.append(h("tr", { class: "row", tabindex: "0", "data-id": it.investigation_id, on: { click: go, keydown: (e) => { if (e.key === "Enter") go(); } } },
          h("td", {}, statusBadge(it.status, it.phase, it.terminal_reason)), h("td", {}, it.question || it.alarm_name || (it.trigger_type === "alarm" ? "Alarm" : "On demand")),
          h("td", {}, it.summary || ""), h("td", {}, fmt(it.created_at))));
      }
      holder.append(h("table", {}, h("thead", {}, h("tr", {}, h("th", {}, "Status"), h("th", {}, "Trigger"), h("th", {}, "Result"), h("th", {}, "Created"))), body));
    }
  } catch (e) { if (e.message !== "signed out") holder.append(h("p", { class: "err" }, errText(e))); }
  startStream();
}
function statusBadge(status, phase, reason) {
  let t = status || "unknown";
  if (status === "running" && phase) t += " (" + phase + ")";
  if (reason && status !== "concluded" && status !== "running" && status !== "queued") t += ": " + reason.replace(/_/g, " ");
  return h("span", { class: "badge s-" + String(status).replace(/[^a-z_]/g, "") }, t);
}

/* ---------------------------------------------------------------- new */
function viewNew() {
  stopChatPoll();
  const m = $("#main"); m.replaceChildren(h("h1", {}, "Start an investigation"));
  const key = (crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2) + Date.now()).replace(/[^A-Za-z0-9_-]/g, "") .padEnd(16, "0");
  const q = h("textarea", { id: "q", rows: 4, maxlength: 500, required: true });
  const sel = h("select", { id: "svc" }, h("option", { value: "" }, "Any service"), ...(state.session.services || []).map((s) => h("option", { value: s }, s)));
  const msg = h("p", { class: "err", role: "alert" });
  const go = h("button", { type: "submit" }, "Start");
  const form = h("form", { class: "card" }, h("label", { for: "q" }, "What should be investigated?"), q, h("label", { for: "svc" }, "Service (optional)"), sel,
    h("p", { class: "muted" }, "The agent only reads telemetry. It proposes a fix and never executes anything."), go, " ", h("button", { type: "button", class: "secondary", on: { click: () => { location.hash = "#/"; } } }, "Cancel"), msg);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault(); go.disabled = true; msg.textContent = "";
    try {
      const body = { question: q.value.trim() }; if (sel.value) body.service_hint = sel.value;
      const r = await api("POST", "/api/investigations", body, { "Idempotency-Key": key });
      if (ID_RE.test(r.investigation_id)) { sessionStorage.setItem("starting", r.investigation_id); location.hash = "#/i/" + r.investigation_id; } else location.hash = "#/";
    } catch (e) { if (e.message !== "signed out") { msg.textContent = errText(e); go.disabled = false; } }
  });
  m.append(form); q.focus();
}

/* ---------------------------------------------------------------- detail */
async function viewDetail(id) {
  stopChatPoll();
  const m = $("#main"); m.replaceChildren(h("p", { class: "muted" }, "Loading"));
  let data;
  try { data = await api("GET", "/api/investigations/" + id); } catch (e) {
    if (e.message === "signed out") return;
    if (e.status === 404 && sessionStorage.getItem("starting") === id) {            // the supervisor writes the record a few seconds after the start
      const tries = Number(sessionStorage.getItem("startTries") || 0) + 1;
      if (tries <= 12) { sessionStorage.setItem("startTries", String(tries)); m.replaceChildren(h("p", {}, "Starting the investigation..."), h("p", { class: "muted" }, "The record appears within a few seconds.")); announce("Starting the investigation"); state.timer = setTimeout(() => { if (location.hash === "#/i/" + id) viewDetail(id); }, 3000); return; }
      sessionStorage.removeItem("starting"); sessionStorage.removeItem("startTries");
      m.replaceChildren(h("p", { class: "err" }, "The investigation did not start. Nothing ran. Try again in a minute."), h("a", { href: "#/" }, "Back")); return;
    }
    m.replaceChildren(h("p", { class: "err" }, errText(e)), h("a", { href: "#/" }, "Back")); return;
  }
  if (sessionStorage.getItem("starting") === id) { sessionStorage.removeItem("starting"); sessionStorage.removeItem("startTries"); }
  const r = data.record, known = new Set([...(r.hypotheses || []).map((x) => x.hypothesis_id), ...(r.evidence || []).map((x) => x.evidence_id)]);
  m.replaceChildren(h("a", { href: "#/" }, "All investigations"), h("h1", {}, "Investigation ", h("span", { class: "muted" }, r.investigation_id)));
  m.append(h("p", {}, statusBadge(r.status, r.phase, r.terminal_reason), " ", h("span", { class: "muted" }, "Started " + fmt(r.created_at))));
  if (r.trigger && r.trigger.question) m.append(h("div", { class: "card" }, h("h3", {}, "Question"), renderText(r.trigger.question, known)));
  if (r.trigger && r.trigger.alarm_name) m.append(h("div", { class: "card" }, h("h3", {}, "Triggered by alarm"), h("code", {}, r.trigger.alarm_name)));
  const c = r.conclusion;
  if (c) {
    const card = h("div", { class: "card" }, h("h2", {}, c.outcome === "abstained" ? "Abstained: the agent could not conclude" : "Conclusion"));
    if (c.outcome === "abstained") card.append(h("p", {}, h("strong", {}, "Reason: "), String(c.abstention_reason || "").replace(/_/g, " ")));
    card.append(renderText(c.summary, known), h("p", { class: "muted" }, "Confidence " + Math.round((c.confidence || 0) * 100) + "%"));
    if ((c.limitations || []).length) card.append(h("h3", {}, c.outcome === "abstained" ? "What was missing" : "Limitations"), h("ul", {}, c.limitations.map((l) => h("li", {}, l))));
    if ((c.timeline || []).length) card.append(h("h3", {}, "Timeline"), h("ul", {}, c.timeline.map((t) => h("li", {}, fmt(t.time) + " ", inline(t.event, known), " ", (t.evidence_ids || []).map((e) => [inline(e, known), " "])))));
    m.append(card);
  } else if (r.status === "queued" || r.status === "running") m.append(h("div", { class: "card" }, h("p", {}, "The investigation is in progress. This page updates by itself.")));
  if ((r.hypotheses || []).length) {
    m.append(h("h2", {}, "Hypotheses"));
    const grid = h("div", { class: "grid" });
    for (const hy of r.hypotheses) {
      const ev = (r.evidence || []).filter((e) => e.hypothesis_id === hy.hypothesis_id);
      grid.append(h("div", { class: "card h-" + String(hy.status).replace(/[^a-z]/g, ""), id: "ref-" + hy.hypothesis_id },
        h("h3", {}, hy.hypothesis_id + ": " + hy.statement), h("p", {}, h("span", { class: "badge" }, hy.status), " ", h("span", { class: "muted" }, hy.category.replace(/_/g, " ") + ", confidence " + Math.round(hy.confidence * 100) + "%")),
        hy.rejection_reason ? h("p", { class: "muted" }, "Rejected: " + hy.rejection_reason) : null,
        ...ev.map((e) => h("div", { class: "ev", id: "ref-" + e.evidence_id }, h("strong", {}, e.evidence_id + " " + e.tool + " (" + e.supports + ", strength " + e.strength + "): "), e.observation))));
    }
    m.append(grid);
  }
  for (const p of r.proposals || []) {
    m.append(h("h2", {}, "Proposed fix"), h("div", { class: "card" }, h("div", { class: "banner", role: "note" }, "Proposal only, not executed, requires human approval"),
      h("h3", {}, p.title), renderText(p.rationale, known),
      h("ol", {}, p.steps.map((s) => h("li", {}, s.action, " ", h("span", { class: "muted" }, "(risk " + s.risk + (s.reversible ? ", reversible" : ", not reversible") + ")")))),
      h("h3", {}, "Verify"), h("ul", {}, p.verification_checks.map((v) => h("li", {}, v))),
      (p.rollback || []).length ? [h("h3", {}, "Rollback"), h("ul", {}, p.rollback.map((v) => h("li", {}, v)))] : null));
  }
  if (r.proposals_withheld) m.append(h("p", { class: "err" }, "A proposal was withheld because it did not meet the safety contract."));
  if (data.sanitized && data.sanitized.links_removed) m.append(h("p", { class: "muted" }, data.sanitized.links_removed + " link(s) in the agent output were removed."));
  const actions = h("div", { class: "toolbar" });
  if (data.can_cancel && state.session.features && state.session.features.cancel && (r.status === "queued" || r.status === "running")) actions.append(h("button", { type: "button", class: "secondary", on: { click: async (ev) => {
    ev.target.disabled = true; try { await api("POST", "/api/investigations/" + id + "/cancel", {}); announce("Cancel requested"); } catch (e) { if (e.message !== "signed out") alert(errText(e)); }
  } } }, "Cancel investigation"));
  m.append(actions);
  if (state.session.features && state.session.features.chat && ["concluded", "abstained", "timed_out", "rejected"].includes(r.status) && (state.session.capabilities.includes("chat.send") || state.session.capabilities.includes("chat.read"))) viewChat(m, id, known);
  startStream();
}

/* ---------------------------------------------------------------- chat */
function viewChat(m, id, known) {
  const box = h("div", { class: "chat" });
  const canSend = state.session.capabilities.includes("chat.send");
  const input = h("textarea", { id: "chatin", rows: 2, maxlength: 1000 });
  const msg = h("p", { class: "err", role: "alert" });
  const send = h("button", { type: "submit" }, "Ask");
  m.append(h("h2", {}, "Follow-up questions"), h("div", { class: "card" }, box,
    canSend ? (() => { const f = h("form", {}, h("label", { for: "chatin" }, "Ask about this investigation"), input, send, msg);
      f.addEventListener("submit", async (ev) => { ev.preventDefault(); const text = input.value.trim(); if (!text) return; send.disabled = true; msg.textContent = "";
        try { await api("POST", "/api/investigations/" + id + "/chat", { message: text }); input.value = ""; announce("Question sent"); await loadChat(); pollChat(); }
        catch (e) { if (e.message !== "signed out") msg.textContent = errText(e); } send.disabled = false; });
      return f; })() : h("p", { class: "muted" }, "Your role can read the discussion but not ask questions.")));
  async function loadChat() {
    try { const d = await api("GET", "/api/investigations/" + id + "/chat"); box.replaceChildren(...d.messages.map((x) => h("div", { class: "msg " + x.role }, renderText(x.content, known)))); return d.messages; } catch (e) { return []; }
  }
  function pollChat() { stopChatPoll(); let n = 0; state.chatPoll = setInterval(async () => { const ms = await loadChat(); n++; if ((ms.length && ms[ms.length - 1].role === "assistant") || n > 45) stopChatPoll(); }, 2000); }
  loadChat();
}
function stopChatPoll() { if (state.chatPoll) { clearInterval(state.chatPoll); state.chatPoll = null; } }

/* ---------------------------------------------------------------- usage */
async function viewUsage() {
  stopChatPoll();
  const m = $("#main"); m.replaceChildren(h("h1", {}, "Usage today"));
  try {
    const u = await api("GET", "/api/usage");
    m.append(h("div", { class: "card" }, h("p", {}, "Date: " + u.day), h("p", {}, "Spent: USD " + Number(u.spent_usd).toFixed(2) + (u.daily_budget_usd != null ? " of " + u.daily_budget_usd : "")),
      h("p", {}, "Investigations: " + u.investigations), h("p", {}, "Tokens in/out: " + u.tokens_in + " / " + u.tokens_out)));
  } catch (e) { if (e.message !== "signed out") m.append(h("p", { class: "err" }, errText(e))); }
}

/* ---------------------------------------------------------------- live updates */
function startStream() {
  if (state.es || !window.EventSource) return;
  const es = new EventSource("/api/events"); state.es = es;
  es.addEventListener("status", () => { clearTimeout(state.timer); state.timer = setTimeout(refreshView, 400); });
  es.addEventListener("session_expired", () => { stopStreams(); state.session = null; renderLogin("Your session has ended"); });
}
function stopStreams() { if (state.es) { state.es.close(); state.es = null; } clearTimeout(state.timer); stopChatPoll(); }
function refreshView() { const m = /^#\/i\/(.+)$/.exec(location.hash); if (m && ID_RE.test(m[1])) { if (!document.activeElement || document.activeElement.id !== "chatin") viewDetail(m[1]); } else if (!location.hash || location.hash === "#/") viewList(); }

/* ---------------------------------------------------------------- routing */
function route() {
  if (!state.session) return;
  const hash = location.hash || "#/";
  const m = /^#\/i\/(.+)$/.exec(hash);
  renderHeader();
  if (m) { if (ID_RE.test(m[1])) viewDetail(m[1]); else { location.hash = "#/"; } }
  else if (hash === "#/usage" && state.session.capabilities.includes("usage.read")) viewUsage();
  else viewList();
}
async function boot() {
  window.addEventListener("hashchange", route);
  if (location.pathname === "/signed-out") { state.session = null; renderLogin("You have signed out"); return; }
  try { state.session = await api("GET", "/api/session"); route(); } catch (e) { if (e.message !== "signed out") renderLogin(); }
}
boot();
