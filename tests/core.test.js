import test from "node:test";
import assert from "node:assert/strict";
import {
  STATUS, applyResearch, buildFollowUp, caseFromCsvRow, classifyResearch, confirmContact, extractAllVideoIds,
  extractVideoId, isFollowUpDue, mailtoUrl, markSubmitted, mergeCases, newCase, parseCsv, parseResearch, searchCases,
} from "../js/core.js";

const requester = { full_legal_name: "Pat Example", default_email: "pat@example.com", phone: "555", street_address: "1 Main St", city: "Town", state: "MI", zip: "49000", country: "United States", requester_type: "Individual" };

const answer = (extra = {}) => `Here is what I found about the incident {not json}.

\`\`\`json
${JSON.stringify({
  status: "READY", video_title: "Example", channel_name: "Chan", person_suspect_involved: "Jane Doe",
  date_of_incident: "2025-01-02", exact_location: "Springfield, IL", law_enforcement_agency_involved: "Springfield Police Department",
  summary: "Traffic stop.", nature_of_call_or_charges: "DUI", records_custodian_email: "Not found",
  police_department_records_email: "Email: records@springfield.gov.", public_records_portal_url: "",
  official_source_links: ["https://www.springfield.gov/records", "not a link"], incident_or_case_numbers: "25-100",
  confidence_level: "High", not_ready_reason: "", notes: "", ...extra,
})}
\`\`\``;

test("video ids from every link shape", () => {
  for (const link of [
    "https://www.youtube.com/watch?v=xKG4uQ3lz9E&t=10s", "https://youtu.be/xKG4uQ3lz9E?si=abc", "youtube.com/shorts/xKG4uQ3lz9E",
    "https://m.youtube.com/watch?v=xKG4uQ3lz9E", "https://www.youtube.com/live/xKG4uQ3lz9E", "xKG4uQ3lz9E",
  ]) assert.equal(extractVideoId(link), "xKG4uQ3lz9E", link);
  assert.equal(extractVideoId("https://example.com/watch?v=xKG4uQ3lz9E"), "");
  assert.equal(extractVideoId("hello"), "");
});

test("many links in shared text, de-duplicated", () => {
  const text = "Watch this https://youtu.be/xKG4uQ3lz9E\nhttps://www.youtube.com/watch?v=BWBmOHaGitc, https://youtu.be/xKG4uQ3lz9E and somewordhere";
  assert.deepEqual(extractAllVideoIds(text), ["xKG4uQ3lz9E", "BWBmOHaGitc"]);
  assert.deepEqual(extractAllVideoIds("no links at all"), []);
});

test("research answer is parsed and cleaned", () => {
  const r = parseResearch(answer());
  assert.equal(r.police_department_records_email, "records@springfield.gov");
  assert.equal(r.records_custodian_email, "");
  assert.deepEqual(r.official_source_links, ["https://www.springfield.gov/records"]);
  assert.equal(parseResearch("I could not find anything."), null);
  assert.equal(parseResearch(`prose {"status":"READY","video_title":"x","confidence_level":"High"} trailing`).video_title, "x");
});

test("classification follows the desktop rules, with a review step", () => {
  const r = parseResearch(answer());
  assert.equal(classifyResearch(r, false)[0], STATUS.REVIEW_NEEDED);
  assert.equal(classifyResearch(r, true)[0], STATUS.EMAIL_READY);
  assert.equal(classifyResearch(parseResearch(answer({ police_department_records_email: "", public_records_portal_url: "https://portal.gov/req" })), true)[0], STATUS.PORTAL_REQUIRED);
  assert.equal(classifyResearch(parseResearch(answer({ confidence_level: "Low" })), true)[0], STATUS.NOT_READY);
  assert.equal(classifyResearch(parseResearch(answer({ status: "NOT READY", not_ready_reason: "Compilation" })), true)[0], STATUS.NOT_READY);
  assert.equal(classifyResearch(parseResearch(answer({ official_source_links: [] })), true)[0], STATUS.NOT_READY);
  assert.equal(classifyResearch(parseResearch(answer({ police_department_records_email: "" })), true)[0], STATUS.NOT_READY);
});

test("full path: research, confirm, send, follow-up", () => {
  const c = applyResearch(newCase("xKG4uQ3lz9E"), parseResearch(answer()), requester);
  assert.equal(c.status, STATUS.REVIEW_NEEDED);
  assert.equal(c.to, "records@springfield.gov");
  assert.match(c.subject, /^Public Records Request - 2025-01-02 - Jane Doe - Springfield Police/);
  assert.match(c.body, /Body-worn camera footage/);
  assert.match(c.body, /related to 25-100/);
  assert.match(c.body, /Address: 1 Main St, Town, MI 49000, United States/);
  assert.ok(confirmContact(c));
  assert.equal(c.status, STATUS.EMAIL_READY);

  const url = mailtoUrl(c);
  assert.ok(url.startsWith("mailto:records@springfield.gov?subject=Public%20Records"));
  assert.ok(decodeURIComponent(url.split("body=")[1]).includes("Fee Waiver"));

  markSubmitted(c, "email", { at: "2025-02-01T00:00:00Z" });
  assert.equal(c.status, STATUS.EMAIL_SENT);
  assert.equal(c.events.length, 1);
  assert.equal(isFollowUpDue(c, 30, Date.parse("2025-02-20T00:00:00Z")), false);
  assert.equal(isFollowUpDue(c, 30, Date.parse("2025-03-10T00:00:00Z")), true);
  assert.match(buildFollowUp(c, requester).body, /submitted on 2025-02-01/);
});

test("contact typed by hand can make a not-ready case sendable", () => {
  const c = newCase("xKG4uQ3lz9E");
  assert.equal(confirmContact(c), false);
  c.portalUrl = "see https://portal.gov/x";
  assert.ok(confirmContact(c));
  assert.equal(c.status, STATUS.PORTAL_REQUIRED);
  assert.equal(c.portalUrl, "https://portal.gov/x");
});

test("desktop CSV export imports, and merge keeps the newer record", () => {
  const csv = `id,youtube_video_id,youtube_url,video_title,incident_summary,people,agency,status,confidence,first_seen_at,last_activity_at,notes,latest_submission_method,latest_destination,latest_external_reference,latest_submitted_at
4,xKG4uQ3lz9E,https://www.youtube.com/watch?v=xKG4uQ3lz9E,"Title, with comma","Line one
line ""two""",Summer,Albuquerque Police Department,PORTAL_SUBMITTED,Medium,2026-07-20T10:23:26+00:00,2026-07-20T10:39:06+00:00,note,portal,https://nextrequest.cabq.gov/requests/26-12291,26-12291,2026-07-20T10:29:20+00:00
5,BWBmOHaGitc,,,,,,RESEARCH_PENDING,,2026-07-21T00:00:00+00:00,2026-07-21T00:00:00+00:00,,,,,\r\n`;
  const cases = parseCsv(csv).map(caseFromCsvRow);
  assert.equal(cases.length, 2);
  assert.equal(cases[0].title, "Title, with comma");
  assert.equal(cases[0].research.summary, 'Line one\nline "two"');
  assert.equal(cases[0].reference, "26-12291");
  assert.equal(cases[0].portalUrl, "https://nextrequest.cabq.gov/requests/26-12291");
  assert.equal(cases[1].research, null);

  const mine = newCase("xKG4uQ3lz9E", "2027-01-01T00:00:00Z");
  mine.title = "Newer on phone";
  const merged = mergeCases([mine], cases);
  assert.equal(merged.added, 1);
  assert.equal(merged.updated, 0);
  assert.equal(merged.cases.find((c) => c.videoId === "xKG4uQ3lz9E").title, "Newer on phone");
  assert.equal(searchCases(merged.cases, "newer phone").length, 1);
});
