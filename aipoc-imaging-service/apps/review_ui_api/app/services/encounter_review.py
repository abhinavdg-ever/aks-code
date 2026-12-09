"""encounter_review: a reviewer's encounters for a chart (review-ui's Encounter tab).

Page ranges with their page type, encounter type and DOS. Not ground truth and not
pipeline output: a save replaces the chart's rows, and nothing else reads them.
"""

from __future__ import annotations

from app.core.schemas import EncounterReview, EncounterReviewRow
from app.services import backend
from app.services.ground_truth import _chart_name, clean_label



def load_encounter_review(
    folder_id: str
) -> EncounterReview:
    """The chart's reviewed encounters; empty when none were saved (or no database)."""
    return backend.cosmos().load_encounter_review(_chart_name(folder_id))


def save_encounter_review(
    folder_id: str,
    rows: list[EncounterReviewRow],
    *,
    user_id: int | None = None,
) -> EncounterReview:
    """Replace the chart's reviewed encounters with ``rows``, numbered 1.. in page order.

    Raises ValueError for a range that does not start at page 1 or later, ends before it
    starts, or overlaps another range (sharing one page -- the end of one, the start of the next --
    is allowed, 2026-12-09).
    """
    chart = _chart_name(folder_id)
    ordered = sorted(rows, key=lambda row: (row.startPage, row.endPage))
    for row in ordered:
        if row.startPage < 1 or row.endPage < row.startPage:
            raise ValueError(f"invalid page range {row.startPage}–{row.endPage}")
    for before, after in zip(ordered, ordered[1:]):
        # 2026-12-09 (user: "1-2, 2-3"): two encounters may share one page -- a new note starting
        # partway down the page the previous one ends on.
        shared = after.startPage == before.endPage and before.startPage < after.startPage
        if after.startPage <= before.endPage and not shared:
            raise ValueError(
                f"pages {before.startPage}–{before.endPage} and "
                f"{after.startPage}–{after.endPage} overlap"
            )

    cleaned = [
        {"seq": seq, "start_page": row.startPage, "end_page": row.endPage,
         "page_type": clean_label(row.pageType), "encounter_type": clean_label(row.encounterType),
         "dos_from": clean_label(row.dosFrom), "dos_to": clean_label(row.dosTo)}
        for seq, row in enumerate(ordered, start=1)
    ]
    return backend.cosmos().save_encounter_review(chart, cleaned, user_id, encounter_changes)


def _encounter_text(row: EncounterReviewRow) -> str:
    """'Pages 3–5 · Progress Note · Office Visit · 2024-01-01–2024-01-01'."""
    pages = f"Pages {row.startPage}" if row.startPage == row.endPage else f"Pages {row.startPage}–{row.endPage}"
    dos = "–".join(dict.fromkeys(v for v in (row.dosFrom, row.dosTo) if v))
    return " · ".join(part for part in (pages, row.pageType, row.encounterType, dos) if part)


def encounter_changes(
    before: list[EncounterReviewRow], after: list[EncounterReviewRow]
) -> list[dict[str, str | None]]:
    """For the Review Log: each encounter added, removed or changed, keyed by its page range."""
    old = {(r.startPage, r.endPage): _encounter_text(r) for r in before}
    new = {(r.startPage, r.endPage): _encounter_text(r) for r in after}
    return [
        {"field": "encounter", "before": old.get(key), "after": new.get(key)}
        for key in sorted(old.keys() | new.keys())
        if old.get(key) != new.get(key)
    ]
