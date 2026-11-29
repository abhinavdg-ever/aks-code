"""Manual Review helpers for the algo output: every member id a chart's pages carry."""

from __future__ import annotations

from pathlib import Path

def all_member_ids(chosen: str | None, rows: object) -> str | None:
    """2026-11-03 (user): every member ID the page carries, the member stage's own first, each
    value once, joined with " | " -- Manual Review matches the ground truth against any of them
    (field_comparator._values_match) and shows the one that matched."""
    from app.services.excel_compare.normalizer import _identifier_core, same_identifier_core
    from app.services.extraction_review import _chosen

    ids: list[str] = []
    seen: list[str] = []
    for value in [chosen or "", *(str(r.get("value") or "") for r in _chosen(rows))]:
        value = value.strip()
        key = _identifier_core(value) or value.casefold()
        # 968645600-00, 968645600 and 96864560000 are one ID (2026-11-10, user).
        if value and value.upper() not in ("N/A", "NA", "-") and not any(
                k == key or same_identifier_core(k, key) for k in seen):
            seen.append(key)
            ids.append(value)
    return " | ".join(ids) or chosen


def with_every_member_id(doc, data_root, folder_id: str):
    """Local Mode (2026-11-03, user): the chart view's pages with every member ID each page
    carries (staging/extraction.json, the member_id rows), as all_member_ids gives them in
    Production Mode. A chart without the file keeps its pages as they were."""
    import json

    from app.services.extraction_review import _folder_dir, _page_fields, _page_for

    from fastapi import HTTPException

    try:
        path = _folder_dir(Path(data_root), folder_id) / "staging" / "extraction.json"
        payload = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None
    except (HTTPException, OSError, ValueError):
        payload = None
    staged = payload.get("pages") if isinstance(payload, dict) else None
    if not isinstance(staged, dict) or doc is None:
        return doc
    pages = [
        page.model_copy(update={"memberId": all_member_ids(
            page.memberId, _page_fields(_page_for(staged, page.fileName or f"{page.pageNumber}.jpg")).get("member_id"))})
        for page in doc.pages
    ]
    return doc.model_copy(update={"pages": pages})


