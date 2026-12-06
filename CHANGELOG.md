# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
- Phase 2: Person identity normalization, re-application deduplication with `superseded.csv` output (`src/brasswork/dedupe.py`), and tests (`tests/test_dedupe.py`).
- Phase 1: Pydantic schemas (`src/brasswork/models.py`), line-by-line JSONL ingestion & validation with `rejected.csv` output (`src/brasswork/ingest.py`), and unit/dataset tests (`tests/test_ingest.py`).
- Initial project scaffolding (`pyproject.toml`, `.gitignore`, `.env.example`, `src/brasswork/` entry-point stubs, `tests/test_smoke.py`).
- Implementation roadmap in `ROADMAP.md` based on full inspection of `data/`.
