# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Each lab's term report in the Console (fix 126, with nomad 1.48.0): the
report its PI gets by email each term (`nomad usage-report labs`), built now
from the hub's data, for the term under way (so far) or the last that ended.

A PI sees the labs they lead (not a research assistant: a PI's own work is
in it); staff see any lab's, and research computing's summary of every lab.

    GET /api/lab-reports/labs      the labs the caller may open, and the terms
    GET /api/lab-reports/report    one report (lab=GROUP, term=current|last, summary=true for
                                   staff), as HTML; format=pdf for its PDF
"""
from __future__ import annotations

import os
import re
import threading
import time
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from nomad.console.app.services.access import lab_scope, require_user
from nomad.console.app.services.database import get_combined_db_path

router = APIRouter(dependencies=[Depends(require_user)])

NEED = "The lab reports need nomad 1.48.0 or later where the Console runs."
NOT_YOURS = "Only the term reports of the labs you lead."
_GROUP = re.compile(r"^[A-Za-z0-9._$-]{1,64}$")
# A report takes seconds to build: kept a few minutes, per lab and term.
KEEP_SECONDS = 300
_KEPT: dict = {}
_LOCK = threading.Lock()


def available() -> bool:
    try:
        from nomad.condo import term  # noqa: F401
    except ImportError:
        return False
    return True


def _nomad_config() -> dict:
    try:
        from nomad.config import load_config
        return load_config() or {}
    except Exception:
        return {}


def _settings():
    """report.toml's settings, or (None, why it doesn't read)."""
    from nomad.console.app.services import condos
    return condos.load_settings()


def _open():
    db = get_combined_db_path()
    if not os.path.exists(str(db)):
        raise HTTPException(status_code=409, detail="No nomad database here yet.")
    from nomad.facts import open_readonly
    return open_readonly(db)


def _term(settings, which: str, now: datetime):
    from nomad.condo import term
    terms = settings.delivery.terms
    return term.term_of(terms, now) if which == "current" else term.last_term(terms, now)


def _said(t0, t1, name, now) -> dict:
    from nomad.condo import term
    return {"label": term.label(t0, t1, name), "span": term.span(t0, t1), "so_far": t1 > now,
            "from": t0.date().isoformat(), "to": t1.date().isoformat()}


async def _led(caller: dict) -> list[dict] | None:
    """None for staff; else the labs the caller leads ({group, name})."""
    scope = await lab_scope(caller)
    if scope is None:
        return None
    return [{"group": lab["group"], "name": lab["name"]} for lab in scope["labs"] if lab.get("as", "pi") == "pi"]


@router.get("/labs")
async def labs(caller: dict = Depends(require_user)):
    """The labs the caller may open a term report of: theirs (a PI), every
    lab (staff); and this term and the last."""
    led = await _led(caller)
    if not available():
        return {"available": False, "why": NEED, "labs": [], "staff": led is None}
    settings, problem = await run_in_threadpool(_settings)
    if problem:
        return {"available": False, "staff": led is None, "labs": [],
                "why": (f"report.toml doesn't read: {problem}" if led is None
                        else "The lab reports aren't set up here yet.")}
    now = datetime.now()
    terms = {w: _said(*_term(settings, w, now), now) for w in ("current", "last")}
    if led is not None:
        return {"available": True, "staff": False, "labs": led, "terms": terms}

    def every():
        from nomad import lab_check
        conn = _open()
        try:
            return [{"group": lab.group, "name": lab.name, "leaders": list(lab.leaders), "condo": bool(lab.condos)}
                    for lab in lab_check.labs(conn, _nomad_config(), settings, now=now, alone=True)]
        finally:
            conn.close()
    return {"available": True, "staff": True, "labs": await run_in_threadpool(every), "terms": terms,
            "condo_owners": settings.delivery.term_condo_owners}


def _build(settings, which: str, lab: str | None, fmt: str):
    """The report's HTML (or PDF bytes), built now or kept from a few minutes ago."""
    from nomad.condo import branding, term
    now = datetime.now()
    t0, t1, name = _term(settings, which, now)
    k = (which, lab, fmt, t0, t1)
    with _LOCK:
        hit = _KEPT.get(k)
        if hit and time.monotonic() - hit[0] < KEEP_SECONDS:
            return hit[1]
    cfg = _nomad_config()
    conn = _open()
    try:
        # A lab that holds condos is shown too: its PI may look whenever.
        data = term.build(conn, settings, t0, t1, name=name, nomad_config=cfg,
                          only=[lab] if lab else None, condo_owners=True if lab else None, now=now)
    finally:
        conn.close()
    brand = branding.read(cfg, getattr(settings.delivery, "branding", True))
    built, summary = term.build_all(data, settings, ["html", "pdf"] if fmt == "pdf" else ["html"], brand)
    b = summary if lab is None else (built[0] if built else None)
    if b is None:
        raise HTTPException(status_code=404, detail="No such lab.")
    if fmt == "pdf":
        if b.pdf is None:
            raise HTTPException(status_code=409, detail=f"No PDF here: {b.pdf_error or 'fpdf2 is not installed'}.")
        out = (b.pdf, f"{term.key(t0, t1)}")
    else:
        out = (b.html, None)
    with _LOCK:
        for old in [x for x, v in _KEPT.items() if time.monotonic() - v[0] >= KEEP_SECONDS]:
            _KEPT.pop(old, None)
        _KEPT[k] = (time.monotonic(), out)
    return out


@router.get("/report")
async def report(lab: str | None = Query(None, max_length=64), term: str = "current", summary: bool = False,
                 format: str = "html", caller: dict = Depends(require_user)):
    """One lab's term report as its PI gets it (or, for staff, the summary)."""
    if term not in ("current", "last"):
        raise HTTPException(status_code=422, detail="term is current or last")
    if format not in ("html", "pdf"):
        raise HTTPException(status_code=422, detail="format is html or pdf")
    if lab is not None and not _GROUP.match(lab):
        raise HTTPException(status_code=422, detail="lab is a group's name")
    led = await _led(caller)
    if summary:
        if led is not None:
            raise HTTPException(status_code=403, detail="The summary of every lab is research computing's.")
        lab = None
    elif lab is None:
        raise HTTPException(status_code=422, detail="lab is needed (or summary=true)")
    elif led is not None and lab not in {x["group"] for x in led}:
        raise HTTPException(status_code=403, detail=NOT_YOURS)
    if not available():
        raise HTTPException(status_code=409, detail=NEED)
    settings, problem = await run_in_threadpool(_settings)
    if problem:
        raise HTTPException(status_code=409, detail=(f"report.toml doesn't read: {problem}" if led is None
                                                    else "The lab reports aren't set up here yet."))
    try:
        body, key = await run_in_threadpool(_build, settings, term, lab, format)
    except ValueError as e:
        raise HTTPException(status_code=404 if "no lab" in str(e) else 400,
                            detail="No such lab." if "no lab" in str(e) else str(e))
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}
    if format == "pdf":
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", lab or "summary").strip("._") or "lab"
        headers["Content-Disposition"] = f'attachment; filename="{name}-{key}.pdf"'
        return Response(content=body, media_type="application/pdf", headers=headers)
    headers["Content-Security-Policy"] = "default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox"
    return Response(content=body, media_type="text/html; charset=utf-8", headers=headers)
