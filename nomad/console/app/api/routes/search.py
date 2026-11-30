# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Search (fix 54): what the box at the top of every page finds.

    GET /api/search?q=   jobs (by number, or by name), people, labs and
                         nodes matching q, each group at most LIMIT long

Only what the caller may see, decided as everywhere else: a viewer finds
their own jobs; a PI also their labs' members and those members' jobs
(visible_users, by nomad's rules in nomad.toml); staff anyone's, and every
lab. Nodes are for everyone, as on the Nodes page: a node's name and state
identify nobody. Places in the menu are matched by the page itself.

Jobs are those submitted in the last JOB_DAYS: a number matched from its
start ("5232" finds 523295 and 5232_4), a name anywhere in it. On the hub
each site's jobs are walked newest first through its (source_site,
submit_time) index, or a person's through (user_name, submit_time), and the
walk stops at LIMIT. Each request has BUDGET seconds of database time: a
group that would take longer comes back empty, with a note to type more.
Nodes are each site's latest reading only.

Who a caller may see, and staff's list of labs, are kept KEEP_SECONDS,
since search asks as people type: a change to the labs in nomad.toml
reaches search that much later than the other pages. Nothing here writes,
and q is only ever a bound parameter.
"""
from __future__ import annotations

import re
import sqlite3
import time
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, Query
from starlette.concurrency import run_in_threadpool

from nomad.console.app.services.access import lab_scope, require_user, visible_users
from nomad.console.app.services.database import get_combined_db_path
from nomad.console.app.services.jobstates import ACTIVE, base
from nomad.console.app.api.routes.home import is_old_record

router = APIRouter()

LIMIT = 8
JOB_DAYS = 90
NODE_DAYS = 1              # a site whose latest node reading is older is left out
BUDGET = 1.5               # seconds of database time per request
STEP = 2000                # SQLite steps between looks at the time
KEEP_SECONDS = 30
STAFF = ("admin", "operator")
_JOB_NUMBER = re.compile(r"^\d+(_\d*)?$")
_kept: dict = {}
_sites_kept: dict = {}


class TooLong(Exception):
    """The request's database time ran out."""


async def _keep(key, make):
    hit = _kept.get(key)
    if hit and time.monotonic() - hit[0] < KEEP_SECONDS:
        return hit[1]
    value = await make()
    _kept[key] = (time.monotonic(), value)
    if len(_kept) > 500:
        for k in sorted(_kept, key=lambda k: _kept[k][0])[:250]:
            _kept.pop(k, None)
    return value


def _like(text: str) -> str:
    """text for LIKE ... ESCAPE '\\', matching itself only."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _site_col(cols: set) -> str | None:
    return "source_site" if "source_site" in cols else "cluster" if "cluster" in cols else None


class _Reader:
    """A read-only connection whose queries share one time budget."""

    def __init__(self, path, budget: float):
        self.path = str(path)
        uri = Path(path).resolve().as_uri() + "?mode=ro"
        self.conn = sqlite3.connect(uri, uri=True)
        self.conn.row_factory = sqlite3.Row
        self.deadline = time.monotonic() + budget
        self.conn.set_progress_handler(lambda: 1 if time.monotonic() > self.deadline else 0, STEP)

    def rows(self, sql, args=()):
        try:
            return [dict(r) for r in self.conn.execute(sql, tuple(args))]
        except sqlite3.OperationalError as e:
            if "interrupt" in str(e).lower():
                raise TooLong() from None
            raise

    def columns(self, table) -> set:
        try:
            return {r["name"] for r in self.rows(f"PRAGMA table_info({table})")}
        except sqlite3.Error:
            return set()

    def sites(self, table, sc) -> list:
        """The sites to read one by one: the hub's list, else the table's
        (kept KEEP_SECONDS: that one reads the whole table)."""
        key = (self.path, table, sc)
        hit = _sites_kept.get(key)
        if hit and time.monotonic() - hit[0] < KEEP_SECONDS:
            return hit[1]
        names = []
        try:
            names = [r["name"] for r in self.rows("SELECT name FROM sync_sites") if r["name"]]
        except sqlite3.Error:
            pass
        if not names and sc:
            names = [r["s"] for r in self.rows(f"SELECT DISTINCT {sc} AS s FROM {table}") if r["s"]]
        _sites_kept[key] = (time.monotonic(), names)
        return names

    def close(self):
        self.conn.close()


def _jobs(rd: _Reader, q: str, me: str, allowed: list | None) -> list:
    cols = rd.columns("jobs")
    if not {"job_id", "user_name", "state", "submit_time"} <= cols:
        return []
    sc = _site_col(cols)
    fields = ", ".join([f"job_id, {sc or 'NULL'} AS site, user_name, state, submit_time"]
                       + [c for c in ("job_name", "start_time", "req_time_seconds", "pending_reason")
                          if c in cols])
    if _JOB_NUMBER.match(q):
        match, margs = "job_id >= ? AND job_id < ?", [q, q + "~"]
    elif "job_name" in cols:
        match, margs = "job_name LIKE ? ESCAPE '\\'", [f"%{_like(q)}%"]
    else:
        return []
    since = (datetime.now() - timedelta(days=JOB_DAYS)).isoformat(timespec="seconds")
    found = []
    if allowed is not None:
        if not allowed:
            return []
        found = rd.rows(f"SELECT {fields} FROM jobs WHERE user_name IN ({','.join('?' * len(allowed))}) "
                        f"AND submit_time >= ? AND {match} ORDER BY submit_time DESC LIMIT ?",
                        list(allowed) + [since] + margs + [LIMIT])
    else:
        sites = rd.sites("jobs", sc)
        for s in (sites or [None]):
            where = f"{sc} = ? AND " if s is not None else ""
            found += rd.rows(f"SELECT {fields} FROM jobs WHERE {where}submit_time >= ? AND {match} "
                             "ORDER BY submit_time DESC LIMIT ?",
                             ([s] if s is not None else []) + [since] + margs + [LIMIT])
        found.sort(key=lambda r: str(r.get("submit_time") or ""), reverse=True)
        found = found[:LIMIT]
    now = datetime.now()
    for r in found:
        r["mine"] = r.get("user_name") == me
        r["user"] = r.pop("user_name", None)
        # Running or waiting: nothing to explain yet (its page shows it once
        # it ends); Home shows one's own now. An old record (home.py) is not
        # on Home: its own page, as an ended job's.
        r["active"] = base(r.get("state")) in ACTIVE and not is_old_record(r, now)
        for c in ("start_time", "req_time_seconds", "pending_reason"):
            r.pop(c, None)
    return found


def _people(rd: _Reader, q: str, staff: bool, scope: dict | None) -> list:
    needle = q.lower()
    if staff:
        if "username" not in rd.columns("group_membership"):
            return []
        got = rd.rows("SELECT DISTINCT username AS user FROM group_membership "
                      "WHERE username LIKE ? ESCAPE '\\' ORDER BY username LIMIT ?",
                      (f"{_like(needle)}%", LIMIT))
        return [{"user": r["user"]} for r in got if r["user"]]
    people = sorted({p for p in (scope or {}).get("people", ()) if p})
    return [{"user": p} for p in people if p.lower().startswith(needle)][:LIMIT]


def _nodes(rd: _Reader, q: str) -> list:
    cols = rd.columns("node_state")
    if not {"node_name", "timestamp"} <= cols:
        return []
    sc = _site_col(cols)
    recent = (datetime.now() - timedelta(days=NODE_DAYS)).isoformat(timespec="seconds")
    out = []
    for s in (rd.sites("node_state", sc) or [None]):
        where = f"WHERE {sc} = ?" if s is not None else ""
        args = [s] if s is not None else []
        latest = rd.rows(f"SELECT MAX(timestamp) AS t FROM node_state {where}", args)
        t = latest[0]["t"] if latest else None
        if not t or str(t) < recent:
            continue
        cond = f"{sc} = ? AND " if s is not None else ""
        for r in rd.rows(f"SELECT node_name AS node, state FROM node_state WHERE {cond}timestamp = ? "
                         "AND node_name LIKE ? ESCAPE '\\' ORDER BY node_name LIMIT ?",
                         args + [t, f"{_like(q.lower())}%", LIMIT]):
            out.append({"node": r["node"], "site": s, "state": (r["state"] or "").lower() or None})
    # Every site's, merged: the node named exactly first, then by name.
    out.sort(key=lambda n: (str(n["node"]).lower() != q.lower(), str(n["node"]), str(n["site"] or "")))
    return out[:LIMIT]


def every_lab() -> list:
    """Every lab by nomad's rules, as staff's Labs page lists them."""
    from nomad import facts
    from nomad.config import load_config
    from nomad.config.access import access_from

    from nomad.console.app.api.routes.v1 import _every_lab
    config = load_config() or {}
    acc = access_from(config, log=False)
    conn = facts.open_readonly(get_combined_db_path())
    try:
        groups = _every_lab(conn, config)
    finally:
        conn.close()
    return [{"group": g, "name": acc.lab_names.get(g) or g} for g in groups]


def _labs(labs: list, q: str) -> list:
    needle = q.lower()
    return [lab for lab in labs
            if needle in str(lab.get("group", "")).lower() or needle in str(lab.get("name", "")).lower()][:LIMIT]


@router.get("")
async def search(q: str = Query(..., min_length=1, max_length=64),
                 caller: dict = Depends(require_user)):
    q = q.strip()
    out = {"q": q, "groups": [], "notes": []}
    if len(q) < 2:
        return out
    me = (caller.get("username") or "").strip()
    staff = caller.get("role") in STAFF
    who = (caller.get("username"), caller.get("role"))
    allowed = await _keep(("allowed",) + who, lambda: visible_users(caller))    # None: staff, anyone
    scope = None if staff else await _keep(("scope",) + who, lambda: lab_scope(caller))
    if staff:
        try:
            labs = await _keep(("labs",), lambda: run_in_threadpool(every_lab))
        except Exception:
            labs = []
    else:
        labs = list((scope or {}).get("labs", ()))

    def work():
        rd = _Reader(get_combined_db_path(), BUDGET)
        groups, notes = [], []
        try:
            for kind, find in (("job", lambda: _jobs(rd, q, me, allowed)),
                               ("person", lambda: _people(rd, q, staff, scope)),
                               ("node", lambda: _nodes(rd, q))):
                try:
                    groups.append({"kind": kind, "items": find()})
                except TooLong:
                    groups.append({"kind": kind, "items": []})
                    notes.append("Only recent job numbers can be found quickly: for an older job, open "
                                 "the person's jobs." if kind == "job" and _JOB_NUMBER.match(q)
                                 else f"Searching {kind}s took too long: type more of it.")
                    rd.deadline = time.monotonic() + BUDGET / 3     # a little for the rest
        finally:
            rd.close()
        return groups, notes

    groups, notes = await run_in_threadpool(work)
    groups.insert(2, {"kind": "lab", "items": _labs(labs, q)})
    out["groups"] = groups
    out["notes"] = notes + [f"Jobs submitted in the last {JOB_DAYS} days."]
    return out
