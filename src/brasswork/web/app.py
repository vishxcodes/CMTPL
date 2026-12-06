"""FastAPI staff review web application and single-command launcher."""

from __future__ import annotations

import argparse
import csv
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import uvicorn
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from brasswork.ingest import ingest_applications, load_areas
from brasswork.models import ALLOWED_TAGS, ApplicationRecord, DraftRecord, RuleCheckRow
from brasswork.web.db import (
    DECISION_CHOICES,
    DECISION_LABELS,
    DecisionRecord,
    export_decisions_csv,
    get_all_decisions,
    get_decision,
    get_decision_history,
    init_db,
    record_decision,
)

_WEB_DIR = Path(__file__).resolve().parent
_TEMPLATES_DIR = _WEB_DIR / "templates"
_STATIC_DIR = _WEB_DIR / "static"


@dataclass(frozen=True)
class ReviewItem:
    """Combined view of one current application, its rule checks, and its draft."""

    application_id: str
    application: ApplicationRecord | None
    draft: DraftRecord
    rule_checks: list[RuleCheckRow]
    rule_summary_status: str  # "issues" | "induction_needed" | "all_pass"


@dataclass(frozen=True)
class ReviewStore:
    """Loaded read-only snapshot of pipeline inputs and outputs."""

    ready: bool
    input_dir: Path
    output_dir: Path
    items: list[ReviewItem]
    items_by_id: dict[str, ReviewItem]
    area_names: dict[str, str]
    rejected_count: int
    superseded_count: int
    missing_message: str = ""


def _count_csv_rows(csv_path: Path) -> int:
    if not csv_path.is_file():
        return 0
    with csv_path.open("r", encoding="utf-8", newline="") as handle:
        return sum(1 for _ in csv.DictReader(handle))


def _compute_rule_summary_status(checks: Sequence[RuleCheckRow]) -> str:
    has_blocking = any(
        row.result != "pass" and not (row.check == "induction" and row.result == "fail")
        for row in checks
    )
    if has_blocking:
        return "issues"
    if any(row.check == "induction" and row.result == "fail" for row in checks):
        return "induction_needed"
    return "all_pass"


def load_review_store(input_dir: Path, output_dir: Path) -> ReviewStore:
    """Load applications, areas, rule_checks.csv, and drafts.jsonl for the web UI."""
    drafts_path = output_dir / "drafts.jsonl"
    rule_checks_path = output_dir / "rule_checks.csv"
    apps_path = input_dir / "applications.jsonl"
    areas_path = input_dir / "areas.json"

    area_names: dict[str, str] = {}
    if areas_path.is_file():
        areas_file = load_areas(areas_path)
        area_names = {a.area_id: a.name for a in areas_file.areas}

    if not drafts_path.is_file():
        return ReviewStore(
            ready=False,
            input_dir=input_dir,
            output_dir=output_dir,
            items=[],
            items_by_id={},
            area_names=area_names,
            rejected_count=0,
            superseded_count=0,
            missing_message=(
                f"No drafts.jsonl found in '{output_dir}'. "
                f"Run the pipeline first: brasswork --input {input_dir} --output {output_dir} [--offline]"
            ),
        )

    apps_by_id: dict[str, ApplicationRecord] = {}
    if apps_path.is_file():
        valid_records, _rejected = ingest_applications(apps_path)
        apps_by_id = {rec.application_id: rec for rec in valid_records}

    checks_by_id: dict[str, list[RuleCheckRow]] = {}
    if rule_checks_path.is_file():
        with rule_checks_path.open("r", encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                rc = RuleCheckRow.model_validate(row)
                checks_by_id.setdefault(rc.application_id, []).append(rc)

    items: list[ReviewItem] = []
    items_by_id: dict[str, ReviewItem] = {}
    for raw_line in drafts_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        draft = DraftRecord.model_validate(json.loads(line))
        checks = checks_by_id.get(draft.application_id, [])
        item = ReviewItem(
            application_id=draft.application_id,
            application=apps_by_id.get(draft.application_id),
            draft=draft,
            rule_checks=checks,
            rule_summary_status=_compute_rule_summary_status(checks),
        )
        items.append(item)
        items_by_id[draft.application_id] = item

    return ReviewStore(
        ready=True,
        input_dir=input_dir,
        output_dir=output_dir,
        items=items,
        items_by_id=items_by_id,
        area_names=area_names,
        rejected_count=_count_csv_rows(output_dir / "rejected.csv"),
        superseded_count=_count_csv_rows(output_dir / "superseded.csv"),
    )


def _matches_search(item: ReviewItem, query: str) -> bool:
    q = query.strip().casefold()
    if not q:
        return True
    parts: list[str] = [
        item.application_id,
        item.draft.summary,
        " ".join(item.draft.tags),
    ]
    if item.application is not None:
        parts.extend(
            [
                item.application.applicant.name,
                item.application.applicant.email,
                item.application.experience,
                item.application.project_idea,
                " ".join(item.application.requested_areas),
            ]
        )
    return q in " ".join(parts).casefold()


def create_app(input_dir: Path, output_dir: Path) -> FastAPI:
    """Create and configure the FastAPI staff review web application."""
    app = FastAPI(title="Brasswork Makerspace — Staff Review")
    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")
    templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))

    db_path = output_dir / "decisions.db"
    csv_export_path = output_dir / "decisions.csv"
    init_db(db_path)

    @app.get("/health")
    def health() -> JSONResponse:
        store = load_review_store(input_dir, output_dir)
        return JSONResponse({"status": "ok", "ready": store.ready, "applications": len(store.items)})

    @app.get("/", response_class=HTMLResponse)
    def list_applications(
        request: Request,
        status: str = "all",
        needs_review: str = "all",
        area: str = "all",
        tag: str = "all",
        rule_status: str = "all",
        channel: str = "all",
        q: str = "",
    ) -> HTMLResponse:
        store = load_review_store(input_dir, output_dir)
        decisions: dict[str, DecisionRecord] = get_all_decisions(db_path)

        counts = {
            "total": len(store.items),
            "needs_review": sum(1 for it in store.items if it.draft.needs_review),
            "undecided": sum(1 for it in store.items if it.application_id not in decisions),
            "book_induction": sum(1 for d in decisions.values() if d.decision == "book_induction"),
            "ask_more_info": sum(1 for d in decisions.values() if d.decision == "ask_more_info"),
            "decline": sum(1 for d in decisions.values() if d.decision == "decline"),
        }

        filtered: list[tuple[ReviewItem, DecisionRecord | None]] = []
        for item in store.items:
            dec = decisions.get(item.application_id)

            if status == "undecided" and dec is not None:
                continue
            if status == "decided" and dec is None:
                continue
            if status in DECISION_LABELS and (dec is None or dec.decision != status):
                continue

            if needs_review == "true" and not item.draft.needs_review:
                continue
            if needs_review == "false" and item.draft.needs_review:
                continue

            if area != "all":
                req_areas = item.application.requested_areas if item.application else []
                if area not in req_areas:
                    continue

            if tag != "all" and tag not in item.draft.tags:
                continue

            if rule_status != "all" and item.rule_summary_status != rule_status:
                continue

            if channel != "all":
                app_channel = item.application.channel if item.application else ""
                if app_channel != channel:
                    continue

            if q and not _matches_search(item, q):
                continue

            filtered.append((item, dec))

        all_areas = sorted(
            {
                aid
                for it in store.items
                if it.application is not None
                for aid in it.application.requested_areas
            }
            | set(store.area_names.keys())
        )

        return templates.TemplateResponse(
            request=request,
            name="list.html",
            context={
                "store": store,
                "rows": filtered,
                "counts": counts,
                "all_areas": all_areas,
                "allowed_tags": ALLOWED_TAGS,
                "decision_labels": DECISION_LABELS,
                "filters": {
                    "status": status,
                    "needs_review": needs_review,
                    "area": area,
                    "tag": tag,
                    "rule_status": rule_status,
                    "channel": channel,
                    "q": q,
                },
            },
        )

    def _render_detail(
        request: Request,
        store: ReviewStore,
        item: ReviewItem,
        *,
        status_code: int = 200,
        saved: bool = False,
        error_message: str = "",
        form_decision: str | None = None,
        form_reason: str | None = None,
        form_notes: str | None = None,
    ) -> HTMLResponse:
        current_decision = get_decision(db_path, item.application_id)
        history = get_decision_history(db_path, item.application_id)

        ordered_ids = [it.application_id for it in store.items]
        idx = ordered_ids.index(item.application_id)
        prev_id = ordered_ids[idx - 1] if idx > 0 else None
        next_id = ordered_ids[idx + 1] if idx + 1 < len(ordered_ids) else None

        active_decision = (
            form_decision
            if form_decision is not None
            else (current_decision.decision if current_decision else "")
        )
        active_reason = (
            form_reason
            if form_reason is not None
            else (current_decision.reason if current_decision else "")
        )
        active_notes = (
            form_notes
            if form_notes is not None
            else (current_decision.reviewer_notes if current_decision else "")
        )

        return templates.TemplateResponse(
            request=request,
            name="detail.html",
            context={
                "store": store,
                "item": item,
                "current_decision": current_decision,
                "history": history,
                "decision_choices": DECISION_CHOICES,
                "decision_labels": DECISION_LABELS,
                "prev_id": prev_id,
                "next_id": next_id,
                "saved": saved,
                "error_message": error_message,
                "form_state": {
                    "decision": active_decision,
                    "reason": active_reason,
                    "reviewer_notes": active_notes,
                },
            },
            status_code=status_code,
        )

    @app.get("/applications/{application_id}", response_class=HTMLResponse)
    def view_application(request: Request, application_id: str, saved: int = 0) -> HTMLResponse:
        store = load_review_store(input_dir, output_dir)
        item = store.items_by_id.get(application_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Application '{application_id}' not found.")
        return _render_detail(request, store, item, saved=bool(saved))

    @app.post("/applications/{application_id}/decision", response_class=HTMLResponse)
    def submit_decision(
        request: Request,
        application_id: str,
        decision: str = Form(""),
        reason: str = Form(""),
        reviewer_notes: str = Form(""),
    ) -> Response:
        store = load_review_store(input_dir, output_dir)
        item = store.items_by_id.get(application_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Application '{application_id}' not found.")

        try:
            record_decision(
                db_path,
                application_id=application_id,
                decision=decision,
                reason=reason,
                reviewer_notes=reviewer_notes,
            )
        except ValueError as exc:
            return _render_detail(
                request,
                store,
                item,
                status_code=400,
                error_message=str(exc),
                form_decision=decision,
                form_reason=reason,
                form_notes=reviewer_notes,
            )

        # Keep decisions.csv synchronized on every decision change
        export_decisions_csv(db_path, csv_export_path)
        return RedirectResponse(url=f"/applications/{application_id}?saved=1", status_code=303)

    @app.get("/export/decisions.csv")
    def download_decisions_csv() -> Response:
        csv_content = export_decisions_csv(db_path, csv_export_path)
        return Response(
            content=csv_content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="decisions.csv"'},
        )

    return app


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
    args = parser.parse_args(argv)
    app = create_app(args.input, args.output)
    print(f"Starting Brasswork Review App at http://{args.host}:{args.port} (input={args.input}, output={args.output})")
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
