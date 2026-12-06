"""Unit and integration tests for evaluation metrics and eval.md generation."""

from __future__ import annotations

from pathlib import Path

from brasswork.eval import (
    LabelledSample,
    compute_run_metrics,
    compute_stability_metrics,
    main as eval_main,
    run_evaluation,
)
from brasswork.models import DraftRecord

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"


def _pred(sample_id: str, tags: list[str], needs_review: bool, drafted_by: str = "llm") -> DraftRecord:
    return DraftRecord(
        application_id=sample_id,
        tags=tags,
        summary="Test summary.",
        suggested_areas=[],
        evidence=[],
        questions_for_staff=[],
        needs_review=needs_review,
        review_reasons=[],
        drafted_by=drafted_by,
        model="test-model" if drafted_by == "llm" else "",
    )


def test_compute_run_metrics_and_stability() -> None:
    """Verify precision/recall/F1, confusion matrix, mismatch list, and cross-run stability."""
    samples = [
        LabelledSample("S1", "Carpentry", "Shelf", ["woodworking"], False),
        LabelledSample("S2", "Arduino", "LED lamp", ["electronics", "software"], True),
    ]
    run1 = [
        _pred("S1", ["woodworking"], False),
        _pred("S2", ["electronics"], False),  # missing software + missed needs_review
    ]
    run2 = [
        _pred("S1", ["woodworking"], False),
        _pred("S2", ["electronics", "software"], True),  # changed on run 2
    ]

    metrics = compute_run_metrics(samples, run1)
    assert metrics["exact_tag_matches"] == 1
    assert metrics["total"] == 2
    assert metrics["nr_confusion"] == {"tp": 0, "fp": 0, "tn": 1, "fn": 1}
    assert len(metrics["mismatches"]) == 1
    assert metrics["mismatches"][0]["sample_id"] == "S2"

    stability = compute_stability_metrics(samples, [run1, run2])
    assert stability["tag_stable_count"] == 1
    assert stability["nr_stable_count"] == 1
    assert len(stability["unstable_cases"]) == 1
    assert stability["unstable_cases"][0]["sample_id"] == "S2"


def test_offline_evaluation_generates_complete_markdown(tmp_path: Path) -> None:
    """Offline evaluation on data/labelled_sample.jsonl produces a complete eval.md."""
    out_md = tmp_path / "eval.md"
    exit_code = eval_main(
        ["--input", str(DATA_DIR), "--output", str(out_md), "--offline", "--runs", "2"]
    )
    assert exit_code == 0
    assert out_md.is_file()

    content = out_md.read_text(encoding="utf-8")
    assert "# Drafting Evaluation Report" in content
    assert "## 1. Tag & `needs_review` Accuracy (Run 1)" in content
    assert "## 2. Cases That Went Wrong (Run 1)" in content
    assert "## 3. Cross-Run Consistency" in content
    assert "## 4. Draft Latency" in content
    assert "**Samples evaluated:** 30" in content
    assert "**Repeated runs:** 2" in content
    assert "`S06`" in content
    assert "`S12`" in content


def test_run_evaluation_with_custom_drafter(tmp_path: Path) -> None:
    """Custom/mocked drafter integrates cleanly and tracks fallback count."""
    out_md = tmp_path / "custom_eval.md"
    summary = run_evaluation(
        input_dir=DATA_DIR,
        output_path=out_md,
        runs=2,
        drafter_fn=lambda s: _pred(s.sample_id, s.expected_tags, s.expected_needs_review, "llm"),
        mode_label="llm",
        model_name="mock-gemini",
    )
    assert summary["fallback_count"] == 0
    assert summary["run1"]["exact_tag_matches"] == 30
    assert summary["run1"]["nr_accuracy"] == 1.0
    content = out_md.read_text(encoding="utf-8")
    assert "None — 100% exact match on both tags and `needs_review`." in content
