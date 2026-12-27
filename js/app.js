import {
  ACTION_STATUSES, EVENT_TYPES, STATUS, STATUS_LABELS, WAITING_STATUSES,
  addEvent, applyResearch, buildEmailBody, buildEmailSubject, buildFollowUp, buildPrompt,
  caseFromCsvRow, cleanHttpUrl, confirmContact, daysSince, extractAllVideoIds, isFollowUpDue,
  lastActivity, mailtoUrl, markSubmitted, mergeCases, newCase, nowIso, parseCsv, parseResearch,
  requesterBlock, searchCases,
} from "./core.js";
import { DEFAULT_MODEL, listModels, researchVideo } from "./gemini.js";
import { deleteCase, loadCases, loadSetting, requestPersistence, saveCase, saveCases, saveSetting } from "./store.js";

const REQUESTER_FIELDS = [
  ["full_legal_name", "Full legal name", "name"],
  ["default_email", "Email you send requests from", "email"],
  ["phone", "Phone", "tel"],
  ["street_address", "Street address", "street-address"],
  ["city", "City", "address-level2"],
  ["state", "State", "address-level1"],
  ["zip", "ZIP", "postal-code"],
  ["country", "Country", "country-name"],
  ["requester_type", "Requester type", "off"],
];

const state = {
  cases: [],
  settings: {
    requester: { requester_type: "Individual", country: "United States" },
    geminiKey: "",
    model: DEFAULT_MODEL,
    followupDays: 30,
  },
  models: [],
  filter: "ALL",
  query: "",
  queue: [],
  researching: new Set(),
};

const view = document.getElementById("view");
const toastEl = document.getElementById("toast");

// ---------------------------------------------------------------- helpers

const esc = (value) =>
  String(value ?? "").replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]);

const thumb = (id) => `https://i.ytimg.com/vi/${encodeURIComponent(id)}/mqdefault.jpg`;
const byId = (id) => state.cases.find((c) => c.videoId === id);
const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" }) : "");

let toastTimer;
function toast(message) {
  toastEl.textContent = message;
  toastEl.classList.add("show");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.remove("show"), 2600);
}

function pillClass(status) {
  if (ACTION_STATUSES.has(status)) return "action";
  if (WAITING_STATUSES.has(status)) return "waiting";
  if (status === "RECORDS_RECEIVED") return "good";
  if (status === "DENIED") return "bad";
  return "";
}

function pill(c) {
  if (state.researching.has(c.videoId)) return `<span class="pill waiting"><span class="spinner"></span> Researching</span>`;
  if (state.queue.includes(c.videoId)) return `<span class="pill">In queue</span>`;
  return `<span class="pill ${pillClass(c.status)}">${esc(STATUS_LABELS[c.status] || c.status)}</span>`;
}

function link(url, label) {
  const safe = cleanHttpUrl(url);
  return safe ? `<a href="${esc(safe)}" target="_blank" rel="noopener noreferrer">${esc(label || safe)}</a>` : esc(url);
}

async function copyText(text, label = "Copied") {
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const area = document.createElement("textarea");
    area.value = text;
    document.body.append(area);
    area.select();
    document.execCommand("copy");
    area.remove();
  }
  toast(label);
}

async function persist(c) {
  c.updatedAt = nowIso();
  await saveCase(c);
}

const saveSettings = () => saveSetting("settings", state.settings);
const requesterReady = () => Boolean(state.settings.requester.full_legal_name && state.settings.requester.default_email);

// ---------------------------------------------------------------- adding + research

async function addLinks(text) {
  const ids = extractAllVideoIds(text);
  if (!ids.length) {
    toast("No YouTube link found in that text.");
    return [];
  }
  const added = [];
  let duplicates = 0;
  for (const id of ids) {
    if (byId(id)) {
      duplicates += 1;
      continue;
    }
    const c = newCase(id);
    state.cases.push(c);
    await saveCase(c);
    added.push(id);
  }
  if (added.length && state.settings.geminiKey) enqueue(added);
  const parts = [];
  if (added.length) parts.push(`${added.length} added`);
  if (duplicates) parts.push(`${duplicates} already tracked`);
  toast(parts.join(", "));
  if (!added.length && ids.length === 1) location.hash = `#/case/${ids[0]}`;
  return added;
}

function enqueue(ids) {
  for (const id of ids) {
    if (!state.queue.includes(id) && !state.researching.has(id)) state.queue.push(id);
  }
  pump();
}

let pumping = false;
async function pump() {
  if (pumping) return;
  pumping = true;
  while (state.queue.length) {
    const id = state.queue.shift();
    const c = byId(id);
    if (!c) continue;
    state.researching.add(id);
    softRender();
    try {
      const result = await researchVideo(id, { key: state.settings.geminiKey, model: state.settings.model });
      c.title ||= result.info.title || "";
      c.channel ||= result.info.channel || "";
      c.researchText = result.text;
      c.sources = result.sources;
      if (result.research) {
        applyResearch(c, result.research, state.settings.requester, { text: result.text, sources: result.sources });
      } else {
        c.status = STATUS.RESEARCH_RETRY;
        c.detail = "Gemini answered but not in the expected format. Read the answer below, or try again.";
      }
    } catch (error) {
      c.status = STATUS.RESEARCH_RETRY;
      c.detail = `Research failed: ${error.message}`;
      if ([401, 403, 404, 429].includes(error.status)) {
        // Key, quota or model problem: every remaining item would fail the same way.
        state.queue.length = 0;
        toast("Research stopped. Check the Gemini key or model in Setup.");
      }
    }
    state.researching.delete(id);
    await persist(c);
    softRender();
  }
  pumping = false;
}

// ---------------------------------------------------------------- views

function caseItem(c) {
  const sub = [c.agency, c.research?.date_of_incident, c.channel].filter(Boolean).join(" · ") || c.detail || c.videoId;
  return `<li><a class="item" href="#/case/${esc(c.videoId)}">
    <img src="${thumb(c.videoId)}" alt="" loading="lazy">
    <div class="body"><div class="title">${esc(c.title || c.videoId)}</div><div class="sub">${esc(sub)}</div>
    <div style="margin-top:5px">${pill(c)}</div></div></a></li>`;
}

function viewHome() {
  const needs = state.cases.filter((c) => ACTION_STATUSES.has(c.status) && c.status !== STATUS.RESEARCH_RETRY);
  const waiting = state.cases.filter((c) => WAITING_STATUSES.has(c.status));
  const due = waiting.filter((c) => isFollowUpDue(c, state.settings.followupDays));
  const pending = state.cases.filter((c) => [STATUS.RESEARCH_PENDING, STATUS.RESEARCH_RETRY].includes(c.status));
  const idle = pending.filter((c) => !state.queue.includes(c.videoId) && !state.researching.has(c.videoId));
  const busy = state.queue.length + state.researching.size;
  const recent = (list) => [...list].sort((a, b) => (b.updatedAt || "").localeCompare(a.updatedAt || ""));

  const setup = [];
  if (!requesterReady()) setup.push("your requester details");
  if (!state.settings.geminiKey) setup.push("a Gemini key for automatic research");

  return `<h1>Bodycam Requester</h1>
  ${setup.length ? `<div class="card attention"><p>Finish setup: add ${esc(setup.join(" and "))}.</p><a class="btn block" href="#/settings">Open setup</a></div>` : ""}
  <div class="card">
    <h3>Request a video</h3>
    <textarea id="links" placeholder="Paste one or more YouTube links" autocapitalize="off" autocomplete="off" spellcheck="false"></textarea>
    <div class="row"><button data-action="paste">Paste</button><button class="primary" data-action="add">Add</button></div>
  </div>
  <div class="stats">
    <a class="stat" href="#/cases" data-filter="ACTION"><b>${needs.length}</b><span>Need you</span></a>
    <a class="stat" href="#/cases" data-filter="WAITING"><b>${waiting.length}</b><span>Waiting on agency</span></a>
    <a class="stat" href="#/cases" data-filter="ALL"><b>${state.cases.length}</b><span>All cases</span></a>
  </div>
  ${busy ? `<p class="muted small" style="margin-top:12px"><span class="spinner"></span> Researching ${busy} video${busy > 1 ? "s" : ""}. Keep the app open.</p>` : ""}
  ${idle.length && state.settings.geminiKey ? `<div class="row"><button data-action="research-all">Research ${idle.length} waiting video${idle.length > 1 ? "s" : ""}</button></div>` : ""}
  ${needs.length ? `<h2>Needs you</h2><ul class="list">${recent(needs).slice(0, 25).map(caseItem).join("")}</ul>` : ""}
  ${due.length ? `<h2>Follow-up due (${state.settings.followupDays}+ days)</h2><ul class="list">${recent(due).slice(0, 25).map(caseItem).join("")}</ul>` : ""}
  ${!state.cases.length ? `<p class="muted" style="margin-top:16px">No cases yet. Paste a link above, or share a video to this app from YouTube.</p>` : ""}`;
}

const FILTERS = [
  ["ALL", "All"],
  ["ACTION", "Need you"],
  ["WAITING", "Waiting"],
  ["DUE", "Follow-up due"],
  ["RESEARCH", "To research"],
  ["NOT_READY", "Not ready"],
  ["RECORDS_RECEIVED", "Received"],
  ["DONE", "Denied / closed"],
];

function filterCases() {
  const f = state.filter;
  const match = (c) => {
    if (f === "ALL") return true;
    if (f === "ACTION") return ACTION_STATUSES.has(c.status);
    if (f === "WAITING") return WAITING_STATUSES.has(c.status);
    if (f === "DUE") return isFollowUpDue(c, state.settings.followupDays);
    if (f === "RESEARCH") return [STATUS.RESEARCH_PENDING, STATUS.RESEARCH_RETRY].includes(c.status);
    if (f === "DONE") return ["DENIED", "CLOSED"].includes(c.status);
    return c.status === f;
  };
  return searchCases(state.cases.filter(match), state.query).sort((a, b) => (b.updatedAt || "").localeCompare(a.updatedAt || ""));
}

function caseListHtml() {
  const list = filterCases();
  const shown = list.slice(0, 150);
  return `<p class="muted small">${list.length} case${list.length === 1 ? "" : "s"}${list.length > shown.length ? `, showing the latest ${shown.length}` : ""}</p>
  <ul class="list">${shown.map(caseItem).join("")}</ul>`;
}

function viewCases() {
  return `<h1>Cases</h1>
  <input id="search" type="search" placeholder="Search name, agency, place, reference" value="${esc(state.query)}" autocomplete="off">
  <div class="chips">${FILTERS.map(([key, label]) => `<button class="chip ${state.filter === key ? "on" : ""}" data-action="filter" data-value="${key}">${label}</button>`).join("")}</div>
  <div id="results">${caseListHtml()}</div>`;
}

function researchCard(c) {
  const hasKey = Boolean(state.settings.geminiKey);
  const busy = state.researching.has(c.videoId) || state.queue.includes(c.videoId);
  return `<div class="card">
    <h3>Research</h3>
    ${busy ? `<p class="muted"><span class="spinner"></span> Researching now. This can take a minute.</p>` : `
    ${hasKey ? `<button class="primary block" data-action="research">${c.research ? "Research again" : "Research this video"}</button>` : `<p class="muted small">No Gemini key saved, so research is by hand: copy the prompt, ask Gemini, paste the answer back.</p>`}
    <details ${hasKey ? "" : "open"} style="margin-top:12px"><summary>Research by hand</summary>
      <div class="row"><button data-action="copy-prompt">Copy prompt</button><a class="btn" href="https://gemini.google.com/app" target="_blank" rel="noopener noreferrer">Open Gemini</a></div>
      <label for="manual">Paste Gemini's full answer</label>
      <textarea id="manual"></textarea>
      <div class="row"><button data-action="use-answer">Use this answer</button></div>
    </details>`}
  </div>`;
}

function actionCard(c) {
  const req = state.settings.requester;
  switch (c.status) {
    case STATUS.REVIEW_NEEDED:
      return `<div class="card attention">
        <h3>Check the contact</h3>
        <p class="small">Open the official page and make sure this is really where the agency takes records requests. Fix it below if it is wrong.</p>
        <dl>${c.to ? `<dt>Email</dt><dd>${esc(c.to)}${c.cc ? `<br><span class="muted">CC ${esc(c.cc)}</span>` : ""}</dd>` : ""}
        ${c.portalUrl ? `<dt>Portal</dt><dd>${link(c.portalUrl)}</dd>` : ""}</dl>
        <dt>Official pages</dt><ul class="links">${(c.research?.official_source_links || []).map((u) => `<li>${link(u)}</li>`).join("")}</ul>
        <div class="row"><button class="primary" data-action="confirm">Contact is correct</button></div>
      </div>`;
    case STATUS.EMAIL_READY:
    case "BOUNCE_INVALID_EMAIL":
      return `<div class="card attention">
        <h3>Send the request</h3>
        <dl><dt>To</dt><dd>${esc(c.to)}</dd>${c.cc ? `<dt>CC</dt><dd>${esc(c.cc)}</dd>` : ""}<dt>Subject</dt><dd>${esc(c.subject)}</dd></dl>
        <p class="muted small" style="margin-top:10px">Opens your mail app with everything filled in. ${req.default_email ? `Send it from <b>${esc(req.default_email)}</b>.` : ""}</p>
        <div class="row"><button class="primary" data-action="send-email">Open in mail app</button><button data-action="copy-email">Copy email</button></div>
        <div class="row"><button data-action="mark-sent">I sent it</button></div>
      </div>`;
    case STATUS.PORTAL_REQUIRED:
    case "PORTAL_PREPARED":
    case "AWAITING_PORTAL_ACTION":
      return `<div class="card attention">
        <h3>Submit on the agency portal</h3>
        <p class="small">Open the portal, then use the copy buttons to fill the form.</p>
        <div class="row">${cleanHttpUrl(c.portalUrl) ? `<a class="btn primary" href="${esc(cleanHttpUrl(c.portalUrl))}" target="_blank" rel="noopener noreferrer">Open portal</a>` : `<span class="muted">Add the portal link under Contact and draft.</span>`}</div>
        <div class="row tight">
          <button class="mini" data-action="copy" data-what="body">Request text</button>
          <button class="mini" data-action="copy" data-what="subject">Subject</button>
          <button class="mini" data-action="copy" data-what="name">Name</button>
          <button class="mini" data-action="copy" data-what="email">Email</button>
          <button class="mini" data-action="copy" data-what="phone">Phone</button>
          <button class="mini" data-action="copy" data-what="address">Address</button>
        </div>
        <label for="reference">Confirmation or request number</label>
        <input id="reference" value="${esc(c.reference)}" autocomplete="off">
        <div class="row"><button data-action="mark-portal">I submitted it</button></div>
      </div>`;
    default:
      if (WAITING_STATUSES.has(c.status) || ["CLARIFICATION_REQUIRED", "FEE_REQUIRED", "LEGAL_CERTIFICATION_REQUIRED"].includes(c.status)) {
        const days = daysSince(lastActivity(c));
        return `<div class="card">
          <h3>${WAITING_STATUSES.has(c.status) ? "Waiting on the agency" : esc(STATUS_LABELS[c.status])}</h3>
          <p class="muted small">Last activity ${days} day${days === 1 ? "" : "s"} ago${c.reference ? ` · ref ${esc(c.reference)}` : ""}.</p>
          <div class="row">${c.to ? `<button data-action="follow-up">Send follow-up</button>` : ""}
          ${cleanHttpUrl(c.portalUrl) ? `<a class="btn" href="${esc(cleanHttpUrl(c.portalUrl))}" target="_blank" rel="noopener noreferrer">Open portal</a>` : ""}</div>
        </div>`;
      }
      return "";
  }
}

function viewCase(id) {
  const c = byId(id);
  if (!c) return `<a class="back" href="#/cases">‹ Cases</a><p>Case not found.</p>`;
  const r = c.research;
  const showResearch = [STATUS.RESEARCH_PENDING, STATUS.RESEARCH_RETRY, STATUS.NOT_READY, STATUS.REVIEW_NEEDED].includes(c.status);
  const details = r
    ? [
        ["Person involved", r.person_suspect_involved],
        ["Incident date", r.date_of_incident],
        ["Location", r.exact_location],
        ["Agency", r.law_enforcement_agency_involved],
        ["Call / charges", r.nature_of_call_or_charges],
        ["Summary", r.summary],
        ["Case numbers", r.incident_or_case_numbers],
        ["Confidence", r.confidence_level],
        ["Video type", r.video_format],
        ["Research notes", r.notes || r.not_ready_reason],
      ].filter(([, v]) => v)
    : [];

  return `<a class="back" href="#/cases">‹ Cases</a>
  <div class="hero"><a href="${esc(c.url)}" target="_blank" rel="noopener noreferrer"><img src="${thumb(c.videoId)}" alt="Open video on YouTube"></a></div>
  <h1 style="margin-top:12px">${esc(c.title || c.videoId)}</h1>
  <p>${pill(c)} <span class="muted small">${esc(c.channel)}</span></p>
  ${c.detail ? `<p class="muted small">${esc(c.detail)}</p>` : ""}
  ${actionCard(c)}
  ${showResearch ? researchCard(c) : ""}
  ${details.length ? `<div class="card"><h3>Incident</h3><dl>${details.map(([k, v]) => `<dt>${k}</dt><dd>${esc(v)}</dd>`).join("")}</dl>
    ${(r.official_source_links || []).length ? `<dt>Official pages</dt><ul class="links">${r.official_source_links.map((u) => `<li>${link(u)}</li>`).join("")}</ul>` : ""}</div>` : ""}
  <div class="card"><details ${c.status === STATUS.NOT_READY && r ? "open" : ""}><summary>Contact and draft</summary>
    <label for="f-to">Send to (email)</label><input id="f-to" type="email" value="${esc(c.to)}" autocapitalize="off" autocomplete="off">
    <label for="f-cc">CC</label><input id="f-cc" value="${esc(c.cc)}" autocapitalize="off" autocomplete="off">
    <label for="f-portal">Portal link</label><input id="f-portal" type="url" value="${esc(c.portalUrl)}" autocapitalize="off" autocomplete="off">
    <label for="f-subject">Subject</label><input id="f-subject" value="${esc(c.subject)}">
    <label for="f-body">Request text</label><textarea id="f-body" class="tall">${esc(c.body)}</textarea>
    <div class="row"><button class="primary" data-action="save-draft">Save</button>${r ? `<button data-action="rebuild">Rebuild from research</button>` : ""}</div>
    ${[STATUS.NOT_READY, STATUS.RESEARCH_RETRY, STATUS.RESEARCH_PENDING].includes(c.status) ? `<div class="row"><button data-action="confirm">I checked this contact, make it ready</button></div>` : ""}
  </details></div>
  <div class="card"><h3>Timeline</h3>
    ${(c.events || []).length ? `<ul class="timeline">${[...c.events].reverse().map((e) => `<li><time>${esc(fmtDate(e.at))}${e.status ? ` · ${esc(STATUS_LABELS[e.status] || e.status)}` : ""}</time>${esc(e.summary)}</li>`).join("")}</ul>` : `<p class="muted small">Nothing logged yet.</p>`}
    <details style="margin-top:10px"><summary>Log a reply or note</summary>
      <label for="e-type">What happened</label>
      <select id="e-type">${EVENT_TYPES.map((t) => `<option value="${t.type}">${t.label}</option>`).join("")}</select>
      <label for="e-ref">Reference number (optional)</label><input id="e-ref" value="${esc(c.reference)}" autocomplete="off">
      <label for="e-summary">Details</label><textarea id="e-summary"></textarea>
      <div class="row"><button data-action="add-event">Save to timeline</button></div>
    </details>
  </div>
  ${c.notes ? `<div class="card"><h3>Notes</h3><p class="small" style="white-space:pre-wrap">${esc(c.notes)}</p></div>` : ""}
  ${c.researchText ? `<div class="card"><details><summary>Gemini's full answer</summary><pre class="answer">${esc(c.researchText)}</pre>
    ${(c.sources || []).length ? `<dt>Pages Gemini searched</dt><ul class="links">${c.sources.slice(0, 12).map((s) => `<li>${link(s.url, s.title || s.url)}</li>`).join("")}</ul>` : ""}</details></div>` : ""}
  <div class="row"><button class="danger" data-action="delete">Delete this case</button></div>`;
}

function viewSettings() {
  const s = state.settings;
  const models = [...new Set([s.model, DEFAULT_MODEL, ...state.models])].filter(Boolean);
  return `<h1>Setup</h1>
  <div class="card"><h3>Requester details</h3>
    <p class="muted small">Printed at the bottom of every request so the agency can reply. Stored only on this phone.</p>
    ${REQUESTER_FIELDS.map(([key, label, auto]) => `<label for="r-${key}">${label}</label><input id="r-${key}" value="${esc(s.requester[key] || "")}" autocomplete="${auto}" ${key === "default_email" ? 'type="email" autocapitalize="off"' : ""}>`).join("")}
    <div class="row"><button class="primary" data-action="save-requester">Save details</button></div>
  </div>
  <div class="card"><h3>Automatic research</h3>
    <p class="muted small">Research runs on Google Gemini using your own key. Get a free one at ${link("https://aistudio.google.com/apikey", "aistudio.google.com/apikey")}, then paste it here. Without a key you can still research by hand inside each case.</p>
    <label for="g-key">Gemini API key</label><input id="g-key" type="password" value="${esc(s.geminiKey)}" autocomplete="off" autocapitalize="off">
    <label for="g-model">Model</label>
    <select id="g-model">${models.map((m) => `<option ${m === s.model ? "selected" : ""}>${esc(m)}</option>`).join("")}</select>
    <div class="row"><button class="primary" data-action="save-key">Save and test key</button></div>
  </div>
  <div class="card"><h3>Follow-ups</h3>
    <label for="f-days">Remind me after this many days without a reply</label>
    <input id="f-days" type="number" inputmode="numeric" min="1" max="365" value="${esc(s.followupDays)}">
    <div class="row"><button data-action="save-days">Save</button></div>
  </div>
  <div class="card"><h3>Backup and import</h3>
    <p class="muted small">Your cases live on this phone only. Export a backup now and then. Import accepts a backup from this app, or the CSV from the computer tool's export command.</p>
    <div class="row"><button data-action="export">Export backup</button><button data-action="import">Import file</button></div>
    <input id="import-file" type="file" accept=".json,.csv,application/json,text/csv" hidden>
  </div>
  <div class="card"><h3>Put it on your home screen</h3>
    <p class="muted small">Android (Chrome): menu ⋮ then “Add to Home screen” or “Install app”. After that you can share a video from the YouTube app straight to Bodycam Requester.<br>iPhone (Safari): Share button, then “Add to Home Screen”.</p>
  </div>
  <p class="muted small">${state.cases.length} cases stored on this device.</p>`;
}

// ---------------------------------------------------------------- routing + render

function route() {
  const [, name = "", arg = ""] = location.hash.replace(/^#/, "").split("/");
  return { name: name || "home", arg: decodeURIComponent(arg) };
}

function render() {
  const { name, arg } = route();
  const tab = name === "case" ? "cases" : name;
  document.querySelectorAll("#nav a").forEach((a) => a.classList.toggle("on", a.dataset.tab === tab));
  if (name === "cases") view.innerHTML = viewCases();
  else if (name === "case") view.innerHTML = viewCase(arg);
  else if (name === "settings") view.innerHTML = viewSettings();
  else view.innerHTML = viewHome();
}

// Background updates must not wipe something the user is typing.
function softRender() {
  const active = document.activeElement;
  if (active && view.contains(active) && /^(INPUT|TEXTAREA|SELECT)$/.test(active.tagName)) return;
  if ([...view.querySelectorAll("input, textarea")].some((el) => el.type !== "file" && el.value !== el.defaultValue)) return;
  const y = scrollY;
  render();
  scrollTo(0, y);
}

window.addEventListener("hashchange", () => {
  render();
  scrollTo(0, 0);
});

// ---------------------------------------------------------------- actions

function readDraft(c) {
  const get = (id) => document.getElementById(id)?.value;
  if (get("f-body") === undefined) return;
  c.to = get("f-to").trim();
  c.cc = get("f-cc").trim();
  c.portalUrl = get("f-portal").trim();
  c.subject = get("f-subject").trim();
  c.body = get("f-body");
}

function download(name, text, type) {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

async function importFile(file) {
  const text = await file.text();
  let incoming = [];
  let settings = null;
  if (/^\s*[{[]/.test(text)) {
    const data = JSON.parse(text);
    incoming = Array.isArray(data) ? data : data.cases || [];
    settings = data.settings || null;
  } else {
    incoming = parseCsv(text).map(caseFromCsvRow).filter(Boolean);
  }
  const merged = mergeCases(state.cases, incoming);
  state.cases = merged.cases;
  await saveCases(state.cases);
  if (settings && !requesterReady() && settings.requester) {
    state.settings.requester = { ...state.settings.requester, ...settings.requester };
    await saveSettings();
  }
  toast(`Imported: ${merged.added} new, ${merged.updated} updated`);
  render();
}

const actions = {
  async paste() {
    try {
      document.getElementById("links").value = await navigator.clipboard.readText();
    } catch {
      toast("Could not read the clipboard. Long-press the box and choose Paste.");
    }
  },
  async add() {
    const box = document.getElementById("links");
    const added = await addLinks(box.value);
    if (added.length || extractAllVideoIds(box.value).length) box.value = "";
    if (added.length === 1 && !state.settings.geminiKey) location.hash = `#/case/${added[0]}`;
    else render();
  },
  "research-all"() {
    const ids = state.cases
      .filter((c) => [STATUS.RESEARCH_PENDING, STATUS.RESEARCH_RETRY].includes(c.status))
      .sort((a, b) => (b.createdAt || "").localeCompare(a.createdAt || ""))
      .map((c) => c.videoId);
    enqueue(ids);
    render();
  },
  filter(_c, el) {
    state.filter = el.dataset.value;
    render();
  },
  research(c) {
    enqueue([c.videoId]);
    render();
  },
  "copy-prompt"(c) {
    copyText(buildPrompt(c.videoId, { withJson: true }), "Prompt copied. Paste it into Gemini.");
  },
  async "use-answer"(c) {
    const text = document.getElementById("manual").value.trim();
    if (!text) return toast("Paste Gemini's answer first.");
    const research = parseResearch(text);
    if (!research) return toast("No details block found. Copy Gemini's whole answer, including the JSON part.");
    applyResearch(c, research, state.settings.requester, { text });
    await persist(c);
    render();
    scrollTo(0, 0);
  },
  async confirm(c) {
    readDraft(c);
    if (!confirmContact(c)) return toast("Add an email address or a portal link first.");
    if (!c.subject && c.research) c.subject = buildEmailSubject(c.research);
    if (!c.body && c.research) c.body = buildEmailBody(c.research, state.settings.requester);
    await persist(c);
    render();
    scrollTo(0, 0);
  },
  async "save-draft"(c) {
    readDraft(c);
    await persist(c);
    toast("Saved");
    render();
  },
  async rebuild(c) {
    c.subject = buildEmailSubject(c.research);
    c.body = buildEmailBody(c.research, state.settings.requester);
    await persist(c);
    toast("Draft rebuilt");
    render();
  },
  "send-email"(c) {
    if (!requesterReady()) return toast("Add your requester details in Setup first.");
    location.href = mailtoUrl(c);
  },
  "copy-email"(c) {
    copyText(`To: ${c.to}\nCC: ${c.cc}\nSubject: ${c.subject}\n\n${c.body}`, "Email copied");
  },
  async "mark-sent"(c) {
    markSubmitted(c, "email");
    await saveCase(c);
    toast("Marked as sent");
    render();
  },
  copy(c, el) {
    const req = state.settings.requester;
    const address = requesterBlock(req).split("\n").pop().replace(/^Address: /, "");
    const value = { body: c.body, subject: c.subject, name: req.full_legal_name, email: req.default_email, phone: req.phone, address }[el.dataset.what];
    if (!value) return toast("Nothing to copy. Check Setup.");
    copyText(value, `${el.textContent} copied`);
  },
  async "mark-portal"(c) {
    markSubmitted(c, "portal", { reference: document.getElementById("reference").value.trim() });
    await saveCase(c);
    toast("Marked as submitted");
    render();
  },
  "follow-up"(c) {
    const { subject, body } = buildFollowUp(c, state.settings.requester);
    location.href = mailtoUrl({ to: c.to, cc: c.cc, subject, body });
  },
  async "add-event"(c) {
    const type = EVENT_TYPES.find((t) => t.type === document.getElementById("e-type").value);
    const summary = document.getElementById("e-summary").value.trim() || type.label;
    const reference = document.getElementById("e-ref").value.trim();
    if (reference) c.reference = reference;
    addEvent(c, { type: type.type, summary, status: type.status });
    await saveCase(c);
    toast("Saved to timeline");
    render();
  },
  async delete(c) {
    if (!confirm("Delete this case from this phone?")) return;
    state.cases = state.cases.filter((item) => item !== c);
    await deleteCase(c.videoId);
    location.hash = "#/cases";
  },
  async "save-requester"() {
    for (const [key] of REQUESTER_FIELDS) state.settings.requester[key] = document.getElementById(`r-${key}`).value.trim();
    await saveSettings();
    toast("Details saved");
  },
  async "save-key"() {
    state.settings.geminiKey = document.getElementById("g-key").value.trim();
    state.settings.model = document.getElementById("g-model").value || DEFAULT_MODEL;
    await saveSettings();
    if (!state.settings.geminiKey) return toast("Key removed. Research is by hand.");
    try {
      state.models = await listModels(state.settings.geminiKey);
      toast("Key works");
      render();
    } catch (error) {
      toast(`Key test failed: ${error.message}`);
    }
  },
  async "save-days"() {
    state.settings.followupDays = Math.max(1, Number(document.getElementById("f-days").value) || 30);
    await saveSettings();
    toast("Saved");
  },
  export() {
    // The Gemini key stays out of backups on purpose.
    const data = { app: "bodycam-requester", exportedAt: nowIso(), settings: { requester: state.settings.requester }, cases: state.cases };
    download(`bodycam-backup-${nowIso().slice(0, 10)}.json`, JSON.stringify(data, null, 1), "application/json");
  },
  import() {
    document.getElementById("import-file").click();
  },
};

view.addEventListener("click", (event) => {
  const stat = event.target.closest("[data-filter]");
  if (stat) state.filter = stat.dataset.filter;
  const el = event.target.closest("[data-action]");
  if (!el) return;
  const { name, arg } = route();
  const c = name === "case" ? byId(arg) : null;
  Promise.resolve(actions[el.dataset.action]?.(c, el)).catch((error) => toast(error.message));
});

view.addEventListener("input", (event) => {
  if (event.target.id !== "search") return;
  state.query = event.target.value;
  document.getElementById("results").innerHTML = caseListHtml();
});

view.addEventListener("change", (event) => {
  if (event.target.id !== "import-file" || !event.target.files[0]) return;
  importFile(event.target.files[0]).catch((error) => toast(`Import failed: ${error.message}`));
});

// ---------------------------------------------------------------- start

async function start() {
  const [cases, settings] = await Promise.all([loadCases(), loadSetting("settings")]);
  state.cases = cases || [];
  if (settings) state.settings = { ...state.settings, ...settings, requester: { ...state.settings.requester, ...settings.requester } };

  // A video shared to the app from YouTube arrives as ?url= / ?text=.
  const params = new URLSearchParams(location.search);
  const shared = [params.get("url"), params.get("text"), params.get("title")].filter(Boolean).join(" ");
  if (shared) {
    history.replaceState(null, "", location.pathname + location.hash);
    const added = await addLinks(shared);
    if (added.length === 1) location.hash = `#/case/${added[0]}`;
  }

  render();
  requestPersistence();
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
}

start().catch((error) => {
  view.innerHTML = `<h1>Bodycam Requester</h1><p>Could not open storage on this device: ${esc(error.message)}</p>`;
});
