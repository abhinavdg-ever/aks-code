"""Admins: LLM cost by chart (AKS, Cosmos DB only). The monorepo reads its chart_llm_cost table; Cosmos has no
such container yet, so the page shows no charts."""

from typing import Any

from fastapi import APIRouter, Depends
from app.core.config import Settings, get_settings
from app.routers.deps import _admin_with_db, current_user
from app.services.auth import SignedInUser

router = APIRouter()

COST_TYPES = ("rotation", "readability", "blank_junk", "page_type", "member", "signature", "dos", "encounter",
              "duplicates", "other")


@router.get("/llm-cost")
def get_llm_cost(
    settings: Settings = Depends(get_settings),
    user: SignedInUser | None = Depends(current_user),
) -> dict[str, Any]:
    """No chart_llm_cost in Cosmos DB: an empty list."""
    _admin_with_db(user, settings, what="see the LLM cost", kept="LLM cost is kept")
    return {"types": list(COST_TYPES), "items": [], "docintel_per_page": 0.0006, "pages_per_chart": 60}
