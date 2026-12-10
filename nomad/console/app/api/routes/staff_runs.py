# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Buttons that run a site's own commands (nomad 1.77.0): make the account a
request asks for, take someone out of a lab's group (or put them in) as the
lab check's to-do says. nomad.staff_runs says what runs, from
[console.labs.accounts.run.SITE] in nomad.toml.

    GET  /api/admin/runs                  the clusters with commands, each one's machine and
                                          commands as written; whether my Shell key is set up
    POST /api/admin/runs/request          {request, netid, site, step, password}: make it
    POST /api/admin/runs/lab              {round, lab, netid, site, kind, step, password}:
                                          take them out of the lab's group (remove), or put
                                          them in (add)
    GET  /api/admin/runs/history          ?request= or ?netid=: the runs kept

For administrators only (main.py: require_admin), never while viewing as
someone, as the Shell. Each run takes the administrator's Console password:
it unlocks their own Shell key for that one command (and the check after
it), which runs as the machine's admin account in [console.shell] machines.
A step is "preview" (the command's own dry run, when it has one: nothing is
done) or "do". After "do", the check (``id -nG NETID`` unless set) says
whether it took: then the request is closed as made (the PI, and the person
who asked, are emailed), or the to-do item marked done. The audit log has
each run before it starts; the output is kept with the run.

In the demo (`nomad demo`, whose Shell is off), nothing runs and no password
is asked: a button says what would run, and where, and closes what it was for.
"""

from __future__ import annotations

import asyncio
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from nomad import staff_runs as R
from nomad.console.app.api.routes import shell as shell_routes
from nomad.console.app.services import shell as S
from nomad.console.app.services.access import require_admin

log = logging.getLogger(__name__)

router = APIRouter()

_NETID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
_SITE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_GROUP = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\$?")
_ROUND = re.compile(r"\d{4}-\d{2}-\d{2}")


def _context():
    """(A, D, L, config, cs, s, conn, rec_path), as the account requests' routes read them."""
    from nomad import lab_check as L
    from nomad.console.app.api.routes import lab_accounts
    A, D, config, cs, s, conn, rec_path = lab_accounts._context()
    return A, D, L, config, cs, s, conn, rec_path


def _close(x):
    try:
        x is not None and x.close()
    except Exception:                  # noqa: BLE001
        pass


def _demo() -> bool:
    from nomad.console.app.api.routes.lab_accounts import _demo as demo
    return demo()


def _leaders(D, config, cs, conn, lab: str) -> list:
    from nomad.console.app.api.routes import lab_accounts
    _choices, pis = lab_accounts._lab_choices(D, config, cs, conn)
    return list(pis.get(lab) or [])


def _pi(leaders: list, asked_by: str | None = None) -> str | None:
    """The lab's PI a command names: who asked, when they lead it; else its one PI."""
    if asked_by and asked_by in leaders:
        return asked_by
    return leaders[0] if len(leaders) == 1 else None


@router.get("")
async def runs_overview(request: Request, user: dict = Depends(require_admin)):
    config = shell_routes._config()
    cfg = S.settings(config)
    rs = R.settings(config)
    name = user["username"]
    sites = {}
    demo = _demo()
    for site, recipe in rs.sites.items():
        machine = cfg.machines.get(recipe.machine)
        sites[site] = {**recipe.public(), "at": machine.hop.text() if machine else (
                           f"the admin account on {recipe.machine}" if demo else None),
                       "via": machine.via.text() if machine and machine.via else None,
                       "ready": bool(machine and cfg.enabled) or demo}
    if demo:
        return {"on": rs.on, "sites": sites, "problems": list(rs.problems), "shell_on": False, "key": True,
                "password": True, "demo": True}
    try:
        how = shell_routes._how_password(request, name)
    except Exception:                  # noqa: BLE001
        how = None
    return {"on": rs.on and cfg.enabled, "sites": sites, "problems": list(rs.problems),
            "shell_on": cfg.enabled, "key": bool(S.key_info(name)), "password": how == "password"}


async def _unlocked(request: Request, name: str, password: str, config: dict, cfg, machine, doing: str):
    """The administrator's Shell key, unlocked with their Console password (as opening a shell)."""
    if not S.available():
        raise HTTPException(status_code=503, detail="This Console lacks the cryptography package.")
    shell_routes._resting(name)
    if not S.key_info(name):
        raise HTTPException(status_code=409, detail="Set up your Shell key first, on Admin > Shell.")
    if not password:
        raise HTTPException(status_code=400, detail="Type your Console password: it unlocks your Shell key.")
    if not await shell_routes._password_ok(request, name, password):
        await shell_routes._wrong(name, config, cfg, machine.name, doing)
    try:
        key = await asyncio.to_thread(S.unlock, name, password)
    except S.WrongKeyPassword:
        raise HTTPException(status_code=409, detail=(
            "Your Shell key is still locked with your previous password: open the Shell page once "
            "to move it to your current one."))
    except S.ShellKeyError as exc:
        raise HTTPException(status_code=503, detail=f"Your Shell key can't be used: {exc}.")
    S.note_right(name)
    return key


async def _run(request: Request, user: dict, password: str, *, kind: str, step: str, site: str, netid: str,
               lab: str, pi: str | None, target: dict, close) -> dict:
    """One run, from the password to the record: ``close`` (sync, given the
    run's row) closes what the run was for, once the check says it took."""
    shell_routes._not_viewing(user)
    name = user["username"]
    config = shell_routes._config()
    cfg = S.settings(config)
    rs = R.settings(config)
    recipe = rs.sites.get(site)
    if recipe is None or kind not in recipe.commands:
        raise HTTPException(status_code=404, detail=f"No command in nomad.toml to {R.WORDS.get(kind, kind)} on {site}.")
    if _demo():
        return await _pretend(name, recipe, kind=kind, step=step, site=site, netid=netid, lab=lab, pi=pi,
                              target=target, close=close)
    if not cfg.enabled:
        raise HTTPException(status_code=409, detail="The Shell is off for this Console: these commands run through it.")
    machine = cfg.machines.get(recipe.machine)
    if machine is None:
        raise HTTPException(status_code=409, detail=f"{recipe.machine} isn't in [console.shell] machines.")
    try:
        given = R.values(netid, lab, site, pi)
        run, shown = R.plan(recipe, kind, step, given)
        check = R.command(recipe, R.fill(recipe.check, given)) if recipe.check and step == "do" else None
    except R.RunError as e:
        raise HTTPException(status_code=409, detail=f"{str(e)[:1].upper()}{str(e)[1:]}.") from None
    async with shell_routes._turn(name):
        key = await _unlocked(request, name, password, config, cfg, machine,
                              f"{R.WORDS[kind]} on {site} ({'a preview' if step == 'preview' else 'for real'})")
        try:
            await shell_routes._audit(name, "staff_run", f"{kind} {given['netid']} on {site}",
                                      {"step": step, "lab": lab, "as": machine.hop.text(), "command": shown,
                                       **target}, must=True)
            try:
                got = await S.run_once(name, machine, key, run, seconds=R.SECONDS)
                after = await S.run_once(name, machine, key, check[0], seconds=60) \
                    if check and got["rc"] == 0 else None
            except S.ShellKeyError as exc:
                raise HTTPException(status_code=503, detail=f"It couldn't run: {exc}.") from None
        finally:
            del key
    ok = R.checked(kind, lab, after["rc"], after["output"]) if after else None
    row = {"kind": kind, "step": step, "site": site, "machine": machine.name, "netid": given["netid"], "lab": lab,
           "request": target.get("request"), "round": target.get("round"), "by": name, "command": shown,
           "rc": got["rc"], "output": got["output"], "check_rc": after["rc"] if after else None,
           "check_output": after["output"] if after else None, "check_ok": ok}
    if step == "preview":
        row["said"] = "preview: nothing was done" if got["rc"] == 0 else "the preview ended with an error"
    elif got["timed_out"]:
        row["said"] = (f"stopped waiting after {R.SECONDS} seconds: it may still be running there; "
                       "look before running it again")
    elif got["rc"] != 0:
        row["said"] = f"it ended with an error (exit {got['rc']}): nothing closed"
    elif ok is True:
        row["said"] = "done, and the check shows it"
    elif ok is False:
        row["said"] = "it ran, but the check doesn't show it: look at the output; nothing closed"
    else:
        row["said"] = "it ran; the check didn't answer: look, then close it by hand"

    def finish():
        A, D, L, config2, cs, s, conn, rec_path = _context()
        _close(conn)
        rec = R.open_records(rec_path, write=True)
        try:
            kept = R.keep(rec, row)
            closed = close(rec, config2, cs, s) if step == "do" and got["rc"] == 0 and ok is True else None
        finally:
            rec.close()
        return kept, closed
    kept, closed = await run_in_threadpool(finish)
    await shell_routes._audit(name, "staff_run_done", f"{kind} {given['netid']} on {site}",
                              {"step": step, "rc": got["rc"], "check": ok, "closed": bool(closed), "run": kept["id"],
                               **target})
    return {"step": step, "rc": got["rc"], "timed_out": got["timed_out"], "command": shown,
            "output": kept["output"], "check": None if after is None else
            {"command": check[1], "rc": after["rc"], "output": kept["check_output"], "ok": ok},
            "said": row["said"], "closed": closed, "run": kept["id"]}


async def _pretend(name: str, recipe, *, kind: str, step: str, site: str, netid: str, lab: str,
                   pi: str | None, target: dict, close) -> dict:
    """The demo's run: nothing runs; it says what would, and where, and
    closes what it was for as a real run would."""
    try:
        given = R.values(netid, lab, site, pi)
        _run, shown = R.plan(recipe, kind, step, given)
    except R.RunError as e:
        raise HTTPException(status_code=409, detail=f"{str(e)[:1].upper()}{str(e)[1:]}.") from None
    output = (f"The demo runs nothing. On a real Console this would run on {recipe.machine}, as its admin "
              f"account, with your own Shell key (your Console password unlocks it each time):\n\n  {shown}\n")
    said = "preview: nothing was done" if step == "preview" else "done, and the check shows it (in the demo: pretend)"

    def finish():
        A, D, L, config, cs, s, conn, rec_path = _context()
        _close(conn)
        rec = R.open_records(rec_path, write=True)
        try:
            kept = R.keep(rec, {"kind": kind, "step": step, "site": site, "machine": recipe.machine, "netid": netid,
                                "lab": lab, "request": target.get("request"), "round": target.get("round"),
                                "by": name, "command": shown, "rc": 0, "output": output, "check_ok": True,
                                "said": said})
            closed = close(rec, config, cs, s) if step == "do" else None
        finally:
            rec.close()
        return kept, closed
    kept, closed = await run_in_threadpool(finish)
    return {"step": step, "rc": 0, "timed_out": False, "command": shown, "output": output, "check": None,
            "said": said, "closed": closed, "run": kept["id"], "demo": True}


class Password(BaseModel):
    password: str = Field("", max_length=1024)         # needed, but in the demo (checked in _unlocked)
    step: str = Field(..., pattern="^(preview|do)$")


class ForRequest(Password):
    request: int = Field(..., ge=1)
    netid: str = Field(..., max_length=64)
    site: str = Field(..., max_length=64)


@router.post("/request")
async def run_for_request(body: ForRequest, request: Request, user: dict = Depends(require_admin)):
    """Make the account a request asks for, on one cluster: the request's
    lab is {group}, its PI {pi}. Done and checked, the request's account is
    closed as made, and the PI (and the person, when they asked) emailed."""
    netid = body.netid.strip().lower()
    if not _NETID.fullmatch(netid) or not _SITE.fullmatch(body.site):
        raise HTTPException(status_code=400, detail="Not an account of a request.")

    def look():
        A, D, L, config, cs, s, conn, rec_path = _context()
        try:
            rec = A.open_records(rec_path)
            try:
                req = A.request_of(rec, body.request, s) if rec is not None else None
                rows = A._rows(rec, "SELECT netid, site, state FROM account_request_people WHERE request = ?",
                               (body.request,)) if req is not None else []
            finally:
                _close(rec)
            if req is None:
                raise HTTPException(status_code=404, detail="No such request.")
            row = next((r for r in rows if r["netid"] == netid and r["site"] == body.site), None)
            if row is None:
                raise HTTPException(status_code=404, detail="That account isn't in this request.")
            if row["state"] != "asked":
                raise HTTPException(status_code=409, detail=f"Already {A.SAID.get(row['state'], row['state'])}.")
            leaders = _leaders(D, config, cs, conn, req["lab"])
            return req, _pi(leaders, req.get("by") if req.get("as_role") == "pi" else None)
        finally:
            _close(conn)
    req, pi = await run_in_threadpool(look)

    def close(rec, config, cs, s):
        from nomad import account_requests as A
        from nomad.console.app.api.routes.lab_accounts import DEMO_MAIL, _demo
        done = A.close(rec, body.request, netid, body.site, "made", by=user["username"],
                       note="made from the Console", s=s)
        person = A.person_of(rec, body.request, s)
        if _demo():
            return {"state": "made", "email": DEMO_MAIL, "email_person": DEMO_MAIL if person else None}
        email = A.tell_pi(config, cs, s, req, [done])
        told = A.tell_person(config, cs, s, person, [done]) if person is not None else None
        return {"state": "made", "email": email, "email_person": told}
    return await _run(request, user, body.password, kind="make", step=body.step, site=body.site, netid=netid, lab=req["lab"],
                      pi=pi, target={"request": body.request, "ref": req.get("ref")}, close=close)


class ForLab(Password):
    round: str = Field(..., max_length=10)
    lab: str = Field(..., max_length=64)
    netid: str = Field(..., max_length=64)
    site: str = Field(..., max_length=64)
    kind: str = Field(..., pattern="^(remove|add)$")


@router.post("/lab")
async def run_for_lab(body: ForLab, request: Request, user: dict = Depends(require_admin)):
    """Take someone out of a lab's group (remove), or put them in (add), on
    one cluster, as an open item of the lab check's to-do says. Done and
    checked, the item is marked done."""
    netid = body.netid.strip().lower()
    if not (_ROUND.fullmatch(body.round) and _GROUP.fullmatch(body.lab) and _NETID.fullmatch(netid)
            and _SITE.fullmatch(body.site)):
        raise HTTPException(status_code=400, detail="Not an item of the to-do.")

    def look():
        from nomad.console.app.api.routes import lab_check as lab_check_routes
        A, D, L, config, cs, s, conn, rec_path = _context()
        try:
            _L, _config, report, _conn, _s, _rec_path, problem = lab_check_routes._context()
            _close(_conn)
            rec = L.open_records(rec_path)
            try:
                todo = L.todo(conn, rec, config, report, report_problem=problem)
            finally:
                _close(rec)
            item = next((i for i in todo["items"] if i["kind"] == body.kind and i["lab"] == body.lab
                         and i["netid"] == netid and (i.get("site") or "") == body.site
                         and i["round"] == body.round), None)
            if item is None:
                raise HTTPException(status_code=404, detail="That isn't an open item of the to-do.")
            return _pi(_leaders(D, config, cs, conn, body.lab))
        finally:
            _close(conn)
    pi = await run_in_threadpool(look)

    def close(rec, config, cs, s):
        from nomad import lab_check as L
        how = "taken out of the lab's group" if body.kind == "remove" else "put in the lab's group"
        row = L.mark_done(rec, body.round, body.lab, netid, body.kind, body.site, by=user["username"],
                          note=f"{how} from the Console")
        return {"state": "done", "done": row}
    return await _run(request, user, body.password, kind=body.kind, step=body.step, site=body.site, netid=netid, lab=body.lab,
                      pi=pi, target={"round": body.round}, close=close)


@router.get("/history")
async def runs_history(request_id: int | None = Query(None, alias="request", ge=1),
                       netid: str | None = Query(None, max_length=64), user: dict = Depends(require_admin)):
    """The runs kept for a request, or for a person, newest first."""
    if netid is not None and not _NETID.fullmatch(netid.strip().lower()):
        raise HTTPException(status_code=400, detail="Not a username.")
    if request_id is None and netid is None:
        raise HTTPException(status_code=400, detail="Say which: ?request= or ?netid=.")

    def work():
        A, D, L, config, cs, s, conn, rec_path = _context()
        _close(conn)
        rec = A.open_records(rec_path)
        try:
            return R.runs(rec, netid=netid.strip().lower() if netid else None, request=request_id, most=20)
        finally:
            _close(rec)
    return {"runs": await run_in_threadpool(work)}
