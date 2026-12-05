"""Unit and dataset tests for JSONL ingestion, validation, and rejected.csv output."""

from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path

from brasswork.ingest import ingest_applications, load_areas, strip_invisible, write_rejected_csv

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"


def _valid_record(app_id: str = "APP-10001", **overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "application_id": app_id,
        "submitted_at": "2026-11-10T10:00:00+05:30",
        "channel": "web",
        "applicant": {
            "name": "Test Applicant",
            "email": "test@example.org",
            "phone": "",
            "date_of_birth": "1995-01-15",
        },
        "guardian": None,
        "requested_areas": ["ELEC"],
        "availability": {
            "timezone": "Asia/Kolkata",
            "windows": [{"day": "Mon", "from": "17:00", "to": "19:00"}],
            "notes": "",
        },
        "experience": "Soldering",
        "project_idea": "LED lamp",
        "inductions": [],
        "emergency_contact": {"name": "EC", "phone": "07000000001", "relationship": "friend"},
    }
    base.update(overrides)
    return base


def test_strip_invisible_removes_zero_width_chars() -> None:
    """Zero-width format characters and surrounding whitespace are stripped."""
    assert strip_invisible("  ZOYA.MENON66\u200b@EXAMPLE.COM  ") == "ZOYA.MENON66@EXAMPLE.COM"
    assert strip_invisible("\u200b\u200c ") == ""
    assert strip_invisible(None) == ""


def test_ingest_handles_bad_lines_without_stopping(tmp_path: Path) -> None:
    """Malformed, incomplete, and duplicate lines go to rejected.csv without halting."""
    jsonl_file = tmp_path / "apps.jsonl"
    lines = [
        "",  # line 1: empty
        '{"application_id": "APP-BADJSON", "submitted_at": ',  # line 2: truncated JSON
        "[1, 2, 3]",  # line 3: non-object JSON
        json.dumps(_valid_record("APP-NOCONTACT", applicant={"name": "No Contact", "email": "\u200b", "phone": "  "})),  # line 4
        json.dumps(_valid_record("APP-NOAREAS", requested_areas=[])),  # line 5
        json.dumps(_valid_record("APP-BADTS", submitted_at="not-a-timestamp")),  # line 6
        json.dumps(_valid_record("APP-GOOD-1")),  # line 7: valid
        json.dumps(_valid_record("APP-GOOD-1")),  # line 8: duplicate application_id
        json.dumps(_valid_record("APP-GOOD-2", requested_areas=["ELEC", "ELEC", "WOOD"])),  # line 9: valid + deduped areas
    ]
    jsonl_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    valid, rejected = ingest_applications(jsonl_file)

    assert [r.application_id for r in valid] == ["APP-GOOD-1", "APP-GOOD-2"]
    assert valid[0].line_number == 7
    assert valid[1].requested_areas == ["ELEC", "WOOD"]

    assert [(r.line_number, r.application_id) for r in rejected] == [
        (1, ""),
        (2, "APP-BADJSON"),
        (3, ""),
        (4, "APP-NOCONTACT"),
        (5, "APP-NOAREAS"),
        (6, "APP-BADTS"),
        (8, "APP-GOOD-1"),
    ]
    assert "duplicate application_id" in rejected[-1].reason

    out_csv = tmp_path / "rejected.csv"
    write_rejected_csv(rejected, out_csv)
    with out_csv.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 7
    assert list(rows[0].keys()) == ["line_number", "application_id", "reason"]
    assert rows[1]["line_number"] == "2"
    assert rows[1]["application_id"] == "APP-BADJSON"


def test_ingest_real_data_folder(tmp_path: Path) -> None:
    """Verify exact behavior on the provided data/applications.jsonl and data/areas.json."""
    areas = load_areas(DATA_DIR / "areas.json")
    assert areas.as_of == date(2026, 12, 1)
    assert areas.slot_timezone == "Asia/Kolkata"
    assert len(areas.areas) == 6

    valid, rejected = ingest_applications(DATA_DIR / "applications.jsonl")

    assert len(valid) == 206
    assert len(rejected) == 4
    assert [(r.line_number, r.application_id) for r in rejected] == [
        (38, "APP-99744"),
        (70, "APP-41327"),
        (116, "APP-99745"),
        (156, "APP-40318"),
    ]

    out_csv = tmp_path / "rejected.csv"
    write_rejected_csv(rejected, out_csv)
    assert out_csv.is_file()
