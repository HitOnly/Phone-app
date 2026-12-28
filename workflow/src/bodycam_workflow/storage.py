from __future__ import annotations

import csv
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from .constants import (
    CONFIG_DIR,
    DATA_DIR,
    DOWNLOADED_RECORDS_DIR,
    DUPLICATE_HEADERS,
    MAIL_REPORTS_DIR,
    MASTER_REPORT,
    NOT_READY_HEADERS,
    PORTAL_QUEUE_HEADERS,
    PROCESSED_LOG_HEADERS,
    REQUEST_DRAFTS_DIR,
    RESEARCH_PROMPTS_DIR,
    SENT_REQUEST_HEADERS,
    VIDEO_MEMORY_HEADERS,
    BATCH_QUEUE_HEADERS,
    PENDING_ACTION_HEADERS,
)


CSV_SCHEMAS = {
    DATA_DIR / "video_memory_registry.csv": VIDEO_MEMORY_HEADERS,
    DATA_DIR / "processed_video_log.csv": PROCESSED_LOG_HEADERS,
    DATA_DIR / "sent_public_records_requests.csv": SENT_REQUEST_HEADERS,
    DATA_DIR / "portal_required_queue.csv": PORTAL_QUEUE_HEADERS,
    DATA_DIR / "not_ready_queue.csv": NOT_READY_HEADERS,
    DATA_DIR / "duplicate_video_log.csv": DUPLICATE_HEADERS,
    DATA_DIR / "batch_link_queue.csv": BATCH_QUEUE_HEADERS,
    DATA_DIR / "pending_actions_queue.csv": PENDING_ACTION_HEADERS,
}

_storage_lock = threading.RLock()


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def ensure_workspace() -> None:
    for directory in [
        CONFIG_DIR,
        DATA_DIR,
        REQUEST_DRAFTS_DIR,
        RESEARCH_PROMPTS_DIR,
        MAIL_REPORTS_DIR,
        DOWNLOADED_RECORDS_DIR,
    ]:
        directory.mkdir(parents=True, exist_ok=True)

    for path, headers in CSV_SCHEMAS.items():
        if not path.exists() or path.stat().st_size == 0:
            write_csv(path, [], headers)

    if not MASTER_REPORT.exists():
        MASTER_REPORT.write_text("# Master Report\n\nNo videos have been processed yet.\n", encoding="utf-8")


def read_csv(path: Path) -> list[dict[str, str]]:
    with _storage_lock:
        if not path.exists():
            return []
        with path.open("r", newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))


def write_csv(path: Path, rows: Iterable[dict[str, str]], headers: list[str]) -> None:
    with _storage_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
        with temporary.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
            writer.writeheader()
            for row in rows:
                writer.writerow({header: row.get(header, "") for header in headers})
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)


def append_csv(path: Path, row: dict[str, str], headers: list[str]) -> None:
    with _storage_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        exists = path.exists() and path.stat().st_size > 0
        with path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=headers, extrasaction="ignore")
            if not exists:
                writer.writeheader()
            writer.writerow({header: row.get(header, "") for header in headers})
            handle.flush()
            os.fsync(handle.fileno())


def load_requester() -> dict[str, object]:
    requester_path = CONFIG_DIR / "requester.json"
    if not requester_path.exists():
        raise FileNotFoundError("Missing config/requester.json")
    return json.loads(requester_path.read_text(encoding="utf-8"))


def update_memory(row: dict[str, str]) -> None:
    with _storage_lock:
        path = DATA_DIR / "video_memory_registry.csv"
        rows = read_csv(path)
        updated = False
        for existing in rows:
            if existing.get("youtube_video_id") == row.get("youtube_video_id"):
                existing.update({key: value for key, value in row.items() if value != ""})
                updated = True
                break
        if not updated:
            rows.append(row)
        write_csv(path, rows, VIDEO_MEMORY_HEADERS)


def find_memory(video_id: str) -> dict[str, str] | None:
    for row in read_csv(DATA_DIR / "video_memory_registry.csv"):
        if row.get("youtube_video_id") == video_id:
            return row
    return None
