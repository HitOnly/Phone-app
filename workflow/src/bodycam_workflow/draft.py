from __future__ import annotations

import re
from pathlib import Path


def clean_filename(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    return cleaned.strip("_") or "request"


def value(data: dict[str, object], *keys: str) -> str:
    for key in keys:
        raw = data.get(key)
        if raw is None:
            continue
        if isinstance(raw, list):
            return "; ".join(str(item) for item in raw if item)
        text = str(raw).strip()
        if text:
            return text
    return ""


def choose_primary_email(data: dict[str, object]) -> str:
    for key in [
        "records_custodian_email",
        "police_department_records_email",
        "city_clerk_records_custodian_email",
        "city_clerk_email",
        "sheriff_public_records_email",
    ]:
        candidate = value(data, key)
        if candidate:
            return candidate
    return ""


def choose_cc_emails(data: dict[str, object], primary: str) -> list[str]:
    cc: list[str] = []
    for key in [
        "police_department_records_email",
        "city_clerk_records_custodian_email",
        "sheriff_public_records_email",
    ]:
        candidate = value(data, key)
        if candidate and candidate != primary and candidate not in cc:
            cc.append(candidate)
    return cc


def build_email_subject(data: dict[str, object]) -> str:
    incident_date = value(data, "date_of_incident", "incident_date") or "Incident"
    agency = value(data, "law_enforcement_agency_involved", "agency")
    person = value(data, "person_suspect_involved", "person_or_suspect")
    pieces = ["Public Records Request", incident_date]
    if person:
        pieces.append(person)
    if agency:
        pieces.append(agency)
    return " - ".join(pieces)


def build_email_body(data: dict[str, object], requester: dict[str, object]) -> str:
    incident_date = value(data, "date_of_incident", "incident_date")
    location = value(data, "exact_location", "location")
    agency = value(data, "law_enforcement_agency_involved", "agency")
    person = value(data, "person_suspect_involved", "person_or_suspect")
    nature = value(data, "nature_of_call_or_charges", "nature_of_call", "charges")
    summary = value(data, "summary", "summary_of_what_happened")
    case_numbers = value(data, "incident_or_case_numbers", "court_case_incident_numbers")

    report_line = "- Incident/arrest reports"
    if case_numbers:
        report_line += f" related to {case_numbers}"

    return f"""Incident Details for Identification

Date of incident: {incident_date}
Location: {location}
Agency: {agency}
Name of person/suspect involved: {person}
Nature of call / incident: {nature}
Summary: {summary}
Incident/case number(s), if applicable: {case_numbers}

Records Requested

I request public records related to the incident identified above, including:

- Body-worn camera footage
{report_line}
- 911 calls, dispatch/CAD records, radio traffic, and related audio
- Dash-camera footage and other agency video of the incident
- Witness or suspect interviews and recorded statements
- Photographs, evidence logs, and other digital evidence
- Arrest, booking, probable-cause, and charging records

If any portion is exempt, please segregate and release all non-exempt material and provide an itemized legal basis for each withholding or redaction.

Fee Waiver / No Fee Authorization

I request a fee waiver because disclosure of these records is in the public interest and will contribute to public understanding of law-enforcement activity. Do not assess fees without prior written authorization.

Requester Information

Full legal name: {requester.get("full_legal_name", "")}
Requester type: {requester.get("requester_type", "")}
Email: {requester.get("default_email", "")}
Phone: {requester.get("phone", "")}
Address: {requester.get("street_address", "")}, {requester.get("city", "")}, {requester.get("state", "")} {requester.get("zip", "")}, {requester.get("country", "")}
"""


def write_email_draft(path: Path, subject: str, to_email: str, cc_emails: list[str], body: str) -> None:
    cc_line = ", ".join(cc_emails)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        f"To: {to_email}\nCC: {cc_line}\nSubject: {subject}\n\n{body}",
        encoding="utf-8",
    )
