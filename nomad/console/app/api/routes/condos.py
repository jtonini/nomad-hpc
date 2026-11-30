# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Settings → Condo reports (fix 47), for admins: report.toml's condo
settings, the condos the nodes show with the owners nomad guesses, changes
to the file, a report as its owner would get it, and sending a month to
review_to. app.services.condos does the work, through nomad's own code.

    GET  /api/condos/settings            what report.toml says, and whether the Console may write it
    GET  /api/condos/found               each cluster's condos, owner guesses and their evidence
    GET  /api/condos/status              what is left to set up (nomad 1.15.5)
    POST /api/condos/plan                the change to report.toml, not written
    POST /api/condos/apply               ... written (a copy of the old file kept)
    POST /api/condos/draft               the condos report.toml doesn't list yet (apply: add them)
    GET  /api/condos/preview             one report (or the summary), as HTML
    POST /api/condos/send-review         start sending a month's reports to review_to
    GET  /api/condos/send-review         how that send is going
"""
from __future__ import annotations

import os
import re

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from nomad.console.app.services import condos as svc
from nomad.console.app.services.access import require_admin
from nomad.console.app.services.database import get_combined_db_path

router = APIRouter(dependencies=[Depends(require_admin)])

_MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
_NAME = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _need():
    if not svc.available():
        raise HTTPException(status_code=409, detail=svc.NEED)


def _nomad_config() -> dict:
    try:
        from nomad.config import load_config
        return load_config() or {}
    except Exception:
        return {}


def _open():
    db = get_combined_db_path()
    if not os.path.exists(str(db)):
        raise HTTPException(status_code=409, detail="No nomad database here yet.")
    from nomad.facts import open_readonly
    return open_readonly(db)


def _refused(e: svc.Refused):
    return HTTPException(status_code=400, detail=str(e))


@router.get("/settings")
async def get_settings():
    _need()
    settings, problem = await run_in_threadpool(svc.load_settings)
    return svc.settings_view(settings, problem)


@router.get("/found")
async def found():
    """Each cluster's condos from the node readings, with owner guesses."""
    _need()
    from nomad.console.app.services.answers import kept

    def compute():
        settings, _ = svc.load_settings()
        conn = _open()
        try:
            return {"clusters": svc.discover(conn, settings, _nomad_config())}
        finally:
            conn.close()
    paths = [get_combined_db_path(), svc.report_path()]
    cfg = svc.config_path()
    if cfg:
        paths.append(cfg)
    return await kept(("condos-found",), compute, paths=paths)


@router.get("/status")
async def status():
    """What is left to set up: new or gone condos, owners not confirmed,
    reports without an address or sender, the timer; notes."""
    _need()
    from nomad.console.app.services.answers import kept

    def compute():
        settings, problem = svc.load_settings()
        db = get_combined_db_path()
        conn = _open() if os.path.exists(str(db)) else None
        try:
            return svc.status(conn, settings, _nomad_config(), problem)
        finally:
            if conn is not None:
                conn.close()
    paths = [get_combined_db_path(), svc.report_path(), *svc.TIMER_FILES]
    cfg = svc.config_path()
    if cfg:
        paths.append(cfg)
    return await kept(("condos-status",), compute, paths=paths)


@router.post("/plan")
async def plan(body: dict = Body(...)):
    _need()
    try:
        return await run_in_threadpool(svc.plan_view, body)
    except svc.Refused as e:
        raise _refused(e)


@router.post("/apply")
async def apply(body: dict = Body(...)):
    _need()
    try:
        out = await run_in_threadpool(svc.apply, body)
    except svc.Refused as e:
        raise _refused(e)
    _forget()
    return out


@router.post("/draft")
async def draft(apply: bool = False, base: str | None = Query(None, max_length=64)):
    """What `nomad usage-report condos init` would add (apply: add it, if
    report.toml is still ``base``, the file the draft was shown on)."""
    _need()

    def work():
        settings, problem = svc.load_settings()
        if problem:
            raise svc.Refused(f"report.toml doesn't read: {problem}")
        conn = _open()
        try:
            if apply:
                return svc.apply_draft(conn, settings, _nomad_config(), base)
            text, said = svc.draft(conn, settings, _nomad_config())
            return {"text": text, "added": said, "base": svc.digest(svc.report_path())}
        finally:
            conn.close()
    try:
        out = await run_in_threadpool(work)
    except svc.Refused as e:
        raise _refused(e)
    if apply:
        _forget()
    return out


@router.get("/preview")
async def preview(month: str | None = None, cluster: str | None = Query(None),
                  condo: str | None = Query(None)):
    """One report as its owner gets it, or the summary without ``condo``."""
    _need()
    month = month or svc.last_month()
    if not _MONTH.match(month):
        raise HTTPException(status_code=422, detail="month is YYYY-MM")
    for v in (cluster, condo):
        if v is not None and not _NAME.match(v):
            raise HTTPException(status_code=422, detail="a cluster or condo name, letters and digits")

    def work():
        settings, problem = svc.load_settings()
        if problem:
            raise svc.Refused(f"report.toml doesn't read: {problem}")
        conn = _open()
        try:
            return svc.preview(conn, settings, _nomad_config(), month, cluster, condo)
        finally:
            conn.close()
    try:
        page = await run_in_threadpool(work)
    except svc.Refused as e:
        raise _refused(e)
    headers = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store",
               "Content-Security-Policy": "default-src 'none'; img-src data:; style-src 'unsafe-inline'; sandbox"}
    return Response(content=page, media_type="text/html; charset=utf-8", headers=headers)


@router.post("/send-review")
async def send_review(month: str | None = None, resend: bool = False):
    """Start sending; GET /send-review says how it is going."""
    _need()
    month = month or svc.last_month()
    if not _MONTH.match(month):
        raise HTTPException(status_code=422, detail="month is YYYY-MM")
    _open().close()                       # no database: say so now, not later
    try:
        return await run_in_threadpool(svc.start_send_review, _open, _nomad_config(), month, resend)
    except svc.Refused as e:
        raise _refused(e)


@router.get("/send-review")
async def send_review_state():
    _need()
    return svc.send_state()


def _forget():
    try:
        from nomad.console.app.services import answers
        answers.forget()
    except Exception:
        pass
