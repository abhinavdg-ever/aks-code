"""Which table "Final" reads, per request.

* ``final``: imaging_final (rules only). The admin's Page Details Final and the Accuracy page's Final.
* ``final_llm``: imaging_final_llm (Final with the LLM's answers). The Accuracy page's Final (LLM).
* ``client``: Final (LLM) with Final's provider signature. The
  Accuracy page's Client, and the client's copy (CLIENT_VIEW=true) always.

The browser sends ``X-Final: final | final_llm | client``; with no header the client's copy reads client and
any other deployment final. ``sql`` points a statement's ``imaging_final f`` join (and the
v_accuracy_page view) at imaging_final_llm, so every Final reader serves both. A database without
imaging_final_llm keeps reading imaging_final.
"""
from __future__ import annotations

import contextvars
from typing import Optional

HEADER = "x-final"
MODES = ("final", "final_llm", "client")
_MODE: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("final_source", default=None)


def use(mode: Optional[str]) -> contextvars.Token:
    return _MODE.set(mode if mode in MODES else None)


def reset(token: contextvars.Token) -> None:
    _MODE.reset(token)


def mode() -> str:
    chosen = _MODE.get()
    if chosen:
        return chosen
    from app.core.config import get_settings

    # : the client's copy reads Client.
    return "client" if get_settings().client_view else "final"


def llm() -> bool:
    """Final (LLM) or Client: both read imaging_final_llm."""
    return mode() in ("final_llm", "client")


def client() -> bool:
    """: Final (LLM) with Final's provider signature."""
    return mode() == "client"






def cosmos_field() -> str:
    """The page doc field Final reads on Cosmos."""
    return "imaging_final_llm" if llm() else "imaging_final"
