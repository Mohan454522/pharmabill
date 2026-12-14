"""Persistent single-job-at-a-time background OCR worker and multi-page aggregation."""

from __future__ import annotations

import json
import logging
import threading
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.capture.service import get_active_document, get_storage, list_active_documents
from app.core.config import get_settings
from app.core.db import db_session
from app.core.ids import new_id, utc_now_iso
from app.core.storage import FileStorage
from app.ledger.bill_service import (
    apply_ocr_result_to_draft,
    get_bill,
    mark_ocr_failed_on_draft,
)
from app.ledger.settings_service import get_setting, get_shop_name
from app.ledger.supplier_service import match_supplier
from app.ocr.engine import (
    DocumentOcrResult,
    PageOcrResult,
    TextSpan,
    extract_file,
    warmup_ocr_engine,
)
from app.ocr.models import OcrJob
from app.ocr.pages import PageFeatures, classify_page
from app.ocr.parser import parse_bill
from app.ocr.rules_loader import load_rules

logger = logging.getLogger("pharmabill.ocr.worker")


def enqueue_bill_ocr(
    db: Session,
    *,
    bill_id: str,
    document_ids: list[str] | None = None,
) -> list[OcrJob]:
    """Queue one OcrJob per active document on bill_id (or specified subset)."""
    docs = list_active_documents(db, bill_id)
    if document_ids is not None:
        allowed = set(document_ids)
        docs = [d for d in docs if d.id in allowed]

    # Mark any stale queued jobs for those documents as done/superseded only if re-enqueuing
    target_doc_ids = [d.id for d in docs]
    if target_doc_ids:
        db.execute(
            update(OcrJob)
            .where(
                OcrJob.bill_id == bill_id,
                OcrJob.document_id.in_(target_doc_ids),
                OcrJob.status == "queued",
            )
            .values(status="failed", error_message="Superseded by re-run OCR.", finished_at=utc_now_iso())
        )

    created: list[OcrJob] = []
    now = utc_now_iso()
    for doc in docs:
        job = OcrJob(
            id=new_id(),
            bill_id=bill_id,
            batch_id=None,
            document_id=doc.id,
            status="queued",
            created_at=now,
        )
        db.add(job)
        created.append(job)
    db.flush()
    return created


def enqueue_batch_ocr(
    db: Session,
    *,
    batch_id: str,
    document_ids: list[str],
) -> list[OcrJob]:
    """Queue one OcrJob per document belonging to a Smart batch (FR-CAP-11)."""
    created: list[OcrJob] = []
    now = utc_now_iso()
    for doc_id in document_ids:
        job = OcrJob(
            id=new_id(),
            bill_id=None,
            batch_id=batch_id,
            document_id=doc_id,
            status="queued",
            created_at=now,
        )
        db.add(job)
        created.append(job)
    db.flush()
    return created


def requeue_interrupted_jobs(db: Session) -> int:
    """Re-queue any OcrJob left in 'running' state after an unclean shutdown (PRD 5.3)."""
    res = db.execute(
        update(OcrJob)
        .where(OcrJob.status == "running")
        .values(status="queued", started_at=None)
    )
    db.flush()
    return int(res.rowcount or 0)


def get_bill_ocr_status(db: Session, bill_id: str) -> dict[str, Any]:
    """Summarize latest OCR job status across all active pages of a bill."""
    docs = list_active_documents(db, bill_id)
    if not docs:
        return {"state": "none", "total_pages": 0, "done_pages": 0, "failed_pages": 0, "running": False}

    active_doc_ids = [d.id for d in docs]
    jobs = list(
        db.scalars(
            select(OcrJob)
            .where(OcrJob.bill_id == bill_id, OcrJob.document_id.in_(active_doc_ids))
            .order_by(OcrJob.created_at.desc(), OcrJob.id.desc())
        ).all()
    )
    latest_by_doc: dict[str, OcrJob] = {}
    for j in jobs:
        if j.document_id not in latest_by_doc:
            latest_by_doc[j.document_id] = j

    if not latest_by_doc:
        return {"state": "pending_start", "total_pages": len(docs), "done_pages": 0, "failed_pages": 0, "running": False}

    statuses = [latest_by_doc[d.id].status for d in docs if d.id in latest_by_doc]
    queued = sum(1 for s in statuses if s == "queued")
    running = sum(1 for s in statuses if s == "running")
    done = sum(1 for s in statuses if s == "done")
    failed = sum(1 for s in statuses if s == "failed")

    if running > 0 or queued > 0:
        state = "running" if running > 0 else "queued"
    elif done > 0:
        state = "done"
    else:
        state = "failed"

    bill = get_bill(db, bill_id)
    pending_apply = False
    if bill and bill.ocr_draft_json:
        try:
            pending_apply = bool(json.loads(bill.ocr_draft_json).get("ocr_pending_apply"))
        except json.JSONDecodeError:
            pending_apply = False

    return {
        "state": state,
        "total_pages": len(docs),
        "done_pages": done,
        "failed_pages": failed,
        "queued_pages": queued,
        "running": (running + queued) > 0,
        "pending_apply": pending_apply,
    }


def _serialize_pages(
    pages: list[PageOcrResult],
    features_list: list[PageFeatures] | None = None,
) -> str:
    payload = []
    for idx, p in enumerate(pages):
        entry: dict[str, Any] = {
            "page_no": p.page_no,
            "text": p.text,
            "engine": p.engine,
            "source_kind": p.source_kind,
            "elapsed_ms": p.elapsed_ms,
            "orientation_deg": p.orientation_deg,
            "deskew_deg": p.deskew_deg,
            "avg_confidence": p.avg_confidence,
            "spans": [
                {
                    "text": s.text,
                    "x1": s.x1,
                    "y1": s.y1,
                    "x2": s.x2,
                    "y2": s.y2,
                    "confidence": s.confidence,
                }
                for s in p.spans
            ],
        }
        if features_list is not None and idx < len(features_list):
            entry["features"] = features_list[idx].to_dict()
        payload.append(entry)
    return json.dumps(payload, ensure_ascii=False)


def deserialize_page_features(raw_json: str | None) -> list[PageFeatures]:
    """Read stored per-page PageFeatures objects from OcrJob.result_json (FR-OCR-13 / FR-CAP-14)."""
    if not raw_json:
        return []
    data = json.loads(raw_json)
    out: list[PageFeatures] = []
    for item in data:
        raw_feat = item.get("features")
        if isinstance(raw_feat, dict):
            out.append(PageFeatures.from_dict(raw_feat))
    return out


def slice_serialized_page(
    raw_json: str | None,
    page_index_1based: int,
    *,
    assigned_page_no: int = 1,
) -> tuple[str, str]:
    """Extract one page's text and renumbered JSON payload from a multi-page OcrJob (FR-CAP-19)."""
    if not raw_json:
        return "", "[]"
    data = json.loads(raw_json)
    if not data:
        return "", "[]"
    idx = max(0, min(len(data) - 1, page_index_1based - 1))
    picked = dict(data[idx])
    picked["page_no"] = assigned_page_no
    if isinstance(picked.get("features"), dict):
        picked["features"] = {**picked["features"], "page_no": assigned_page_no}
    return str(picked.get("text", "")), json.dumps([picked], ensure_ascii=False)


def _deserialize_pages(raw_json: str | None) -> list[PageOcrResult]:
    if not raw_json:
        return []
    data = json.loads(raw_json)
    out: list[PageOcrResult] = []
    for item in data:
        spans = [
            TextSpan(
                text=sp["text"],
                x1=float(sp["x1"]),
                y1=float(sp["y1"]),
                x2=float(sp["x2"]),
                y2=float(sp["y2"]),
                confidence=float(sp["confidence"]),
            )
            for sp in item.get("spans", [])
        ]
        out.append(
            PageOcrResult(
                page_no=int(item["page_no"]),
                text=str(item.get("text", "")),
                spans=spans,
                engine=str(item.get("engine", "rapidocr")),
                source_kind=str(item.get("source_kind", "ocr_image")),
                elapsed_ms=int(item.get("elapsed_ms", 0)),
                orientation_deg=int(item.get("orientation_deg", 0)),
                deskew_deg=float(item.get("deskew_deg", 0.0)),
                avg_confidence=float(item.get("avg_confidence", 0.0)),
            )
        )
    return out


def _collect_bill_pages(db: Session, bill_id: str) -> tuple[list[PageOcrResult], list[str]] | None:
    """OCR pages of a bill's active documents, from each one's latest job.

    Returns None while any page is still queued or running.
    """
    docs = list_active_documents(db, bill_id)
    if not docs:
        return [], []
    active_ids = [d.id for d in docs]
    jobs = list(
        db.scalars(
            select(OcrJob)
            .where(OcrJob.bill_id == bill_id, OcrJob.document_id.in_(active_ids))
            .order_by(OcrJob.created_at.desc(), OcrJob.id.desc())
        ).all()
    )
    latest: dict[str, OcrJob] = {}
    for j in jobs:
        if j.document_id not in latest:
            latest[j.document_id] = j

    if any(latest[d.id].status in {"queued", "running"} for d in docs if d.id in latest):
        return None

    all_pages: list[PageOcrResult] = []
    next_page = 1
    errors: list[str] = []
    parse_docs = [d for d in docs if d.page_role != "extra"] or docs
    for doc in parse_docs:
        job = latest.get(doc.id)
        if job is None:
            continue
        if job.status == "failed":
            errors.append(job.error_message or "OCR failed")
            continue
        if not job.result_json:
            continue
        for p in _deserialize_pages(job.result_json):
            p.page_no = next_page
            next_page += 1
            all_pages.append(p)
    return all_pages, errors


# Bump when app/ocr/lines.py reads lines better, so stored bills get their lines re-read once.
LINES_PARSER_VERSION = 2


def reparse_stored_lines(db: Session) -> int:
    """Re-read medicine lines of stored bills with the current parser, once per parser version.

    Uses the OCR text already saved (no new OCR). Skips void bills and any bill where
    staff corrected a line. Returns the number of bills updated.
    """
    from app.ledger.bill_service import replace_ocr_lines
    from app.ledger.models import Bill, BillLine
    from app.ledger.settings_service import set_setting
    from app.ocr.lines import extract_lines
    from app.ocr.parser import _group_spans_into_rows

    if int(get_setting(db, "lines_parser_version", 0) or 0) >= LINES_PARSER_VERSION:
        return 0
    edited = set(db.scalars(select(BillLine.bill_id).where(BillLine.is_user_edited.is_(True))).all())
    bill_ids = list(db.scalars(select(Bill.id).where(Bill.status != "void")).all())
    updated = 0
    for bill_id in bill_ids:
        if bill_id in edited:
            continue
        collected = _collect_bill_pages(db, bill_id)
        if not collected or not collected[0]:
            continue
        replace_ocr_lines(db, bill_id=bill_id, lines=extract_lines(collected[0], _group_spans_into_rows))
        updated += 1
    set_setting(db, "lines_parser_version", LINES_PARSER_VERSION, device_label="startup")
    logger.info("Re-read medicine lines on %d stored bills (parser v%d)", updated, LINES_PARSER_VERSION)
    return updated


def _aggregate_bill_after_jobs(db: Session, bill_id: str) -> None:
    collected = _collect_bill_pages(db, bill_id)
    if collected is None:
        return  # wait until all active page jobs have finished
    all_pages, errors = collected
    if not all_pages and not errors and not list_active_documents(db, bill_id):
        return

    if not all_pages:
        mark_ocr_failed_on_draft(
            db,
            bill_id=bill_id,
            error_message="; ".join(errors) or "No readable text found.",
        )
        return

    combined = "\n\n--- PAGE BREAK ---\n\n".join(p.text for p in all_pages if p.text)
    total_ms = sum(p.elapsed_ms for p in all_pages)
    confs = [p.avg_confidence for p in all_pages if p.spans]
    avg_conf = sum(confs) / len(confs) if confs else 0.0
    engine_name = "+".join(dict.fromkeys(p.engine for p in all_pages)) or "rapidocr"

    doc_result = DocumentOcrResult(
        pages=all_pages,
        combined_text=combined,
        engine=engine_name,
        total_elapsed_ms=total_ms,
        avg_confidence=avg_conf,
    )
    tolerance = int(get_setting(db, "total_tolerance_minor", 200))
    loaded_rules = load_rules(get_settings().rules_dir)
    parsed = parse_bill(
        doc_result,
        rules=loaded_rules,
        tolerance_minor=tolerance,
        buyer_name=get_shop_name(db),
    )
    matched_supplier, _score = match_supplier(db, gstin=parsed.supplier_gstin, name=parsed.supplier_name)

    apply_ocr_result_to_draft(
        db,
        bill_id=bill_id,
        parsed=parsed,
        raw_text=combined,
        avg_confidence=avg_conf,
        matched_supplier_id=matched_supplier.id if matched_supplier else None,
        engine_name=engine_name,
    )


def rebuild_bill_ocr_summary(db: Session, bill_id: str) -> None:
    """Re-run multi-page parser aggregation for bill_id from existing finished OcrJobs."""
    _aggregate_bill_after_jobs(db, bill_id)


def _finalize_batch_after_jobs(db: Session, batch_id: str) -> None:
    """Trigger Smart batch grouping once all queued OCR jobs in batch_id finish."""
    from app.capture.batch_service import finalize_batch_ocr_if_ready

    finalize_batch_ocr_if_ready(db, batch_id=batch_id)


def process_next_ocr_job(storage: FileStorage | None = None) -> bool:
    """Process at most one queued OcrJob synchronously. Returns True if a job was processed."""
    job_id: str | None = None
    doc_id: str | None = None
    bill_id: str | None = None
    batch_id: str | None = None
    storage_path: str | None = None
    shop_name: str | None = None
    page_no = 1
    rotation_deg = 0

    with db_session() as db:
        job = db.scalar(
            select(OcrJob)
            .where(OcrJob.status == "queued")
            .order_by(OcrJob.created_at.asc(), OcrJob.id.asc())
            .limit(1)
        )
        if job is None:
            return False

        job.status = "running"
        job.attempts += 1
        job.started_at = utc_now_iso()
        job_id = job.id
        doc_id = job.document_id
        bill_id = job.bill_id
        batch_id = job.batch_id
        shop_name = get_shop_name(db)

        doc = get_active_document(db, doc_id)
        if doc is None:
            job.status = "done"
            job.raw_text = ""
            job.result_json = "[]"
            job.finished_at = utc_now_iso()
            if bill_id:
                _aggregate_bill_after_jobs(db, bill_id)
            elif batch_id:
                _finalize_batch_after_jobs(db, batch_id)
            return True
        storage_path = doc.storage_path
        page_no = doc.page_no
        rotation_deg = doc.rotation_deg

    store = storage or get_storage()
    try:
        assert storage_path is not None
        file_path = store.resolve_path(storage_path)
        pages = extract_file(file_path, start_page_no=page_no, rotation_deg=rotation_deg)
        raw_text = "\n\n".join(p.text for p in pages if p.text)
        loaded_rules = load_rules()
        features_list = [classify_page(p, rules=loaded_rules, buyer_name=shop_name) for p in pages]
        serialized = _serialize_pages(pages, features_list)
        engines = "+".join(dict.fromkeys(p.engine for p in pages)) or "rapidocr"

        with db_session() as db:
            job = db.get(OcrJob, job_id)
            if job is not None:
                job.status = "done"
                job.engine = engines[:64]
                job.raw_text = raw_text
                job.result_json = serialized
                job.error_message = None
                job.finished_at = utc_now_iso()
                db.flush()
            doc = get_active_document(db, doc_id) if doc_id else None
            if doc is not None and len(features_list) == 1:
                doc.page_role = features_list[0].page_role
                doc.copy_label = features_list[0].copy_label
                db.flush()
            if bill_id:
                _aggregate_bill_after_jobs(db, bill_id)
            elif batch_id:
                _finalize_batch_after_jobs(db, batch_id)
    except Exception as exc:
        logger.exception("OCR job %s failed", job_id)
        with db_session() as db:
            job = db.get(OcrJob, job_id)
            if job is not None:
                job.status = "failed"
                job.error_message = str(exc)[:500]
                job.finished_at = utc_now_iso()
                db.flush()
            if bill_id:
                _aggregate_bill_after_jobs(db, bill_id)
            elif batch_id:
                _finalize_batch_after_jobs(db, batch_id)

    return True


class OcrWorkerManager:
    """Single-thread background OCR runner protecting RAM on the shop PC."""

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        with db_session() as db:
            requeued = requeue_interrupted_jobs(db)
            if requeued:
                logger.info("Re-queued %s interrupted OCR job(s) on startup.", requeued)
        self._thread = threading.Thread(target=self._loop, name="pharmabill-ocr-worker", daemon=True)
        self._thread.start()
        self._wake_event.set()

    def notify(self) -> None:
        self._wake_event.set()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None:
            self._thread.join(timeout=timeout)

    def _loop(self) -> None:
        try:
            warmup_ocr_engine()
        except Exception:
            logger.exception("OCR engine warmup failed; will retry lazily on first job.")
        while not self._stop_event.is_set():
            try:
                worked = process_next_ocr_job()
                if worked:
                    continue
            except Exception:
                logger.exception("Unhandled error in OCR worker loop.")
            self._wake_event.wait(timeout=2.0)
            self._wake_event.clear()


_worker_manager = OcrWorkerManager()


def get_ocr_worker() -> OcrWorkerManager:
    """Return global background OCR worker manager."""
    return _worker_manager
