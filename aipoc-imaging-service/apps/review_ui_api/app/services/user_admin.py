"""Admins' user management in review-ui: create a user, reset a user's password, or change a
user's role (2026-11-29).

The same table and hash format as utilities/create_user.py, but the two actions are
kept apart: creating never touches an existing username (any case), and a reset
only changes the password of a user that exists.
"""

from __future__ import annotations

import re
from typing import Any

from app.services import backend
from app.services.auth import hash_password

ROLES = ("reviewer", "admin", "viewer")
MIN_PASSWORD = 8
_USERNAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]{1,99}")


class UserError(ValueError):
    """A request the table cannot take; ``status`` is the HTTP status to answer with."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _check_password(password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise UserError(400, f"The password needs at least {MIN_PASSWORD} characters")


def list_users() -> list[dict[str, Any]]:
    """Every user, without the hash."""
    return backend.cosmos().list_users()


def create_user(*, username: str, name: str, password: str, role: str) -> dict[str, Any]:
    """A new user. 409 when the username is taken in any case."""
    username = (username or "").strip()
    if not _USERNAME.fullmatch(username):
        raise UserError(400, "A username is 2-100 letters, digits, '.', '_', '-' or '@'")
    if role not in ROLES:
        raise UserError(400, f"The role must be one of {', '.join(ROLES)}")
    _check_password(password)
    shown = (name or "").strip() or username
    store = backend.cosmos()
    taken = store.find_user(username)
    if taken:
        raise UserError(409, f"The username {taken['username']} already exists: reset its password instead")
    store.create_user(username=username, name=shown, role=role, password_hash=hash_password(password))
    return {"username": username, "name": shown, "role": role}


def reset_password(*, username: str, password: str) -> dict[str, Any]:
    """A new password for an existing user. 404 when there is no such user."""
    _check_password(password)
    doc = backend.cosmos().set_password((username or "").strip(), hash_password(password))
    if doc is None:
        raise UserError(404, f"No user named {username}: create it instead")
    return {"username": doc.get("username"), "name": doc.get("name"), "role": doc.get("role")}


def set_role(*, username: str, role: str, by: str) -> dict[str, Any]:
    """A new role for an existing user (2026-11-29, user: upgrade a reviewer / viewer). 404 when
    there is no such user; an admin cannot change their own role (so nobody locks themselves out)."""
    username = (username or "").strip()
    if role not in ROLES:
        raise UserError(400, f"The role must be one of {', '.join(ROLES)}")
    if username.casefold() == (by or "").strip().casefold():
        raise UserError(400, "You cannot change your own role: ask another admin")
    doc = backend.cosmos().set_role(username, role)
    if doc is None:
        raise UserError(404, f"No user named {username}")
    return {"username": doc.get("username"), "name": doc.get("name"), "role": doc.get("role")}
