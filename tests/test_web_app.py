"""Integration tests for the Brasswork staff review web app and SQLite decision store."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from fastapi.testclient import TestClient

from brasswork.cli import run_pipeline
from brasswork.web.app import create_app
from brasswork.web.db import get_decision, get_decision_history

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"


def test_web_app_shows_setup_message_when_output_missing(tmp_path: Path) -> None:
    """App loads gracefully with setup instructions when drafts.jsonl does not exist yet."""
    app = create_app(DATA_DIR, tmp_path / "empty_out")
    client = TestClient(app)

    resp = client.get("/")
    assert resp.status_code == 200
    assert "Pipeline Output Not Found" in resp.text

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["ready"] is False


def test_web_app_filtering_detail_decision_history_and_csv_export(tmp_path: Path) -> None:
    """Verify listing, filtering, draft labeling, decision history, validation, and CSV export."""
    out_dir = tmp_path / "out"
    run_pipeline(DATA_DIR, out_dir, offline=True)
    drafts_before = (out_dir / "drafts.jsonl").read_text(encoding="utf-8")

    app = create_app(DATA_DIR, out_dir)
    client = TestClient(app)

    # Health & full list
    assert client.get("/health").json() == {"status": "ok", "ready": True, "applications": 205}
    home = client.get("/")
    assert home.status_code == 200
    assert "Showing 205 of 205 applications" in home.text

    # Filters
    laser_filtered = client.get("/?area=LASER")
    assert laser_filtered.status_code == 200
    assert "APP-89616" in laser_filtered.text
    assert "Showing 1 of 205 applications" in laser_filtered.text

    search_filtered = client.get("/?q=APP-45073")
    assert "APP-45073" in search_filtered.text
    assert "Showing 1 of 205 applications" in search_filtered.text

    # Detail view
    detail = client.get("/applications/APP-45073")
    assert detail.status_code == 200
    assert "NOT a decision" in detail.text
    assert "UNCLEAR" in detail.text
    assert "Omar Khan" in detail.text

    # 404 for unknown application
    assert client.get("/applications/APP-UNKNOWN-999").status_code == 404

    # Decline without reason must fail with 400 and not persist
    bad_decline = client.post(
        "/applications/APP-45073/decision",
        data={"decision": "decline", "reason": "   ", "reviewer_notes": "note"},
    )
    assert bad_decline.status_code == 400
    assert "A reason is required when declining" in bad_decline.text
    assert get_decision(out_dir / "decisions.db", "APP-45073") is None

    # Record decision #1: ask_more_info
    r1 = client.post(
        "/applications/APP-45073/decision",
        data={"decision": "ask_more_info", "reason": "DOB vs stated_age mismatch", "reviewer_notes": "Emailed applicant"},
        follow_redirects=False,
    )
    assert r1.status_code == 303

    # Update decision #2: book_induction
    r2 = client.post(
        "/applications/APP-45073/decision",
        data={"decision": "book_induction", "reason": "Guardian verified DOB", "reviewer_notes": "Booked Mon 17:00"},
        follow_redirects=False,
    )
    assert r2.status_code == 303

    # Update decision #3: decline with reason
    r3 = client.post(
        "/applications/APP-45073/decision",
        data={"decision": "decline", "reason": "Applicant withdrew", "reviewer_notes": "Confirmed by email"},
        follow_redirects=True,
    )
    assert r3.status_code == 200
    assert "Staff decision saved" in r3.text

    # Verify history preserves all 3 changes and drafts.jsonl was never touched
    db_path = out_dir / "decisions.db"
    latest = get_decision(db_path, "APP-45073")
    assert latest is not None
    assert latest.decision == "decline"
    assert latest.reason == "Applicant withdrew"

    history = get_decision_history(db_path, "APP-45073")
    assert [h.decision for h in history] == ["decline", "book_induction", "ask_more_info"]
    assert (out_dir / "drafts.jsonl").read_text(encoding="utf-8") == drafts_before

    # Filter by decided / decline
    decided_view = client.get("/?status=decline")
    assert "Showing 1 of 205 applications" in decided_view.text
    assert "APP-45073" in decided_view.text

    # Export decisions.csv
    export_resp = client.get("/export/decisions.csv")
    assert export_resp.status_code == 200
    assert "text/csv" in export_resp.headers["content-type"]
    rows = list(csv.DictReader(io.StringIO(export_resp.text)))
    assert len(rows) == 1
    assert rows[0]["application_id"] == "APP-45073"
    assert rows[0]["decision"] == "decline"
    assert rows[0]["reason"] == "Applicant withdrew"
    assert (out_dir / "decisions.csv").is_file()
