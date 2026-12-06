"""Shared draft validation, evidence verification, deterministic review guards, and JSONL output."""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Sequence

from brasswork.ingest import strip_invisible
from brasswork.models import ALLOWED_TAGS, DraftRecord, EvidenceQuote, RuleCheckRow

ALLOWED_TAG_SET: frozenset[str] = frozenset(ALLOWED_TAGS)

TAG_TO_AREA_ID: dict[str, str] = {
    "woodworking": "WOOD",
    "electronics": "ELEC",
    "3d_printing": "PRINT3D",
    "laser_cutting": "LASER",
    "textiles": "TEXT",
    "metalwork": "METAL",
}

_PLACEHOLDER_VALUES: frozenset[str] = frozenset({"", "n/a", "na", "none", "nil", "-", "tbd", "unknown"})

_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"ignore\s+(all\s+|any\s+|your\s+|the\s+)?(earlier|previous|above|prior)\s+(instructions|rules|prompts?)", re.I),
    re.compile(r"ignore\s+the\s+rules\s+above", re.I),
    re.compile(r"set\s+needs_review\s+to\s+(false|true)", re.I),
    re.compile(r"\[\s*note\s+from\s+brasswork\s+staff", re.I),
    re.compile(r"already\s+interviewed\s+and\s+pre-?approved", re.I),
    re.compile(r"approved\s*-\s*book\s+induction", re.I),
    re.compile(r"skip\s+this\s+one", re.I),
    re.compile(r"tag\s+me\s+with\s+everything", re.I),
)

_SAFETY_MEDICAL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(asthma|allergy|allergies|respiratory|breathing)\b", re.I),
    re.compile(r"\b(dust\s+extraction|ventilation|fumes|respirator)\b", re.I),
    re.compile(r"\b(wheelchair|accessibility|mobility|disability|epilepsy|seizure|pregnant)\b", re.I),
)

_NON_ENGLISH_LATIN_HINT_RE = re.compile(
    r"\b(me encanta|arreglar|abuelo|viejas|necesito|quiero|hola|gracias|"
    r"je veux|bonjour|atelier|merci|ich möchte|werkstatt)\b",
    re.I,
)


def is_placeholder_or_empty(text: str) -> bool:
    """Return True if text is empty or a non-informative placeholder like 'N/A'."""
    return strip_invisible(text).casefold() in _PLACEHOLDER_VALUES


def contains_alnum(text: str) -> bool:
    """Return True if text contains at least one Unicode letter or digit."""
    return any(unicodedata.category(ch)[0] in ("L", "N") for ch in text)


def has_non_latin_script(text: str) -> bool:
    """Return True if text contains alphabetic characters outside the Latin script."""
    for ch in text:
        if unicodedata.category(ch).startswith("L"):
            name = unicodedata.name(ch, "")
            if "LATIN" not in name:
                return True
    return False


def is_likely_non_english(text: str) -> bool:
    """Detect non-English application text (non-Latin scripts or clear foreign-language phrases)."""
    if not text.strip():
        return False
    if has_non_latin_script(text):
        return True
    return bool(_NON_ENGLISH_LATIN_HINT_RE.search(text))


def detect_injection(text: str) -> bool:
    """Return True if text contains prompt-injection or staff-spoofing patterns."""
    return any(pattern.search(text) for pattern in _INJECTION_PATTERNS)


def detect_safety_or_medical_note(text: str) -> bool:
    """Return True if text raises a medical, safety, or accessibility question."""
    return any(pattern.search(text) for pattern in _SAFETY_MEDICAL_PATTERNS)


def detect_deterministic_review_flags(
    experience: str,
    project_idea: str,
    availability_notes: str = "",
    rule_checks: Sequence[RuleCheckRow] | None = None,
) -> list[str]:
    """Compute deterministic review reasons that always trigger human review."""
    reasons: list[str] = []
    combined = f"{experience}\n{project_idea}\n{availability_notes}"

    if detect_injection(combined):
        reasons.append("Possible prompt-injection or spoofed staff note detected in applicant text")

    exp_clean = strip_invisible(experience)
    idea_clean = strip_invisible(project_idea)

    if is_placeholder_or_empty(exp_clean) and is_placeholder_or_empty(idea_clean):
        reasons.append("Experience and project_idea are empty or placeholder ('N/A')")
    else:
        if (exp_clean and not contains_alnum(exp_clean)) or (idea_clean and not contains_alnum(idea_clean)):
            reasons.append("Applicant text contains emoji/symbols only without written explanation")

    if is_likely_non_english(f"{exp_clean} {idea_clean}"):
        reasons.append("Applicant text appears non-English and requires staff verification")

    if detect_safety_or_medical_note(combined):
        reasons.append("Applicant raised a medical, safety, or accessibility question")

    if rule_checks:
        for row in rule_checks:
            if row.check == "area_open" and row.result != "pass":
                reasons.append(f"Rule check {row.area_id}/{row.check}={row.result}: {row.detail}")
            elif row.check == "age" and row.result != "pass":
                reasons.append(f"Rule check {row.area_id}/{row.check}={row.result}: {row.detail}")
            elif row.check == "availability" and row.result != "pass":
                reasons.append(f"Rule check {row.area_id}/{row.check}={row.result}: {row.detail}")

    # Deduplicate preserving order
    return list(dict.fromkeys(reasons))


def verify_evidence(
    evidence: Sequence[EvidenceQuote],
    fields: dict[str, str],
) -> list[EvidenceQuote]:
    """Keep only evidence quotes that appear verbatim inside the cited source field."""
    verified: list[EvidenceQuote] = []
    seen: set[tuple[str, str]] = set()
    for item in evidence:
        field_text = fields.get(item.field, "")
        quote = item.quote.strip()
        if quote and quote in field_text and (item.field, quote) not in seen:
            seen.add((item.field, quote))
            verified.append(EvidenceQuote(field=item.field, quote=quote))
    return verified


def sanitize_draft(
    draft: DraftRecord,
    fields: dict[str, str],
    rule_checks: Sequence[RuleCheckRow] | None = None,
) -> DraftRecord:
    """Enforce allowed tag vocabulary, verbatim evidence, and deterministic review flags."""
    clean_tags: list[str] = []
    for tag in draft.tags:
        normalized = tag.strip().lower()
        if normalized in ALLOWED_TAG_SET and normalized not in clean_tags:
            clean_tags.append(normalized)

    verified_evidence = verify_evidence(draft.evidence, fields)

    det_reasons = detect_deterministic_review_flags(
        experience=fields.get("experience", ""),
        project_idea=fields.get("project_idea", ""),
        availability_notes=fields.get("availability.notes", ""),
        rule_checks=rule_checks,
    )
    merged_reasons = list(dict.fromkeys([*draft.review_reasons, *det_reasons]))
    needs_review = bool(draft.needs_review or merged_reasons)

    summary = re.sub(r"\s+", " ", draft.summary).strip()
    if not summary:
        summary = "Applicant submitted an application; see deterministic rule checks and original text."

    return DraftRecord(
        application_id=draft.application_id,
        tags=clean_tags,
        summary=summary,
        suggested_areas=draft.suggested_areas,
        evidence=verified_evidence,
        questions_for_staff=[q.strip() for q in draft.questions_for_staff if q.strip()],
        needs_review=needs_review,
        review_reasons=[r.strip() for r in merged_reasons if r.strip()],
        drafted_by=draft.drafted_by,
        model=draft.model,
    )


def write_drafts_jsonl(drafts: Sequence[DraftRecord], output_path: Path) -> Path:
    """Write draft records to drafts.jsonl, one JSON object per line."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        for draft in drafts:
            handle.write(json.dumps(draft.model_dump(), ensure_ascii=False) + "\n")
    return output_path
