import threading

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware

from app.routers import router
from app.core.config import get_settings
from app.core.logging_setup import RequestLoggingMiddleware, configure_logging, logger
from app.services.blob_store import blob_auth_label, check_blob_access, resolved_blob_account_url

settings = get_settings()
configure_logging()


class ExtractedSwitch:
    """Extracted: LLM (default) or No LLM for one request: the ``X-Extracted``
    header (llm | raw) sets app.services.extracted_mode for the request. Any user."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        from app.services import extracted_mode

        wanted = ""
        for key, value in scope.get("headers") or []:
            if key.decode("latin-1").lower() == extracted_mode.HEADER:
                wanted = value.decode("latin-1").strip().lower()
        token = extracted_mode.use(wanted)
        from app.services import final_source

        final_wanted = ""
        for key, value in scope.get("headers") or []:
            if key.decode("latin-1").lower() == final_source.HEADER:
                final_wanted = value.decode("latin-1").strip().lower()
        final_token = final_source.use(final_wanted)
        # : which deployment's output to read on Cosmos (latest unless chosen; some excluded).
        from app.services import deployment_choice

        found = {}
        for key, value in scope.get("headers") or []:
            name = key.decode("latin-1").lower()
            if name in (deployment_choice.HEADER, deployment_choice.EXCLUDE_HEADER):
                found[name] = value.decode("latin-1")
        deployment_token = deployment_choice.use(found.get(deployment_choice.HEADER),
                                                 found.get(deployment_choice.EXCLUDE_HEADER))
        # : X-Show-Archived: 1 from a signed-in admin only.
        from app.services import tag_archive

        show = False
        auth = ""
        for key, value in scope.get("headers") or []:
            name = key.decode("latin-1").lower()
            if name == tag_archive.HEADER:
                show = value.decode("latin-1").strip() == "1"
            elif name == "authorization":
                auth = value.decode("latin-1")
        if show:
            show = _is_admin(auth)
        show_token = tag_archive.use(show)

        async def send_vary(message):
            # : the same URL answers per X-Extracted -- a cache must keep the two apart
            # (the admin's Extracted and Extracted (LLM) columns fetch both).
            if message.get("type") == "http.response.start":
                headers = list(message.get("headers") or [])
                headers.append((b"vary", extracted_mode.HEADER.encode("latin-1")))
                headers.append((b"vary", final_source.HEADER.encode("latin-1")))
                headers.append((b"vary", tag_archive.HEADER.encode("latin-1")))
                headers.append((b"vary", deployment_choice.HEADER.encode("latin-1")))
                headers.append((b"vary", deployment_choice.EXCLUDE_HEADER.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.inner(scope, receive, send_vary)
        finally:
            extracted_mode.reset(token)
            final_source.reset(final_token)
            tag_archive.reset(show_token)
            deployment_choice.reset(deployment_token)


def _is_admin(authorization: str) -> bool:
    """The Authorization header's token is a signed-in admin's."""
    try:
        from app.core.config import get_settings
        from app.services.auth import read_token

        token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
        user = read_token(get_settings(), token) if token else None
        return bool(user and user.role == "admin")
    except Exception:  # noqa: BLE001 - not an admin: archived charts stay hidden
        return False


app = FastAPI(title="Advantmed Imaging UI", version="0.1.0")
app.add_middleware(ExtractedSwitch)
app.add_middleware(RequestLoggingMiddleware)
# /ocr and /imaging return whole-chart JSON that compresses 5-10x. Level 5
# trades a little ratio for much less CPU than the default 9.
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=5)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins or ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router, prefix="/api")


def _check_sources() -> None:
    """The slow check, off the startup path."""
    logger.info("  blob access : %s", check_blob_access(settings))


@app.on_event("startup")
def _startup() -> None:
    # The results come from Azure Cosmos DB, the page images from Azure Blob.
    logger.info("review-ui starting — Cosmos DB + Azure Blob")
    logger.info("  results     : Cosmos DB, database %s", settings.cosmos_database)
    logger.warning("  not on Cosmos yet (501): accuracy report, search by value")
    logger.info("  page images : Azure Blob")
    logger.info("  account     : %s", resolved_blob_account_url(settings) or "(not set)")
    logger.info("  auth        : %s", blob_auth_label(settings))
    logger.info("  container   : %s", settings.blob_container.strip() or "(per chart: chart_list.blob_container)")
    threading.Thread(target=_check_sources, name="source-check", daemon=True).start()


def _database_target() -> str:
    """The Cosmos database's name (never the endpoint or a key)."""
    return f"cosmos {settings.cosmos_database}"


@app.get("/")
def root() -> dict[str, str]:
    return {
        "service": "advantmed-imaging-ui",
        "data_mode": settings.data_mode,
        "db_backend": settings.db_backend,
        "mode_label": settings.mode_label,
        "database": _database_target(),
        "docs": "/docs",
    }
