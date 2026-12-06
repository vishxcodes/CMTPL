# Brasswork Makerspace — Application Triage Tool

> **AI drafts. A person decides.**  
> Deterministic validation, deduplication, and rule-checking for Brasswork Makerspace applications, paired with PII-minimized AI/offline draft notes and a single-command staff review web application.

## Setup (Clean Machine)

Requires **Python 3.11+** (tested on Python 3.13.3).

### Option A: Using `uv` (recommended)
```bash
uv sync --all-extras
```

### Option B: Using `pip`
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Environment Variables (for LLM Mode)
Copy [`.env.example`](.env.example) to `.env` (never commit `.env`) or export the three environment variables directly in your shell:

```bash
cp .env.example .env
```

- `LLM_BASE_URL` — OpenAI-compatible base URL (e.g., `https://generativelanguage.googleapis.com/v1beta/openai/` or `http://localhost:11434/v1`)
- `LLM_MODEL` — Model name (e.g., `gemini-3.5-flash-lite`)
- `LLM_API_KEY` — API key for your provider (optional for localhost runtimes)

---

## Running the Pipeline

### Offline mode (no network calls, no API key required)
```bash
uv run brasswork --input data --output output --offline
```

### LLM mode (uses `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY`)
```bash
uv run brasswork --input data --output output
```
*(If using `pip` with an activated `.venv`, replace `uv run brasswork` with `brasswork`.)*

**Outputs written to `--output`:**
- `rejected.csv` — Invalid, incomplete, malformed, or duplicate-ID lines (`line_number, application_id, reason`)
- `superseded.csv` — Earlier submissions replaced by a newer submission from the same person (`application_id, replaced_by`)
- `rule_checks.csv` — Deterministic `area_open`, `age`, `induction`, and `availability` checks computed by code
- `drafts.jsonl` — Draft notes for each current application (`tags`, `summary`, `suggested_areas`, verbatim `evidence`, `questions_for_staff`, `needs_review`, `review_reasons`, `drafted_by`, `model`)

---

## Running the Staff Review Web App

Starts with **one command** and serves locally at `http://127.0.0.1:8000`:

```bash
uv run brasswork-web --input data --output output
```

- Browse and filter applications by decision status, `needs_review`, requested area, tag, rule-check status, channel, or text search.
- Inspect raw application details, deterministic rule checks, and the clearly labelled unverified draft.
- Record staff decisions (`Book an induction`, `Ask for more information`, or `Decline` with a required reason). Decisions and full change history are stored separately in `output/decisions.db` and exported to `output/decisions.csv` (or downloaded via **Export decisions.csv**).

---

## Running the Evaluation Script & Tests

```bash
# Evaluate LLM drafting on data/labelled_sample.jsonl (writes output/eval.md)
uv run brasswork-eval --input data --output output/eval.md --runs 3

# Evaluate offline drafting
uv run brasswork-eval --input data --output output/eval.md --offline --runs 3

# Run automated test suite
uv run pytest -v
```

### Model Used & Evaluation Summary
- **Hosted Model:** `gemini-3.5-flash-lite` via Google's OpenAI-compatible endpoint (`https://generativelanguage.googleapis.com/v1beta/openai/`).
- **On `data/labelled_sample.jsonl` (`output/eval.md`, 3 runs × 30 samples = 90 calls, 0 fallbacks):**
  - **LLM (`gemini-3.5-flash-lite`):** `24/30 (80.0%)` exact tag match, `0.932` micro-F1, `30/30 (100.0%)` `needs_review` accuracy, `90.0%` cross-run tag consistency, `1026.8 ms` median latency (`3136.7 ms` mean).
  - **Offline (`--offline`):** `28/30 (93.3%)` exact tag match, `0.977` micro-F1, `30/30 (100.0%)` `needs_review` accuracy, `100.0%` cross-run consistency.
- **On `data/applications.jsonl` (`output/`):** `205` current applications, `4` rejected lines, `1` superseded application (`APP-76366` → `APP-24485`), `962` rule-check rows, `205` drafts (`189` `llm`, `16` `offline_fallback` due to free-tier 429 rate-limit bursts).

---

## Documentation & Demo
- [`DESIGN.md`](DESIGN.md) — Architecture, PII minimization, human-vs-AI boundary, and limitations.
- [`AI_LOG.md`](AI_LOG.md) — AI tools used and documented corrections made during development.
- [`CHANGELOG.md`](CHANGELOG.md) — Release history (`v0.1`, `v1.0`).
- **Demo Video (≤ 3 minutes):** *Add link or file path to your recorded screen walkthrough of `brasswork-web` before final submission.*
