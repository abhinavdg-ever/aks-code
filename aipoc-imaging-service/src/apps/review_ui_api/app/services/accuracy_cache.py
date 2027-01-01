"""Accuracy rows from v_accuracy_page.

The view joins page_ground_truth to the pipeline page. This module reads
those rows for charts that are on disk and turns them into the slim
documents the screen scores. Nothing is written back.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from pathlib import Path

from app.core.config import Settings
from app.core.schemas import (
    AccuracyChartPayload,
    AccuracyReportResponse,
    FolderSummary,
)
from app.services.chart_tags import chart_languages
from app.services.folder_list import FolderListParams, build_folder_list
from app.services.ground_truth import GroundTruthSource





logger = logging.getLogger("review_ui.accuracy")

# A chart still running has half-written results; it joins the report once done.
_RUNNING = frozenset({"IN_PROGRESS", "IMAGING_IN_PROGRESS"})


def _eligible(settings: Settings) -> list[FolderSummary]:
    """Charts with ground truth that are not running. Local Mode also needs the chart's
    folder in the workspace; Production Mode takes chart_list alone. Each carries its run,
    batch and chart metadata (Source / Measure / Retrieval) for the filters."""
    production = settings.is_production_mode
    data_root = settings.resolved_data_root
    root = data_root if isinstance(data_root, Path) else Path(data_root)
    listed = build_folder_list(
        data_root=None if production else root,
        full_local_rows=None,
        params=FolderListParams(sort="filename", sort_dir="asc"),
        metadata_dir=None if production else settings.resolved_metadata_root,
    )
    # : Spanish charts were left out here; every chart comes with its language and the Accuracy View filters (Spanish off by default).
    # Chart column") every chart comes with its language and the Accuracy View filters (Spanish off by default).
    return [
        folder
        for folder in listed.items
        if folder.ground_truth_available
        and (production or folder.on_disk)
        and folder.ocr_status not in _RUNNING
    ]


def _languages(settings: Settings) -> dict[str, str]:
    """Each chart's chart_list.language; none when it cannot be read -- a filter, never a reason
    to fail the report."""
    try:
        return chart_languages()
    except Exception:  # noqa: BLE001
        return {}


# A built report is reused for this long, so reopening the page (or Back from
# a chart) does not re-read the database. A ground-truth save here clears it at
# once; a pipeline run elsewhere shows up within the window, or on Refresh. Older than this, it is still shown
# while a new one is built in the background.
REPORT_TTL_SEC = 60.0

_reports: dict[tuple[str, str, str], tuple[float, AccuracyReportResponse]] = {}
_reports_lock = threading.Lock()


_versions: dict[tuple, object] = {}

def clear_report_cache() -> None:
    with _reports_lock:
        _reports.clear()
        _versions.clear()


def load_report(
    settings: Settings, source: GroundTruthSource = "latest", fresh: bool = False,
    basis: str = "final", with_document: bool = True,
) -> AccuracyReportResponse:
    """The report, from the cache when it is under REPORT_TTL_SEC old and
    ``fresh`` is not asked for. On Cosmos it is built chart by chart from the
    same imaging document the chart view reads (_build_report_cosmos)."""

    from app.services import extracted_mode

    # Extracted: LLM or No LLM builds its own report.
    from app.services import final_source

    from app.services import tag_archive
    from app.services import deployment_choice

    key = ('cosmos', source, extracted_mode.mode(), final_source.mode(), tag_archive.showing(), deployment_choice.key(), basis)
    asked = time.monotonic()

    # 2027-01-01 (user: "I am having to signout and sign in to refresh"): a cached report is reused only while the data
    # under it is unchanged (a chart re-run or a ground-truth save since it was built rebuilds it before answering).
    version = None

    def build() -> AccuracyReportResponse:
        built_on = version
        report = (_build_report_cosmos(settings, source, basis))
        with _reports_lock:
            _reports[key] = (time.monotonic(), report)
            _versions[key] = built_on
        return report

    if not fresh:
        with _reports_lock:
            cached = _reports.get(key)
            if cached and version is not None and _versions.get(key) != version:
                cached = None
        if cached and asked - cached[0] < REPORT_TTL_SEC:
            return _slim(cached[1], with_document)
        # : an older report is shown at once and
        # rebuilt in the background (one rebuild per key at a time); the next open gets the new one. Refresh (fresh)
        # still waits for a new build.
        if cached:
            _rebuild_in_background(key, build)
            return _slim(cached[1], with_document)
    # One build at a time per key: a second request (React StrictMode fires the
    # screen's fetch twice in dev) waits and takes the report built meanwhile.
    with _build_lock(key):
        with _reports_lock:
            cached = _reports.get(key)
        if cached and cached[0] >= asked:
            return _slim(cached[1], with_document)
        return _slim(build(), with_document)


_rebuilding: set[tuple] = set()


def _rebuild_in_background(key: tuple, build) -> None:
    """Run ``build`` on a thread unless one is already running for ``key``; the request's context (the Final /
    Extracted / deployment choices read from context variables) goes with it."""
    import contextvars

    with _reports_lock:
        if key in _rebuilding:
            return
        _rebuilding.add(key)
    context = contextvars.copy_context()

    def run() -> None:
        try:
            with _build_lock(key):
                context.run(build)
        except Exception as exc:  # noqa: BLE001 -- the old report stays; the next open tries again
            logger.warning("accuracy report background rebuild failed: %s", exc)
        finally:
            with _reports_lock:
                _rebuilding.discard(key)

    threading.Thread(target=run, name="accuracy-rebuild", daemon=True).start()


def _slim(report: AccuracyReportResponse, with_document: bool) -> AccuracyReportResponse:
    """Without the documents."""
    if with_document:
        return report
    return report.model_copy(update={"charts": [
        c.model_copy(update={"document": None, "confidencePages": None}) if c.scored is not None else c
        for c in report.charts]})


_build_locks: dict[tuple, threading.Lock] = {}


def _build_lock(key: tuple) -> threading.Lock:
    with _reports_lock:
        return _build_locks.setdefault(key, threading.Lock())


def _build_report_cosmos(settings: Settings, source: GroundTruthSource, basis: str = "final") -> AccuracyReportResponse:
    """The report on Cosmos, from each eligible chart's precomputed summary
    (store/cosmos/summaries.py: the chart view's imaging document with its ground truth, rebuilt
    only when the chart, its ground truth or its manifest changed). ``bulk_upload``: each page's
    latest spreadsheet load instead; a page with none has no ground truth."""
    from app.services import backend
    from app.store.cosmos import summaries

    review = backend.cosmos()
    eligible = _eligible(settings)
    languages = _languages(settings)
    found = summaries.current(review, [folder.id for folder in eligible])
    charts = []
    for folder in eligible:
        summary = found.get(folder.id)
        if summary is None:
            continue
        document = summaries.document(summary)
        if source == "bulk_upload":
            bulk = summaries.bulk_truth(summary)
            from app.services.ground_truth import _page_id

            document = document.model_copy(update={"pages": [
                page.model_copy(update={"groundTruth": bulk.get(_page_id(page.fileName))})
                for page in document.pages]})
        verified = summary.get("last_verified_at")
        try:
            from app.services import final_source
            from app.store.cosmos import scores

            scored = scores.scored(review, summary, document.model_dump(mode="json"), ground_truth=source,
                                   basis=basis, final=final_source.mode())
        except Exception as exc:  # noqa: BLE001 -- the browser scores this chart instead
            logger.warning("accuracy scoring failed for %s: %s", folder.name, exc)
            scored = None
        charts.append(AccuracyChartPayload(
            chartId=folder.id,
            chartName=folder.name,
            lastUpdatedAt=folder.last_updated_at,
            lastVerifiedAt=datetime.fromisoformat(str(verified).replace("Z", "+00:00")) if verified else None,
            runId=folder.run_id,
            batchId=folder.batch_id,
            projectScope=folder.project_scope,
            sourceName=folder.source_name,
            measure=folder.measure,
            rrMethod=folder.rr_method,
            tags=list(folder.tags),
            chartCluster=folder.chart_cluster,
            language=languages.get(folder.name),
            document=document,
            scored=scored,
        ))
    return AccuracyReportResponse(charts=charts)
