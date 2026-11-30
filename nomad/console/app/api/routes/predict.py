"""Predict endpoints — calls real nomad ML prediction modules."""

from fastapi import APIRouter, Depends
from nomad.console.app.services.access import require_user, visible_users
from nomad.console.app.services.database import get_db_path, query, site_column, table_columns

router = APIRouter()

WAIT_WINDOW_DAYS = 90
AT_ONCE_SECONDS = 60


def _quantile(sorted_values: list, q: float) -> float:
    """The q-quantile of an already sorted list (linear between ranks)."""
    if not sorted_values:
        return 0.0
    pos = (len(sorted_values) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(sorted_values) - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


async def _wait_patterns(site_col: str) -> tuple[list, list]:
    """Waits per site and partition over the last WAIT_WINDOW_DAYS, and the
    partitions that had jobs before but none in the window."""
    since = f"-{WAIT_WINDOW_DAYS} days"
    site_sql = site_col or "NULL"
    # From when the job could start (its eligible time: dependencies met,
    # --begin reached; nomad 1.13), else from submission: a job waiting on
    # another job isn't waiting for the queue.
    cols = await table_columns("jobs")
    wait_sql, eligible_sql = "wait_time_seconds", "0"
    try:
        from nomad.db.jobkeys import queue_wait_sql
        wait_sql = queue_wait_sql(cols)
        if "eligible_time" in cols:
            eligible_sql = "eligible_time IS NOT NULL"
    except ImportError:                 # nomad before 1.13
        pass
    rows = await query(
        f"SELECT {site_sql} AS site, partition, {wait_sql} AS w, {eligible_sql} AS e FROM jobs "
        "WHERE start_time IS NOT NULL AND wait_time_seconds IS NOT NULL "
        "AND submit_time >= strftime('%Y-%m-%dT%H:%M:%S', 'now', ?)",
        (since,),
    )
    waits: dict = {}
    from_eligible: dict = {}
    for r in rows:
        part = r.get("partition")
        if not part or r.get("w") is None or r["w"] < 0:
            continue
        key = (r.get("site") or "", part)
        waits.setdefault(key, []).append(float(r["w"]))
        from_eligible[key] = from_eligible.get(key, 0) + (1 if r.get("e") else 0)
    patterns = []
    for (site, part), ws in waits.items():
        ws.sort()
        patterns.append({
            "site": site, "partition": part, "jobs": len(ws),
            # None: the database has no eligible times at all (nomad before 1.13).
            "from_eligible": from_eligible.get((site, part), 0) if eligible_sql != "0" else None,
            "median_wait": _quantile(ws, 0.5),
            "p90_wait": _quantile(ws, 0.9),
            "max_wait": ws[-1],
            "at_once_share": round(100.0 * sum(1 for w in ws if w <= AT_ONCE_SECONDS) / len(ws)),
        })
    patterns.sort(key=lambda p: (p["site"], -p["jobs"], p["partition"]))
    # Partitions seen before the window and not since: named, not averaged.
    seen = await query(
        f"SELECT {site_sql} AS site, partition, MAX(submit_time) AS last_job "
        "FROM jobs WHERE partition IS NOT NULL AND partition != '' "
        f"GROUP BY {site_col + ', ' if site_col else ''}partition"
    )
    idle = sorted(
        ({"site": r.get("site") or "", "partition": r["partition"], "last_job": r["last_job"]}
         for r in seen
         if (r.get("site") or "", r["partition"]) not in waits and "," not in r["partition"]),
        key=lambda r: (r["site"], r["partition"]),
    )
    return patterns, idle


@router.get("/summary")
async def predict_summary(caller: dict = Depends(require_user)):
    """Load ML predictions if available, otherwise show analysis."""
    db_path = str(get_db_path())

    # Try loading real ML predictions
    try:
        from nomad.ml.persistence import load_predictions_from_db
        predictions = load_predictions_from_db(db_path)
        if predictions:
            return {
                "has_model": True,
                "predictions": predictions,
            }
    except Exception:
        pass

    # No model trained yet — show analytical predictions
    # Failure rate by partition
    failure_rates = await query(
        "SELECT partition, "
        "COUNT(*) as total, "
        "SUM(CASE WHEN state IN ('FAILED', 'OUT_OF_MEMORY', 'TIMEOUT', 'NODE_FAIL') THEN 1 ELSE 0 END) as failures, "
        "ROUND(100.0 * SUM(CASE WHEN state IN ('FAILED', 'OUT_OF_MEMORY', 'TIMEOUT', 'NODE_FAIL') THEN 1 ELSE 0 END) / COUNT(*), 1) as failure_rate "
        "FROM jobs GROUP BY partition"
    )

    # Failure reasons breakdown
    failure_types = await query(
        "SELECT state, COUNT(*) as count FROM jobs "
        "WHERE state IN ('FAILED', 'OUT_OF_MEMORY', 'TIMEOUT', 'NODE_FAIL') "
        "GROUP BY state ORDER BY count DESC"
    )

    # Resource efficiency patterns
    # Jobs and job_summary are joined on the site as well as the id, since
    # two clusters can both have a job 511492. Which column names the site
    # differs between the demo DB (cluster) and a synced one (source_site).
    _sc = await site_column("jobs")
    # A single site's own database has no site column at all; then jobs and
    # summaries are matched on the job ID alone.
    _ssc = await site_column("job_summary")
    _same_site = f" AND j.{_sc} = js.{_ssc}" if _sc and _ssc else ""
    _site = f"j.{_sc}" if _sc else "NULL"
    efficiency = await query(
        "SELECT j.partition, "
        "AVG(js.avg_cpu_percent) as avg_cpu_eff, "
        "AVG(CASE WHEN j.req_mem_mb > 0 THEN js.avg_memory_gb / (j.req_mem_mb / 1024.0) ELSE NULL END) as avg_mem_eff, "
        "AVG(js.health_score) as avg_health "
        f"FROM jobs j JOIN job_summary js ON j.job_id = js.job_id{_same_site} "
        "GROUP BY j.partition"
    )

    # Users at risk (low health scores)
    at_risk = await query(
        "SELECT user_name, "
        "COUNT(*) as job_count, "
        "AVG(overall_score) as avg_score, "
        "SUM(CASE WHEN overall_level IN ('beginner', 'developing') THEN 1 ELSE 0 END) as low_scores "
        "FROM proficiency_scores "
        "GROUP BY user_name "
        "HAVING avg_score < 5 "
        "ORDER BY avg_score ASC LIMIT 10"
    )

    # Waits by partition. Per site (two clusters can each have a partition
    # "ml"), over a recent window, from every job that started -- including
    # those that started at once: leaving them out (as before) made every
    # partition look slow. A median and the 90th percentile say more than a
    # mean that one job held for months can drag to weeks, and the count says
    # how much each figure rests on.
    wait_patterns, idle_partitions = await _wait_patterns(_sc)

    # Over-provisioning detection
    # The over-provisioned table names whoever asked for more than they used.
    allowed = await visible_users(caller)
    _own, _p = "", []
    if allowed is not None:
        _own = f"AND j.user_name IN ({','.join('?' * len(allowed))}) "
        _p = list(allowed)
    over_provisioned = await query(
        f"SELECT {_site} AS site, j.start_time, "
        "j.user_name, j.job_id, j.job_name, j.req_cpus, j.req_mem_mb, "
        "js.avg_cpu_percent, js.peak_cpu_percent, js.avg_memory_gb, js.peak_memory_gb "
        f"FROM jobs j JOIN job_summary js ON j.job_id = js.job_id{_same_site} "
        "WHERE js.avg_cpu_percent < 20 AND j.req_cpus > 4 " + _own +
        "ORDER BY j.req_cpus DESC LIMIT 15",
        tuple(_p),
    )

    return {
        "has_model": False,
        "message": "No trained model found. Run 'nomad train' to generate ML predictions.",
        "failure_rates": failure_rates,
        "failure_types": failure_types,
        "efficiency": efficiency,
        "at_risk_users": at_risk,
        "wait_patterns": wait_patterns,
        "wait_window_days": WAIT_WINDOW_DAYS,
        "idle_partitions": idle_partitions,
        "over_provisioned": over_provisioned,
    }
