"""Input loading, line-by-line JSONL validation, and rejected.csv output."""

from __future__ import annotations

import csv
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Sequence

from pydantic import ValidationError

from brasswork.models import ApplicationRecord, AreasFile, RejectedRow

_APP_ID_FALLBACK_RE = re.compile(r'"application_id"\s*:\s*"([^"]*)"')


def strip_invisible(value: object) -> str:
    """Remove Unicode format characters (e.g., zero-width spaces) and trim whitespace."""
    if value is None:
        return ""
    text = str(value)
    cleaned = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return cleaned.strip()


def _extract_app_id_from_raw(raw_line: str) -> str:
    """Best-effort extraction of application_id from malformed JSON lines."""
    match = _APP_ID_FALLBACK_RE.search(raw_line)
    return strip_invisible(match.group(1)) if match else ""


def _validate_record_dict(raw_obj: dict[str, object], line_number: int) -> tuple[ApplicationRecord | None, str]:
    """Validate a parsed JSON object against required application rules.

    Returns (ApplicationRecord, "") on success or (None, reason) on failure.
    """
    app_id = strip_invisible(raw_obj.get("application_id"))
    if not app_id:
        return None, "missing application_id"

    submitted_raw = raw_obj.get("submitted_at")
    if not isinstance(submitted_raw, str) or not strip_invisible(submitted_raw):
        return None, "missing submitted_at"
    try:
        datetime.fromisoformat(strip_invisible(submitted_raw))
    except ValueError as exc:
        return None, f"invalid submitted_at: {exc}"

    applicant_raw = raw_obj.get("applicant")
    if not isinstance(applicant_raw, dict):
        return None, "missing or invalid applicant object"

    name = strip_invisible(applicant_raw.get("name"))
    if not name:
        return None, "missing applicant name"

    email = strip_invisible(applicant_raw.get("email"))
    phone = strip_invisible(applicant_raw.get("phone"))
    if not email and not phone:
        return None, "missing contact info (email and phone are both empty)"

    areas_raw = raw_obj.get("requested_areas")
    if not isinstance(areas_raw, list):
        return None, "requested_areas must be a list"

    cleaned_areas: list[str] = []
    for item in areas_raw:
        if not isinstance(item, str):
            return None, "requested_areas contains non-string entry"
        area_id = strip_invisible(item)
        if area_id and area_id not in cleaned_areas:
            cleaned_areas.append(area_id)

    if not cleaned_areas:
        return None, "missing requested_areas (empty list)"

    normalized_payload = dict(raw_obj)
    normalized_payload["line_number"] = line_number
    normalized_payload["application_id"] = app_id
    normalized_payload["requested_areas"] = cleaned_areas

    try:
        record = ApplicationRecord.model_validate(normalized_payload)
    except ValidationError as exc:
        first_err = exc.errors()[0]
        loc = ".".join(str(part) for part in first_err.get("loc", ()))
        msg = first_err.get("msg", "validation error")
        return None, f"schema validation error at {loc}: {msg}" if loc else f"schema validation error: {msg}"

    return record, ""


def ingest_applications(jsonl_path: Path) -> tuple[list[ApplicationRecord], list[RejectedRow]]:
    """Read and validate applications.jsonl line by line without halting on bad lines.

    Line numbers are 1-indexed per the specification.
    """
    valid_records: list[ApplicationRecord] = []
    rejected_rows: list[RejectedRow] = []
    seen_ids: set[str] = set()

    with jsonl_path.open("r", encoding="utf-8") as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                rejected_rows.append(
                    RejectedRow(line_number=line_number, application_id="", reason="empty line")
                )
                continue

            try:
                parsed = json.loads(stripped)
            except json.JSONDecodeError as exc:
                rejected_rows.append(
                    RejectedRow(
                        line_number=line_number,
                        application_id=_extract_app_id_from_raw(stripped),
                        reason=f"invalid JSON: {exc.msg}",
                    )
                )
                continue

            if not isinstance(parsed, dict):
                rejected_rows.append(
                    RejectedRow(
                        line_number=line_number,
                        application_id="",
                        reason=f"expected JSON object, got {type(parsed).__name__}",
                    )
                )
                continue

            record, error_reason = _validate_record_dict(parsed, line_number)
            if record is None:
                rejected_rows.append(
                    RejectedRow(
                        line_number=line_number,
                        application_id=strip_invisible(parsed.get("application_id")),
                        reason=error_reason,
                    )
                )
                continue

            if record.application_id in seen_ids:
                rejected_rows.append(
                    RejectedRow(
                        line_number=line_number,
                        application_id=record.application_id,
                        reason=f"duplicate application_id: {record.application_id}",
                    )
                )
                continue

            seen_ids.add(record.application_id)
            valid_records.append(record)

    return valid_records, rejected_rows


def load_areas(areas_path: Path) -> AreasFile:
    """Load and validate areas.json."""
    raw = json.loads(areas_path.read_text(encoding="utf-8"))
    return AreasFile.model_validate(raw)


def write_rejected_csv(rows: Sequence[RejectedRow], output_path: Path) -> Path:
    """Write rejected application rows to rejected.csv."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["line_number", "application_id", "reason"],
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row.model_dump())
    return output_path
