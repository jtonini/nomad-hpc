# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""A job's page (fix 56): one job, whatever its state.

    GET /api/job?job_id=&site=   the job as nomad last read it: what it asked
                                 for, where and since when, why it waits,
                                 how it ended; for a running job its nodes'
                                 latest reading; when the site was read

Scoped as the jobs list (Explain) is: the caller's own jobs, a PI's labs'
members', anyone's for staff. A job the caller may not see is answered
exactly like one that doesn't exist, so the answer doesn't tell that it
does. Job numbers are reused, by Slurm and across sites: nomad keeps the
older job of a number given out again as NUMBER@SUBMIT-TIME, and two sites
can each have the number. A link carries the job's id, site and submit time,
which name one job and find it at once through the hub's (source_site,
submit_time) index, under the id it has now if nomad moved it aside since.
Without them, the job with that id (the newest, when several sites have it)
is shown, and the others of its number are listed so the page can offer
them; that search reads the jobs table until nomad indexes job_id (1.17.3),
so it has LOOK_BUDGET seconds.

A job's measurements (job_summary) are nomad's for that id at that site.

No paths: nomad keeps the root and the last part of a job's folder, and
those stay off this page as off every other. (Fix 92: the last parts are
read to tell a practice run, nomad 1.35.1, and dropped before the answer.)
A practice run's answer says its kit (job.practice) and what the hub can
say of it (practice: its title, the notice, its recorded run); what to look
at in its folder comes from the cluster's gate, asked by the page itself.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from starlette.concurrency import run_in_threadpool

from nomad.console.app.api.routes.home import STALE_AFTER_HOURS, _columns, _site_col, _when, is_old_record, live_of
from nomad.console.app.services.access import require_user, visible_users
from nomad.console.app.services.database import get_combined_db_path, query_db
from nomad.console.app.services.jobstates import ACTIVE, RUNNING, base
from nomad.console.app.api.routes.search import TooLong, _Reader
from nomad.console.app.services import practice

router = APIRouter()

MAX_NODES = 16
OTHERS = 5
LOOK_BUDGET = 4.0          # seconds for finding the job without its submit time
# A Slurm number (array and het parts too); nomad keeps the older job of a
# number Slurm gave out again as NUMBER@SUBMIT-TIME (nomad.db.jobkeys), and
# a second one under the same key with ~2 ... ~9. A waiting array's range,
# as squeue writes it, may step (fix 136: 92284_[159-771:3%50]).
_JOB_ID = re.compile(r"^[0-9][0-9_+\[\],:%-]{0,40}"
                     r"(?:@(?:[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}|unknown))?(?:~[0-9]{1,2})?$")
FIELDS = ("job_id", "user_name", "group_name", "account", "partition", "job_name", "state",
          "submit_time", "eligible_time", "start_time", "end_time", "req_cpus", "req_mem_mb",
          "req_gpus", "req_time_seconds", "req_nodes", "runtime_seconds", "wait_time_seconds",
          "node_list", "exit_code", "exit_signal", "failure_reason", "pending_reason",
          "ready_since", "alloc_gpus")


def _quoted(name: str) -> str:
    return '"' + str(name).replace('"', '""') + '"'


def _not_found(job_id: str):
    raise HTTPException(status_code=404, detail=f"Job {job_id} not found")


@router.get("")
async def job(job_id: str = Query(..., max_length=64), site: str | None = Query(None, max_length=64),
              submit_time: str | None = Query(None, max_length=32),
              caller: dict = Depends(require_user)):
    job_id = job_id.strip()
    if not _JOB_ID.match(job_id):
        raise HTTPException(status_code=422, detail="Not a job number.")
    db = get_combined_db_path()
    jcols = await _columns(db, "jobs")
    if not {"job_id", "user_name", "state"} <= jcols:
        _not_found(job_id)
    sc = _site_col(jcols)
    # work_tail: read only to tell a practice run (fix 92), taken out before anything is sent
    fields = ", ".join([f"{sc or 'NULL'} AS site"] + [c for c in FIELDS if c in jcols]
                       + (["work_tail"] if "work_tail" in jcols else []))
    allowed = await visible_users(caller)
    if allowed is not None and not allowed:
        _not_found(job_id)

    # The jobs that had this number: the plain number, those nomad moved
    # aside (NUMBER@...) and the second ones (NUMBER~2): two ranges of job_id,
    # not array tasks (NUMBER_3) or other numbers (NUMBER0).
    number = re.match(r"[^@~]+", job_id).group(0)
    family = ("(job_id = ? OR (job_id >= ? AND job_id < ?) OR (job_id >= ? AND job_id < ?))",
              [number, number + "@", number + "A", number + "~", number + "\x7f"])

    def leads(rd) -> set:
        """The first columns of the jobs table's indexes: (col,) and (col, col2)."""
        out = set()
        for ix in rd.rows("PRAGMA index_list(jobs)"):
            cols = [r["name"] for r in rd.rows(f"PRAGMA index_info({_quoted(ix['name'])})")]
            if cols:
                out |= {tuple(cols[:1]), tuple(cols[:2])}
        return out

    def look(rd, exact: bool, have: set, any_site: bool = False):
        where, args = [family[0]], list(family[1])
        if site is not None and sc and not any_site:
            if exact:
                # The job itself by its site and submit time, through the
                # hub's (source_site, submit_time) index -- under the id it has
                # now if nomad has moved it aside since the link was made.
                where += [f"{sc} = ?", "submit_time = ?"]
                args += [site, submit_time]
            else:
                # "+": not walking the site's index (every row of the site) for
                # the one or two of this number.
                where.append(f"+{sc} = ?")
                args.append(site)
        if allowed is not None:
            # Only the jobs this caller may see. Through the user_name index
            # unless a better one serves the lookup ("+" leaves it aside):
            # (source_site, submit_time) for the exact job, nomad's job_id
            # index (1.17.3) for the others -- a person can have 100,000 jobs.
            better = ((sc, "submit_time") in have) if exact else (("job_id",) in have)
            col = "+user_name" if better else "user_name"
            where.append(f"{col} IN ({','.join('?' * len(allowed))})")
            args += list(allowed)
        # The one asked for first, then the newest. Not in the order of an
        # index ("+"): walking (user_name, submit_time) newest first reads all
        # of a person's jobs for the one or two of this number.
        order = " ORDER BY (job_id = ?) DESC" + (", +submit_time DESC" if "submit_time" in jcols else "") \
            + ", job_id"
        return rd.rows(f"SELECT {fields} FROM jobs WHERE {' AND '.join(where)}{order} LIMIT ?",
                       args + [job_id, OTHERS + 1])

    # With the site and submit time, the one job, at once; the other jobs of
    # its number aren't looked for then (that would read the site's jobs).
    exact = bool(submit_time and site is not None and sc and "submit_time" in jcols)

    def find():
        rd = _Reader(db, LOOK_BUDGET)
        try:
            have = leads(rd)
            got = look(rd, True, have) if exact else []
            if got:
                if ("job_id",) in have:
                    # With nomad's job_id index (1.17.3) the others of its
                    # number cost nothing: listed too.
                    seen = {(r.get("job_id"), r.get("site")) for r in got}
                    got += [r for r in look(rd, False, have, any_site=True)
                            if (r.get("job_id"), r.get("site")) not in seen][:OTHERS]
                return got, True
            return look(rd, False, have), False
        finally:
            rd.close()
    try:
        rows, by_time = await run_in_threadpool(find)
    except TooLong:
        raise HTTPException(status_code=503, detail=(
            f"Finding job {job_id} this way takes too long here; open it from the jobs list.")) from None
    # Without the submit time, the job of that id itself, not another of its
    # number; with it, the job it names, whatever its id now.
    if not rows or (not by_time and rows[0].get("job_id") != job_id):
        _not_found(job_id)
    found = rows[0]
    others = [{"job_id": r.get("job_id"), "site": r.get("site"), "state": r.get("state"),
               "submit_time": r.get("submit_time"), "job_name": r.get("job_name")}
              for r in rows[1:]][:OTHERS]
    # A practice run (fix 92, nomad 1.35.1): its kit, and what the hub can say of it
    known = await run_in_threadpool(practice.names)
    found["practice"] = practice.label(found, known)
    for r in rows[1:]:
        r.pop("work_tail", None)

    now = datetime.now()
    state = base(found.get("state"))
    found["active"] = state in ACTIVE
    found["running"] = state in RUNNING
    found["old_record"] = found["active"] and is_old_record(found, now)
    found["mine"] = found.get("user_name") == (caller.get("username") or "").strip()
    out = {"job": found, "others": others, "nodes": [], "node_count": 0, "site": None, "summary": None}
    if found["practice"]:
        out["practice"] = await run_in_threadpool(practice.about, found["practice"])

    # When nomad last read the site, and for a running job its nodes then.
    ncols = await _columns(db, "node_state")
    nsc = _site_col(ncols)
    the_site = found.get("site")
    if nsc and "timestamp" in ncols and the_site is not None:
        got = await query_db(db, f"SELECT MAX(timestamp) AS t FROM node_state WHERE {nsc} = ?", (the_site,))
        as_of = got[0]["t"] if got else None
        read = _when(as_of)
        out["site"] = {"name": the_site, "as_of": as_of,
                       "stale": read is None or now - read > timedelta(hours=STALE_AFTER_HOURS)}
        if found["running"] and not found["old_record"] and found.get("node_list") and as_of:
            try:
                from nomad.hostlist import expand_hostlist
                names = expand_hostlist(found["node_list"])
            except Exception:
                names = [n for n in str(found["node_list"]).split(",") if n]
            out["node_count"] = len(names)
            names = names[:MAX_NODES]
            want = [c for c in ("state", "cpus_total", "cpus_alloc", "cpu_load", "memory_total_mb",
                                "memory_alloc_mb", "gres") if c in ncols]
            if names and want:
                out["nodes"] = await query_db(
                    db, f"SELECT node_name AS node, {', '.join(want)} FROM node_state WHERE {nsc} = ? "
                        f"AND timestamp = ? AND node_name IN ({','.join('?' * len(names))}) ORDER BY node_name",
                    tuple([the_site, as_of] + names))

    # What it uses now, for a running job its site reads (fix 87: nomad 1.32's job_live).
    if found["running"] and not found["old_record"]:
        try:
            await live_of(db, [found])
        except Exception:
            pass

    # What it used, for an ended job nomad measured.
    if not found["active"]:
        scols = await _columns(db, "job_summary")
        # max_tasks (fix 88): a job of several tasks has its largest task's peak, not its own.
        want = [c for c in ("peak_memory_gb", "avg_memory_gb", "peak_cpu_percent", "avg_cpu_percent",
                            "used_gpu", "avg_gpu_util", "health_score", "max_tasks") if c in scols]
        if "job_id" in scols and want:
            ssc = _site_col(scols)
            cond, sargs = "job_id = ?", [job_id]
            if ssc and the_site is not None:
                cond += f" AND {ssc} = ?"
                sargs.append(the_site)
            got = await query_db(db, f"SELECT {', '.join(want)} FROM job_summary WHERE {cond} LIMIT 1",
                                 tuple(sargs))
            out["summary"] = got[0] if got else None
    return out
