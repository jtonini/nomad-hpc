# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Research groups and courses: each group's jobs over a window (fix 66).

For every research group (and course) the groups collector knows: its
current members (as nomad's labs count them: listed now, with an account),
how many ran jobs, and their jobs that ended in the last ``days`` days by
nomad's own reckoning (nomad.facts.jobs, the same as Labs and Needs
attention): jobs, the share that failed, timed out or ran out of memory
of those that ran to an end (node failures and cancelled jobs apart), the
median wait from when a job could start, core-hours and the share used,
GPU jobs and how busy their GPUs were; site by site when a group's row
opens (/sites); and the median member's score (/scores) over the same
members, so the report under a row and the row agree.

A user can belong to several groups (a student in a course who is also in a
lab): their jobs count toward each, so group totals overlap and must not be
summed; the answer says how many users that is.

Flags need enough jobs behind them (MIN_JOBS of their kind, and MIN_FAILED
failures), so one job never flags a group. From the combined database, as
Labs and the reports read it.

Staff only: the figures are about other people.
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from starlette.concurrency import run_in_threadpool

from nomad.console.app.services import answers
from nomad.console.app.services.access import require_user
from nomad.console.app.services.answers import kept
from nomad.console.app.services.database import get_combined_db_path

router = APIRouter()

PERIODS = (7, 30, 90)
LONG_WAIT_MIN = 24 * 60          # a median wait of a day or more: long queues
HIGH_FAILED_PCT = 15             # failed, timed out or out of memory, of those that ran to an end
LOW_GPU_PCT = 30                 # GPUs busy under this share, over GPU-hours measured
MIN_JOBS = 10                    # a flag rests on at least this many jobs of its kind
MIN_FAILED = 3                   # and a failure-rate flag on at least this many failures
PROBLEMS = ("failed", "timeout", "out_of_memory")


def _is_research_group(name: str) -> bool:
    """Whether a group represents a research unit rather than a role.

    Everyone belongs to groups like 'people' or 'student'; showing them as
    research groups would count nearly the whole user base in each. Sites name
    their research units differently, so both the exclusions and an optional
    positive pattern are configurable.
    """
    import re
    from nomad.console.app.core.config import settings
    if not name:
        return False
    if name.lower() in {g.lower() for g in settings.GROUPS_EXCLUDE}:
        return False
    if settings.GROUPS_PATTERN:
        return re.search(settings.GROUPS_PATTERN, name) is not None
    return True


def _nomad():
    """nomad's facts, or a 503 saying which nomad this page needs."""
    try:
        from nomad import facts
        from nomad.edu.progress import memory_ceilings
        from nomad.facts import jobs as jobfacts
        from nomad.facts._common import fetch, window
        return facts, jobfacts, memory_ceilings, fetch, window
    except ImportError:
        try:
            from nomad import __version__ as v
        except Exception:
            v = "unknown"
        raise HTTPException(status_code=503, detail=(
            f"Groups need nomad 1.10.1 or later where the Console runs (this Console's is {v}). "
            "Upgrade nomad in the Console's environment and restart the Console.")) from None


def _asked(caller: dict, days: int) -> None:
    if caller.get("role") not in ("admin", "operator"):
        raise HTTPException(status_code=403,
                            detail="Group data is available to administrators only")
    if days not in PERIODS:
        raise HTTPException(status_code=422, detail="days is 7, 30 or 90")


@router.get("/")
async def get_groups(days: int = Query(30), caller: dict = Depends(require_user)):
    """Every research group's members and jobs over ``days`` (7, 30 or 90).
    Administrators and operators only."""
    _asked(caller, days)
    _nomad()
    # The same for every administrator; worked out once per sync (fix 43).
    # The combined database, as Labs and the group reports read it.
    db = get_combined_db_path()
    return await kept(("groups", str(db), days), lambda: _groups(db, days), paths=_watched(db))


@router.get("/sites")
async def group_sites(group: str = Query(..., min_length=1, max_length=256), days: int = Query(30),
                      caller: dict = Depends(require_user)):
    """One group's jobs over ``days``, site by site (when its row opens)."""
    _asked(caller, days)
    _nomad()
    db = get_combined_db_path()
    return await kept(("group-sites", str(db), days, group), lambda: _sites(db, group, days),
                      paths=_watched(db))


@router.get("/scores")
async def group_scores(days: int = Query(30), caller: dict = Depends(require_user)):
    """Each research group's median member score over ``days``: the
    members as Groups counts them, scored as People over time scores them."""
    _asked(caller, days)
    _nomad()
    from nomad.console.app.api.routes.edu import _population_module
    popmod = _population_module()
    db = get_combined_db_path()

    async def compute():
        pop = await answers.population(popmod, db, days)
        return await run_in_threadpool(_scores, db, pop, days)
    return await kept(("group-scores", str(db), days), compute, paths=_watched(db))


def _gpu_use(conn, since: str, until: str) -> dict:
    """{user: [(GPU busy %, GPU-hours), ...]} over jobs that ended in the
    window with a GPU measurement (job_summary.avg_gpu_util: the job's
    nodes' GPUs on average while it ran)."""
    from nomad.facts._common import columns, fetch
    jc, sc = columns(conn, "jobs"), columns(conn, "job_summary")
    if not {"job_id", "user_name", "end_time"} <= jc or not {"job_id", "avg_gpu_util"} <= sc:
        return {}
    # The same job number at more than one site; a job with no site joins its own.
    same = " AND js.source_site IS j.source_site" if "source_site" in jc and "source_site" in sc else ""
    gpus = "j.req_gpus" if "req_gpus" in jc else "1"
    runtime = "j.runtime_seconds" if "runtime_seconds" in jc else "NULL"
    out: dict = {}
    for r in fetch(conn, f"SELECT j.user_name AS u, js.avg_gpu_util AS g, {gpus} AS n, {runtime} AS t "
                         f"FROM jobs j JOIN job_summary js ON js.job_id = j.job_id{same} "
                         "WHERE j.end_time >= ? AND j.end_time <= ? AND js.avg_gpu_util IS NOT NULL",
                   [since, until]):
        try:
            n, t = max(float(r["n"] or 1), 1.0), float(r["t"] or 0)
        except (TypeError, ValueError):
            n, t = 1.0, 0.0
        out.setdefault(r["u"], []).append((float(r["g"]), n * max(t, 0) / 3600))
    return out


def _busy(uses: list) -> float | None:
    """GPU busy share over GPU-hours (each job counted alike when none has a run time)."""
    if not uses:
        return None
    hours = sum(h for _, h in uses)
    if hours > 0:
        return round(sum(g * h for g, h in uses) / hours, 1)
    return round(sum(g for g, _ in uses) / len(uses), 1)


def current_roster(conn):
    """group -> (its members now, sorted; how many it lists without an
    account), as nomad's labs count them (nomad.config.access): listed in the
    groups collector's latest run, with an account. Each site's latest run
    is looked up once; then one query per group."""
    try:
        from nomad.config.access import _membership_rows
        rows_of = _membership_rows(conn)
    except ImportError:                 # another nomad: its public functions, a group at a time
        from nomad.config.access import membership_counts, members_lookup
        _, members_of = members_lookup(conn)
        return lambda g: (sorted(members_of(g)), membership_counts(conn, g).get("no_account", 0))

    def roster(group: str):
        rows = rows_of(group)
        members = {u for u, current, account in rows if u and current and account is not False}
        listed_now = {u for u, current, _ in rows if u and current}
        return sorted(members), len(listed_now - members)
    return roster


def _not_labs() -> set:
    """The groups nomad.toml says are never labs ([console.labs] not_labs,
    nomad 1.17.10): not shown here either."""
    try:
        from nomad.config.access import access_from

        from nomad.console.app.api.routes.v1 import _config
        return set(getattr(access_from(_config(), log=False), "not_labs", ()) or ())
    except Exception:
        return set()


def _watched(db) -> list:
    """What a kept answer here rests on: the database, and nomad.toml (its
    not_labs)."""
    try:
        from nomad.config import find_config
        found = find_config()
    except Exception:
        found = None
    return [db] + ([found] if found else [])


def _research_groups(conn, fetch) -> list:
    """The research groups the groups collector lists; none before it has run."""
    import sqlite3
    try:
        names = [r["g"] for r in fetch(conn, "SELECT DISTINCT group_name AS g FROM group_membership "
                                             "WHERE group_name IS NOT NULL ORDER BY 1")]
    except sqlite3.OperationalError:
        return []
    hidden = _not_labs()
    return [g for g in names if _is_research_group(g) and g not in hidden]


def _figures(st: dict | None) -> dict:
    st = st or {}
    cores, mem, waits = st.get("core_hours") or {}, st.get("memory") or {}, st.get("wait_minutes") or {}
    outcomes = st.get("outcomes") or {}
    ended = st.get("ran_to_an_end", 0) or 0
    return {"jobs": st.get("finished", 0) or 0, "failed_pct": st.get("failed_pct"),
            "outcomes": outcomes, "ran_to_an_end": ended,
            # what the failure share is a share of: node failures are the machine's
            "judged": ended - (outcomes.get("node_fail", 0) or 0),
            "problems": sum(outcomes.get(k, 0) or 0 for k in PROBLEMS),
            "wait_median_min": waits.get("median"), "wait_p90_min": waits.get("p90"),
            "wait_jobs": waits.get("jobs", 0) or 0,
            "core_hours": cores.get("requested"), "cpu_used_pct": cores.get("used_pct"),
            "memory_used_pct": mem.get("used_pct")}


def _flags(fig: dict, gpu_jobs: int, gpu_busy) -> list:
    """What stands out, each resting on enough jobs to say so."""
    out = []
    if (fig["wait_median_min"] or 0) >= LONG_WAIT_MIN and fig["wait_jobs"] >= MIN_JOBS:
        out.append("high_wait")
    if (fig["failed_pct"] is not None and fig["failed_pct"] >= HIGH_FAILED_PCT
            and fig["judged"] >= MIN_JOBS and fig["problems"] >= MIN_FAILED):
        out.append("high_failures")
    if gpu_busy is not None and gpu_busy < LOW_GPU_PCT and gpu_jobs >= MIN_JOBS:
        out.append("gpu_underused")
    return out


def _groups(db, days: int) -> dict:
    facts, jobfacts, memory_ceilings, fetch, window = _nomad()
    from nomad.console.app.core.config import settings
    now = datetime.now()
    since, until, win = window(days, now)
    conn = facts.open_readonly(db)
    try:
        names = _research_groups(conn, fetch)
        roster = current_roster(conn)
        rosters = {g: roster(g) for g in names}
        everyone = {u for members, _ in rosters.values() for u in members}
        # Only the members' jobs: on a hub most jobs in a window can be anyone's.
        rows = jobfacts.finished_rows(conn, since, until, users=everyone) or []
        by_user: dict = {}
        for r in rows:
            by_user.setdefault(r.get("user_name"), []).append(r)
        gpus = _gpu_use(conn, since, until)
        ceilings = memory_ceilings(conn)
        groups, per_user = [], {}
        for g in names:
            members, no_account = rosters[g]
            if not members:
                continue
            for u in members:
                per_user[u] = per_user.get(u, 0) + 1
            mine = [r for u in members for r in by_user.get(u, ())]
            fig = _figures(jobfacts.summarize(mine, ceilings))
            uses = [x for u in members for x in gpus.get(u, ())]
            busy = _busy(uses)
            groups.append({
                "name": g, "members": len(members),
                "active_members": len({r.get("user_name") for r in mine}),
                "listed_without_account": no_account,
                "member_list": members, **fig,
                "gpu_jobs": len(uses), "gpu_busy_pct": busy,
                "flags": _flags(fig, len(uses), busy),
            })
    finally:
        conn.close()
    groups.sort(key=lambda x: (-x["jobs"], x["name"]))
    multi = sum(1 for n in per_user.values() if n > 1)
    note = ("Users can belong to several groups: their jobs count toward each, so group totals "
            "overlap and must not be summed.")
    if multi:
        note = (f"{multi} of {len(per_user)} members belong to more than one group; their jobs count "
                "toward each, so group totals overlap and must not be summed.")
    return {"groups": groups, "window": win, "days": days, "note": note,
            "overlap": {"multi_group_users": multi, "total_users": len(per_user)},
            "pattern": settings.GROUPS_PATTERN or None,
            "limits": {"long_wait_min": LONG_WAIT_MIN, "high_failed_pct": HIGH_FAILED_PCT,
                       "low_gpu_pct": LOW_GPU_PCT, "min_jobs": MIN_JOBS, "min_failed": MIN_FAILED}}


def _sites(db, group: str, days: int) -> dict:
    facts, jobfacts, memory_ceilings, fetch, window = _nomad()
    since, until, win = window(days, datetime.now())
    conn = facts.open_readonly(db)
    try:
        members, _ = current_roster(conn)(group)
        rows = (jobfacts.finished_rows(conn, since, until, users=members) or []) if members else []
        ceilings = memory_ceilings(conn)
        by_site: dict = {}
        for r in rows:
            by_site.setdefault(r.get("site"), []).append(r)
        sites = sorted(({"site": s, **_figures(jobfacts.summarize(rs, ceilings))}
                        for s, rs in by_site.items()), key=lambda x: (-x["jobs"], str(x["site"] or "")))
    finally:
        conn.close()
    return {"group": group, "days": days, "window": win, "sites": sites}


def _scores(db, pop, days: int) -> dict:
    import statistics
    facts, _, _, fetch, _ = _nomad()
    conn = facts.open_readonly(db)
    try:
        roster = current_roster(conn)
        out = {}
        for g in _research_groups(conn, fetch):
            members, _ = roster(g)
            scored = [pop.people[u].overall for u in members
                      if u in pop.people and pop.people[u].overall is not None]
            if members:
                out[g] = {"median": round(statistics.median(scored), 1) if scored else None,
                          "people": len(scored)}
    finally:
        conn.close()
    return {"days": days, "scores": out}
