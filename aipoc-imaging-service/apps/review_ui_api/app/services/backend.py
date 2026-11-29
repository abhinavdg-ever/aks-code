"""The Review UI's store on AKS: Azure Cosmos DB only (DB_BACKEND=cosmos).

AKS's own version: it replaces the monorepo's file when the code is copied.
Each service reads and writes Cosmos through ``cosmos()``, the review store of the chart
views' repository (app/store/cosmos/review.py).
"""

from __future__ import annotations

import threading
from typing import Any, Optional

from app.core.config import Settings


class NotOnCosmos(RuntimeError):
    """A feature that has no Cosmos version yet; routes answer 501 with this message."""

    status = 501

    def __init__(self, what: str) -> None:
        super().__init__(f"{what} is not available on Cosmos yet (DB_BACKEND=cosmos)")
        self.detail = str(self)


def cosmos_configured(settings: Settings) -> bool:
    from app.store.cosmos.credential import configured

    return configured(
        settings.cosmos_endpoint, settings.cosmos_key, getattr(settings, "cosmos_auth", "key"),
        getattr(settings, "cosmos_tenant_id", "") or getattr(settings, "azure_tenant_id", ""),
        getattr(settings, "cosmos_client_id", "") or getattr(settings, "azure_client_id", ""),
        getattr(settings, "cosmos_client_secret", "") or getattr(settings, "azure_client_secret", ""),
    )


def store_usable(settings: Settings) -> bool:
    """Whether Cosmos can be asked at all (its settings are present)."""
    return cosmos_configured(settings)


_store: Optional[Any] = None
_store_lock = threading.Lock()


def cosmos():
    """The Cosmos review store, sharing the chart views' repository (and its page cache)."""
    global _store
    if _store is not None:
        return _store
    with _store_lock:
        if _store is None:
            from app.store.factory import repository

            _store = repository().review
    return _store


def set_cosmos(store: Optional[Any]) -> None:
    """Tests: use ``store`` (None: build from the settings again)."""
    global _store
    _store = store
