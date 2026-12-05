# Brasswork Makerspace — Application Triage Tool

> **AI drafts. A person decides.**  
> Automated deterministic rule-checking and AI-assisted draft notes for Brasswork Makerspace staff, paired with a human-in-the-loop review web application.

## Setup

Requires Python 3.11+.

### Using `uv` (recommended)
```bash
uv sync --all-extras
```

### Using `pip`
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

### Environment Variables (for LLM mode)
Copy `.env.example` to `.env` and fill in your OpenAI-compatible endpoint settings (never commit `.env`):
```bash
cp .env.example .env
```
- `LLM_BASE_URL`
- `LLM_MODEL`
- `LLM_API_KEY`

## Commands

*Full pipeline, evaluation, and web review commands are being built step by step per [`ROADMAP.md`](ROADMAP.md).*

```bash
# Run CLI pipeline (offline mode)
uv run brasswork --input data --output output --offline

# Run drafting evaluation on labelled_sample.jsonl
uv run brasswork-eval --input data --output output/eval.md

# Start the staff review web app
uv run brasswork-web --input data --output output

# Run tests
uv run pytest
```
