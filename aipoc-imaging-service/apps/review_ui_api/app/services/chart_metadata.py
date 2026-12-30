"""Each chart's Scope (Project Scope), Source, Measure and Retrieval (RR Method), for the
list filters.

From ``manifest_member_list`` (project_scope, source_name, measure, rr_method) when a
database is configured, with the metadata CSVs (Project Scope, SourceName, Measure,
RR Method) filling what it lacks.
A chart with several manifest rows takes its first.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Optional

from app.services import backend
from app.services.metadata_csv import _index_metadata

logger = logging.getLogger("review_ui.chart_metadata")

# Field -> the CSV headers it is read from (matched without case, spaces or underscores).
FIELDS: dict[str, tuple[str, ...]] = {
    "project_scope": ("ProjectScope", "project_scope", "Scope"),
    "source_name": ("SourceName", "source_name"),
    "measure": ("Measure", "MeasureName"),
    "rr_method": ("RRMethod", "rr_method", "RetrievalMethod", "RetrievalName"),
}

ChartMetadata = dict[str, Optional[str]]


def _key(header: str) -> str:
    return re.sub(r"[\s_\-]", "", header or "").casefold()


def fetch_db_chart_metadata() -> dict[str, ChartMetadata]:
    """record_id -> fields from manifest_member_list; {} when the columns are not there yet."""
    return cosmos_chart_metadata()


def cosmos_chart_metadata() -> dict[str, ChartMetadata]:
    """record_id -> fields from the manifest documents: the record's lowest-id member with
    any of them, as a DISTINCT ON (record_id) ... ORDER BY record_id, id. One
    cross-partition query (four fields per manifest doc)."""
    try:
        rows = backend.cosmos().manifest_metadata()
    except Exception as exc:
        logger.warning("manifest metadata lookup failed: %s", exc)
        return {}
    out: dict[str, ChartMetadata] = {}
    for rid, _id, source, measure, method, scope in sorted(rows, key=lambda r: (str(r[0]), r[1])):
        if not rid or str(rid) in out or all(v is None for v in (source, measure, method, scope)):
            continue
        out[str(rid)] = {
            "source_name": _text(source),
            "measure": _text(measure),
            "rr_method": _text(method),
            "project_scope": _text(scope),
        }
    return out


def csv_chart_metadata(metadata_dir: Path | None) -> dict[str, ChartMetadata]:
    """record_id -> fields from the stacked metadata CSVs (first row per record)."""
    if metadata_dir is None or not metadata_dir.is_dir():
        return {}
    out: dict[str, ChartMetadata] = {}
    for rid, rows in _index_metadata(str(metadata_dir.resolve())).items():
        by_key = {_key(k): v for k, v in rows[0].items()}
        values = {
            name: next((_text(by_key.get(_key(h))) for h in headers if _text(by_key.get(_key(h)))), None)
            for name, headers in FIELDS.items()
        }
        if any(values.values()):
            out[rid] = values
    return out


def chart_metadata_map(
    *,
    metadata_dir: Path | None = None,
) -> dict[str, ChartMetadata]:
    """The database wins per field; the CSVs fill gaps."""
    merged = csv_chart_metadata(metadata_dir)
    for rid, values in fetch_db_chart_metadata().items():
        row = merged.setdefault(rid, {name: None for name in FIELDS})
        for name, value in values.items():
            if value:
                row[name] = value
    return merged


def _text(value: object) -> Optional[str]:
    text = "" if value is None else str(value).strip()
    return text or None


def chart_facts(chart: str, *, 
                metadata_dir: Path | None = None) -> dict[str, object]:
    """One chart's cluster (chart_list.chart_cluster) and Scope / Source / Measure / Retrieval
    (its first manifest_member_list row with any, the metadata CSVs filling gaps), for the
    chart's Analysis card. Missing values are left out."""
    out: dict[str, object] = {}
    # The cluster comes with the chart's own document (CosmosFolderRepository.get_folder).
    out.update(cosmos_chart_metadata().get(chart) or {})
    try:
        from app.services.chart_tags import chart_tags_map

        out["tags"] = chart_tags_map().get(chart) or []
    except Exception as exc:  # noqa: BLE001 -- tags are a fact on the card, never a failure
        logger.warning("chart tags lookup failed: %s", type(exc).__name__)
    for name, value in (csv_chart_metadata(metadata_dir).get(chart) or {}).items():
        if value and not out.get(name):
            out[name] = value
    return {k: v for k, v in out.items() if v}
