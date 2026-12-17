# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Invitations to the Console, made from the shell (1.68.0).

    nomad console invite kim                 a link for kim (a viewer), for a week
    nomad console invite pat --role admin    an administrator: the lab's PI, say

The same invitations the Console makes in Settings > People (Console fix 151),
in the same file (~/.nomad/invites.json of the account that runs the Console,
readable by it alone): the link, opened within INVITE_DAYS, lets that person
set their own password, once. Only the link's SHA-256 is kept. Made here,
the Console need not be running yet: `nomad init` makes the PI's own and the
lab's this way.

Standard library only: no web packages needed.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timedelta
from pathlib import Path

INVITE_DAYS = 7
KEEP_USED_DAYS = 30
ROLES = ("viewer", "operator", "admin")
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")


class InviteError(Exception):
    pass


def folder() -> Path:
    """Where the Console keeps its accounts: ~/.nomad of this account."""
    return Path.home() / ".nomad"


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)


def _load(path: Path) -> dict:
    try:
        got = json.loads(path.read_text())
        return got if isinstance(got, dict) else {}
    except (OSError, ValueError):
        return {}


def _open(inv: dict, now: datetime) -> bool:
    return not inv.get("used") and inv.get("expires", "") > now.isoformat(timespec="seconds")


def make(username: str, role: str = "viewer", by: str = "nomad", days: int = INVITE_DAYS,
         home: Path | None = None, now: datetime | None = None) -> dict:
    """A new invitation for ``username``: {username, role, token, expires,
    replaced}. An open one for the same name is replaced (its link stops
    working). Refused for a name that has a Console password already."""
    name = (username or "").strip()
    if not _NAME.match(name):
        raise InviteError(f"{username!r}: a username has letters, digits, '.', '_' and '-', "
                          "and doesn't begin with '.' or '-'")
    if role not in ROLES:
        raise InviteError(f"{role!r}: the role is one of {', '.join(ROLES)}")
    base = home or folder()
    if has_password(name, home=base):
        raise InviteError(f"{name} has a Console password already: they sign in with it")
    now = now or datetime.now()
    cut = (now - timedelta(days=KEEP_USED_DAYS)).isoformat(timespec="seconds")
    path = base / "invites.json"
    invites = {k: v for k, v in _load(path).items()
               if isinstance(v, dict) and (v.get("used") or v.get("expires", "")) > cut}
    replaced = name in invites and _open(invites[name], now)
    token = secrets.token_urlsafe(24)
    expires = (now + timedelta(days=days)).isoformat(timespec="seconds")
    invites[name] = {"digest": hashlib.sha256(token.encode()).hexdigest(), "role": role, "by": by,
                     "created": now.isoformat(timespec="seconds"), "expires": expires}
    _write_private(path, json.dumps(invites, indent=2))
    return {"username": name, "role": role, "token": token, "expires": expires, "replaced": replaced}


def has_password(username: str, home: Path | None = None) -> bool:
    """Whether ``username`` has a Console password already (they sign in with
    it: no invitation)."""
    users = _load((home or folder()) / "users.json")
    entry = users.get((username or "").strip())
    return isinstance(entry, dict) and bool(entry.get("password_hash"))


def link(base_url: str, token: str) -> str:
    """The address to send: the Console's, then /welcome#TOKEN (a browser
    never sends what follows the '#')."""
    return f"{base_url.rstrip('/')}/welcome#{token}"


def until_words(expires: str) -> str:
    try:
        return "until " + datetime.fromisoformat(expires).strftime("%a %-d %b, %H:%M")
    except ValueError:
        return f"until {expires}"
