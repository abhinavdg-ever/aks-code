"""chart_review: a chart marked Reviewed from History (2026-10-28, user). While marked, its
ground truth is frozen: page labels, page sequence, encounters and the member decision
refuse a save until an admin clears the mark.

Also the per-user review log: page saves from page_ground_truth_entry (every manual save is
already appended there with its user), and chart-level actions -- Reviewed marked and
cleared, member decision, encounters -- from chart_review_entry. And each page's last
manual save.

Keyed by chart name, as page ground truth is, so a re-run keeps the mark.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime

from app.core.schemas import ChartReview, ReviewLogEntry, ReviewLogResponse
from app.services import backend
from app.services.ground_truth import _chart_name, clean_label

_lock = threading.Lock()


class ChartFrozen(RuntimeError):
    """The chart is marked Reviewed: its ground truth is not saved."""


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def reviewed_charts() -> dict[str, ChartReview]:
    """Every chart marked Reviewed, by chart name."""
    return backend.cosmos().reviewed_charts()


def load_chart_review(folder_id: str) -> ChartReview:
    chart = _chart_name(folder_id)
    return backend.cosmos().load_chart_review(chart)


def set_chart_review(
    folder_id: str,
    reviewed: bool,
    *,
    user_id: int | None = None,
) -> ChartReview:
    """Mark the chart Reviewed (freezing its ground truth), or clear the mark."""
    chart = _chart_name(folder_id)
    return backend.cosmos().set_chart_review(chart, reviewed, user_id)


def ensure_not_frozen(folder_id: str) -> None:
    """Raise ChartFrozen when the chart is marked Reviewed."""
    review = load_chart_review(folder_id)
    if review.reviewed:
        raise ChartFrozen(
            f"This chart was marked Reviewed by {review.reviewedBy or 'a reviewer'}: "
            "its ground truth is frozen. Reach out to an Admin to enable review."
        )


_YES = {"yes", "y", "true", "1"}
_NO = {"no", "n", "false", "0"}
# Page Details shows these empty as No and a save writes No: not a change.
_EMPTY_IS_NO = {"provider_signature", "blank_page", "junk_page", "is_invoice"}


def _canon(field: str, value: object) -> str:
    """A label as compared in the log, so it lists only values that changed: case and
    Yes / TRUE / Y spellings fold together, and an empty Signature or Blank / Junk is No.
    The client sheet's Provider Signature holds the credentials ("MD"): signed, so Yes."""
    text = (_text(value) or "").casefold()
    if not text and field in _EMPTY_IS_NO:
        return "no"
    if text in _YES:
        return "yes"
    if text in _NO:
        return "no"
    if field == "provider_signature" and text:
        return "yes"
    return text


def _same(field: str, a: object, b: object, before: dict | None = None) -> bool:
    if field == "provider_credentials" and not _text(a) and before is not None:
        # Credentials the sheet kept in Provider Signature, now in their own column.
        signature = (_text(before.get("provider_signature")) or "").casefold()
        if signature and signature not in _YES | _NO:
            a = before.get("provider_signature")
    return _canon(field, a) == _canon(field, b)


def log_entries(rows, *, user_id: int | None, all_users: bool) -> list[ReviewLogEntry]:
    """Turn every entry of the pages concerned, oldest first per page, into the user's
    manual saves, each with the fields it changed against the page's labels just before it
    (a bulk upload counts as the labels before, not as a save)."""
    items: list[ReviewLogEntry] = []
    state: dict[int, dict] = {}
    for _entry_id, page_id, chart, page_number, mode, labels, created_at, entry_user, by in rows:
        if isinstance(labels, str):
            labels = json.loads(labels)
        labels = labels or {}
        before = state.setdefault(page_id, {})
        changed = [
            {"field": key, "before": _text(before.get(key)), "after": _text(value)}
            for key, value in labels.items()
            # page_type beside encounter_type is the client sheet's Accept / Unaccept;
            # Page Details' page type is encounter_type.
            if not (key == "page_type" and "encounter_type" in labels)
            and not _same(key, before.get(key), value, before)
        ]
        before.update(labels)
        if mode != "manual_entry" or (not all_users and entry_user != user_id):
            continue
        items.append(
            ReviewLogEntry(
                chartName=str(chart),
                pageNumber=int(page_number),
                at=_iso(created_at) or "",
                user=by,
                action="edit",
                fields=changed,
            )
        )
    return items


def _text(value: object) -> str | None:
    return clean_label(None if value is None else str(value))


def review_log(
    *,
    user_id: int | None,
    all_users: bool = False,
    limit: int = 200,
    offset: int = 0,
) -> ReviewLogResponse:
    """The user's ground-truth saves, newest first: chart, page, when, and the fields each
    changed (before -> after). ``all_users`` (admins) lists everyone's."""
    if not all_users and user_id is None:
        return ReviewLogResponse(items=[], total=0)
    return backend.cosmos().review_log(user_id=user_id, all_users=all_users, limit=limit, offset=offset)
