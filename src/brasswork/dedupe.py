"""Person identity normalization, re-application deduplication, and superseded.csv output."""

from __future__ import annotations

import csv
import re
import unicodedata
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from brasswork.ingest import strip_invisible
from brasswork.models import ApplicationRecord, SupersededRow

_WHITESPACE_RE = re.compile(r"\s+")
_NON_DIGIT_RE = re.compile(r"\D+")


def normalize_name(name: str) -> str:
    """Normalize an applicant name for identity comparison."""
    cleaned = unicodedata.normalize("NFKC", strip_invisible(name))
    return _WHITESPACE_RE.sub(" ", cleaned).casefold()


def normalize_email(email: str) -> str:
    """Normalize an email address by removing invisible characters and casefolding."""
    cleaned = unicodedata.normalize("NFKC", strip_invisible(email))
    return _WHITESPACE_RE.sub("", cleaned).casefold()


def normalize_phone(phone: str) -> str:
    """Normalize a phone number to comparable digits (last 10 digits when >= 10)."""
    digits = _NON_DIGIT_RE.sub("", strip_invisible(phone))
    if len(digits) < 7:
        return ""
    return digits[-10:] if len(digits) >= 10 else digits


def _normalize_dob(dob: str | None) -> str:
    """Normalize date_of_birth string."""
    return strip_invisible(dob)


def _submitted_at_utc(dt: datetime) -> datetime:
    """Ensure datetime is timezone-aware UTC for safe chronological sorting."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _are_same_person(
    a_sig: tuple[str, str, str, str],
    b_sig: tuple[str, str, str, str],
) -> bool:
    """Determine if two normalized identity signatures (name, email, phone, dob) represent one person.

    Prevents merging siblings or family members sharing a household email/phone
    when their names or dates of birth differ.
    """
    name_a, email_a, phone_a, dob_a = a_sig
    name_b, email_b, phone_b, dob_b = b_sig

    # Hard guard: explicit different DOBs are never the same person.
    if dob_a and dob_b and dob_a != dob_b:
        return False

    same_name = bool(name_a and name_a == name_b)
    same_dob = bool(dob_a and dob_a == dob_b)
    same_email = bool(email_a and email_a == email_b)
    same_phone = bool(phone_a and phone_a == phone_b)

    if same_name and same_dob:
        return True
    if same_name and (same_email or same_phone):
        return True
    if same_dob and (same_email or same_phone):
        return True
    return False


def deduplicate_applications(
    records: Sequence[ApplicationRecord],
) -> tuple[list[ApplicationRecord], list[SupersededRow]]:
    """Group re-applications by person, keep the latest per person, and emit superseded rows.

    Returns (current_applications, superseded_rows) in deterministic order.
    """
    n = len(records)
    if n == 0:
        return [], []

    signatures = [
        (
            normalize_name(rec.applicant.name),
            normalize_email(rec.applicant.email),
            normalize_phone(rec.applicant.phone),
            _normalize_dob(rec.applicant.date_of_birth),
        )
        for rec in records
    ]

    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[max(ri, rj)] = min(ri, rj)

    # Index candidate pairs via shared email, phone, or (name, dob) to avoid O(n^2) scans.
    buckets: dict[tuple[str, str], list[int]] = defaultdict(list)
    for idx, (name, email, phone, dob) in enumerate(signatures):
        if email:
            buckets[("email", email)].append(idx)
        if phone:
            buckets[("phone", phone)].append(idx)
        if name and dob:
            buckets[("name_dob", f"{name}|{dob}")].append(idx)

    for indices in buckets.values():
        if len(indices) < 2:
            continue
        for pos in range(len(indices)):
            i = indices[pos]
            for pos2 in range(pos + 1, len(indices)):
                j = indices[pos2]
                if _are_same_person(signatures[i], signatures[j]):
                    union(i, j)

    groups: dict[int, list[ApplicationRecord]] = defaultdict(list)
    for idx, rec in enumerate(records):
        groups[find(idx)].append(rec)

    current_records: list[ApplicationRecord] = []
    superseded_rows: list[SupersededRow] = []

    for group_recs in groups.values():
        if len(group_recs) == 1:
            current_records.append(group_recs[0])
            continue

        ordered = sorted(
            group_recs,
            key=lambda r: (_submitted_at_utc(r.submitted_at), r.line_number),
        )
        latest = ordered[-1]
        current_records.append(latest)
        for older in ordered[:-1]:
            superseded_rows.append(
                SupersededRow(
                    application_id=older.application_id,
                    replaced_by=latest.application_id,
                )
            )

    current_records.sort(key=lambda r: r.line_number)
    superseded_rows.sort(key=lambda r: r.application_id)
    return current_records, superseded_rows


def write_superseded_csv(rows: Sequence[SupersededRow], output_path: Path) -> Path:
    """Write superseded application rows to superseded.csv."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["application_id", "replaced_by"],
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row.model_dump())
    return output_path
