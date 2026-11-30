# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""A person's own choice: emailed about their own use, or not (fix 96, nomad 1.39).

nomad emails each person, once a week at most, what is new on their My
activity (nomad.notices): on for everyone by default. These two routes are
the caller's own choice and nobody else's (no parameter names anyone):

GET /api/notices/me: {available, on, every_days, last, sending}: whether
they are emailed, how often at most, when they last were, and whether
emails go to people yet ("people"), only for review ("review"), or not at
all ("held").

PUT /api/notices/me {"on": true|false}: their choice. Refused under View
as (read only, and not them). Kept in nomad's own record (notices.db, beside
the combined database), which `nomad notices` reads, and in the audit log.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from nomad.console.app.models.activity import log_action
from nomad.console.app.services.access import require_user

router = APIRouter()


class Choice(BaseModel):
    on: bool


def _mod():
    try:
        from nomad import notices
        return notices if hasattr(notices, "set_email") else None
    except ImportError:
        return None


def _where(N):
    """nomad's settings for the notices, and its record's path: as `nomad
    notices` finds them (the hub's nomad.toml and combined database)."""
    from nomad.config import load_config
    config = load_config() or {}
    report = None
    try:
        from nomad.condo.config import load
        report = load(None, None)
    except Exception:                    # noqa: BLE001 -- no report.toml: [notices] alone decides
        report = None
    s = N.settings(config, report)
    try:
        from nomad.actions.remote import hub_settings
        combined = hub_settings(None)["combined_db"]
    except Exception:                    # noqa: BLE001 -- the database this Console reads
        from nomad.console.app.services.database import get_combined_db_path
        combined = get_combined_db_path()
    return s, N.db_path(s, combined)


def _read(username: str) -> dict:
    N = _mod()
    if N is None:
        return {"available": False}
    s, path = _where(N)
    rec = N.open_db(path)
    try:
        return {"available": True, "on": N.wants_email(rec, username), "every_days": s.every_days,
                "last": N.last_mail(rec, username, review=False),
                "sending": "held" if s.held else ("review" if s.reviewing else "people"),
                "kinds": list(s.kinds)}
    finally:
        if rec is not None:
            rec.close()


def _write(username: str, on: bool) -> None:
    N = _mod()
    if N is None:
        raise HTTPException(status_code=409, detail="This Console's nomad sends no such emails (nomad 1.39 does).")
    _, path = _where(N)
    rec = N.open_db(path, write=True)
    try:
        N.set_email(rec, username, on, by=username)
    except N.NoticesError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None
    finally:
        rec.close()


@router.get("/me")
async def my_choice(caller: dict = Depends(require_user)):
    try:
        return await asyncio.to_thread(_read, caller.get("username") or "")
    except Exception:                    # noqa: BLE001 -- can't be read now: say so, the page goes on
        return {"available": False}


@router.put("/me")
async def set_my_choice(choice: Choice, caller: dict = Depends(require_user)):
    if caller.get("view_as_by") or caller.get("read_only"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
    username = caller.get("username") or ""
    try:
        await asyncio.to_thread(_write, username, choice.on)
    except HTTPException:
        raise
    except OSError as e:
        raise HTTPException(status_code=503, detail=f"The choice could not be kept ({e.strerror or e}).") from None
    try:
        await log_action(user=username, action="notices_email", target=username,
                         details='{"on": %s}' % ("true" if choice.on else "false"))
    except Exception:                    # noqa: BLE001 -- the audit log never blocks it
        pass
    return await asyncio.to_thread(_read, username)
