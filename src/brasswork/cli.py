"""Command-line interface for the Brasswork Makerspace triage pipeline."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from brasswork.config import load_llm_config
from brasswork.dedupe import deduplicate_applications, write_superseded_csv
from brasswork.drafter.base import write_drafts_jsonl
from brasswork.drafter.llm import draft_applications_llm
from brasswork.drafter.offline import draft_applications_offline
from brasswork.ingest import ingest_applications, load_areas, write_rejected_csv
from brasswork.models import DraftRecord
from brasswork.rules import evaluate_rules, write_rule_checks_csv


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for the triage pipeline."""
    parser = argparse.ArgumentParser(
        prog="brasswork",
        description="Validate, rule-check, and draft review notes for makerspace applications.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        required=True,
        help="Path to the input data folder containing applications.jsonl and areas.json.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Path to the output folder where CSV and JSONL files will be written.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Run drafting locally without any network calls or LLM API key.",
    )
    return parser


def run_pipeline(input_dir: Path, output_dir: Path, offline: bool = False) -> dict[str, int]:
    """Run ingestion, deduplication, deterministic rule checks, and drafting."""
    applications_path = input_dir / "applications.jsonl"
    areas_path = input_dir / "areas.json"

    if not applications_path.is_file():
        raise FileNotFoundError(f"Missing input file: {applications_path}")
    if not areas_path.is_file():
        raise FileNotFoundError(f"Missing input file: {areas_path}")

    areas_file = load_areas(areas_path)
    valid_records, rejected_rows = ingest_applications(applications_path)
    current_records, superseded_rows = deduplicate_applications(valid_records)
    rule_check_rows = evaluate_rules(current_records, areas_file)

    if offline:
        draft_records = draft_applications_offline(current_records, areas_file, rule_check_rows)
    else:
        config = load_llm_config()
        print(
            f"Loaded {len(current_records)} current applications "
            f"({len(rejected_rows)} rejected, {len(superseded_rows)} superseded). "
            f"Drafting via {config.model}...",
            file=sys.stderr,
            flush=True,
        )
        counts = {"llm": 0, "fallback": 0}

        def _on_progress(done: int, total: int, draft: DraftRecord) -> None:
            if draft.drafted_by == "llm":
                counts["llm"] += 1
            else:
                counts["fallback"] += 1
            if done == 1 or done == total or done % 10 == 0:
                print(
                    f"  [{done}/{total}] drafted (llm={counts['llm']}, fallback={counts['fallback']})",
                    file=sys.stderr,
                    flush=True,
                )

        draft_records = draft_applications_llm(
            current_records,
            areas_file,
            rule_check_rows,
            config,
            progress_callback=_on_progress,
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    write_rejected_csv(rejected_rows, output_dir / "rejected.csv")
    write_superseded_csv(superseded_rows, output_dir / "superseded.csv")
    write_rule_checks_csv(rule_check_rows, output_dir / "rule_checks.csv")
    write_drafts_jsonl(draft_records, output_dir / "drafts.jsonl")

    return {
        "valid": len(valid_records),
        "rejected": len(rejected_rows),
        "superseded": len(superseded_rows),
        "current": len(current_records),
        "rule_checks": len(rule_check_rows),
        "drafts": len(draft_records),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the brasswork CLI pipeline."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        stats = run_pipeline(args.input, args.output, offline=args.offline)
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        return 130
    except (FileNotFoundError, NotImplementedError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    mode = "offline" if args.offline else "llm"
    print(
        f"Pipeline complete ({mode}): "
        f"current={stats['current']}, rejected={stats['rejected']}, "
        f"superseded={stats['superseded']}, rule_checks={stats['rule_checks']}, "
        f"drafts={stats['drafts']} -> {args.output}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
