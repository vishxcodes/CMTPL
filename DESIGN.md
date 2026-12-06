# Design — Brasswork Makerspace Triage Tool

## 1. How It Works

The system separates **deterministic rule enforcement** from **AI-assisted drafting** and keeps **human staff decisions** isolated from both:

1. **Ingestion & Validation (`src/brasswork/ingest.py`):** Reads `applications.jsonl` line-by-line (1-indexed). Truncated/malformed JSON, empty lines, records missing required fields (`application_id`, `applicant.name`, `email` or `phone`, non-empty `requested_areas`), or duplicate `application_id`s are written to `rejected.csv` without halting the run.
2. **Person Deduplication (`src/brasswork/dedupe.py`):** Normalizes names, emails (stripping zero-width Unicode `Cf` characters such as `\u200b`), and phone digits, then groups re-applications using Union-Find. A hard conflict guard refuses to merge records with different dates of birth so siblings sharing a household email (e.g., `Kiran Kulkarni` and `Divya Kulkarni`) remain separate. Only the chronologically latest submission per person is retained; earlier submissions go to `superseded.csv`.
3. **Deterministic Rule Engine (`src/brasswork/rules.py`):** Evaluates every current application against `areas.json` as of `as_of` (`2026-12-01`), without any model involvement, writing `rule_checks.csv`:
   - `area_open`: Closed (`LASER`) or unknown (`ROBOTICS`) areas fail and emit only `area_open`.
   - `age`: Enforces `min_age` and `guardian_below` (requiring a named guardian); flags `stated_age` mismatches or missing DOBs as `unclear`.
   - `induction`: Checks that the required induction was completed within 12 months inclusive of `as_of`.
   - `availability`: Converts weekly `{day, from, to}` windows (handling `"00:00"` midnight ends and week-boundary wraps) via Python `zoneinfo` into `slot_timezone` (`Asia/Kolkata`) and checks for `>= 60` minutes of overlap; missing timezones or empty windows become `unclear`.
4. **Drafting (`src/brasswork/drafter/`):** Produces `drafts.jsonl` using either an OpenAI-compatible `/chat/completions` endpoint (`llm.py`) or a negation-aware deterministic fallback (`offline.py` when `--offline` is passed). Post-processing (`base.py`) restricts tags to the 8 allowed tags, verifies every `evidence` quote is a verbatim substring of the cited field, and enforces `needs_review` flags.
5. **Review Web App (`src/brasswork/web/`):** A single-command FastAPI + Jinja2 + SQLite app (`brasswork-web`). Staff browse/filter the queue, view raw application fields, deterministic rule checks, and the clearly labelled unverified draft, then record their decision (`book_induction`, `ask_more_info`, or `decline` with a mandatory reason) into `decisions.db` with an append-only `decision_history` audit log and `decisions.csv` export.

## 2. What Is Sent to the Model and Why

**Never sent (PII minimization):** `applicant.name`, `email`, `phone`, `date_of_birth`, `stated_age`, `guardian`, and `emergency_contact` are stripped before any API call. Even deterministic `age` check `detail` strings (which may mention a guardian's name) are withheld.

**Sent to the model:** Only `application_id`, `channel`, requested area IDs/names/statuses, non-PII rule check summaries (`area_id/check: result`), and applicant free-text (`experience`, `project_idea`, `availability.notes`) wrapped inside `<applicant_text>` delimiters.

**Why:** This prevents personal data from leaving the makerspace while giving the LLM all context needed to summarize projects, assign craft tags, extract verbatim quotes, and raise staff questions. Delimiting `<applicant_text>` as untrusted data and re-enforcing deterministic injection/safety/rule checks in `sanitize_draft()` ensures embedded prompt injections cannot suppress `needs_review` or fabricate evidence.

## 3. What the Tool Leaves to a Person

- **All triage decisions:** Booking an induction, requesting more information, or declining an application is strictly a human action in the review app.
- **Ambiguities and edge cases:** Resolving DOB vs. `stated_age` discrepancies, interpreting free-text availability (`"weekday evenings"`) or missing timezones, translating non-English applications, answering medical/safety questions (e.g., asthma/dust extraction), handling unrequested area mentions (`LASER` when applying for `ELEC`), and inspecting flagged prompt-injection attempts.

## 4. What It Does Not Handle

- **Capacity & scheduling:** `areas.json` includes `capacity`, but the tool does not track live cohort enrollment, waitlists, or induction calendar slots.
- **Fact verification:** Cannot verify whether stated DOBs, guardian relationships, or external induction dates are truthful.
- **Offline semantic translation:** With `--offline`, non-English or emoji-only applications are flagged `needs_review: true` rather than translated (aside from limited Spanish repair keywords).
- **Outbound communications:** Recording `ask_more_info` or `decline` logs the decision and exports `decisions.csv` but does not send emails or SMS messages.
