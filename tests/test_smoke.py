"""Phase 0 smoke tests verifying packaging, env template, and read-only data files."""

from pathlib import Path

import brasswork
from brasswork import cli, eval as eval_mod
from brasswork.web import app as web_app

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_package_imports_and_help_parsers() -> None:
    """Package and CLI/eval/web entry points import cleanly."""
    assert brasswork.__version__ == "0.1.0"
    assert cli.build_parser().prog == "brasswork"
    assert eval_mod.build_parser().prog == "brasswork-eval"
    assert web_app.build_parser().prog == "brasswork-web"


def test_env_example_has_required_empty_vars() -> None:
    """Ensure .env.example contains required LLM env vars with empty values."""
    env_example = REPO_ROOT / ".env.example"
    assert env_example.is_file()
    lines = [line.strip() for line in env_example.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert lines == ["LLM_BASE_URL=", "LLM_MODEL=", "LLM_API_KEY="]


def test_data_files_present() -> None:
    """Verify the original data files are present and non-empty."""
    data_dir = REPO_ROOT / "data"
    expected = [
        "DATA_DICTIONARY.pdf",
        "Problem_Statement.pdf",
        "applications.jsonl",
        "areas.json",
        "labelled_sample.jsonl",
    ]
    for name in expected:
        path = data_dir / name
        assert path.is_file(), f"Missing data file: {name}"
        assert path.stat().st_size > 0
