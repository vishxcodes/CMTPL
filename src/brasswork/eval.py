"""Evaluation script measuring drafting accuracy, consistency, and latency on labelled_sample.jsonl."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Sequence

import httpx

from brasswork.config import load_llm_config
from brasswork.drafter.llm import draft_text_llm
from brasswork.drafter.offline import draft_text_offline
from brasswork.models import ALLOWED_TAGS, DraftRecord


@dataclass(frozen=True)
class LabelledSample:
    """Single gold-labelled example from labelled_sample.jsonl."""

    sample_id: str
    experience: str
    project_idea: str
    expected_tags: list[str]
    expected_needs_review: bool


DrafterFn = Callable[[LabelledSample], DraftRecord]
EvalProgressFn = Callable[[int, int, int, int, DraftRecord, float], None]


def load_labelled_sample(path: Path) -> list[LabelledSample]:
    """Load labelled_sample.jsonl records."""
    samples: list[LabelledSample] = []
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        obj = json.loads(line)
        samples.append(
            LabelledSample(
                sample_id=str(obj["sample_id"]),
                experience=str(obj.get("experience", "")),
                project_idea=str(obj.get("project_idea", "")),
                expected_tags=[str(t) for t in obj.get("expected_tags", [])],
                expected_needs_review=bool(obj["expected_needs_review"]),
            )
        )
    return samples


def _safe_div(num: float, den: float) -> float:
    return num / den if den > 0 else 0.0


def _prf1(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precision = _safe_div(tp, tp + fp)
    recall = _safe_div(tp, tp + fn)
    f1 = _safe_div(2 * precision * recall, precision + recall)
    return precision, recall, f1


def _percentile(sorted_vals: Sequence[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    rank = (pct / 100.0) * (len(sorted_vals) - 1)
    lo = math.floor(rank)
    hi = math.ceil(rank)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (rank - lo)


def compute_run_metrics(
    samples: Sequence[LabelledSample],
    predictions: Sequence[DraftRecord],
) -> dict[str, object]:
    """Compute tag matching, needs_review classification, and error cases for one run."""
    total = len(samples)
    exact_tag_matches = 0
    jaccard_sum = 0.0

    tag_counts: dict[str, dict[str, int]] = {
        tag: {"tp": 0, "fp": 0, "fn": 0, "support": 0} for tag in ALLOWED_TAGS
    }

    nr_tp = nr_fp = nr_tn = nr_fn = 0
    mismatches: list[dict[str, object]] = []

    for sample, pred in zip(samples, predictions, strict=True):
        exp_set = set(sample.expected_tags)
        pred_set = set(pred.tags)

        if exp_set == pred_set:
            exact_tag_matches += 1

        union = exp_set | pred_set
        jaccard_sum += (len(exp_set & pred_set) / len(union)) if union else 1.0

        for tag in ALLOWED_TAGS:
            in_exp = tag in exp_set
            in_pred = tag in pred_set
            if in_exp:
                tag_counts[tag]["support"] += 1
            if in_exp and in_pred:
                tag_counts[tag]["tp"] += 1
            elif not in_exp and in_pred:
                tag_counts[tag]["fp"] += 1
            elif in_exp and not in_pred:
                tag_counts[tag]["fn"] += 1

        exp_nr = sample.expected_needs_review
        pred_nr = pred.needs_review
        if exp_nr and pred_nr:
            nr_tp += 1
        elif not exp_nr and pred_nr:
            nr_fp += 1
        elif not exp_nr and not pred_nr:
            nr_tn += 1
        else:
            nr_fn += 1

        if exp_set != pred_set or exp_nr != pred_nr:
            mismatches.append(
                {
                    "sample_id": sample.sample_id,
                    "expected_tags": sorted(exp_set),
                    "predicted_tags": sorted(pred_set),
                    "expected_needs_review": exp_nr,
                    "predicted_needs_review": pred_nr,
                    "experience": sample.experience,
                    "project_idea": sample.project_idea,
                    "drafted_by": pred.drafted_by,
                }
            )

    micro_tp = sum(c["tp"] for c in tag_counts.values())
    micro_fp = sum(c["fp"] for c in tag_counts.values())
    micro_fn = sum(c["fn"] for c in tag_counts.values())
    micro_p, micro_r, micro_f1 = _prf1(micro_tp, micro_fp, micro_fn)

    per_tag: dict[str, dict[str, float | int]] = {}
    supported_f1s: list[float] = []
    supported_ps: list[float] = []
    supported_rs: list[float] = []
    for tag, counts in tag_counts.items():
        p, r, f1 = _prf1(counts["tp"], counts["fp"], counts["fn"])
        per_tag[tag] = {**counts, "precision": p, "recall": r, "f1": f1}
        if counts["support"] > 0 or (counts["tp"] + counts["fp"]) > 0:
            supported_ps.append(p)
            supported_rs.append(r)
            supported_f1s.append(f1)

    nr_acc = _safe_div(nr_tp + nr_tn, total)
    nr_p, nr_r, nr_f1 = _prf1(nr_tp, nr_fp, nr_fn)

    return {
        "total": total,
        "exact_tag_matches": exact_tag_matches,
        "exact_tag_rate": _safe_div(exact_tag_matches, total),
        "mean_jaccard": _safe_div(jaccard_sum, total),
        "micro_precision": micro_p,
        "micro_recall": micro_r,
        "micro_f1": micro_f1,
        "macro_precision": statistics.fmean(supported_ps) if supported_ps else 0.0,
        "macro_recall": statistics.fmean(supported_rs) if supported_rs else 0.0,
        "macro_f1": statistics.fmean(supported_f1s) if supported_f1s else 0.0,
        "per_tag": per_tag,
        "nr_accuracy": nr_acc,
        "nr_precision": nr_p,
        "nr_recall": nr_r,
        "nr_f1": nr_f1,
        "nr_confusion": {"tp": nr_tp, "fp": nr_fp, "tn": nr_tn, "fn": nr_fn},
        "mismatches": mismatches,
    }


def compute_stability_metrics(
    samples: Sequence[LabelledSample],
    runs_predictions: Sequence[Sequence[DraftRecord]],
) -> dict[str, object]:
    """Measure output consistency across repeated runs."""
    num_runs = len(runs_predictions)
    total = len(samples)
    if num_runs == 0 or total == 0:
        return {
            "num_runs": num_runs,
            "tag_stable_count": 0,
            "tag_stable_rate": 0.0,
            "nr_stable_count": 0,
            "nr_stable_rate": 0.0,
            "unstable_cases": [],
        }

    tag_stable_count = 0
    nr_stable_count = 0
    unstable_cases: list[dict[str, object]] = []

    for idx, sample in enumerate(samples):
        tag_sets = [frozenset(run[idx].tags) for run in runs_predictions]
        nr_vals = [run[idx].needs_review for run in runs_predictions]
        tags_consistent = len(set(tag_sets)) == 1
        nr_consistent = len(set(nr_vals)) == 1
        if tags_consistent:
            tag_stable_count += 1
        if nr_consistent:
            nr_stable_count += 1
        if not tags_consistent or not nr_consistent:
            unstable_cases.append(
                {
                    "sample_id": sample.sample_id,
                    "tags_per_run": [sorted(ts) for ts in tag_sets],
                    "needs_review_per_run": nr_vals,
                }
            )

    return {
        "num_runs": num_runs,
        "tag_stable_count": tag_stable_count,
        "tag_stable_rate": _safe_div(tag_stable_count, total),
        "nr_stable_count": nr_stable_count,
        "nr_stable_rate": _safe_div(nr_stable_count, total),
        "unstable_cases": unstable_cases,
    }


def render_eval_markdown(
    *,
    mode_label: str,
    model_name: str,
    samples: Sequence[LabelledSample],
    run_metrics_list: Sequence[dict[str, object]],
    stability: dict[str, object],
    latencies_ms: Sequence[float],
    total_wall_seconds: float,
    fallback_count: int,
) -> str:
    """Render a complete, machine-generated markdown evaluation report."""
    primary = run_metrics_list[0]
    sorted_lat = sorted(latencies_ms)
    mean_ms = statistics.fmean(sorted_lat) if sorted_lat else 0.0
    median_ms = statistics.median(sorted_lat) if sorted_lat else 0.0
    p95_ms = _percentile(sorted_lat, 95.0)
    min_ms = sorted_lat[0] if sorted_lat else 0.0
    max_ms = sorted_lat[-1] if sorted_lat else 0.0

    exact_rates = [float(m["exact_tag_rate"]) for m in run_metrics_list]
    micro_f1s = [float(m["micro_f1"]) for m in run_metrics_list]
    nr_accs = [float(m["nr_accuracy"]) for m in run_metrics_list]

    lines: list[str] = [
        "# Drafting Evaluation Report",
        "",
        f"- **Generated at (UTC):** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}",
        f"- **Mode:** `{mode_label}`",
        f"- **Model:** `{model_name or 'N/A (offline)'}`",
        f"- **Samples evaluated:** {len(samples)}",
        f"- **Repeated runs:** {len(run_metrics_list)}",
        f"- **Fallback calls:** {fallback_count} / {len(samples) * len(run_metrics_list)}",
        "",
        "## 1. Tag & `needs_review` Accuracy (Run 1)",
        "",
        "### Tag Matching",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Exact tag-set match | {primary['exact_tag_matches']}/{primary['total']} ({primary['exact_tag_rate']:.1%}) |",
        f"| Mean Jaccard similarity | {primary['mean_jaccard']:.3f} |",
        f"| Micro Precision / Recall / F1 | {primary['micro_precision']:.3f} / {primary['micro_recall']:.3f} / {primary['micro_f1']:.3f} |",
        f"| Macro Precision / Recall / F1 (active tags) | {primary['macro_precision']:.3f} / {primary['macro_recall']:.3f} / {primary['macro_f1']:.3f} |",
        "",
        "### Per-Tag Breakdown (Run 1)",
        "",
        "| Tag | Support | TP | FP | FN | Precision | Recall | F1 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]

    per_tag: dict[str, dict[str, float | int]] = primary["per_tag"]  # type: ignore[assignment]
    for tag in ALLOWED_TAGS:
        stats = per_tag[tag]
        lines.append(
            f"| `{tag}` | {stats['support']} | {stats['tp']} | {stats['fp']} | {stats['fn']} "
            f"| {stats['precision']:.3f} | {stats['recall']:.3f} | {stats['f1']:.3f} |"
        )

    cm: dict[str, int] = primary["nr_confusion"]  # type: ignore[assignment]
    lines.extend(
        [
            "",
            "### `needs_review` (\"Needs a Person\") Classification (Run 1)",
            "",
            "| Metric | Value |",
            "|---|---:|",
            f"| Accuracy | {cm['tp'] + cm['tn']}/{primary['total']} ({primary['nr_accuracy']:.1%}) |",
            f"| Precision | {primary['nr_precision']:.3f} |",
            f"| Recall | {primary['nr_recall']:.3f} |",
            f"| F1 | {primary['nr_f1']:.3f} |",
            f"| Confusion Matrix (TP / FP / TN / FN) | {cm['tp']} / {cm['fp']} / {cm['tn']} / {cm['fn']} |",
            "",
            "## 2. Cases That Went Wrong (Run 1)",
            "",
        ]
    )

    mismatches: list[dict[str, object]] = primary["mismatches"]  # type: ignore[assignment]
    if not mismatches:
        lines.append("None — 100% exact match on both tags and `needs_review`.")
    else:
        lines.extend(
            [
                "| Sample | Expected Tags | Predicted Tags | Exp Review | Pred Review | Text Snippet |",
                "|---|---|---|---:|---:|---|",
            ]
        )
        for m in mismatches:
            snippet = f"{m['experience']} | {m['project_idea']}".replace("|", "/").replace("\n", " ").strip()
            if len(snippet) > 90:
                snippet = snippet[:87] + "..."
            lines.append(
                f"| `{m['sample_id']}` | `{m['expected_tags']}` | `{m['predicted_tags']}` "
                f"| `{m['expected_needs_review']}` | `{m['predicted_needs_review']}` | {snippet} |"
            )

    lines.extend(
        [
            "",
            "## 3. Cross-Run Consistency",
            "",
            "| Metric | Value |",
            "|---|---:|",
            f"| Identical tag set across all {stability['num_runs']} runs | {stability['tag_stable_count']}/{primary['total']} ({stability['tag_stable_rate']:.1%}) |",
            f"| Identical `needs_review` across all {stability['num_runs']} runs | {stability['nr_stable_count']}/{primary['total']} ({stability['nr_stable_rate']:.1%}) |",
            f"| Exact tag-match range (min–max) | {min(exact_rates):.1%} – {max(exact_rates):.1%} |",
            f"| Micro-F1 range (min–max) | {min(micro_f1s):.3f} – {max(micro_f1s):.3f} |",
            f"| `needs_review` accuracy range (min–max) | {min(nr_accs):.1%} – {max(nr_accs):.1%} |",
            "",
        ]
    )

    unstable: list[dict[str, object]] = stability["unstable_cases"]  # type: ignore[assignment]
    if not unstable:
        lines.append("No samples changed tags or `needs_review` across repeated runs.")
    else:
        lines.extend(
            [
                "| Sample | Tags Across Runs | `needs_review` Across Runs |",
                "|---|---|---|",
            ]
        )
        for item in unstable:
            lines.append(
                f"| `{item['sample_id']}` | `{item['tags_per_run']}` | `{item['needs_review_per_run']}` |"
            )

    lines.extend(
        [
            "",
            "## 4. Draft Latency",
            "",
            "| Metric | Value |",
            "|---|---:|",
            f"| Total drafts timed | {len(sorted_lat)} |",
            f"| Mean per draft | {mean_ms:.1f} ms ({mean_ms / 1000.0:.3f} s) |",
            f"| Median (p50) | {median_ms:.1f} ms ({median_ms / 1000.0:.3f} s) |",
            f"| p95 | {p95_ms:.1f} ms ({p95_ms / 1000.0:.3f} s) |",
            f"| Min / Max | {min_ms:.1f} ms / {max_ms:.1f} ms |",
            f"| Total evaluation wall time | {total_wall_seconds:.2f} s |",
            "",
        ]
    )
    return "\n".join(lines)


def run_evaluation(
    *,
    input_dir: Path,
    output_path: Path,
    offline: bool = False,
    runs: int = 3,
    drafter_fn: DrafterFn | None = None,
    mode_label: str | None = None,
    model_name: str | None = None,
    progress_callback: EvalProgressFn | None = None,
) -> dict[str, object]:
    """Execute evaluation on labelled_sample.jsonl and write markdown report."""
    if runs < 1:
        raise ValueError("--runs must be >= 1")

    sample_path = input_dir / "labelled_sample.jsonl"
    if not sample_path.is_file():
        raise FileNotFoundError(f"Missing input file: {sample_path}")

    samples = load_labelled_sample(sample_path)
    if not samples:
        raise ValueError(f"No samples found in {sample_path}")

    http_client: httpx.Client | None = None
    resolved_mode = mode_label or ("offline" if offline else "llm")
    resolved_model = model_name or ""

    if drafter_fn is None:
        if offline:
            drafter_fn = lambda s: draft_text_offline(s.sample_id, s.experience, s.project_idea)
        else:
            config = load_llm_config()
            resolved_model = config.model
            http_client = httpx.Client(timeout=45.0)
            drafter_fn = lambda s: draft_text_llm(
                s.sample_id,
                s.experience,
                s.project_idea,
                config,
                client=http_client,
            )

    runs_predictions: list[list[DraftRecord]] = []
    latencies_ms: list[float] = []
    fallback_count = 0
    wall_start = time.perf_counter()

    try:
        for run_idx in range(1, runs + 1):
            run_preds: list[DraftRecord] = []
            for sample_idx, sample in enumerate(samples, start=1):
                t0 = time.perf_counter()
                pred = drafter_fn(sample)
                dt_ms = (time.perf_counter() - t0) * 1000.0
                latencies_ms.append(dt_ms)
                if pred.drafted_by == "offline_fallback":
                    fallback_count += 1
                run_preds.append(pred)
                if progress_callback is not None:
                    progress_callback(run_idx, runs, sample_idx, len(samples), pred, dt_ms)
            runs_predictions.append(run_preds)
    finally:
        if http_client is not None:
            http_client.close()

    total_wall = time.perf_counter() - wall_start
    run_metrics_list = [compute_run_metrics(samples, preds) for preds in runs_predictions]
    stability = compute_stability_metrics(samples, runs_predictions)

    report = render_eval_markdown(
        mode_label=resolved_mode,
        model_name=resolved_model,
        samples=samples,
        run_metrics_list=run_metrics_list,
        stability=stability,
        latencies_ms=latencies_ms,
        total_wall_seconds=total_wall,
        fallback_count=fallback_count,
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(report, encoding="utf-8")

    return {
        "mode": resolved_mode,
        "model": resolved_model,
        "samples": len(samples),
        "runs": runs,
        "run1": run_metrics_list[0],
        "stability": stability,
        "fallback_count": fallback_count,
        "output_path": str(output_path),
    }


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for evaluation."""
    parser = argparse.ArgumentParser(
        prog="brasswork-eval",
        description="Evaluate application drafting against labelled_sample.jsonl.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data"),
        help="Path to data folder containing labelled_sample.jsonl.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output/eval.md"),
        help="Path to write the evaluation markdown report.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Evaluate the offline drafter instead of calling an LLM endpoint.",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=3,
        help="Number of repeated runs to measure cross-run stability (default: 3).",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the brasswork-eval command."""
    parser = build_parser()
    args = parser.parse_args(argv)

    counts = {"llm": 0, "fallback": 0}
    progress_cb: EvalProgressFn | None = None
    if not args.offline:
        print(
            f"Starting LLM evaluation on {args.input / 'labelled_sample.jsonl'} "
            f"({args.runs} runs)...",
            file=sys.stderr,
            flush=True,
        )

        def _on_progress(
            run_idx: int,
            total_runs: int,
            sample_idx: int,
            total_samples: int,
            pred: DraftRecord,
            dt_ms: float,
        ) -> None:
            if pred.drafted_by == "offline_fallback":
                counts["fallback"] += 1
            else:
                counts["llm"] += 1
            if sample_idx == 1 or sample_idx == total_samples or sample_idx % 5 == 0:
                print(
                    f"  [Run {run_idx}/{total_runs} · {sample_idx}/{total_samples}] "
                    f"(llm={counts['llm']}, fallback={counts['fallback']}, {dt_ms:.0f} ms)",
                    file=sys.stderr,
                    flush=True,
                )

        progress_cb = _on_progress

    try:
        summary = run_evaluation(
            input_dir=args.input,
            output_path=args.output,
            offline=args.offline,
            runs=args.runs,
            progress_callback=progress_cb,
        )
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        return 130
    except (FileNotFoundError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    run1: dict[str, object] = summary["run1"]  # type: ignore[assignment]
    print(
        f"Eval complete ({summary['mode']}): "
        f"exact_tags={run1['exact_tag_matches']}/{run1['total']} ({run1['exact_tag_rate']:.1%}), "
        f"micro_f1={run1['micro_f1']:.3f}, "
        f"needs_review_acc={run1['nr_accuracy']:.1%} -> {summary['output_path']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
