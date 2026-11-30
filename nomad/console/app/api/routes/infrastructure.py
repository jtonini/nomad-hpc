# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Infrastructure overview — per-source usage across all monitored sites.

One section per monitored source (HPC clusters, interactive servers, the
workstation fleet), each with type-appropriate metrics. Answers "how is each
part of our research computing being used?" — useful for capacity planning and
resource-justification. Derives sources from the dimensions already present
(cluster / server_id / the workstation fleet), so it works on the demo and on
a synced combined.db alike.

Every figure covers a stated window, and the page says which (students and
PIs read it). Until fix 30 they covered everything NØMAÐ had ever recorded:
"typical wait" was the mean wait of every job since the start, which a few
jobs held for weeks decided; "active users" counted root and anyone ever
seen; workstations that stopped reporting months ago still counted.
"""

from collections import defaultdict
from datetime import datetime, timedelta

import os

from fastapi import APIRouter, Depends, HTTPException, Query

from nomad.console.app.services.access import _nomad_config, lab_scope, require_operator, require_user, visible_users
from nomad.console.app.services.answers import kept
from nomad.console.app.services.database import (
    get_combined_db_path, latest_snapshot_join, query, site_column, site_key, table_columns,
    table_exists,
)

router = APIRouter()

FAILED_STATES = ("FAILED", "OUT_OF_MEMORY", "TIMEOUT", "NODE_FAIL")
NOT_ENDED = ("RUNNING", "PENDING", "REQUEUED", "SUSPENDED")
CLUSTER_DAYS = 30           # jobs, people, waits and failures
WORKSTATION_DAYS = 7        # workstations reporting, people with sessions
HIGH_WAIT_HOURS = 24        # a median wait this long flags the cluster
STALE_HOURS = 2             # an interactive reading older than this says so


def _pct(values: list, q: float) -> float:
    """Nearest-rank percentile of a non-empty list."""
    s = sorted(values)
    return s[min(len(s) - 1, int(len(s) * q))]


def _hours(seconds: float) -> float:
    return round(seconds / 3600.0, 1)


def _age_hours(ts) -> float | None:
    try:
        return round((datetime.now() - datetime.fromisoformat(str(ts))).total_seconds() / 3600, 1)
    except (TypeError, ValueError):
        return None


PEOPLE_MAX = 200            # people listed under a cluster's count (fix 115)


async def _clusters(since: str, allowed=None) -> list[dict]:
    """allowed: the people this caller may see by name (visible_users; None:
    everyone). Each cluster's count of people stays everyone's; the list under
    it (fix 115) names only those, and says how many others there are."""
    sc = await site_column("jobs")
    if not sc:
        return []
    cols = await table_columns("jobs")
    # Submitted in the window: how many, by how many people, and how long
    # the ones that have started waited.
    # The wait counts from when a job could start (its eligible time, nomad
    # 1.13), else from submission: a job waiting on another isn't queued.
    wait_sql = "wait_time_seconds"
    try:
        from nomad.db.jobkeys import queue_wait_sql
        wait_sql = queue_wait_sql(cols)
    except ImportError:                 # nomad before 1.13
        pass
    submitted = await query(
        f"SELECT {sc} AS site, user_name, partition, {wait_sql} AS wait_time_seconds FROM jobs "
        f"WHERE {sc} IS NOT NULL AND submit_time >= ?", (since,)
    ) if "submit_time" in cols else []
    # Ended in the window: the share that failed.
    ended = await query(
        f"SELECT {sc} AS site, user_name, state, COUNT(*) AS n FROM jobs "
        f"WHERE {sc} IS NOT NULL AND end_time >= ? "
        f"AND state NOT IN ({','.join('?' * len(NOT_ENDED))}) "
        f"GROUP BY {sc}, user_name, state", (since, *NOT_ENDED)
    ) if "end_time" in cols else []

    # Nodes in each site's latest report.
    nodes = {}
    if await table_exists("node_state"):
        nk = await site_key("node_state")
        if nk:
            for r in await query(
                    f"SELECT ns.{nk} AS site, COUNT(DISTINCT ns.node_name) AS n FROM node_state ns "
                    + await latest_snapshot_join("node_state", "ns") + f"GROUP BY ns.{nk}"):
                nodes[r["site"]] = r["n"]

    jobs = defaultdict(int)
    people = defaultdict(set)
    person_jobs = defaultdict(int)          # (site, user) -> submitted in the window
    person_failed = defaultdict(int)        # (site, user) -> ended failed in the window
    waits = defaultdict(list)
    by_partition = defaultdict(list)
    for r in submitted:
        jobs[r["site"]] += 1
        if r["user_name"]:
            people[r["site"]].add(r["user_name"])
            person_jobs[(r["site"], r["user_name"])] += 1
        w = r["wait_time_seconds"]
        if w is not None and w >= 0:
            waits[r["site"]].append(w)
            if r["partition"]:
                by_partition[(r["site"], r["partition"])].append(w)
    ended_n = defaultdict(int)
    failed = defaultdict(dict)
    for r in ended:
        ended_n[r["site"]] += r["n"]
        state = (r["state"] or "").split()[0].upper()
        if state in FAILED_STATES:
            failed[r["site"]][state] = failed[r["site"]].get(state, 0) + r["n"]
            if r["user_name"]:
                person_failed[(r["site"], r["user_name"])] += r["n"]

    out = []
    for site in sorted(set(jobs) | set(ended_n) | set(nodes), key=lambda s: -jobs.get(s, 0)):
        w = waits.get(site, [])
        median_h = _hours(_pct(w, 0.5)) if w else None
        n_failed = sum(failed[site].values())
        partitions = sorted(
            ({"partition": p, "jobs": len(v), "median_hours": _hours(_pct(v, 0.5)),
              "p90_hours": _hours(_pct(v, 0.9)), "max_hours": _hours(max(v))}
             for (s, p), v in by_partition.items() if s == site),
            key=lambda x: -x["median_hours"])
        named = sorted((u for u in people.get(site, ()) if allowed is None or u in allowed),
                       key=lambda u: (-person_jobs[(site, u)], u))[:PEOPLE_MAX]
        shown = [{"user": u, "jobs": person_jobs[(site, u)], "failed": person_failed[(site, u)]}
                 for u in named]
        out.append({
            "name": site,
            "kind": "cluster",
            "metrics": {
                "jobs": jobs.get(site, 0),
                "users": len(people.get(site, ())),
                "nodes": nodes.get(site, 0),
                "median_wait_hours": median_h,
                "started_jobs": len(w),
                "ended_jobs": ended_n.get(site, 0),
                "failure_rate": round(100.0 * n_failed / ended_n[site], 1) if ended_n.get(site) else None,
            },
            "details": {
                # Who submitted (fix 115): by name only those this caller may see.
                "people": shown,
                "people_others": len(people.get(site, ())) - len(shown),
                "wait": partitions,
                "failure": [{"state": st, "count": n}
                            for st, n in sorted(failed[site].items(), key=lambda x: -x[1])],
            },
            # A long queue is the capacity-constraint signal.
            "flag": "high_wait" if median_h is not None and median_h >= HIGH_WAIT_HOURS else None,
        })
    return out


async def _interactive() -> list[dict]:
    """Each interactive server's latest reading (sessions open now)."""
    if not await table_exists("interactive_summary"):
        return []
    cols = await table_columns("interactive_summary")
    site = "i.source_site" if "source_site" in cols else "NULL"
    rows = await query(
        f"SELECT {site} AS site, i.server_id, i.timestamp, i.total_sessions, i.idle_sessions, "
        "i.unique_users, i.total_memory_mb, i.stale_sessions FROM interactive_summary i "
        + await latest_snapshot_join("interactive_summary", "i"))
    out = []
    for r in rows:
        age = _age_hours(r["timestamp"])
        out.append({
            # The site's name: the collector's server_id is "local" unless set.
            "name": r["site"] or r["server_id"] or "interactive",
            "kind": "interactive",
            "as_of": r["timestamp"],
            "age_hours": age,
            "stale": age is None or age > STALE_HOURS,
            "metrics": {
                "sessions": r["total_sessions"],
                "idle": r["idle_sessions"],
                "users": r["unique_users"],
                "memory_gb": round((r["total_memory_mb"] or 0) / 1024, 1),
                "stale": r["stale_sessions"],
            },
            "flag": "stale_sessions" if (r["stale_sessions"] or 0) > 0 else None,
        })
    return out


async def _workstations(since: str) -> list[dict]:
    if not await table_exists("workstation_state"):
        return []
    hosts = await query(
        "SELECT COUNT(DISTINCT hostname) AS n FROM workstation_state WHERE timestamp >= ?", (since,))
    n_hosts = hosts[0]["n"] if hosts else 0
    if not n_hosts:
        return []
    people = 0
    cols = await table_columns("workstation_user_snapshot")
    if {"username", "timestamp"} <= cols:
        uid = " AND uid >= 1000" if "uid" in cols else ""
        r = await query(
            "SELECT COUNT(DISTINCT username) AS n FROM workstation_user_snapshot "
            "WHERE timestamp >= ?" + uid, (since,))
        people = r[0]["n"] if r else 0
    return [{
        "name": "workstations",
        "kind": "workstation_fleet",
        "metrics": {"hosts": n_hosts, "active_users": people},
        "flag": None,
    }]


@router.get("/")
async def get_infrastructure(caller: dict = Depends(require_user)):
    now = datetime.now()
    cluster_since = (now - timedelta(days=CLUSTER_DAYS)).isoformat(timespec="seconds")
    ws_since = (now - timedelta(days=WORKSTATION_DAYS)).isoformat(timespec="seconds")
    allowed = await visible_users(caller)
    sources = (await _clusters(cluster_since, allowed) + await _interactive()
               + await _workstations(ws_since))
    return {"sources": sources, "cluster_days": CLUSTER_DAYS,
            "workstation_days": WORKSTATION_DAYS, "high_wait_hours": HIGH_WAIT_HOURS}


BUSY_DAYS = (30, 90)


@router.get("/busy")
async def get_busy(days: int = Query(30, ge=1, le=365), caller: dict = Depends(require_user)):
    """When each cluster, interactive server and group of workstations is
    busiest over ``days`` (nomad.facts.busy, nomad 1.14.7): the most in use
    at once and when, a typical week, the busiest and quietest hours.

    Machines only, never a person. Workstations go by lab (nomad.toml's
    labs, fix 46): staff see every lab, its machines by name; a PI sees the
    labs they lead, theirs by name too; anyone else sees no lab's machines
    (labs and machines are named for people). Machines in no lab: staff
    only. Kept until the hub's database or nomad.toml changes (fix 43), and
    worked out again after each sync once someone has asked (fix 44).
    """
    if days not in BUSY_DAYS:
        # Each window is its own computation, kept and worked out again after
        # each sync: the page asks for these two only.
        raise HTTPException(status_code=422, detail="days must be 30 or 90")
    try:
        from nomad.facts import busy, open_readonly
    except ImportError:
        return {"available": False,
                "why": "The busiest times need nomad 1.14.7 or later where the Console runs."}
    db = get_combined_db_path()
    if not os.path.exists(str(db)):
        return {"available": False, "why": "No nomad database here yet."}

    def compute():
        conn = open_readonly(db)
        try:
            try:
                return busy(conn, days=days, names=True, config=_nomad_config())
            except TypeError:                   # nomad 1.14.7: by the collecting site
                return busy(conn, days=days, names=True)
        finally:
            conn.close()
    paths = [db]
    try:
        from nomad.config import find_config
        found = find_config()
        if found:
            paths.append(found)                 # the labs are nomad.toml's
    except Exception:
        pass
    data = await kept(("busy", str(db), days), compute, paths=paths)
    # What was kept is shared by everyone who asks: copy, never change it.
    if caller.get("role") in ("admin", "operator"):
        return {**data, "available": True, "machines_listed": True}
    scope = await lab_scope(caller)
    mine = {lab["group"] for lab in (scope or {}).get("labs", ())}
    shown = [w for w in data["workstations"] if w.get("lab") and w["lab"] in mine]
    return {**data, "available": True, "machines_listed": bool(shown), "workstations": shown}



DB_DAYS = 7                 # growth a day over this many days


@router.get("/databases", dependencies=[Depends(require_operator)])
async def get_databases():
    """nomad's own databases at every site (fix 143; nomad 1.61.0's databases
    collector, synced): each one's latest reading -- its size, growth a day
    over the last DB_DAYS days, the free space inside it (a vacuum gives it
    back) and on its disk, how long until that disk is full at the database's
    own growth -- old copies and empty ones, and the tables writing the most
    rows a day. Staff only: paths and machines, never a person."""
    if not await table_exists("db_files"):
        return {"available": False,
                "why": "No site has sent its databases' readings yet: nomad 1.61.0 at the sites, then a sync."}
    cols = await table_columns("db_files")
    site_col = "source_site" if "source_site" in cols else "NULL"
    since = (datetime.now() - timedelta(days=DB_DAYS + 1)).isoformat(timespec="seconds")
    rows = await query(f"SELECT {site_col} AS site, path, role, timestamp, bytes, wal_bytes, free_bytes, "
                       "auto_vacuum, disk_free, disk_total FROM db_files WHERE timestamp >= ? "
                       "ORDER BY timestamp", (since,))
    first, last = {}, {}
    for r in rows:
        key = (r["site"], r["path"])
        first.setdefault(key, r)
        last[key] = r
    rates = defaultdict(dict)
    if await table_exists("db_tables"):
        tcols = await table_columns("db_tables")
        tsite = "source_site" if "source_site" in tcols else "NULL"
        seen = {}
        for r in await query(f"SELECT {tsite} AS site, path, name, timestamp, max_rowid FROM db_tables "
                             "WHERE timestamp >= ? ORDER BY timestamp", (since,)):
            k = (r["site"], r["path"], r["name"])
            if k not in seen:
                seen[k] = (r["timestamp"], r["max_rowid"])
                continue
            t0, h0 = seen[k]
            try:
                span = (datetime.fromisoformat(r["timestamp"]) - datetime.fromisoformat(t0)).total_seconds() / 86400
            except (TypeError, ValueError):
                continue
            if span >= 0.5 and h0 is not None and r["max_rowid"] is not None:
                rates[(r["site"], r["path"])][r["name"]] = max(0.0, (r["max_rowid"] - h0) / span)
    # fix 145: what each site found at its latest reading (one time a run), so a database
    # removed since isn't shown from its last reading before
    newest = {}
    for (site, _), r in last.items():
        if str(r["timestamp"] or "") > newest.get(site, ""):
            newest[site] = str(r["timestamp"] or "")
    out = []
    for key, r in last.items():
        if str(r["timestamp"] or "") != newest.get(key[0], ""):
            continue
        f = first[key]
        try:
            span = (datetime.fromisoformat(r["timestamp"]) - datetime.fromisoformat(f["timestamp"])).total_seconds() / 86400
        except (TypeError, ValueError):
            span = 0
        grows = (r["bytes"] - f["bytes"]) / span if span >= 1 and r["bytes"] is not None and f["bytes"] is not None else None
        full_days = (r["disk_free"] / grows) if grows and grows > 0 and r["disk_free"] else None
        top = sorted(rates.get(key, {}).items(), key=lambda kv: -kv[1])[:3]
        out.append({"site": r["site"], "path": r["path"], "name": os.path.basename(r["path"] or ""),
                    "role": r["role"], "bytes": r["bytes"], "wal_bytes": r["wal_bytes"],
                    "free_bytes": r["free_bytes"], "auto_vacuum": r["auto_vacuum"], "disk_free": r["disk_free"],
                    "disk_total": r["disk_total"], "read_at": r["timestamp"], "grows_per_day": grows,
                    "full_in_days": round(full_days) if full_days is not None else None,
                    "busiest_tables": [{"name": n, "rows_per_day": round(v)} for n, v in top if v > 0]})
    out.sort(key=lambda d: (str(d["site"]), -(d["bytes"] or 0)))
    return {"available": True, "databases": out, "days": DB_DAYS}
