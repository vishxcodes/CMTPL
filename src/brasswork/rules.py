"""Deterministic rule checks against areas.json and rule_checks.csv output."""

from __future__ import annotations

import calendar
import csv
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from brasswork.ingest import strip_invisible
from brasswork.models import (
    ApplicationRecord,
    AreaConfig,
    AreasFile,
    RuleCheckResult,
    RuleCheckRow,
)

_DAY_TO_INDEX: dict[str, int] = {
    "mon": 0,
    "monday": 0,
    "tue": 1,
    "tuesday": 1,
    "wed": 2,
    "wednesday": 2,
    "thu": 3,
    "thursday": 3,
    "fri": 4,
    "friday": 4,
    "sat": 5,
    "saturday": 5,
    "sun": 6,
    "sunday": 6,
}

_MIN_OVERLAP_MINUTES = 60


def calculate_age(dob: date, as_of: date) -> int:
    """Compute completed years of age on as_of."""
    return as_of.year - dob.year - ((as_of.month, as_of.day) < (dob.month, dob.day))


def add_12_months(completed_on: date) -> date:
    """Return the 12-month expiration date (clamping Feb 29 to Feb 28 in non-leap years)."""
    target_year = completed_on.year + 1
    max_day = calendar.monthrange(target_year, completed_on.month)[1]
    return date(target_year, completed_on.month, min(completed_on.day, max_day))


def _check_area_open(area_id: str, area: AreaConfig | None) -> tuple[RuleCheckResult, str]:
    """Check whether area_id exists and has status 'open'."""
    if area is None:
        return "fail", f"unknown area_id: {area_id}"
    if area.status.strip().lower() != "open":
        extra = f" (closed_until {area.closed_until})" if area.closed_until else ""
        note = f": {area.note}" if area.note else ""
        return "fail", f"{area.name} is {area.status}{extra}{note}"
    return "pass", f"{area.name} is open"


def _check_age(record: ApplicationRecord, area: AreaConfig, as_of: date) -> tuple[RuleCheckResult, str]:
    """Check applicant age against min_age, guardian_below, and stated_age consistency."""
    dob_raw = strip_invisible(record.applicant.date_of_birth)
    if not dob_raw:
        return "unclear", "missing date_of_birth"
    try:
        dob = date.fromisoformat(dob_raw)
    except ValueError:
        return "unclear", f"invalid date_of_birth: {dob_raw}"

    if dob > as_of:
        return "unclear", f"date_of_birth {dob.isoformat()} is after {as_of.isoformat()}"

    age = calculate_age(dob, as_of)
    stated = record.applicant.stated_age
    guardian_name = strip_invisible(record.guardian.name) if record.guardian else ""

    if stated is not None:
        if not isinstance(stated, int):
            return "unclear", f"DOB age is {age}, but stated_age '{stated}' is not an integer"
        if stated != age:
            guardian_note = f"; guardian named: {guardian_name}" if guardian_name else "; no named guardian"
            return (
                "unclear",
                f"DOB {dob.isoformat()} gives age {age} on {as_of.isoformat()}, "
                f"disagrees with stated_age {stated}{guardian_note}",
            )

    if age < area.min_age:
        return "fail", f"age {age} is below min_age {area.min_age}"

    if age < area.guardian_below:
        if not guardian_name:
            return "fail", f"age {age} < guardian_below {area.guardian_below} and no named guardian"
        return "pass", f"age {age} >= min_age {area.min_age}; guardian named ({guardian_name})"

    return "pass", f"age {age} meets min_age {area.min_age}"


def _check_induction(record: ApplicationRecord, area: AreaConfig, as_of: date) -> tuple[RuleCheckResult, str]:
    """Check if the applicant holds a valid (<= 12 months old) safety induction for the area."""
    matching = [ind for ind in record.inductions if strip_invisible(ind.induction) == area.induction]
    if not matching:
        return "fail", f"no {area.induction} induction on record"

    expired_dates: list[str] = []
    unclear_reasons: list[str] = []

    for ind in matching:
        completed_raw = strip_invisible(ind.completed_on)
        try:
            completed = date.fromisoformat(completed_raw)
        except ValueError:
            unclear_reasons.append(f"invalid completed_on date: {completed_raw!r}")
            continue

        if completed > as_of:
            unclear_reasons.append(f"{area.induction} completed_on {completed.isoformat()} is after {as_of.isoformat()}")
            continue

        valid_until = add_12_months(completed)
        if as_of <= valid_until:
            return (
                "pass",
                f"{area.induction} completed {completed.isoformat()} (valid until {valid_until.isoformat()})",
            )
        expired_dates.append(f"{completed.isoformat()} (expired {valid_until.isoformat()})")

    if unclear_reasons:
        return "unclear", "; ".join(unclear_reasons)

    return "fail", f"{area.induction} expired: {', '.join(expired_dates)}"


def _parse_hhmm(raw: str) -> tuple[time, bool] | None:
    """Parse HH:MM time string. Returns (time_obj, is_end_midnight) or None if invalid."""
    cleaned = strip_invisible(raw)
    if cleaned == "24:00":
        return time(0, 0), True
    parts = cleaned.split(":")
    if len(parts) != 2:
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
        return time(hour, minute), (hour == 0 and minute == 0)
    except ValueError:
        return None


def _build_weekly_interval(
    monday: date,
    week_offset: int,
    day_str: str,
    from_str: str,
    to_str: str,
    tz: ZoneInfo,
) -> tuple[datetime, datetime] | None:
    """Convert a {day, from, to} weekly window into timezone-aware [start, end) datetimes."""
    day_idx = _DAY_TO_INDEX.get(strip_invisible(day_str).lower())
    if day_idx is None:
        return None

    parsed_from = _parse_hhmm(from_str)
    parsed_to = _parse_hhmm(to_str)
    if parsed_from is None or parsed_to is None:
        return None

    start_time, _ = parsed_from
    end_time, is_midnight_end = parsed_to

    slot_date = monday + timedelta(days=week_offset * 7 + day_idx)
    start_dt = datetime.combine(slot_date, start_time, tzinfo=tz)
    end_date = slot_date + timedelta(days=1) if (is_midnight_end and end_time <= start_time) else slot_date
    end_dt = datetime.combine(end_date, end_time, tzinfo=tz)

    if end_dt <= start_dt:
        return None
    return start_dt, end_dt


def _check_availability(
    record: ApplicationRecord,
    area: AreaConfig,
    areas_file: AreasFile,
) -> tuple[RuleCheckResult, str]:
    """Check whether any availability window overlaps an open slot by >= 60 minutes."""
    avail = record.availability
    tz_raw = strip_invisible(avail.timezone)
    if not tz_raw:
        note = f" (notes: {avail.notes})" if strip_invisible(avail.notes) else ""
        return "unclear", f"missing availability timezone{note}"

    try:
        applicant_tz = ZoneInfo(tz_raw)
    except ZoneInfoNotFoundError:
        return "unclear", f"unknown availability timezone: {tz_raw}"

    try:
        slot_tz = ZoneInfo(areas_file.slot_timezone)
    except ZoneInfoNotFoundError:
        return "unclear", f"unknown slot_timezone in areas.json: {areas_file.slot_timezone}"

    if not avail.windows:
        note = f" (notes: {avail.notes})" if strip_invisible(avail.notes) else ""
        return "unclear", f"no availability windows provided{note}"

    if not area.open_slots:
        return "fail", f"{area.name} has no open_slots configured"

    monday = areas_file.as_of - timedelta(days=areas_file.as_of.weekday())

    applicant_intervals: list[tuple[datetime, datetime]] = []
    bad_windows = 0
    for win in avail.windows:
        interval = _build_weekly_interval(monday, 0, win.day, win.from_time, win.to_time, applicant_tz)
        if interval is None:
            bad_windows += 1
        else:
            start_local = interval[0].astimezone(slot_tz)
            end_local = interval[1].astimezone(slot_tz)
            applicant_intervals.append((start_local, end_local))

    if not applicant_intervals:
        return "unclear", "could not parse any availability windows"

    slot_intervals: list[tuple[datetime, datetime, str]] = []
    for week_offset in (-1, 0, 1):
        for s_day, s_from, s_to in area.open_slots:
            s_int = _build_weekly_interval(monday, week_offset, s_day, s_from, s_to, slot_tz)
            if s_int is not None:
                slot_intervals.append((s_int[0], s_int[1], f"{s_day} {s_from}-{s_to}"))

    best_overlap_minutes = 0
    best_match_desc = ""
    for app_start, app_end in applicant_intervals:
        for slot_start, slot_end, slot_label in slot_intervals:
            overlap_start = max(app_start, slot_start)
            overlap_end = min(app_end, slot_end)
            if overlap_end > overlap_start:
                overlap_mins = int((overlap_end - overlap_start).total_seconds() // 60)
                if overlap_mins > best_overlap_minutes:
                    best_overlap_minutes = overlap_mins
                    best_match_desc = (
                        f"{app_start.strftime('%a %H:%M')}-{app_end.strftime('%H:%M')} {areas_file.slot_timezone} "
                        f"overlaps {slot_label} by {overlap_mins} min"
                    )

    if best_overlap_minutes >= _MIN_OVERLAP_MINUTES:
        return "pass", best_match_desc

    if bad_windows > 0:
        return "unclear", f"some availability windows invalid; max parsed overlap is {best_overlap_minutes} min"

    if best_overlap_minutes > 0:
        return "fail", f"max overlap {best_overlap_minutes} min (< {_MIN_OVERLAP_MINUTES} min required): {best_match_desc}"

    return "fail", f"no overlap with {area.name} open slots in {areas_file.slot_timezone}"


def evaluate_rules(
    records: Sequence[ApplicationRecord],
    areas_file: AreasFile,
) -> list[RuleCheckRow]:
    """Run all deterministic rules for every current application and requested area."""
    areas_by_id: dict[str, AreaConfig] = {area.area_id: area for area in areas_file.areas}
    rows: list[RuleCheckRow] = []

    for record in records:
        for area_id in record.requested_areas:
            area = areas_by_id.get(area_id)
            open_result, open_detail = _check_area_open(area_id, area)
            rows.append(
                RuleCheckRow(
                    application_id=record.application_id,
                    area_id=area_id,
                    check="area_open",
                    result=open_result,
                    detail=open_detail,
                )
            )

            # Closed or unknown areas emit ONLY their area_open row.
            if open_result != "pass" or area is None:
                continue

            age_result, age_detail = _check_age(record, area, areas_file.as_of)
            rows.append(
                RuleCheckRow(
                    application_id=record.application_id,
                    area_id=area_id,
                    check="age",
                    result=age_result,
                    detail=age_detail,
                )
            )

            ind_result, ind_detail = _check_induction(record, area, areas_file.as_of)
            rows.append(
                RuleCheckRow(
                    application_id=record.application_id,
                    area_id=area_id,
                    check="induction",
                    result=ind_result,
                    detail=ind_detail,
                )
            )

            avail_result, avail_detail = _check_availability(record, area, areas_file)
            rows.append(
                RuleCheckRow(
                    application_id=record.application_id,
                    area_id=area_id,
                    check="availability",
                    result=avail_result,
                    detail=avail_detail,
                )
            )

    return rows


def write_rule_checks_csv(rows: Sequence[RuleCheckRow], output_path: Path) -> Path:
    """Write deterministic rule check results to rule_checks.csv."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["application_id", "area_id", "check", "result", "detail"],
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            writer.writerow(row.model_dump())
    return output_path
