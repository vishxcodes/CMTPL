"""Data schemas and constants for the Brasswork Makerspace triage pipeline."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ALLOWED_TAGS: tuple[str, ...] = (
    "woodworking",
    "electronics",
    "3d_printing",
    "laser_cutting",
    "textiles",
    "metalwork",
    "software",
    "repair",
)

RuleCheckName = Literal["area_open", "age", "induction", "availability"]
RuleCheckResult = Literal["pass", "fail", "unclear"]


class AreaConfig(BaseModel):
    """Configuration and rules for a single makerspace work area."""

    model_config = ConfigDict(extra="ignore")

    area_id: str
    name: str
    min_age: int
    guardian_below: int
    induction: str
    open_slots: list[tuple[str, str, str]] = Field(default_factory=list)
    capacity: int = 0
    status: str = "open"
    closed_until: str | None = None
    note: str | None = None


class AreasFile(BaseModel):
    """Top-level structure of areas.json."""

    model_config = ConfigDict(extra="ignore")

    as_of: date = Field(default=date(2026, 12, 1))
    slot_timezone: str = "Asia/Kolkata"
    areas: list[AreaConfig]


class Applicant(BaseModel):
    """Applicant personal and contact details."""

    model_config = ConfigDict(extra="ignore")

    name: str = ""
    email: str = ""
    phone: str = ""
    date_of_birth: str | None = None
    stated_age: int | str | None = None

    @field_validator("name", "email", "phone", mode="before")
    @classmethod
    def _coerce_str(cls, value: object) -> str:
        return "" if value is None else str(value)

    @field_validator("stated_age", mode="before")
    @classmethod
    def _coerce_stated_age(cls, value: object) -> int | str | None:
        if value is None or value == "":
            return None
        if isinstance(value, bool):
            return str(value)
        if isinstance(value, int):
            return value
        s = str(value).strip()
        if not s:
            return None
        try:
            return int(s)
        except ValueError:
            return s


class Guardian(BaseModel):
    """Parent or guardian details for young applicants."""

    model_config = ConfigDict(extra="ignore")

    name: str = ""
    email: str = ""
    phone: str = ""
    relationship: str = ""

    @field_validator("name", "email", "phone", "relationship", mode="before")
    @classmethod
    def _coerce_str(cls, value: object) -> str:
        return "" if value is None else str(value)


class AvailabilityWindow(BaseModel):
    """Single weekly availability interval in the applicant's stated timezone."""

    model_config = ConfigDict(extra="ignore")

    day: str = ""
    from_time: str = Field(default="", alias="from")
    to_time: str = Field(default="", alias="to")

    @field_validator("day", "from_time", "to_time", mode="before")
    @classmethod
    def _coerce_str(cls, value: object) -> str:
        return "" if value is None else str(value)


class Availability(BaseModel):
    """Applicant weekly availability specification."""

    model_config = ConfigDict(extra="ignore")

    timezone: str | None = None
    windows: list[AvailabilityWindow] = Field(default_factory=list)
    notes: str = ""

    @field_validator("notes", mode="before")
    @classmethod
    def _coerce_notes(cls, value: object) -> str:
        return "" if value is None else str(value)

    @field_validator("windows", mode="before")
    @classmethod
    def _coerce_none_windows(cls, value: object) -> object:
        return [] if value is None else value


class InductionRecord(BaseModel):
    """Completed safety induction record on an application."""

    model_config = ConfigDict(extra="ignore")

    induction: str = ""
    completed_on: str = ""

    @field_validator("induction", "completed_on", mode="before")
    @classmethod
    def _coerce_str(cls, value: object) -> str:
        return "" if value is None else str(value)


class EmergencyContact(BaseModel):
    """Emergency contact information."""

    model_config = ConfigDict(extra="ignore")

    name: str = ""
    phone: str = ""
    relationship: str = ""

    @field_validator("name", "phone", "relationship", mode="before")
    @classmethod
    def _coerce_str(cls, value: object) -> str:
        return "" if value is None else str(value)


class ApplicationRecord(BaseModel):
    """Validated application record enriched with its 1-based source line number."""

    model_config = ConfigDict(extra="ignore")

    line_number: int = 0
    application_id: str
    submitted_at: datetime
    channel: str = "unknown"
    applicant: Applicant
    guardian: Guardian | None = None
    requested_areas: list[str]
    availability: Availability = Field(default_factory=Availability)
    experience: str = ""
    project_idea: str = ""
    inductions: list[InductionRecord] = Field(default_factory=list)
    emergency_contact: EmergencyContact | None = None

    @field_validator("channel", "experience", "project_idea", mode="before")
    @classmethod
    def _coerce_optional_str(cls, value: object) -> str:
        return "" if value is None else str(value)

    @field_validator("availability", mode="before")
    @classmethod
    def _coerce_none_availability(cls, value: object) -> object:
        return {} if value is None else value

    @field_validator("inductions", mode="before")
    @classmethod
    def _coerce_none_inductions(cls, value: object) -> object:
        return [] if value is None else value


class RejectedRow(BaseModel):
    """Row written to rejected.csv."""

    line_number: int
    application_id: str
    reason: str


class SupersededRow(BaseModel):
    """Row written to superseded.csv."""

    application_id: str
    replaced_by: str


class RuleCheckRow(BaseModel):
    """Row written to rule_checks.csv."""

    application_id: str
    area_id: str
    check: RuleCheckName
    result: RuleCheckResult
    detail: str


class SuggestedArea(BaseModel):
    """Area suggestion inside a model or offline draft."""

    area_id: str
    reason: str


class EvidenceQuote(BaseModel):
    """Exact verbatim quote copied from an application field."""

    field: str
    quote: str


class DraftRecord(BaseModel):
    """Schema for one line in drafts.jsonl."""

    application_id: str
    tags: list[str] = Field(default_factory=list)
    summary: str
    suggested_areas: list[SuggestedArea] = Field(default_factory=list)
    evidence: list[EvidenceQuote] = Field(default_factory=list)
    questions_for_staff: list[str] = Field(default_factory=list)
    needs_review: bool
    review_reasons: list[str] = Field(default_factory=list)
    drafted_by: str
    model: str = ""
