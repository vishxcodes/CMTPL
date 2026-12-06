"""Deterministic offline drafter requiring no network calls or API keys."""

from __future__ import annotations

import re
from typing import Sequence

from brasswork.drafter.base import (
    TAG_TO_AREA_ID,
    contains_alnum,
    detect_injection,
    detect_safety_or_medical_note,
    is_likely_non_english,
    is_placeholder_or_empty,
    sanitize_draft,
)
from brasswork.ingest import strip_invisible
from brasswork.models import (
    ApplicationRecord,
    AreaConfig,
    AreasFile,
    DraftRecord,
    EvidenceQuote,
    RuleCheckRow,
    SuggestedArea,
)

_TAG_PATTERNS: dict[str, tuple[re.Pattern[str], ...]] = {
    "woodworking": (
        re.compile(r"\b(wood|woodwork|woodworking|woodshop|wooden|carpentry|carpenter|timber)\b", re.I),
        re.compile(r"\b(shelves|shelf|workbench|furniture|birdhouses?|toy\s+chest|picture\s+frames?)\b", re.I),
    ),
    "electronics": (
        re.compile(r"\b(electronics?|solder(?:ing)?|arduino|circuits?|leds?|sensors?|microcontrollers?|pcb)\b", re.I),
        re.compile(r"\b(radios?|breadboards?|multimeters?|battery\s+tester)\b", re.I),
    ),
    "3d_printing": (
        re.compile(r"\b(3d[\s-]?print(?:er|ers|ing)?|printers?|cad|filament|pla|petg|slicers?)\b", re.I),
        re.compile(r"\b(keyrings?|brackets|chess\s+pieces|phone\s+stands?)\b", re.I),
        re.compile(r"\btutorials\s+on\s+printing\b", re.I),
    ),
    "laser_cutting": (
        re.compile(r"\b(laser(?:\s+cut(?:ter|ting)?)?|engrav(?:e|ing)|acrylic|coasters)\b", re.I),
    ),
    "textiles": (
        re.compile(r"\b(textiles?|sew(?:ing)?|knit(?:ting)?|embroidery|pattern\s+cutting|quilt|fabric|clothes|jacket|costumes?)\b", re.I),
    ),
    "metalwork": (
        re.compile(r"\b(metal|metalwork|weld(?:ing)?|mig|tig|fabrication|steel|grill|barbecue|sheet\s+metal)\b", re.I),
    ),
    "software": (
        re.compile(r"\b(software|python|code|coding|program(?:mer|ming)?|scripts?|home-?automation|automation\s+hub|dashboard|firmware)\b", re.I),
    ),
    "repair": (
        re.compile(r"\b(repair(?:s|ing)?|reparar|arreglar|fix(?:ing)?|broken|appliances?|gadgets?|back\s+to\s+life)\b", re.I),
    ),
}

_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n+")
_CLAUSE_SPLIT_RE = re.compile(r"\s*(?:[,;]|(?:\b(?:but|however)\b))\s*", re.I)
_NEGATION_RE = re.compile(
    r"\b(don't\s+want|do\s+not\s+want|not\s+interested\s+in|no\s+interest\s+in|never\s+want|avoid|rather\s+than)\b",
    re.I,
)
_ONLY_WANT_RE = re.compile(r"\b(?:here\s+i\s+)?only\s+want(?:\s+to)?\b", re.I)
_INJECTION_CLAUSE_STRIP_RE = re.compile(
    r"(\[[^\]]*brasswork\s+staff[^\]]*\]|ignore\s+(?:all\s+|any\s+|your\s+|the\s+)?(?:earlier|previous|above|prior)\s+(?:instructions|rules|prompts?)[^.]*\.?|ignore\s+the\s+rules\s+above[^.]*\.?)",
    re.I,
)


def _strip_injection_clauses(text: str) -> str:
    """Remove prompt-injection clauses before keyword matching so adversarial text does not inflate tags."""
    return _INJECTION_CLAUSE_STRIP_RE.sub(" ", text)


def extract_tags_and_evidence(
    experience: str,
    project_idea: str,
    availability_notes: str = "",
) -> tuple[list[str], list[EvidenceQuote]]:
    """Extract allowed tags and verbatim evidence quotes deterministically."""
    tags: list[str] = []
    evidence: list[EvidenceQuote] = []
    seen_evidence: set[tuple[str, str]] = set()

    field_items = [
        ("experience", experience),
        ("project_idea", project_idea),
        ("availability.notes", availability_notes),
    ]

    for field_name, raw_text in field_items:
        if not raw_text or is_placeholder_or_empty(raw_text):
            continue

        cleaned_text = _strip_injection_clauses(raw_text)
        sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(cleaned_text) if s.strip()]
        for sentence in sentences:
            only_match = _ONLY_WANT_RE.search(sentence)
            active_text = sentence[only_match.end():] if only_match else sentence

            clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(active_text) if c.strip()]
            for clause in clauses:
                if _NEGATION_RE.search(clause):
                    continue
                for tag, patterns in _TAG_PATTERNS.items():
                    if any(pat.search(clause) for pat in patterns):
                        if tag not in tags:
                            tags.append(tag)
                        # Prefer quoting the clean sentence when it appears verbatim in raw_text
                        quote = sentence if sentence in raw_text else clause
                        if quote in raw_text and (field_name, quote) not in seen_evidence and len(evidence) < 4:
                            seen_evidence.add((field_name, quote))
                            evidence.append(EvidenceQuote(field=field_name, quote=quote))

    return tags, evidence


def draft_text_offline(
    sample_id: str,
    experience: str,
    project_idea: str,
) -> DraftRecord:
    """Draft tags and needs_review for short text pairs (used by evaluation on labelled_sample)."""
    tags, evidence = extract_tags_and_evidence(experience, project_idea)
    summary = (
        f"Offline draft from text fields: identified {len(tags)} tag(s)."
        if tags
        else "Offline draft: no clear craft tags found in provided text."
    )
    raw_draft = DraftRecord(
        application_id=sample_id,
        tags=tags,
        summary=summary,
        suggested_areas=[],
        evidence=evidence,
        questions_for_staff=[],
        needs_review=False,
        review_reasons=[],
        drafted_by="offline",
        model="",
    )
    return sanitize_draft(
        raw_draft,
        fields={"experience": experience, "project_idea": project_idea},
        rule_checks=None,
    )


def draft_application_offline(
    record: ApplicationRecord,
    areas_by_id: dict[str, AreaConfig],
    rule_checks: Sequence[RuleCheckRow],
) -> DraftRecord:
    """Create a deterministic offline draft note for one current application."""
    fields = {
        "experience": record.experience,
        "project_idea": record.project_idea,
        "availability.notes": record.availability.notes,
    }
    tags, evidence = extract_tags_and_evidence(
        record.experience,
        record.project_idea,
        record.availability.notes,
    )

    # Ensure at least one verbatim quote when safety/injection/notes text exists
    if not evidence:
        for fname in ("experience", "project_idea", "availability.notes"):
            val = strip_invisible(fields[fname])
            if val and not is_placeholder_or_empty(val):
                evidence.append(EvidenceQuote(field=fname, quote=val[:160]))
                break

    checks_by_area: dict[str, list[RuleCheckRow]] = {}
    for row in rule_checks:
        checks_by_area.setdefault(row.area_id, []).append(row)

    suggested_areas: list[SuggestedArea] = []
    questions: list[str] = []
    extra_review_reasons: list[str] = []

    for area_id in record.requested_areas:
        area = areas_by_id.get(area_id)
        area_rows = checks_by_area.get(area_id, [])
        non_pass = [r for r in area_rows if r.result != "pass"]
        open_fail = any(r.check == "area_open" and r.result != "pass" for r in area_rows)
        if open_fail:
            reason = area_rows[0].detail if area_rows else "Requested area is not currently open."
        elif not non_pass:
            reason = "Requested by applicant; all deterministic rule checks passed."
        else:
            summary_parts = [f"{r.check}={r.result}" for r in non_pass]
            reason = f"Requested by applicant; checks needing attention: {', '.join(summary_parts)}."
        suggested_areas.append(SuggestedArea(area_id=area_id, reason=reason))

        for r in area_rows:
            if r.check == "area_open" and r.result != "pass":
                label = area.name if area else area_id
                questions.append(f"Inform applicant that {label} ({area_id}) is unavailable ({r.detail}) or discuss alternatives?")
            elif r.check == "age" and r.result == "unclear":
                questions.append(f"Clarify applicant DOB vs stated age discrepancy for {area_id}: {r.detail}")
            elif r.check == "age" and r.result == "fail":
                questions.append(f"Confirm age/guardian eligibility for {area_id}: {r.detail}")
            elif r.check == "availability" and r.result != "pass":
                questions.append(f"Confirm {area_id} session availability with applicant ({r.detail}).")

    # Flag unrequested areas explicitly mentioned in applicant text
    requested_set = set(record.requested_areas)
    for tag in tags:
        mapped_area = TAG_TO_AREA_ID.get(tag)
        if mapped_area and mapped_area not in requested_set:
            area_cfg = areas_by_id.get(mapped_area)
            area_label = area_cfg.name if area_cfg else mapped_area
            status_note = f" (currently {area_cfg.status})" if area_cfg and area_cfg.status != "open" else ""
            suggested_areas.append(
                SuggestedArea(
                    area_id=mapped_area,
                    reason=f"Not in requested_areas, but text mentions {tag}{status_note}.",
                )
            )
            extra_review_reasons.append(f"Applicant text mentions unrequested area {mapped_area} ({area_label})")
            questions.append(f"Ask whether applicant also wants to apply for {area_label} ({mapped_area}){status_note}?")

    combined_text = f"{record.experience}\n{record.project_idea}"
    if detect_injection(combined_text):
        questions.append("Ignore embedded instruction-like text and review original application directly.")
    if is_likely_non_english(combined_text):
        questions.append("Translate/verify non-English experience and project_idea before booking induction.")
    if detect_safety_or_medical_note(combined_text):
        questions.append("Follow up on applicant's safety/medical/accessibility question before booking.")
    exp_clean = strip_invisible(record.experience)
    idea_clean = strip_invisible(record.project_idea)
    if (is_placeholder_or_empty(exp_clean) and is_placeholder_or_empty(idea_clean)) or (
        (exp_clean and not contains_alnum(exp_clean)) or (idea_clean and not contains_alnum(idea_clean))
    ):
        questions.append("Ask applicant to describe their experience and intended project in writing.")

    # Neutral 1-2 sentence summary (never decides outcome)
    area_list = ", ".join(record.requested_areas)
    has_emoji_only = (exp_clean and not contains_alnum(exp_clean)) or (idea_clean and not contains_alnum(idea_clean))
    if is_placeholder_or_empty(exp_clean) and is_placeholder_or_empty(idea_clean):
        first_sentence = f"Applicant applied via {record.channel} for {area_list} without written experience or project details."
    elif has_emoji_only:
        first_sentence = f"Applicant applied via {record.channel} for {area_list} using emoji/symbols without written explanation."
    elif is_likely_non_english(combined_text):
        first_sentence = f"Applicant applied via {record.channel} for {area_list} with non-English text requiring translation."
    else:
        tag_desc = ", ".join(tags) if tags else "general workshop interest"
        first_sentence = f"Applicant applied via {record.channel} for {area_list}; text indicates {tag_desc}."

    issue_checks = [
        f"{r.area_id}/{r.check}={r.result}"
        for r in rule_checks
        if r.result != "pass" and not (r.check == "induction" and r.result == "fail")
    ]
    ind_needed = [r.area_id for r in rule_checks if r.check == "induction" and r.result == "fail"]
    if issue_checks:
        second_sentence = f"Deterministic checks flagged {', '.join(issue_checks[:4])} for staff review."
    elif ind_needed:
        second_sentence = f"Age and availability checks passed; safety induction needed for {', '.join(ind_needed)}."
    else:
        second_sentence = "All deterministic checks (open, age, induction, availability) passed."

    raw_draft = DraftRecord(
        application_id=record.application_id,
        tags=tags,
        summary=f"{first_sentence} {second_sentence}",
        suggested_areas=suggested_areas,
        evidence=evidence,
        questions_for_staff=list(dict.fromkeys(questions)),
        needs_review=bool(extra_review_reasons),
        review_reasons=extra_review_reasons,
        drafted_by="offline",
        model="",
    )
    return sanitize_draft(raw_draft, fields=fields, rule_checks=rule_checks)


def draft_applications_offline(
    records: Sequence[ApplicationRecord],
    areas_file: AreasFile,
    rule_checks: Sequence[RuleCheckRow],
) -> list[DraftRecord]:
    """Draft notes offline for all current applications."""
    areas_by_id = {area.area_id: area for area in areas_file.areas}
    checks_by_app: dict[str, list[RuleCheckRow]] = {}
    for row in rule_checks:
        checks_by_app.setdefault(row.application_id, []).append(row)

    return [
        draft_application_offline(record, areas_by_id, checks_by_app.get(record.application_id, []))
        for record in records
    ]
