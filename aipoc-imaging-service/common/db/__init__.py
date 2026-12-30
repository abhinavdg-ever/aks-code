"""Storage helpers for core-pipeline: each function calls the method of the same name on the
store ``connect()`` yields (``CosmosStore``, or ``MemoryStore`` for --skip-db-write).
"""
from __future__ import annotations

import contextlib
import hashlib
import logging
import os
from typing import Any, Iterator, Optional, Sequence

from common.db.memory_store import (  # noqa: E402
    MemoryStore,
    disable_skip_db_write,
    enable_skip_db_write,
    get_memory_store,
    is_skip_db_write,
    test_chart_name,
    source_record_id,
)

logger = logging.getLogger(__name__)

# Re-export for callers (cli / runner / api).
__all_memory__ = (
    "MemoryStore",
    "disable_skip_db_write",
    "enable_skip_db_write",
    "get_memory_store",
    "is_skip_db_write",
    "test_chart_name",
    "source_record_id",
)


# Default sized for BATCH_WORKERS=4 × STAGE_WORKERS=4 + headroom. A batch that
# violates workers × STAGE_WORKERS + headroom ≤ DB_POOL_MAX is rejected at the
# API rather than discovered as a PoolTimeout under load.
DB_POOL_MAX = int(os.environ.get("DB_POOL_MAX") or "20")



@contextlib.contextmanager
def connect() -> Iterator[Any]:
    """Lease a connection. Commits on clean exit, rolls back on exception.

    When ``--skip-db-write`` / ``SKIP_DB_WRITE`` is active, yields the process
    MemoryStore instead of the Cosmos store.
    """
    if is_skip_db_write():
        yield get_memory_store()
        return

    from common.db.cosmos_store import get_cosmos_store

    yield get_cosmos_store()
    return


# ---------------------------------------------------------------------------
# Page quality placeholder
# ---------------------------------------------------------------------------
# There is no longer a quality placeholder. The ocr_quality stage writes a
# measured grade from quality_analyzer (0–10 → quality_score in [0,1]) plus
# quality_detail JSONB. See modules/image_preprocess/quality_analyzer.py.


def sha256_text(text: Optional[str]) -> str:
    return hashlib.sha256((text or "").encode("utf-8", "replace")).hexdigest()


def sha256_file(path: Any, chunk: int = 1 << 20) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        while True:
            block = fh.read(chunk)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Stage registry
# ---------------------------------------------------------------------------

DONE_STATUSES = frozenset({"completed", "skipped"})


def list_stages(conn: Any, *, phase1_only: bool = True) -> list[dict[str, Any]]:
    """Ordered pipeline stages, straight out of the pipeline_stage table."""
    return conn.list_stages(phase1_only=phase1_only)


# ---------------------------------------------------------------------------
# chart_list / page_list
# ---------------------------------------------------------------------------


def upsert_chart(
    conn: Any,
    *,
    chart_name: str,
    page_count: Optional[int] = None,
    status: Optional[str] = None,
    current_stage: Optional[str] = None,
    current_pass: Optional[int] = None,
    source: Optional[str] = None,
    blob_container: Optional[str] = None,
    blob_path: Optional[str] = None,
    output_path: Optional[str] = None,
    run_id: Optional[str] = None,
    batch_id: Optional[str] = None,
) -> dict[str, Any]:
    """Insert or update one chart. Atomic on the UNIQUE (chart_name) index.

    `source` never downgrades: a chart first seen by the manifest sweeper and
    later actually ingested becomes 'blob'/'local' and stays there.

    A call that changes nothing (a bulk run re-registering a chart it already has)
    does not write the row, so updated_at, which review-ui shows as Last Run At,
    keeps the chart's last real change instead of the time the batch was queued.
    """
    return conn.upsert_chart(chart_name=chart_name, page_count=page_count, status=status, current_stage=current_stage, current_pass=current_pass, source=source, blob_container=blob_container, blob_path=blob_path, output_path=output_path, run_id=run_id, batch_id=batch_id)


def set_chart_output_path(conn: Any, chart_id: int, output_path: str) -> None:
    return conn.set_chart_output_path(chart_id, output_path)


def set_chart_status(
    conn: Any,
    chart_id: int,
    status: str,
    *,
    current_stage: Optional[str] = None,
    current_pass: Optional[int] = None,
) -> None:
    return conn.set_chart_status(chart_id, status, current_stage=current_stage, current_pass=current_pass)


def set_chart_quality(conn: Any, chart_id: int, *, chart_quality: Optional[float],
                      chart_quality_detail: Optional[dict[str, Any]]) -> None:
    """Chart quality, written by imaging_final: readable pages /
    pages with a readability answer, and every No with its reason. A database not migrated yet
    (no column) is left alone."""
    return conn.set_chart_quality(chart_id, chart_quality=chart_quality, chart_quality_detail=chart_quality_detail)


def get_chart(conn: Any, chart_id: int) -> Optional[dict[str, Any]]:
    return conn.get_chart(chart_id)


def get_chart_by_name(conn: Any, chart_name: str) -> Optional[dict[str, Any]]:
    return conn.get_chart_by_name(chart_name)


def upsert_pages(
    conn: Any,
    chart_id: int,
    pages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """pages: [{page_name, page_number, image_sha256?, file_size_bytes?}, ...]

    New rows default to ``use_corrected=false`` and ``image_path=pages/<name>``.
    On conflict those two columns are left alone so a resume does not wipe
    values written by the quality stage.
    """
    return conn.upsert_pages(chart_id, pages)


def set_languages(conn: Any, chart_id: int, *, chart_language: str, page_languages: dict[int, str],
                  page_shares: Optional[dict[int, float]] = None, chart_share: Optional[float] = None) -> None:
    """chart_list.language and page_list.language, written by the section_headers stage once every OCR engine has read the chart.
    A database not migrated yet is left alone."""
    return conn.set_languages(chart_id, chart_language=chart_language, page_languages=page_languages, page_shares=page_shares, chart_share=chart_share)


def upsert_chart_sequencing(conn: Any, chart_id: int, *, chart_name: Optional[str], method: Optional[str],
                            confidence: Optional[float], min_confidence: Optional[float],
                            p_out_of_order: Optional[float], pages_moved: Optional[int],
                            main_pages: Optional[int]) -> None:
    """chart_sequencing_results: the
    page_sequencing stage's chart summary, one row per chart. A database not migrated yet
 is left alone."""
    return conn.upsert_chart_sequencing(chart_id, chart_name=chart_name, method=method, confidence=confidence, min_confidence=min_confidence, p_out_of_order=p_out_of_order, pages_moved=pages_moved, main_pages=main_pages)


def set_page_image_source(
    conn: Any,
    page_id: int,
    *,
    use_corrected: bool,
    image_path: str,
) -> None:
    """Record which workspace image stages should read for this page."""
    return conn.set_page_image_source(page_id, use_corrected=use_corrected, image_path=image_path)


def list_pages(conn: Any, chart_id: int) -> list[dict[str, Any]]:
    return conn.list_pages(chart_id)


# ---------------------------------------------------------------------------
# page_stage_status — per-page, per-stage, per-pass progress
# ---------------------------------------------------------------------------


def init_page_stages(
    conn: Any,
    chart_id: int,
    *,
    stages: Optional[Sequence[tuple[str, int]]] = None,
) -> int:
    """Seed 'pending' rows for every (page, stage, pass). Idempotent."""
    return conn.init_page_stages(chart_id, stages=stages)


def set_page_stage(
    conn: Any,
    *,
    chart_id: int,
    page_id: int,
    stage_name: str,
    status: str,
    pass_no: int = 1,
    error_message: Optional[str] = None,
    skip_reason: Optional[str] = None,
) -> None:
    return conn.set_page_stage(chart_id=chart_id, page_id=page_id, stage_name=stage_name, status=status, pass_no=pass_no, error_message=error_message, skip_reason=skip_reason)


def set_pages_stage(
    conn: Any,
    *,
    chart_id: int,
    page_ids: Sequence[int],
    stage_name: str,
    status: str,
    pass_no: int = 1,
    skip_reason: Optional[str] = None,
) -> None:
    """Bulk form of set_page_stage — one statement for a whole page set."""
    return conn.set_pages_stage(chart_id=chart_id, page_ids=page_ids, stage_name=stage_name, status=status, pass_no=pass_no, skip_reason=skip_reason)


def get_stage_status_map(
    conn: Any, chart_id: int, stage_name: str, pass_no: int = 1
) -> dict[int, str]:
    return conn.get_stage_status_map(chart_id, stage_name, pass_no)


def pages_needing_stage(
    conn: Any,
    chart_id: int,
    stage_name: str,
    pass_no: int = 1,
    *,
    force: bool = False,
) -> set[int]:
    """Page ids this stage still has to do.

    This is what makes a re-run resumable: pages already `completed` or
    `skipped` are not redone, so a crash on page 400 of 500 does not re-bill
    Azure Document Intelligence for the first 399. `force=True` reprocesses
    everything (the /run?force=true resume path).
    """
    return conn.pages_needing_stage(chart_id, stage_name, pass_no, force=force)


def reset_stage(conn: Any, chart_id: int, stage_name: str, pass_no: int = 1) -> None:
    """Put a stage back to pending for every page (targeted re-run)."""
    return conn.reset_stage(chart_id, stage_name, pass_no)


def reset_pages_stage(
    conn: Any,
    chart_id: int,
    page_ids: Sequence[int],
    stage_name: str,
    pass_no: int = 1,
) -> int:
    """Put selected pages back to pending for one stage (gate-delta reopen)."""
    return conn.reset_pages_stage(chart_id, page_ids, stage_name, pass_no)


def clear_stuck_processing(conn: Any, chart_id: int) -> int:
    """Turn abandoned ``processing`` page rows back to ``pending`` (resume).

    A killed worker / timeout can leave pages stuck in ``processing``; resume
    must treat them as still todo. ``pages_needing_stage`` already includes
    them; this cleans the status so the UI does not show a forever-running page.
    """
    return conn.clear_stuck_processing(chart_id)


# ---------------------------------------------------------------------------
# pipeline_jobs
# ---------------------------------------------------------------------------


def create_job(
    conn: Any,
    *,
    chart_id: Optional[int],
    stage_name: str,
    status: str = "queued",
    pass_no: int = 1,
    queue_name: str = "default",
    worker_id: Optional[str] = None,
    pages_total: Optional[int] = None,
) -> int:
    return conn.create_job(chart_id=chart_id, stage_name=stage_name, status=status, pass_no=pass_no, queue_name=queue_name, worker_id=worker_id, pages_total=pages_total)


def update_job(
    conn: Any,
    job_id: int,
    *,
    status: Optional[str] = None,
    error_message: Optional[str] = None,
    started: bool = False,
    completed: bool = False,
    chart_id: Optional[int] = None,
    pages_total: Optional[int] = None,
    pages_done: Optional[int] = None,
    pages_failed: Optional[int] = None,
    pages_skipped: Optional[int] = None,
    worker_id: Optional[str] = None,
) -> None:
    return conn.update_job(job_id, status=status, error_message=error_message, started=started, completed=completed, chart_id=chart_id, pages_total=pages_total, pages_done=pages_done, pages_failed=pages_failed, pages_skipped=pages_skipped, worker_id=worker_id)


def heartbeat_job(conn: Any, job_id: int, *, lease_seconds: int = 300) -> None:
    return conn.heartbeat_job(job_id, lease_seconds=lease_seconds)


# ---------------------------------------------------------------------------
# OCR + quality
# ---------------------------------------------------------------------------


def upsert_ocr_result(
    conn: Any,
    *,
    chart_id: int,
    page_id: int,
    ocr_type: str,
    raw_text: Optional[str],
) -> None:
    return conn.upsert_ocr_result(chart_id=chart_id, page_id=page_id, ocr_type=ocr_type, raw_text=raw_text)


def get_ocr_texts(conn: Any, chart_id: int, ocr_type: str) -> dict[int, str]:
    """All page text for one engine in one query — no per-page file re-parsing."""
    return conn.get_ocr_texts(chart_id, ocr_type)


def get_ocr_contents(conn: Any, chart_id: int, ocr_type: str) -> dict[int, str]:
    """get_ocr_texts with each page's text taken out of its JSON: {page_id: text}. The
    Docling / Doc Intel rows hold the whole page (document, words, polygons), 10-20x the text; a stage that
    only reads the text keeps this instead. Rows are unwrapped one at a time. Same keys as get_ocr_texts;
    each value is an OcrContent, which unwrap_ocr_content / best_page_text read as they read the row."""
    from apps.worker.stages._support import OcrContent, unwrap_ocr_content

    return {page_id: OcrContent(unwrap_ocr_content(raw))
            for page_id, raw in iter_ocr_texts(conn, chart_id, ocr_type)}


def iter_ocr_texts(conn: Any, chart_id: int, ocr_type: str) -> Iterator[tuple[int, str]]:
    """(page_id, raw_text) for one engine; each row becomes a Python string only as it is reached."""
    return conn.iter_ocr_texts(chart_id, ocr_type)


def get_ocr_text(conn: Any, chart_id: int, page_id: int, ocr_type: str) -> Optional[str]:
    """One page's text for one engine. None when the page has none."""
    return conn.get_ocr_text(chart_id, page_id, ocr_type)


def upsert_quality(
    conn: Any,
    *,
    chart_id: int,
    page_id: int,
    printed_or_handwritten: Optional[str],
    orientation_angle: Optional[float] = None,
    tilt_angle: Optional[float] = None,
    mirrored: Optional[bool] = None,
    rotation_applied: bool = False,
    hw_method: Optional[str] = None,
    hw_confidence: Optional[float] = None,
    quality_tag: Optional[str] = None,
    quality_score: Optional[float] = None,
    quality_detail: Optional[dict[str, Any]] = None,
    input_dpi: Optional[float] = None,
    document_type: Optional[str] = None,
    handwritten_probability: Optional[float] = None,
    is_visible: Optional[bool] = None,
    handwritten_area_pct: Optional[float] = None,
    review_required: Optional[bool] = None,
) -> None:
    """Upsert one page's quality / HW / page-type / rotation row. ``review_required`` is accepted and not
    stored (column dropped by schema/pending/2026-12-27_drop_unused_columns.sql)."""
    return conn.upsert_quality(chart_id=chart_id, page_id=page_id, printed_or_handwritten=printed_or_handwritten, orientation_angle=orientation_angle, tilt_angle=tilt_angle, mirrored=mirrored, rotation_applied=rotation_applied, hw_method=hw_method, hw_confidence=hw_confidence, quality_tag=quality_tag, quality_score=quality_score, quality_detail=quality_detail, input_dpi=input_dpi, document_type=document_type, handwritten_probability=handwritten_probability, is_visible=is_visible, handwritten_area_pct=handwritten_area_pct, review_required=review_required)


def set_rotation(
    conn: Any,
    *,
    chart_id: int,
    page_id: int,
    orientation_angle: float,
    tilt_angle: float,
    mirrored: bool,
    rotation_applied: bool,
    confidences: dict[str, float],
    detail: dict[str, Any],
) -> None:
    """The rotation stage's row: the turn, flip and tilt, their
    confidences merged into ``quality_detail.confidences`` and the decision into
    ``quality_detail.rotation``. Every other column (the quality stage's) is left alone."""
    return conn.set_rotation(chart_id=chart_id, page_id=page_id, orientation_angle=orientation_angle, tilt_angle=tilt_angle, mirrored=mirrored, rotation_applied=rotation_applied, confidences=confidences, detail=detail)


def get_quality_map(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    return conn.get_quality_map(chart_id)


def set_quality_tag(
    conn: Any,
    *,
    page_id: int,
    quality_tag: Optional[str],
    quality_detail: dict[str, Any],
    review_required: Optional[bool],
    is_readable: Optional[bool] = None,
    readability: Optional[dict[str, Any]] = None,
    quality_score: Optional[float] = None,
) -> None:
    """Re-grade one page after stage 1 (the Docling / Tesseract overlap check). ``quality_score``
: the score capped into the new grade's band, when given. ``is_readable``
: written when the column exists; ``readability``
    (Readability v2): readability_confidence / _rule, each when its column exists. ``review_required``
    is accepted and not stored."""
    return conn.set_quality_tag(page_id=page_id, quality_tag=quality_tag, quality_detail=quality_detail, review_required=review_required, is_readable=is_readable, readability=readability, quality_score=quality_score)


# Page decisions read document_type. Printed and visual pages are read as
# printed text; every other type (handwritten, form, blank, uncertain) skips
# the Tesseract blank/junk pass and is judged on final OCR.
PRINTED_TYPES = frozenset({"printed", "visual"})
# A row written before document_type existed falls back to the old label.
# HW stage methods for a page with no ink: an empty sheet, or faint marks only.
NO_INK_HW_METHODS = frozenset({"blank_page", "faint_marks_only"})

def page_type(quality_row: Optional[dict[str, Any]]) -> str:
    """The page's document_type, lowercase; '' when it was never classified."""
    if not quality_row:
        return ""
    doc = str(quality_row.get("document_type") or "").strip().lower()
    if doc:
        return doc
    legacy = str(quality_row.get("printed_or_handwritten") or "").strip().lower()
    return "form" if legacy == "mixed" else legacy


def is_printed_type(document_type: str) -> bool:
    return document_type in PRINTED_TYPES


def handwritten_page_ids(conn: Any, chart_id: int) -> set[int]:
    return conn.handwritten_page_ids(chart_id)


def non_printed_page_ids(conn: Any, chart_id: int) -> set[int]:
    """Pages whose OCR text alone is not trusted (modules/ocr/routing.text_unsure): Printed Low,
    Mixed, Handwritten, Form, Visual, Uncertain. The duplicate check compares their images too.
    Not a page the HW stage found no ink on, nor one typed Blank."""
    return conn.non_printed_page_ids(chart_id)


def low_quality_page_ids(conn: Any, chart_id: int) -> set[int]:
    """Pages with measured quality_tag = low — skip blank/junk pass 1."""
    return conn.low_quality_page_ids(chart_id)


def high_quality_printed_page_ids(conn: Any, chart_id: int) -> set[int]:
    """High-quality printed pages — Azure final2 is skipped (final1 is enough). Visual
    pages are not skipped: only printed + high."""
    return conn.high_quality_printed_page_ids(chart_id)


def page_blocks_prelim(
    quality_row: Optional[dict[str, Any]],
) -> bool:
    """True when prelim text must not be used (any non-printed type, or low quality)."""
    if not quality_row:
        return False
    kind = page_type(quality_row)
    tag = str(quality_row.get("quality_tag") or "").strip().lower()
    if kind and not is_printed_type(kind):
        return True
    if tag == "low":
        return True
    return False


# ---------------------------------------------------------------------------
# blank / junk / duplicate
# ---------------------------------------------------------------------------




def upsert_blank_junk(
    conn: Any,
    *,
    chart_id: int,
    page_id: int,
    blank_junk_flag: str,
    pass_no: int,
    ocr_source: str,
    junk_subtype: Optional[str] = None,
    duplicate_of_page_id: Optional[int] = None,
    confidence: Optional[float] = None,
    reason: Optional[str] = None,
    is_final: bool = False,
    duplicate_confidence: Optional[float] = None,
    page_match_score: Optional[float] = None,
    encounter_match_score: Optional[float] = None,
) -> None:
    """Write one pass's verdict. `is_final` is set separately by mark_final
    so that exactly one row per page carries it. ``duplicate_confidence`` is the
    page's highest duplicate similarity (None when it was never compared). The page / encounter match
    scores are accepted and not stored."""
    return conn.upsert_blank_junk(chart_id=chart_id, page_id=page_id, blank_junk_flag=blank_junk_flag, pass_no=pass_no, ocr_source=ocr_source, junk_subtype=junk_subtype, duplicate_of_page_id=duplicate_of_page_id, confidence=confidence, reason=reason, is_final=is_final, duplicate_confidence=duplicate_confidence, page_match_score=page_match_score, encounter_match_score=encounter_match_score)


def delete_blank_junk(
    conn: Any,
    chart_id: int,
    pass_no: int,
    page_ids: Sequence[int],
) -> None:
    """Drop this pass's verdicts for pages the pass is skipping.

    A leftover row from an earlier run is still the highest pass, so
    ``mark_blank_junk_final`` would keep it over the verdict that should stand.
    """
    return conn.delete_blank_junk(chart_id, pass_no, page_ids)


def mark_blank_junk_final(conn: Any, chart_id: int) -> None:
    """Stamp the highest pass per page as the final verdict.

    Runs in two statements because a partial unique index on (page_id) WHERE
    is_final rejects a moment where two rows for one page are both final.
    """
    return conn.mark_blank_junk_final(chart_id)


def get_blank_junk_reasons(conn: Any, chart_id: int, *, pass_no: int) -> dict[int, str]:
    """page_id -> one pass's verdict reason (blank_junk_classification.reason)."""
    return conn.get_blank_junk_reasons(chart_id, pass_no=pass_no)


def get_blank_junk_flags(
    conn: Any,
    chart_id: int,
    *,
    pass_no: Optional[int] = None,
    final_only: bool = False,
) -> dict[int, str]:
    return conn.get_blank_junk_flags(chart_id, pass_no=pass_no, final_only=final_only)


def revise_blank_junk_final(
    conn: Any,
    page_id: int,
    *,
    blank_junk_flag: str,
    duplicate_of_page_id: Optional[int],
    reason: str,
    junk_subtype: Optional[str] = None,
    confidence: Optional[float] = None,
) -> None:
    """Change a page's final blank / junk verdict in place: continuity's duplicate check
    (modules/continuity/duplicates.py) makes a partial duplicate a duplicate, or a
    duplicate a Main page with duplicate content; its short-page check
    (modules/continuity/short_pages.py) makes a Main page Junk / Others.
    ``junk_subtype`` / ``confidence`` change only when given; a page that is no longer
    junk loses its subtype."""
    return conn.revise_blank_junk_final(page_id, blank_junk_flag=blank_junk_flag, duplicate_of_page_id=duplicate_of_page_id, reason=reason, junk_subtype=junk_subtype, confidence=confidence)


def get_blank_junk_final(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    """The verdict every later stage reads, per page: flag, junk_subtype, confidence, reason.

: the blank / junk stage's own verdict; the LLM's answer goes to Final (LLM) only
    (imaging_final_llm). ``raw_*`` keys kept for readers (the same values)."""
    return conn.get_blank_junk_final(chart_id)


def _number(value: Any) -> Optional[float]:
    try:
        return None if value is None else float(value)
    except (TypeError, ValueError):
        return None


def blank_junk_effective(row: dict[str, Any]) -> dict[str, Any]:
    """A blank_junk_classification row as later stages read it (the stage's own verdict)."""
    return {**row, "raw_blank_junk_flag": row.get("blank_junk_flag"), "raw_junk_subtype": row.get("junk_subtype"),
            "raw_confidence": row.get("confidence"), "duplicate_confidence": _number(row.get("duplicate_confidence"))}


# ---------------------------------------------------------------------------
# DOS
# ---------------------------------------------------------------------------


def upsert_dos(
    conn: Any,
    *,
    chart_id: int,
    page_id: int,
    date_of_service_from: Optional[str],
    date_of_service_to: Optional[str],
    date_of_service_from_doclevel: Optional[str],
    date_of_service_to_doclevel: Optional[str],
    confidence: Optional[float],
    all_dates: Optional[Sequence[dict[str, Any]]] = None,
    extraction_method: Optional[str] = None,
) -> None:
    """One row per page: the single page/document-level pairs plus every date.

    `all_dates` is accepted and not stored.
"""
    return conn.upsert_dos(chart_id=chart_id, page_id=page_id, date_of_service_from=date_of_service_from, date_of_service_to=date_of_service_to, date_of_service_from_doclevel=date_of_service_from_doclevel, date_of_service_to_doclevel=date_of_service_to_doclevel, confidence=confidence, all_dates=all_dates, extraction_method=extraction_method)


def set_llm_review_required(conn: Any, *, chart_id: int, page_id: int, value: dict[str, Any]) -> None:
    """The page's LLM review, one entry per check (common/llm_review.py). Cosmos only (the page document's
    ``llm_review_required``); the SQL store keeps no column for it, so this is a no-op there."""
    return conn.set_llm_review_required(chart_id=chart_id, page_id=page_id, value=value)


def set_chart_llm_review(conn: Any, *, chart_id: int, value: dict[str, Any]) -> None:
    """The chart's LLM review per check and in total (common/llm_review.py). Cosmos only (the chart document's
    ``llm_review_required``); a no-op on the SQL store."""
    return conn.set_chart_llm_review(chart_id=chart_id, value=value)


def set_readability_llm(conn: Any, *, chart_id: int, page_id: int, value: dict[str, Any]) -> None:
    """A page's Extracted (LLM) readability: the LLM's
    answer for a Q1 page, kept apart from the rules' answer as ``quality_detail.readability_llm``
    ({is_readable, cause, confidence, method, reason, review}). Final reads it where method is llm."""
    return conn.set_readability_llm(chart_id=chart_id, page_id=page_id, value=value)


# ---------------------------------------------------------------------------
# Page classification (codeable) + encounter type + page sequencing
# ---------------------------------------------------------------------------


def upsert_page_classification(
    conn: Any,
    *,
    chart_id: int,
    page_id: int,
    page_subtype: Optional[str],
    classification_category: str,
    confidence: Optional[float] = None,
    duplicate_flag: bool = False,
    **fields: Any,
) -> None:
    """One page's classification: taxonomy names, ladder step, raw model outputs."""
    return conn.upsert_page_classification(chart_id=chart_id, page_id=page_id, page_subtype=page_subtype, classification_category=classification_category, confidence=confidence, duplicate_flag=duplicate_flag, **fields)


def upsert_encounter(
    conn: Any,
    *,
    chart_id: int,
    page_id: int,
    encounter_type: str,
    confidence: Optional[float] = None,
    matched_keyword: Optional[str] = None,
    encounter_seq: Optional[int] = None,
    decided_by: Optional[str] = None,
    reason: Optional[str] = None,
    conflict: bool = False,
    contenders: Sequence[str] = (),
) -> None:
    """One page's encounter type, with the encounter it belongs to and how that
    encounter's setting was decided (the same on every page of the encounter). matched_keyword, reason,
    conflict and contenders are accepted and not stored."""
    return conn.upsert_encounter(chart_id=chart_id, page_id=page_id, encounter_type=encounter_type, confidence=confidence, matched_keyword=matched_keyword, encounter_seq=encounter_seq, decided_by=decided_by, reason=reason, conflict=conflict, contenders=contenders)




def delete_encounter(conn: Any, chart_id: int, page_ids: Sequence[int]) -> None:
    """Drop encounter rows for pages that are now unresolved.

    Only resolved pages get a row, so a page that had a type on an earlier run
    and has none now would otherwise keep the old answer.
    """
    return conn.delete_encounter(chart_id, page_ids)


def upsert_sequencing(
    conn: Any,
    *,
    chart_id: int,
    page_id: int,
    original_page_number: Optional[int],
    seq: Optional[int],
    confidence: Optional[float] = None,
    sequence_method: Optional[str] = None,
    review_flag: bool = False,
) -> None:
    return conn.upsert_sequencing(chart_id=chart_id, page_id=page_id, original_page_number=original_page_number, seq=seq, confidence=confidence, sequence_method=sequence_method, review_flag=review_flag)


def get_page_types(conn: Any, chart_id: int) -> dict[int, str]:
    """``page_classification.page_subtype`` keyed by page_id."""
    return conn.get_page_types(chart_id)




def upsert_provider_signature(conn: Any, *, chart_id: int, page_id: int, fields: dict[str, Any]) -> None:
    """One page's provider signature (stage kv_extract; results.signature_fields), the
    same values as <chart>_provider_signature.csv. Writes the columns the table has, so a
    database without the 2026-10-18 columns keeps working."""
    return conn.upsert_provider_signature(chart_id=chart_id, page_id=page_id, fields=fields)


def get_provider_signature_map(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    """provider_signature_results by page_id."""
    return conn.get_provider_signature_map(chart_id)


def get_additional_page_details_map(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    """``additional_page_details`` by page_id: the printed page number and section headers
    the key/value stage stored."""
    return conn.get_additional_page_details_map(chart_id)




def upsert_additional_page_details(
    conn: Any, *, chart_id: int, page_id: int, fields: dict[str, Any]
) -> None:
    """Printed page number, section headers, every heading candidate and every staged
    field for one page (key/value stage)."""
    return conn.upsert_additional_page_details(chart_id=chart_id, page_id=page_id, fields=fields)


IMAGING_FINAL_COLUMNS = (
    "member_name",
    "member_dob",
    "member_id",
    "printed_or_handwritten",
    "handwritten_area_pct",
    "is_visible",
    "quality_tag",
    "orientation_angle",
    "tilt_angle",
    "mirrored",
    "blank_junk_flag",
    "is_duplicate",
    "document_seq",
    "page_type",
    "page_subtype",
    "model_type",
    "codability",
    "classification_category",
    "page_type_source",
    "continuation_rule",
    "needs_review",
    "dos_from",
    "dos_to",
    "dos_source",
    "encounter_type",
    "provider_name",
    "signature_present",
    "seq",
    "duplicate_of_page_id",
    # Appended so the Final CSV's columns above keep their places.
    "specialty",
    "provider_credentials",
    "signers",
    "provider_version",
    "provider_confidence",
    # : each Final value's confidence on the one scale (modules/confidence.py)
    # and the values below the review line.
    "confidences",
    "review_fields",
    # Appended at the end so the client columns keep their
    # places; the Final CSV takes is_readable and readability_confidence (not the rule).
    "is_readable",
    "readability_confidence",
    "readability_rule",
)

# : Final (LLM) is its own table, imaging_final_llm -- one row per page with Final's
# columns: a copy of the page's imaging_final row (llm_final makes it), the LLM's values where it
# answered (llm_final, llm_encounter). Extracted = the stage tables, Final = imaging_final.
IMAGING_FINAL_LLM_COLUMNS = (*IMAGING_FINAL_COLUMNS, "member_match", "llm_detail")


def get_imaging_final_map(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    """page_id -> the page's imaging_final row (Final values; llm_final and llm_encounter read them)."""
    return conn.get_imaging_final_map(chart_id)


def replace_imaging_final_llm(conn: Any, chart_id: int) -> int:
    """: the chart's imaging_final_llm = a copy of its imaging_final rows (a page the
    LLM is not asked about keeps Final's values). Returns the rows copied."""
    return conn.replace_imaging_final_llm(chart_id)


def set_final_seq(conn: Any, *, chart_id: int, page_id: int, seq: Optional[int]) -> None:
    """: page sequencing runs last, on Final (LLM) values; its one sequence goes on
    both imaging_final and imaging_final_llm."""
    return conn.set_final_seq(chart_id=chart_id, page_id=page_id, seq=seq)


def get_imaging_final_llm_map(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    """page_id -> the page's imaging_final_llm row (Final (LLM))."""
    return conn.get_imaging_final_llm_map(chart_id)


def set_imaging_final_llm(conn: Any, *, chart_id: int, page_id: int, values: dict[str, Any]) -> None:
    """A page's Final (LLM) values: only the columns named in ``values`` change (llm_final writes its
    fields, llm_encounter the page type)."""
    return conn.set_imaging_final_llm(chart_id=chart_id, page_id=page_id, values=values)


def upsert_imaging_final(conn: Any, *, chart_id: int, page_id: int, row: dict[str, Any]) -> None:
    """One page's Final values (``modules.imaging_final``), in the columns the table has."""
    return conn.upsert_imaging_final(chart_id=chart_id, page_id=page_id, row=row)


def get_page_classification_map(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    return conn.get_page_classification_map(chart_id)


def get_member_extraction_map(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    return conn.get_member_extraction_map(chart_id)


def get_encounter_map(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    return conn.get_encounter_map(chart_id)


def get_sequencing_map(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    return conn.get_sequencing_map(chart_id)


def get_continuity_map(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    return conn.get_continuity_map(chart_id)


def delete_continuity(conn: Any, chart_id: int, page_ids: Sequence[int]) -> None:
    """Drop the continuity rows of pages that no longer have one."""
    return conn.delete_continuity(chart_id, page_ids)


def upsert_continuity(conn: Any, *, chart_id: int, page_id: int, row: dict[str, Any]) -> None:
    """One page's document grouping (``continuity.engine.assign``), with its label as shown."""
    return conn.upsert_continuity(chart_id=chart_id, page_id=page_id, row=row)



# ---------------------------------------------------------------------------
# Member extraction + verification
# ---------------------------------------------------------------------------


def upsert_member_extraction(
    conn: Any,
    *,
    chart_id: int,
    page_id: int,
    extracted_name: Optional[str],
    extracted_dob: Optional[str],
    extracted_member_id: Optional[str],
    detection_source_name: Optional[str],
    detection_source_dob: Optional[str],
    detection_source_member_id: Optional[str],
    ner_key_source_name: Optional[str],
    ner_key_source_dob: Optional[str],
    ner_key_source_member_id: Optional[str],
    page_status: Optional[str],
    page_verified: Optional[bool],
    confidence: Optional[float],
    provided_name: Optional[str],
    provided_dob: Optional[str],
    provided_external_member_id: Optional[str],
    matched_member_list_id: Optional[int],
    other_names: Optional[list[str]] = None,
    other_dobs: Optional[list[str]] = None,
) -> None:
    """One page's member row. ``other_names``: the people the page names who are not the
    manifest member, written when the table has the column. ``other_dobs``: the page's other
    DOBs read as strongly as a second name, written when the table has the column
    (schema/pending/2026-12-30_member_other_dobs.sql)."""
    return conn.upsert_member_extraction(chart_id=chart_id, page_id=page_id, extracted_name=extracted_name, extracted_dob=extracted_dob, extracted_member_id=extracted_member_id, detection_source_name=detection_source_name, detection_source_dob=detection_source_dob, detection_source_member_id=detection_source_member_id, ner_key_source_name=ner_key_source_name, ner_key_source_dob=ner_key_source_dob, ner_key_source_member_id=ner_key_source_member_id, page_status=page_status, page_verified=page_verified, confidence=confidence, provided_name=provided_name, provided_dob=provided_dob, provided_external_member_id=provided_external_member_id, matched_member_list_id=matched_member_list_id, other_names=other_names, other_dobs=other_dobs)


def upsert_member_summary(
    conn: Any,
    *,
    chart_id: int,
    final_status: str,
    document_decision: Optional[str],
    matched_member_list_id: Optional[int],
    matched_name: Optional[str],
    name_mode: Optional[str],
    confidence: Optional[float],
    pages_checked: int,
    pages_matched: int,
    wrong_member_pages: int,
    reject_threshold: Optional[int],
    decision_reason: Optional[str],
) -> None:
    return conn.upsert_member_summary(chart_id=chart_id, final_status=final_status, document_decision=document_decision, matched_member_list_id=matched_member_list_id, matched_name=matched_name, name_mode=name_mode, confidence=confidence, pages_checked=pages_checked, pages_matched=pages_matched, wrong_member_pages=wrong_member_pages, reject_threshold=reject_threshold, decision_reason=decision_reason)


def get_member_summary(conn: Any, chart_id: int) -> Optional[dict[str, Any]]:
    return conn.get_member_summary(chart_id)


# ---------------------------------------------------------------------------
# manifest_member_list
# ---------------------------------------------------------------------------


def blank_junk_truth_rows(conn: Any) -> list[tuple[Any, ...]]:
    """(chart name, page name, pass-2 blank / junk flag, reason, ground truth blank_page, junk_page)
    for every page with a Blank / Junk ground truth."""
    return conn.blank_junk_truth_rows()


def member_calibration_rows(conn: Any) -> list[dict[str, Any]]:
    """Every page with a ground truth row and a Final row, for the member confidence calibration
: the ground truth's member name / DOB sides and
    Blank / Junk / duplicate labels, the Final member values and confidences, the member row's key
    sources, the pass-2 blank / junk flag and the chart's manifest member."""
    return conn.member_calibration_rows()


def charts_by(conn: Any, names: Optional[list[str]] = None, clusters: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """Charts by name or by chart_list.chart_cluster. Each row has TAGGED_CHART_COLUMNS, by chart name."""
    return conn.charts_by(names, clusters)


def charts_with_tags(conn: Any, tags: list[str], match_all: bool = False) -> list[dict[str, Any]]:
    """Charts carrying the tags: any of them, or all with ``match_all``. Each row
    has TAGGED_CHART_COLUMNS, by chart name."""
    return conn.charts_with_tags(tags, match_all)


def chart_page_counts(conn: Any, chart_ids: list[int]) -> dict[str, int]:
    """chart_name -> page_count for the given chart ids, where an earlier run recorded one
."""
    return conn.chart_page_counts(chart_ids)


def list_manifest_members(
    conn: Any,
    *,
    chart_id: Optional[int] = None,
    record_id: Optional[str] = None,
) -> list[dict[str, Any]]:
    """Manifest rows for a chart, by record_id or by chart_id.

    record_id IS the chart name, so the chart_id form is a join rather than a
    stored foreign key. One spelling of the relationship instead of two that can
    disagree, and a manifest loaded before its chart is still found either way.
    """
    return conn.list_manifest_members(chart_id=chart_id, record_id=record_id)


def reset_chart_results(conn: Any, chart_id: int) -> dict[str, int]:
    """Clear stage outputs for a re-ingest, keeping chart_list and page_list.

    A re-ingest of the same chart name would otherwise merge into the previous
    attempt: completed page_stage_status rows make the chart look finished
    while serving stale OCR/member/DOS. Wiping results first makes a re-run
    mean what it says.

    The chart_list and page_list rows survive so chart_id / page_id stay
    stable across re-submits. Orphan page_names (absent from the new source)
    are pruned by the caller after upsert_pages. pipeline_jobs survives as
    the audit trail.
    """
    return conn.reset_chart_results(chart_id)


def clear_chart_outputs(
    conn: Any, chart_id: int, *, keep_ocr: bool, keep_quality: bool = False
) -> dict[str, int]:
    """Clear a chart's results before a full re-run.

    ``keep_ocr=True`` (skip_ocr) keeps ``ocr_results`` and the OCR stages'
    ``page_stage_status`` rows; everything else is rebuilt. ``keep_ocr=False``
    clears OCR too. ``keep_quality`` also keeps ``ocr_quality_results``: a
    batch clears its charts up front with it, so a skip_ocr run can still
    snapshot the old rotation when the chart starts. ``chart_list`` and
    ``page_list`` are never touched, so ``page_count`` and page ids survive.
    """
    return conn.clear_chart_outputs(chart_id, keep_ocr=keep_ocr, keep_quality=keep_quality)


def prune_orphan_pages(
    conn: Any, chart_id: int, keep_page_names: list[str]
) -> int:
    """Delete page_list rows whose names are not in the new ingest set."""
    return conn.prune_orphan_pages(chart_id, keep_page_names)


def count_manifest_members(conn: Any, record_id: str) -> int:
    """How many manifest rows exist for this chart name.

    Replaces the old link step: there is no chart_id to write, so ingest only
    reports whether a roster is present for the chart it just registered.
    """
    return conn.count_manifest_members(record_id)


def upsert_manifest_members(conn: Any, members: list[dict[str, Any]], *, batch_size: int = 100) -> dict[str, int]:
    """Bulk upsert of manifest rows, keyed (record_id, MemberID) when a MemberID is given, else
    (record_id, lower(name), DOB); the last row wins within a call. ``{inserted, updated}``."""
    return conn.upsert_manifest_members(members, batch_size=batch_size)


# ---------------------------------------------------------------------------
# Jobs, usage and batch lookups
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------


def get_job(conn: Any, job_id: int) -> Optional[dict[str, Any]]:
    """One pipeline_jobs row by id (a queued run's run_id), or None."""
    return conn.get_job(job_id)


def list_jobs(conn: Any, *, chart_id: Optional[int] = None, limit: int = 50) -> list[dict[str, Any]]:
    """Recent pipeline_jobs rows, newest first: one chart's, or the whole service's."""
    return conn.list_jobs(chart_id=chart_id, limit=limit)


def insert_run_usage(conn: Any, row: dict[str, Any], columns: Sequence[str],
                     page_columns: Sequence[str] = ()) -> None:
    """One run_usage row, as apps/worker/usage.py builds it. JSON columns arrive as dicts / lists. The page rows
    (``row["page_usage"]``) are not stored: nothing read the page_usage table. ``page_columns`` is accepted for the callers."""
    return conn.insert_run_usage(row, columns, page_columns)


def upsert_chart_llm_cost(conn: Any, row: dict[str, Any]) -> None:
    """chart_llm_cost: the chart's last run, its LLM cost by type and total, one row per chart."""
    return conn.upsert_chart_llm_cost(row)


def list_chart_llm_cost(conn: Any, limit: int = 500) -> list[dict[str, Any]]:
    """chart_llm_cost, the latest runs first."""
    return conn.list_chart_llm_cost(limit)


def list_run_usage_daily(conn: Any, days: int = 14) -> list[dict[str, Any]]:
    """The last ``days`` days of v_run_usage_daily, newest first."""
    return conn.list_run_usage_daily(days)


def list_finished_chart_names(
    conn: Any, names: Sequence[str], statuses: Sequence[str], since: Optional[Any] = None
) -> set[str]:
    """Of ``names``, those whose chart status is in ``statuses`` (updated on or after ``since``)."""
    return conn.list_finished_chart_names(names, statuses, since)



# ---------------------------------------------------------------------------
# Helpers shared by the stores (CSV rebuild / stage queries)
# ---------------------------------------------------------------------------


def list_blank_junk_for_csv(conn: Any, chart_id: int) -> list[dict[str, Any]]:
    """Rows for the junk CSV rewrite."""
    return conn.list_blank_junk_for_csv(chart_id)


def list_quality_for_csv(conn: Any, chart_id: int) -> list[dict[str, Any]]:
    """Joined quality + page rows for rotation/hw/quality CSV rebuild."""
    return conn.list_quality_for_csv(chart_id)


def get_dos_map(conn: Any, chart_id: int) -> dict[int, dict[str, Any]]:
    """DOS extraction rows keyed by page_id."""
    return conn.get_dos_map(chart_id)


def has_ocr_results(conn: Any, chart_id: int) -> bool:
    """True when ocr_results has at least one non-empty row for this chart."""
    return conn.has_ocr_results(chart_id)
