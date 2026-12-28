from __future__ import annotations

import argparse
import inspect
import json
import queue
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable, Protocol

from .constants import (
    DATA_DIR,
    DUPLICATE_HEADERS,
    MASTER_REPORT,
    NOT_READY_HEADERS,
    PORTAL_QUEUE_HEADERS,
    PROCESSED_LOG_HEADERS,
    REQUEST_DRAFTS_DIR,
    RESEARCH_PROMPTS_DIR,
    SENT_REQUEST_HEADERS,
    STATUS_DUPLICATE,
    STATUS_EMAIL_READY,
    STATUS_EMAIL_SENT,
    STATUS_NOT_READY,
    STATUS_AWAITING_RESPONSE,
    STATUS_RESEARCH_PENDING,
    STATUS_RESEARCH_RETRY,
    STATUS_PORTAL_PREPARED,
    STATUS_PORTAL_REQUIRED,
    VIDEO_MEMORY_HEADERS,
    BATCH_QUEUE_HEADERS,
    PENDING_ACTION_HEADERS,
)
from .draft import (
    build_email_body,
    build_email_subject,
    choose_cc_emails,
    choose_primary_email,
    clean_filename,
    value,
    write_email_draft,
)
from .storage import append_csv, ensure_workspace, find_memory, load_requester, update_memory, utc_now
from .youtube import extract_video_id, normalize_youtube_url
from .registry import (
    backup_database,
    due_followups,
    export_csv,
    list_cases,
    record_event,
    record_submission,
    search_cases,
    summary_report,
    sync_legacy_data,
)


GEMINI_PROMPT_TEMPLATE = """Research this YouTube police/bodycam video and identify the exact real-world incident.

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
"""


def command_init(_: argparse.Namespace) -> int:
    ensure_workspace()
    counts = sync_legacy_data()
    print(f"Workspace initialized. Registry synchronized: {counts}")
    return 0


def sync_registry_quietly() -> None:
    try:
        sync_legacy_data()
    except Exception as exc:  # CSV workflow remains usable if registry repair is needed.
        print(f"WARNING: Registry synchronization failed: {exc}", file=sys.stderr)


def command_process_link(args: argparse.Namespace) -> int:
    ensure_workspace()
    video_id = extract_video_id(args.youtube_link)
    normalized_url = normalize_youtube_url(args.youtube_link)
    now = utc_now()
    existing = find_memory(video_id)

    if existing and not args.force:
        append_csv(
            DATA_DIR / "duplicate_video_log.csv",
            {
                "timestamp": now,
                "youtube_video_id": video_id,
                "submitted_url": args.youtube_link,
                "canonical_url": normalized_url,
                "existing_request_id": existing.get("request_id", ""),
                "notes": "Duplicate detected by YouTube video ID.",
            },
            DUPLICATE_HEADERS,
        )
        append_csv(
            DATA_DIR / "processed_video_log.csv",
            {
                "timestamp": now,
                "youtube_video_id": video_id,
                "normalized_youtube_url": normalized_url,
                "status": STATUS_DUPLICATE,
                "action": "skipped",
                "detail": "Duplicate detected by YouTube video ID.",
            },
            PROCESSED_LOG_HEADERS,
        )
        print(f"DUPLICATE {video_id}: already tracked as {existing.get('latest_status', '')}")
        if not getattr(args, "defer_sync", False):
            sync_registry_quietly()
        return 0

    prompt_path = RESEARCH_PROMPTS_DIR / f"gemini_prompt_{video_id}.txt"
    prompt_path.write_text(GEMINI_PROMPT_TEMPLATE.format(youtube_url=normalized_url), encoding="utf-8")

    if not args.research_json:
        request_id = f"{video_id}-{now.replace(':', '').replace('-', '')}"
        update_memory(
            {
                "youtube_video_id": video_id,
                "normalized_youtube_url": normalized_url,
                "first_seen_at": now,
                "latest_status": STATUS_RESEARCH_PENDING,
                "request_id": request_id,
                "notes": f"Gemini prompt prepared at {prompt_path}. Awaiting research and official-contact verification.",
            }
        )
        append_csv(
            DATA_DIR / "not_ready_queue.csv",
            {
                "timestamp": now,
                "youtube_video_id": video_id,
                "normalized_youtube_url": normalized_url,
                "reason": "Awaiting Gemini research",
                "notes": f"Prompt written to {prompt_path}.",
            },
            NOT_READY_HEADERS,
        )
        append_csv(
            DATA_DIR / "processed_video_log.csv",
            {
                "timestamp": now,
                "youtube_video_id": video_id,
                "normalized_youtube_url": normalized_url,
                "status": STATUS_RESEARCH_PENDING,
                "action": "research_prompt_prepared",
                "detail": str(prompt_path),
            },
            PROCESSED_LOG_HEADERS,
        )
        append_master_report(video_id, STATUS_RESEARCH_PENDING, f"Research prompt prepared: {prompt_path}")
        print(f"RESEARCH_PENDING {video_id}: Gemini prompt prepared at {prompt_path}")
        if not getattr(args, "defer_sync", False):
            sync_registry_quietly()
        return 0

    research = json.loads(Path(args.research_json).read_text(encoding="utf-8"))
    request_id = f"{video_id}-{now.replace(':', '').replace('-', '')}"
    status, detail = classify_research(research, args.contacts_verified)

    common_memory = {
        "youtube_video_id": video_id,
        "normalized_youtube_url": normalized_url,
        "first_seen_at": existing.get("first_seen_at", now) if existing else now,
        "latest_status": status,
        "video_title": value(research, "video_title"),
        "channel_name": value(research, "channel_name"),
        "incident_date": value(research, "date_of_incident", "incident_date"),
        "agency": value(research, "law_enforcement_agency_involved", "agency"),
        "request_id": request_id,
        "notes": detail,
    }
    update_memory(common_memory)

    if status == STATUS_EMAIL_READY:
        requester = load_requester()
        to_email = choose_primary_email(research)
        cc_emails = choose_cc_emails(research, to_email)
        subject = build_email_subject(research)
        body = build_email_body(research, requester)
        draft_name = clean_filename(f"{request_id}_{value(research, 'law_enforcement_agency_involved', 'agency')}.txt")
        draft_path = REQUEST_DRAFTS_DIR / draft_name
        write_email_draft(draft_path, subject, to_email, cc_emails, body)
        append_csv(
            DATA_DIR / "sent_public_records_requests.csv",
            {
                "request_id": request_id,
                "youtube_video_id": video_id,
                "sending_email": str(requester.get("default_sending_email", "")),
                "to_email": to_email,
                "cc_emails": ", ".join(cc_emails),
                "subject": subject,
                "draft_path": str(draft_path),
                "sent_at": "",
                "status": STATUS_EMAIL_READY,
                "notes": "Draft prepared only. Email has not been sent.",
            },
            SENT_REQUEST_HEADERS,
        )
        action = "email_draft_prepared"
        detail = f"Draft prepared at {draft_path}. Email not sent."
    elif status == STATUS_PORTAL_REQUIRED:
        portal_url = value(research, "public_records_portal_url", "portal_url")
        append_csv(
            DATA_DIR / "portal_required_queue.csv",
            {
                "request_id": request_id,
                "youtube_video_id": video_id,
                "agency": value(research, "law_enforcement_agency_involved", "agency"),
                "portal_url": portal_url,
                "prepared_at": now,
                "status": STATUS_PORTAL_PREPARED,
                "required_stop_reason": "Portal is preapproved. Attempt anonymous submission, then sign in or create an account when required. Stop only for CAPTCHA, OTP, payment, ID verification, or legal attestation.",
                "notes": detail,
            },
            PORTAL_QUEUE_HEADERS,
        )
        action = "portal_queue_prepared"
    else:
        append_csv(
            DATA_DIR / "not_ready_queue.csv",
            {
                "timestamp": now,
                "youtube_video_id": video_id,
                "normalized_youtube_url": normalized_url,
                "reason": detail,
                "notes": value(research, "notes", "missing_details", "if_details_are_unclear_explain_exactly_what_is_missing"),
            },
            NOT_READY_HEADERS,
        )
        action = "marked_not_ready"

    append_csv(
        DATA_DIR / "processed_video_log.csv",
        {
            "timestamp": now,
            "youtube_video_id": video_id,
            "normalized_youtube_url": normalized_url,
            "status": status,
            "action": action,
            "detail": detail,
        },
        PROCESSED_LOG_HEADERS,
    )
    append_master_report(video_id, status, detail)
    print(f"{status} {video_id}: {detail}")
    if not getattr(args, "defer_sync", False):
        sync_registry_quietly()
    return 0


def command_process_batch(args: argparse.Namespace) -> int:
    ensure_workspace()
    links = list(args.links)
    if args.file:
        links.extend(
            line.strip()
            for line in Path(args.file).read_text(encoding="utf-8-sig").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        )
    if not links:
        raise ValueError("Provide at least one YouTube link or --file.")

    batch_id = f"BATCH-{utc_now().replace(':', '').replace('-', '')}-{uuid.uuid4().hex[:6]}"
    seen: set[str] = set()
    queued: list[tuple[int, str, str, str]] = []
    intake_results: list[BatchItemResult] = []
    completed_statuses = {
        STATUS_EMAIL_SENT,
        "PORTAL_SUBMITTED",
        STATUS_AWAITING_RESPONSE,
        "RECORDS_RECEIVED",
        "CLOSED",
        "DENIED",
    }
    for position, submitted_url in enumerate(links, start=1):
        try:
            video_id = extract_video_id(submitted_url)
            canonical = normalize_youtube_url(submitted_url)
            existing = find_memory(video_id)
            duplicate = video_id in seen or bool(
                existing and existing.get("latest_status", "") in completed_statuses
            )
            status = "DUPLICATE" if duplicate else "QUEUED"
            notes = "Duplicate ignored." if duplicate else "Queued for pipelined processing."
            if not duplicate:
                seen.add(video_id)
                queued.append((position, submitted_url, video_id, canonical))
            else:
                intake_results.append(BatchItemResult(
                    position, submitted_url, video_id, canonical, STATUS_DUPLICATE, 0
                ))
        except ValueError as exc:
            video_id, canonical, status, notes = "", "", "INVALID", str(exc)
            intake_results.append(BatchItemResult(
                position, submitted_url, "", "", "FAILED", 1, "INVALID_LINK", str(exc)
            ))
        append_csv(
            DATA_DIR / "batch_link_queue.csv",
            {
                "batch_id": batch_id,
                "position": str(position),
                "submitted_at": utc_now(),
                "youtube_video_id": video_id,
                "submitted_url": submitted_url,
                "canonical_url": canonical,
                "status": status,
                "notes": notes,
            },
            BATCH_QUEUE_HEADERS,
        )

    retryable_statuses = {
        STATUS_NOT_READY,
        STATUS_RESEARCH_PENDING,
        STATUS_RESEARCH_RETRY,
        "FAILED",
        "GEMINI_ERROR",
        "PAGE_LOADING_ERROR",
        "FORM_SUBMISSION_ERROR",
    }

    def prepare_link(item: tuple[int, str, str, str], progress: PipelineProgress) -> str:
        position, submitted_url, video_id, canonical = item
        progress.update("intake", "checking prior case status")
        existing = find_memory(video_id)
        force = bool(existing and existing.get("latest_status", "") in retryable_statuses)
        print(f"[{position}/{len(links)}] Processing {canonical}")
        progress.update("prompt_preparation", canonical)
        command_process_link(
            argparse.Namespace(
                youtube_link=submitted_url,
                research_json=None,
                contacts_verified=False,
                force=force,
                defer_sync=True,
            )
        )
        return STATUS_RESEARCH_PENDING

    report_path = DATA_DIR / f"{batch_id}_report.json"
    watchdog_path = DATA_DIR / f"{batch_id}_watchdog.jsonl"
    requester_config = load_requester()
    processed_results = run_isolated_batch(
        queued,
        prepare_link,
        attempts=max(3, int(getattr(args, "retries", 3))),
        checkpoint_path=report_path,
        watchdog_seconds=float(requester_config.get("no_submission_watchdog_seconds", 120)),
        watchdog_path=watchdog_path,
    )
    results = sorted([*intake_results, *processed_results], key=lambda result: result.position)
    _write_batch_checkpoint(report_path, results)
    sync_registry_quietly()
    counts = batch_result_counts(results, total_received=len(links))
    print(
        f"{batch_id}: received {len(links)}, accepted {len(queued)}, "
        f"failed {counts['failed_links']}, ignored/invalid {len(links) - len(queued)}. "
        f"Checkpoint: {report_path}"
    )
    return 1 if counts["failed_links"] else 0


@dataclass
class BatchItemResult:
    position: int
    submitted_url: str
    video_id: str
    canonical_url: str
    status: str
    attempts: int
    error_type: str = ""
    error: str = ""


@dataclass
class PipelineProgress:
    step: str = "starting"
    detail: str = ""
    updated_at: str = ""
    cancelled: bool = False

    def update(self, step: str, detail: str = "") -> None:
        self.step = step
        self.detail = detail
        self.updated_at = utc_now()


class RecoveryCallback(Protocol):
    def __call__(
        self,
        item: tuple[int, str, str, str],
        progress: PipelineProgress,
    ) -> None: ...


class WorkflowStallError(TimeoutError):
    pass


def classify_batch_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}".lower()
    if "captcha" in text or "recaptcha" in text:
        return "CAPTCHA"
    if isinstance(exc, ValueError) and ("youtube" in text or "video id" in text or "url" in text):
        return "INVALID_LINK"
    if isinstance(exc, WorkflowStallError) or "workflow stall" in text:
        return "WORKFLOW_STALL"
    if "gemini" in text:
        return "GEMINI_ERROR"
    if any(token in text for token in ("timeout", "timed out", "page load", "navigation", "browser")):
        return "PAGE_LOADING_ERROR"
    if any(token in text for token in ("submit", "submission", "form")):
        return "FORM_SUBMISSION_ERROR"
    return "UNEXPECTED_ERROR"


def _append_watchdog_event(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(payload, ensure_ascii=False) + "\n")


def _call_processor_with_timeout(
    processor: Callable[..., str],
    item: tuple[int, str, str, str],
    progress: PipelineProgress,
    timeout_seconds: float,
) -> str:
    outcome: queue.Queue[tuple[bool, object]] = queue.Queue(maxsize=1)

    def target() -> None:
        try:
            parameters = inspect.signature(processor).parameters
            if len(parameters) >= 2:
                value = processor(item, progress)
            else:
                value = processor(item)
            outcome.put((True, value))
        except BaseException as exc:
            outcome.put((False, exc))

    worker = threading.Thread(target=target, daemon=True, name=f"bodycam-{item[2]}")
    worker.start()
    try:
        ok, value = outcome.get(timeout=timeout_seconds)
    except queue.Empty as exc:
        progress.cancelled = True
        raise WorkflowStallError(
            f"Workflow stall after {timeout_seconds:.1f}s at step "
            f"'{progress.step}': {progress.detail or 'no additional state'}"
        ) from exc
    if ok:
        return str(value)
    assert isinstance(value, BaseException)
    raise value


def _write_batch_checkpoint(path: Path, results: list[BatchItemResult]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    payload = {
        "updated_at": utc_now(),
        "results": [asdict(result) for result in results],
        "counts": batch_result_counts(results, total_received=len(results)),
    }
    temporary.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    temporary.replace(path)


def run_isolated_batch(
    items: list[tuple[int, str, str, str]],
    processor: Callable[[tuple[int, str, str, str]], str],
    *,
    attempts: int = 3,
    checkpoint_path: Path | None = None,
    retry_delay: float = 0.0,
    watchdog_seconds: float = 120.0,
    watchdog_path: Path | None = None,
    recovery: RecoveryCallback | None = None,
) -> list[BatchItemResult]:
    """Process independently; a stalled item can never block later links."""
    results: list[BatchItemResult] = []
    last_success = time.monotonic()
    submitted = {STATUS_EMAIL_SENT, "PORTAL_SUBMITTED", STATUS_AWAITING_RESPONSE}
    for item in items:
        position, submitted_url, video_id, canonical = item
        result: BatchItemResult | None = None
        for attempt in range(1, max(3, attempts) + 1):
            progress = PipelineProgress(updated_at=utc_now())
            try:
                remaining = max(0.01, watchdog_seconds - (time.monotonic() - last_success))
                status = _call_processor_with_timeout(processor, item, progress, remaining)
                result = BatchItemResult(
                    position, submitted_url, video_id, canonical, status, attempt
                )
                if status in submitted:
                    last_success = time.monotonic()
                break
            except Exception as exc:  # Per-link boundary: never abort the batch.
                error_type = classify_batch_error(exc)
                if error_type == "WORKFLOW_STALL":
                    event = {
                        "timestamp": utc_now(),
                        "video_id": video_id,
                        "submitted_url": submitted_url,
                        "attempt": attempt,
                        "step": progress.step,
                        "detail": progress.detail,
                        "error_type": error_type,
                        "error": str(exc),
                        "recovery": "abandon stalled lane and continue",
                    }
                    if recovery:
                        try:
                            recovery(item, progress)
                            event["recovery"] = "recovery callback completed; continued batch"
                        except Exception as recovery_exc:
                            event["recovery"] = f"recovery failed: {recovery_exc}; continued batch"
                    if watchdog_path:
                        _append_watchdog_event(watchdog_path, event)
                    result = BatchItemResult(
                        position, submitted_url, video_id, canonical,
                        "FAILED", attempt, error_type, str(exc),
                    )
                    # Reset the watchdog window after recovery so the next item gets
                    # a full opportunity instead of failing immediately.
                    last_success = time.monotonic()
                    break
                if error_type == "CAPTCHA":
                    result = BatchItemResult(
                        position, submitted_url, video_id, canonical,
                        "PENDING_USER_ACTION", attempt, error_type, str(exc),
                    )
                    break
                if attempt >= max(3, attempts):
                    result = BatchItemResult(
                        position, submitted_url, video_id, canonical,
                        "FAILED", attempt, error_type, str(exc),
                    )
                    break
                if retry_delay:
                    time.sleep(retry_delay)
        assert result is not None
        results.append(result)
        if checkpoint_path:
            _write_batch_checkpoint(checkpoint_path, results)
    return results


def batch_result_counts(results: list[BatchItemResult], *, total_received: int) -> dict[str, int]:
    submitted = {STATUS_EMAIL_SENT, "PORTAL_SUBMITTED", STATUS_AWAITING_RESPONSE}
    return {
        "total_links_received": total_received,
        "successfully_submitted_requests": sum(r.status in submitted for r in results),
        "captcha_links": sum(r.error_type == "CAPTCHA" for r in results),
        "failed_links": sum(r.status == "FAILED" for r in results),
        "duplicate_links": sum(r.status == STATUS_DUPLICATE for r in results),
        "pending_links": sum(r.status in {STATUS_RESEARCH_PENDING, STATUS_RESEARCH_RETRY, STATUS_EMAIL_READY, STATUS_PORTAL_REQUIRED, STATUS_PORTAL_PREPARED} for r in results),
    }


def command_queue_action(args: argparse.Namespace) -> int:
    append_csv(
        DATA_DIR / "pending_actions_queue.csv",
        {
            "timestamp": utc_now(),
            "youtube_video_id": args.video_id,
            "request_id": args.request_id,
            "agency": args.agency,
            "action_type": args.type,
            "url": args.url,
            "status": "PENDING_USER_ACTION",
            "notes": args.notes,
        },
        PENDING_ACTION_HEADERS,
    )
    print(f"Queued {args.type} for later user action; batch may continue.")
    return 0


def format_case(case: dict[str, object]) -> str:
    submissions = case.get("submissions", [])
    latest = submissions[0] if isinstance(submissions, list) and submissions else {}
    reference = latest.get("external_reference", "") if isinstance(latest, dict) else ""
    method = latest.get("method", "") if isinstance(latest, dict) else ""
    lines = [
        f"{case.get('case_key', '')} | {case.get('status', '')}",
        f"Video: {case.get('video_title', '')}",
        f"YouTube: {case.get('youtube_url', '')}",
        f"People: {case.get('people', '')} {case.get('victim', '')}".rstrip(),
        f"Agency: {case.get('agency', '')}",
        f"Incident: {case.get('incident_date', '')} {case.get('location', '')}".rstrip(),
        f"Submission: {method} {reference}".rstrip(),
        f"Last activity: {case.get('last_activity_at', '')}",
    ]
    return "\n".join(lines)


def command_migrate(_: argparse.Namespace) -> int:
    ensure_workspace()
    print(json.dumps(sync_legacy_data(), indent=2))
    return 0


def command_lookup(args: argparse.Namespace) -> int:
    matches = search_cases(args.query, limit=args.limit)
    if not matches:
        print("No matching cases.")
        return 1
    print("\n\n".join(format_case(case) for case in matches))
    return 0


def command_list_cases(args: argparse.Namespace) -> int:
    cases = list_cases(status=args.status, agency=args.agency, limit=args.limit)
    for case in cases:
        print(
            f"{case['case_key']}\t{case['status']}\t{case['youtube_video_id']}\t"
            f"{case['video_title']}\t{case['agency']}"
        )
    return 0


def command_record_event(args: argparse.Namespace) -> int:
    case = record_event(
        args.identifier,
        args.type,
        args.summary,
        status=args.status,
        external_reference=args.reference,
        follow_up_at=args.follow_up,
    )
    print(format_case(case))
    return 0


def command_record_submission(args: argparse.Namespace) -> int:
    case = record_submission(
        args.identifier,
        args.method,
        args.destination,
        status=args.status,
        external_reference=args.reference,
        subject=args.subject,
        draft_path=args.draft,
        submitted_at=args.submitted_at,
        notes=args.notes,
    )
    print(format_case(case))
    return 0


def command_followups(args: argparse.Namespace) -> int:
    cases = due_followups(days=args.days)
    if not cases:
        print("No follow-ups are currently due.")
        return 0
    for case in cases:
        print(
            f"{case['case_key']}\t{case['status']}\t{case['last_activity_at']}\t"
            f"{case['video_title']}\t{case['agency']}"
        )
    return 0


def command_report(_: argparse.Namespace) -> int:
    print(json.dumps(summary_report(), indent=2))
    return 0


def command_export(args: argparse.Namespace) -> int:
    destination = Path(args.output) if args.output else None
    print(export_csv(destination))
    return 0


def command_backup(_: argparse.Namespace) -> int:
    print(backup_database())
    return 0


def command_dashboard(args: argparse.Namespace) -> int:
    from .dashboard import serve

    serve(args.host, args.port)
    return 0


def classify_research(research: dict[str, object], contacts_verified: bool) -> tuple[str, str]:
    explicit_status = value(research, "status").upper()
    if explicit_status == STATUS_NOT_READY or "NOT READY" in value(research, "notes", "not_ready_reason").upper():
        return STATUS_NOT_READY, value(research, "notes", "not_ready_reason") or "Gemini marked the incident NOT READY."

    confidence = value(research, "confidence_level", "confidence").lower()
    if confidence not in {"high", "medium"}:
        return STATUS_NOT_READY, "Confidence is not High or Medium."

    if not contacts_verified:
        return STATUS_NOT_READY, "Official contact details have not been independently verified."

    source_links = value(research, "official_source_links", "official_sources")
    if not source_links:
        return STATUS_NOT_READY, "Missing official source links."

    primary_email = choose_primary_email(research)
    portal_url = value(research, "public_records_portal_url", "portal_url")

    if primary_email:
        return STATUS_EMAIL_READY, "Official email contact verified; email draft prepared."
    if portal_url:
        return STATUS_PORTAL_REQUIRED, "Official portal found; portal request prepared for approval-gated submission."
    return STATUS_NOT_READY, "No verified email or portal contact method found."


def append_master_report(video_id: str, status: str, detail: str) -> None:
    MASTER_REPORT.parent.mkdir(parents=True, exist_ok=True)
    with MASTER_REPORT.open("a", encoding="utf-8") as handle:
        handle.write(f"\n## {video_id}\n\n- Status: {status}\n- Detail: {detail}\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Public-records/bodycam request workflow.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    init_parser = subparsers.add_parser("init", help="Create required folders and CSV headers.")
    init_parser.set_defaults(func=command_init)

    process_parser = subparsers.add_parser("process-link", help="Process one YouTube link.")
    process_parser.add_argument("youtube_link")
    process_parser.add_argument("--research-json", help="Structured Gemini research and verified contact data.")
    process_parser.add_argument("--contacts-verified", action="store_true", help="Confirm contacts were checked against official pages.")
    process_parser.add_argument("--force", action="store_true", help="Reprocess an existing video ID.")
    process_parser.set_defaults(func=command_process_link)

    batch_parser = subparsers.add_parser(
        "process-batch", help="Deduplicate and queue multiple YouTube links for pipelined processing."
    )
    batch_parser.add_argument("links", nargs="*")
    batch_parser.add_argument("--file", help="Text file containing one YouTube link per line.")
    batch_parser.add_argument("--retries", type=int, default=3, help="Attempts per link; minimum is three.")
    batch_parser.set_defaults(func=command_process_batch)

    action_parser = subparsers.add_parser(
        "queue-action", help="Set aside a CAPTCHA or other blocked portal action."
    )
    action_parser.add_argument("type")
    action_parser.add_argument("--video-id", default="")
    action_parser.add_argument("--request-id", default="")
    action_parser.add_argument("--agency", default="")
    action_parser.add_argument("--url", default="")
    action_parser.add_argument("--notes", default="")
    action_parser.set_defaults(func=command_queue_action)

    migrate_parser = subparsers.add_parser("migrate", help="Import legacy CSV and artifact data.")
    migrate_parser.set_defaults(func=command_migrate)

    lookup_parser = subparsers.add_parser("lookup", help="Find cases using natural language or an ID.")
    lookup_parser.add_argument("query")
    lookup_parser.add_argument("--limit", type=int, default=10)
    lookup_parser.set_defaults(func=command_lookup)

    list_parser = subparsers.add_parser("list-cases", help="List recent cases.")
    list_parser.add_argument("--status", default="")
    list_parser.add_argument("--agency", default="")
    list_parser.add_argument("--limit", type=int, default=100)
    list_parser.set_defaults(func=command_list_cases)

    event_parser = subparsers.add_parser("record-event", help="Append an activity or status change.")
    event_parser.add_argument("identifier")
    event_parser.add_argument("type")
    event_parser.add_argument("summary")
    event_parser.add_argument("--status", default="")
    event_parser.add_argument("--reference", default="")
    event_parser.add_argument("--follow-up", default="")
    event_parser.set_defaults(func=command_record_event)

    submission_parser = subparsers.add_parser(
        "record-submission", help="Record an email or portal submission."
    )
    submission_parser.add_argument("identifier")
    submission_parser.add_argument("method", choices=["email", "portal"])
    submission_parser.add_argument("destination")
    submission_parser.add_argument("--status", required=True)
    submission_parser.add_argument("--reference", default="")
    submission_parser.add_argument("--subject", default="")
    submission_parser.add_argument("--draft", default="")
    submission_parser.add_argument("--submitted-at", default="")
    submission_parser.add_argument("--notes", default="")
    submission_parser.set_defaults(func=command_record_submission)

    followups_parser = subparsers.add_parser("followups", help="List overdue follow-ups.")
    followups_parser.add_argument("--days", type=int, default=30)
    followups_parser.set_defaults(func=command_followups)

    report_parser = subparsers.add_parser("report", help="Show registry statistics.")
    report_parser.set_defaults(func=command_report)

    export_parser = subparsers.add_parser("export", help="Export the registry to CSV.")
    export_parser.add_argument("--output")
    export_parser.set_defaults(func=command_export)

    backup_parser = subparsers.add_parser("backup", help="Create a timestamped SQLite backup.")
    backup_parser.set_defaults(func=command_backup)

    dashboard_parser = subparsers.add_parser("dashboard", help="Run the local search dashboard.")
    dashboard_parser.add_argument("--host", default="127.0.0.1")
    dashboard_parser.add_argument("--port", type=int, default=8765)
    dashboard_parser.set_defaults(func=command_dashboard)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
