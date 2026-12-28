from __future__ import annotations

import csv
import json
import re
import shutil
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from .constants import (
    DATA_DIR,
    MAIL_REPORTS_DIR,
    REQUEST_DRAFTS_DIR,
    RESEARCH_PROMPTS_DIR,
    ROOT,
)
from .youtube import extract_video_id


DATABASE_PATH = DATA_DIR / "bodycam_registry.sqlite3"
EXPORTS_DIR = ROOT / "exports"
BACKUPS_DIR = ROOT / "backups"

SCHEMA = """
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY,
    case_key TEXT NOT NULL UNIQUE,
    youtube_video_id TEXT NOT NULL UNIQUE,
    youtube_url TEXT NOT NULL,
    video_title TEXT NOT NULL DEFAULT '',
    channel_name TEXT NOT NULL DEFAULT '',
    incident_summary TEXT NOT NULL DEFAULT '',
    people TEXT NOT NULL DEFAULT '',
    victim TEXT NOT NULL DEFAULT '',
    incident_date TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    city TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT '',
    agency TEXT NOT NULL DEFAULT '',
    jurisdiction TEXT NOT NULL DEFAULT '',
    charges TEXT NOT NULL DEFAULT '',
    case_numbers TEXT NOT NULL DEFAULT '',
    keywords TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'NOT_READY',
    confidence TEXT NOT NULL DEFAULT '',
    request_id TEXT NOT NULL DEFAULT '',
    first_seen_at TEXT NOT NULL,
    last_activity_at TEXT NOT NULL,
    follow_up_at TEXT,
    closed_at TEXT,
    notes TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS submissions (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    method TEXT NOT NULL,
    destination TEXT NOT NULL DEFAULT '',
    recipient_email TEXT NOT NULL DEFAULT '',
    portal_url TEXT NOT NULL DEFAULT '',
    external_reference TEXT NOT NULL DEFAULT '',
    subject TEXT NOT NULL DEFAULT '',
    draft_path TEXT NOT NULL DEFAULT '',
    submitted_at TEXT,
    status TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    UNIQUE(case_id, method, destination, external_reference, status)
);

CREATE TABLE IF NOT EXISTS activities (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    occurred_at TEXT NOT NULL,
    activity_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '',
    external_reference TEXT NOT NULL DEFAULT '',
    UNIQUE(case_id, occurred_at, activity_type, summary)
);

CREATE TABLE IF NOT EXISTS artifacts (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    artifact_type TEXT NOT NULL,
    path TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(case_id, path)
);

CREATE TABLE IF NOT EXISTS contacts (
    id INTEGER PRIMARY KEY,
    case_id INTEGER NOT NULL REFERENCES cases(id) ON DELETE CASCADE,
    contact_type TEXT NOT NULL,
    value TEXT NOT NULL,
    official_source TEXT NOT NULL DEFAULT '',
    verified_at TEXT,
    UNIQUE(case_id, contact_type, value)
);

CREATE INDEX IF NOT EXISTS idx_cases_status ON cases(status);
CREATE INDEX IF NOT EXISTS idx_cases_agency ON cases(agency);
CREATE INDEX IF NOT EXISTS idx_cases_follow_up ON cases(follow_up_at);
CREATE INDEX IF NOT EXISTS idx_submissions_reference ON submissions(external_reference);
CREATE INDEX IF NOT EXISTS idx_activities_case_time ON activities(case_id, occurred_at DESC);

CREATE VIRTUAL TABLE IF NOT EXISTS case_search USING fts5(
    case_key,
    youtube_video_id,
    video_title,
    channel_name,
    incident_summary,
    people,
    victim,
    location,
    agency,
    charges,
    case_numbers,
    keywords,
    notes
);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def connect(path: Path = DATABASE_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30.0)
    connection.row_factory = sqlite3.Row
    connection.executescript(SCHEMA)
    connection.execute("PRAGMA busy_timeout = 30000")
    return connection


@contextmanager
def database(path: Path = DATABASE_PATH) -> Iterable[sqlite3.Connection]:
    connection = connect(path)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def read_csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open("r", newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def text(data: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = data.get(key)
        if isinstance(value, list):
            value = "; ".join(str(item) for item in value if item)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


def make_case_key(video_id: str) -> str:
    return f"BC-{video_id}"


def _research_for_video(video_id: str) -> dict[str, Any]:
    candidates = sorted((ROOT / "research_responses").glob(f"{video_id}*.json"))
    for candidate in reversed(candidates):
        try:
            payload = json.loads(candidate.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if isinstance(payload, dict):
            return payload
    return {}


def _external_reference(value: str) -> str:
    patterns = [
        r"(?:request|case|confirmation)\s*#?\s*([A-Z0-9][A-Z0-9-]{3,})",
        r"/requests/([A-Z0-9-]+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, value, re.IGNORECASE)
        if match:
            return match.group(1)
    return ""


def upsert_case(connection: sqlite3.Connection, values: dict[str, Any]) -> int:
    video_id = text(values, "youtube_video_id")
    if not video_id:
        raise ValueError("youtube_video_id is required")
    now = text(values, "last_activity_at") or utc_now()
    first_seen = text(values, "first_seen_at") or now
    payload = {
        "case_key": text(values, "case_key") or make_case_key(video_id),
        "youtube_video_id": video_id,
        "youtube_url": text(values, "youtube_url", "normalized_youtube_url")
        or f"https://www.youtube.com/watch?v={video_id}",
        "video_title": text(values, "video_title"),
        "channel_name": text(values, "channel_name"),
        "incident_summary": text(values, "incident_summary", "summary", "summary_of_what_happened"),
        "people": text(values, "people", "person_suspect_involved", "person_or_suspect"),
        "victim": text(values, "victim"),
        "incident_date": text(values, "incident_date", "date_of_incident"),
        "location": text(values, "location", "exact_location"),
        "city": text(values, "city"),
        "state": text(values, "state"),
        "agency": text(values, "agency", "law_enforcement_agency_involved"),
        "jurisdiction": text(values, "jurisdiction"),
        "charges": text(values, "charges", "nature_of_call_or_charges"),
        "case_numbers": text(values, "case_numbers", "incident_or_case_numbers"),
        "keywords": text(values, "keywords"),
        "status": text(values, "status", "latest_status") or "NOT_READY",
        "confidence": text(values, "confidence", "confidence_level"),
        "request_id": text(values, "request_id"),
        "first_seen_at": first_seen,
        "last_activity_at": now,
        "follow_up_at": text(values, "follow_up_at") or None,
        "closed_at": text(values, "closed_at") or None,
        "notes": text(values, "notes", "missing_details"),
    }
    columns = list(payload)
    assignments = ", ".join(
        f"{column}=CASE WHEN excluded.{column} IS NOT NULL AND excluded.{column} != '' "
        f"THEN excluded.{column} ELSE cases.{column} END"
        for column in columns
        if column not in {"case_key", "youtube_video_id", "first_seen_at"}
    )
    placeholders = ", ".join(f":{column}" for column in columns)
    connection.execute(
        f"""
        INSERT INTO cases ({", ".join(columns)}) VALUES ({placeholders})
        ON CONFLICT(youtube_video_id) DO UPDATE SET {assignments}
        """,
        payload,
    )
    case_id = int(
        connection.execute(
            "SELECT id FROM cases WHERE youtube_video_id = ?", (video_id,)
        ).fetchone()["id"]
    )
    refresh_search(connection, case_id)
    return case_id


def refresh_search(connection: sqlite3.Connection, case_id: int) -> None:
    row = connection.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
    if not row:
        return
    connection.execute("DELETE FROM case_search WHERE rowid = ?", (case_id,))
    fields = [
        "case_key",
        "youtube_video_id",
        "video_title",
        "channel_name",
        "incident_summary",
        "people",
        "victim",
        "location",
        "agency",
        "charges",
        "case_numbers",
        "keywords",
        "notes",
    ]
    connection.execute(
        f"INSERT INTO case_search(rowid, {', '.join(fields)}) "
        f"VALUES (?, {', '.join('?' for _ in fields)})",
        [case_id, *[row[field] for field in fields]],
    )


def add_activity(
    connection: sqlite3.Connection,
    case_id: int,
    activity_type: str,
    summary: str,
    *,
    status: str = "",
    occurred_at: str | None = None,
    source: str = "",
    external_reference: str = "",
) -> None:
    occurred_at = occurred_at or utc_now()
    connection.execute(
        """
        INSERT OR IGNORE INTO activities
        (case_id, occurred_at, activity_type, status, summary, source, external_reference)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            case_id,
            occurred_at,
            activity_type,
            status,
            summary,
            source,
            external_reference,
        ),
    )
    if status:
        closed_at = occurred_at if status in {"CLOSED", "DENIED"} else None
        connection.execute(
            """
            UPDATE cases SET status = ?, last_activity_at = ?,
                closed_at = COALESCE(?, closed_at)
            WHERE id = ?
            """,
            (status, occurred_at, closed_at, case_id),
        )
        refresh_search(connection, case_id)


def add_submission(
    connection: sqlite3.Connection, case_id: int, values: dict[str, Any]
) -> None:
    method = text(values, "method")
    destination = text(values, "destination")
    external = text(values, "external_reference")
    connection.execute(
        """
        INSERT OR IGNORE INTO submissions
        (case_id, method, destination, recipient_email, portal_url,
         external_reference, subject, draft_path, submitted_at, status, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            case_id,
            method,
            destination,
            text(values, "recipient_email"),
            text(values, "portal_url"),
            external,
            text(values, "subject"),
            text(values, "draft_path"),
            text(values, "submitted_at") or None,
            text(values, "status"),
            text(values, "notes"),
        ),
    )


def add_artifact(
    connection: sqlite3.Connection,
    case_id: int,
    artifact_type: str,
    path: Path,
    description: str = "",
) -> None:
    connection.execute(
        """
        INSERT OR IGNORE INTO artifacts
        (case_id, artifact_type, path, description, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (case_id, artifact_type, str(path.resolve()), description, utc_now()),
    )


def sync_legacy_data(path: Path = DATABASE_PATH) -> dict[str, int]:
    counts = {"cases": 0, "activities": 0, "submissions": 0, "artifacts": 0}
    with database(path) as connection:
        memory_rows = read_csv(DATA_DIR / "video_memory_registry.csv")
        for row in memory_rows:
            research = _research_for_video(row.get("youtube_video_id", ""))
            merged = {**research, **{key: value for key, value in row.items() if value}}
            merged["youtube_url"] = row.get("normalized_youtube_url", "")
            merged["status"] = row.get("latest_status", "")
            case_id = upsert_case(connection, merged)
            counts["cases"] += 1

            for directory, artifact_type in [
                (RESEARCH_PROMPTS_DIR, "research_prompt"),
                (ROOT / "research_responses", "research_response"),
                (REQUEST_DRAFTS_DIR, "request_draft"),
            ]:
                for candidate in directory.glob(f"*{row['youtube_video_id']}*"):
                    if candidate.is_file():
                        add_artifact(connection, case_id, artifact_type, candidate)
                        counts["artifacts"] += 1

        cases = {
            row["youtube_video_id"]: row["id"]
            for row in connection.execute("SELECT id, youtube_video_id FROM cases")
        }
        for row in read_csv(DATA_DIR / "processed_video_log.csv"):
            case_id = cases.get(row.get("youtube_video_id", ""))
            if not case_id:
                continue
            add_activity(
                connection,
                case_id,
                row.get("action", "legacy_event"),
                row.get("detail", ""),
                status=row.get("status", ""),
                occurred_at=row.get("timestamp", "") or utc_now(),
                source="processed_video_log.csv",
            )
            counts["activities"] += 1

        for row in read_csv(DATA_DIR / "sent_public_records_requests.csv"):
            case_id = cases.get(row.get("youtube_video_id", ""))
            if not case_id:
                continue
            add_submission(
                connection,
                case_id,
                {
                    "method": "email",
                    "destination": row.get("to_email", ""),
                    "recipient_email": row.get("to_email", ""),
                    "subject": row.get("subject", ""),
                    "draft_path": row.get("draft_path", ""),
                    "submitted_at": row.get("sent_at", ""),
                    "status": row.get("status", ""),
                    "notes": row.get("notes", ""),
                },
            )
            counts["submissions"] += 1

        for row in read_csv(DATA_DIR / "portal_required_queue.csv"):
            case_id = cases.get(row.get("youtube_video_id", ""))
            if not case_id:
                continue
            portal_url = row.get("portal_url", "")
            external = _external_reference(f"{portal_url} {row.get('notes', '')}")
            add_submission(
                connection,
                case_id,
                {
                    "method": "portal",
                    "destination": portal_url,
                    "portal_url": portal_url,
                    "external_reference": external,
                    "submitted_at": row.get("prepared_at", ""),
                    "status": row.get("status", ""),
                    "notes": row.get("notes", ""),
                },
            )
            counts["submissions"] += 1

        for report in MAIL_REPORTS_DIR.glob("*.md"):
            for video_id, case_id in cases.items():
                if video_id in report.name or video_id in report.read_text(
                    encoding="utf-8", errors="ignore"
                ):
                    add_artifact(connection, case_id, "mail_report", report)
                    counts["artifacts"] += 1

        # Never let an older memory-row status overwrite a confirmed submission.
        # This previously changed EMAIL_SENT/PORTAL_SUBMITTED cases back to
        # NOT_READY or RESEARCH_PENDING on every sync.
        for row in memory_rows:
            case_id = cases.get(row.get("youtube_video_id", ""))
            if case_id and row.get("latest_status"):
                confirmed = connection.execute(
                    """
                    SELECT status FROM submissions
                    WHERE case_id = ? AND status IN
                        ('EMAIL_SENT', 'PORTAL_SUBMITTED', 'AWAITING_RESPONSE', 'RECORDS_RECEIVED')
                    ORDER BY COALESCE(submitted_at, '') DESC, id DESC LIMIT 1
                    """,
                    (case_id,),
                ).fetchone()
                status = confirmed["status"] if confirmed else row["latest_status"]
                connection.execute(
                    "UPDATE cases SET status = ? WHERE id = ?",
                    (status, case_id),
                )
                refresh_search(connection, case_id)
    return counts


def _query_terms(query: str) -> list[str]:
    stop = {
        "a",
        "all",
        "and",
        "case",
        "find",
        "for",
        "from",
        "in",
        "me",
        "of",
        "request",
        "requests",
        "show",
        "that",
        "the",
        "to",
        "video",
        "was",
        "where",
        "which",
        "with",
    }
    return [
        token.lower()
        for token in re.findall(r"[A-Za-z0-9_-]+", query)
        if len(token) > 1 and token.lower() not in stop
    ]


def search_cases(
    query: str, *, limit: int = 10, path: Path = DATABASE_PATH
) -> list[dict[str, Any]]:
    query = query.strip()
    with database(path) as connection:
        exact_video_id = ""
        try:
            exact_video_id = extract_video_id(query)
        except ValueError:
            pass
        if exact_video_id:
            rows = connection.execute(
                "SELECT * FROM cases WHERE youtube_video_id = ?", (exact_video_id,)
            ).fetchall()
        else:
            direct = connection.execute(
                """
                SELECT DISTINCT c.* FROM cases c
                LEFT JOIN submissions s ON s.case_id = c.id
                WHERE lower(c.case_key) = lower(?)
                   OR lower(c.request_id) = lower(?)
                   OR lower(s.external_reference) = lower(?)
                """,
                (query, query, query.lstrip("#")),
            ).fetchall()
            if direct:
                rows = direct
            else:
                terms = _query_terms(query)
                rows = []
                if terms:
                    expression = " OR ".join(f'"{term}"*' for term in terms)
                    try:
                        rows = connection.execute(
                            """
                            SELECT c.*, bm25(case_search) AS rank
                            FROM case_search
                            JOIN cases c ON c.id = case_search.rowid
                            WHERE case_search MATCH ?
                            ORDER BY rank
                            LIMIT ?
                            """,
                            (expression, limit),
                        ).fetchall()
                    except sqlite3.OperationalError:
                        rows = []
                if not rows:
                    like = f"%{query.lower()}%"
                    rows = connection.execute(
                        """
                        SELECT * FROM cases
                        WHERE lower(video_title || ' ' || channel_name || ' ' ||
                            incident_summary || ' ' || people || ' ' || victim || ' ' ||
                            location || ' ' || agency || ' ' || charges || ' ' ||
                            case_numbers || ' ' || notes) LIKE ?
                        ORDER BY last_activity_at DESC LIMIT ?
                        """,
                        (like, limit),
                    ).fetchall()
        return [_case_details(connection, int(row["id"])) for row in rows[:limit]]


def _case_details(connection: sqlite3.Connection, case_id: int) -> dict[str, Any]:
    case = dict(connection.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone())
    case["submissions"] = [
        dict(row)
        for row in connection.execute(
            "SELECT * FROM submissions WHERE case_id = ? ORDER BY id DESC", (case_id,)
        )
    ]
    case["activities"] = [
        dict(row)
        for row in connection.execute(
            "SELECT * FROM activities WHERE case_id = ? ORDER BY occurred_at DESC LIMIT 20",
            (case_id,),
        )
    ]
    case["artifacts"] = [
        dict(row)
        for row in connection.execute(
            "SELECT * FROM artifacts WHERE case_id = ? ORDER BY created_at DESC", (case_id,)
        )
    ]
    return case


def list_cases(
    *, status: str = "", agency: str = "", limit: int = 100, path: Path = DATABASE_PATH
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("lower(status) = lower(?)")
        params.append(status)
    if agency:
        clauses.append("lower(agency) LIKE lower(?)")
        params.append(f"%{agency}%")
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    params.append(limit)
    with database(path) as connection:
        return [
            dict(row)
            for row in connection.execute(
                f"SELECT * FROM cases {where} ORDER BY last_activity_at DESC LIMIT ?", params
            )
        ]


def record_event(
    identifier: str,
    activity_type: str,
    summary: str,
    *,
    status: str = "",
    external_reference: str = "",
    follow_up_at: str = "",
    path: Path = DATABASE_PATH,
) -> dict[str, Any]:
    matches = search_cases(identifier, limit=2, path=path)
    if len(matches) != 1:
        raise ValueError(f"Expected one matching case, found {len(matches)}")
    with database(path) as connection:
        case_id = int(matches[0]["id"])
        add_activity(
            connection,
            case_id,
            activity_type,
            summary,
            status=status,
            source="manual",
            external_reference=external_reference,
        )
        if follow_up_at:
            connection.execute(
                "UPDATE cases SET follow_up_at = ? WHERE id = ?", (follow_up_at, case_id)
            )
        return _case_details(connection, case_id)


def record_submission(
    identifier: str,
    method: str,
    destination: str,
    *,
    status: str,
    external_reference: str = "",
    subject: str = "",
    draft_path: str = "",
    submitted_at: str = "",
    notes: str = "",
    path: Path = DATABASE_PATH,
) -> dict[str, Any]:
    matches = search_cases(identifier, limit=2, path=path)
    if len(matches) != 1:
        raise ValueError(f"Expected one matching case, found {len(matches)}")
    occurred_at = submitted_at or utc_now()
    with database(path) as connection:
        case_id = int(matches[0]["id"])
        add_submission(
            connection,
            case_id,
            {
                "method": method,
                "destination": destination,
                "recipient_email": destination if method == "email" else "",
                "portal_url": destination if method == "portal" else "",
                "external_reference": external_reference,
                "subject": subject,
                "draft_path": draft_path,
                "submitted_at": occurred_at,
                "status": status,
                "notes": notes,
            },
        )
        add_activity(
            connection,
            case_id,
            f"{method}_submission",
            notes or f"{method.title()} submission recorded.",
            status=status,
            occurred_at=occurred_at,
            source="manual",
            external_reference=external_reference,
        )
        return _case_details(connection, case_id)


def due_followups(
    *, days: int = 30, path: Path = DATABASE_PATH
) -> list[dict[str, Any]]:
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(days=days)).replace(microsecond=0).isoformat()
    now_text = now.replace(microsecond=0).isoformat()
    terminal = ("CLOSED", "DENIED", "RECORDS_RECEIVED", "DUPLICATE")
    with database(path) as connection:
        rows = connection.execute(
            f"""
            SELECT * FROM cases
            WHERE status NOT IN ({", ".join("?" for _ in terminal)})
              AND (
                (follow_up_at IS NOT NULL AND follow_up_at <= ?)
                OR (follow_up_at IS NULL AND last_activity_at <= ?)
              )
            ORDER BY COALESCE(follow_up_at, last_activity_at)
            """,
            (*terminal, now_text, cutoff),
        ).fetchall()
        return [dict(row) for row in rows]


def summary_report(path: Path = DATABASE_PATH) -> dict[str, Any]:
    with database(path) as connection:
        by_status = {
            row["status"]: row["count"]
            for row in connection.execute(
                "SELECT status, COUNT(*) AS count FROM cases GROUP BY status ORDER BY status"
            )
        }
        by_method = {
            row["method"]: row["count"]
            for row in connection.execute(
                "SELECT method, COUNT(*) AS count FROM submissions GROUP BY method"
            )
        }
        monthly = [
            dict(row)
            for row in connection.execute(
                """
                SELECT substr(COALESCE(submitted_at, ''), 1, 7) AS month,
                       COUNT(*) AS count
                FROM submissions
                WHERE submitted_at IS NOT NULL AND submitted_at != ''
                GROUP BY month ORDER BY month DESC LIMIT 24
                """
            )
        ]
        return {
            "total_cases": connection.execute("SELECT COUNT(*) FROM cases").fetchone()[0],
            "statuses": by_status,
            "submission_methods": by_method,
            "monthly_submissions": monthly,
            "due_followups": len(due_followups(path=path)),
        }


def export_csv(destination: Path | None = None, path: Path = DATABASE_PATH) -> Path:
    destination = destination or EXPORTS_DIR / f"cases-{datetime.now():%Y%m%d-%H%M%S}.csv"
    destination.parent.mkdir(parents=True, exist_ok=True)
    with database(path) as connection, destination.open(
        "w", newline="", encoding="utf-8"
    ) as handle:
        rows = connection.execute(
            """
            SELECT c.*, s.method AS latest_submission_method,
                   s.destination AS latest_destination,
                   s.external_reference AS latest_external_reference,
                   s.submitted_at AS latest_submitted_at
            FROM cases c
            LEFT JOIN submissions s ON s.id = (
                SELECT id FROM submissions WHERE case_id = c.id ORDER BY id DESC LIMIT 1
            )
            ORDER BY c.last_activity_at DESC
            """
        )
        headers = [column[0] for column in rows.description]
        writer = csv.DictWriter(handle, fieldnames=headers)
        writer.writeheader()
        writer.writerows(dict(row) for row in rows)
    return destination


def backup_database(path: Path = DATABASE_PATH) -> Path:
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    destination = BACKUPS_DIR / f"bodycam-registry-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
    with closing(connect(path)) as source, closing(sqlite3.connect(destination)) as target:
        source.backup(target)
    for suffix in ["-wal", "-shm"]:
        auxiliary = Path(f"{path}{suffix}")
        if auxiliary.exists():
            shutil.copy2(auxiliary, Path(f"{destination}{suffix}"))
    return destination
