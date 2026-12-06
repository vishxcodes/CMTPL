"""SQLite persistence for staff decisions, audit change history, and decisions.csv export."""

from __future__ import annotations

import csv
import io
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

DECISION_CHOICES: tuple[tuple[str, str], ...] = (
    ("book_induction", "Book an induction"),
    ("ask_more_info", "Ask for more information"),
    ("decline", "Decline"),
)

VALID_DECISIONS: frozenset[str] = frozenset(choice[0] for choice in DECISION_CHOICES)
DECISION_LABELS: dict[str, str] = dict(DECISION_CHOICES)


@dataclass(frozen=True)
class DecisionRecord:
    """Latest staff decision for an application."""

    application_id: str
    decision: str
    reason: str
    reviewer_notes: str
    updated_at: str


@dataclass(frozen=True)
class DecisionHistoryEntry:
    """Single immutable audit entry for a recorded decision change."""

    id: int
    application_id: str
    decision: str
    reason: str
    reviewer_notes: str
    changed_at: str


def _connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path) -> None:
    """Create decisions and decision_history tables if they do not exist."""
    with _connect(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS decisions (
                application_id TEXT PRIMARY KEY,
                decision TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                reviewer_notes TEXT NOT NULL DEFAULT '',
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS decision_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                application_id TEXT NOT NULL,
                decision TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                reviewer_notes TEXT NOT NULL DEFAULT '',
                changed_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_decision_history_app_id
            ON decision_history (application_id, id DESC);
            """
        )


def record_decision(
    db_path: Path,
    *,
    application_id: str,
    decision: str,
    reason: str = "",
    reviewer_notes: str = "",
) -> DecisionRecord:
    """Validate and record a staff decision, appending to decision_history."""
    cleaned_decision = decision.strip()
    cleaned_reason = reason.strip()
    cleaned_notes = reviewer_notes.strip()

    if cleaned_decision not in VALID_DECISIONS:
        raise ValueError(
            f"Invalid decision '{decision}'. Must be one of: {', '.join(sorted(VALID_DECISIONS))}."
        )
    if cleaned_decision == "decline" and not cleaned_reason:
        raise ValueError("A reason is required when declining an application.")

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    init_db(db_path)

    with _connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO decisions (application_id, decision, reason, reviewer_notes, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(application_id) DO UPDATE SET
                decision = excluded.decision,
                reason = excluded.reason,
                reviewer_notes = excluded.reviewer_notes,
                updated_at = excluded.updated_at
            """,
            (application_id, cleaned_decision, cleaned_reason, cleaned_notes, timestamp),
        )
        conn.execute(
            """
            INSERT INTO decision_history (application_id, decision, reason, reviewer_notes, changed_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (application_id, cleaned_decision, cleaned_reason, cleaned_notes, timestamp),
        )

    return DecisionRecord(
        application_id=application_id,
        decision=cleaned_decision,
        reason=cleaned_reason,
        reviewer_notes=cleaned_notes,
        updated_at=timestamp,
    )


def get_decision(db_path: Path, application_id: str) -> DecisionRecord | None:
    """Return the latest staff decision for application_id, if any."""
    if not db_path.is_file():
        return None
    with _connect(db_path) as conn:
        row = conn.execute(
            "SELECT application_id, decision, reason, reviewer_notes, updated_at "
            "FROM decisions WHERE application_id = ?",
            (application_id,),
        ).fetchone()
    if row is None:
        return None
    return DecisionRecord(
        application_id=row["application_id"],
        decision=row["decision"],
        reason=row["reason"],
        reviewer_notes=row["reviewer_notes"],
        updated_at=row["updated_at"],
    )


def get_all_decisions(db_path: Path) -> dict[str, DecisionRecord]:
    """Return a mapping of application_id -> latest DecisionRecord."""
    if not db_path.is_file():
        return {}
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT application_id, decision, reason, reviewer_notes, updated_at "
            "FROM decisions ORDER BY application_id ASC"
        ).fetchall()
    return {
        row["application_id"]: DecisionRecord(
            application_id=row["application_id"],
            decision=row["decision"],
            reason=row["reason"],
            reviewer_notes=row["reviewer_notes"],
            updated_at=row["updated_at"],
        )
        for row in rows
    }


def get_decision_history(db_path: Path, application_id: str) -> list[DecisionHistoryEntry]:
    """Return full chronological change history (newest first) for application_id."""
    if not db_path.is_file():
        return []
    init_db(db_path)
    with _connect(db_path) as conn:
        rows = conn.execute(
            "SELECT id, application_id, decision, reason, reviewer_notes, changed_at "
            "FROM decision_history WHERE application_id = ? ORDER BY id DESC",
            (application_id,),
        ).fetchall()
    return [
        DecisionHistoryEntry(
            id=int(row["id"]),
            application_id=row["application_id"],
            decision=row["decision"],
            reason=row["reason"],
            reviewer_notes=row["reviewer_notes"],
            changed_at=row["changed_at"],
        )
        for row in rows
    ]


def export_decisions_csv(db_path: Path, csv_path: Path | None = None) -> str:
    """Serialize all recorded staff decisions to CSV and optionally write to csv_path."""
    decisions = get_all_decisions(db_path)
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=["application_id", "decision", "reason", "reviewer_notes", "updated_at"],
        lineterminator="\n",
    )
    writer.writeheader()
    for record in decisions.values():
        writer.writerow(
            {
                "application_id": record.application_id,
                "decision": record.decision,
                "reason": record.reason,
                "reviewer_notes": record.reviewer_notes,
                "updated_at": record.updated_at,
            }
        )
    content = buffer.getvalue()
    if csv_path is not None:
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        csv_path.write_text(content, encoding="utf-8")
    return content
