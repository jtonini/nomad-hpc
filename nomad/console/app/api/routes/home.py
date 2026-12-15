# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Home (fix 54): the caller's own jobs, now and lately.

    GET /api/home   the caller's jobs running and waiting now, as each site
                    last reported them; the ones that ended lately; and when
                    nomad last read each of those sites. Also (fix 61) their
                    RStudio and Jupyter sessions open now, as each
                    interactive server last reported them.

Only ever the caller's own jobs: the session says who is asking, and no
parameter names anyone (a PI's lab and staff's views are elsewhere). The
name is used as the session has it, as every other page's scope does.

An old record is not a job now, so it is left out and counted. Slurm's
accounting can keep a job its controller has forgotten (``sacctmgr show
runawayjobs``): one waiting for over OLD_WAITING_DAYS for anything but a
hold, a later start or another job; or one running a day past its own time
limit.

On the hub: the person's unfinished jobs are found through the index on
state (few rows hub-wide), not by reading everything they ever ran; the
ended ones through (user_name, submit_time), over FINISHED_DAYS.

    GET /api/home/accounts  (fix 133) the clusters the caller can send jobs
                         to, whether they have an account on each, and how
                         to get one where they have none.

    GET /api/home/signs  (nomad 1.82.0) counts for the menu's signs, the
                         caller's own: their jobs now, a late backup, their
                         asks; a PI's asks to approve; staff's critical
                         alerts and the like (services/signs.py).

    GET /api/home/live   (fix 97) the caller's own jobs now, asked of each
                         cluster's gate as them (squeue -u, nomad 1.25+):
                         {available, sites: {name: {ok, as_of, jobs} or
                         {ok: false, error}}}. Home puts it over what the hub
                         last read, cluster by cluster.

Live answers are the caller's alone: the gate acts only as the person
signed in (the campus sign-in, never a Console account or a View as, as
Submit), and no parameter names anyone. Each cluster's answer is kept
LIVE_TTL seconds for its asker; at most LIVE_AT_ONCE are asked at once.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import asyncio
import logging
import os
import re
import sqlite3
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Query

from nomad.console.app.services.access import require_user, visible_users
from nomad.console.app.services.database import get_combined_db_path, query_db
from nomad.console.app.services.jobstates import ACTIVE, LONG_WAITS, RUNNING, WAITING, base

router = APIRouter()
log = logging.getLogger(__name__)

NOW_LIMIT = 25
FINISHED_LIMIT = 6
FINISHED_DAYS = 90          # "lately": submitted in this many days
STALE_AFTER_HOURS = 2       # as nomad.facts: a site read longer ago is not "now"
OLD_WAITING_DAYS = 60       # as nomad's condo reports: no job waits longer for the cluster
PAST_LIMIT = timedelta(days=1)


def _marks(values) -> str:
    return ",".join("?" * len(values))


async def _columns(db, table: str) -> set:
    try:
        return {r["name"] for r in await query_db(db, f"PRAGMA table_info({table})")}
    except Exception:
        return set()


def _site_col(cols: set) -> str | None:
    return "source_site" if "source_site" in cols else "cluster" if "cluster" in cols else None


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def _when(value) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "").replace(" ", "T")) if value else None
    except ValueError:
        return None


_INDEX_KEPT: dict = {}        # (path, inode, size, mtime) -> answer


async def _state_index(db) -> str:
    """' INDEXED BY <name>' for a whole (not partial) index of jobs that
    starts with state, or ''. Kept until the database file changes (the hub
    writes a new one at a rebuild)."""
    import os
    try:
        st = os.stat(db)
        key = (str(db), st.st_ino, st.st_size, st.st_mtime_ns)
    except OSError:
        key = None
    if key is not None and key in _INDEX_KEPT:
        return _INDEX_KEPT[key]
    found = ""
    try:
        for ix in await query_db(db, "PRAGMA index_list(jobs)"):
            name = ix["name"]
            if ix.get("partial") or not all(ch.isalnum() or ch == "_" for ch in name):
                continue
            cols = await query_db(db, f"PRAGMA index_info({name})")
            if cols and sorted(cols, key=lambda c: c["seqno"])[0]["name"] == "state":
                found = f" INDEXED BY {name}"
                break
    except Exception:
        found = ""
    if key is not None:
        _INDEX_KEPT.clear()
        _INDEX_KEPT[key] = found
    return found


def is_old_record(job: dict, now: datetime) -> bool:
    """A record Slurm no longer runs, not a job now (see the module's note)."""
    state = base(job.get("state"))
    if state in WAITING:
        submitted = _when(job.get("submit_time"))
        reason = str(job.get("pending_reason") or "")
        return (submitted is not None and now - submitted > timedelta(days=OLD_WAITING_DAYS)
                and not reason.startswith(LONG_WAITS))
    started = _when(job.get("start_time"))
    if state == "SUSPENDED":
        # Slurm doesn't count the time a job is suspended against its limit.
        return bool(started and now - started > timedelta(days=OLD_WAITING_DAYS))
    limit = job.get("req_time_seconds")
    try:
        limit = int(limit) if limit is not None else None
    except (TypeError, ValueError):
        limit = None
    return bool(started and limit and limit > 0
                and now - started > timedelta(seconds=limit) + PAST_LIMIT)


# A Jupyter server's own process is not a session someone works in (it polls
# all the time): its notebooks' kernels are (as interactive_me, fix 42).
NOT_A_SESSION = ("Jupyter Server",)


async def _sessions_now(db, me: str, now: datetime) -> dict:
    """The caller's RStudio and Jupyter sessions open now: in each
    interactive server's latest reading (within STALE_AFTER_HOURS), their
    rows. ``monitored``: some server was read lately (else nothing to say)."""
    out = {"sessions": [], "sessions_monitored": False, "session_servers": {}}
    cols = await _columns(db, "interactive_sessions")
    if not me or not {"timestamp", "server_id", "user", "session_type"} <= cols:
        return out
    since = _iso(now - timedelta(hours=STALE_AFTER_HOURS))
    # On a hub, sites can name their server alike ("local", the collector's
    # default): a server is a site and its name.
    site = "source_site" if "source_site" in cols else None
    key = f"{site}, server_id" if site else "server_id"
    latest = await query_db(db, f"SELECT {key}, MAX(timestamp) AS t FROM interactive_sessions "
                                f"WHERE timestamp >= ? GROUP BY {key}", (since,))
    if not latest:
        return out
    out["sessions_monitored"] = True
    want = [c for c in ("start_time", "age_hours", "is_idle", "cpu_percent", "mem_mb", "environment")
            if c in cols]
    # Unix names, as the collector writes them: lower case.
    who = me.lower()
    for row in latest:
        server, t = row["server_id"], row["t"]
        where = row.get(site) if site else None
        # Shown as the site when the server goes by the collector's default.
        shown = where if where and server in ("local", "localhost", None, "") else server
        out["session_servers"][f"{where}/{server}" if where else server] = t
        got = await query_db(
            db, "SELECT server_id, session_type" + "".join(f", {c}" for c in want)
            + " FROM interactive_sessions WHERE server_id = ? AND timestamp = ? AND user = ?"
            + (f" AND {site} IS ?" if site else ""),
            (server, t, who) + ((where,) if site else ()))
        out["sessions"] += [dict(r, as_of=t, server=shown) for r in got
                            if r.get("session_type") not in NOT_A_SESSION]
    out["sessions"].sort(key=lambda r: (str(r.get("server")), str(r.get("start_time") or "")))
    return out


def _fields(jcols: set, who: bool = False) -> str:
    sc = _site_col(jcols)
    site = f"j.{sc}" if sc else "NULL"
    want = [c for c in ("job_name", "partition", "submit_time", "start_time", "req_cpus",
                        "req_mem_mb", "req_gpus", "req_time_seconds", "node_list",
                        "pending_reason", "ready_since") if c in jcols]
    return ", ".join(["j.job_id", f"{site} AS site", "j.state"] + (["j.user_name"] if who else [])
                     + [f"j.{c}" for c in want])


# What a running job uses now (fix 87): nomad 1.32's job_live, one row per
# running job at its site, read by sstat there; the job's own owner only.
LIVE = ("user", "sampled_at", "measured", "busy_now", "busy_avg", "rss_now_mb", "peak_rss_mb", "elapsed_s",
        "start",
        # Tasks at once and its nodes; the most its tasks held together, and their
        # own peaks added up (fix 88, nomad 1.32.2): Slurm's peak is one task's.
        "tasks", "steps", "nodes", "held_most_mb", "peaks_sum_mb", "steps_unseen")


async def live_of(db, jobs: list) -> None:
    """Puts ``live`` on each running job of ``jobs`` that its site's job_live
    has (same id, same owner); nothing when no site sends it."""
    lcols = await _columns(db, "job_live")
    lsc = _site_col(lcols)
    if not lsc or not {"job_id", "sampled_at"} <= lcols:
        return
    want = [c for c in LIVE if c in lcols]
    run = [r for r in jobs if r.get("running") and r.get("job_id") is not None and r.get("site")]
    for site in sorted({r["site"] for r in run}):
        ids = sorted({str(r["job_id"]) for r in run if r["site"] == site})
        got = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for g in await query_db(db, f"SELECT job_id, {', '.join(want)} FROM job_live WHERE {lsc} = ? "
                                        f"AND job_id IN ({_marks(part)})", tuple([site] + part)):
                got[str(g["job_id"])] = g
        for r in run:
            g = got.get(str(r["job_id"])) if r["site"] == site else None
            if g and (not r.get("user_name") or not g.get("user") or g["user"] == r["user_name"]):
                r["live"] = {k: g.get(k) for k in want if k != "user"}


async def jobs_now_of(db, users, now: datetime, limit: int, jcols: set | None = None) -> dict:
    """Jobs running and waiting now, as each site last reported them: the
    users' (None: everyone's), running first then waiting, the newest first,
    at most ``limit``; counted in full; old records left out and counted;
    and when nomad last read each of those sites."""
    out = {"now": [], "now_counts": {"running": 0, "waiting": 0}, "old_records": 0, "sites": {}}
    jcols = jcols if jcols is not None else await _columns(db, "jobs")
    if not {"user_name", "state", "job_id"} <= jcols:
        return out
    fields = _fields(jcols, who=users is None or len(users) != 1)
    # Through the index on state, the few unfinished jobs hub-wide, rather
    # than the people's whole history through the index on user_name. Named,
    # since the planner, counting a dozen states of a handful of values,
    # would otherwise read the whole table.
    by_state = await _state_index(db)
    sql = f"SELECT {fields} FROM jobs j{by_state} WHERE j.state IN ({_marks(ACTIVE)})"
    rows = []
    if users is None:
        rows = await query_db(db, sql, tuple(ACTIVE))
    else:
        names = sorted({u for u in users if u})
        for i in range(0, len(names), 500):
            part = names[i:i + 500]
            rows += await query_db(db, sql + f" AND +j.user_name IN ({_marks(part)})",
                                   tuple(list(ACTIVE) + part))
    current = []
    for r in rows:
        if is_old_record(r, now):
            out["old_records"] += 1
            continue
        r["running"] = base(r["state"]) in RUNNING
        out["now_counts"]["running" if r["running"] else "waiting"] += 1
        current.append(r)
    # Running first, the newest first; then waiting, the newest first.
    current.sort(key=lambda r: (r["running"], str(r.get("start_time") or r.get("submit_time") or ""),
                                str(r.get("job_id"))), reverse=True)
    out["now"] = current[:limit]
    try:
        await live_of(db, out["now"])
    except Exception:                       # what they use is extra: never take the list down
        log.exception("Jobs now: job_live not read")

    # When nomad last read each of those sites: the node collector's latest
    # reading, which the same run's queue reading goes with.
    ncols = await _columns(db, "node_state")
    nsc = _site_col(ncols)
    for name in sorted({r["site"] for r in out["now"] if r.get("site")}):
        as_of = None
        if nsc and "timestamp" in ncols:
            got = await query_db(db, f"SELECT MAX(timestamp) AS t FROM node_state WHERE {nsc} = ?", (name,))
            as_of = got[0]["t"] if got else None
        read = _when(as_of)
        out["sites"][name] = {"as_of": as_of,
                              "stale": read is None or now - read > timedelta(hours=STALE_AFTER_HOURS)}
    return out


@router.get("")
async def home(caller: dict = Depends(require_user)):
    me = (caller.get("username") or "").strip()
    db = get_combined_db_path()
    now = datetime.now()
    out = {"user": me, "now": [], "now_counts": {"running": 0, "waiting": 0},
           "old_records": 0, "sites": {}, "finished": [], "finished_days": FINISHED_DAYS}
    try:
        out.update(await _sessions_now(db, me, now))
    except Exception:                       # sessions are extra: never take Home down
        log.exception("Home: sessions not read")
    jcols = await _columns(db, "jobs")
    if not me or not {"user_name", "state", "job_id"} <= jcols:
        return out
    fields = _fields(jcols)
    sc = _site_col(jcols)
    out.update(await jobs_now_of(db, [me], now, NOW_LIMIT, jcols))

    # The ones that ended lately, newest first.
    if "end_time" in jcols and "submit_time" in jcols:
        scols = await _columns(db, "job_summary")
        extra, join = "", ""
        if "job_id" in scols:
            ssc = _site_col(scols)
            on = "js.job_id = j.job_id" + (f" AND js.{ssc} = j.{sc}" if ssc and sc and ssc == sc else "")
            join = f" LEFT JOIN job_summary js ON {on}"
            extra = "".join(f", js.{c}" for c in ("peak_memory_gb", "avg_cpu_percent") if c in scols)
        more = [c for c in ("end_time", "runtime_seconds", "exit_code", "failure_reason") if c in jcols]
        sel = fields + "".join(f", j.{c}" for c in more) + extra
        out["finished"] = await query_db(
            db,
            f"SELECT {sel} FROM jobs j{join} WHERE j.user_name = ? AND j.submit_time >= ? "
            f"AND j.end_time IS NOT NULL AND j.state NOT IN ({_marks(ACTIVE)}) "
            "ORDER BY j.end_time DESC LIMIT ?",
            tuple([me, _iso(now - timedelta(days=FINISHED_DAYS))] + list(ACTIVE) + [FINISHED_LIMIT]))
    return out


# ── The menu's signs (nomad 1.82.0) ──

@router.get("/signs")
async def menu_signs(caller: dict = Depends(require_user)):
    """Counts for the menu, the caller's own only (services/signs.py): no
    parameter names anyone, and the answer names no one."""
    from nomad.console.app.services.signs import signs_for
    return {"signs": await signs_for(caller)}


# ── Jobs now, beyond one's own (fix 67) ──

jobs_router = APIRouter()
NOW_MAX = 200


@jobs_router.get("/now")
async def jobs_now(user_name: str | None = Query(None, min_length=1, max_length=64),
                   limit: int = Query(50, ge=1, le=NOW_MAX),
                   caller: dict = Depends(require_user)):
    """Jobs running and waiting now: one person's (user_name: oneself, a
    member of a lab one leads or assists, or anyone for staff), or, without
    it, everyone one may see (one's own; a PI's labs' members' too; staff
    everyone's)."""
    allowed = await visible_users(caller)            # None: staff, anyone
    me = (caller.get("username") or "").strip()
    if user_name is not None:
        name = user_name.strip()
        if allowed is not None and name not in set(allowed):
            raise HTTPException(status_code=403, detail="Only your own jobs, and your labs' members'")
        users = [name]
    else:
        users = None if allowed is None else sorted(set(allowed) | ({me} if me else set()))
    db = get_combined_db_path()
    out = await jobs_now_of(db, users, datetime.now(), limit)
    return {"user": users[0] if user_name is not None else None,
            "whose": "one" if user_name is not None else "everyone" if users is None else "visible",
            "limit": limit, **out}


# ── My jobs now, live (fix 97) ──

LIVE_TTL = 30                  # seconds an answer is kept for its asker
LIVE_TIMEOUT = 25              # seconds a cluster has to answer
LIVE_AT_ONCE = 6               # clusters asked at once, everyone together
LIVE_KEEP = 500                # answers kept at most
LIVE_FIELDS = ("job", "name", "state", "time", "limit", "nodes", "where",
               # fix 140 (gates from nomad 1.58.1): its partition, cores and GPUs; "" from an older gate
               "partition", "cpus", "gres")
_LIVE_LOCK = threading.Lock()
_LIVE: dict = {}               # (person, site) -> (monotonic time, answer)
_LIVE_SLOTS = threading.BoundedSemaphore(LIVE_AT_ONCE)


def _live_site(remote, site: dict, hub: dict, user: str) -> dict:
    """One cluster's answer for ``user``: kept LIVE_TTL seconds, failures too
    (a cluster that doesn't answer isn't asked again at once)."""
    key = (user, site.get("name"))
    now = time.monotonic()
    with _LIVE_LOCK:
        got = _LIVE.get(key)
        if got and now - got[0] < LIVE_TTL:
            return got[1]
    if not _LIVE_SLOTS.acquire(timeout=5):
        return {"ok": False, "error": "many are asking now: what nomad last read is shown"}
    try:
        doc = remote.call(site, "jobs", user, hub=hub, timeout=LIVE_TIMEOUT)
    except Exception as e:                  # never take Home down
        log.exception("Home live: %s", site.get("name"))
        doc = {"ok": False, "error": f"{type(e).__name__}"}
    finally:
        _LIVE_SLOTS.release()
    if doc.get("ok"):
        out = {"ok": True, "as_of": datetime.now().isoformat(timespec="seconds"),
               "jobs": [{k: str(j.get(k) or "") for k in LIVE_FIELDS} for j in doc.get("jobs") or []
                        if isinstance(j, dict) and j.get("job")]}
    else:
        out = {"ok": False, "error": str(doc.get("error") or "no answer")[:300]}
    with _LIVE_LOCK:
        _LIVE[key] = (time.monotonic(), out)
        if len(_LIVE) > LIVE_KEEP:
            for k, _ in sorted(_LIVE.items(), key=lambda kv: kv[1][0])[:len(_LIVE) - LIVE_KEEP]:
                _LIVE.pop(k, None)
    return out


@router.get("/live")
async def live(caller: dict = Depends(require_user)):
    """The caller's own jobs now, from each cluster with a gate, as them."""
    from nomad.console.app.api.routes.submit import _may_act, _remote, _sites
    remote = _remote()
    if remote is None:
        return {"available": False, "why": "nomad 1.25 or later in the Console's environment"}
    why = _may_act(caller)
    if why:
        return {"available": False, "why": why}
    me = (caller.get("username") or "").strip()
    try:
        sites, hub = _sites(remote)
    except Exception:                       # no hub settings: nothing live
        log.exception("Home live: the hub's sites not read")
        return {"available": False, "why": "the hub's sites could not be read"}
    gated = [s for s in sites if remote.mode(s) == "gate"]
    if not me or not gated:
        return {"available": bool(gated), "sites": {}}
    answers = await asyncio.gather(*(asyncio.to_thread(_live_site, remote, s, hub, me) for s in gated))
    return {"available": True, "sites": {s["name"]: a for s, a in zip(gated, answers)}}


# ── My accounts (fix 133) ──
#
# Whether the caller has an account on each cluster this Console sends jobs
# to (Submit's list), and how to get one where they don't. A cluster with a
# gate says so when asked as them (the gate's "no account NAME here"; the
# same answer, kept LIVE_TTL seconds, Home's live list uses); elsewhere, or
# when the Console may not ask as them (Submit closed to them, View as, a
# Console account), nomad's records say where it has seen them: their jobs,
# their account in a groups reading, their use of a login node
# (nomad.account_requests.has_account). Someone nomad never saw is
# "unknown", not "no". Only the caller's own: no parameter names anyone.

NO_ACCOUNT = re.compile(r"^no account \S+ here$")


def _ro(db):
    if not db or not os.path.exists(str(db)):
        return None
    return sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=10)


def _seen_on(db, me: str) -> set:
    """The sites where nomad's records have the caller (nomad 1.42+)."""
    conn = _ro(db) if me else None
    if conn is None:
        return set()
    try:
        from nomad.account_requests import has_account
        return set(has_account(conn, [me]).get(me) or [])
    except Exception:                      # an older nomad, or the records can't be read
        log.exception("Home accounts: nomad's records not read")
        return set()
    finally:
        conn.close()


def _slurm_sites(db) -> list:
    """Without the hub's site list: the sites whose Slurm nodes nomad read lately."""
    conn = _ro(db)
    if conn is None:
        return []
    try:
        from nomad.account_requests import sites_with_nodes
        return list(sites_with_nodes(conn))
    except Exception:
        log.exception("Home accounts: the clusters not read")
        return []
    finally:
        conn.close()


def _member_labs(db, me: str) -> list:
    """The labs the caller is a member of (not one they lead), by nomad's
    rules: [{"group", "name"}] (name: [console.labs] names, else None)."""
    conn = _ro(db) if me else None
    if conn is None:
        return []
    try:
        from nomad.config.access import access_from, members_lookup

        from nomad.console.app.services.access import _nomad_config
        cols = {r[1] for r in conn.execute("PRAGMA table_info(group_membership)")}
        if not {"username", "group_name"} <= cols:
            return []
        groups = sorted({r[0] for r in conn.execute(
            "SELECT DISTINCT group_name FROM group_membership WHERE username = ?", (me,)) if r[0]})
        if not groups:
            return []
        acc = access_from(_nomad_config(), log=False)
        _, members_of = members_lookup(conn)
        out = []
        for g in groups:
            if not (acc.lab_now(g) and acc.is_lab(g, members_of)):
                continue
            if me.lower() in acc.leaders(g) or me not in members_of(g):
                continue
            out.append({"group": g, "name": acc.lab_names.get(g)})
        return out
    except Exception:
        log.exception("Home accounts: the caller's labs not read")
        return []
    finally:
        conn.close()


def _support_email() -> str | None:
    try:
        from nomad.console.app.api.routes.issue import _site_settings
        return _site_settings().get("support_email") or None
    except Exception:
        return None


def _own_asks(me: str) -> dict:
    """Whether the caller may ask for their own account (nomad 1.76.0), and how
    many of theirs are open (asked for, waiting for their PI)."""
    try:
        from nomad.console.app.api.routes.lab_accounts import brief_for
        return brief_for((me or "").strip().lower())
    except Exception:
        log.exception("Home accounts: the caller's own asks not read")
        return {"ask": False, "open": 0}


async def _how_to_ask(caller: dict, me: str, db) -> dict:
    """How the caller gets an account: their PI asks for it on My lab (a lab
    member), they ask for it there themselves (a lab's PI), they ask for it
    themselves and their PI approves (where people ask: nomad 1.76.0), or they
    ask Research Computing (the Contact page). ``open``: how many of theirs
    are asked for and not done yet, when any."""
    from nomad.console.app.services.access import lab_scope
    try:
        scope = await lab_scope(caller)
    except Exception:
        log.exception("Home accounts: the caller's lab scope not read")
        scope = None
    own = await asyncio.to_thread(_own_asks, me)
    more = {"open": own["open"]} if own.get("open") else {}
    led = [lab for lab in (scope or {}).get("labs", []) if lab.get("as", "pi") == "pi"]
    if led:
        return {"how": "request", "labs": [lab["name"] for lab in led], **more}
    if own.get("ask"):
        return {"how": "self", **more}
    labs = await asyncio.to_thread(_member_labs, db, me)
    if labs:
        return {"how": "pi", "labs": [lab["name"] for lab in labs if lab["name"]], **more}
    return {"how": "contact", "email": await asyncio.to_thread(_support_email), **more}


@router.get("/accounts")
async def accounts(caller: dict = Depends(require_user)):
    """The clusters the caller can send jobs to, whether they have an account
    on each ("yes", "no" or "unknown"; "asked": its gate answered as them just
    now, "seen": nomad's records), and how to get one."""
    from nomad.console.app.api.routes.submit import _may_act, _remote, _sites, _takes_jobs
    me = (caller.get("username") or "").strip()
    db = get_combined_db_path()
    remote = _remote()
    sites, hub = [], {}
    if remote is not None:
        try:
            listed, hub = await asyncio.to_thread(_sites, remote)
            sites = await _takes_jobs(remote, listed)
        except Exception:                  # no hub settings: nomad's records only
            log.exception("Home accounts: the hub's sites not read")
            sites, hub = [], {}
    names = [s["name"] for s in sites] or await asyncio.to_thread(_slurm_sites, db)
    seen = await asyncio.to_thread(_seen_on, db, me)
    asked: dict = {}
    if remote is not None and me and sites and _may_act(caller) is None:
        gated = [s for s in sites if remote.mode(s) == "gate"]
        answers = await asyncio.gather(*(asyncio.to_thread(_live_site, remote, s, hub, me) for s in gated))
        asked = {s["name"]: a for s, a in zip(gated, answers)}
    out = []
    for name in names:
        a = asked.get(name)
        if a and a.get("ok"):
            state, how = "yes", "asked"
        elif a and NO_ACCOUNT.match(str(a.get("error") or "")):
            state, how = "no", "asked"
        elif name in seen:
            state, how = "yes", "seen"
        else:
            state, how = "unknown", None
        out.append({"name": name, "account": state, "how": how})
    return {"me": me or None, "sites": out, "ask": await _how_to_ask(caller, me, db)}

