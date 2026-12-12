"""Which table "Final" reads, per request (2026-12-12, user: "Extracted do the tables. Final ->
imaging_final, Final_LLM -> imaging_final_llm"; "Now the Final will show the Final_LLM in client view").

* ``final``: imaging_final (rules only). The admin's Page Details Final and the Accuracy page's Final.
* ``final_llm``: imaging_final_llm (Final with the LLM's answers). The client's copy (CLIENT_VIEW=true)
  always; the Accuracy page's Final (LLM).

The browser sends ``X-Final: final | final_llm``; with no header the client's copy reads final_llm and
any other deployment final. ``sql()`` points a statement's ``imaging_final f`` join (and the
v_accuracy_page view) at imaging_final_llm, so every Final reader serves both. A database without
imaging_final_llm (before migrations/2026-12-12.sql) keeps reading imaging_final.
"""
from __future__ import annotations

import contextvars
import threading
from typing import Any, Optional

HEADER = "x-final"
MODES = ("final", "final_llm")
_MODE: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("final_source", default=None)
_TABLE_READY: dict[str, str] = {}
_LOCK = threading.Lock()


def use(mode: Optional[str]) -> contextvars.Token:
    return _MODE.set(mode if mode in MODES else None)


def reset(token: contextvars.Token) -> None:
    _MODE.reset(token)


def mode() -> str:
    chosen = _MODE.get()
    if chosen:
        return chosen
    from app.core.config import get_settings

    return "final_llm" if get_settings().client_view else "final"


def llm() -> bool:
    return mode() == "final_llm"


def table_ready(cur: Any, key: str = "") -> str:
    """What Final (LLM) reads (checked once per database): the source below, or "" when
    imaging_final_llm does not exist (before migrations/2026-12-12.sql) -- then Final stays imaging_final."""
    with _LOCK:
        if key in _TABLE_READY:
            return _TABLE_READY[key]
    try:
        source = _source(cur)
    except Exception:  # noqa: BLE001 - an unreadable catalog reads as "not there"
        source = ""
    with _LOCK:
        _TABLE_READY[key] = source
    return source


def prepare() -> str:
    """table_ready on a pooled connection (the repository's callers have no cursor of their own)."""
    key = f"{database_url}|{db_schema or ''}"
    with _LOCK:
        if key in _TABLE_READY:
            return _TABLE_READY[key]
    from app.services import db

    with db.connection() as conn, conn.cursor() as cur:
        return table_ready(cur, key)


def cosmos_field() -> str:
    """The page doc field Final reads on Cosmos."""
    return "imaging_final_llm" if llm() else "imaging_final"
