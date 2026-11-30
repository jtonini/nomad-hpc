"""The lab membership check (fix 89; nomad 1.33.0 where the Console runs):
each term, a lab's PI says who is still in it, and staff gets the changes
their answers call for.

    GET  /api/v1/lab/check          this term's check of each lab the caller
                                    leads; ?group= one lab (staff: any)
    POST /api/v1/lab/check/answer   the lab's PI (or an administrator) answers
                                    for one person: {group, netid, answer,
                                    data?, note?}
    POST /api/v1/lab/check/answers  the same answer for several at once, all
                                    or none (fix 90; nomad 1.33.1): {group,
                                    netids, answer, data?, note?}
    POST /api/v1/lab/check/submit   the lab's PI (or an administrator) sends
                                    the lab's check in: {group}
    GET  /api/v1/lab/check/todo     staff: this term's labs, and staff's to-do
    POST /api/v1/lab/check/done     staff: an item of the to-do is done, with
                                    a note: {round, lab, netid, kind, site, note}
    GET  /api/v1/lab/check/names    staff: each lab's PIs and how the emails
                                    greet them (fix 147)
    POST /api/v1/lab/check/name     administrators: a PI's name for the
                                    emails, {netid, name} or {netid, remove},
                                    written to nomad.toml as `nomad lab check
                                    name` does (fix 147)

Who may answer for a lab: whoever leads it as the check sees it ([console.labs]:
group_pattern, leads; and the owners of a condo its group holds), a staff
member included for their own lab, and administrators for any (said so:
as_role "admin"). Not its research assistants, and not an operator for
someone else's lab: what the PI says of their people is theirs to say. An
answer is checked before the audit log has it, so the log holds only what
was kept (or failed to be). Every answer and every to-do item marked done goes
to the audit log before it is kept. The answers are nomad's own records
(nomad.lab_check, its lab_check.db beside combined.db), the same that
`nomad lab check` reads and writes; nomad changes no group or account.
"""
from __future__ import annotations

import json
import logging
import re

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from nomad.console.app.api.routes.branding import words
from nomad.console.app.services.access import require_admin, require_user

router = APIRouter()
log = logging.getLogger(__name__)

STAFF = ("admin", "operator")
_GROUP = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.$-]{0,63}")
_NETID = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
NEED = ("The lab membership check comes with nomad 1.33.0. Upgrade nomad in the Console's environment "
        "and restart the Console.")


def _lc():
    try:
        from nomad import lab_check
        return lab_check
    except ImportError:
        raise HTTPException(status_code=503, detail=NEED) from None


def _context():
    """nomad.toml, report.toml's condos (None when it doesn't read: then its
    problem, which holds the emails unless review_to is set here), the
    combined database (read-only; None without one), the settings and
    where the answers are kept."""
    from nomad.config import load_config

    from nomad.console.app.services import condos as condo_svc
    from nomad.console.app.services.database import get_combined_db_path
    L = _lc()
    config = load_config() or {}
    report, report_problem = None, None
    try:
        report, report_problem = condo_svc.load_settings()
        if report_problem:
            report = None
    except Exception as exc:          # noqa: BLE001 -- no condos is no claims, not no page
        log.warning("report.toml not read for the lab check: %s", exc)
        report_problem = str(exc)
    conn = None
    path = get_combined_db_path()
    import os
    if os.path.exists(str(path)):
        from nomad.facts import open_readonly
        conn = open_readonly(path)
    s = L.settings(config, report, report_problem)
    return L, config, report, conn, s, L.db_path(s, condo_svc.config_path()), report_problem


def _close(conn):
    try:
        if conn is not None:
            conn.close()
    except Exception:                  # noqa: BLE001
        pass


def _led(L, conn, config, report, username: str) -> list:
    """The labs the caller answers for as the check sees them (their own
    labs, and the groups of condos they own)."""
    if conn is None or not username:
        return []
    return L.led_by(conn, config, report, username)


def _may_answer(caller: dict, group: str, led: list) -> bool:
    return caller.get("role") == "admin" or group in led


@router.get("")
async def lab_check(group: str | None = Query(None, max_length=64), caller: dict = Depends(require_user)):
    """This term's check of the labs the caller leads (each with something
    to ask about), or, ?group=, of one: what is asked, the answers so far,
    last term's. Staff may name any lab; anyone else only one they lead."""
    if group is not None and not _GROUP.fullmatch(group):
        raise HTTPException(status_code=400, detail="Not a lab's group name.")
    staff = caller.get("role") in STAFF
    username = (caller.get("username") or "").strip().lower()

    def work():
        L, config, report, conn, s, rec_path, _ = _context()
        try:
            led = _led(L, conn, config, report, username)
            if group is not None and not staff and group not in led:
                raise HTTPException(status_code=403, detail="That is not a lab you lead.")
            out = {"on": s.on, "labs": []}
            if not s.on:
                return out
            rec = L.open_records(rec_path)
            try:
                for g in ([group] if group is not None else led):
                    v = L.view(conn, rec, config, report, g)
                    if v is not None:
                        v["may_answer"] = _may_answer(caller, g, led)
                        v["as"] = "pi" if g in led else ("admin" if caller.get("role") == "admin" else "staff")
                        out["labs"].append(v)
            finally:
                _close(rec)
            return out
        finally:
            _close(conn)
    return await run_in_threadpool(work)


class Answer(BaseModel):
    group: str = Field(..., max_length=64)
    netid: str = Field(..., max_length=64)
    answer: str = Field(..., max_length=16)
    data: str | None = Field(None, max_length=16)
    note: str | None = Field(None, max_length=600)


class Answers(BaseModel):
    group: str = Field(..., max_length=64)
    netids: list[str] = Field(..., min_length=1, max_length=1000)
    answer: str = Field(..., max_length=16)
    data: str | None = Field(None, max_length=16)
    note: str | None = Field(None, max_length=600)


class Submit(BaseModel):
    group: str = Field(..., max_length=64)


async def _audit(who: str, action: str, target: str, details: dict):
    from nomad.console.app.models.activity import log_action
    try:
        await log_action(who, action, target, json.dumps(details))
    except Exception as e:
        log.error("%s not kept, the audit log could not be written: %s", action, e)
        raise HTTPException(status_code=503, detail="The audit log can't be written just now, so nothing was kept.")


def _answerable(body_group: str, caller: dict):
    """(L, round, lab, as_role) for an answer the caller may give; HTTPException otherwise."""
    if not _GROUP.fullmatch(body_group):
        raise HTTPException(status_code=400, detail="Not a lab's group name.")
    username = (caller.get("username") or "").strip().lower()
    L, config, report, conn, s, rec_path, _ = _context()
    try:
        led = _led(L, conn, config, report, username)
        if not _may_answer(caller, body_group, led):
            raise HTTPException(status_code=403, detail=(
                "What a PI says of their lab's people is theirs: the lab's PI or an administrator answers."
                if caller.get("role") == "operator" else "That is not a lab you lead."))
        from datetime import datetime
        rnd = L.round_of(s, datetime.now().date())
        if rnd is None:
            raise HTTPException(status_code=409, detail="The lab membership check is off.")
        try:
            lab = L.lab_for(conn, config, report, body_group)
        except L.CheckError as e:
            raise HTTPException(status_code=409, detail=str(e))
        return L, rnd, lab, ("pi" if body_group in led else "admin"), rec_path
    finally:
        _close(conn)


@router.post("/answer")
async def lab_check_answer(body: Answer, caller: dict = Depends(require_user)):
    """One answer of this term's check, kept once the audit log has it."""
    netid = body.netid.strip().lower()
    if not _NETID.fullmatch(netid):
        raise HTTPException(status_code=400, detail=f"Not a {words()['username']}.")
    who = caller.get("username") or ""
    L, rnd, lab, as_role, rec_path = await run_in_threadpool(_answerable, body.group, caller)
    try:
        L.validate(lab, netid, body.answer, body.data)    # before the audit log: only what can be kept
    except L.CheckError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await _audit(who, "lab_check_answer", f"{netid} in {body.group}",
                 {"answer": body.answer, "data": body.data, "round": rnd.id, "as": as_role,
                  **({"pi_view": True} if caller.get("pi_view") else {})})

    def keep():
        rec = L.open_records(rec_path, write=True)
        try:
            return L.record(rec, rnd, lab, netid, body.answer, body.data, body.note, by=who, as_role=as_role)
        finally:
            rec.close()
    try:
        row = await run_in_threadpool(keep)
    except L.CheckError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "kept", "answer": row}


@router.post("/answers")
async def lab_check_answers(body: Answers, caller: dict = Depends(require_user)):
    """The same answer for several of the lab's people at once (the PI's
    "no job in a year have left"): every one checked first, all kept or
    none, one entry in the audit log."""
    netids = []
    for x in body.netids:
        n = (x or "").strip().lower()
        if not _NETID.fullmatch(n):
            raise HTTPException(status_code=400, detail=f"Not a {words()['username']}.")
        if n not in netids:
            netids.append(n)
    who = caller.get("username") or ""
    L, rnd, lab, as_role, rec_path = await run_in_threadpool(_answerable, body.group, caller)
    if not hasattr(L, "record_many"):
        raise HTTPException(status_code=503, detail="Answering for several at once comes with nomad 1.33.1.")
    try:
        for n in netids:
            L.validate(lab, n, body.answer, body.data)          # before the audit log: only what can be kept
    except L.CheckError as e:
        raise HTTPException(status_code=400, detail=str(e))
    await _audit(who, "lab_check_answers", f"{len(netids)} in {body.group}",
                 {"netids": netids, "answer": body.answer, "data": body.data, "round": rnd.id, "as": as_role,
                  **({"pi_view": True} if caller.get("pi_view") else {})})

    def keep():
        rec = L.open_records(rec_path, write=True)
        try:
            return L.record_many(rec, rnd, lab, netids, body.answer, body.data, body.note, by=who, as_role=as_role)
        finally:
            rec.close()
    try:
        rows = await run_in_threadpool(keep)
    except L.CheckError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "kept", "answers": rows}


@router.post("/submit")
async def lab_check_submit(body: Submit, caller: dict = Depends(require_user)):
    """The lab's check is done this term: every question answered."""
    who = caller.get("username") or ""
    L, rnd, lab, as_role, rec_path = await run_in_threadpool(_answerable, body.group, caller)
    await _audit(who, "lab_check_submit", body.group, {"round": rnd.id, "as": as_role})

    def keep():
        rec = L.open_records(rec_path, write=True)
        try:
            return L.submit(rec, rnd, lab, by=who, as_role=as_role)
        finally:
            rec.close()
    try:
        row = await run_in_threadpool(keep)
    except L.CheckError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "sent in", "submitted": row}


def _staff(caller: dict = Depends(require_user)) -> dict:
    """Staff only: as a dependency, so anyone else is refused before
    what they sent is read."""
    if caller.get("role") not in STAFF:
        raise HTTPException(status_code=403, detail=f"For {words()['staff']}.")
    return caller


@router.get("/todo")
async def lab_check_todo(caller: dict = Depends(_staff)):
    """This term's check, a lab at a time, and what the answers leave staff
    to do (remove, add, data, no_answer), a cluster at a time."""

    def work():
        L, config, report, conn, s, rec_path, problem = _context()
        try:
            rec = L.open_records(rec_path)
            try:
                return {"status": L.status(conn, rec, config, report, report_problem=problem),
                        "todo": L.todo(conn, rec, config, report, report_problem=problem),
                        "settings": {"opens": list(s.opens), "remind_days": list(s.remind_days),
                                     "closes_days": s.closes_days, "claim_days": s.claim_days,
                                     "reviewing": s.reviewing, "link": s.link}}
            finally:
                _close(rec)
        finally:
            _close(conn)
    return await run_in_threadpool(work)


class Done(BaseModel):
    round: str = Field(..., max_length=10)
    lab: str = Field(..., max_length=64)
    netid: str = Field("", max_length=64)
    kind: str = Field(..., max_length=16)
    site: str = Field("", max_length=64)
    note: str = Field(..., max_length=600)


_ROUND = re.compile(r"\d{4}-\d{2}-\d{2}")
_SITE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


@router.post("/done")
async def lab_check_done(body: Done, caller: dict = Depends(_staff)):
    """An item of the to-do is done (or won't be, and why), with a note."""
    if not _ROUND.fullmatch(body.round) or not _GROUP.fullmatch(body.lab):
        raise HTTPException(status_code=400, detail="Not an item of the to-do.")
    netid = body.netid.strip().lower()
    if netid and not _NETID.fullmatch(netid):
        raise HTTPException(status_code=400, detail=f"Not a {words()['username']}.")
    if body.site and not _SITE.fullmatch(body.site):
        raise HTTPException(status_code=400, detail="Not a site.")
    L = _lc()
    if body.kind not in L.KINDS:
        raise HTTPException(status_code=400, detail="Not a kind of item.")
    who = caller.get("username") or ""
    await _audit(who, "lab_check_done", f"{body.kind} {netid or '-'} in {body.lab}",
                 {"round": body.round, "site": body.site, "note": L.clean_note(body.note)})

    def keep():
        _, _, _, conn, s, rec_path, _ = _context()
        _close(conn)
        rec = L.open_records(rec_path, write=True)
        try:
            return L.mark_done(rec, body.round, body.lab, netid, body.kind, body.site, by=who, note=body.note)
        finally:
            rec.close()
    try:
        row = await run_in_threadpool(keep)
    except L.CheckError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"status": "done", "done": row}


# -- PIs' names (fix 147) ---------------------------------------------------------------------
# The lab check's emails and the account request letters greet a PI by the
# name in nomad.toml [console.labs.check.names] ("Dear Dr. Ames,"), else the
# account's full name, else "Dear colleague,". Staff see each lab's PIs and
# how they are greeted; an administrator sets or takes out a name here, as
# `nomad lab check name NETID First Last [--remove] --apply` does: nomad's
# own edit (only that table changes, a copy of the file before it, never
# over someone else's edit meanwhile), in the audit log first.

NAME_BACKUPS = 20                      # copies of nomad.toml kept for name changes


def _names_module():
    try:
        from nomad import lab_check_names
        return lab_check_names
    except ImportError:
        raise HTTPException(status_code=503, detail="PIs' names come with nomad 1.36.0. Upgrade nomad in the "
                                                    "Console's environment and restart the Console.") from None


def _config_file():
    from nomad.console.app.services.roles import config_path
    return config_path()


def _writable(path) -> bool:
    import os
    return bool(path) and os.access(path, os.W_OK) and os.access(os.path.dirname(str(path)) or ".", os.W_OK)


def _pis(L, N, config, labs, s) -> list:
    written = N.written_names(config)
    pis = {}
    for lab in labs:
        for n in lab.leaders:
            pis.setdefault(n, []).append({"group": lab.group, "name": lab.name})
    out = []
    for n in sorted(pis):
        got, where = L.name_of(n, s)
        w = written.get(n)
        out.append({"netid": n, "labs": pis[n], "name": " ".join(x for x in got if x) if got else None,
                    "from": where, "written": N.say(w) if w else None, "greeting": L.greeting([n], s)})
    return out


@router.get("/names")
async def lab_check_names(caller: dict = Depends(_staff)):
    """Each lab's PIs (the labs the check would ask, whether it is on or
    not), their names and how the emails greet them; whether this caller
    may change them here."""
    N = _names_module()

    def work():
        L, config, report, conn, s, _, _ = _context()
        try:
            labs = L.labs(conn, config, report, s) if conn is not None else []
        finally:
            _close(conn)
        path = _config_file()
        return {"pis": _pis(L, N, config, labs, s), "unnamed": L.greeting([], s),
                "problems": [p for p in s.problems if "names" in p or "salutation" in p],
                "may_change": caller.get("role") == "admin" and _writable(path),
                "file": str(path) if path else None,
                "why_not": (None if caller.get("role") != "admin" or _writable(path)
                            else "The Console can't write nomad.toml here: use nomad lab check name on the hub.")}
    return await run_in_threadpool(work)


class PiName(BaseModel):
    netid: str = Field(..., max_length=64)
    name: str = Field("", max_length=120)
    remove: bool = False


@router.post("/name")
async def lab_check_name(body: PiName, caller: dict = Depends(require_admin)):
    """Set (or take out) a PI's name in nomad.toml [console.labs.check.names].
    Only for someone who leads a lab as the check sees it."""
    L = _lc()
    N = _names_module()
    netid = body.netid.strip().lower()
    if not _NETID.fullmatch(netid):
        raise HTTPException(status_code=400, detail=f"Not a {words()['username']}.")
    text = body.name.strip()
    if body.remove == bool(text):
        raise HTTPException(status_code=400, detail="A name, or remove.")
    val = None
    if not body.remove:
        kind, val = N.parse(text)
        if kind == "not a lab":
            raise HTTPException(status_code=400, detail="A person's name, e.g. Robin Ames. (A group that is not "
                                                        "a lab is left out with nomad lab hide.)")
        if kind != "name":
            raise HTTPException(status_code=400, detail=f"Not a name: {val}." if val
                                else "A person's name, e.g. Robin Ames.")
    path = _config_file()
    if path is None:
        raise HTTPException(status_code=409, detail="There is no nomad.toml here to write.")

    def leads():
        _, config, report, conn, s, _, _ = _context()
        try:
            return conn is not None and any(netid in lab.leaders for lab in L.labs(conn, config, report, s))
        finally:
            _close(conn)
    if not await run_in_threadpool(leads):
        raise HTTPException(status_code=400, detail=f"{netid} leads no lab the lab check knows.")
    who = caller.get("username") or ""
    await _audit(who, "lab_pi_name", netid, {"name": None if body.remove else N.say(val), "removed": body.remove})

    def keep():
        from nomad.config.edit import TomlEdit
        edit = TomlEdit(path)
        before = edit.data
        want = N.written_names(before)
        if body.remove:
            changes = N.set_names(edit, {}, remove=[netid])
            want.pop(netid, None)
        else:
            changes = N.set_names(edit, {netid: val})
            want[netid] = val
        backup = edit.save(N.check(before, want), tag="names", keep=NAME_BACKUPS) if changes else None
        return changes, backup
    try:
        changes, backup = await run_in_threadpool(keep)
    except PermissionError as exc:
        raise HTTPException(status_code=503, detail=f"The Console can't write {path} ({exc.strerror or exc}); "
                                                    "nothing changed.") from exc
    except ValueError as exc:            # written some other way, changed meanwhile, or wouldn't read back
        raise HTTPException(status_code=409, detail=f"{exc}; nothing changed.") from exc
    except OSError as exc:
        raise HTTPException(status_code=503, detail=f"Can't write {path} ({exc.strerror or exc}); "
                                                    "nothing changed.") from exc
    from nomad.config import load_config
    s = L.settings(load_config() or {}, None)
    return {"changes": changes, "backup": str(backup) if backup else None, "greeting": L.greeting([netid], s)}

