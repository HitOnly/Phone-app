# Bodycam public-records requester

This repository is run by chatting with Claude Code (often from a phone). When the
user sends one or more YouTube links, or says "request this video", run the workflow
below for each link, one case at a time, and report back in plain language.

## Tools

- Registry and bookkeeping: `cd workflow && python workflow.py <command>`
  (`init`, `process-link`, `process-batch`, `lookup`, `list-cases`, `record-submission`,
  `record-event`, `followups`, `report`). See `workflow/src/bodycam_workflow/cli.py`.
- Research: WebSearch and the web-fetch agent. Email: the Gmail connector tools.
- Requester identity: `workflow/config/requester.json`. It is never committed. If it
  is missing, ask the user for the details once and write the file.

## For each link

1. `python workflow.py process-link "<link>"`. If it prints DUPLICATE, tell the user
   the existing status and stop.
2. Research the incident: video title and channel, person involved, incident date,
   exact location, agency, charges, case numbers. Do not guess and do not rely on the
   title alone. If the incident cannot be identified with High or Medium confidence,
   record it as NOT_READY with the reason.
3. Find the agency's records contact (email or portal) on an official government
   page and open that page to verify it. Never use a contact that only appears on a
   third-party site.
4. Save the research as JSON (field names as in `workflow/src/bodycam_workflow/draft.py`
   and `classify_research` in `cli.py`) and run `process-link "<link>" --research-json <file> --contacts-verified --force`.
5. EMAIL_READY: show the user the recipient, subject and body, and send with the Gmail
   connector only after they say yes (a standing "send without asking" from the user
   in the current conversation also counts). Then `record-submission <id> email <to> --status EMAIL_SENT`.
6. PORTAL_REQUIRED: give the user the portal link and the request text to paste, and
   record the reference number they report with `record-submission ... portal`.
7. Never authorize fees, solve CAPTCHAs, or make legal certifications or sworn
   statements. Queue those for the user with `queue-action`.

Owner's preference: from the phone, send requests by email only. Agencies that need a
portal or web form are not submitted from here: mark them PORTAL_REQUIRED and keep the
link and request text for the user to submit later from their PC.

## Replies

When asked to check for replies, search Gmail for agency responses, match each to a
case with `lookup`, record it with `record-event`, and summarise what needs the user.

## Saving

The container is temporary. After every case, commit and push `workflow/data`,
`workflow/request_drafts` and the other workflow folders, or the registry is lost.
Case data may only be pushed while the repository is private.
