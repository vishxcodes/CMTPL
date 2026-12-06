"""Unit and dataset tests for deterministic rule checks and rule_checks.csv."""

from __future__ import annotations

import csv
from datetime import date
from pathlib import Path

from brasswork.dedupe import deduplicate_applications
from brasswork.ingest import ingest_applications, load_areas
from brasswork.models import ApplicationRecord, AreasFile
from brasswork.rules import add_12_months, calculate_age, evaluate_rules, write_rule_checks_csv

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"


def _areas_fixture() -> AreasFile:
    return load_areas(DATA_DIR / "areas.json")


def _make_app(app_id: str = "APP-T1", **overrides: object) -> ApplicationRecord:
    payload: dict[str, object] = {
        "line_number": 1,
        "application_id": app_id,
        "submitted_at": "2026-11-10T10:00:00+05:30",
        "channel": "web",
        "applicant": {
            "name": "Test User",
            "email": "user@example.org",
            "phone": "",
            "date_of_birth": "1995-01-10",
        },
        "guardian": None,
        "requested_areas": ["WOOD"],
        "availability": {
            "timezone": "Asia/Kolkata",
            "windows": [{"day": "Tue", "from": "18:00", "to": "20:00"}],
            "notes": "",
        },
        "inductions": [],
    }
    payload.update(overrides)
    return ApplicationRecord.model_validate(payload)


def test_age_and_12_month_helpers() -> None:
    """Verify exact birthday boundary and leap-day 12-month expiry calculation."""
    as_of = date(2026, 12, 1)
    assert calculate_age(date(2008, 12, 1), as_of) == 18
    assert calculate_age(date(2008, 12, 2), as_of) == 17
    assert add_12_months(date(2025, 12, 1)) == date(2026, 12, 1)
    assert add_12_months(date(2024, 2, 29)) == date(2025, 2, 28)


def test_closed_and_unknown_areas_emit_only_area_open() -> None:
    """Closed or unknown areas emit only area_open=fail; open areas emit all 4 checks."""
    areas = _areas_fixture()
    app = _make_app(requested_areas=["LASER", "ROBOTICS", "WOOD"])

    rows = evaluate_rules([app], areas)
    by_area = [(r.area_id, r.check, r.result) for r in rows]

    assert by_area == [
        ("LASER", "area_open", "fail"),
        ("ROBOTICS", "area_open", "fail"),
        ("WOOD", "area_open", "pass"),
        ("WOOD", "age", "pass"),
        ("WOOD", "induction", "fail"),
        ("WOOD", "availability", "pass"),
    ]


def test_age_guardian_and_stated_age_mismatch() -> None:
    """Test min_age failure, guardian requirement, and stated_age discrepancy."""
    areas = _areas_fixture()

    too_young = _make_app("A1", applicant={"name": "Young", "email": "y@e.com", "date_of_birth": "2012-05-25"}, requested_areas=["WOOD"])
    no_guardian = _make_app("A2", applicant={"name": "Teen", "email": "t@e.com", "date_of_birth": "2009-11-05"}, requested_areas=["WOOD"])
    with_guardian = _make_app(
        "A3",
        applicant={"name": "Teen2", "email": "t2@e.com", "date_of_birth": "2009-11-05"},
        guardian={"name": "Parent Name", "email": "p@e.com", "phone": "7000011111", "relationship": "parent"},
        requested_areas=["WOOD"],
    )
    mismatch = _make_app(
        "A4",
        applicant={"name": "Mismatch", "email": "m@e.com", "date_of_birth": "2011-04-07", "stated_age": 19},
        requested_areas=["ELEC"],
    )

    rows = evaluate_rules([too_young, no_guardian, with_guardian, mismatch], areas)
    age_results = {r.application_id: r.result for r in rows if r.check == "age"}

    assert age_results == {
        "A1": "fail",
        "A2": "fail",
        "A3": "pass",
        "A4": "unclear",
    }


def test_induction_validity_12_month_boundary() -> None:
    """Inductions stay valid for 12 months inclusive on as_of (2026-12-01)."""
    areas = _areas_fixture()
    exact_boundary = _make_app("I1", requested_areas=["ELEC"], inductions=[{"induction": "IND-ELEC", "completed_on": "2025-12-01"}])
    expired = _make_app("I2", requested_areas=["ELEC"], inductions=[{"induction": "IND-ELEC", "completed_on": "2025-11-30"}])
    other_area = _make_app("I3", requested_areas=["ELEC"], inductions=[{"induction": "IND-WOOD", "completed_on": "2026-10-01"}])
    future_date = _make_app("I4", requested_areas=["ELEC"], inductions=[{"induction": "IND-ELEC", "completed_on": "2027-01-01"}])

    rows = evaluate_rules([exact_boundary, expired, other_area, future_date], areas)
    ind_results = {r.application_id: r.result for r in rows if r.check == "induction"}

    assert ind_results == {
        "I1": "pass",
        "I2": "fail",
        "I3": "fail",
        "I4": "unclear",
    }


def test_availability_timezone_midnight_and_overlap_threshold() -> None:
    """Test timezone conversion, 00:00 midnight end, missing tz, and 60-min threshold."""
    areas = _areas_fixture()

    # Asia/Singapore (UTC+8) Wed 21:00-00:00 -> IST (UTC+5:30) Wed 18:30-21:30
    # Overlaps TEXT Wed 18:00-21:00 by 150 min -> pass
    sg_midnight = _make_app(
        "V1",
        requested_areas=["TEXT"],
        availability={"timezone": "Asia/Singapore", "windows": [{"day": "Wed", "from": "21:00", "to": "00:00"}]},
    )
    # Exact 60 min overlap on WOOD Tue 18:00-21:00 -> pass
    exact_60 = _make_app(
        "V2",
        requested_areas=["WOOD"],
        availability={"timezone": "Asia/Kolkata", "windows": [{"day": "Tue", "from": "17:00", "to": "19:00"}]},
    )
    # Only 59 min overlap -> fail
    under_60 = _make_app(
        "V3",
        requested_areas=["WOOD"],
        availability={"timezone": "Asia/Kolkata", "windows": [{"day": "Tue", "from": "17:00", "to": "18:59"}]},
    )
    # Missing timezone -> unclear
    no_tz = _make_app(
        "V4",
        requested_areas=["ELEC"],
        availability={"timezone": None, "windows": [{"day": "Mon", "from": "17:00", "to": "19:00"}]},
    )
    # Day wrap: Europe/London (GMT=UTC+0 on 2026-12-01) Sun 20:00-23:00 -> IST Mon 01:30-04:30 -> fail for ELEC
    london_wrap = _make_app(
        "V5",
        requested_areas=["ELEC"],
        availability={"timezone": "Europe/London", "windows": [{"day": "Sun", "from": "20:00", "to": "23:00"}]},
    )

    rows = evaluate_rules([sg_midnight, exact_60, under_60, no_tz, london_wrap], areas)
    avail_results = {r.application_id: r.result for r in rows if r.check == "availability"}

    assert avail_results == {
        "V1": "pass",
        "V2": "pass",
        "V3": "fail",
        "V4": "unclear",
        "V5": "fail",
    }


def test_rules_real_data_folder_and_csv_export(tmp_path: Path) -> None:
    """Verify key real-dataset edge cases and rule_checks.csv output schema."""
    areas = _areas_fixture()
    valid, _rejected = ingest_applications(DATA_DIR / "applications.jsonl")
    current, _superseded = deduplicate_applications(valid)
    rows = evaluate_rules(current, areas)

    lookup = {(r.application_id, r.area_id, r.check): r.result for r in rows}

    # Closed LASER & unknown ROBOTICS emit only area_open=fail
    assert [r.check for r in rows if r.application_id == "APP-89616" and r.area_id == "LASER"] == ["area_open"]
    assert lookup[("APP-89616", "LASER", "area_open")] == "fail"
    assert [r.check for r in rows if r.application_id == "APP-33641" and r.area_id == "ROBOTICS"] == ["area_open"]
    assert lookup[("APP-33641", "ROBOTICS", "area_open")] == "fail"
    assert lookup[("APP-33641", "ELEC", "area_open")] == "pass"

    # Age & guardian edge cases
    assert lookup[("APP-45073", "ELEC", "age")] == "unclear"  # DOB age 15 vs stated_age 19
    assert lookup[("APP-86729", "WOOD", "age")] == "fail"     # age 17 < 18, no guardian
    assert lookup[("APP-12325", "WOOD", "age")] == "fail"     # age 14 < min_age 16
    assert lookup[("APP-70417", "WOOD", "age")] == "pass"     # age 17 with named guardian

    # Induction boundary cases
    assert lookup[("APP-97737", "ELEC", "induction")] == "fail"  # 2025-11-28 expired
    assert lookup[("APP-59516", "ELEC", "induction")] == "pass"  # 2025-12-10 valid

    # Availability edge cases
    assert lookup[("APP-14580", "TEXT", "availability")] == "pass"     # SGT Wed 21:00-00:00 -> IST Wed 18:30-21:30
    assert lookup[("APP-48805", "ELEC", "availability")] == "unclear"  # missing timezone
    assert lookup[("APP-62513", "TEXT", "availability")] == "unclear"  # empty windows, free-text notes

    out_csv = tmp_path / "rule_checks.csv"
    write_rule_checks_csv(rows, out_csv)
    with out_csv.open("r", encoding="utf-8", newline="") as handle:
        csv_rows = list(csv.DictReader(handle))
    assert len(csv_rows) == len(rows)
    assert list(csv_rows[0].keys()) == ["application_id", "area_id", "check", "result", "detail"]
