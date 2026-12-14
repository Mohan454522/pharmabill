"""Smart batch capture orchestration, Group Review editing, and draft creation (Slice 1C)."""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.capture.models import Document, GroupingLog, SmartBatch, SmartBatchItem
from app.capture.service import (
    create_split_pdf_page_document,
    get_active_document,
    get_storage,
    rotate_document,
    soft_delete_document,
    store_uploaded_file,
)
from app.core.audit import record_audit
from app.core.ids import new_id, utc_now_iso
from app.core.storage import FileStorage
from app.ledger.bill_service import create_draft_bill
from app.ocr.models import OcrJob
from app.ocr.pages import (
    BatchPageRef,
    PageFeatures,
    group_batch_pages,
    summarize_group_pages,
)
from app.ocr.worker import (
    deserialize_page_features,
    enqueue_batch_ocr,
    rebuild_bill_ocr_summary,
    slice_serialized_page,
)


def _load_json_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    data = json.loads(raw)
    return data if isinstance(data, dict) else {}


def _load_edit_types(raw: str | None) -> list[str]:
    if not raw:
        return []
    data = json.loads(raw)
    return [str(x) for x in data] if isinstance(data, list) else []


def _item_sort_key(pair: tuple[SmartBatchItem, Document | None]) -> tuple[int, int, int]:
    item, doc = pair
    ts = item.last_modified_ms if item.last_modified_ms is not None else (
        doc.capture_ts_ms if (doc is not None and doc.capture_ts_ms is not None) else None
    )
    return (0 if ts is not None else 1, ts if ts is not None else 0, item.selection_order)


def create_smart_batch(
    db: Session,
    *,
    file_items: list[tuple[str, bytes, int | None]],
    source_channel: str = "file_upload",
    paper_file_no: str | None = None,
    device_label: str = "unknown",
    staff_id: str | None = None,
    storage: FileStorage | None = None,
) -> SmartBatch:
    """Save originals unchanged, sort by capture timestamp then selection order (D27), and queue OCR."""
    if not file_items:
        raise ValueError("No files uploaded for Smart batch.")

    store = storage or get_storage()
    # Preserve File.lastModified ordering when timestamps exist, otherwise selection order (D27).
    indexed = [
        (0 if ts is not None else 1, ts if ts is not None else 0, idx, fname, content, ts)
        for idx, (fname, content, ts) in enumerate(file_items)
    ]
    indexed.sort(key=lambda r: (r[0], r[1], r[2]))

    now = utc_now_iso()
    batch = SmartBatch(
        id=new_id(),
        status="reading",
        paper_file_no=paper_file_no,
        edits_count=0,
        edit_types_json="[]",
        created_by=staff_id,
        device_label=device_label,
        created_at=now,
        updated_at=now,
    )
    db.add(batch)
    db.flush()

    doc_ids: list[str] = []
    for pos, (_, _, _, fname, content, ts) in enumerate(indexed):
        doc, _ = store_uploaded_file(
            db,
            filename=fname,
            content=content,
            bill_id=None,
            page_no=1,
            source_channel=source_channel,
            device_label=device_label,
            staff_id=staff_id,
            capture_ts_ms=ts,
            storage=store,
        )
        item = SmartBatchItem(
            id=new_id(),
            batch_id=batch.id,
            document_id=doc.id,
            selection_order=pos,
            last_modified_ms=ts,
            filename=fname,
        )
        db.add(item)
        doc_ids.append(doc.id)

    db.flush()
    enqueue_batch_ocr(db, batch_id=batch.id, document_ids=doc_ids)
    record_audit(
        db,
        action="batch.create",
        entity="smart_batch",
        entity_id=batch.id,
        staff_id=staff_id,
        device_label=device_label,
        after={"total_files": len(doc_ids), "source_channel": source_channel},
    )
    return batch


def get_batch(db: Session, batch_id: str) -> SmartBatch | None:
    return db.get(SmartBatch, batch_id)


def get_batch_progress(db: Session, batch_id: str) -> dict[str, Any]:
    """Return live OCR completion stats and currently active filename for FR-CAP-11."""
    batch = get_batch(db, batch_id)
    if batch is None:
        raise ValueError("Smart batch not found.")

    jobs = list(
        db.scalars(
            select(OcrJob).where(OcrJob.batch_id == batch_id).order_by(OcrJob.created_at.asc(), OcrJob.id.asc())
        ).all()
    )
    items = list(db.scalars(select(SmartBatchItem).where(SmartBatchItem.batch_id == batch_id)).all())
    fname_by_doc = {it.document_id: it.filename for it in items}

    total = len(jobs)
    done = sum(1 for j in jobs if j.status in {"done", "failed"})
    running = sum(1 for j in jobs if j.status == "running")
    queued = sum(1 for j in jobs if j.status == "queued")
    failed = sum(1 for j in jobs if j.status == "failed")
    active_job = next((j for j in jobs if j.status == "running"), None) or next(
        (j for j in jobs if j.status == "queued"), None
    )

    return {
        "batch_id": batch.id,
        "status": batch.status,
        "total": total,
        "done": done,
        "running": running,
        "queued": queued,
        "failed": failed,
        "current_filename": fname_by_doc.get(active_job.document_id) if active_job else None,
        "ready_for_review": batch.status in {"review", "created"},
    }


def _build_batch_page_refs(
    db: Session,
    batch_id: str,
) -> tuple[list[BatchPageRef], dict[str, tuple[Document, SmartBatchItem, OcrJob | None, int, int]]]:
    """Expand batch documents (including multi-page PDFs) into BatchPageRef objects."""
    items = list(
        db.scalars(
            select(SmartBatchItem)
            .where(SmartBatchItem.batch_id == batch_id)
            .order_by(SmartBatchItem.selection_order.asc())
        ).all()
    )
    docs = {d.id: d for it in items if (d := get_active_document(db, it.document_id)) is not None}
    jobs = list(
        db.scalars(
            select(OcrJob).where(OcrJob.batch_id == batch_id).order_by(OcrJob.created_at.desc())
        ).all()
    )
    job_by_doc: dict[str, OcrJob] = {}
    for j in jobs:
        if j.document_id not in job_by_doc:
            job_by_doc[j.document_id] = j

    ordered_pairs = sorted([(it, docs.get(it.document_id)) for it in items], key=_item_sort_key)
    page_refs: list[BatchPageRef] = []
    meta_by_page_id: dict[str, tuple[Document, SmartBatchItem, OcrJob | None, int, int]] = {}

    for item, doc in ordered_pairs:
        if doc is None:
            continue
        job = job_by_doc.get(doc.id)
        feats_list = deserialize_page_features(job.result_json) if job and job.status == "done" else []
        if not feats_list:
            # Failed/empty OCR still enters Group Review as Not sure so nothing is silently lost (D26).
            feats_list = [PageFeatures(page_no=1, page_role="unknown", doc_type="purchase_bill", ocr_confidence=0.0)]

        total_subpages = len(feats_list)
        for p_idx, feat in enumerate(feats_list, start=1):
            page_id = f"{doc.id}:{p_idx}"
            preview_url = f"/documents/{doc.id}/preview?page={p_idx}&v={doc.rotation_deg}"
            display_name = item.filename if total_subpages == 1 else f"{item.filename} (p.{p_idx}/{total_subpages})"
            eff_ts = item.last_modified_ms if item.last_modified_ms is not None else doc.capture_ts_ms
            page_refs.append(
                BatchPageRef(
                    page_id=page_id,
                    doc_id=doc.id,
                    pdf_page_index=p_idx,
                    filename=display_name,
                    selection_order=item.selection_order * 100 + p_idx,
                    last_modified_ms=eff_ts,
                    rotation_deg=doc.rotation_deg,
                    preview_url=preview_url,
                    features=feat,
                )
            )
            meta_by_page_id[page_id] = (doc, item, job, p_idx, total_subpages)

    return page_refs, meta_by_page_id


def finalize_batch_ocr_if_ready(db: Session, *, batch_id: str) -> bool:
    """Compute Smart batch grouping once all batch OCR jobs finish (FR-CAP-11 / FR-CAP-12)."""
    batch = get_batch(db, batch_id)
    if batch is None or batch.status == "created":
        return False

    jobs = list(db.scalars(select(OcrJob).where(OcrJob.batch_id == batch_id)).all())
    if jobs and any(j.status in {"queued", "running"} for j in jobs):
        return False

    page_refs, _ = _build_batch_page_refs(db, batch_id)
    suggested = group_batch_pages(batch_id, page_refs)
    serialized = json.dumps(suggested, ensure_ascii=False)
    batch.suggested_json = serialized
    if batch.status == "reading" or not batch.final_json:
        batch.final_json = serialized
        batch.status = "review"
    batch.updated_at = utc_now_iso()
    db.flush()
    return True


def _hydrate_page_card(
    page_ref: BatchPageRef,
    *,
    is_extra: bool = False,
) -> dict[str, Any]:
    f = page_ref.features
    return {
        "page_id": page_ref.page_id,
        "doc_id": page_ref.doc_id,
        "pdf_page_index": page_ref.pdf_page_index,
        "filename": page_ref.filename,
        "preview_url": page_ref.preview_url,
        "rotation_deg": page_ref.rotation_deg,
        "page_role": "extra" if is_extra else f.page_role,
        "doc_type": f.doc_type,
        "copy_label": f.copy_label,
        "bill_no": f.bill_no,
        "supplier_name": f.supplier_name,
        "total_minor": f.total_minor,
        "page_subtotal": f.page_subtotal,
        "page_marker": f"{f.page_marker.current}/{f.page_marker.total}" if f.page_marker else None,
        "ocr_confidence": round(f.ocr_confidence * 100.0, 0),
        "is_extra": is_extra,
    }


def build_batch_review_data(db: Session, batch_id: str) -> dict[str, Any]:
    """Build complete template/view dictionary for Group Review (or live progress while reading)."""
    batch = get_batch(db, batch_id)
    if batch is None:
        raise ValueError("Smart batch not found.")

    progress = get_batch_progress(db, batch_id)
    if batch.status == "reading" and progress["total"] > 0 and progress["done"] >= progress["total"]:
        finalize_batch_ocr_if_ready(db, batch_id=batch_id)

    page_refs, _ = _build_batch_page_refs(db, batch_id)
    ref_by_id = {p.page_id: p for p in page_refs}
    state = _load_json_dict(batch.final_json or batch.suggested_json)

    groups_view: list[dict[str, Any]] = []
    for grp in state.get("groups", []):
        main_cards = [_hydrate_page_card(ref_by_id[pid]) for pid in grp.get("page_ids", []) if pid in ref_by_id]
        extra_cards = [
            _hydrate_page_card(ref_by_id[pid], is_extra=True)
            for pid in grp.get("extra_page_ids", [])
            if pid in ref_by_id
        ]
        if not main_cards and not extra_cards:
            continue
        groups_view.append({**grp, "pages": main_cards, "extra_pages": extra_cards})

    dups_view: list[dict[str, Any]] = []
    group_label_by_id = {
        g["group_id"]: (g.get("bill_no") or g.get("supplier_name") or g["group_id"])
        for g in groups_view
    }
    for d in state.get("duplicates", []):
        pid = d.get("page_id")
        if pid not in ref_by_id:
            continue
        dups_view.append(
            {
                **d,
                "page": _hydrate_page_card(ref_by_id[pid]),
                "target_group_label": group_label_by_id.get(d.get("target_group_id")),
            }
        )

    non_bills_view: list[dict[str, Any]] = []
    for nb in state.get("non_bills", []):
        pid = nb.get("page_id")
        if pid not in ref_by_id:
            continue
        non_bills_view.append({**nb, "page": _hydrate_page_card(ref_by_id[pid])})

    created_bills: list[dict[str, Any]] = []
    if batch.status == "created":
        for bid in state.get("created_bill_ids", []):
            created_bills.append({"bill_id": bid})

    return {
        "batch": batch,
        "progress": progress,
        "groups": groups_view,
        "duplicates": dups_view,
        "non_bills": non_bills_view,
        "selected_groups_count": sum(1 for g in groups_view if g.get("included")),
        "total_groups_count": len(groups_view),
        "unsure_count": sum(1 for g in groups_view if g.get("confidence") == "Not sure"),
        "created_bills": created_bills,
    }


def _record_edit(batch: SmartBatch, edit_type: str) -> None:
    batch.edits_count = int(batch.edits_count or 0) + 1
    types = _load_edit_types(batch.edit_types_json)
    types.append(edit_type)
    batch.edit_types_json = json.dumps(types, ensure_ascii=False)


def _find_group(groups: list[dict[str, Any]], group_id: str) -> dict[str, Any] | None:
    return next((g for g in groups if g.get("group_id") == group_id), None)


def _remove_page_everywhere(state: dict[str, Any], page_id: str) -> bool:
    removed = False
    for grp in state.get("groups", []):
        for key in ("page_ids", "extra_page_ids"):
            lst = grp.get(key, [])
            if page_id in lst:
                grp[key] = [p for p in lst if p != page_id]
                removed = True
    state["groups"] = [g for g in state.get("groups", []) if g.get("page_ids") or g.get("extra_page_ids")]
    before_dups = len(state.get("duplicates", []))
    state["duplicates"] = [d for d in state.get("duplicates", []) if d.get("page_id") != page_id]
    if len(state["duplicates"]) != before_dups:
        removed = True
    before_nb = len(state.get("non_bills", []))
    state["non_bills"] = [n for n in state.get("non_bills", []) if n.get("page_id") != page_id]
    if len(state["non_bills"]) != before_nb:
        removed = True
    return removed


def apply_batch_action(
    db: Session,
    *,
    batch_id: str,
    action: str,
    group_id: str | None = None,
    target_group_id: str | None = None,
    page_id: str | None = None,
    included: bool | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
    storage: FileStorage | None = None,
) -> SmartBatch:
    """Apply an interactive Group Review edit in <=3 taps and track edit telemetry (FR-CAP-13/20)."""
    batch = get_batch(db, batch_id)
    if batch is None:
        raise ValueError("Smart batch not found.")
    if batch.status != "review":
        raise ValueError("Batch can only be edited while in Group Review.")

    state = _load_json_dict(batch.final_json or batch.suggested_json)
    groups: list[dict[str, Any]] = state.setdefault("groups", [])
    duplicates: list[dict[str, Any]] = state.setdefault("duplicates", [])
    non_bills: list[dict[str, Any]] = state.setdefault("non_bills", [])
    ignored: list[str] = state.setdefault("ignored_page_ids", [])

    page_refs, meta_by_page_id = _build_batch_page_refs(db, batch_id)

    if action == "toggle_include":
        grp = _find_group(groups, group_id or "")
        if grp is None:
            raise ValueError("Group not found.")
        grp["included"] = (not bool(grp.get("included"))) if included is None else bool(included)
        _record_edit(batch, "toggle_include")

    elif action == "merge_groups":
        src = _find_group(groups, group_id or "")
        dst = _find_group(groups, target_group_id or "")
        if src is None or dst is None or src is dst:
            raise ValueError("Select two different groups to merge.")
        dst.setdefault("page_ids", []).extend(src.get("page_ids", []))
        dst.setdefault("extra_page_ids", []).extend(src.get("extra_page_ids", []))
        dst["included"] = True
        groups[:] = [g for g in groups if g.get("group_id") != src.get("group_id")]
        _record_edit(batch, "merge")

    elif action == "split_here":
        grp = _find_group(groups, group_id or "")
        if grp is None or not page_id:
            raise ValueError("Group and split page are required.")
        pids = list(grp.get("page_ids", []))
        if page_id not in pids or pids.index(page_id) == 0:
            raise ValueError("Pick a page after the first page to split here.")
        cut = pids.index(page_id)
        grp["page_ids"] = pids[:cut]
        new_grp = {
            "group_id": f"grp_{new_id()[:8]}",
            "page_ids": pids[cut:],
            "extra_page_ids": [],
            "confidence": grp.get("confidence", "Likely"),
            "pre_selected": True,
            "included": True,
            "reasons": ["Split manually during review"],
            "warnings": [],
        }
        ins_at = groups.index(grp) + 1
        groups.insert(ins_at, new_grp)
        _record_edit(batch, "split")

    elif action == "move_page":
        if not page_id or not target_group_id:
            raise ValueError("Page and destination group are required.")
        dst = _find_group(groups, target_group_id)
        if dst is None:
            raise ValueError("Destination group not found.")
        _remove_page_everywhere(state, page_id)
        dst.setdefault("page_ids", []).append(page_id)
        dst["included"] = True
        _record_edit(batch, "move_page")

    elif action == "separate_bill":
        if not page_id:
            raise ValueError("Page is required.")
        _remove_page_everywhere(state, page_id)
        groups.append(
            {
                "group_id": f"grp_{new_id()[:8]}",
                "page_ids": [page_id],
                "extra_page_ids": [],
                "confidence": "Likely",
                "pre_selected": True,
                "included": True,
                "reasons": ["Separated into its own bill during review"],
                "warnings": [],
            }
        )
        _record_edit(batch, "separate_bill")

    elif action in {"move_left", "move_right"}:
        grp = _find_group(groups, group_id or "")
        if grp is None or not page_id:
            raise ValueError("Group and page are required.")
        pids = list(grp.get("page_ids", []))
        if page_id in pids:
            idx = pids.index(page_id)
            if action == "move_left" and idx > 0:
                pids[idx - 1], pids[idx] = pids[idx], pids[idx - 1]
            elif action == "move_right" and idx + 1 < len(pids):
                pids[idx + 1], pids[idx] = pids[idx], pids[idx + 1]
            grp["page_ids"] = pids
        _record_edit(batch, "reorder")

    elif action == "rotate_page":
        if not page_id or page_id not in meta_by_page_id:
            raise ValueError("Page not found in batch.")
        doc, _, _, _, _ = meta_by_page_id[page_id]
        rotate_document(
            db,
            doc_id=doc.id,
            bill_id=None,
            angle_deg=90,
            staff_id=staff_id,
            device_label=device_label,
            storage=storage,
        )
        _record_edit(batch, "rotate")

    elif action == "delete_page":
        if not page_id:
            raise ValueError("Page is required.")
        _remove_page_everywhere(state, page_id)
        if page_id not in ignored:
            ignored.append(page_id)
        if page_id in meta_by_page_id:
            doc, _, _, _, total_subpages = meta_by_page_id[page_id]
            if total_subpages == 1:
                soft_delete_document(db, doc_id=doc.id, staff_id=staff_id, device_label=device_label)
        _record_edit(batch, "delete")

    elif action == "dup_keep_both":
        if not page_id:
            raise ValueError("Duplicate page is required.")
        _remove_page_everywhere(state, page_id)
        groups.append(
            {
                "group_id": f"grp_{new_id()[:8]}",
                "page_ids": [page_id],
                "extra_page_ids": [],
                "confidence": "Likely",
                "pre_selected": True,
                "included": True,
                "reasons": ["Kept as separate bill (duplicate copy review)"],
                "warnings": [],
            }
        )
        _record_edit(batch, "dup_keep_both")

    elif action == "dup_attach_copy":
        if not page_id:
            raise ValueError("Duplicate page is required.")
        dup_item = next((d for d in duplicates if d.get("page_id") == page_id), None)
        dst_id = target_group_id or (dup_item.get("target_group_id") if dup_item else None)
        dst = _find_group(groups, dst_id or "") or (groups[0] if groups else None)
        if dst is None:
            raise ValueError("No bill group available to attach this copy.")
        _remove_page_everywhere(state, page_id)
        dst.setdefault("extra_page_ids", []).append(page_id)
        _record_edit(batch, "dup_attach")

    elif action in {"dup_ignore", "non_bill_ignore"}:
        if not page_id:
            raise ValueError("Page is required.")
        _remove_page_everywhere(state, page_id)
        if page_id not in ignored:
            ignored.append(page_id)
        _record_edit(batch, "ignore_extra")

    elif action == "non_bill_attach":
        if not page_id or not target_group_id:
            raise ValueError("Choose a bill group to attach this page.")
        dst = _find_group(groups, target_group_id)
        if dst is None:
            raise ValueError("Destination group not found.")
        _remove_page_everywhere(state, page_id)
        dst.setdefault("extra_page_ids", []).append(page_id)
        _record_edit(batch, "non_bill_attach")

    elif action == "non_bill_make_bill":
        if not page_id:
            raise ValueError("Page is required.")
        _remove_page_everywhere(state, page_id)
        groups.append(
            {
                "group_id": f"grp_{new_id()[:8]}",
                "page_ids": [page_id],
                "extra_page_ids": [],
                "confidence": "Not sure",
                "pre_selected": False,
                "included": True,
                "reasons": ["Promoted from non-bill review"],
                "warnings": [],
            }
        )
        _record_edit(batch, "non_bill_make_bill")

    else:
        raise ValueError(f"Unsupported batch action: {action}")

    summarize_group_pages(batch.id, page_refs, groups)
    batch.final_json = json.dumps(state, ensure_ascii=False)
    batch.updated_at = utc_now_iso()
    db.flush()
    return batch


def create_bills_from_batch(
    db: Session,
    *,
    batch_id: str,
    selected_group_ids: list[str] | None = None,
    staff_id: str | None = None,
    device_label: str = "unknown",
    source_channel: str = "file_upload",
    storage: FileStorage | None = None,
) -> list[str]:
    """Confirm Group Review and materialize checked groups as Draft bills (FR-CAP-11 / FR-CAP-19 / FR-CAP-20)."""
    batch = get_batch(db, batch_id)
    if batch is None:
        raise ValueError("Smart batch not found.")

    state = _load_json_dict(batch.final_json or batch.suggested_json)
    if batch.status == "created":
        return [str(x) for x in state.get("created_bill_ids", [])]
    if batch.status != "review":
        raise ValueError("Batch is still reading OCR pages.")

    _, meta_by_page_id = _build_batch_page_refs(db, batch_id)

    groups: list[dict[str, Any]] = state.get("groups", [])
    allowed_set = set(selected_group_ids) if selected_group_ids is not None else None
    if allowed_set is not None:
        for grp in groups:
            grp["included"] = grp.get("group_id") in allowed_set

    store = storage or get_storage()
    created_bill_ids: list[str] = []

    for grp in groups:
        if not grp.get("included"):
            continue
        main_pids = [pid for pid in grp.get("page_ids", []) if pid in meta_by_page_id]
        extra_pids = [pid for pid in grp.get("extra_page_ids", []) if pid in meta_by_page_id]
        ordered_pids = [(pid, False) for pid in main_pids] + [(pid, True) for pid in extra_pids]
        if not ordered_pids:
            continue

        bill = create_draft_bill(
            db,
            paper_file_no=batch.paper_file_no,
            staff_id=staff_id,
            device_label=device_label,
            source_channel=source_channel,
        )

        for seq_no, (pid, is_extra) in enumerate(ordered_pids, start=1):
            src_doc, _, src_job, pdf_page_idx, total_subpages = meta_by_page_id[pid]
            feats_list = deserialize_page_features(src_job.result_json) if src_job else []
            feat_role = (
                feats_list[pdf_page_idx - 1].page_role
                if 1 <= pdf_page_idx <= len(feats_list)
                else src_doc.page_role
            )
            assigned_role = "extra" if is_extra else feat_role
            copy_lbl = (
                feats_list[pdf_page_idx - 1].copy_label
                if 1 <= pdf_page_idx <= len(feats_list)
                else src_doc.copy_label
            )

            if total_subpages == 1 and src_doc.bill_id is None:
                # Attach single-page original document straight to Draft bill cleanly.
                src_doc.bill_id = bill.id
                src_doc.page_no = seq_no
                src_doc.page_role = assigned_role
                src_doc.copy_label = copy_lbl
                db.flush()

                if src_job is not None:
                    src_job.bill_id = bill.id
                    src_job.batch_id = None
                    db.flush()
            else:
                # Multi-page PDF split (FR-CAP-19): keep source PDF intact, create derived single-page PDF.
                split_doc = create_split_pdf_page_document(
                    db,
                    source_doc=src_doc,
                    pdf_page_index_1based=pdf_page_idx,
                    bill_id=bill.id,
                    page_no=seq_no,
                    page_role=assigned_role,
                    copy_label=copy_lbl,
                    staff_id=staff_id,
                    device_label=device_label,
                    storage=store,
                )
                raw_text, sliced_json = slice_serialized_page(
                    src_job.result_json if src_job else None,
                    pdf_page_idx,
                    assigned_page_no=seq_no,
                )
                split_job = OcrJob(
                    id=new_id(),
                    bill_id=bill.id,
                    batch_id=None,
                    document_id=split_doc.id,
                    status=src_job.status if src_job else "done",
                    engine=src_job.engine if src_job else "pypdfium2",
                    raw_text=raw_text,
                    result_json=sliced_json,
                    error_message=src_job.error_message if src_job else None,
                    finished_at=src_job.finished_at if src_job else utc_now_iso(),
                    created_at=utc_now_iso(),
                )
                db.add(split_job)
                db.flush()

        # Re-run multi-page parser across the finalized page sequence immediately (FR-OCR-11).
        rebuild_bill_ocr_summary(db, bill.id)
        created_bill_ids.append(bill.id)

    now = utc_now_iso()
    state["created_bill_ids"] = created_bill_ids
    final_serialized = json.dumps(state, ensure_ascii=False)
    batch.final_json = final_serialized
    batch.created_bill_ids_json = json.dumps(created_bill_ids, ensure_ascii=False)
    batch.status = "created"
    batch.updated_at = now

    zero_edit = int(batch.edits_count or 0) == 0
    log = GroupingLog(
        id=new_id(),
        batch_id=batch.id,
        suggested_json=batch.suggested_json or "{}",
        final_json=final_serialized,
        edits_count=int(batch.edits_count or 0),
        edit_types_json=batch.edit_types_json or "[]",
        created_at=now,
    )
    db.add(log)
    db.flush()

    record_audit(
        db,
        action="batch.create_bills",
        entity="smart_batch",
        entity_id=batch.id,
        staff_id=staff_id,
        device_label=device_label,
        after={
            "created_bill_ids": created_bill_ids,
            "edits_count": batch.edits_count,
            "zero_edit": zero_edit,
        },
    )
    return created_bill_ids


def get_grouping_report(db: Session) -> dict[str, Any]:
    """Summarize Smart batch grouping accuracy & human edits (FR-CAP-20)."""
    logs = list(db.scalars(select(GroupingLog).order_by(GroupingLog.created_at.desc())).all())
    total_batches = len(logs)
    zero_edit_batches = 0
    total_edits = 0
    total_bills_created = 0
    counter: Counter[str] = Counter()
    recent_rows: list[dict[str, Any]] = []

    for row in logs:
        s_dict = _load_json_dict(row.suggested_json)
        f_dict = _load_json_dict(row.final_json)
        s_count = len(s_dict.get("groups", []))
        c_count = len(f_dict.get("created_bill_ids", [])) or len(f_dict.get("groups", []))
        is_zero = int(row.edits_count or 0) == 0
        if is_zero:
            zero_edit_batches += 1
        total_edits += int(row.edits_count or 0)
        total_bills_created += c_count
        for et in _load_edit_types(row.edit_types_json):
            counter[et] += 1
        if len(recent_rows) < 25:
            recent_rows.append(
                {
                    "created_at": row.created_at,
                    "suggested_groups_count": s_count,
                    "final_groups_count": c_count,
                    "edits_count": int(row.edits_count or 0),
                    "zero_edit": is_zero,
                }
            )

    zero_edit_pct = round((zero_edit_batches / total_batches) * 100.0, 1) if total_batches else 0.0
    return {
        "total_batches": total_batches,
        "zero_edit_batches": zero_edit_batches,
        "zero_edit_pct": zero_edit_pct,
        "total_edits": total_edits,
        "total_bills_created": total_bills_created,
        "edit_type_counts": counter.most_common(),
        "recent_logs": recent_rows,
    }
