# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.0.0] - 2026-12-06

### Added
- Live progress reporting (`stderr`), shared 429 cooldown coordination, and fast `Ctrl+C` (`KeyboardInterrupt`) cancellation across batch LLM drafting and evaluation (`src/brasswork/drafter/llm.py`, `src/brasswork/cli.py`, `src/brasswork/eval.py`).
- Phase 8: Live LLM pipeline outputs in `output/` (`rejected.csv`, `superseded.csv`, `rule_checks.csv`, `drafts.jsonl`) alongside `output/eval.md`, plus complete `README.md`, `DESIGN.md`, and `AI_LOG.md`.
- Phase 7: Single-command FastAPI staff review web app (`src/brasswork/web/app.py`, Jinja2 templates, local CSS), SQLite decision & change-history store with `decisions.csv` export (`src/brasswork/web/db.py`), and integration tests (`tests/test_web_app.py`).
- Phase 6: Evaluation script (`src/brasswork/eval.py`), tests (`tests/test_eval.py`), and live Gemini evaluation report (`output/eval.md`), plus wider 429 retry backoff and refined tagging instructions in `src/brasswork/drafter/llm.py`.
- Phase 5: OpenAI-compatible LLM configuration loader (`src/brasswork/config.py`) and PII-minimized, injection-hardened LLM drafter (`src/brasswork/drafter/llm.py`) wired into `src/brasswork/cli.py`, plus mocked unit tests (`tests/test_drafter_llm.py`).

## [0.1.0] - 2026-12-06

### Added
- Phase 4: Shared draft sanitization & evidence/injection guards (`src/brasswork/drafter/base.py`), deterministic offline drafter (`src/brasswork/drafter/offline.py`), end-to-end offline CLI pipeline (`src/brasswork/cli.py`), and tests (`tests/test_drafter_offline.py`, `tests/test_pipeline_e2e.py`).
- Phase 3: Deterministic rule check engine (`area_open`, `age`, `induction`, `availability`) with IANA timezone/midnight conversion and `rule_checks.csv` output (`src/brasswork/rules.py`), plus unit/dataset tests (`tests/test_rules.py`).
- Phase 2: Person identity normalization, re-application deduplication with `superseded.csv` output (`src/brasswork/dedupe.py`), and tests (`tests/test_dedupe.py`).
- Phase 1: Pydantic schemas (`src/brasswork/models.py`), line-by-line JSONL ingestion & validation with `rejected.csv` output (`src/brasswork/ingest.py`), and unit/dataset tests (`tests/test_ingest.py`).
- Phase 0: Initial project scaffolding (`pyproject.toml`, `.gitignore`, `.env.example`, `src/brasswork/` entry-point stubs, `tests/test_smoke.py`) and `ROADMAP.md`.
