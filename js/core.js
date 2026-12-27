// Pure workflow logic: no DOM, no storage. Ported from the desktop
// bodycam_workflow package so the phone app classifies and drafts the same way.

export const STATUS = {
  RESEARCH_PENDING: "RESEARCH_PENDING",
  RESEARCH_RETRY: "RESEARCH_RETRY",
  REVIEW_NEEDED: "REVIEW_NEEDED",
  NOT_READY: "NOT_READY",
  EMAIL_READY: "EMAIL_READY",
  EMAIL_SENT: "EMAIL_SENT",
  PORTAL_REQUIRED: "PORTAL_REQUIRED",
  PORTAL_SUBMITTED: "PORTAL_SUBMITTED",
  AWAITING_RESPONSE: "AWAITING_RESPONSE",
  CLARIFICATION_REQUIRED: "CLARIFICATION_REQUIRED",
  FEE_REQUIRED: "FEE_REQUIRED",
  LEGAL_CERTIFICATION_REQUIRED: "LEGAL_CERTIFICATION_REQUIRED",
  RECORDS_RECEIVED: "RECORDS_RECEIVED",
  DENIED: "DENIED",
  CLOSED: "CLOSED",
};

export const STATUS_LABELS = {
  RESEARCH_PENDING: "Waiting for research",
  RESEARCH_RETRY: "Research failed",
  REVIEW_NEEDED: "Check contact",
  NOT_READY: "Not ready",
  EMAIL_READY: "Ready to email",
  EMAIL_SENT: "Email sent",
  PORTAL_REQUIRED: "Portal needed",
  PORTAL_PREPARED: "Portal needed",
  PORTAL_SUBMITTED: "Portal submitted",
  AWAITING_RESPONSE: "Awaiting response",
  AWAITING_PORTAL_ACTION: "Portal action needed",
  CLARIFICATION_REQUIRED: "Clarification asked",
  FEE_REQUIRED: "Fee requested",
  LEGAL_CERTIFICATION_REQUIRED: "Certification needed",
  BOUNCE_INVALID_EMAIL: "Email bounced",
  RECORDS_RECEIVED: "Records received",
  DENIED: "Denied",
  CLOSED: "Closed",
  DUPLICATE: "Duplicate",
};

// Statuses where the next move is yours.
export const ACTION_STATUSES = new Set([
  "REVIEW_NEEDED",
  "EMAIL_READY",
  "PORTAL_REQUIRED",
  "PORTAL_PREPARED",
  "RESEARCH_RETRY",
  "CLARIFICATION_REQUIRED",
  "FEE_REQUIRED",
  "LEGAL_CERTIFICATION_REQUIRED",
  "AWAITING_PORTAL_ACTION",
  "BOUNCE_INVALID_EMAIL",
]);

// Statuses where the request is out and the agency owes a reply.
export const WAITING_STATUSES = new Set(["EMAIL_SENT", "PORTAL_SUBMITTED", "AWAITING_RESPONSE"]);

export const EVENT_TYPES = [
  { type: "response", label: "Agency replied", status: "AWAITING_RESPONSE" },
  { type: "clarification", label: "Clarification asked", status: "CLARIFICATION_REQUIRED" },
  { type: "fee", label: "Fee notice", status: "FEE_REQUIRED" },
  { type: "records", label: "Records received", status: "RECORDS_RECEIVED" },
  { type: "denial", label: "Denied", status: "DENIED" },
  { type: "bounce", label: "Email bounced", status: "BOUNCE_INVALID_EMAIL" },
  { type: "closed", label: "Closed", status: "CLOSED" },
  { type: "note", label: "Note only", status: "" },
];

// ---------------------------------------------------------------- YouTube

const ID_RE = /^[A-Za-z0-9_-]{11}$/;

export function extractVideoId(input) {
  const value = String(input || "").trim();
  if (ID_RE.test(value)) return value;
  let parsed;
  try {
    parsed = new URL(/^https?:\/\//i.test(value) ? value : `https://${value}`);
  } catch {
    return "";
  }
  const host = parsed.hostname.toLowerCase().replace(/^www\./, "");
  if (["youtube.com", "m.youtube.com", "music.youtube.com"].includes(host)) {
    if (parsed.pathname === "/watch") {
      const id = parsed.searchParams.get("v") || "";
      return ID_RE.test(id) ? id : "";
    }
    const parts = parsed.pathname.split("/").filter(Boolean);
    if (parts.length >= 2 && ["shorts", "embed", "live"].includes(parts[0]) && ID_RE.test(parts[1])) {
      return parts[1];
    }
    return "";
  }
  if (host === "youtu.be") {
    const id = parsed.pathname.replace(/^\/+/, "").split("/")[0];
    return ID_RE.test(id) ? id : "";
  }
  return "";
}

// Pull every YouTube video out of free text (a pasted list, a shared message).
export function extractAllVideoIds(text) {
  const ids = [];
  for (const token of String(text || "").split(/[\s,;<>"']+/)) {
    if (!token) continue;
    const looksLikeLink = /youtu\.?be/i.test(token);
    const id = looksLikeLink ? extractVideoId(token) : "";
    if (id && !ids.includes(id)) ids.push(id);
  }
  if (!ids.length) {
    const bare = String(text || "").trim();
    if (ID_RE.test(bare)) ids.push(bare);
  }
  return ids;
}

export function normalizeUrl(videoId) {
  return `https://www.youtube.com/watch?v=${videoId}`;
}

// ---------------------------------------------------------------- research

export const RESEARCH_PROMPT = `Research this YouTube police/bodycam video and identify the exact real-world incident.

YouTube link:
{youtube_url}

I need accurate public-records request details. Please identify:

1. Video title and channel name
2. Whether this appears to be a compilation or a single incident
3. Name of the person/suspect involved
4. Date of incident
5. Exact location of incident
6. Law-enforcement agency involved
7. Police department or sheriff's office involved
8. Summary of what happened
9. Nature of call or charges
10. Whether body-worn camera footage likely exists
11. Public-records contact method:
   - records custodian email
   - police department records email
   - city clerk email
   - sheriff/public-records email
   - agency-head/sheriff email if publicly listed
   - public-records portal link if required
12. Official source links for the agency/contact information
13. Any court/case/incident numbers if available
14. Confidence level: High, Medium, or Low
15. If details are unclear, explain exactly what is missing

Important rules:
- Do not guess.
- Separate confirmed facts from likely assumptions.
- Prefer official city, county, sheriff, police department, court, or public-records pages.
- If the video is a compilation, identify only the specific incident shown in the thumbnail/main segment if possible.
- If the incident cannot be confidently identified, say NOT READY and explain why.
- Do not rely only on the YouTube title.
- Provide enough detail to draft a public-records request for bodycam footage.
`;

export const JSON_INSTRUCTION = `
Finish your answer with one \`\`\`json code block containing exactly these keys (use "" or [] when unknown, never invent a value):

{
  "status": "READY or NOT_READY",
  "video_title": "",
  "channel_name": "",
  "video_format": "Single incident or Compilation",
  "person_suspect_involved": "",
  "date_of_incident": "",
  "exact_location": "",
  "law_enforcement_agency_involved": "",
  "police_department_or_sheriff_office": "",
  "summary": "",
  "nature_of_call_or_charges": "",
  "body_worn_camera_footage_likely_exists": "",
  "records_custodian_email": "",
  "police_department_records_email": "",
  "city_clerk_records_custodian_email": "",
  "sheriff_public_records_email": "",
  "sheriff_agency_head_email": "",
  "public_records_portal_url": "",
  "official_source_links": [],
  "incident_or_case_numbers": "",
  "confidence_level": "High, Medium or Low",
  "not_ready_reason": "",
  "notes": ""
}

Only put an email address or portal link in the JSON if you saw it on an official government page, and include that page in official_source_links.
`;

export function buildPrompt(videoId, { withJson = true, title = "", channel = "" } = {}) {
  let prompt = RESEARCH_PROMPT.replace("{youtube_url}", normalizeUrl(videoId));
  if (title || channel) {
    prompt += `\nKnown from YouTube: title "${title}"${channel ? `, channel "${channel}"` : ""}.\n`;
  }
  return withJson ? prompt + JSON_INSTRUCTION : prompt;
}

const KEY_ALIASES = {
  video_title: ["video_title", "title"],
  channel_name: ["channel_name", "channel"],
  video_format: ["video_format", "format", "compilation_or_single_incident"],
  person_suspect_involved: ["person_suspect_involved", "person_or_suspect", "name_of_person_suspect_involved", "people"],
  date_of_incident: ["date_of_incident", "incident_date"],
  exact_location: ["exact_location", "location", "exact_location_of_incident"],
  law_enforcement_agency_involved: ["law_enforcement_agency_involved", "agency"],
  police_department_or_sheriff_office: ["police_department_or_sheriff_office", "police_department_or_sheriffs_office"],
  summary: ["summary", "summary_of_what_happened", "incident_summary"],
  nature_of_call_or_charges: ["nature_of_call_or_charges", "nature_of_call", "charges"],
  body_worn_camera_footage_likely_exists: ["body_worn_camera_footage_likely_exists", "bodycam_likely_exists"],
  records_custodian_email: ["records_custodian_email"],
  police_department_records_email: ["police_department_records_email"],
  city_clerk_records_custodian_email: ["city_clerk_records_custodian_email", "city_clerk_email"],
  sheriff_public_records_email: ["sheriff_public_records_email"],
  sheriff_agency_head_email: ["sheriff_agency_head_email", "agency_head_email"],
  public_records_portal_url: ["public_records_portal_url", "portal_url"],
  official_source_links: ["official_source_links", "official_sources"],
  incident_or_case_numbers: ["incident_or_case_numbers", "court_case_incident_numbers", "case_numbers"],
  confidence_level: ["confidence_level", "confidence"],
  status: ["status"],
  not_ready_reason: ["not_ready_reason", "missing_details"],
  notes: ["notes"],
};

const EMAIL_KEYS = [
  "records_custodian_email",
  "police_department_records_email",
  "city_clerk_records_custodian_email",
  "sheriff_public_records_email",
  "sheriff_agency_head_email",
];

const EMAIL_RE = /[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/;

export function cleanEmail(value) {
  const match = String(value || "").match(EMAIL_RE);
  return match ? match[0].replace(/\.$/, "") : "";
}

export function cleanHttpUrl(value) {
  const match = String(value || "").match(/https?:\/\/[^\s)\]>"']+/i);
  if (!match) return "";
  try {
    return new URL(match[0]).href;
  } catch {
    return "";
  }
}

function asText(value) {
  if (value == null) return "";
  if (Array.isArray(value)) return value.filter(Boolean).map(asText).join("; ");
  if (typeof value === "object") return Object.values(value).filter(Boolean).map(asText).join("; ");
  return String(value).trim();
}

function isBlankish(text) {
  return /^(n\/?a|none|unknown|not (found|available|listed|applicable|identified)|null|-)?\.?$/i.test(text.trim());
}

// Accepts whatever keys the model used and returns the canonical research record.
export function normalizeResearch(raw) {
  const source = raw && typeof raw === "object" ? raw : {};
  const lowered = {};
  for (const [key, value] of Object.entries(source)) {
    lowered[key.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "")] = value;
  }
  const out = {};
  for (const [canonical, aliases] of Object.entries(KEY_ALIASES)) {
    let value = "";
    for (const alias of aliases) {
      if (lowered[alias] != null && asText(lowered[alias]) !== "") {
        value = lowered[alias];
        break;
      }
    }
    if (canonical === "official_source_links") {
      const list = Array.isArray(value) ? value : String(value || "").split(/[\s;,]+/);
      out[canonical] = [...new Set(list.map(cleanHttpUrl).filter(Boolean))];
    } else if (EMAIL_KEYS.includes(canonical)) {
      out[canonical] = cleanEmail(asText(value));
    } else if (canonical === "public_records_portal_url") {
      out[canonical] = cleanHttpUrl(asText(value));
    } else {
      const text = asText(value);
      out[canonical] = isBlankish(text) ? "" : text;
    }
  }
  return out;
}

// Finds the JSON object in a model answer: last fenced block first, then the
// last balanced {...} that parses.
export function extractJson(text) {
  const body = String(text || "");
  const fenced = [...body.matchAll(/```(?:json)?\s*([\s\S]*?)```/gi)].map((m) => m[1]);
  for (const candidate of fenced.reverse()) {
    try {
      const parsed = JSON.parse(candidate);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed;
    } catch {
      /* try the next candidate */
    }
  }
  for (let start = body.lastIndexOf("{"); start >= 0; start = body.lastIndexOf("{", start - 1)) {
    let depth = 0;
    let inString = false;
    let escaped = false;
    for (let i = start; i < body.length; i += 1) {
      const ch = body[i];
      if (inString) {
        if (escaped) escaped = false;
        else if (ch === "\\") escaped = true;
        else if (ch === '"') inString = false;
      } else if (ch === '"') inString = true;
      else if (ch === "{") depth += 1;
      else if (ch === "}") {
        depth -= 1;
        if (depth === 0) {
          try {
            const parsed = JSON.parse(body.slice(start, i + 1));
            if (parsed && typeof parsed === "object" && Object.keys(parsed).length > 2) return parsed;
          } catch {
            /* keep scanning outward */
          }
          break;
        }
      }
    }
    if (start === 0) break;
  }
  return null;
}

export function parseResearch(text) {
  const json = extractJson(text);
  return json ? normalizeResearch(json) : null;
}

// ---------------------------------------------------------------- classify + draft

export function choosePrimaryEmail(research) {
  for (const key of [
    "records_custodian_email",
    "police_department_records_email",
    "city_clerk_records_custodian_email",
    "sheriff_public_records_email",
  ]) {
    if (research[key]) return research[key];
  }
  return "";
}

export function chooseCcEmails(research, primary) {
  const cc = [];
  for (const key of ["police_department_records_email", "city_clerk_records_custodian_email", "sheriff_public_records_email"]) {
    const candidate = research[key];
    if (candidate && candidate !== primary && !cc.includes(candidate)) cc.push(candidate);
  }
  return cc;
}

// Returns [status, detail]. `verified` means the user checked the contact
// against the official source page.
export function classifyResearch(research, verified) {
  const reason = research.not_ready_reason || "";
  const explicit = (research.status || "").toUpperCase().replace(/\s+/g, "_");
  if (explicit === "NOT_READY" || /NOT[ _]READY/i.test(research.notes || "") || /NOT[ _]READY/i.test(reason)) {
    return [STATUS.NOT_READY, reason || research.notes || "Research could not identify the incident."];
  }
  const confidence = (research.confidence_level || "").toLowerCase();
  if (!/^(high|medium)/.test(confidence)) {
    return [STATUS.NOT_READY, "Confidence is not High or Medium."];
  }
  const email = choosePrimaryEmail(research);
  const portal = research.public_records_portal_url;
  if (!email && !portal) return [STATUS.NOT_READY, "No official email or portal was found."];
  if (!(research.official_source_links || []).length) {
    return [STATUS.NOT_READY, "Missing official source links for the contact."];
  }
  if (!verified) return [STATUS.REVIEW_NEEDED, "Check the contact against the official page, then confirm."];
  if (email) return [STATUS.EMAIL_READY, "Contact confirmed. Email is ready to send."];
  return [STATUS.PORTAL_REQUIRED, "Contact confirmed. Submit through the agency portal."];
}

export function buildEmailSubject(research) {
  const pieces = ["Public Records Request", research.date_of_incident || "Incident"];
  if (research.person_suspect_involved) pieces.push(research.person_suspect_involved);
  if (research.law_enforcement_agency_involved) pieces.push(research.law_enforcement_agency_involved);
  return pieces.join(" - ");
}

export function requesterBlock(requester = {}) {
  const r = (key) => String(requester[key] || "").trim();
  const address = [r("street_address"), r("city"), [r("state"), r("zip")].filter(Boolean).join(" "), r("country")]
    .filter(Boolean)
    .join(", ");
  return `Full legal name: ${r("full_legal_name")}
Requester type: ${r("requester_type")}
Email: ${r("default_email")}
Phone: ${r("phone")}
Address: ${address}`;
}

export function buildEmailBody(research, requester) {
  const cases = research.incident_or_case_numbers || "";
  const reportLine = `- Incident/arrest reports${cases ? ` related to ${cases}` : ""}`;
  return `Incident Details for Identification

Date of incident: ${research.date_of_incident || ""}
Location: ${research.exact_location || ""}
Agency: ${research.law_enforcement_agency_involved || ""}
Name of person/suspect involved: ${research.person_suspect_involved || ""}
Nature of call / incident: ${research.nature_of_call_or_charges || ""}
Summary: ${research.summary || ""}
Incident/case number(s), if applicable: ${cases}

Records Requested

I request public records related to the incident identified above, including:

- Body-worn camera footage
${reportLine}
- 911 calls, dispatch/CAD records, radio traffic, and related audio
- Dash-camera footage and other agency video of the incident
- Witness or suspect interviews and recorded statements
- Photographs, evidence logs, and other digital evidence
- Arrest, booking, probable-cause, and charging records

If any portion is exempt, please segregate and release all non-exempt material and provide an itemized legal basis for each withholding or redaction.

Fee Waiver / No Fee Authorization

I request a fee waiver because disclosure of these records is in the public interest and will contribute to public understanding of law-enforcement activity. Do not assess fees without prior written authorization.

Requester Information

${requesterBlock(requester)}
`;
}

export function buildFollowUp(caseRecord, requester = {}) {
  const sent = (caseRecord.submittedAt || "").slice(0, 10);
  const ref = caseRecord.reference ? ` (reference ${caseRecord.reference})` : "";
  const subject = /^re:/i.test(caseRecord.subject || "") ? caseRecord.subject : `Re: ${caseRecord.subject || "Public Records Request"}`;
  const body = `Hello,

I am following up on the public records request I submitted${sent ? ` on ${sent}` : ""}${ref}. I have not yet received a response.

Please let me know the current status of the request and when I can expect the records or a determination.

Thank you,
${requester.full_legal_name || ""}
${requester.default_email || ""}
`;
  return { subject, body };
}

export function mailtoUrl({ to = "", cc = "", subject = "", body = "" }) {
  const params = [];
  if (cc) params.push(`cc=${encodeURIComponent(cc)}`);
  params.push(`subject=${encodeURIComponent(subject)}`);
  params.push(`body=${encodeURIComponent(body.replace(/\r?\n/g, "\r\n"))}`);
  return `mailto:${encodeURIComponent(to).replace(/%40/g, "@").replace(/%2C/gi, ",")}?${params.join("&")}`;
}

// ---------------------------------------------------------------- cases

export function nowIso() {
  return new Date().toISOString().replace(/\.\d{3}Z$/, "Z");
}

export function newCase(videoId, at = nowIso()) {
  return {
    videoId,
    url: normalizeUrl(videoId),
    status: STATUS.RESEARCH_PENDING,
    detail: "Waiting for research.",
    createdAt: at,
    updatedAt: at,
    title: "",
    channel: "",
    agency: "",
    research: null,
    researchText: "",
    sources: [],
    verified: false,
    to: "",
    cc: "",
    subject: "",
    body: "",
    portalUrl: "",
    method: "",
    reference: "",
    submittedAt: "",
    notes: "",
    events: [],
  };
}

// Applies a research record to a case: fills the summary fields, contact and draft.
export function applyResearch(caseRecord, research, requester, { verified = false, text = "", sources = [] } = {}) {
  const c = caseRecord;
  c.research = research;
  if (text) c.researchText = text;
  if (sources.length) c.sources = sources;
  c.title = research.video_title || c.title;
  c.channel = research.channel_name || c.channel;
  c.agency = research.law_enforcement_agency_involved || research.police_department_or_sheriff_office || c.agency;
  c.verified = verified;
  c.to = choosePrimaryEmail(research);
  c.cc = chooseCcEmails(research, c.to).join(", ");
  c.portalUrl = research.public_records_portal_url || "";
  c.subject = buildEmailSubject(research);
  c.body = buildEmailBody(research, requester);
  [c.status, c.detail] = classifyResearch(research, verified);
  c.updatedAt = nowIso();
  return c;
}

// The user has checked (or typed in) the contact: move the case to a sendable state.
export function confirmContact(caseRecord) {
  const c = caseRecord;
  c.to = cleanEmail(c.to);
  c.portalUrl = cleanHttpUrl(c.portalUrl);
  if (!c.to && !c.portalUrl) return false;
  c.verified = true;
  c.status = c.to ? STATUS.EMAIL_READY : STATUS.PORTAL_REQUIRED;
  c.detail = c.to ? "Contact confirmed. Email is ready to send." : "Contact confirmed. Submit through the agency portal.";
  c.updatedAt = nowIso();
  return true;
}

export function addEvent(caseRecord, { type, summary, status = "", at = nowIso() }) {
  caseRecord.events = caseRecord.events || [];
  caseRecord.events.push({ at, type, summary, status });
  if (status) {
    caseRecord.status = status;
    caseRecord.detail = summary;
  }
  caseRecord.updatedAt = at;
  return caseRecord;
}

export function markSubmitted(caseRecord, method, { reference = "", at = nowIso() } = {}) {
  const c = caseRecord;
  c.method = method;
  c.submittedAt = at;
  if (reference) c.reference = reference;
  const status = method === "email" ? STATUS.EMAIL_SENT : STATUS.PORTAL_SUBMITTED;
  const where = method === "email" ? c.to : c.portalUrl;
  addEvent(c, {
    type: "submission",
    summary: `${method === "email" ? "Email sent to" : "Submitted through portal"} ${where}${reference ? ` (ref ${reference})` : ""}`.trim(),
    status,
    at,
  });
  return c;
}

export function lastActivity(caseRecord) {
  const events = caseRecord.events || [];
  return events.length ? events[events.length - 1].at : caseRecord.submittedAt || caseRecord.updatedAt;
}

export function daysSince(iso, now = Date.now()) {
  const then = Date.parse(iso);
  return Number.isFinite(then) ? Math.floor((now - then) / 86400000) : 0;
}

export function isFollowUpDue(caseRecord, days, now = Date.now()) {
  return WAITING_STATUSES.has(caseRecord.status) && daysSince(lastActivity(caseRecord), now) >= days;
}

export function searchCases(cases, query) {
  const terms = String(query || "").toLowerCase().split(/\s+/).filter(Boolean);
  if (!terms.length) return cases;
  return cases.filter((c) => {
    const r = c.research || {};
    const hay = [
      c.videoId, c.title, c.channel, c.agency, c.reference, c.to, c.notes, c.status,
      r.person_suspect_involved, r.exact_location, r.summary, r.nature_of_call_or_charges,
      r.incident_or_case_numbers, r.date_of_incident,
    ].join(" ").toLowerCase();
    return terms.every((term) => hay.includes(term));
  });
}

// ---------------------------------------------------------------- import / export

export function parseCsv(text) {
  const rows = [];
  let row = [];
  let field = "";
  let quoted = false;
  const src = String(text || "").replace(/^\uFEFF/, "");
  for (let i = 0; i < src.length; i += 1) {
    const ch = src[i];
    if (quoted) {
      if (ch === '"' && src[i + 1] === '"') {
        field += '"';
        i += 1;
      } else if (ch === '"') quoted = false;
      else field += ch;
    } else if (ch === '"') quoted = true;
    else if (ch === ",") {
      row.push(field);
      field = "";
    } else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && src[i + 1] === "\n") i += 1;
      row.push(field);
      field = "";
      if (row.some((cell) => cell !== "")) rows.push(row);
      row = [];
    } else field += ch;
  }
  row.push(field);
  if (row.some((cell) => cell !== "")) rows.push(row);
  if (!rows.length) return [];
  const [headers, ...data] = rows;
  return data.map((cells) => Object.fromEntries(headers.map((h, i) => [h.trim(), cells[i] ?? ""])));
}

// One row of the desktop tool's `workflow.py export` CSV -> a phone case.
export function caseFromCsvRow(row) {
  const videoId = extractVideoId(row.youtube_video_id || row.youtube_url || "");
  if (!videoId) return null;
  const c = newCase(videoId, row.first_seen_at || nowIso());
  const research = normalizeResearch({
    video_title: row.video_title,
    channel_name: row.channel_name,
    person_suspect_involved: [row.people, row.victim && `${row.victim} (victim)`].filter(Boolean).join("; "),
    date_of_incident: row.incident_date,
    exact_location: row.location,
    law_enforcement_agency_involved: row.agency,
    summary: row.incident_summary,
    nature_of_call_or_charges: row.charges,
    incident_or_case_numbers: row.case_numbers,
    confidence_level: row.confidence,
  });
  const hasResearch = Boolean(row.agency || row.incident_summary);
  c.research = hasResearch ? research : null;
  c.title = row.video_title || "";
  c.channel = row.channel_name || "";
  c.agency = row.agency || "";
  c.status = row.status === "PORTAL_PREPARED" ? STATUS.PORTAL_REQUIRED : row.status || STATUS.RESEARCH_PENDING;
  c.detail = row.notes || "";
  c.notes = row.notes || "";
  c.updatedAt = row.last_activity_at || c.createdAt;
  c.method = row.latest_submission_method || "";
  c.reference = row.latest_external_reference || "";
  c.submittedAt = row.latest_submitted_at || "";
  const destination = row.latest_destination || "";
  if (cleanHttpUrl(destination)) c.portalUrl = cleanHttpUrl(destination);
  else if (cleanEmail(destination)) c.to = cleanEmail(destination);
  c.verified = !["RESEARCH_PENDING", "RESEARCH_RETRY", "NOT_READY"].includes(c.status);
  return c;
}

// Merge imported cases into the current list. The newer record wins.
export function mergeCases(existing, incoming) {
  const byId = new Map(existing.map((c) => [c.videoId, c]));
  let added = 0;
  let updated = 0;
  for (const item of incoming) {
    if (!item || !ID_RE.test(item.videoId || "")) continue;
    const current = byId.get(item.videoId);
    if (!current) {
      byId.set(item.videoId, { ...newCase(item.videoId, item.createdAt), ...item });
      added += 1;
    } else if ((item.updatedAt || "") > (current.updatedAt || "")) {
      byId.set(item.videoId, { ...current, ...item });
      updated += 1;
    }
  }
  return { cases: [...byId.values()], added, updated };
}
