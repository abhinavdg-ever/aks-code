"""chart_ground_truth: the reviewer's chart-level ground truth -- today the member decision,
Accept or Reject, from review-ui's Rejection Rules tab (2026-10-28, user).

Keyed by chart name, as page ground truth is, so a re-run keeps it.
"""

from __future__ import annotations

import threading

from app.core.schemas import ChartGroundTruth
from app.services import backend
from app.services.ground_truth import _chart_name, clean_label

_lock = threading.Lock()


def member_decision(value: str | None) -> str | None:
    """'accept' / 'reject', or None to clear; anything else is refused."""
    text = (clean_label(value) or "").lower()
    if not text:
        return None
    if text not in {"accept", "reject"}:
        raise ValueError("the member decision is Accept or Reject")
    return text


def load_chart_ground_truth(folder_id: str) -> ChartGroundTruth:
    chart = _chart_name(folder_id)
    return backend.cosmos().load_chart_ground_truth(chart)


def save_chart_ground_truth(
    folder_id: str,
    body: ChartGroundTruth,
    *,
    user_id: int | None = None,
) -> ChartGroundTruth:

    chart = _chart_name(folder_id)
    decision = member_decision(body.memberDecision)
    reason = clean_label(body.memberDecisionReason)
    return backend.cosmos().save_chart_ground_truth(chart, decision, reason, user_id, decision_changes)


def decision_changes(before: tuple, decision: str | None, reason: str | None) -> list[dict]:
    """The Review Log: what the save changed, Accept / Reject as the tab shows them."""
    return [
        {"field": field, "before": shown(old), "after": shown(new)}
        for field, old, new, shown in (
            ("member_decision", before[0], decision, _decision_label),
            ("member_decision_reason", before[1], reason, lambda v: v),
        )
        if (old or None) != (new or None)
    ]


def _decision_label(value: str | None) -> str | None:
    return value.capitalize() if value else None
