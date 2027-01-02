"""Who holds each storage server's space (fix 49), from nomad's storage_use
collector (nomad 1.16).

Two routers:

* /api/diagnostics/storage-use/... -- Diagnostics > Storage: every server's
  paths, who holds the most there, and their folders. Operators and admins
  see every server. A PI sees, in full, only a server that is their labs'
  own: listed by their labs as a whole server ([console.labs] storage, not
  "server:/export"), by no other lab, and not a copy of a server they
  couldn't see. Anyone else is refused.
* /api/storage/... -- people's own pages: My Activity's storage (the caller
  alone), and My Lab's (the members of the labs the caller leads, on any
  server, with their folders). The only parameter naming someone is
  user_name on lab/folders: the caller, or one of their labs' members.
* The same folders in more than one place (1.90.0): /api/storage/me/copies
  (the caller's own places), /api/storage/lab/copies (the places their labs'
  people own) and /api/diagnostics/storage-use/copies (every one, staff).

Every path's owner table is worked out once per database version and period
and shared; each answer takes the rows its caller may see. Every answer says
what time its figures are for (as_of, compared_with, the scans' dates); the
period of the change is 7, 30 or 90 days.
"""
import logging
import sqlite3

from fastapi import APIRouter, Depends, HTTPException, Query
from starlette.concurrency import run_in_threadpool

from nomad.console.app.services import storage_use as svc
from nomad.console.app.services.access import lab_scope, require_user
from nomad.console.app.services.answers import kept
from nomad.console.app.services.database import get_combined_db_path

log = logging.getLogger(__name__)

diag_router = APIRouter()
mine_router = APIRouter()

NOT_YOURS = "Available to operators and administrators, and to a PI for their lab's own storage server"
NOT_YET = {"available": False,
           "message": "Who holds each server's space needs nomad 1.16 or later where the Console runs."}


class Unreadable(Exception):
    """The database couldn't be read: the answer is a message."""

    def __init__(self, answer: dict):
        super().__init__(answer.get("error"))
        self.answer = answer


def _days(days: int) -> int:
    if days not in svc.PERIODS:
        raise HTTPException(status_code=422, detail="days is 7, 30 or 90")
    return days


def _kind(kind: str) -> str:
    if kind not in svc.KINDS:
        raise HTTPException(status_code=422, detail="kind is user, group or project")
    return kind


async def _answer(key: tuple, compute):
    db = get_combined_db_path()
    try:
        return await kept(("storage_use",) + key, lambda: compute(db), paths=[db])
    except FileNotFoundError:
        raise Unreadable({"error": "No combined database yet: nothing synced from the sites."}) from None
    except sqlite3.Error as e:
        log.warning("storage_use: %s", e)
        raise Unreadable({"error": "The storage readings couldn't be read just now (the database is busy "
                                   "or being rebuilt). Try again in a minute."}) from None


async def _meta() -> dict:
    return await _answer(("servers",), svc.servers)


async def _table(server, path, kind, days) -> dict:
    return await _answer(("table", server, path, kind, days),
                         lambda db: svc.table(db, server, path, kind, days))


async def _jobs() -> dict:
    return await _answer(("last_jobs",), svc.last_jobs)


def _whole(scope: dict, meta: dict) -> set:
    """The servers a PI sees in full: their labs' own, whole, and not a copy
    of one they couldn't see."""
    own = set(scope.get("storage_whole") or ())
    return {s["server"] for s in meta.get("servers", [])
            if s["server"] in own and (not s.get("copy_of") or s["copy_of"] in own)}


async def _allowed(caller: dict, meta: dict, server: str | None = None) -> set | None:
    """None: every server (staff). Else the servers the caller sees in full;
    403 when they lead no lab, or server isn't one of them."""
    scope = await lab_scope(caller)
    if scope is None:
        return None
    if not scope["labs"]:
        raise HTTPException(status_code=403, detail=NOT_YOURS)
    allowed = _whole(scope, meta)
    if server is not None and server not in allowed:
        raise HTTPException(status_code=403, detail=NOT_YOURS)
    return allowed


def _with_jobs(rows, jobs) -> list:
    return [dict(r, last_job=jobs.get(r["name"]) if r["named"] else None) for r in rows]


# -- Diagnostics > Storage --------------------------------------------------------------

@diag_router.get("/servers")
async def storage_servers(caller: dict = Depends(require_user)):
    """Every server's paths, as their latest readings say (a PI: their labs' own)."""
    scope = await lab_scope(caller)
    if scope is not None and not scope["labs"]:
        raise HTTPException(status_code=403, detail=NOT_YOURS)
    if not svc.available():
        return dict(NOT_YET, servers=[])
    try:
        meta = await _meta()
    except Unreadable as e:
        return e.answer
    if scope is None:
        return meta
    allowed = _whole(scope, meta)
    return dict(meta, servers=[s for s in meta["servers"] if s["server"] in allowed])


@diag_router.get("/holders")
async def storage_holders(server: str, path: str, kind: str = "user", days: int = 30,
                          caller: dict = Depends(require_user)):
    """Who holds a path's space, largest first: used, the change over days,
    quota, what the scans found old, last job."""
    kind, days = _kind(kind), _days(days)
    if not svc.available():
        await _allowed_or_403_without_data(caller)
        return dict(NOT_YET, rows=[])
    try:
        meta = await _meta()
        await _allowed(caller, meta, server)
        t = await _table(server, path, kind, days)
        jobs = await _jobs() if kind == "user" else {}
    except Unreadable as e:
        return e.answer
    s = next((x for x in meta["servers"] if x["server"] == server), {})
    p = next((x for x in s.get("paths", []) if x["path"] == path), {})
    return dict(t, rows=_with_jobs(t["rows"], jobs), copy_of=p.get("copy_of", s.get("copy_of")),
                copy_of_path=p.get("copy_of_path"), covers=p.get("covers"))


async def _allowed_or_403_without_data(caller: dict) -> None:
    """With no storage readings to check against: staff, or a PI."""
    scope = await lab_scope(caller)
    if scope is not None and not scope["labs"]:
        raise HTTPException(status_code=403, detail=NOT_YOURS)


@diag_router.get("/folders")
async def storage_folders(server: str, path: str, name: str, caller: dict = Depends(require_user)):
    """One owner's top folders on a path and the folders inside them."""
    if not svc.available():
        await _allowed_or_403_without_data(caller)
        return dict(NOT_YET, tops=[])
    try:
        meta = await _meta()
        await _allowed(caller, meta, server)
        return await _answer(("folders", server, path, name), lambda db: svc.folders(db, server, path, name))
    except Unreadable as e:
        return e.answer


@diag_router.get("/backups")
async def storage_backups(days: int = Query(14, ge=1, le=60), caller: dict = Depends(require_user)):
    """Backups another tool makes (1.79.0): each system's nights, whom each
    started, who has a result, what was copied, who has a problem or left
    no result. Operators and administrators: it names people."""
    if await lab_scope(caller) is not None:
        raise HTTPException(status_code=403, detail="Available to operators and administrators")
    if not svc.available():
        return dict(NOT_YET, systems=[], nights=[])
    try:
        return await _answer(("backup_nights", days), lambda db: svc.backup_nights(db, days))
    except Unreadable as e:
        return dict(e.answer, systems=[], nights=[])


# -- My Activity, My Lab ----------------------------------------------------------------

async def _people(names, days) -> tuple[dict, list]:
    meta = await _meta()
    jobs = await _jobs()
    tables = {}
    for s in meta.get("servers", []):
        for p in s["paths"]:
            tables[(s["server"], p["path"])] = await _table(s["server"], p["path"], "user", days)
    return meta, svc.gather(meta, tables, names, jobs)


@mine_router.get("/me")
async def storage_me(days: int = 30, caller: dict = Depends(require_user)):
    """The caller's own space on every server, and their folders' figures;
    and the backups another tool makes of their folders (1.79.0)."""
    days = _days(days)
    me = caller.get("username") or ""
    if not svc.available():
        return dict(NOT_YET, me=None)
    try:
        _, found = await _people([me], days)
        backups = await _answer(("backup_latest", me), lambda db: svc.backup_latest(db, [me]))
    except Unreadable as e:
        return e.answer
    return {"user": me, "days": days, "me": found[0] if found else None, "backups": backups.get(me, [])}


@mine_router.get("/lab")
async def storage_lab(days: int = 30, caller: dict = Depends(require_user)):
    """Each member of the labs the caller leads: their space on every
    server and where it is, copies apart. Staff see every server under
    Diagnostics > Storage instead."""
    days = _days(days)
    scope = await lab_scope(caller)
    if scope is None:
        return {"staff": True, "labs": [], "people": [], "days": days}
    labs = [lab["name"] for lab in scope["labs"]]
    members = sorted(scope.get("people") or ())
    if not labs or not members:
        return {"labs": labs, "people": [], "days": days, "members": len(members)}
    if not svc.available():
        return dict(NOT_YET, labs=labs, people=[])
    try:
        _, found = await _people(members, days)
    except Unreadable as e:
        return e.answer
    return {"labs": labs, "people": found, "days": days, "members": len(members)}


@mine_router.get("/person")
async def storage_person(user_name: str = Query(..., min_length=1, max_length=64), days: int = 30,
                         caller: dict = Depends(require_user)):
    """One person's space on every server (fix 67: a member's details on
    My lab and Labs): oneself, a member of the labs one leads or assists
    (as /lab), or anyone for staff."""
    days = _days(days)
    name = user_name.strip()
    scope = await lab_scope(caller)
    if scope is not None and name != caller.get("username") and name not in set(scope.get("people") or ()):
        raise HTTPException(status_code=403, detail="Only your own storage, and your labs' members'")
    if not svc.available():
        return dict(NOT_YET, person=None)
    try:
        _, found = await _people([name], days)
    except Unreadable as e:
        return e.answer
    return {"user": name, "days": days, "person": found[0] if found else None}


@mine_router.get("/lab/folders")
async def storage_lab_folders(user_name: str, server: str, path: str, caller: dict = Depends(require_user)):
    """A person's folders on a path: for the caller themselves, a PI's own
    labs' members, or staff. The folders' own owners (someone else's folder
    inside theirs) are left out for anyone but staff."""
    scope = await lab_scope(caller)
    if scope is not None and user_name != caller.get("username") and user_name not in set(scope.get("people") or ()):
        raise HTTPException(status_code=403, detail="Only your own folders, and your labs' members'")
    if not svc.available():
        return dict(NOT_YET, tops=[])
    try:
        out = await _answer(("folders", server, path, user_name), lambda db: svc.folders(db, server, path, user_name))
    except Unreadable as e:
        return e.answer
    if scope is None:
        return out
    return dict(out, tops=[dict(t, folders=[{k: v for k, v in f.items() if k != "owner"} for f in t["folders"]])
                           for t in out.get("tops", [])])


@mine_router.get("/lab/cleanup")
async def storage_lab_cleanup(caller: dict = Depends(require_user)):
    """My lab's storage in one list (1.78.0, nomad.storage.lab_view): every
    place the lab's people hold data, how much of it hasn't changed in a
    year, the room on the lab's own servers, and the backups nomad knows of;
    1.94.0: the lab's own storage devices, and whether the caller may move
    a line to one (can_move).
    The people of the labs the caller leads or assists; those the lab check
    says have left, for the labs the caller leads. Staff: {"staff": true}."""
    scope = await lab_scope(caller)
    if scope is None:
        return {"staff": True}
    if not scope["labs"]:
        return {"labs": [], "rows": [], "places": [], "own": []}
    if not svc.available():
        return dict(NOT_YET, rows=[], places=[], own=[])
    led = sorted(lab["group"] for lab in scope["labs"] if lab.get("as") == "pi")
    members = sorted(scope.get("people") or ())
    # The lab's own storage (1.94.0: a research assistant's labs' too, whole
    # servers only): never offered for cleaning. The lines stay the lab's
    # people's alone either way.
    own = sorted(set(scope.get("storage_whole") or ()) | set(scope.get("storage_own") or ()))
    names = [lab["name"] for lab in scope["labs"]]
    from nomad.console.app.api.routes import storage_cold

    def compute():
        from nomad.storage import lab_view
        _C, config, s, conn, rec_path = storage_cold._context()
        rec = None
        try:
            try:
                rec = _C.open_records(rec_path)
            except Exception:              # noqa: BLE001 -- no lab check kept yet: no answers
                rec = None
            return lab_view.overview(conn, rec, config, members, led, own, s.days)
        finally:
            for c in (rec, conn):
                try:
                    if c is not None:
                        c.close()
                except Exception:          # noqa: BLE001
                    pass

    db = get_combined_db_path()
    try:
        _, _, _, _, rec_path = await run_in_threadpool(_paths_for_cleanup)
        got = await kept(("storage_use", "lab_cleanup", tuple(members), tuple(led), tuple(own)), compute,
                         paths=[db, rec_path])
    except FileNotFoundError:
        return {"error": "No combined database yet: nothing synced from the sites.", "rows": [], "places": []}
    except sqlite3.Error as e:
        log.warning("storage_use lab cleanup: %s", e)
        return {"error": "The storage readings couldn't be read just now (the database is busy or being "
                         "rebuilt). Try again in a minute.", "rows": [], "places": []}
    # Save to NAS... (1.94.0; Move to... before 1.98.0): the PI or a research assistant, as themselves (not
    # someone viewing as them): the NAS copy's own route says where it can go.
    return dict(got, labs=names, can_move=not (caller.get("view_as_by") or caller.get("read_only")))


# -- The same folders in more than one place (1.90.0) ----------------------------------

async def _copies(owners: set | None, names: bool, caller: dict | None = None, led: set = frozenset()) -> dict:
    from nomad.storage import copies as C
    groups, s = await _answer(("copies",), svc.copies)
    return await _checks(C.answer(groups, s, owners, names=names), caller, led)


async def _checks(got: dict, caller: dict | None, led: set = frozenset()) -> dict:
    """Check it yourself (1.93.0): each place's machines, among the caller's
    (staff: every one, caller None), and the commands there."""
    from nomad.storage import selfcheck as S
    try:
        data = await _answer(("selfcheck",), svc.selfcheck_data)
        machines = None
        if caller is not None:
            db = get_combined_db_path()
            machines = await run_in_threadpool(svc.caller_machines, db, caller.get("username") or "", data, set(led))
        S.attach(got, data["mounts"], data["seen_on"], data["known"], machines)
        if data["problems"]:
            got["problems"] = list(got.get("problems") or []) + list(data["problems"])
    except Exception as e:                         # noqa: BLE001 -- the commands are extra: the page stands
        log.warning("storage_use: Check it yourself: %s", e)
    return got


@mine_router.get("/me/copies")
async def storage_me_copies(caller: dict = Depends(require_user)):
    """The caller's own folders found in more than one place: their places
    alone (a copy someone else owns is not shown), and no one's name."""
    me = caller.get("username") or ""
    if not svc.available():
        return dict(NOT_YET, groups=[])
    try:
        got = await _copies({me}, names=False, caller=caller)
    except Unreadable as e:
        return e.answer
    return dict(got, user=me)


@mine_router.get("/lab/copies")
async def storage_lab_copies(caller: dict = Depends(require_user)):
    """The folders of the labs the caller leads or assists found in more than
    one place: the places their people own (the caller's own too), with
    whose each is; a place someone else owns is not shown. Staff see every
    one in Diagnostics > Storage: {"staff": true}."""
    scope = await lab_scope(caller)
    if scope is None:
        return {"staff": True, "groups": []}
    labs = [lab["name"] for lab in scope["labs"]]
    people = set(scope.get("people") or ())
    if not labs or not people:
        return {"labs": labs, "groups": []}
    if not svc.available():
        return dict(NOT_YET, labs=labs, groups=[])
    try:
        got = await _copies(people | {caller.get("username") or ""}, names=True, caller=caller,
                            led={lab.get("group") for lab in scope["labs"] if lab.get("group")})
    except Unreadable as e:
        return e.answer
    return dict(got, labs=labs)


@diag_router.get("/copies")
async def storage_copies(caller: dict = Depends(require_user)):
    """Diagnostics > Storage: every folder found in more than one place, on
    every server, with whose each is, and who has the most space in more
    copies. Operators and administrators."""
    if await lab_scope(caller) is not None:
        raise HTTPException(status_code=403, detail="Available to operators and administrators")
    if not svc.available():
        return dict(NOT_YET, groups=[])
    from nomad.storage import copies as C
    try:
        groups, s = await _answer(("copies",), svc.copies)
    except Unreadable as e:
        return e.answer
    return dict(await _checks(C.answer(groups, s, None), None), by_owner=C.by_owner(groups)[:30])


def _paths_for_cleanup():
    """storage_cold's context without keeping its connection: where lab_check.db is."""
    from nomad.console.app.api.routes import storage_cold
    got = storage_cold._context()
    try:
        if got[3] is not None:
            got[3].close()
    except Exception:                      # noqa: BLE001
        pass
    return got
