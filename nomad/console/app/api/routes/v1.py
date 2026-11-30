"""The read API: nomad's facts about sites, the caller, and the labs they lead.

    GET /api/v1/me      the caller's own work (there is no parameter naming
                        anyone: the session says who is asking)
    GET /api/v1/lab     the labs the caller leads or is a research assistant
                        of, each member by NetID; ?group= one of them, or,
                        for staff, any lab
    POST /api/v1/lab/assistant
                        a lab's PI or an administrator makes one of its
                        members its research assistant, or no longer
    GET /api/v1/lab/share
                        the share of each cluster of the labs the caller
                        leads or assists (fix 83, nomad 1.30.0): where the
                        lab's jobs ran, against everyone else, and who
                        waited for room; ?group= one of them, or, for staff,
                        the lab they name (staff must name one)
    GET /api/v1/sites   every site now and its jobs: aggregates, for anyone
                        signed in
    GET /api/v1/course  the courses the caller teaches this term, and the
                        courses to ask them about; ?group= one of them, or,
                        for staff, any course; ?brief=true only which
    POST /api/v1/course/answer
                        the caller says whether they teach a course this term
    GET /api/v1/machines
                        what each machine is (nomad.toml's [console.machines],
                        and storage servers' [console.storage] notes), for
                        the machines the caller may see named (fix 65)
    GET /api/v1/node    one node over a window (fix 101, nomad 1.41.0): its
                        readings and what happened on it; ?site= &node= and
                        ?from= &to= (or ?hours=, up to now). Staff see every
                        job on it and whose, and Slurm's reasons; anyone else
                        their own jobs, the others counted

For anyone but staff, nothing is given that would be one person's in
disguise: a site's job figures resting on too few people, a lab's totals
resting on fewer than MIN_PEOPLE members besides the PI asking (nomad leaves
them out and says so), and the reasons admins gave for unavailable nodes
(free text that can name people). Windows are fixed (WINDOWS), so two
answers a day apart can't be subtracted to isolate one day's jobs. Answers
can still be combined (two windows, two labs, a site and a lab) to come down
to one person: these figures are not anonymised, and what a PI may see of
each student is the institution's decision, not this API's.

A course's figures go to its instructors this term as nomad decides them
(nomad.toml, what faculty members said, then nomad's guess; nomad 1.12.4),
with each student unnamed unless the site's [console.courses] names says
otherwise; staff see each student by NetID (fix 61). Only one of a course group's faculty members can say whether they
teach it, and only for themselves; every answer goes to the audit log.

The answers are nomad's own (nomad.facts, nomad 1.10.0 or later, the same as
`nomad facts`): this file adds only who is asking and what they may see, so
the Console's pages, a widget on another site and an assistant answering
questions all get the same numbers. Each answer carries "api":
"nomad.facts/1"; fields are added over time, never silently changed.
"""
from __future__ import annotations

import json
import logging
import os
import re
import time

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from nomad.console.app.api.routes.branding import words
from nomad.console.app.services.access import require_user
from nomad.console.app.services.database import get_combined_db_path

router = APIRouter()
log = logging.getLogger(__name__)

STAFF = ("admin", "operator")
MIN_PEOPLE = 3
WINDOWS = (7, 30, 90, 365)          # days, for anyone but staff (/lab, /sites)


def _days(days: int, staff: bool) -> int:
    """Staff ask for any window; anyone else gets the smallest fixed one
    that covers what they asked for."""
    return days if staff else next((w for w in WINDOWS if w >= days), WINDOWS[-1])
# A lab's group as nomad.toml and the groups collector name it ("jsmith$").
_GROUP = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.$-]{0,63}")
CACHE_SECONDS = 60
_SITES_CACHE: dict = {}
# A lab's share (fix 83): a year of a cluster's node readings is some seconds'
# work, so an answer is kept for SHARE_CACHE_SECONDS (or until the database
# changes: the hub syncs every 20 minutes), and SHARE_AT_ONCE are worked out
# at a time.
SHARE_CACHE_SECONDS = 300
SHARE_AT_ONCE = 2
SHARE_NEED = ("A lab's share of the clusters comes with nomad 1.30.0. Upgrade nomad in the Console's "
              "environment and restart the Console.")
_SHARE_CACHE: dict = {}
_SHARE_SLOTS = None


def _facts():
    try:
        from nomad import facts
        return facts
    except ImportError:
        try:
            from nomad import __version__ as v
        except Exception:
            v = "unknown"
        raise HTTPException(status_code=503, detail=(
            f"This Console's nomad ({v}) has no facts: they come with nomad 1.10.0. "
            "Upgrade nomad in the Console's environment and restart the Console.")) from None


def _config() -> dict:
    from nomad.config import load_config
    return load_config() or {}


def _db():
    path = get_combined_db_path()
    if not os.path.exists(str(path)):
        raise HTTPException(status_code=503, detail="No nomad database here yet.")
    return path


def _with_conn(fn):
    """Run fn(facts, conn, path) off the event loop on a read-only connection."""
    facts = _facts()
    path = _db()

    def work():
        conn = facts.open_readonly(path)
        try:
            return fn(facts, conn, path)
        finally:
            conn.close()
    return run_in_threadpool(work)


@router.get("/me")
async def me(days: int = Query(30, ge=1, le=365), caller: dict = Depends(require_user)):
    """The caller's jobs over ``days``, running and waiting now, score and
    advice (as My Activity), and which labs they lead."""
    # NetIDs are stored in lower case; a password sign-in keeps what was typed.
    username = (caller.get("username") or "").strip().lower()

    def work(facts, conn, path):
        config = _config()
        data = facts.person(conn, username, days=days, config=config, db_path=path)
        leads = []
        if caller.get("role") not in STAFF:
            from nomad.config.access import access_from, members_lookup, workstation_tags
            acc = access_from(config, log=False)
            exists, _ = members_lookup(conn)
            leads = [{"group": g, "name": acc.lab_names.get(g) or g}
                     for g in acc.lab_groups(username, exists, workstation_tags(conn))]
        data["person"].update(role=caller.get("role"), leads=leads)
        return data
    return await _with_conn(work)


@router.get("/lab")
async def lab(days: int = Query(30, ge=1, le=365), group: str | None = Query(None, max_length=64),
              caller: dict = Depends(require_user)):
    """The labs the caller leads, each member by NetID (fix 46: staff and a
    lab's own PI see its students); ``group`` narrows to one of them. Staff
    may name any lab, and without ``group`` get every lab nomad.toml names."""
    if group is not None and not _GROUP.fullmatch(group):
        raise HTTPException(status_code=400, detail="Not a lab's group name.")
    staff = caller.get("role") in STAFF
    username = (caller.get("username") or "").strip().lower()

    def labs(facts, conn, config, **kw):
        # Each lab's condo nodes too (fix 68), as report.toml's condo reports
        # name them, with nomad 1.17.9 or later.
        import inspect
        try:
            takes = set(inspect.signature(facts.labs).parameters)
        except (TypeError, ValueError):
            takes = set()
        problem = None
        if "condos" in takes:
            from nomad.console.app.services.condos import load_settings
            settings, problem = load_settings()
            kw["condos"] = settings
        try:
            data = facts.labs(conn, config, names=True, **kw)
        except TypeError:                       # nomad before 1.14.8: totals only
            kw.pop("condos", None)
            data = facts.labs(conn, config, **kw)
        for lab in data.get("labs", ()):
            for c in lab.get("condos") or ():
                if not staff:
                    c.pop("owners", None)       # who owns it: the lab's PI knows; NetIDs for staff
        if staff and problem:
            # Why no lab shows its condo nodes: report.toml doesn't read (staff only: the
            # text can name a condo and its owner).
            data["condos_problem"] = problem
        return data

    def work(facts, conn, path):
        config = _config()
        if staff and group is not None:
            return labs(facts, conn, config, groups=[group], days=days)
        if staff:
            return labs(facts, conn, config, groups=_every_lab(conn, config), days=days)
        data = labs(facts, conn, config, netid=username, days=_days(days, staff),
                    min_others=MIN_PEOPLE)
        if group is not None:
            data["labs"] = [lab for lab in data["labs"] if lab["group"] == group]
            if not data["labs"]:
                raise HTTPException(status_code=403, detail="That is not a lab you lead.")
        return data

    def annotated(facts, conn, path):
        data = work(facts, conn, path)
        _assistants_of_labs(data, conn, _config(), caller.get("role"), username)
        _tries_of_labs(data, conn)
        return data
    return await _with_conn(annotated)


def _tries_of_labs(data: dict, conn) -> None:
    """Each lab's own workstations: whether its licensed programs run on them
    (fix 141, nomad 1.59.0's nomad licenses tries). On the lab's page only:
    no email to its people."""
    try:
        from nomad.console.app.api.routes.licenses import tries_shown
    except ImportError:
        return
    for lab in data.get("labs", ()):
        names = {str(w.get("name") or "").split(".")[0].lower() for w in lab.get("workstations") or ()}
        names.discard("")
        if names:
            try:
                lab["license_tries"] = tries_shown(conn, machines=names)
            except Exception:              # noqa: BLE001 -- an older or busy database: the card without it
                lab["license_tries"] = []


@router.get("/lab/share")
async def lab_share(days: int = Query(30, ge=1, le=365), group: str | None = Query(None, max_length=64),
                    caller: dict = Depends(require_user)):
    """The share of each cluster of the labs the caller leads or is a research
    assistant of (``group``: one of them); staff name the lab (``group``) and
    see every figure. For anyone else, figures about people outside the lab
    resting on fewer than MIN_PEOPLE of them are left out (nomad does it and
    says so), and the window is one of WINDOWS."""
    import asyncio
    global _SHARE_SLOTS
    if group is not None and not _GROUP.fullmatch(group):
        raise HTTPException(status_code=400, detail="Not a lab's group name.")
    staff = caller.get("role") in STAFF
    if staff and group is None:
        raise HTTPException(status_code=400, detail="Name the lab (group=).")
    username = (caller.get("username") or "").strip().lower()
    facts = _facts()
    if not hasattr(facts, "share"):
        raise HTTPException(status_code=503, detail=SHARE_NEED)
    days = _days(days, staff)
    path = _db()
    key = (_db_identity(path), "staff" if staff else username, group if staff else None, days)
    hit = _SHARE_CACHE.get(key)
    if hit is None or time.monotonic() - hit[0] >= SHARE_CACHE_SECONDS:
        if _SHARE_SLOTS is None:
            _SHARE_SLOTS = asyncio.Semaphore(SHARE_AT_ONCE)
        async with _SHARE_SLOTS:
            hit = _SHARE_CACHE.get(key)              # worked out meanwhile
            if hit is None or time.monotonic() - hit[0] >= SHARE_CACHE_SECONDS:
                def work(facts, conn, path):
                    from nomad.console.app.services.condos import load_settings
                    settings, problem = load_settings()
                    config = _config()
                    if staff:
                        data = facts.share(conn, config, groups=[group], days=days, condos=settings)
                    else:
                        data = facts.share(conn, config, username, days=days, condos=settings,
                                           min_others=MIN_PEOPLE)
                    if staff and problem:
                        # Why no lab has a condo of its own: report.toml doesn't read (staff only:
                        # the text can name a condo and its owner).
                        data["condos_problem"] = problem
                    return data
                data = await _with_conn(work)
                hit = (time.monotonic(), data)
                _SHARE_CACHE[key] = hit
                while len(_SHARE_CACHE) > 32:
                    _SHARE_CACHE.pop(next(iter(_SHARE_CACHE)))
    data = hit[1]
    if not staff and group is not None:
        labs = [lab for lab in data["labs"] if lab["group"] == group]
        if not labs:
            raise HTTPException(status_code=403, detail="That is not a lab you lead.")
        data = {**data, "labs": labs}
    return data


def _assistants_of_labs(data: dict, conn, config: dict, role, username: str) -> None:
    """Each lab's research assistants (fix 59, nomad 1.17.5): who they are,
    each member's row marked, whether the caller is the lab's PI or one of
    its assistants ("as"), and whether they may change who is one (the PI
    and administrators: "can_set_assistants"). Entries for people no longer
    in the lab ("assistants_lapsed") go only to those who may change them."""
    from nomad.config.access import access_from, members_lookup, workstation_tags
    acc = access_from(config, log=False)
    supported = hasattr(acc, "assistants") and hasattr(acc, "leaders")
    writes = supported and _assistant_writer() is not None
    led: set = set()
    people_here: set = set()
    admins_here: set = set()
    if role in STAFF:
        # For staff's View as buttons: who has an account here, and who is an
        # administrator (seeing everything already, never viewed as).
        from nomad.console.app.api.routes.auth import _load_users
        from nomad.console.app.services import roles
        users = _load_users()
        named = roles.named()
        people_here = {n.lower() for n in users} | set(named)
        if role == "admin":
            # For the admin-only View as buttons; who is an administrator is
            # for administrators (Settings > People), not operators.
            admins_here = {n.lower() for n, rec in users.items() if roles.effective(n, rec)[0] == "admin"}
            admins_here |= {n for n, r in named.items() if r == "admin"}
    if role not in STAFF:
        exists, _ = members_lookup(conn)
        led = set(acc.lab_groups(username, exists, workstation_tags(conn)))
    for lab in data.get("labs") or ():
        g = lab.get("group")
        listed = list(acc.assistants.get(g, ())) if supported else []
        each = lab.get("each")
        # NetIDs in lower case on both sides (the groups data keeps what the
        # directory says).
        members = {(r.get("user") or "").lower() for r in each} if each is not None else None
        if role not in STAFF:
            lab["as"] = "pi" if g in led else "assistant"
        may = writes and (role == "admin" or (role not in STAFF and g in led))
        lab["can_set_assistants"] = bool(may)
        lab["assistants_supported"] = supported
        if role in STAFF and supported:
            # Who leads it, for staff (fix 60: View as its PI): none for a
            # class this term (no lab to see), and only people there are --
            # a member, someone who has signed in, someone nomad.toml names.
            known = (members or set()) | people_here
            lab["leaders"] = sorted(n for n in acc.leaders(g) if n in known) \
                if not hasattr(acc, "lab_now") or acc.lab_now(g) else []
        if members is None:
            lab["assistants"] = []
            continue
        lab["assistants"] = sorted(n for n in listed if n in members)
        if may:
            lab["assistants_lapsed"] = sorted(n for n in listed if n not in members)
        mark = set(lab["assistants"])
        leaders = acc.leaders(g) if supported else set()
        for r in each:
            who = (r.get("user") or "").lower()
            r["assistant"] = who in mark
            r["leads"] = who in leaders           # never offered as an assistant
            if role == "admin":
                r["admin"] = who in admins_here   # no View as: sees everything already


def _assistant_writer():
    """nomad's own editing of [console.labs.assistants] (nomad 1.17.5), or
    None when this Console's nomad is older."""
    try:
        from nomad.config.labs import check_assistant, set_assistant
    except ImportError:
        return None
    return set_assistant, check_assistant


class LabAssistant(BaseModel):
    group: str = Field(..., max_length=64)
    netid: str = Field(..., max_length=64)
    assistant: bool


_NETID = re.compile(r"[a-z0-9_][a-z0-9._-]{0,63}")
BACKUPS = 20


@router.post("/lab/assistant")
async def lab_assistant(body: LabAssistant, caller: dict = Depends(require_user)):
    """One of a lab's members is its research assistant (``assistant``
    true), or no longer (fix 59). A research assistant sees the lab as its
    PI does -- its members one by one, its machines and storage -- while
    they are one of its members. Only the lab's PI (who leads it by nomad's
    rules) and administrators: operators change no settings, and an
    assistant makes no one else one. Written to nomad.toml's
    [console.labs.assistants] by nomad's own code, as `nomad lab assistant`
    does (a backup first; refused if the file changed meanwhile), once the
    audit log has it."""
    if not _GROUP.fullmatch(body.group):
        raise HTTPException(status_code=400, detail="Not a lab's group name.")
    netid = body.netid.strip().lower()
    if not _NETID.fullmatch(netid):
        raise HTTPException(status_code=400, detail=f"Not a {words()['username']}.")
    role = caller.get("role")
    admin = role == "admin"
    if role == "operator":
        raise HTTPException(status_code=403, detail=(
            "Operators change no settings: the lab's PI or an administrator can."))
    who = caller.get("username") or ""
    username = who.strip().lower()
    from nomad.console.app.services.access import config_problem
    if await run_in_threadpool(config_problem) is not None:
        raise HTTPException(status_code=409, detail=(
            "nomad.toml can't be read just now, so no lab can be changed; nothing changed."))

    def allowed(facts, conn, path):
        from nomad.config.access import access_from, members_lookup, workstation_tags
        config = _config()
        acc = access_from(config, log=False)
        exists, members_of = members_lookup(conn)
        if not admin:
            if body.group not in acc.lab_groups(username, exists, workstation_tags(conn)):
                raise HTTPException(status_code=403, detail="That is not a lab you lead.")
        elif body.assistant:
            # A lab by nomad's rules, and one this term: not any group with
            # members ("faculty"), nor a class, whose students an entry would
            # show one by one the term it is a lab again.
            if body.group not in _every_lab(conn, config):
                raise HTTPException(status_code=409, detail=(
                    f"{body.group} is not a lab by nomad's rules: research assistants are for labs."))
            if hasattr(acc, "lab_now") and not acc.lab_now(body.group):
                raise HTTPException(status_code=409, detail=(
                    f"{body.group} is a course this term, a class rather than a lab: it has no "
                    "research assistants."))
        members = {(u or "").strip().lower() for u in members_of(body.group)}
        if body.assistant and netid not in members:
            raise HTTPException(status_code=400, detail=(
                f"{netid} isn't one of {body.group}'s members now: only a member can be its "
                "research assistant."))
        leaders = acc.leaders(body.group) if hasattr(acc, "leaders") else {username}
        if body.assistant and (netid == username or netid in leaders):
            raise HTTPException(status_code=400, detail=(
                "They lead this lab: they see it already." if netid != username
                else "You lead this lab: you see it already."))
        return True
    await _with_conn(allowed)
    # Asked only once the caller may: the version is nobody else's business.
    tools = _assistant_writer()
    if tools is None:
        raise HTTPException(status_code=503, detail=(
            "Research assistants need nomad 1.17.5 or later where the Console runs; nothing changed."))
    set_assistant, check_assistant = tools

    from nomad.console.app.api.routes.auth import _ROLES_LOCK
    from nomad.console.app.models.activity import log_action
    target = f"{netid} in {body.group}"
    async with _ROLES_LOCK:                   # one nomad.toml change at a time
        # Recorded first: no one is given a lab's people without it.
        try:
            # In a staff member's PI view (fix 67): said so, as the lab's PI.
            await log_action(who, "lab_assistant", target,
                             json.dumps({"assistant": body.assistant,
                                         **({"pi_view": True} if caller.get("pi_view") else {})}))
        except Exception as e:
            log.error("lab assistant not changed, the audit log could not be written: %s", e)
            raise HTTPException(status_code=503, detail=(
                "The audit log can't be written just now, so nothing changed."))
        try:
            written = await run_in_threadpool(_write_assistant, set_assistant, check_assistant,
                                              body.group, netid, not body.assistant)
        except Exception as exc:
            # The audit log says it didn't happen, whatever went wrong.
            known = isinstance(exc, HTTPException)
            why = exc.detail if known else f"{type(exc).__name__}: {exc}"
            try:
                await log_action(who, "lab_assistant_failed", target,
                                 json.dumps({"assistant": body.assistant, "why": why}))
            except Exception:
                pass
            if not known:
                log.exception("lab assistant not changed")
                raise HTTPException(status_code=500, detail=(
                    "nomad.toml couldn't be changed; nothing changed.")) from exc
            if not admin:
                # Paths and other labs' entries are for staff (fix 58's rule).
                raise HTTPException(status_code=exc.status_code, detail=(
                    "nomad.toml can't take this change just now; nothing changed (the Console's "
                    "administrators see why in the audit log).")) from exc
            raise
    out = {"status": "updated" if written["changes"] else "unchanged",
           "group": body.group, "netid": netid, "assistant": body.assistant,
           "note": "applies at the next click (search within half a minute)"}
    if admin:
        out.update(file=written["path"], backup=written["backup"])
    return out


def _write_assistant(set_assistant, check_assistant, group: str, netid: str, remove: bool) -> dict:
    """The change in nomad.toml (blocking: a lock, a file write). HTTPException
    when it can't be done; nothing changed then."""
    from nomad.config import find_config
    from nomad.config.edit import TomlEdit
    from nomad.config.labs import LabError
    p = find_config()
    if p is None:
        raise HTTPException(status_code=409, detail="There is no nomad.toml here to write.")
    try:
        edit = TomlEdit(p)
        before = edit.data
        changes = set_assistant(edit, group, netid, remove=remove)
        backup = None
        if changes:
            backup = edit.save(check_assistant(before, group, netid, remove), tag="assistant",
                               keep=BACKUPS)
    except LabError as exc:
        raise HTTPException(status_code=409, detail=f"{exc}; nothing changed.") from exc
    except PermissionError as exc:
        raise HTTPException(status_code=503, detail=(
            f"The Console can't write {p} ({exc.strerror or exc}): its account needs to write the "
            "file and its folder; nothing changed.")) from exc
    except ValueError as exc:            # changed meanwhile, unreadable, or wouldn't read back
        raise HTTPException(status_code=409, detail=f"{exc}; nothing changed.") from exc
    except OSError as exc:
        raise HTTPException(status_code=503, detail=f"Can't write {p} ({exc.strerror or exc}); "
                                                    "nothing changed.") from exc
    return {"path": str(p), "backup": str(backup) if backup else None, "changes": changes}


def _every_lab(conn, config) -> list:
    """Every lab by nomad's rules, for staff: the labs nomad.toml names (its
    resources, names and leads), the groups ``group_pattern`` makes labs of
    (named for a NetID, with members), and the groups the workstation
    collectors tag machines with lately; never one [console.labs] not_labs
    lists (nomad 1.17.10: a service account's group, a mistyped one)."""
    from datetime import datetime

    from nomad.config.access import TAG_WINDOW, access_from, members_lookup
    from nomad.config.courses import group_names
    acc = access_from(config, log=False)
    every = (set(acc.resources) | set(acc.lab_names)
             | {g for groups in acc.leads.values() for g in groups})
    pattern = acc.group_pattern or ""
    if "{netid}" in pattern:
        head, _, tail = pattern.partition("{netid}")
        named = re.compile(re.escape(head) + r"[A-Za-z0-9._-]+" + re.escape(tail))
        exists, _members = members_lookup(conn)
        every |= {g for g in group_names(conn) if named.fullmatch(g) and exists(g)}
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(workstation_state)")}
        if {"department", "timestamp"} <= cols:
            since = (datetime.now() - TAG_WINDOW).isoformat()
            every |= {d.strip() for (d,) in conn.execute(
                "SELECT DISTINCT department FROM workstation_state WHERE timestamp >= ?", (since,))
                if isinstance(d, str) and d.strip()}
    except Exception:
        pass
    return sorted(every - set(getattr(acc, "not_labs", ()) or ()))


def _db_identity(path) -> tuple:
    try:
        st = os.stat(path)
        return (os.path.realpath(path), st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(path),)


@router.get("/sites")
async def sites(days: int = Query(30, ge=1, le=365), caller: dict = Depends(require_user)):
    """Every site now, and its jobs over ``days``. Aggregates only: one
    answer for staff (with node reasons) and one for everyone else, each kept
    for a minute or until the database changes (the hub syncs every 20
    minutes)."""
    staff = caller.get("role") in STAFF
    days = _days(days, staff)
    key = (_db_identity(_db()), days, staff)
    hit = _SITES_CACHE.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]

    def work(facts, conn, path):
        return facts.sites(conn, days=days, config=_config(), reasons=staff,
                           min_people=0 if staff else MIN_PEOPLE)
    data = await _with_conn(work)
    _SITES_CACHE[key] = (time.monotonic(), data)
    while len(_SITES_CACHE) > 8:
        _SITES_CACHE.pop(next(iter(_SITES_CACHE)))
    return data


# ── Courses ──

_COURSE_CACHE: dict = {}


def _need_courses(facts):
    if not hasattr(facts, "questions"):
        try:
            from nomad import __version__ as v
        except Exception:
            v = "unknown"
        raise HTTPException(status_code=503, detail=(
            f"This Console's nomad ({v}) can't ask instructors about their courses: that "
            "comes with nomad 1.12.4. Upgrade nomad in the Console's environment and "
            "restart the Console."))


def _answers_file(path):
    from nomad.config import course_answers
    return course_answers.path_beside(path)


def _said(path, term) -> tuple[dict, bool]:
    """What faculty members said this term, and whether the file could be
    read (when it can't, nobody's answer counts -- said on the page)."""
    from nomad.config import course_answers
    try:
        return course_answers.load(_answers_file(path), term), True
    except course_answers.AnswersError as e:
        log.warning("course answers: %s", e)
        return {}, False


def _file_stamp(path) -> tuple:
    try:
        st = os.stat(path)
        return (str(path), st.st_mtime_ns, st.st_size)
    except (OSError, TypeError):
        return ()


def _config_stamp() -> tuple:
    try:
        from nomad.config import find_config
        return _file_stamp(find_config())
    except Exception:
        return ()


def _courses_on(config):
    from nomad.config.courses import courses_from
    c = courses_from(config)
    return c, c.start().isoformat()


def _guarded(fn):
    """fn(facts, conn, path), with nomad's own failures (a table it can't
    read, say) answered as 503 and logged, not as a bare 500."""
    def work(facts, conn, path):
        try:
            return fn(facts, conn, path)
        except HTTPException:
            raise
        except Exception:
            log.exception("courses: nomad could not answer")
            raise HTTPException(status_code=503, detail=(
                "Courses could not be read right now. If it keeps happening, tell support."))
    return work


async def _course_answer(username: str, staff: bool, group: str | None, brief: bool) -> dict:
    """The answer for one caller, kept for a minute or until the database,
    the answers or nomad.toml change."""
    path = _db()
    key = (_db_identity(path), _file_stamp(_answers_file(path)), _config_stamp(),
           username, staff, group, brief)
    hit = _COURSE_CACHE.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]

    def work(facts, conn, path):
        config = _config()
        c, term = _courses_on(config)
        if not c.enabled:
            return {"enabled": False, "courses": [], "questions": [], "teaches": [],
                    "notes": ["Courses are off: nomad.toml has no [console.courses]."]}
        said, readable = _said(path, term)
        if brief:
            if hasattr(facts, "teaches"):
                # nomad 1.12.5: as facts.courses decides (groups and environments).
                teaches = facts.teaches(conn, config, username, said)
            else:
                from datetime import datetime

                from nomad.config.access import members_lookup
                from nomad.config.courses import courses_of, group_names
                from nomad.facts.courses import Activity
                since = datetime.combine(c.start(), datetime.min.time())
                _, members_of = members_lookup(conn)
                activity = Activity(conn, since, members_of, c)
                teaches = courses_of(c, username, group_names(conn), members_of,
                                     activity.faculty, said, term)
            return {"enabled": True, "term_start": term, "teaches": teaches,
                    "questions": len(facts.questions(conn, config, username, said)),
                    "staff": staff}
        if group is not None:                       # staff only (see course())
            # Staff see each student by NetID (fix 61): they see everyone's
            # work by name anyway; [console.courses] names is for instructors.
            import inspect
            named = "names" in inspect.signature(facts.courses).parameters   # nomad 1.12.4
            data = (facts.courses(conn, config, groups=[group], answers=said, names=True) if named
                    else facts.courses(conn, config, groups=[group], answers=said))

        else:
            data = facts.courses(conn, config, netid=username, answers=said)
            data["questions"] = facts.questions(conn, config, username, said)
            if staff and hasattr(facts, "every_course"):
                data["course_groups"] = facts.every_course(conn, config)
            elif staff:
                from nomad.config.courses import course_groups, group_names
                data["course_groups"] = [{"group": g, "name": c.label(g)}
                                         for g in course_groups(c, group_names(conn))]
        data["enabled"] = True
        data["answers_readable"] = readable
        return data
    data = await _with_conn(_guarded(work))
    _COURSE_CACHE[key] = (time.monotonic(), data)
    while len(_COURSE_CACHE) > 64:
        _COURSE_CACHE.pop(next(iter(_COURSE_CACHE)))
    return data


@router.get("/course")
async def course(group: str | None = Query(None, max_length=64), brief: bool = Query(False),
                 caller: dict = Depends(require_user)):
    """The courses the caller teaches this term, with each one's figures,
    and the courses to ask them about (``questions``). ``group``: one course
    -- for anyone but staff, one they teach. ``brief``: only which courses
    and how many questions (for the sidebar). Staff also get every course
    group (``course_groups``) to choose from."""
    if group is not None and not _GROUP.fullmatch(group):
        raise HTTPException(status_code=400, detail="Not a course group's name.")
    _need_courses(_facts())
    staff = caller.get("role") in STAFF
    username = (caller.get("username") or "").strip().lower()
    if group is not None and not staff:
        # One of the caller's own courses, from their whole answer.
        data = await _course_answer(username, staff, None, False)
        mine = [x for x in data.get("courses", []) if x.get("group") == group]
        if not mine:
            raise HTTPException(status_code=403, detail="That is not a course you teach this term.")
        return {**data, "courses": mine}
    data = await _course_answer(username, staff, group, brief)
    if group is not None and caller.get("role") == "admin":
        data = {**data, "admins": _admins_among(data)}
    return data


def _admins_among(data: dict) -> list:
    """The administrators among a course's instructors and students, for an
    administrator's View as buttons (none for them: they see everything
    already). Who is an administrator is for administrators only."""
    from nomad.console.app.api.routes.auth import _load_users
    from nomad.console.app.services import roles
    people = {n.lower() for c in data.get("courses", []) for n in (c.get("instructors") or [])}
    people |= {(r.get("user") or "").lower() for c in data.get("courses", [])
               for r in (c.get("each_student") or [])}
    users = _load_users()
    admins = {n.lower() for n, rec in users.items() if roles.effective(n, rec)[0] == "admin"}
    admins |= {n for n, r in roles.named().items() if r == "admin"}
    return sorted(people & admins)


class CourseAnswer(BaseModel):
    group: str = Field(max_length=64)
    teaches: bool | None                 # required; null: forget what I said


@router.post("/course/answer")
async def course_answer(body: CourseAnswer, caller: dict = Depends(require_user)):
    """The caller says whether they teach ``group`` this term (``teaches``
    null: forget it). Only one of the course group's faculty members can
    answer, and only for themselves (nomad's may_answer); nomad.toml's
    decisions still win over it."""
    if not _GROUP.fullmatch(body.group):
        raise HTTPException(status_code=400, detail="Not a course group's name.")
    _need_courses(_facts())
    who = caller.get("username") or ""              # as the audit log shows the account
    username = who.strip().lower()

    def check(facts, conn, path):
        config = _config()
        _, term = _courses_on(config)
        ok, why = facts.may_answer(conn, config, username, body.group)
        if not ok:
            raise HTTPException(status_code=403, detail=f"You can't answer for this course: {why}.")
        return term
    term = await _with_conn(_guarded(check))
    details = {"netid": username, "teaches": body.teaches, "term": term}
    # Recorded only once the audit log has it.
    from nomad.console.app.models.activity import log_action
    try:
        await log_action(who, "course_answer", body.group, json.dumps(details))
    except Exception as e:
        log.error("course answer not recorded, the audit log could not be written: %s", e)
        raise HTTPException(status_code=503,
                            detail="Your answer could not be saved; try again later.") from None

    def save(facts, conn, path):
        from nomad.config import course_answers
        try:
            course_answers.record(_answers_file(path), term, body.group, username, body.teaches)
        except (course_answers.AnswersError, OSError) as e:
            log.error("course answers: %s", e)
            return None
        # Saved: the answer stands even if the questions can't be re-read
        # now (the page asks again).
        try:
            said, _ = _said(path, term)
            return {"saved": True, "questions": facts.questions(conn, _config(), username, said)}
        except Exception:
            log.exception("courses: answer saved, questions could not be read")
            return {"saved": True, "questions": None}
    data = await _with_conn(_guarded(save))
    if data is None:
        try:
            await log_action(who, "course_answer_failed", body.group, json.dumps(details))
        except Exception:
            pass
        raise HTTPException(status_code=503, detail="Your answer could not be saved; tell support.")
    _COURSE_CACHE.clear()
    return data


# -- What each machine is (fix 65) ------------------------------------------------------

def _notes(acc) -> dict:
    """{machine (lower case): what it is}, before nomad 1.17.7: the storage
    servers' [console.storage] notes (under address and name)."""
    out = {}
    for server, (shown, note) in (getattr(acc, "servers", None) or {}).items():
        if note:
            out[str(server).lower()] = note
            if shown:
                out[str(shown).lower()] = note
    return out


# ── One node over a window (fix 101) ──

NODE_NEED = ("A node's timeline comes with nomad 1.41.0. Upgrade nomad in the Console's environment "
             "and restart the Console.")
NODE_CACHE_SECONDS = 60
_NODE_CACHE: dict = {}
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def _when_param(value: str | None, what: str):
    from datetime import datetime
    if value is None:
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "")[:19])
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{what} is not a date and time (2026-11-10T14:00).") from None


@router.get("/node")
async def node_timeline(site: str = Query(..., max_length=64), node: str = Query(..., max_length=64),
               hours: float = Query(24, gt=0, le=92 * 24), since: str | None = Query(None, alias="from"),
               until: str | None = Query(None, alias="to"), caller: dict = Depends(require_user)):
    """The node's readings and what happened on it over the window (nomad's
    nomad.facts.node, as `nomad facts node`): staff see everything; anyone
    else their own jobs (the others counted) and no reasons or alerts, which
    are free text that can name people."""
    from datetime import datetime, timedelta
    if not (_NAME.fullmatch(site) and _NAME.fullmatch(node)):
        raise HTTPException(status_code=400, detail="Not a site's or a node's name.")
    facts = _facts()
    if not hasattr(facts, "node"):
        raise HTTPException(status_code=503, detail=NODE_NEED)
    staff = caller.get("role") in STAFF
    username = (caller.get("username") or "").strip().lower()
    now = datetime.now().replace(second=0, microsecond=0)
    end = _when_param(until, "to") or now
    start = _when_param(since, "from") or end - timedelta(hours=hours)
    key = (_db_identity(_db()), site, node, start, end, staff, None if staff else username)
    hit = _NODE_CACHE.get(key)
    if hit and time.monotonic() - hit[0] < NODE_CACHE_SECONDS:
        return hit[1]

    def work(facts, conn, path):
        try:
            return facts.node(conn, site, node, start, end, staff=staff, user=None if staff else username,
                              config=_config())
        except facts.NodeFactsError as exc:
            status = 404 if str(exc).startswith("no readings") else 400
            raise HTTPException(status_code=status, detail=str(exc)) from None
    data = await _with_conn(work)
    _NODE_CACHE[key] = (time.monotonic(), data)
    while len(_NODE_CACHE) > 32:
        _NODE_CACHE.pop(next(iter(_NODE_CACHE)))
    return data


@router.get("/machines")
async def machines(caller: dict = Depends(require_user)):
    """What each machine is, as nomad.toml says ([console.machines], nomad
    1.17.7; storage servers' [console.storage] notes before then), for the
    machines the caller sees named -- nomad's rule (nomad.facts.machines):
    staff every one; anyone else the sites, storage servers and nodes, and
    their labs' own machines. The Console shows each beside the name."""
    from nomad.console.app.services.access import lab_scope
    from nomad.config.access import access_from
    staff = caller.get("role") in STAFF
    config = _config()
    acc = access_from(config, log=False)
    try:
        from nomad.facts.machines import visible
    except ImportError:                       # nomad before 1.17.7: storage servers' notes only
        return {"notes": _notes(acc)}
    if staff:
        return {"notes": visible(None, acc, None, config)}
    if not acc.notes():
        return {"notes": {}}
    scope = await lab_scope(caller) or {}
    mine = {*(scope.get("workstations") or ()), *(scope.get("storage") or ())}

    def work(facts, conn, path):
        return {"notes": visible(conn, acc, mine, config)}
    try:
        return await _with_conn(work)
    except Exception as exc:                  # no database yet, or a busy one: what nomad.toml alone says
        if isinstance(exc, HTTPException) and exc.status_code not in (503,):
            raise
        log.warning("machine notes without the database: %s", exc)
        return {"notes": visible(None, acc, mine, config)}
