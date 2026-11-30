# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Training the model from Data readiness (fix 110; nomad 1.45.0): TESSERA, on a
worker with a GPU (gpuws1), asked by the hub.

Signed in:
    GET  /api/ml/status              operators and administrators: [ml.train], the request
                                     queued or running, the last result, the last few
    POST /api/ml/train {note?}       administrators: queue a request (audited first)
    POST /api/ml/cancel {id}         administrators: cancel a queued one (audited first)

The worker, with its key in X-ML-Worker-Key ([ml.train] key_file on this machine; no
one signed in is admitted):
    POST /api/ml/worker/hello                    is it on, and is anything queued
    POST /api/ml/worker/claim  {worker}          the oldest queued request, now its
    POST /api/ml/worker/{id}/data {worker}       the jobs' request-time figures (no person,
                                                 job name or ID, partition or cluster name)
    POST /api/ml/worker/{id}/progress {worker, text}
    POST /api/ml/worker/{id}/result {worker, summary, scores}
    POST /api/ml/worker/{id}/fail {worker, error}

The requests live in ml.db (nomad.learn.records), beside lab_check.db: the
account the Console runs as writes it. Which row was which job stays here.
"""
from __future__ import annotations

import gzip
import hmac
import json
import logging
import re

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from nomad.console.app.services.access import require_user

router = APIRouter()
worker_router = APIRouter()
log = logging.getLogger(__name__)

NEED = "Training from the Console comes with nomad 1.45.0. Upgrade nomad in the Console's environment and restart it."
_WORKER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
RESULT_MOST = 64 * 1024 * 1024


def _learn():
    try:
        from nomad.learn import records as R
        from nomad.learn import settings as S
        return R, S
    except ImportError:
        raise HTTPException(status_code=503, detail=NEED) from None


def _context():
    """(records module, settings module, nomad.toml, [ml.train] settings, ml.db's path)."""
    from nomad.config import load_config

    from nomad.console.app.services import condos as condo_svc
    R, S = _learn()
    config = load_config() or {}
    return R, S, config, S.settings(config), R.db_path(config, condo_svc.config_path())


def _close(c):
    try:
        if c is not None:
            c.close()
    except Exception:                      # noqa: BLE001
        pass


def _me(caller: dict) -> str:
    return (caller.get("username") or "").strip().lower()


async def _audit(who: str, action: str, target: str, details: dict):
    from nomad.console.app.models.activity import log_action
    try:
        await log_action(who, action, target, json.dumps(details))
    except Exception as e:
        log.error("%s not kept, the audit log could not be written: %s", action, e)
        raise HTTPException(status_code=503, detail="The audit log can't be written just now, so nothing was asked.")


def _operator(caller: dict = Depends(require_user)) -> dict:
    if caller.get("role") not in ("admin", "operator"):
        raise HTTPException(status_code=403, detail="Available to operators and administrators only")
    return caller


def _admin(caller: dict = Depends(require_user)) -> dict:
    if caller.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")
    if caller.get("view_as_by"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
    return caller


# --- signed in -------------------------------------------------------------------------------

@router.get("/status")
async def ml_status(caller: dict = Depends(_operator)):
    def work():
        R, S, config, s, path = _context()
        rec = R.open_records(path)
        try:
            got = R.status(rec, s)
        finally:
            _close(rec)
        return {**got, "key_ready": S.read_key(s.key_file) is not None}
    got = await run_in_threadpool(work)
    return {**got, "can_train": caller.get("role") == "admin" and not caller.get("view_as_by")}


class Train(BaseModel):
    note: str | None = Field(None, max_length=300)


@router.post("/train")
async def ml_train(body: Train, caller: dict = Depends(_admin)):
    """Queue a request with [ml.train]'s settings now: the worker takes it when it next asks."""
    who = _me(caller)

    def check():
        R, S, config, s, path = _context()
        if not s.enabled:
            raise HTTPException(status_code=409, detail="Training from the Console is off ([ml.train] enabled).")
        if S.read_key(s.key_file) is None:
            raise HTTPException(status_code=409, detail="No worker can ask yet: there is no worker key on the hub "
                                                        "(nomad ml key, as the account the Console runs as).")
        rec = R.open_records(path)
        try:
            busy = R.status(rec, s)["current"] if rec is not None else None
        finally:
            _close(rec)
        if busy:
            raise HTTPException(status_code=409, detail=f"Request {busy['id']} is {busy['state']} already.")
        return R, s, path
    R, s, path = await run_in_threadpool(check)
    await _audit(who, "ml_train", s.trainer or "worker", {"plan": s.plan(), "note": body.note})

    def keep():
        rec = R.open_records(path, write=True)
        try:
            return R.ask(rec, s, who, body.note)
        finally:
            rec.close()
    try:
        return await run_in_threadpool(keep)
    except R.RequestError as e:
        raise HTTPException(status_code=409, detail=str(e)) from None


class Cancel(BaseModel):
    id: int = Field(..., ge=1)


@router.post("/cancel")
async def ml_cancel(body: Cancel, caller: dict = Depends(_admin)):
    who = _me(caller)
    R, _ = _learn()
    await _audit(who, "ml_cancel", f"request {body.id}", {"request": body.id})

    def keep():
        R2, S, config, s, path = _context()
        rec = R2.open_records(path, write=True)
        try:
            return R2.cancel(rec, body.id, who)
        finally:
            rec.close()
    try:
        return await run_in_threadpool(keep)
    except R.RequestError as e:
        raise HTTPException(status_code=409, detail=str(e)) from None


# --- the worker ------------------------------------------------------------------------------

async def _worker(x_ml_worker_key: str | None = Header(None)) -> dict:
    """The worker's key, or refused before anything it sent is read."""
    R, S = _learn()
    from nomad.config import load_config
    s = S.settings(load_config() or {})
    key = S.read_key(s.key_file)
    if not x_ml_worker_key or key is None or not hmac.compare_digest(x_ml_worker_key.encode(), key.encode()):
        raise HTTPException(status_code=401, detail="Not the worker's key.")
    return {"settings": s}


async def _body(request: Request, most: int = 1024 * 1024) -> dict:
    raw = await request.body()
    if len(raw) > most:
        raise HTTPException(status_code=413, detail="Too large.")
    try:
        got = json.loads(raw or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="Not JSON.") from None
    if not isinstance(got, dict):
        raise HTTPException(status_code=400, detail="Not a JSON object.")
    name = got.get("worker")
    if not isinstance(name, str) or not _WORKER.fullmatch(name):
        raise HTTPException(status_code=400, detail="Say which worker (its short name).")
    return got


def _with_records(fn):
    R, S, config, s, path = _context()
    rec = R.open_records(path, write=True)
    try:
        return fn(R, rec, s, config)
    except R.RequestError as e:
        raise HTTPException(status_code=409, detail=str(e)) from None
    finally:
        rec.close()


@worker_router.post("/hello")
async def worker_hello(request: Request, w: dict = Depends(_worker)):
    await _body(request)

    def work():
        R, S, config, s, path = _context()
        rec = R.open_records(path)
        try:
            st = R.status(rec, s)
        finally:
            _close(rec)
        return {"enabled": s.enabled, "engine": s.engine, "queued": int(bool(st["current"] and
                                                                              st["current"]["state"] == "queued"))}
    return await run_in_threadpool(work)


@worker_router.post("/claim")
async def worker_claim(request: Request, w: dict = Depends(_worker)):
    body = await _body(request)
    if not w["settings"].enabled:
        return {"request": None}
    got = await run_in_threadpool(_with_records, lambda R, rec, s, config: R.claim(rec, s, body["worker"]))
    if got is None:
        return {"request": None}
    await _audit(f"ml-worker:{body['worker']}", "ml_claim", f"request {got['id']}",
                 {"request": got["id"], "versions": body.get("versions") if isinstance(body.get("versions"), dict)
                  else None})
    return {"request": {"id": got["id"], "plan": got["plan"]}}


@worker_router.post("/{rid}/data")
async def worker_data(rid: int, request: Request, w: dict = Depends(_worker)):
    body = await _body(request)

    def work(R, rec, s, config):
        from nomad.facts import open_readonly

        from nomad.console.app.services.database import get_combined_db_path
        conn = open_readonly(get_combined_db_path())
        try:
            return R.dataset(rec, conn, rid, body["worker"])
        finally:
            _close(conn)
    data = await run_in_threadpool(_with_records, work)
    raw = json.dumps(data, separators=(",", ":")).encode()
    if "gzip" in (request.headers.get("accept-encoding") or ""):
        return Response(gzip.compress(raw, 6), media_type="application/json",
                        headers={"Content-Encoding": "gzip", "Cache-Control": "no-store"})
    return Response(raw, media_type="application/json", headers={"Cache-Control": "no-store"})


@worker_router.post("/{rid}/progress")
async def worker_progress(rid: int, request: Request, w: dict = Depends(_worker)):
    body = await _body(request)
    await run_in_threadpool(_with_records, lambda R, rec, s, config: R.progress(rec, rid, body["worker"],
                                                                                str(body.get("text") or "")))
    return {"ok": True}


@worker_router.post("/{rid}/result")
async def worker_result(rid: int, request: Request, w: dict = Depends(_worker)):
    body = await _body(request, RESULT_MOST)
    got = await run_in_threadpool(_with_records, lambda R, rec, s, config: R.finish(rec, s, rid, body["worker"], body))
    await _audit(f"ml-worker:{body['worker']}", "ml_result", f"request {rid}", {"request": rid, "state": got["state"]})
    return {"ok": True, "state": got["state"]}


@worker_router.post("/{rid}/fail")
async def worker_fail(rid: int, request: Request, w: dict = Depends(_worker)):
    body = await _body(request)
    got = await run_in_threadpool(_with_records, lambda R, rec, s, config: R.fail(rec, rid, body["worker"],
                                                                                  str(body.get("error") or "")))
    await _audit(f"ml-worker:{body['worker']}", "ml_failed", f"request {rid}", {"request": rid,
                                                                              "error": got.get("error")})
    return {"ok": True}
