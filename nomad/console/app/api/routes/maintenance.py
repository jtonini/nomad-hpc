# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""What is in maintenance, for every page (fix 93, nomad 1.37.0).

GET /api/maintenance: the windows declared on the hub that are running, just
over (alerts about the site still held) or coming. For anyone signed in: a
cluster being down on purpose, until when and why, is what a person waiting
on a job needs to know. Who declared a window is for staff only.
"""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends

from nomad.console.app.services import maintenance as svc
from nomad.console.app.services.access import require_user

router = APIRouter()
STAFF = ("admin", "operator")


@router.get("")
async def maintenance(caller: dict = Depends(require_user)):
    rows = await asyncio.to_thread(svc.windows)
    staff = caller.get("role") in STAFF
    return {"available": svc.available(),
            "windows": [{**{k: w[k] for k in ("site", "status", "start", "until", "ends", "held_until", "reason")},
                         **({"by": w.get("by") or None} if staff else {})} for w in rows]}
