# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Research computing's policies, Help > Policies (fix 129, with nomad
1.48.3): the documents [[console.policies]] in nomad.toml lists, each a file
the Console serves or a link to where it lives. Everyone signed in reads
them; staff also see where each file is and why one doesn't show.

    GET /api/policies              the list (read from nomad.toml each time)
    GET /api/policies/{id}         one document's file; ?download=true to save it

Only the files listed are served, by the id the list gives them: a path is
never taken from the request. HTML is served sandboxed (no scripts run).
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from nomad.console.app.services.access import require_user

router = APIRouter(dependencies=[Depends(require_user)])

NEED = "Policies need nomad 1.48.3 or later where the Console runs."
_ID = re.compile(r"^[a-z0-9-]{1,64}$")


def available() -> bool:
    try:
        from nomad.config import policies  # noqa: F401
    except ImportError:
        return False
    return True


def _staff(caller: dict) -> bool:
    return caller.get("role") in ("admin", "operator")


def _read():
    from nomad.config import load_config
    from nomad.config import policies as pol
    try:
        cfg = load_config() or {}
    except Exception as exc:                    # an unreadable nomad.toml: none, and why
        return [], [f"nomad.toml doesn't read ({type(exc).__name__})"]
    return pol.read(cfg)


@router.get("")
async def listed(caller: dict = Depends(require_user)):
    """The policies, as anyone signed in may know them; for staff, where each
    file is, why one doesn't show, and what is wrong with the list."""
    staff = _staff(caller)
    if not available():
        return {"available": False, "why": NEED, "policies": [], "staff": staff}
    items, problems = await run_in_threadpool(_read)
    out = []
    for p in items:
        if p.problem and not staff:
            continue                            # nothing to open: not listed
        row = p.public()
        if staff:
            row |= {"file": p.file, "problem": p.problem}
        out.append(row)
    body = {"available": True, "staff": staff, "policies": out}
    if staff:
        body["problems"] = problems
    return body


@router.get("/{pid}")
async def document(pid: str, download: bool = Query(False), caller: dict = Depends(require_user)):
    """One listed document's file, inline (a PDF, sandboxed HTML, text) or
    to save."""
    if not _ID.match(pid):
        raise HTTPException(status_code=404, detail="No such policy.")
    if not available():
        raise HTTPException(status_code=409, detail=NEED)
    items, _ = await run_in_threadpool(_read)
    p = next((x for x in items if x.id == pid), None)
    if p is None or p.kind == "link":
        raise HTTPException(status_code=404, detail="No such policy.")
    if p.problem:
        if not _staff(caller):                   # not listed for them: not there
            raise HTTPException(status_code=404, detail="No such policy.")
        raise HTTPException(status_code=409, detail=f"{p.file}: {p.problem}")

    def load() -> bytes:
        from nomad.config import policies as pol
        with open(p.file, "rb") as fh:
            data = fh.read(pol.MAX_BYTES + 1)
        if len(data) > pol.MAX_BYTES:
            raise ValueError("too large")
        return data
    try:
        data = await run_in_threadpool(load)
    except (OSError, ValueError):
        raise HTTPException(status_code=409, detail="That document can't be opened just now.")
    ext = {"pdf": "pdf", "html": "html", "markdown": "md", "text": "txt"}[p.kind]
    media = {"pdf": "application/pdf", "html": "text/html; charset=utf-8",
             "markdown": "text/plain; charset=utf-8", "text": "text/plain; charset=utf-8"}[p.kind]
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=300",
               "Content-Disposition": f'{"attachment" if download else "inline"}; filename="{p.id}.{ext}"'}
    if p.kind != "pdf":
        # Opened on its own, HTML runs nothing and loads nothing (a browser's
        # PDF viewer won't show in a sandbox, and a PDF runs no page script).
        headers["Content-Security-Policy"] = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox"
    return Response(content=data, media_type=media, headers=headers)
