"""Data unchanged for a year (fix 109; nomad 1.44.0): one list for Research
Computing, and the cases about it.

    GET  /api/diagnostics/cold-data              the list: who holds at least
                                                 [console.cold_data] min_tb unchanged a
                                                 year on a path, with their labs, last job,
                                                 the lab check's answer, and its case
    GET  /api/diagnostics/cold-data/export.csv   the same, a row each (audited)
    GET  /api/diagnostics/cold-data/cases/{n}    one case and its notes
    POST /api/diagnostics/cold-data/cases        open one: {person, server, path, note?}
    POST /api/diagnostics/cold-data/cases/{n}    it moves on, or a note: {state?, note?}
    GET  /api/diagnostics/cold-data/letter?person=NETID   (fix 138, nomad 1.57.0) the email
                                                 they would get about it, to read and change
    POST /api/diagnostics/cold-data/letter       send it as written: {person, to, cc, subject,
                                                 text}; their cases move to "contacted"

Operators and administrators only: it names people and what they hold. Each
case is in the audit log before it is kept, and in nomad's own log; its
number is the account requests' sequence (REQ-0013). nomad changes no file:
the conversation is Research Computing's, the list says where it stands.

Fix 138: Write to them. The email goes to the person, a copy to their
faculty sponsor (the PI of each lab they are in, unless they lead one) and
to Research Computing; replies to whoever sent it and to Research Computing.
It is in the audit log before it goes, and kept whole by nomad once it went.
The list says whom to write to again (written to 30 days ago, data still
there). Nothing is ever sent without a person pressing Send.
"""
from __future__ import annotations

import json
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from nomad.console.app.services.access import require_user

router = APIRouter()
log = logging.getLogger(__name__)

STAFF = ("admin", "operator")
NEED = ("Data unchanged for a year comes with nomad 1.44.0. Upgrade nomad in the Console's environment and "
        "restart the Console.")
_SERVER = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,252}")
_OWNER = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._$ -]{0,63}")


def _staff(caller: dict = Depends(require_user)) -> dict:
    """Staff only: as a dependency, so anyone else is refused before what
    they sent is read."""
    if caller.get("role") not in STAFF:
        raise HTTPException(status_code=403, detail="For operators and administrators.")
    return caller


def _cold():
    try:
        from nomad.storage import cold
        return cold
    except ImportError:
        raise HTTPException(status_code=503, detail=NEED) from None


def _context():
    """(the module, nomad.toml, its settings, combined.db read-only or None,
    where the cases are kept: lab_check.db)."""
    import os

    from nomad import lab_check as L
    from nomad.config import load_config

    from nomad.console.app.services import condos as condo_svc
    from nomad.console.app.services.database import get_combined_db_path
    C = _cold()
    config = load_config() or {}
    report, problem = None, None
    try:
        report, problem = condo_svc.load_settings()
        if problem:
            report = None
    except Exception as exc:           # noqa: BLE001 -- no report.toml: where lab_check.db is doesn't need it
        problem = str(exc)
    cs = L.settings(config, report, problem)
    conn = None
    path = get_combined_db_path()
    if os.path.exists(str(path)):
        from nomad.facts import open_readonly
        conn = open_readonly(path)
    return C, config, C.settings(config), conn, L.db_path(cs, condo_svc.config_path())


def _check_settings(config):
    """The lab check's settings: where a person's address comes from
    (mail_domain), who sends (send_from), the signature."""
    from nomad import lab_check as L

    from nomad.console.app.services import condos as condo_svc
    report, problem = None, None
    try:
        report, problem = condo_svc.load_settings()
        if problem:
            report = None
    except Exception as exc:           # noqa: BLE001 -- no report.toml: [console.labs.check] alone
        problem = str(exc)
    return L.settings(config, report, problem)


def _close(c):
    try:
        if c is not None:
            c.close()
    except Exception:                  # noqa: BLE001
        pass


def _me(caller: dict) -> str:
    return (caller.get("username") or "").strip().lower()


async def _audit(who: str, action: str, target: str, details: dict):
    from nomad.console.app.models.activity import log_action
    try:
        await log_action(who, action, target, json.dumps(details))
    except Exception as e:
        log.error("%s not kept, the audit log could not be written: %s", action, e)
        raise HTTPException(status_code=503, detail="The audit log can't be written just now, so nothing was kept.")


def _listing() -> tuple:
    C, config, s, conn, rec_path = _context()
    try:
        rec = C.open_records(rec_path)
        try:
            got = C.listing(conn, rec, config, s)
        finally:
            _close(rec)
    finally:
        _close(conn)
    return C, s, got


@router.get("")
async def cold_data(caller: dict = Depends(_staff)):
    """The list, largest first, the paths and how full, what couldn't be measured."""
    C, s, got = await run_in_threadpool(_listing)
    again = C.write_again(got["rows"], s) if hasattr(C, "write_again") else {}
    return {**got, "states": list(C.STATES), "said": C.SAID, "example": C.ref_of(13, s), "notify": list(s.notify),
            "problems": list(s.problems), "letters": hasattr(C, "draft"), "again": again,
            "quiet_days": s.quiet_days}


@router.get("/export.csv")
async def cold_data_csv(caller: dict = Depends(_staff)):
    """The list as a spreadsheet, a row each. It names people: the download
    is in the audit log (how many rows, not who)."""
    C, s, got = await run_in_threadpool(_listing)
    await _audit(_me(caller), "cold_data_export", "all servers", {"rows": len(got["rows"])})
    name = f"data-unchanged-{s.days}-days-{got['as_of'][:10]}.csv"
    return Response(content="﻿" + C.csv_text(got), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})


@router.get("/cases/{number}")
async def cold_data_case(number: int, caller: dict = Depends(_staff)):
    if number < 1:
        raise HTTPException(status_code=404, detail="No such case.")

    def work():
        C, config, s, conn, rec_path = _context()
        _close(conn)
        rec = C.open_records(rec_path)
        try:
            return C.case_of(rec, number, s) if rec is not None else None
        finally:
            _close(rec)
    got = await run_in_threadpool(work)
    if got is None:
        raise HTTPException(status_code=404, detail="No such case.")
    return got


class Open(BaseModel):
    person: str = Field(..., max_length=64)
    server: str = Field(..., max_length=253)
    path: str = Field(..., max_length=1024)
    note: str | None = Field(None, max_length=600)


@router.post("/cases")
async def cold_data_open(body: Open, caller: dict = Depends(_staff)):
    """Open a case about someone's data on a path, to contact them; the list
    as it is now says how much, kept with it."""
    if caller.get("view_as_by"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
    person, server, path = body.person.strip(), body.server.strip(), body.path    # a path as the list says it
    if not _OWNER.fullmatch(person) or not _SERVER.fullmatch(server) or not path.startswith("/") \
            or any(c in path for c in "\n\r\0"):
        raise HTTPException(status_code=400, detail="Whose data, on which server and path.")
    who = _me(caller)

    def check():
        C, s, got = _listing()
        row = next((r for r in got["rows"] if (r["person"], r["server"], r["path"]) == (person, server, path)), None)
        if row is None:
            raise HTTPException(status_code=400, detail=f"{person} on {server}:{path} isn't on the list now.")
        if row.get("case") and row["case"]["open"]:
            raise HTTPException(status_code=409, detail=f"{row['case']['ref']} is already open about it.")
        return C, row
    C, row = await run_in_threadpool(check)
    await _audit(who, "cold_data_case_open", f"{server}:{path}", {"person": person, "note": C.clean_note(body.note),
                                                                   "unchanged_bytes": row["unchanged_bytes"]})

    def keep():
        _, _, s, conn, rec_path = _context()
        _close(conn)
        rec = C.open_records(rec_path, write=True)
        try:
            return C.open_case(rec, person, server, path, by=who, note=body.note, row=row, s=s)
        finally:
            rec.close()
    try:
        return await run_in_threadpool(keep)
    except C.CaseError as e:
        raise HTTPException(status_code=409, detail=str(e)) from None


class Update(BaseModel):
    state: str | None = Field(None, max_length=16)
    note: str | None = Field(None, max_length=600)


@router.post("/cases/{number}")
async def cold_data_update(number: int, body: Update, caller: dict = Depends(_staff)):
    """A case moves on (state), or gets a note, or both: kept needs why."""
    if caller.get("view_as_by"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
    C = _cold()
    if body.state is not None and body.state not in C.STATES:
        raise HTTPException(status_code=400, detail="Not a state of a case.")
    note = C.clean_note(body.note)
    if body.state == "keep" and not note:
        raise HTTPException(status_code=400, detail="Say why it is kept, in the note.")
    if body.state is None and not note:
        raise HTTPException(status_code=400, detail="Nothing to change: a new state, or a note.")
    who = _me(caller)

    def check():
        C, config, s, conn, rec_path = _context()
        _close(conn)
        rec = C.open_records(rec_path)
        try:
            got = C.case_of(rec, number, s) if rec is not None and number >= 1 else None
        finally:
            _close(rec)
        if got is None:
            raise HTTPException(status_code=404, detail="No such case.")
        return s, rec_path, got
    s, rec_path, got = await run_in_threadpool(check)
    await _audit(who, "cold_data_case", f"{got['server']}:{got['path']}",
                 {"ref": got["ref"], "person": got["owner"], "state": body.state, "note": note})

    def keep():
        rec = C.open_records(rec_path, write=True)
        try:
            return C.update_case(rec, number, by=who, state=body.state, note=note, s=s)
        finally:
            rec.close()
    try:
        return await run_in_threadpool(keep)
    except C.CaseError as e:
        raise HTTPException(status_code=400, detail=str(e)) from None


# -- writing to them (fix 138, nomad 1.57.0) -----------------------------------------------

LETTERS = ("Writing to them comes with nomad 1.57.0. Upgrade nomad in the Console's environment and restart "
           "the Console.")


def _letters():
    C = _cold()
    if not hasattr(C, "draft"):
        raise HTTPException(status_code=503, detail=LETTERS)
    return C


@router.get("/letter")
async def cold_data_letter(person: str = Query(..., min_length=1, max_length=64), caller: dict = Depends(_staff)):
    """The email ``person`` would get about their data on the list, to read
    and change before it goes."""
    C = _letters()
    person = person.strip()
    if not _OWNER.fullmatch(person):
        raise HTTPException(status_code=400, detail="Whose data.")
    me = _me(caller)

    def work():
        C, config, s, conn, rec_path = _context()
        try:
            rec = C.open_records(rec_path)
            try:
                got = C.listing(conn, rec, config, s)
                d = C.draft(got, person, s, _check_settings(config), config, sender=me, rec=rec)
                mine = [r for r in got["rows"] if r["person"] == person]
                d["again"] = C.write_again(mine, s).get(person)
                d["last_letter"] = mine[0].get("last_letter") if mine else None
                return d
            finally:
                _close(rec)
        finally:
            _close(conn)
    try:
        return await run_in_threadpool(work)
    except C.CaseError as e:
        raise HTTPException(status_code=404, detail=str(e)) from None


class Letter(BaseModel):
    person: str = Field(..., max_length=64)
    to: str = Field(..., max_length=2000)
    cc: str = Field("", max_length=4000)
    subject: str = Field(..., max_length=200)
    text: str = Field(..., max_length=20000)


@router.post("/letter")
async def cold_data_send(body: Letter, caller: dict = Depends(_staff)):
    """Send the email as written; their cases move to "contacted" (opened
    where there was none), the email noted in each."""
    if caller.get("view_as_by"):
        raise HTTPException(status_code=403, detail="Viewing as someone is read only.")
    C = _letters()
    person = body.person.strip()
    if not _OWNER.fullmatch(person):
        raise HTTPException(status_code=400, detail="Whose data.")
    if not body.subject.strip() or not body.text.strip():
        raise HTTPException(status_code=400, detail="A subject and a message.")
    who = _me(caller)

    def check():
        C, config, s, conn, rec_path = _context()
        try:
            rec = C.open_records(rec_path)
            try:
                got = C.listing(conn, rec, config, s)
            finally:
                _close(rec)
        finally:
            _close(conn)
        if not any(r["person"] == person for r in got["rows"]):
            raise HTTPException(status_code=400, detail=f"{person} isn't on the list now.")
        cs = _check_settings(config)
        try:
            to = C.addresses(body.to, cs.mail_domain, "to")
            cc = C.addresses(body.cc, cs.mail_domain, "copy")
        except C.CaseError as e:
            raise HTTPException(status_code=400, detail=str(e)) from None
        if not to:
            raise HTTPException(status_code=400, detail="To whom: an address.")
        return config, s, rec_path, got, cs, to, cc
    config, s, rec_path, got, cs, to, cc = await run_in_threadpool(check)
    await _audit(who, "cold_data_letter", person, {"to": to, "cc": cc, "subject": " ".join(body.subject.split()),
                                                   "characters": len(body.text)})

    def send():
        rec = C.open_records(rec_path, write=True)
        try:
            return C.send_letter(config, cs, s, rec, got, person, to, cc, body.subject, body.text, by=who)
        finally:
            rec.close()
    try:
        return await run_in_threadpool(send)
    except C.CaseError as e:
        raise HTTPException(status_code=502 if str(e).startswith("not sent") else 400, detail=str(e)) from None

