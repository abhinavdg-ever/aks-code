"""Admins: LLM cost by chart (AKS, Cosmos DB only): the charts' cost documents in ``metrics`` (period "cost",
written by the worker after each run)."""

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from app.core.config import Settings, get_settings
from app.routers.deps import _admin_with_db, current_user
from app.services.auth import SignedInUser

logger = logging.getLogger("review_ui.api")
router = APIRouter()

COST_TYPES = ("rotation", "readability", "blank_junk", "page_type", "member", "signature", "dos", "encounter",
              "duplicates", "other")
DOCINTEL_PER_PAGE = 0.0006  # $0.60 per 1000 pages
PAGES_PER_CHART = 70
_SYSTEM = ("id", "period", "_rid", "_self", "_etag", "_attachments", "_ts", "created_at", "updated_at",
           "docintel_cost", "total_cost")


def _row(doc: dict[str, Any], tags: list[str]) -> dict[str, Any]:
    row = {k: v for k, v in doc.items() if k not in _SYSTEM}
    row["run_id"] = str(doc["run_id"]) if doc.get("run_id") else None
    row["batch_id"] = str(doc["batch_id"]) if doc.get("batch_id") else None
    row["tags"] = tags
    docintel = round(int(doc.get("docintel_pages") or 0) * DOCINTEL_PER_PAGE, 6)
    row["docintel_cost"] = docintel
    row["total_cost"] = round(float(doc.get("llm_cost") or 0) + docintel, 6)
    return row


@router.get("/llm-cost")
def get_llm_cost(
    settings: Settings = Depends(get_settings),
    user: SignedInUser | None = Depends(current_user),
    limit: int = Query(default=5000, ge=1, le=20000),
) -> dict[str, Any]:
    """One row per chart: its run, batch, tags, last run, pages, LLM cost by type, Doc Intel and total."""
    _admin_with_db(user, settings, what="see the LLM cost", kept="LLM cost is kept")
    from app.services import backend

    base = {"types": list(COST_TYPES), "docintel_per_page": DOCINTEL_PER_PAGE, "pages_per_chart": PAGES_PER_CHART}
    try:
        review = backend.cosmos()
        docs = [d for d in review.query("metrics", "SELECT * FROM c", "cost") if d.get("period") == "cost"]
        try:
            tags = {name: [str(t) for t in (raw or []) if str(t).strip()] for name, raw in review.chart_tags().items()}
        except Exception as exc:  # noqa: BLE001 - tags are a filter, not the table
            logger.warning("llm cost: tags not read: %s", exc)
            tags = {}
    except Exception as exc:
        logger.warning("llm cost read failed: %s", exc)
        raise HTTPException(status_code=502, detail="Could not read the LLM cost") from exc
    docs = sorted(_shown_deployment(docs), key=lambda d: str(d.get("last_run_completed_at") or ""),
                  reverse=True)[:limit]
    return {**base, "items": [_row(d, tags.get(str(d.get("chart_name")), [])) for d in docs]}


def _shown_deployment(docs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One cost document per chart: the deployment this request reads (latest unless chosen, some left out)."""
    from app.services import deployment_choice
    from app.store.cosmos import deployment

    by_chart: dict[str, list[dict[str, Any]]] = {}
    for d in docs:
        by_chart.setdefault(str(d.get("chart_name")), []).append(d)
    version, skip = deployment_choice.choice()
    out = []
    for found in by_chart.values():
        mine = {deployment.of(d): d for d in found}
        shown = deployment.choose(mine, version, skip)
        if shown is not None:
            out.append(mine[shown])
    return out
