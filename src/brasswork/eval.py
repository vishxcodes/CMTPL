"""Evaluation script stub for measuring drafting quality on labelled_sample.jsonl."""

import argparse
from pathlib import Path
from typing import Sequence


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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the brasswork-eval command."""
    parser = build_parser()
    _args = parser.parse_args(argv)
    # Evaluation logic will be implemented in Phase 6.
    print("brasswork-eval scaffold ready (evaluation not yet implemented).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
