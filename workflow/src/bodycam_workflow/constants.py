from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"
REQUEST_DRAFTS_DIR = ROOT / "request_drafts"
RESEARCH_PROMPTS_DIR = ROOT / "research_prompts"
MAIL_REPORTS_DIR = ROOT / "mail_response_reports"
DOWNLOADED_RECORDS_DIR = ROOT / "downloaded_records"
MASTER_REPORT = ROOT / "master_report.md"

STATUS_EMAIL_READY = "EMAIL_READY"
STATUS_EMAIL_SENT = "EMAIL_SENT"
STATUS_PORTAL_REQUIRED = "PORTAL_REQUIRED"
STATUS_PORTAL_PREPARED = "PORTAL_PREPARED"
STATUS_NOT_READY = "NOT_READY"
STATUS_RESEARCH_PENDING = "RESEARCH_PENDING"
STATUS_RESEARCH_RETRY = "RESEARCH_RETRY"
STATUS_DUPLICATE = "DUPLICATE"
STATUS_AWAITING_RESPONSE = "AWAITING_RESPONSE"

VALID_STATUSES = {
    STATUS_EMAIL_READY,
    STATUS_EMAIL_SENT,
    STATUS_PORTAL_REQUIRED,
    STATUS_PORTAL_PREPARED,
    STATUS_NOT_READY,
    STATUS_RESEARCH_PENDING,
    STATUS_RESEARCH_RETRY,
    STATUS_DUPLICATE,
    "PORTAL_SUBMITTED",
    "BOUNCE_INVALID_EMAIL",
    STATUS_AWAITING_RESPONSE,
    "AWAITING_PORTAL_ACTION",
    "FEE_REQUIRED",
    "CLARIFICATION_REQUIRED",
    "LEGAL_CERTIFICATION_REQUIRED",
    "RECORDS_RECEIVED",
    "DENIED",
    "CLOSED",
}

VIDEO_MEMORY_HEADERS = [
    "youtube_video_id",
    "normalized_youtube_url",
    "first_seen_at",
    "latest_status",
    "video_title",
    "channel_name",
    "incident_date",
    "agency",
    "request_id",
    "notes",
]

PROCESSED_LOG_HEADERS = [
    "timestamp",
    "youtube_video_id",
    "normalized_youtube_url",
    "status",
    "action",
    "detail",
]

SENT_REQUEST_HEADERS = [
    "request_id",
    "youtube_video_id",
    "sending_email",
    "to_email",
    "cc_emails",
    "subject",
    "draft_path",
    "sent_at",
    "status",
    "notes",
]

PORTAL_QUEUE_HEADERS = [
    "request_id",
    "youtube_video_id",
    "agency",
    "portal_url",
    "prepared_at",
    "status",
    "required_stop_reason",
    "notes",
]

NOT_READY_HEADERS = [
    "timestamp",
    "youtube_video_id",
    "normalized_youtube_url",
    "reason",
    "notes",
]

DUPLICATE_HEADERS = [
    "timestamp",
    "youtube_video_id",
    "submitted_url",
    "canonical_url",
    "existing_request_id",
    "notes",
]

BATCH_QUEUE_HEADERS = [
    "batch_id",
    "position",
    "submitted_at",
    "youtube_video_id",
    "submitted_url",
    "canonical_url",
    "status",
    "notes",
]

PENDING_ACTION_HEADERS = [
    "timestamp",
    "youtube_video_id",
    "request_id",
    "agency",
    "action_type",
    "url",
    "status",
    "notes",
]
