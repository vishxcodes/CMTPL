"""Command-line interface for the Brasswork Makerspace triage pipeline."""

import argparse
from pathlib import Path
from typing import Sequence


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


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the brasswork CLI pipeline."""
    parser = build_parser()
    _args = parser.parse_args(argv)
    # Pipeline stages will be wired in Phases 1–5.
    print("brasswork pipeline scaffold ready (stages not yet implemented).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
