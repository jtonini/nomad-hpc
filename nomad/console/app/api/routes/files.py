# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""My files (fix 135, nomad 1.55.0): a person's files on a cluster, from the
browser -- put there (dropped on the page, or chosen) and taken back, as
themselves, through the cluster's nomad-gate (nomad.submit.files).

    GET  /api/files/config          whether it is open to the caller, the clusters it can reach
                                    (a gate with editing on, both sides), the largest file, a piece
    GET  /api/files/start?site=     where it opens for them there: their home, the site's folders
    GET  /api/files/ls?site=&dir=   what a folder holds (the gate's ls, as them), and the rsync and
                                    scp commands for that folder
    POST /api/files/mkdir           {site, dir}: a new folder of theirs
    GET  /api/files/put-status      ?site=&path=&upload=: how much of a file being sent is there
    POST /api/files/put             ?site=&path=&upload=&offset=&total=[&sha256=][&replace=1]: one
                                    piece, as the request's body (at most [console.files] piece_mb)
    POST /api/files/put-cancel      {site, path, upload}: what was sent of it, removed
    POST /api/files/download        {site, path}: a link to take that file back, good once, for
                                    a minute (a download can't carry the page's sign-in)
    GET  /api/files/download/{id}   the file, streamed piece by piece from the cluster as them
    POST /api/files/copy            {from_site, from_path, kind, to_site, to_dir, if_there}: a file or a
                                    folder of theirs copied to a folder of theirs on another machine, by
                                    the hub (fix 139, nomad 1.58.0: nomad.submit.copies)
    GET  /api/files/copies          their copies: how far each is, what wasn't copied and why
    POST /api/files/copies/{id}/cancel   one of theirs stopped
    POST /api/files/copies/{id}/again    one of theirs that stopped, started again from where it stopped

Machines (fix 139): besides the hub's clusters with a gate, the machines of
[[console.files.machines]] (lab workstations with the gate alone), each
offered only to staff and to the members of its lab as nomad's
workstation collector knows it (or of its ``groups``), checked again on
every request.

Copies run on the hub (a thread of the Console's, two at once, one a
person), go on with the browser closed, and after a restart go on from the
file they were at (~/.nomad-console/copies.db). Asking one asks them to say
it is them, as sending a file does; each asked, stopped and ended is in the
audit log.

Who: as Submit a job (a campus sign-in, never a Console account nor a View
as; [console.files] open, by default whoever may Submit). With open =
"labs" (fix 142, nomad 1.60.0), staff and the people of [console.files]
labs nomad.submit.files.lab_people lets in (members now and those their PI
said are in the lab, less those said to have left; with active_days, only
those seen at work lately), asked again every ten minutes; staff are told
how many. Someone it isn't
open to is told so: in the answer of a read (as Submit's clusters say it),
a 403 for anything that would write or take a file. Sending a file is
writing as them on the cluster: it asks them to say it is them (their
password again, as saving a script does) when they start one, at most every
15 minutes; the pieces of a file they started go on without asking. Every
file sent (its first piece, and how it ended), every folder made and every
file taken is in the audit log before it is asked. Nothing is kept here: a
piece passes through to the cluster, or from it to the browser.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
import threading
import time
import urllib.parse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from nomad.console.app.services.access import require_user

router = APIRouter()
log = logging.getLogger("nomad.console.files")

NEED = "My files comes with nomad 1.55.0. Upgrade nomad in the Console's environment and restart the Console."
SIGNED_IN = ("directory", "sso")
_SITE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_UPID = re.compile(r"[0-9a-f]{16,32}")
_SHA = re.compile(r"[0-9a-f]{64}")
_bearer = HTTPBearer(auto_error=False)

LS_TIMEOUT = 60
PIECE_TIMEOUT = 600           # the last piece: the whole file read back and checked there
GET_TIMEOUT = 120
STARTED_FOR = 24 * 3600       # a file they started goes on without asking again, this long
IN_ALL = 6                    # pieces going through the Console at once, everyone's
TAKING_PER_PERSON = 2         # files being taken back at once, a person's
TAKING_IN_ALL = 6
TICKET_FOR = 60

_lock = threading.Lock()
_moving: set = set()          # people with a piece going now (one at a time each)
_started: dict = {}           # (user, site, path, upload) -> when they started it
_taking: dict = {}            # user -> when each file of theirs being taken now started
TAKING_FOR = 6 * 3600         # one still counted after this was lost (a browser gone mid-way)
_tickets: dict = {}           # id -> {"user", "site", "path", "size", "version", "name", "until"}
_home_cache: dict = {}        # (user, site) -> (when, home)


def _F():
    try:
        from nomad.submit import files as F
        return F
    except ImportError:
        raise HTTPException(status_code=503, detail=NEED) from None


def _remote():
    from nomad.submit import remote
    return remote


def _config() -> dict:
    try:
        from nomad.config import load_config
        return load_config() or {}
    except Exception as exc:                    # noqa: BLE001 -- an unreadable nomad.toml: the defaults
        log.warning("[console.files] not read from nomad.toml: %s", type(exc).__name__)
        return {}


def _settings():
    F = _F()
    return F, F.settings(_config())


LAB_OPEN_SECONDS = 600                 # open = "labs": who it lets in, asked again this often
_lab_open_cache: dict = {"key": None, "at": 0.0, "open": None, "labs": {}, "since": None, "busy": False}
_lab_open_lock = threading.Lock()


def _lab_people_now(F, s) -> dict:
    """F.lab_people (nomad 1.60.0) from the Console's combined database and
    the lab check's answers (none kept: none said)."""
    import os
    from nomad import lab_check as L
    from nomad.facts import open_readonly

    from nomad.console.app.services import condos as condo_svc
    from nomad.console.app.services.database import get_combined_db_path
    db = rec = None
    try:
        path = get_combined_db_path()
        if os.path.exists(str(path)):
            db = open_readonly(path)
        try:
            rec = L.open_records(L.db_path(L.settings(_config()), condo_svc.config_path()))
        except Exception:                       # noqa: BLE001 -- no answers kept: none said
            rec = None
        return F.lab_people(db, s, rec)
    finally:
        for c in (db, rec):
            try:
                if c is not None:
                    c.close()
            except Exception:                   # noqa: BLE001
                pass


def _refresh_lab_open(F, s, key) -> None:
    try:
        got = _lab_people_now(F, s)
        with _lab_open_lock:
            _lab_open_cache.update(key=key, at=time.monotonic(), open=set(got["open"]), since=got.get("since"),
                                   labs={lab: len(x.get("open", ())) for lab, x in got["labs"].items()})
    except Exception:                           # noqa: BLE001 -- not known: nobody but staff, asked again soon
        log.exception("My files: who the labs' people are wasn't worked out")
        with _lab_open_lock:
            if _lab_open_cache["key"] != key or _lab_open_cache["open"] is None:
                _lab_open_cache.update(key=key, open=set(), labs={}, since=None,
                                       at=time.monotonic() - LAB_OPEN_SECONDS + 60)
    finally:
        with _lab_open_lock:
            _lab_open_cache["busy"] = False


def _lab_open(F, s) -> dict:
    """{"open": the people of [console.files] labs it lets in, "labs": how
    many of each, "since": seen at work since}: asked again every
    LAB_OPEN_SECONDS; meanwhile the answer before is used while the next is
    worked out in the background (the first one is waited for)."""
    key = (tuple(s.labs), s.active_days)
    with _lab_open_lock:
        c = _lab_open_cache
        known = c["key"] == key and c["open"] is not None
        if known and time.monotonic() - c["at"] < LAB_OPEN_SECONDS:
            return dict(c)
        if known:
            if not c["busy"]:
                c["busy"] = True
                threading.Thread(target=_refresh_lab_open, args=(F, s, key), daemon=True).start()
            return dict(c)
    _refresh_lab_open(F, s, key)
    with _lab_open_lock:
        return dict(_lab_open_cache)


def _open_note(F, s) -> str | None:
    """For staff, with open = "labs": whom My files is open to, in numbers."""
    if getattr(s, "open", None) != "labs":
        return None
    if not s.labs:
        return 'My files is open to staff only for now: [console.files] open = "labs" lists no labs.'
    got = _lab_open(F, s)
    each = ", ".join(f"{n} of {lab}" for lab, n in (got.get("labs") or {}).items())
    seen = f", those seen at work since {got['since']}" if got.get("since") else ""
    return (f"Open to staff and {len(got.get('open') or ())} people of {', '.join(s.labs)}{seen}"
            + (f" ({each})" if len(s.labs) > 1 and each else "") + ". Others don't see My files yet; "
            "nomad files status on the hub says more.")


def _why_not(caller: dict, F, s) -> str | None:
    """Why this caller may not move files on a cluster as themselves, else None."""
    if caller.get("view_as_by") or caller.get("read_only"):
        return "Viewing as someone is read only, and it isn't them asking: go back to your own view."
    from nomad.console.app.api.routes.submit import submit_open
    if getattr(s, "open", None) == "labs":
        staff = caller.get("role") in ("admin", "operator")
        mine = (not staff and bool(s.labs)
                and (caller.get("username") or "").strip().lower() in (_lab_open(F, s).get("open") or ()))
        opened = F.opens_to(s, caller.get("role"), submit_open(), mine)
    else:
        opened = F.opens_to(s, caller.get("role"), submit_open())
    if not opened:
        return ("My files isn't open to everyone yet: use scp or rsync from your computer, or ask the computing "
                "center.") if s.open != "off" else "My files is turned off on this Console."
    if caller.get("via") not in SIGNED_IN:
        return ("Moving files from here needs a session signed in with the campus sign-in (its name is your "
                "name on the clusters): sign out and sign in again with it. A Console account can't.")
    from nomad.console.app.api.routes.auth import _load_users
    record = _load_users().get(caller.get("username") or "")
    if not record or record.get("password_hash") or record.get("source") not in (None, *SIGNED_IN):
        return "This is a Console account, not a campus one: it can't move files on the clusters."
    return None


def _may(caller: dict):
    F, s = _settings()
    why = _why_not(caller, F, s)
    if why:
        raise HTTPException(status_code=403, detail=why)
    return F, s


class _Said(Exception):
    """A read that isn't for this caller: said in the answer (as Submit's clusters do), not refused."""


def _may_read(caller: dict):
    F, s = _settings()
    why = _why_not(caller, F, s)
    if why:
        raise _Said(why)
    return F, s


def _said_instead(fn):
    import functools

    @functools.wraps(fn)
    async def wrapper(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except _Said as e:
            return {"ok": False, "may": False, "error": str(e)}
    return wrapper


def _groups_and_labs(F, s, user: str) -> tuple:
    """(the groups ``user`` is in, {workstation: its lab}) from the hub's
    combined database: who may use a lab's machines (fix 139)."""
    import sqlite3
    from nomad.console.app.services.database import get_combined_db_path
    try:
        db = sqlite3.connect(f"file:{get_combined_db_path()}?mode=ro", uri=True, timeout=10)
    except Exception:                           # noqa: BLE001 -- no database: no lab of anyone's known
        return set(), {}
    try:
        try:
            groups = {r[0] for r in db.execute(
                "SELECT DISTINCT group_name FROM group_membership WHERE username = ?", (user,))}
        except sqlite3.Error:
            groups = set()
        return groups, F.machine_labs(db, s.machines)
    finally:
        db.close()


def _machines(caller: dict | None) -> list:
    """The machines with the gate alone ([[console.files.machines]]) open to
    this caller; every one for the hub's own work (caller None)."""
    try:
        F, s = _settings()
    except HTTPException:
        return []
    machines = list(getattr(s, "machines", ()) or ())
    if not machines or caller is None:
        return machines
    staff = caller.get("role") in ("admin", "operator") and not caller.get("view_as_by")
    groups, labs = _groups_and_labs(F, s, caller.get("username") or "")
    # each with its lab (fix 140: the page groups them by it): nomad's, or the groups it is set for
    return [{**m, "lab": labs.get(m["workstation"]) if m.get("groups") is None
             else ", ".join(g for g in m["groups"] if g != "*") or None}
            for m in F.machines_open_to(s, groups, staff, labs)]


def _not_offered(remote) -> list:
    """The hub's clusters My files doesn't offer, and why (fix 140, for staff)."""
    sites, _hub = remote.hub_sites()
    editing = getattr(remote, "editing", lambda site: False)
    out = []
    for x in sites:
        if remote.mode(x) != "gate":
            out.append({"name": x["name"], "why": "no gate there"})
        elif not editing(x):
            out.append({"name": x["name"], "why": "its gate doesn't allow moving files: gate_site.sh --edit, "
                                                  "and edit = true in its [[hub.sites]]"})
    return out


def _sites(remote, caller: dict | None = None) -> tuple:
    sites, hub = remote.hub_sites()
    editing = getattr(remote, "editing", lambda site: False)
    out = [x for x in sites if remote.mode(x) == "gate" and editing(x)]
    names = {x["name"] for x in out}
    return out + [m for m in _machines(caller) if m["name"] not in names], hub


async def _site(name: str, caller: dict | None = None):
    if not _SITE.fullmatch(name or ""):
        raise HTTPException(status_code=422, detail="Not a cluster's name.")
    remote = _remote()
    try:
        sites, hub = await asyncio.to_thread(_sites, remote, caller)
    except Exception as exc:                    # noqa: BLE001 -- an unreadable nomad.toml
        raise HTTPException(status_code=503, detail=f"The hub's cluster list couldn't be read "
                                                    f"({type(exc).__name__}).") from None
    site = remote.site_named(sites, name)
    if site is None:
        raise HTTPException(status_code=404, detail=f"Files can't be moved from here on {name}: it needs the "
                                                    "cluster's gate with editing on (edit = true, nomad gate "
                                                    "install-key --edit), or it isn't one of the machines "
                                                    "open to you.")
    return remote, site, hub


def _older(doc: dict, op: str) -> dict:
    if not doc.get("ok") and f"not something the gate does: {op}" in str(doc.get("error") or ""):
        return {**doc, "error": "the cluster's nomad is older than 1.55.0, which this needs"}
    return doc


async def _ask(remote, site, hub, user, op, timeout, data=None, **options) -> dict:
    def go():
        try:
            if data is not None:
                return remote.call(site, op, user, hub, timeout=timeout, data=data, **options)
            return remote.call(site, op, user, hub, timeout=timeout, **options)
        except Exception as exc:                # noqa: BLE001 -- never leave the page without an answer
            return {"ok": False, "error": f"the request could not be made ({type(exc).__name__})", "where": "hub"}
    doc = await asyncio.to_thread(go)
    return _older(doc if isinstance(doc, dict) else {"ok": False, "error": "an answer the Console can't read"}, op)


async def _audit(user: str, action: str, target: str, details: dict, must: bool = True) -> None:
    from nomad.console.app.models.activity import log_action
    try:
        await log_action(user=user, action=action, target=target, details=json.dumps(details))
    except Exception as exc:                    # noqa: BLE001
        log.error("%s: the audit log could not be written: %s", action, exc)
        if must:
            raise HTTPException(status_code=503, detail="The audit log could not be written: nothing was sent.")


async def _home(remote, site, hub, user) -> str:
    key = (user, site["name"])
    got = _home_cache.get(key)
    if got and time.time() - got[0] < 600:
        return got[1]
    doc = await _ask(remote, site, hub, user, "version", LS_TIMEOUT)
    home = doc.get("home") if doc.get("ok") else None
    if not isinstance(home, str) or not home.startswith("/"):
        raise HTTPException(status_code=502, detail=f"{site['name']} didn't say where your home is: "
                                                    f"{str(doc.get('error') or 'nothing said')[:300]}")
    _home_cache[key] = (time.time(), home)
    return home


async def _path(F, s, remote, site, hub, user, path, folder=False) -> str:
    home = await _home(remote, site, hub, user) if s.only_in_folders else "/"
    try:
        return F.check_path(s, site["name"], user, home, path, folder=folder)
    except F.FilesError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None


@router.get("/config")
async def config(caller: dict = Depends(require_user)):
    try:
        F, s = _settings()
    except HTTPException as exc:
        return {"available": False, "why": exc.detail, "clusters": []}
    # in a thread: with open = "labs", the first ask works out who the labs' people are (fix 142)
    why = await asyncio.to_thread(_why_not, caller, F, s)
    try:
        sites, _hub = await asyncio.to_thread(_sites, _remote(), caller)
    except Exception as exc:                    # noqa: BLE001
        return {"available": False, "why": f"The hub's cluster list couldn't be read ({type(exc).__name__}).",
                "clusters": []}
    copying = bool(getattr(s, "copy", False)) and _has_copies()
    staff = caller.get("role") in ("admin", "operator") and not caller.get("view_as_by")
    not_offered, open_note = [], None
    if staff:
        try:
            not_offered = await asyncio.to_thread(_not_offered, _remote())
        except Exception:                       # noqa: BLE001 -- a note for staff, never the page
            log.exception("My files: the clusters not offered weren't read")
        try:
            open_note = await asyncio.to_thread(_open_note, F, s)
        except Exception:                       # noqa: BLE001 -- a note for staff, never the page
            log.exception("My files: whom it is open to wasn't said")
    return {"available": True, "may": why is None, "why": why, "me": caller.get("username"),
            "staff": staff, "not_offered": not_offered, "open_note": open_note,
            "max_mb": s.max_mb, "max_bytes": s.max_bytes, "piece": s.piece,
            "copy": copying, "copy_max_bytes": getattr(s, "copy_max_bytes", 0),
            "copy_files_max": getattr(s, "copy_files_max", 0),
            "clusters": [{"name": x["name"], "login": F.login_of(s, x),
                          **({"machine": True, "lab": x.get("lab")} if x.get("machine") else {})} for x in sites]}


@router.get("/start")
@_said_instead
async def start(site: str = Query(..., max_length=64), caller: dict = Depends(require_user)):
    F, s = _may_read(caller)
    remote, entry, hub = await _site(site, caller)
    user = caller["username"]
    home = await _home(remote, entry, hub, user)
    return {"ok": True, "site": site, "home": home, "folders": F.folders_for(s, site, user, home),
            "only_in_folders": s.only_in_folders}


@router.get("/ls")
@_said_instead
async def ls(site: str = Query(..., max_length=64), dir: str = Query(..., max_length=4096),
             caller: dict = Depends(require_user)):
    F, s = _may_read(caller)
    remote, entry, hub = await _site(site, caller)
    user = caller["username"]
    folder = await _path(F, s, remote, entry, hub, user, dir, folder=True)
    doc = await _ask(remote, entry, hub, user, "ls", LS_TIMEOUT, dir=folder)
    if doc.get("ok"):
        doc["commands"] = F.commands(s, entry, user, folder)
    return doc


class Folder(BaseModel):
    site: str = Field(..., max_length=64)
    dir: str = Field(..., max_length=4096)


@router.post("/mkdir")
async def mkdir(req: Folder, caller: dict = Depends(require_user)):
    F, s = _may(caller)
    remote, entry, hub = await _site(req.site, caller)
    user = caller["username"]
    folder = await _path(F, s, remote, entry, hub, user, req.dir)
    await _audit(user, "files_mkdir", req.site, {"dir": folder})
    return await _ask(remote, entry, hub, user, "mkdir", LS_TIMEOUT, dir=folder)


def _confirmed(request: Request, credentials, user: str):
    """428 with how to say it is them, unless they did lately (as saving a script asks)."""
    from nomad.console.app.api.routes.auth import _load_users, _verify_token, confirm_how, recently_confirmed
    payload = _verify_token(credentials.credentials) if credentials else None
    how = confirm_how(request, _load_users().get(payload.get("sub") if payload else ""))
    if how == "none":
        raise HTTPException(status_code=403, detail="Sending files asks for your password again, and this Console "
                                                    "can't ask you for it (campus sign-in; CONFIRM_BY_SIGNIN).")
    if not payload or not recently_confirmed(payload):
        raise HTTPException(status_code=428, detail={
            "confirm": how,
            "message": ("Confirm it's you with your password to put files on the cluster."
                        if how == "password" else "Sign in again to put files on the cluster.")})


def _forget_old() -> None:
    now = time.time()
    for k in [k for k, t in _started.items() if now - t > STARTED_FOR]:
        del _started[k]
    for k in [k for k, v in _tickets.items() if v["until"] < now]:
        del _tickets[k]


async def _body(request: Request, most: int) -> bytes:
    said = request.headers.get("content-length")
    if said is not None and (not said.isdigit() or int(said) > most):
        raise HTTPException(status_code=413, detail=f"A piece is at most {most // (1024 * 1024)} MB.")
    parts, n = [], 0
    async for chunk in request.stream():
        n += len(chunk)
        if n > most:
            raise HTTPException(status_code=413, detail=f"A piece is at most {most // (1024 * 1024)} MB.")
        parts.append(chunk)
    return b"".join(parts)


@router.get("/put-status")
@_said_instead
async def put_status(site: str = Query(..., max_length=64), path: str = Query(..., max_length=4096),
                     upload: str = Query(..., max_length=32), caller: dict = Depends(require_user)):
    F, s = _may_read(caller)
    if not _UPID.fullmatch(upload):
        raise HTTPException(status_code=422, detail="Not an upload's id.")
    remote, entry, hub = await _site(site, caller)
    user = caller["username"]
    path = await _path(F, s, remote, entry, hub, user, path)
    return await _ask(remote, entry, hub, user, "put-status", LS_TIMEOUT, path=path, upload=upload)


@router.post("/put")
async def put(request: Request, site: str = Query(..., max_length=64), path: str = Query(..., max_length=4096),
              upload: str = Query(..., max_length=32), offset: int = Query(..., ge=0),
              total: int = Query(..., ge=0), sha256: str | None = Query(default=None, max_length=64),
              replace: bool = False, caller: dict = Depends(require_user),
              credentials: HTTPAuthorizationCredentials = Depends(_bearer)):
    F, s = _may(caller)
    if not _UPID.fullmatch(upload) or (sha256 is not None and not _SHA.fullmatch(sha256)):
        raise HTTPException(status_code=422, detail="Not an upload's id, or not a sha256.")
    if total > s.max_bytes:
        raise HTTPException(status_code=413, detail=f"Files of up to {s.max_mb} MB go from the browser; for "
                                                    "bigger ones, use the rsync command shown.")
    if offset > total:
        raise HTTPException(status_code=422, detail="The piece starts past the file's end.")
    remote, entry, hub = await _site(site, caller)
    user = caller["username"]
    path = await _path(F, s, remote, entry, hub, user, path)
    key = (user, site, path, upload)
    with _lock:
        _forget_old()
        going_on = key in _started and offset > 0
    if not going_on:
        _confirmed(request, credentials, user)
    piece = await _body(request, s.piece)
    with _lock:
        if user in _moving:
            raise HTTPException(status_code=429, detail="A piece of yours is going already: one at a time.")
        if len(_moving) >= IN_ALL:
            raise HTTPException(status_code=503, detail={"busy": True, "message": "The Console is moving others' "
                                                         "files just now: the piece goes again in a moment."})
        _moving.add(user)
    try:
        if offset == 0:
            await _audit(user, "files_put", site, {"path": path, "size": total, "replace": replace})
            with _lock:
                _started[key] = time.time()
        options = {"path": path, "upload": upload, "offset": offset, "total": total, "replace": replace}
        if offset + len(piece) == total:
            if sha256 is None:
                raise HTTPException(status_code=422, detail="The last piece needs the whole file's sha256.")
            options["sha256"] = sha256
        doc = await _ask(remote, entry, hub, user, "put", PIECE_TIMEOUT, data=piece, **options)
    finally:
        with _lock:
            _moving.discard(user)
    if doc.get("done") or (offset + len(piece) == total and not doc.get("ok") and not doc.get("busy")):
        await _audit(user, "files_put_end", site, {"path": path, "ok": bool(doc.get("ok")), "size": total,
                                                   "sha256": doc.get("sha256"), "replaced": doc.get("replaced"),
                                                   "error": str(doc.get("error") or "")[:300]}, must=False)
        if doc.get("done"):
            with _lock:
                _started.pop(key, None)
    return doc


class Upload(BaseModel):
    site: str = Field(..., max_length=64)
    path: str = Field(..., max_length=4096)
    upload: str = Field(..., max_length=32)


@router.post("/put-cancel")
async def put_cancel(req: Upload, caller: dict = Depends(require_user)):
    F, s = _may(caller)
    if not _UPID.fullmatch(req.upload):
        raise HTTPException(status_code=422, detail="Not an upload's id.")
    remote, entry, hub = await _site(req.site, caller)
    user = caller["username"]
    path = await _path(F, s, remote, entry, hub, user, req.path)
    with _lock:
        _started.pop((user, req.site, path, req.upload), None)
    doc = await _ask(remote, entry, hub, user, "put-cancel", LS_TIMEOUT, path=path, upload=req.upload)
    if doc.get("removed"):
        await _audit(user, "files_put_cancel", req.site, {"path": path}, must=False)
    return doc


class Take(BaseModel):
    site: str = Field(..., max_length=64)
    path: str = Field(..., max_length=4096)


@router.post("/download")
async def download(req: Take, caller: dict = Depends(require_user)):
    F, s = _may(caller)
    remote, entry, hub = await _site(req.site, caller)
    user = caller["username"]
    path = await _path(F, s, remote, entry, hub, user, req.path)
    doc = await _ask(remote, entry, hub, user, "get", GET_TIMEOUT, path=path, length=0)
    if not doc.get("ok"):
        return doc
    size = int(doc.get("size") or 0)
    if size > s.max_bytes:
        name = path.rsplit("/", 1)[-1]
        return {"ok": False, "too_big": True, "size": size,
                "error": f"It is over {s.max_mb} MB: take it with rsync or scp from your computer.",
                "commands": F.commands(s, entry, user, path.rsplit("/", 1)[0] or "/", name)}
    await _audit(user, "files_get", req.site, {"path": path, "size": size})
    tid = secrets.token_urlsafe(32)
    with _lock:
        _forget_old()
        _tickets[tid] = {"user": user, "site": req.site, "path": path, "size": size,
                         "version": doc.get("version"), "name": path.rsplit("/", 1)[-1],
                         "until": time.time() + TICKET_FOR}
    return {"ok": True, "url": f"/api/files/download/{tid}", "size": size, "name": path.rsplit("/", 1)[-1]}


def _disposition(name: str) -> str:
    plain = "".join(c if 32 <= ord(c) < 127 and c not in '"\\;' else "_" for c in name) or "file"
    return f"attachment; filename=\"{plain}\"; filename*=UTF-8''{urllib.parse.quote(name, safe='')}"


@router.get("/download/{tid}")
async def take(tid: str):
    """The file the link was made for, once (no sign-in: the link is it)."""
    with _lock:
        _forget_old()
        t = _tickets.pop(tid, None) if len(tid) <= 64 else None
        if t is not None:
            now = time.time()
            for who in list(_taking):
                _taking[who] = [x for x in _taking[who] if now - x < TAKING_FOR]
                if not _taking[who]:
                    del _taking[who]
            if (len(_taking.get(t["user"], [])) >= TAKING_PER_PERSON
                    or sum(len(v) for v in _taking.values()) >= TAKING_IN_ALL):
                _tickets[tid] = t
                raise HTTPException(status_code=429, detail="Files are being taken just now: try again in a "
                                                            "minute.")
            _taking.setdefault(t["user"], []).append(now)
    if t is None:
        raise HTTPException(status_code=404, detail="This download link was used already, or is over a minute "
                                                    "old: press Download again.")
    try:
        F, s = _settings()
        remote, entry, hub = await _site(t["site"])
    except Exception:
        _done_taking(t["user"])
        raise

    def call(op, **options):
        return _older(remote.call(entry, op, t["user"], hub, timeout=GET_TIMEOUT, **options), op)

    def stream():
        try:
            yield from F.pieces(call, t["path"], t["size"], t["version"], s.piece)
        except Exception as exc:                # noqa: BLE001 -- the download stops: the browser says it failed
            log.warning("files: taking %s from %s for %s stopped: %s", t["path"], t["site"], t["user"], exc)
            raise
        finally:
            _done_taking(t["user"])
    return StreamingResponse(stream(), media_type="application/octet-stream",
                             headers={"Content-Disposition": _disposition(t["name"]),
                                      "Content-Length": str(t["size"]), "Cache-Control": "no-store",
                                      "X-Content-Type-Options": "nosniff"})


def _done_taking(user: str) -> None:
    with _lock:
        going = _taking.get(user) or []
        if going:
            going.pop(0)
        if not going:
            _taking.pop(user, None)


# ── copying between machines (fix 139, nomad 1.58.0) ───────────────────────

COPY_NEED = ("Copying between machines comes with nomad 1.58.0. Upgrade nomad in the Console's environment "
             "and restart the Console.")
COPY_TIMEOUTS = {"tree": 300, "put": PIECE_TIMEOUT, "get": GET_TIMEOUT}
MOST_GOING = 10               # a person's copies waiting or going at once
_copies: dict = {"store": None, "runner": None}
_copies_lock = threading.Lock()


def _has_copies() -> bool:
    try:
        from nomad.submit import copies  # noqa: F401
        return True
    except ImportError:
        return False


def _C():
    try:
        from nomad.submit import copies as C
        return C
    except ImportError:
        raise HTTPException(status_code=503, detail=COPY_NEED) from None


def _data_dir() -> str:
    from nomad.console.app.models.activity import DB_PATH
    return str(DB_PATH.parent)


def _limits() -> tuple:
    _F_, s = _settings()
    return s.copy_max_bytes, s.copy_files_max


def _older_copy(doc: dict, op: str) -> dict:
    if not doc.get("ok") and f"not something the gate does: {op}" in str(doc.get("error") or ""):
        need = "1.58.0, which copying a folder needs" if op == "tree" else "1.55.0, which this needs"
        return {**doc, "error": f"the machine's nomad is older than {need}"}
    return doc


def _calls_for(c: dict) -> tuple:
    """The two machines of a copy, asked as its person (the runner's)."""
    C = _C()
    remote = _remote()
    sites, hub = _sites(remote, None)
    ends = []
    for name in (c["from_site"], c["to_site"]):
        site = remote.site_named(sites, name)
        if site is None:
            raise C.CopyError(f"{name} isn't one of My files' machines any more")
        ends.append(site)

    def bound(site):
        def call(op, data=None, **options):
            t = COPY_TIMEOUTS.get(op, LS_TIMEOUT)
            if data is not None:
                doc = remote.call(site, op, c["user"], hub, timeout=t, data=data, **options)
            else:
                doc = remote.call(site, op, c["user"], hub, timeout=t, **options)
            return _older_copy(doc if isinstance(doc, dict) else {"ok": False, "error": "an answer that can't "
                                                                   "be read", "where": "site"}, op)
        return call
    return bound(ends[0]), bound(ends[1])


def _copy_ended(c: dict) -> None:
    """Its end, in the audit log (from the runner's thread)."""
    if not c:
        return
    from nomad.console.app.models.activity import log_action
    details = {k: c.get(k) for k in ("id", "from_site", "from_path", "to_site", "to_dir", "to_name", "state",
                                     "files_total", "files_done", "files_skipped", "files_failed",
                                     "folders_failed", "bytes_done", "error")}
    try:
        asyncio.run(log_action(user=c["user"], action="files_copy_end", target=c["to_site"],
                               details=json.dumps(details)))
    except Exception as exc:                    # noqa: BLE001
        log.error("files_copy_end: the audit log could not be written: %s", exc)


def _store_and_runner():
    """The copies' store and their runner: started once (with the Console, or
    the first time it is asked for)."""
    C = _C()
    with _copies_lock:
        if _copies["store"] is None:
            _F_, s = _settings()
            store = C.Store(C.store_path(_data_dir()))
            runner = C.Runner(store, _calls_for, _limits, at_once=getattr(s, "copies_at_once", 2),
                              ended=_copy_ended)
            runner.start()
            _copies.update(store=store, runner=runner)
        return _copies["store"], _copies["runner"]


def start_copies() -> None:
    """At the Console's start: the copies that were going go on."""
    try:
        if _has_copies():
            _store_and_runner()
    except Exception as exc:                    # noqa: BLE001 -- started when first asked for, then
        log.warning("copies between machines not started yet: %s", exc)


router.on_startup.append(start_copies)


def _shown(store, c: dict) -> dict:
    out = {k: c.get(k) for k in ("id", "from_site", "from_path", "kind", "to_site", "to_dir", "to_name",
                                 "if_there", "state", "files_total", "folders_total", "files_done",
                                 "files_skipped", "files_failed", "folders_failed", "bytes_total", "bytes_done",
                                 "current", "error", "left_out", "created", "started", "ended")}
    out["going"] = c.get("state") in ("queued", "copying", "cancelling")
    if c.get("files_failed") or c.get("folders_failed") or c.get("files_skipped"):
        out["problems"] = store.problems(c["id"], 30)
    return out


class CopyAsk(BaseModel):
    from_site: str = Field(..., max_length=64)
    from_path: str = Field(..., max_length=4096)
    kind: str = Field(..., max_length=8)
    to_site: str = Field(..., max_length=64)
    to_dir: str = Field(..., max_length=4096)
    if_there: str = Field(default="skip", max_length=8)


@router.post("/copy")
async def copy(req: CopyAsk, request: Request, caller: dict = Depends(require_user),
               credentials: HTTPAuthorizationCredentials = Depends(_bearer)):
    F, s = _may(caller)
    C = _C()
    if not getattr(s, "copy", False):
        raise HTTPException(status_code=403, detail="Copying between machines is turned off on this Console.")
    if req.kind not in ("file", "folder") or req.if_there not in C.IF_THERE:
        raise HTTPException(status_code=422, detail="kind: file or folder; if_there: skip, replace or keep.")
    remote, a, hub = await _site(req.from_site, caller)
    _r, b, _h = await _site(req.to_site, caller)
    user = caller["username"]
    src = await _path(F, s, remote, a, hub, user, req.from_path, folder=req.kind == "folder")
    dst = await _path(F, s, remote, b, hub, user, req.to_dir, folder=True)
    src_, dst_ = src.rstrip("/") or "/", dst.rstrip("/") or "/"
    if src_ == "/":
        raise HTTPException(status_code=422, detail="The whole of / can't be copied.")
    if req.from_site == req.to_site:
        if req.kind == "folder" and (dst_ == src_ or dst_.startswith(src_ + "/")):
            raise HTTPException(status_code=422, detail="A folder can't be copied into itself.")
        if (src_.rsplit("/", 1)[0] or "/") == dst_ and req.if_there != "keep":
            raise HTTPException(status_code=422, detail="It is in that folder already: choose Keep both, or "
                                                        "another folder.")
    _confirmed(request, credentials, user)
    store, runner = await asyncio.to_thread(_store_and_runner)
    if await asyncio.to_thread(store.going, user) >= MOST_GOING:
        raise HTTPException(status_code=429, detail=f"{MOST_GOING} copies of yours are waiting or going: "
                                                    "ask for more when some have ended.")
    await _audit(user, "files_copy", req.to_site, {"from_site": req.from_site, "from_path": src, "kind": req.kind,
                                                   "to_site": req.to_site, "to_dir": dst, "if_there": req.if_there})
    cid = await asyncio.to_thread(store.add, user, req.from_site, src, req.kind, req.to_site, dst, req.if_there)
    runner.wake()
    return {"ok": True, "copy": _shown(store, await asyncio.to_thread(store.get, cid))}


@router.get("/copies")
@_said_instead
async def copies(caller: dict = Depends(require_user)):
    _may_read(caller)
    if not _has_copies():
        return {"ok": False, "error": COPY_NEED, "copies": []}
    store, _runner = await asyncio.to_thread(_store_and_runner)

    def mine():
        return [_shown(store, c) for c in store.mine(caller["username"], 20)]
    return {"ok": True, "copies": await asyncio.to_thread(mine)}


@router.post("/copies/{cid}/cancel")
async def copy_cancel(cid: int, caller: dict = Depends(require_user)):
    _may(caller)
    store, _runner = await asyncio.to_thread(_store_and_runner)
    user = caller["username"]
    state = await asyncio.to_thread(store.cancel, cid, user)
    if state is None:
        raise HTTPException(status_code=404, detail="Not a copy of yours that is waiting or going.")
    await _audit(user, "files_copy_cancel", str(cid), {"id": cid, "state": state}, must=False)
    return {"ok": True, "state": state}


@router.post("/copies/{cid}/again")
async def copy_again(cid: int, request: Request, caller: dict = Depends(require_user),
                     credentials: HTTPAuthorizationCredentials = Depends(_bearer)):
    _may(caller)
    user = caller["username"]
    _confirmed(request, credentials, user)
    store, runner = await asyncio.to_thread(_store_and_runner)
    c = await asyncio.to_thread(store.get, cid)
    if c is None or c.get("user") != user:
        raise HTTPException(status_code=404, detail="Not a copy of yours.")
    # its machines must still be open to them
    await _site(c["from_site"], caller)
    await _site(c["to_site"], caller)
    if not await asyncio.to_thread(store.again, cid, user):
        raise HTTPException(status_code=409, detail="It is going, or ended with everything copied.")
    await _audit(user, "files_copy_again", c["to_site"], {"id": cid}, must=False)
    runner.wake()
    return {"ok": True, "copy": _shown(store, await asyncio.to_thread(store.get, cid))}
