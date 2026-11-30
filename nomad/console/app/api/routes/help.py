# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Ask for help (fix 134, nomad 1.54.0): help requests with a number, the
person's own context, and the conversation kept (nomad.help_requests).

The computing center's name is the site's ([support] team in nomad.toml:
"Ask HPC"; default "Research Computing"), as are its addresses and the
numbers' prefix: nothing of one institution here.

    GET  /api/help/config          the center's name, what a request can be about, whether
                                   emails go out; whether the caller answers requests (staff)
    GET  /api/help/context         what could go with a request, each part in full, for the
                                   caller to read first: ?job_id=&site=&submit_time= (one of
                                   the jobs they may see, as its page shows it: the job, its
                                   nodes then, and the end of its output from its cluster's
                                   gate, as them, where Submit a job is open to them),
                                   &storage=1 (their own space), &page= (where they were)
    POST /api/help                 send one: {subject, message, about, job_id?, site?,
                                   submit_time?, page?, include: [parts]}; the parts are
                                   read again here, not taken from the page
    GET  /api/help/mine            the caller's requests
    GET  /api/help/all             everyone's (staff): ?open=1
    GET  /api/help/{number}        one, with its messages: the caller's own, or staff's
                                   (with their notes)
    POST /api/help/{number}/say    {text, side?, state?}: the person's next message (it opens
                                   the request again), or staff's answer (emailed) or note
    POST /api/help/{number}/state  {state}: staff any; the person may close their own

A request names a person and what they work on: kept in lab_check.db (the
nomad account's) with the account requests; each one sent and each answer
in the audit log before it is kept. A View as is read only.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from nomad.console.app.services.access import require_user

router = APIRouter()
log = logging.getLogger("nomad.console.help")

STAFF = ("admin", "operator")
NEED = "Help requests come with nomad 1.54.0. Upgrade nomad in the Console's environment and restart the Console."
NEED_1680 = "This Console needs nomad 1.68.0 or later. Upgrade nomad in the Console's environment and restart the Console."
PARTS = ("job", "nodes", "output", "storage", "page")
_SITE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_PAGE = re.compile(r"/[A-Za-z0-9/_?=&%.,:+@~-]{0,199}")
GATE_TIMEOUT = 45
# A person's messages on their requests, each one emailed to the center: at
# most this many an hour (the requests themselves: [console.help] per_hour).
SAY_PER_HOUR = 20
_said: dict = {}
_said_lock = threading.Lock()


def _may_say(who: str) -> bool:
    now = time.monotonic()
    with _said_lock:
        recent = [t for t in _said.get(who, []) if now - t < 3600]
        if len(recent) >= SAY_PER_HOUR:
            _said[who] = recent
            return False
        _said[who] = [*recent, now]
        return True


def _H():
    try:
        from nomad import help_requests as H
    except ImportError:
        raise HTTPException(status_code=503, detail=NEED) from None
    if not hasattr(H, "tell_staff"):          # staff's side by its own name (fix 153): nomad 1.68.0
        raise HTTPException(status_code=503, detail=NEED_1680)
    return H


def _setup():
    """(H, config, the requests' settings, where they are kept)."""
    from nomad import lab_check as L
    from nomad.config import load_config

    from nomad.console.app.services import condos as condo_svc
    H = _H()
    config = load_config() or {}
    report, problem = None, None
    try:
        report, problem = condo_svc.load_settings()
        if problem:
            report = None
    except Exception as exc:           # noqa: BLE001 -- no report.toml: the lab check's own settings
        problem = str(exc)
    cs = L.settings(config, report, problem)
    return H, config, H.settings(config), L.db_path(cs, condo_svc.config_path())


def _me(caller: dict) -> str:
    return (caller.get("username") or "").strip().lower()


def _staff(caller: dict) -> bool:
    return caller.get("role") in STAFF and not caller.get("view_as_by")


def _writes(caller: dict):
    if caller.get("view_as_by") or caller.get("read_only"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")


def _open(H, path, write: bool):
    try:
        return H.open_records(path, write)
    except Exception as exc:           # noqa: BLE001 -- lab_check.CheckError and the like
        raise HTTPException(status_code=503, detail=str(exc)) from None


def _close(rec):
    try:
        if rec is not None:
            rec.close()
    except Exception:                  # noqa: BLE001, S110 -- closing what was read: nothing to keep
        pass


async def _audit(who: str, action: str, target: str, details: dict):
    from nomad.console.app.models.activity import log_action
    try:
        await log_action(who, action, target, json.dumps(details))
    except Exception as e:             # noqa: BLE001 -- any failure: nothing is kept
        log.error("%s not kept, the audit log could not be written: %s", action, e)
        raise HTTPException(status_code=503, detail="The audit log can't be written just now, so nothing was kept.")


# --- what can go with a request -------------------------------------------------------

def _gb(mb) -> str:
    try:
        return f"{float(mb) / 1024:.1f} GB"
    except (TypeError, ValueError):
        return "?"


def _hours(seconds) -> str:
    try:
        s = int(float(seconds))
    except (TypeError, ValueError):
        return "?"
    return f"{s // 3600}:{(s % 3600) // 60:02d}:{s % 60:02d}"


def _size(n) -> str:
    try:
        n = float(n)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1000
    return "?"


def job_text(got: dict) -> str:
    """The job as its page shows it, in lines."""
    j = got["job"]
    say = [f"Job {j.get('job_id')} on {j.get('site') or '?'}, of {j.get('user_name')}: {j.get('state')}"
           + (f" (partition {j['partition']})" if j.get("partition") else "")]
    if j.get("job_name"):
        say.append(f"Name: {j['job_name']}")
    for key, label in (("submit_time", "Sent"), ("eligible_time", "Could start"), ("start_time", "Started"),
                       ("end_time", "Ended")):
        if j.get(key):
            say.append(f"{label}: {str(j[key]).replace('T', ' ')}")
    asked = []
    if j.get("req_nodes"):
        asked.append(f"{j['req_nodes']} node(s)")
    if j.get("req_cpus"):
        asked.append(f"{j['req_cpus']} CPU cores")
    if j.get("req_mem_mb"):
        asked.append(f"{_gb(j['req_mem_mb'])} memory")
    if j.get("req_gpus"):
        asked.append(f"{j['req_gpus']} GPU(s)")
    if j.get("req_time_seconds"):
        asked.append(f"time limit {_hours(j['req_time_seconds'])}")
    if asked:
        say.append("Asked for: " + ", ".join(asked))
    if j.get("runtime_seconds"):
        say.append(f"Ran for: {_hours(j['runtime_seconds'])}")
    if j.get("node_list"):
        say.append(f"Nodes: {j['node_list']}")
    if j.get("pending_reason") and j.get("active"):
        say.append(f"Slurm's reason it waits: {j['pending_reason']}")
    if j.get("exit_code") not in (None, "") or j.get("exit_signal") not in (None, ""):
        say.append(f"Exit code: {j.get('exit_code')}" + (f", signal {j['exit_signal']}"
                                                          if j.get("exit_signal") not in (None, "", 0) else ""))
    if j.get("failure_reason"):
        say.append(f"Failure: {j['failure_reason']}")
    s = got.get("summary") or {}
    used = []
    if s.get("peak_memory_gb") is not None:
        used.append(f"memory at most {float(s['peak_memory_gb']):.1f} GB"
                    + (" (its largest task)" if (s.get("max_tasks") or 0) > 1 else ""))
    if s.get("avg_cpu_percent") is not None:
        used.append(f"CPU {float(s['avg_cpu_percent']):.0f}% on average")
    if s.get("avg_gpu_util") is not None:
        used.append(f"GPU {float(s['avg_gpu_util']):.0f}% on average")
    if used:
        say.append("Used (nomad's measurements): " + ", ".join(used))
    if got.get("site") and got["site"].get("as_of"):
        # to the minute (fix 135): "10:55", not "10:55:10.443789"
        say.append(f"nomad last read {got['site']['name']} at {str(got['site']['as_of']).replace('T', ' ')[:16]}"
                   + (" (a while ago)" if got["site"].get("stale") else ""))
    return "\n".join(say)


def nodes_text(got: dict) -> str | None:
    rows = got.get("nodes") or []
    if not rows:
        return None
    lines = []
    for n in rows:
        bits = [str(n.get("state") or "?")]
        if n.get("cpus_total"):
            bits.append(f"{n.get('cpus_alloc') or 0}/{n['cpus_total']} cores given out")
        if n.get("cpu_load") is not None:
            bits.append(f"load {float(n['cpu_load']):.1f}")
        if n.get("memory_total_mb"):
            bits.append(f"{_gb(n.get('memory_alloc_mb') or 0)} of {_gb(n['memory_total_mb'])} memory given out")
        lines.append(f"{n.get('node')}: " + ", ".join(bits))
    more = (got.get("node_count") or 0) - len(rows)
    if more > 0:
        lines.append(f"(and {more} more)")
    return "\n".join(lines)


def output_text(answer: dict) -> str | None:
    parts = []
    for o in (answer.get("output") or [])[:2]:
        if not isinstance(o, dict):
            continue
        if o.get("error"):
            parts.append(f"{o.get('path')}: can't be read ({o['error']})")
        else:
            parts.append(f"The end of {o.get('path')} ({_size(o.get('size'))}"
                         + (", its last lines" if o.get("cut") else "") + "):\n" + str(o.get("tail") or "(empty)"))
    return "\n\n".join(parts) or None


def storage_text(me: dict | None) -> str | None:
    if not me:
        return None
    lines = []
    for p in me.get("paths") or []:
        if p.get("copy_of"):
            continue
        quota = p.get("hard_bytes") or p.get("soft_bytes")
        lines.append(f"{p.get('server')}:{p.get('path')}: {_size(p.get('used_bytes'))} used"
                     + (f" of {_size(quota)}" if quota else "")
                     + (f" (scanned {str(p['as_of'])[:10]})" if p.get("as_of") else ""))
    return "\n".join(lines) or None


async def _job(caller: dict, job_id: str, site: str | None, submit_time: str | None) -> dict:
    from nomad.console.app.api.routes import job as job_route
    return await job_route.job(job_id=job_id, site=site, submit_time=submit_time, caller=caller)


def _gate_output(caller: dict, site: str, job_id: str) -> tuple[str | None, str | None]:
    """(the end of its output, why not): from its cluster's gate, as them."""
    from nomad.console.app.api.routes.submit import _may_act, _remote, _sites
    remote = _remote()
    if remote is None:
        return None, "the Console's nomad can't ask the clusters"
    why = _may_act(caller)
    if why:
        return None, "asking a cluster as you isn't open from here"
    try:
        sites, hub = _sites(remote)
        where = remote.site_named(sites, site)
        if where is None or remote.mode(where) != "gate":
            return None, f"{site} isn't asked from here"
        answer = remote.call(where, "job", caller["username"], hub=hub, timeout=GATE_TIMEOUT, job=job_id)
    except Exception as exc:           # noqa: BLE001 -- the request goes without it
        return None, f"{site} didn't answer ({type(exc).__name__})"
    if not isinstance(answer, dict) or not answer.get("ok"):
        return None, f"{site} said: {str((answer or {}).get('error') or 'no answer')[:200]}"
    return output_text(answer), None


async def sections(caller: dict, job_id: str | None, site: str | None, submit_time: str | None,
                   storage: bool, page: str | None, want: set | None = None) -> list[dict]:
    """What could go with a request ({key, title, text} or {key, title, why}),
    read now, for this caller only."""
    out = []
    if job_id:
        got = await _job(caller, job_id, site, submit_time)      # a job they may not see: 404, as on its page
        j = got["job"]
        if want is None or "job" in want:
            out.append({"key": "job", "title": "The job, as nomad read it", "text": job_text(got)})
        if want is None or "nodes" in want:
            t = nodes_text(got)
            if t:
                out.append({"key": "nodes", "title": "Its nodes when nomad last read them", "text": t})
        if (want is None or "output" in want) and j.get("site") and j.get("mine"):
            text, why = await run_in_threadpool(_gate_output, caller, j["site"], str(j["job_id"]).split("@")[0])
            out.append({"key": "output", "title": "The end of its output", "text": text}
                       if text else {"key": "output", "title": "The end of its output", "why": why or "none"})
    if storage and (want is None or "storage" in want):
        from nomad.console.app.api.routes import storage_use
        try:
            mine = await storage_use.storage_me(days=30, caller=caller)
            t = storage_text(mine.get("me"))
        except Exception:              # noqa: BLE001 -- the request goes without it
            t = None
        out.append({"key": "storage", "title": "Your storage", "text": t} if t
                   else {"key": "storage", "title": "Your storage", "why": "nomad has no figures of yours"})
    if page and (want is None or "page" in want):
        out.append({"key": "page", "title": "The page you were on", "text": page})
    return out


def _check_args(job_id, site, submit_time, page):
    if job_id is not None:
        from nomad.console.app.api.routes.job import _JOB_ID
        if not _JOB_ID.match(job_id.strip()):
            raise HTTPException(status_code=422, detail="Not a job number.")
    if site is not None and not _SITE.fullmatch(site):
        raise HTTPException(status_code=422, detail="Not a site's name.")
    if submit_time is not None and not re.fullmatch(r"[0-9T:\- ]{10,32}", submit_time):
        raise HTTPException(status_code=422, detail="Not a time.")
    if page is not None and not _PAGE.fullmatch(page):
        raise HTTPException(status_code=422, detail="Not one of the Console's pages.")


# --- routes ------------------------------------------------------------------------------

@router.get("/config")
async def help_config(caller: dict = Depends(require_user)):
    try:
        H, _config, s, _ = await run_in_threadpool(_setup)
    except HTTPException as exc:
        return {"available": False, "why": exc.detail, "team": "Research Computing"}
    return {"available": True, "team": s.team, "about": H.ABOUT, "emails": bool(s.notify),
            "you_get_copies": bool(s.mail_domain or s.review_to), "per_hour": s.per_hour,
            "answers": _staff(caller), "problems": list(s.problems) if _staff(caller) else []}


@router.get("/context")
async def help_context(job_id: str | None = Query(None, max_length=64), site: str | None = Query(None, max_length=64),
                       submit_time: str | None = Query(None, max_length=32), storage: bool = False,
                       page: str | None = Query(None, max_length=200), caller: dict = Depends(require_user)):
    _check_args(job_id, site, submit_time, page)
    return {"parts": await sections(caller, job_id.strip() if job_id else None, site, submit_time, storage, page)}


class Ask(BaseModel):
    subject: str = Field(..., min_length=1, max_length=200)
    message: str = Field(..., min_length=1, max_length=20_000)
    about: str | None = Field(None, max_length=20)
    job_id: str | None = Field(None, max_length=64)
    site: str | None = Field(None, max_length=64)
    submit_time: str | None = Field(None, max_length=32)
    page: str | None = Field(None, max_length=200)
    include: list[str] = Field(default_factory=list, max_length=len(PARTS))


def _context_of(parts: list[dict]) -> str | None:
    blocks = [f"{p['title']}:\n{p['text']}" for p in parts if p.get("text")]
    return "\n\n".join(blocks) or None


@router.post("")
async def help_ask(body: Ask, caller: dict = Depends(require_user)):
    _writes(caller)
    _check_args(body.job_id, body.site, body.submit_time, body.page)
    want = {p for p in body.include if p in PARTS}
    H, config, s, path = await run_in_threadpool(_setup)
    if body.about is not None and body.about not in H.ABOUT:
        raise HTTPException(status_code=422, detail="Not something a request is about.")
    parts = await sections(caller, body.job_id.strip() if body.job_id else None, body.site, body.submit_time,
                           "storage" in want, body.page, want) if want else []
    me = _me(caller)
    await _audit(me, "help_request", body.subject[:120], {"about": body.about, "site": body.site,
                                                           "job": body.job_id, "parts": sorted(want)})

    def keep():
        rec = _open(H, path, True)
        try:
            req = H.ask(rec, me, body.subject, body.message, about=body.about, site=body.site,
                        job=(body.job_id.strip() if body.job_id else None), page=body.page,
                        context=_context_of(parts), s=s)
            at = req["messages"][0]["at"]
            team = H.tell_staff(config, s, req, body.message, first=True)
            you = H.tell_person(config, s, req, body.message, first=True)
            H.mark_emailed(rec, req["number"], at, f"to {s.team}: {team}; to you: {you}")
            return req, team, you
        except H.HelpError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        finally:
            _close(rec)
    req, team, you = await run_in_threadpool(keep)
    if team != "sent":
        log.warning("help request %s kept; the email to %s: %s", req["ref"], s.team, team)
    return {"ref": req["ref"], "number": req["number"], "email_team": team, "email_you": you,
            "team": s.team}


def _visible(req: dict | None, caller: dict) -> dict:
    if req is None or not (_staff(caller) or req["asked_by"] == _me(caller)):
        raise HTTPException(status_code=404, detail="No such request.")
    return req


@router.get("/mine")
async def help_mine(caller: dict = Depends(require_user)):
    H, _config, s, path = await run_in_threadpool(_setup)

    def read():
        rec = _open(H, path, False)
        try:
            return H.requests(rec, by=_me(caller), s=s) if rec is not None else []
        finally:
            _close(rec)
    return {"requests": await run_in_threadpool(read), "team": s.team}


@router.get("/all")
async def help_all(open_only: bool = Query(False, alias="open"), days: int = Query(365, ge=1, le=3650),
                   caller: dict = Depends(require_user)):
    if caller.get("role") not in STAFF:
        raise HTTPException(status_code=403, detail="For staff.")
    H, _config, s, path = await run_in_threadpool(_setup)

    def read():
        rec = _open(H, path, False)
        try:
            return H.requests(rec, open_only=open_only, days=days, s=s) if rec is not None else []
        finally:
            _close(rec)
    return {"requests": await run_in_threadpool(read), "team": s.team}


@router.get("/{number}")
async def help_one(number: int, caller: dict = Depends(require_user)):
    H, _config, s, path = await run_in_threadpool(_setup)

    def read():
        rec = _open(H, path, False)
        try:
            return H.request_of(rec, number, s, notes=_staff(caller)) if rec is not None else None
        finally:
            _close(rec)
    return {"request": _visible(await run_in_threadpool(read), caller), "team": s.team}


class Say(BaseModel):
    text: str = Field(..., min_length=1, max_length=20_000)
    side: str | None = Field(None, max_length=10)
    state: str | None = Field(None, max_length=10)


@router.post("/{number}/say")
async def help_say(number: int, body: Say, caller: dict = Depends(require_user)):
    _writes(caller)
    H, config, s, path = await run_in_threadpool(_setup)
    me = _me(caller)

    def first():
        rec = _open(H, path, False)
        try:
            return H.request_of(rec, number, s) if rec is not None else None
        finally:
            _close(rec)
    req = _visible(await run_in_threadpool(first), caller)
    if req["asked_by"] == me:
        side = "person"
    elif body.side in ("staff", "note"):
        side = body.side
    else:
        raise HTTPException(status_code=400, detail="Staff answer (side staff) or note (side note).")
    if side == "person" and body.state not in (None, "open"):
        raise HTTPException(status_code=400, detail="Your message opens the request again.")
    if side == "person" and not _may_say(me):
        raise HTTPException(status_code=429, detail=f"{SAY_PER_HOUR} messages in the last hour: please wait a "
                                                    "little before the next.")
    await _audit(me, "help_say", req["ref"], {"side": side, "state": body.state})

    def keep():
        rec = _open(H, path, True)
        try:
            got = H.say(rec, number, me, side, body.text, state=body.state, s=s)
        except H.HelpError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        try:
            at = got["messages"][-1]["at"]
            email = "not sent: a note is for staff only"
            if side == "person":
                email = H.tell_staff(config, s, got, body.text, first=False)
            elif side == "staff":
                email = H.tell_person(config, s, got, body.text, first=False)
            H.mark_emailed(rec, number, at, email)
            return H.request_of(rec, number, s, notes=_staff(caller)), email
        finally:
            _close(rec)
    got, email = await run_in_threadpool(keep)
    return {"request": got, "email": email, "team": s.team}


class State(BaseModel):
    state: str = Field(..., max_length=10)


@router.post("/{number}/state")
async def help_state(number: int, body: State, caller: dict = Depends(require_user)):
    _writes(caller)
    H, _config, s, path = await run_in_threadpool(_setup)
    if body.state not in H.STATES:
        raise HTTPException(status_code=422, detail="Not a state.")
    me = _me(caller)

    def read():
        rec = _open(H, path, False)
        try:
            return H.request_of(rec, number, s) if rec is not None else None
        finally:
            _close(rec)
    req = _visible(await run_in_threadpool(read), caller)
    if not _staff(caller) and body.state != "closed":
        raise HTTPException(status_code=403, detail="You may close your own request; to open it again, write on it.")
    await _audit(me, "help_state", req["ref"], {"state": body.state})

    def keep():
        rec = _open(H, path, True)
        try:
            H.set_state(rec, number, me, body.state, s=s)
            return H.request_of(rec, number, s, notes=_staff(caller))
        finally:
            _close(rec)
    return {"request": await run_in_threadpool(keep), "team": s.team}
