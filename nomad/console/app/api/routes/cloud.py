"""Cloud monitoring endpoints — AWS/Azure/GCP instance metrics and cost."""

from fastapi import APIRouter
from nomad.console.app.services.database import query, query_one

router = APIRouter()


@router.get("/summary")
async def cloud_summary():
    """Cloud overview: instances, metrics, cost."""

    # Check if table exists
    table = await query_one(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='cloud_metrics'"
    )
    if not table:
        return {
            "instances": [],
            "latest": [],
            "timeseries": [],
            "cost": [],
            "summary": {
                "instance_count": 0,
                "total_metrics": 0,
                "total_cost_7d": 0,
                "providers": [],
            },
        }

    # Unique instances
    instances = await query(
        "SELECT DISTINCT node_name, instance_type, availability_zone, source "
        "FROM cloud_metrics WHERE metric_name != 'daily_cost_usd' "
        "ORDER BY node_name"
    )

    # Latest metrics per instance (last hour)
    latest = await query(
        "SELECT node_name, metric_name, AVG(value) as avg_value, "
        "MAX(value) as max_value, MIN(value) as min_value, "
        "unit, COUNT(*) as samples "
        "FROM cloud_metrics "
        "WHERE metric_name != 'daily_cost_usd' "
        "AND timestamp >= datetime('now', '-1 hour') "
        "GROUP BY node_name, metric_name "
        "ORDER BY node_name, metric_name"
    )

    # Time series for charts (last 24h, 30-min buckets)
    timeseries = await query(
        "SELECT node_name, metric_name, "
        "strftime('%Y-%m-%dT%H:', timestamp) || "
        "CASE WHEN CAST(strftime('%M', timestamp) AS INTEGER) < 30 "
        "THEN '00' ELSE '30' END AS bucket, "
        "AVG(value) as avg_value, unit "
        "FROM cloud_metrics "
        "WHERE metric_name IN ('cpu_util', 'mem_util', 'gpu_util', 'gpu_mem_util') "
        "AND timestamp >= datetime('now', '-24 hours') "
        "GROUP BY node_name, metric_name, bucket "
        "ORDER BY bucket"
    )

    # Cost summary (last 7 days)
    cost = await query(
        "SELECT node_name, SUM(value) as total_cost, "
        "AVG(value) as avg_daily_cost, COUNT(*) as days "
        "FROM cloud_metrics WHERE metric_name = 'daily_cost_usd' "
        "GROUP BY node_name ORDER BY total_cost DESC"
    )

    total_cost = sum(r["total_cost"] for r in cost)

    summary_row = await query_one(
        "SELECT COUNT(DISTINCT node_name) as instance_count, "
        "COUNT(*) as total_metrics "
        "FROM cloud_metrics WHERE metric_name != 'daily_cost_usd'"
    )

    summary = dict(summary_row) if summary_row else {"instance_count": 0, "total_metrics": 0}
    summary["total_cost_7d"] = round(total_cost, 2)
    summary["providers"] = list(set(i["source"] for i in instances))

    return {
        "instances": instances,
        "latest": latest,
        "timeseries": timeseries,
        "cost": cost,
        "summary": summary,
    }
