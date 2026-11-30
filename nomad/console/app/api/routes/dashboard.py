"""Dashboard endpoints — cluster overview and summary stats."""

import os
import statistics
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query

from nomad.console.app.services import answers
from nomad.console.app.services.access import require_user, visible_users
from nomad.console.app.services.database import (
    get_db_path, latest_snapshot_join, query, query_one, table_columns,
)

router = APIRouter()


# ── What a node's state means ──
# Slurm composes states ("IDLE+DRAIN", "MIXED+DRAIN", "DOWN+NOT_RESPONDING",
# "IDLE+CLOUD+POWERED_DOWN") and marks a node that has stopped responding
# with "*" ("IDLE*", "DOWN*+DRAIN"). A node counts as available only if
# nothing in its state says otherwise. Before, only DOWN/DRAIN/ERROR/FAIL
# did, so a node that had stopped responding still counted as healthy.
_DOWN = {"DOWN", "FAIL", "FAILING", "FAILG", "NOT_RESPONDING", "NO_RESPOND",
         "UNKNOWN", "UNK", "INVALID", "INVALID_REG", "INVAL", "ERROR"}
_DRAIN = {"DRAIN", "DRAINED", "DRAINING", "DRNG"}


def _node_condition(state) -> str:
    """'up', 'drained' or 'down' for a Slurm node state string."""
    s = str(state or "").strip().upper()
    if not s or "*" in s:
        return "down"                        # no state, or not responding
    tokens = {t.strip("~#%$@^!-") for t in s.split("+")}
    if tokens & _DOWN:
        return "down"
    if tokens & _DRAIN:
        return "drained"
    return "up"


def _gpu_count(gres) -> int:
    """GPUs on a node from its GRES: 'gpu:a100:4(S:0-1)' -> 4, 'gpu:2,gpu:t4:1' -> 3."""
    total = 0
    for part in str(gres or "").split(","):
        part = part.strip()
        if not part.lower().startswith("gpu"):
            continue
        fields = part.split("(")[0].split(":")
        count = next((f for f in reversed(fields[1:]) if f.isdigit()), None)
        total += int(count) if count else 1
    return total


def _age_hours(ts, now: datetime):
    try:
        t = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if t.tzinfo is not None:                 # collectors write local time; allow UTC too
        t = t.astimezone().replace(tzinfo=None)
    return round((now - t).total_seconds() / 3600, 2)


def _median(values):
    return statistics.median(values) if values else None


def _quantile(values, q):
    values = sorted(values)
    return values[min(len(values) - 1, int(q * len(values)))] if values else None


def _pct(part, whole):
    return round(100 * part / whole, 1) if whole else None


def _col(cols: set, alias: str, name: str) -> str:
    """alias.name if the table has that column, else NULL -- sites' schemas differ."""
    return f"{alias}.{name}" if name in cols else f"NULL AS {name}"


STALE_AFTER_HOURS = 2
FAILED_STATES = ("FAILED", "TIMEOUT", "OUT_OF_MEMORY", "NODE_FAIL")

# The dashboard refreshes every few seconds, but what it reads changes only
# when the hub syncs (every 20 minutes) or a collector writes. Its answer is
# kept for a minute, or until the database file changes.
CACHE_SECONDS = 60
_CACHE: dict = {}


def _db_identity() -> tuple:
    path = get_db_path()
    try:
        st = os.stat(path)
        return (os.path.realpath(path), st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        return (str(path),)


@router.get("/summary")
async def dashboard_summary(days: int = Query(30, ge=1, le=365),
                            caller: dict = Depends(require_user)):
    """The clusters now, and their jobs over the last `days` days.

    "Now" comes from each cluster's OWN latest reading, and a cluster that has
    stopped reporting is named rather than averaged in. Everything about jobs
    is limited to the window and says how many jobs it rests on; nothing that
    was not measured is shown as a number.
    """
    show_top_users = (await visible_users(caller)) is None
    key = (_db_identity(), days, show_top_users)
    hit = _CACHE.get(key)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    result = await _summary(days, show_top_users)
    _CACHE[key] = (time.monotonic(), result)
    while len(_CACHE) > 8:                   # a few windows, staff and not
        _CACHE.pop(next(iter(_CACHE)))
    return result


async def _summary(days: int, show_top_users: bool) -> dict:
    now = datetime.now()
    since = (now - timedelta(days=days)).isoformat(timespec="seconds")
    # Slurm writes "Unknown" as the end of a job still running; a string
    # comparison would put that after any date, so the window is closed.
    until = (now + timedelta(days=1)).isoformat(timespec="seconds")

    # ── Nodes, now ──
    ncols = await table_columns("node_state")
    node_rows = []
    if {"node_name", "state", "timestamp"} <= ncols:
        site = ("COALESCE(ns.source_site, ns.cluster)" if {"source_site", "cluster"} <= ncols
                else "ns.source_site" if "source_site" in ncols
                else "ns.cluster" if "cluster" in ncols else "NULL")
        extra = ", ".join(_col(ncols, "ns", c) for c in (
            "cpus_total", "cpus_alloc", "memory_total_mb", "memory_alloc_mb", "gres", "reason"))
        node_rows = await query(
            f"SELECT ns.node_name, ns.state, ns.timestamp, {extra}, {site} AS site "
            "FROM node_state ns " + await latest_snapshot_join("node_state", "ns"))

    clusters: dict[str, dict] = {}
    for n in node_rows:
        s = n.get("site") or "unknown"
        if s not in clusters:
            age = _age_hours(n.get("timestamp"), now)
            clusters[s] = {"site": s, "last_reported": n.get("timestamp"), "age_hours": age,
                           "stale": age is None or age > STALE_AFTER_HOURS,
                           "nodes": 0, "unavailable": 0}
        clusters[s]["nodes"] += 1

    counts = {"up": 0, "drained": 0, "down": 0, "not_reporting": 0}
    unavailable = []
    cpus = mem_mb = gpus = 0                  # everything, as last reported
    cur_cpus = cur_alloc = cur_mem = cur_mem_alloc = 0   # reporting clusters only
    for n in node_rows:
        c = clusters[n.get("site") or "unknown"]
        cpus += n.get("cpus_total") or 0
        mem_mb += n.get("memory_total_mb") or 0
        gpus += _gpu_count(n.get("gres"))
        if c["stale"]:
            # Its last reading is not the state now, so it is neither up nor down.
            counts["not_reporting"] += 1
            continue
        condition = _node_condition(n.get("state"))
        counts[condition] += 1
        if condition != "up":
            c["unavailable"] += 1
            # Slurm's reason is free text an admin wrote ("jsmith's job wedged
            # it", "[admin@...]"): for staff only, as on /api/v1/sites.
            unavailable.append({"node": n["node_name"], "site": c["site"],
                                "condition": condition, "state": n.get("state"),
                                "reason": n.get("reason") if show_top_users else None})
        cur_cpus += n.get("cpus_total") or 0
        cur_alloc += n.get("cpus_alloc") or 0
        cur_mem += n.get("memory_total_mb") or 0
        cur_mem_alloc += n.get("memory_alloc_mb") or 0
    reporting = sorted(c["site"] for c in clusters.values() if not c["stale"])

    # ── GPU use, now: DCGM's measured utilization only ──
    # nvidia-smi's "utilization" is the share of time any kernel ran, however
    # little of the GPU it used; a GPU at 100% by that measure can be nearly
    # idle. Only DCGM's reading is shown, and only if it is recent.
    gpu_util = gpu_measured = None
    gpu_sources: list[str] = []
    gcols = await table_columns("gpu_stats")
    recent = (now - timedelta(hours=STALE_AFTER_HOURS)).isoformat(timespec="seconds")
    # Only readings from the clusters counted above: the GPU count comes from
    # their nodes, so a GPU elsewhere (a workstation) must not be in the share.
    in_sites, site_args = "", ()
    if "source_site" in gcols and clusters:
        in_sites = f" AND source_site IN ({','.join('?' * len(reporting))})" if reporting else " AND 0"
        site_args = tuple(reporting)
    if {"timestamp", "data_source"} <= gcols:
        gpu_sources = [r["data_source"] for r in await query(
            f"SELECT DISTINCT data_source FROM gpu_stats WHERE timestamp >= ?{in_sites}",
            (recent, *site_args)) if r["data_source"]]
    if "dcgm" in gpu_sources and {"real_util_pct", "node_name", "gpu_index"} <= gcols:
        keys = (["source_site"] if "source_site" in gcols else []) + ["node_name", "gpu_index"]
        on = " AND ".join(f"g.{k} = l.{k}" for k in keys)
        rows = await query(
            "SELECT g.real_util_pct AS util FROM gpu_stats g "
            f"JOIN (SELECT {', '.join(keys)}, MAX(timestamp) AS t FROM gpu_stats "
            f"      WHERE data_source = 'dcgm' AND timestamp >= ?{in_sites} "
            f"      GROUP BY {', '.join(keys)}) l ON {on} AND g.timestamp = l.t "
            "WHERE g.data_source = 'dcgm' AND g.real_util_pct IS NOT NULL", (recent, *site_args))
        if rows:
            gpu_measured = len(rows)
            gpu_util = round(sum(r["util"] for r in rows) / len(rows), 1)

    # ── Jobs that finished in the window ──
    jcols = await table_columns("jobs")
    by_state: dict = {}
    measured = []
    per_person: list[int] = []
    if {"state", "end_time"} <= jcols:
        rows = await query(
            "SELECT CASE WHEN instr(j.state, ' by ') > 0 "
            "THEN substr(j.state, 1, instr(j.state, ' by ') - 1) ELSE j.state END AS state, "
            "COUNT(*) AS count FROM jobs j WHERE j.end_time >= ? AND j.end_time <= ? "
            "GROUP BY 1 ORDER BY 2 DESC", (since, until))
        by_state = {r["state"]: r["count"] for r in rows if r["state"]}
        if "user_name" in jcols:
            per_person = [r["n"] for r in await query(
                "SELECT COUNT(*) AS n FROM jobs j WHERE j.end_time >= ? AND j.end_time <= ? "
                "GROUP BY j.user_name ORDER BY n DESC", (since, until))]

        # Measured use, from job_summary matched on job ID and, where both
        # tables say, on site -- the same job ID exists at more than one site.
        scols = await table_columns("job_summary")
        if {"job_id"} <= scols and "job_id" in jcols:
            same_site = (" AND js.source_site = j.source_site"
                         if "source_site" in jcols and "source_site" in scols else "")
            measured = await query(
                f"SELECT {_col(scols, 'js', 'avg_cpu_percent')}, "
                f"{_col(scols, 'js', 'peak_memory_gb')}, {_col(jcols, 'j', 'req_mem_mb')}, "
                f"{_col(jcols, 'j', 'user_name')}, {_col(jcols, 'j', 'req_cpus')}, "
                f"{_col(jcols, 'j', 'runtime_seconds')}, "
                f"{'j.source_site' if 'source_site' in jcols else 'j.cluster' if 'cluster' in jcols else 'NULL'} AS site "
                f"FROM jobs j JOIN job_summary js ON js.job_id = j.job_id{same_site} "
                "WHERE j.end_time >= ? AND j.end_time <= ?", (since, until))
    finished = sum(by_state.values())
    failed = sum(by_state.get(s, 0) for s in FAILED_STATES)

    # A job with no CPU or memory reading has no number here -- not a zero.
    cpu_jobs = [r for r in measured if (r["avg_cpu_percent"] or 0) > 0]
    # A memory reading above the largest node at its site isn't one: Slurm's
    # jobacct_gather/linux adds up every process's RSS, counting shared memory
    # once per process (one cluster reported 7 TB for one job). Such readings are
    # left out and counted, as nomad's scoring does from 1.7.10.
    ceilings: dict = {}
    for n in node_rows:
        s = n.get("site") or "unknown"
        ceilings[s] = max(ceilings.get(s, 0), n.get("memory_total_mb") or 0)

    def possible(r) -> bool:
        c = ceilings.get(r.get("site")) or (
            next(iter(ceilings.values())) if len(ceilings) == 1 else 0)
        return not c or (r["peak_memory_gb"] or 0) * 1024 <= c

    impossible = sum(1 for r in measured if (r["peak_memory_gb"] or 0) > 0 and not possible(r))
    mem_jobs = [r for r in measured
                if (r["peak_memory_gb"] or 0) > 0 and (r["req_mem_mb"] or 0) > 0 and possible(r)]
    cpu = [r["avg_cpu_percent"] for r in cpu_jobs]
    peak = [r["peak_memory_gb"] for r in measured if (r["peak_memory_gb"] or 0) > 0 and possible(r)]
    mem_share = [100 * r["peak_memory_gb"] * 1024 / r["req_mem_mb"] for r in mem_jobs]

    # One person can run most of the jobs (94% on the hub in September 2026),
    # so "the median job" is that person's job. Two views that one busy
    # person can't swamp:
    #   * how much of what jobs were given got used, weighted by size and
    #     length -- core-hours used over core-hours requested; memory at peak
    #     over memory requested, by memory-hours. This is the capacity view.
    #   * the median person, over each person's own median job -- the same
    #     "median person" as the proficiency tile.
    def weighted(rows, used, held):
        h = sum(held(r) for r in rows)
        return round(100 * sum(used(r) for r in rows) / h, 1) if h else None

    def hours(r):
        return r["runtime_seconds"] or 0

    core_hours = weighted(
        [r for r in cpu_jobs if (r["req_cpus"] or 0) > 0 and hours(r) > 0],
        lambda r: r["avg_cpu_percent"] / 100 * r["req_cpus"] * hours(r),
        lambda r: r["req_cpus"] * hours(r))
    memory_hours = weighted(
        [r for r in mem_jobs if hours(r) > 0],
        lambda r: r["peak_memory_gb"] * 1024 * hours(r),
        lambda r: r["req_mem_mb"] * hours(r))

    def person_median(rows, value):
        by: dict = {}
        for r in rows:
            by.setdefault(r["user_name"], []).append(value(r))
        return (round(_median([_median(v) for v in by.values()]), 1) if by else None), len(by)

    cpu_person, cpu_people = person_median(cpu_jobs, lambda r: r["avg_cpu_percent"])
    mem_person, mem_people = person_median(
        mem_jobs, lambda r: 100 * r["peak_memory_gb"] * 1024 / r["req_mem_mb"])

    # ── Proficiency: the same scores as Trajectory and Group Reports ──
    proficiency = (await _proficiency(days) if {"user_name", "state", "end_time"} <= jcols
                   else {"people": 0, "jobs": 0, "scored_jobs": 0})

    # Top users by jobs in the window. A leaderboard names other people, so it
    # is for admins and operators only; for anyone else the key is absent.
    top_users = None
    if show_top_users and {"user_name", "state", "end_time"} <= jcols:
        failed_in = ", ".join(f"'{s}'" for s in FAILED_STATES)
        # Which way each person's jobs failed (fix 52): running out of memory
        # and of time are a request to change, an error is the job's own.
        each = "".join(f"SUM(CASE WHEN j.state = '{s}' THEN 1 ELSE 0 END) AS f_{s.lower()}, "
                       for s in FAILED_STATES)
        top_users = await query(
            "SELECT j.user_name, COUNT(*) AS job_count, "
            "SUM(CASE WHEN j.state = 'COMPLETED' THEN 1 ELSE 0 END) AS completed, "
            f"{each}"
            f"SUM(CASE WHEN j.state IN ({failed_in}) THEN 1 ELSE 0 END) AS failed "
            "FROM jobs j WHERE j.end_time >= ? AND j.end_time <= ? "
            "GROUP BY j.user_name ORDER BY job_count DESC LIMIT 10", (since, until))
        for u in top_users:
            u["failed_by"] = {s: u.pop(f"f_{s.lower()}") or 0 for s in FAILED_STATES}

    return {
        "days": days,
        "since": since,
        "nodes": {
            "total": len(node_rows),
            **counts,
            "unavailable": sorted(unavailable, key=lambda u: (u["site"], u["node"]))[:25],
            "unavailable_total": len(unavailable),
        },
        # One entry per Slurm cluster, with how current its reading is.
        "clusters": sorted(clusters.values(), key=lambda c: c["site"]),
        "capacity": {
            "cpus": cpus,
            "memory_gb": round(mem_mb / 1024, 1),
            "gpus": gpus,
            # Allocation is what Slurm has handed out now, on the clusters
            # reporting now.
            "cpus_allocated_percent": _pct(cur_alloc, cur_cpus),
            "memory_allocated_percent": _pct(cur_mem_alloc, cur_mem),
            "reporting_clusters": reporting,
            "gpu_real_util_percent": gpu_util,
            "gpu_measured": gpu_measured,
            "gpu_sources": gpu_sources,
        },
        "jobs": {
            "finished": finished,
            "by_state": by_state,
            "failed": failed,
            "failed_percent": _pct(failed, finished),
            "measured": len(measured),
            "people": len(per_person),
            # share of the jobs run by the busiest person; no name, for anyone
            "busiest_person_percent": _pct(per_person[0], finished) if per_person else None,
        },
        "efficiency": {
            "cpu_core_hours_percent": core_hours,
            "cpu_person_median_percent": cpu_person,
            "cpu_people": cpu_people,
            "memory_hours_percent": memory_hours,
            "memory_person_median_percent": mem_person,
            "memory_people": mem_people,
            "memory_impossible": impossible,
            "cpu_jobs": len(cpu),
            "cpu_median_percent": round(_median(cpu), 1) if cpu else None,
            "cpu_under_quarter_percent": _pct(sum(1 for v in cpu if v < 25), len(cpu)),
            "memory_jobs": len(mem_share),
            "memory_median_percent": round(_median(mem_share), 1) if mem_share else None,
            "memory_under_quarter_percent": _pct(sum(1 for v in mem_share if v < 25), len(mem_share)),
            "peak_memory_median_gb": round(_median(peak), 2) if peak else None,
            "peak_memory_p90_gb": round(_quantile(peak, 0.9), 1) if peak else None,
        },
        "proficiency": proficiency,
        "top_users": top_users,
        "storage": await _with_space(await _storage(now)),
        "cloud": await _cloud(),
    }


async def _proficiency(days: int):
    """Median proficiency over people with measured jobs.

    From nomad.edu.population, so the figure agrees with Trajectory and
    Group Reports. Scored once per database change, off the event loop.
    None when the nomad installed here is too old to have it.
    """
    try:
        from nomad.edu import population as popmod
    except ImportError:
        return None
    try:
        pop = await answers.population(popmod, get_db_path(), days)
    except Exception as exc:                 # say so; don't take the page down
        return {"people": 0, "error": f"{type(exc).__name__}: {exc}"}
    scored = [p for p in pop.people.values() if p.overall is not None]
    if not scored:
        return {"people": 0, "jobs": pop.jobs, "scored_jobs": pop.scored_jobs}
    overall = sorted(p.overall for p in scored)
    if len(overall) >= 4:
        q = statistics.quantiles(overall, n=4, method="inclusive")
        p25, p75 = round(q[0], 1), round(q[2], 1)
    else:
        p25 = p75 = None
    below: dict[str, int] = {}
    for p in scored:
        for d in p.needs_work:
            below[d] = below.get(d, 0) + 1
    common = max(below.items(), key=lambda kv: kv[1]) if below else None
    return {
        "people": len(scored),
        "median": round(statistics.median(overall), 1),
        "p25": p25, "p75": p75,
        "jobs": pop.jobs, "scored_jobs": pop.scored_jobs,
        "common_issue": {"dimension": common[0], "people": common[1]} if common else None,
    }


# ── Storage ──
STORAGE_TREND_DAYS = 30        # growth is read from this many days of readings
STORAGE_MIN_TREND_DAYS = 7     # fewer days than this is too little to project
STORAGE_HORIZON_DAYS = 730     # "full in" further out than this isn't a date


def _slope_per_day(points: list[tuple[float, float]]) -> float | None:
    """Least-squares slope of (day, bytes) points, in bytes per day."""
    n = len(points)
    if n < 2:
        return None
    mx = sum(x for x, _ in points) / n
    my = sum(y for _, y in points) / n
    sxx = sum((x - mx) ** 2 for x, _ in points)
    if not sxx:
        return None
    return sum((x - mx) * (y - my) for x, y in points) / sxx


def storage_space(rows: list[dict], servers: list[dict]) -> list[dict]:
    """Each filesystem's "who holds the space" (Diagnostics > Storage, fix 49):
    the storage server path it is, when nomad-storage.sh reads one. That is the
    same path on a server named as the row's site (its own disks), or on a
    server the row's site reads (a cluster's /home, read by that cluster from
    its storage server); a server of copies only when nothing else fits.
    Aggregate facts only, for everyone: who may open it is for the page."""
    for r in rows:
        found, rank = None, 9
        for s in servers:
            if not any(p.get("path") == r.get("path") for p in s.get("paths") or ()):
                continue
            if s.get("server") == r.get("site"):
                this = 0
            elif r.get("site") in (s.get("sites") or ()):
                this = 2 if s.get("copy_of") else 1
            else:
                continue
            if this < rank:
                found, rank = s["server"], this
        r["space"] = {"server": found, "path": r["path"]} if found else None
    return rows


async def _with_space(rows: list[dict]) -> list[dict]:
    for r in rows:
        r["space"] = None
    if not rows:
        return rows
    try:
        from nomad.console.app.services import storage_use as svc
        if not svc.available():
            return rows
        from nomad.console.app.api.routes.storage_use import _meta
        meta = await _meta()
    except Exception:                   # no readings, or the database is busy: no links
        return rows
    return storage_space(rows, meta.get("servers") or [])


async def _storage(now: datetime) -> list[dict]:
    """Every filesystem each site monitors: how full it is now, how fast it
    grew over the last 30 days, and when it would be full at that rate.

    Aggregate capacity only -- nothing about people -- so it is for everyone.
    Growth is a least-squares trend over daily averages, not the difference
    between two readings, so one cleanup or one burst doesn't set the
    projection. A filesystem two sites both mount shows at each; ones that
    look identical (same size, same use) are marked as probably the same --
    on one cluster /home and /scratch report one volume, which summed would
    double its size.
    """
    cols = await table_columns("filesystems")
    if not {"path", "total_bytes", "used_bytes", "timestamp"} <= cols:
        return []
    by_site = "source_site" in cols
    s_sel = "source_site" if by_site else "NULL"
    avail = "f.available_bytes" if "available_bytes" in cols else "NULL"
    pct = "f.used_percent" if "used_percent" in cols else "NULL"
    latest = await query(
        f"SELECT {'f.source_site' if by_site else 'NULL'} AS site, f.path, f.timestamp, "
        f"f.total_bytes, f.used_bytes, {avail} AS available_bytes, {pct} AS used_percent "
        "FROM filesystems f JOIN (SELECT "
        + ("source_site AS s, " if by_site else "")
        + "path AS p, MAX(timestamp) AS m FROM filesystems GROUP BY "
        + ("source_site, path" if by_site else "path") + ") l ON "
        + ("f.source_site = l.s AND " if by_site else "")
        + "f.path = l.p AND f.timestamp = l.m")
    since = (now - timedelta(days=STORAGE_TREND_DAYS)).isoformat(timespec="seconds")
    daily = await query(
        f"SELECT {s_sel} AS site, path, substr(timestamp, 1, 10) AS day, AVG(used_bytes) AS used "
        "FROM filesystems WHERE timestamp >= ? GROUP BY 1, 2, 3", (since,))
    series: dict = {}
    for r in daily:
        try:
            d = datetime.fromisoformat(r["day"])
        except (TypeError, ValueError):
            continue
        series.setdefault((r["site"], r["path"]), []).append(((d - now).days, r["used"]))

    out = []
    for r in latest:
        total, used = r["total_bytes"] or 0, r["used_bytes"] or 0
        free = r["available_bytes"] if r["available_bytes"] is not None else max(total - used, 0)
        percent = r["used_percent"]
        if percent is None and (used + free):
            percent = round(100 * used / (used + free), 1)
        age = _age_hours(r["timestamp"], now)
        pts = series.get((r["site"], r["path"]), [])
        span = (max(x for x, _ in pts) - min(x for x, _ in pts) + 1) if pts else 0
        slope = _slope_per_day(pts) if span >= STORAGE_MIN_TREND_DAYS else None
        full_in = None
        if slope is not None and slope > 0 and free > 0:
            full_in = round(free / slope)
        out.append({
            "site": r["site"], "path": r["path"],
            "total_bytes": total, "used_bytes": used, "available_bytes": free,
            "used_percent": percent,
            "last_reported": r["timestamp"], "age_hours": age,
            "stale": age is None or age > STALE_AFTER_HOURS,
            "trend_days": span,
            # None: too little history to say; <= 0: not growing
            "growth_bytes_per_day": round(slope) if slope is not None else None,
            "days_until_full": full_in if full_in is None or full_in <= STORAGE_HORIZON_DAYS else None,
            "full_beyond_horizon": full_in is not None and full_in > STORAGE_HORIZON_DAYS,
            "same_as": [],
        })

    # Same size and (nearly) the same use, read within the hour: very likely
    # one filesystem mounted at two sites. Said as "probably", not merged.
    for a in out:
        for b in out:
            if a is b or not a["total_bytes"] or a["total_bytes"] != b["total_bytes"]:
                continue
            close = abs(a["used_bytes"] - b["used_bytes"]) <= 0.001 * a["total_bytes"]
            ta, tb = a["age_hours"], b["age_hours"]
            if close and ta is not None and tb is not None and abs(ta - tb) <= 1:
                a["same_as"].append({"site": b["site"], "path": b["path"]})
    return sorted(out, key=lambda s: (-(s["used_percent"] or 0), s["site"] or "", s["path"]))


@router.get("/filesystems")
async def get_filesystems(caller: dict = Depends(require_user)):
    """Every filesystem the sites measure, fullest first, as the Dashboard's
    Storage lists them (fix 53: Diagnostics > Storage lists them to open each
    one's history). ``space`` is the storage server path whose "who holds
    the space" nomad-storage.sh reads, or None."""
    rows = await _with_space(await _storage(datetime.now()))
    return {"filesystems": [
        {k: r[k] for k in ("site", "path", "used_percent", "total_bytes", "used_bytes",
                           "age_hours", "stale", "space")}
        for r in rows]}


@router.get("/filesystem")
async def get_filesystem(path: str = Query(..., min_length=1, max_length=512),
                         site: str | None = Query(None, max_length=128),
                         days: int = Query(30, ge=7, le=365),
                         caller: dict = Depends(require_user)):
    """One filesystem's history as its site measured it (fix 53): how full it
    was each day of the last ``days``, and the trend the Dashboard's growth
    and "full in" come from. Aggregate capacity only, like the Dashboard's
    Storage, so for everyone; the Dashboard links a filesystem here that
    nomad-storage.sh doesn't read (a machine's own disk), where there is no
    "who holds the space" to open."""
    cols = await table_columns("filesystems")
    if not {"path", "total_bytes", "used_bytes", "timestamp"} <= cols:
        return {"site": site, "path": path, "days": days, "points": [], "latest": None}
    by_site = "source_site" in cols and site is not None
    where = "path = ?" + (" AND source_site = ?" if by_site else "")
    args = (path, site) if by_site else (path,)
    now = datetime.now()
    since = (now - timedelta(days=days)).isoformat(timespec="seconds")
    pct = "AVG(used_percent)" if "used_percent" in cols else "NULL"
    daily = await query(
        f"SELECT substr(timestamp, 1, 10) AS day, AVG(used_bytes) AS used, MAX(total_bytes) AS total, "
        f"{pct} AS used_percent FROM filesystems WHERE {where} AND timestamp >= ? "
        "GROUP BY 1 ORDER BY 1", (*args, since))
    avail = "available_bytes" if "available_bytes" in cols else "NULL"
    latest = await query_one(
        f"SELECT timestamp, total_bytes, used_bytes, {avail} AS available_bytes, "
        f"{'used_percent' if 'used_percent' in cols else 'NULL'} AS used_percent "
        f"FROM filesystems WHERE {where} ORDER BY timestamp DESC LIMIT 1", args)
    points, trend = [], []
    for r in daily:
        try:
            d = datetime.fromisoformat(r["day"])
        except (TypeError, ValueError):
            continue
        total, used = r["total"] or 0, r["used"] or 0
        points.append({"day": r["day"], "used_bytes": round(used), "total_bytes": total,
                       "used_percent": round(r["used_percent"], 1) if r["used_percent"] is not None
                       else (round(100 * used / total, 1) if total else None)})
        if (now - d).days < STORAGE_TREND_DAYS:
            trend.append(((d - now).days, used))
    span = (max(x for x, _ in trend) - min(x for x, _ in trend) + 1) if trend else 0
    slope = _slope_per_day(trend) if span >= STORAGE_MIN_TREND_DAYS else None
    free = None
    if latest:
        free = latest["available_bytes"]
        if free is None:
            free = max((latest["total_bytes"] or 0) - (latest["used_bytes"] or 0), 0)
    full_in = round(free / slope) if slope and slope > 0 and free else None
    return {
        "site": site, "path": path, "days": days, "points": points,
        "latest": None if not latest else {
            "timestamp": latest["timestamp"], "total_bytes": latest["total_bytes"],
            "used_bytes": latest["used_bytes"], "available_bytes": free,
            "used_percent": latest["used_percent"], "age_hours": _age_hours(latest["timestamp"], now)},
        "trend_days": span,
        "growth_bytes_per_day": round(slope) if slope is not None else None,
        "days_until_full": full_in if full_in is not None and full_in <= STORAGE_HORIZON_DAYS else None,
        "full_beyond_horizon": full_in is not None and full_in > STORAGE_HORIZON_DAYS,
    }


async def _cloud():
    """Cloud summary, if any cloud metrics are collected."""
    try:
        cloud_count = await query_one(
            "SELECT COUNT(DISTINCT node_name) as n FROM cloud_metrics WHERE node_name NOT LIKE 'EC2/%'"
        )
        if cloud_count and cloud_count["n"] > 0:
            cloud_cost = await query_one(
                "SELECT SUM(value) as total FROM cloud_metrics WHERE metric_name = 'daily_cost_usd'"
            )
            cloud_cpu = await query_one(
                "SELECT AVG(value) as avg FROM cloud_metrics WHERE metric_name = 'cpu_util' AND node_name NOT LIKE 'EC2/%'"
            )
            return {
                "n_instances": cloud_count["n"],
                "total_cost_7d": round(cloud_cost["total"], 2) if cloud_cost and cloud_cost["total"] else 0,
                "avg_cpu_util": round(cloud_cpu["avg"], 1) if cloud_cpu and cloud_cpu["avg"] else 0,
            }
    except Exception:
        pass
    return None


@router.get("/jobs")
async def get_jobs(limit: int = 50, state: str = None,
                   caller: dict = Depends(require_user)):
    """Get recent jobs, optionally filtered by state."""
    # A job list carries usernames, so it is scoped like any other.
    allowed = await visible_users(caller)
    clauses, params = [], []
    if state:
        clauses.append("state = ?"); params.append(state)
    if allowed is not None:
        clauses.append(f"user_name IN ({','.join('?' * len(allowed))})")
        params.extend(allowed)
    where = ("WHERE " + " AND ".join(clauses) + " ") if clauses else ""
    jobs = await query(
        f"SELECT * FROM jobs {where}ORDER BY submit_time DESC LIMIT ?",
        tuple(params + [limit]),
    )
    return {"jobs": jobs, "scoped": allowed is not None}
