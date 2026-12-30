"""The Review UI's repository on AKS: Azure Cosmos DB only (DB_BACKEND=cosmos).

AKS's own version: it replaces the monorepo's file when the code is copied.
Page images come from Azure Blob, never from disk.
"""
from functools import lru_cache
import logging

from fastapi import Request

from app.store.base import FolderRepository
from app.core.config import Settings, get_settings

logger = logging.getLogger("review_ui.store")


def request_is_production(request: Request) -> bool:
    """Always True: the Review UI reads the database and Azure Blob only."""
    return True


@lru_cache(maxsize=1)
def repository() -> FolderRepository:
    """The one Cosmos repository, with its caches."""
    return build_repository(get_settings())


def get_repository(request: Request) -> FolderRepository:
    return repository()


def build_repository(settings: Settings) -> FolderRepository:
    from app.store.cosmos.repository import CosmosFolderRepository

    logger.info("repository=cosmos database=%s (page images from Azure Blob)", settings.cosmos_database)
    return CosmosFolderRepository(
        endpoint=settings.cosmos_endpoint,
        key=settings.cosmos_key,
        database=settings.cosmos_database,
        auth=settings.cosmos_auth,
        client_id=settings.cosmos_client_id or settings.azure_client_id,
        tenant_id=settings.cosmos_tenant_id or settings.azure_tenant_id,
        client_secret=settings.cosmos_client_secret or settings.azure_client_secret,
    )
