"""Network visualization endpoint — builds job similarity network."""

import sys
from fastapi import APIRouter, Depends, Query
from nomad.console.app.services.access import require_user, visible_users
from nomad.console.app.services.database import get_db_path, query, site_column

router = APIRouter()

NEAREST = 6


def _nearest(edges: list, k: int) -> list:
    """The links that are among the k most similar for either of their two
    jobs (ties broken by order), in their original order."""
    by_job: dict = {}
    for i, e in enumerate(edges):
        by_job.setdefault(e["source"], []).append(i)
        by_job.setdefault(e["target"], []).append(i)
    keep = set()
    for links in by_job.values():
        links.sort(key=lambda i: -(edges[i].get("similarity") or 0))
        keep.update(links[:k])
    return [e for i, e in enumerate(edges) if i in keep]


@router.get("/data")
async def network_data(limit: int = 200, threshold: float = 0.5, n_bins: int = 3,
                       caller: dict = Depends(require_user)):
    """Build job similarity network using real nomad functions."""
    db_path = str(get_db_path())
    # Every pair is compared: 1,000 jobs is half a million pairs already.
    limit = max(1, min(limit, 1000))

    # Load job data
    # Jobs and job_summary are joined on the site as well as the id, since
    # two clusters can both have a job 511492. Which column names the site
    # differs between the demo DB (cluster) and a synced one (source_site).
    _sc = await site_column("jobs")
    # Each node in the graph carries a username, so the graph is scoped too.
    allowed = await visible_users(caller)
    _own = ""
    _p = []
    if allowed is not None:
        _own = f"AND j.user_name IN ({','.join('?' * len(allowed))}) "
        _p = list(allowed)
    jobs = await query(
        "SELECT j.job_id, j.state, j.partition, j.user_name, j.job_name, "
        "j.runtime_seconds, j.wait_time_seconds, j.req_cpus, j.req_mem_mb, j.req_time_seconds, "
        "js.avg_cpu_percent, js.avg_memory_gb, js.peak_cpu_percent, js.peak_memory_gb, "
        "js.total_nfs_write_gb, js.total_local_write_gb, js.avg_io_wait_percent, "
        "js.health_score, js.nfs_ratio "
        "FROM jobs j "
        f"LEFT JOIN job_summary js ON j.job_id = js.job_id AND j.{_sc} = js.{_sc} "
        # Jobs that have ended, newest first. A running job has no run time
        # or usage yet, so running jobs all looked alike and formed one
        # ball (drawn red, like failures).
        "WHERE j.state IS NOT NULL AND j.end_time IS NOT NULL "
        "AND j.state NOT IN ('RUNNING', 'PENDING', 'REQUEUED', 'SUSPENDED', 'CONFIGURING', 'COMPLETING') "
        + _own +
        "ORDER BY j.end_time DESC LIMIT ?",
        tuple(_p + [limit]),
    )

    if not jobs:
        return {"jobs": [], "edges": [], "stats": {}, "features": []}

    # Build similarity network using nomad's bipartite approach
    try:
        from nomad.viz.dashboard import build_bipartite_network

        # Every pair above the threshold, so each job's nearest are found
        # among all of them (nomad stops at 10,000 by default, in pair order,
        # which left the later jobs with few links).
        all_pairs = min(len(jobs) * (len(jobs) - 1) // 2, 500_000)
        network = build_bipartite_network(jobs, threshold=threshold, n_bins=n_bins,
                                          max_edges=all_pairs)
        edges = network.get('edges', [])
        net_stats = network.get('stats', {})
        # Above a 0.5 similarity half of all pairs are linked (10,000 links
        # for 200 jobs, nomad's cap), and the layout pulls everything into
        # one ball. Each job keeps its NEAREST most similar neighbours, so
        # groups of alike jobs separate.
        net_stats["links_above_threshold"] = net_stats.get("n_above_threshold", len(edges))
        edges = _nearest(edges, NEAREST)
        net_stats["nearest"] = NEAREST
        net_stats["links_shown"] = len(edges)
    except Exception as e:
        # Fallback: no edges
        edges = []
        net_stats = {"error": str(e)}

    # Compute feature stats for axis normalization
    numeric_features = [
        'runtime_seconds', 'wait_time_seconds', 'req_cpus', 'req_mem_mb',
        'avg_cpu_percent', 'avg_memory_gb', 'peak_cpu_percent', 'peak_memory_gb',
        'total_nfs_write_gb', 'total_local_write_gb', 'health_score',
    ]

    feature_stats = {}
    for feat in numeric_features:
        vals = [j.get(feat) for j in jobs if j.get(feat) is not None]
        if vals:
            mean = sum(vals) / len(vals)
            std = (sum((v - mean) ** 2 for v in vals) / len(vals)) ** 0.5
            feature_stats[feat] = {
                "min": min(vals),
                "max": max(vals),
                "mean": round(mean, 4),
                "range": max(vals) - min(vals),
                "cv": round(std / mean, 4) if mean != 0 else 0,
            }

    # Suggest best axes (highest coefficient of variation)
    sorted_feats = sorted(feature_stats.items(), key=lambda x: x[1].get('cv', 0), reverse=True)
    suggested_axes = [f[0] for f in sorted_feats[:3]] if len(sorted_feats) >= 3 else [
        'runtime_seconds', 'req_cpus', 'avg_cpu_percent'
    ]

    return {
        "jobs": jobs,
        "edges": edges,
        "stats": net_stats,
        "feature_stats": feature_stats,
        "suggested_axes": suggested_axes,
    }
