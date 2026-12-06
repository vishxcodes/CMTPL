"""Unit and dataset tests for person deduplication and superseded.csv output."""

from __future__ import annotations

import csv
from pathlib import Path

from brasswork.dedupe import (
    deduplicate_applications,
    normalize_email,
    normalize_name,
    normalize_phone,
    write_superseded_csv,
)
from brasswork.ingest import ingest_applications
from brasswork.models import ApplicationRecord

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"


def _make_app(
    app_id: str,
    submitted_at: str,
    name: str,
    email: str = "",
    phone: str = "",
    dob: str | None = "1995-03-07",
    line_number: int = 1,
) -> ApplicationRecord:
    return ApplicationRecord.model_validate(
        {
            "line_number": line_number,
            "application_id": app_id,
            "submitted_at": submitted_at,
            "channel": "web",
            "applicant": {
                "name": name,
                "email": email,
                "phone": phone,
                "date_of_birth": dob,
            },
            "requested_areas": ["ELEC"],
        }
    )


def test_normalization_helpers() -> None:
    """Invisible chars, case, spacing, and phone formatting normalize consistently."""
    assert normalize_name("  Zoya   Menon\u200b ") == "zoya menon"
    assert normalize_email("ZOYA.MENON66\u200b@EXAMPLE.COM") == "zoya.menon66@example.com"
    assert normalize_phone("+91 70008 78237") == "7000878237"
    assert normalize_phone("07000878237") == "7000878237"
    assert normalize_phone("70008-78237") == "7000878237"


def test_dedupe_chain_and_timezone_ordering(tmp_path: Path) -> None:
    """Multiple submissions by one person resolve to the chronologically latest submission."""
    apps = [
        _make_app("APP-1", "2026-11-01T10:00:00+05:30", "Zoya Menon", "zoya@example.com", "70001-11111", line_number=1),
        _make_app("APP-2", "2026-11-05T10:00:00+05:30", "Zoya Menon", "ZOYA\u200b@EXAMPLE.COM", "70002-22222", line_number=2),
        # 2026-11-05T08:00:00+00:00 == 2026-11-05T13:30:00+05:30 (later than APP-2)
        _make_app("APP-3", "2026-11-05T08:00:00+00:00", "Zoya Menon", "new.zoya@example.com", "70003-33333", line_number=3),
    ]

    current, superseded = deduplicate_applications(apps)

    assert [r.application_id for r in current] == ["APP-3"]
    assert [(s.application_id, s.replaced_by) for s in superseded] == [
        ("APP-1", "APP-3"),
        ("APP-2", "APP-3"),
    ]

    out_csv = tmp_path / "superseded.csv"
    write_superseded_csv(superseded, out_csv)
    with out_csv.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows == [
        {"application_id": "APP-1", "replaced_by": "APP-3"},
        {"application_id": "APP-2", "replaced_by": "APP-3"},
    ]


def test_dedupe_does_not_merge_siblings_sharing_family_contact() -> None:
    """Siblings sharing an email/phone must remain separate current applications."""
    apps = [
        _make_app("APP-SIB1", "2026-11-10T10:00:00+05:30", "Kiran Kulkarni", "family@example.net", "70001-03365", "2011-03-23", 1),
        _make_app("APP-SIB2", "2026-11-12T10:00:00+05:30", "Divya Kulkarni", "family@example.net", "70001-03365", "2013-09-29", 2),
        # Also test when DOB is omitted for both siblings
        _make_app("APP-SIB3", "2026-11-10T10:00:00+05:30", "Aarav Rao", "rao.home@example.net", "70009-00001", None, 3),
        _make_app("APP-SIB4", "2026-11-12T10:00:00+05:30", "Meera Rao", "rao.home@example.net", "70009-00001", None, 4),
    ]

    current, superseded = deduplicate_applications(apps)

    assert [r.application_id for r in current] == ["APP-SIB1", "APP-SIB2", "APP-SIB3", "APP-SIB4"]
    assert superseded == []


def test_dedupe_real_data_folder() -> None:
    """Verify exact deduplication behavior on data/applications.jsonl."""
    valid, _rejected = ingest_applications(DATA_DIR / "applications.jsonl")
    current, superseded = deduplicate_applications(valid)

    assert len(valid) == 206
    assert len(current) == 205
    assert [(s.application_id, s.replaced_by) for s in superseded] == [
        ("APP-76366", "APP-24485"),
    ]

    current_ids = {r.application_id for r in current}
    assert "APP-24485" in current_ids
    assert "APP-76366" not in current_ids
    # Both Kulkarni siblings must remain active
    assert "APP-62677" in current_ids
    assert "APP-92817" in current_ids
