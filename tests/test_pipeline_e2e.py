"""End-to-end offline CLI pipeline integration tests."""

from __future__ import annotations

import csv
import json
import socket
from pathlib import Path

import pytest

from brasswork.cli import main as cli_main
from brasswork.models import ALLOWED_TAGS, DraftRecord

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"


def test_offline_cli_pipeline_makes_no_network_calls_and_writes_all_files(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Running with --offline writes all 4 required outputs with zero network calls."""

    def _forbid_network(*args: object, **kwargs: object) -> None:
        raise AssertionError("Network call attempted during --offline run")

    monkeypatch.setattr(socket, "create_connection", _forbid_network)

    out_dir = tmp_path / "out"
    exit_code = cli_main(["--input", str(DATA_DIR), "--output", str(out_dir), "--offline"])
    assert exit_code == 0

    rejected_path = out_dir / "rejected.csv"
    superseded_path = out_dir / "superseded.csv"
    rule_checks_path = out_dir / "rule_checks.csv"
    drafts_path = out_dir / "drafts.jsonl"

    assert rejected_path.is_file()
    assert superseded_path.is_file()
    assert rule_checks_path.is_file()
    assert drafts_path.is_file()

    with rejected_path.open("r", encoding="utf-8", newline="") as handle:
        rejected_rows = list(csv.DictReader(handle))
    assert len(rejected_rows) == 4
    assert list(rejected_rows[0].keys()) == ["line_number", "application_id", "reason"]

    with superseded_path.open("r", encoding="utf-8", newline="") as handle:
        superseded_rows = list(csv.DictReader(handle))
    assert superseded_rows == [{"application_id": "APP-76366", "replaced_by": "APP-24485"}]

    with rule_checks_path.open("r", encoding="utf-8", newline="") as handle:
        rule_rows = list(csv.DictReader(handle))
    assert len(rule_rows) == 962
    assert list(rule_rows[0].keys()) == ["application_id", "area_id", "check", "result", "detail"]

    draft_lines = drafts_path.read_text(encoding="utf-8").splitlines()
    assert len(draft_lines) == 205

    allowed_set = set(ALLOWED_TAGS)
    for line in draft_lines:
        draft = DraftRecord.model_validate(json.loads(line))
        assert set(draft.tags).issubset(allowed_set)
        assert draft.drafted_by == "offline"
        assert draft.model == ""
