"""Single-command launcher stub for the Brasswork staff review web app."""

import argparse
from pathlib import Path
from typing import Sequence


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for the review web app."""
    parser = argparse.ArgumentParser(
        prog="brasswork-web",
        description="Start the Brasswork Makerspace staff review web application.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data"),
        help="Path to the input data folder.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output"),
        help="Path to the output folder containing rule checks and drafts.",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind.")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the brasswork-web command."""
    parser = build_parser()
    _args = parser.parse_args(argv)
    # Web app will be implemented in Phase 7.
    print("brasswork-web scaffold ready (web app not yet implemented).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
