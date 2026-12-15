"""Cloud analytics endpoints — proficiency, cost, predictions, recommendations."""

from dataclasses import asdict
from fastapi import APIRouter, Query
from nomad.console.app.services.database import get_db_path, query, table_exists

router = APIRouter()

# Most sites run no cloud collector. Then there is no cloud_metrics table, and
# "no cloud data is collected here" is the answer -- not a 500.
_NOT_COLLECTED = {
    "not_monitored": True,
    "reason": "No site is running the cloud collector, so there is no cloud data to analyse.",
}


async def _no_cloud_data() -> bool:
    return not await table_exists("cloud_metrics")


@router.get("/proficiency")
async def cloud_proficiency(instance_id: str = None, days: int = 7):
    """Get proficiency scores for cloud instances."""
    if await _no_cloud_data():
        return {"instances": [], **_NOT_COLLECTED}
    from nomad.console.app.services.cloud_analytics import analyze_instance_proficiency

    db_path = str(get_db_path())

    if instance_id:
        prof = analyze_instance_proficiency(db_path, instance_id, days)
        if prof is None:
            return {"error": f"No data for {instance_id}"}
        return {"proficiency": asdict(prof)}

    # All instances
    instances = await query(
        "SELECT DISTINCT node_name, instance_type FROM cloud_metrics "
        "WHERE node_name NOT LIKE 'EC2/%' AND instance_type IS NOT NULL"
    )

    results = []
    for inst in instances:
        prof = analyze_instance_proficiency(db_path, inst["node_name"], days)
        if prof:
            results.append(asdict(prof))

    return {"instances": results}


@router.get("/forecast")
async def cloud_forecast(instance_id: str = None, days: int = 30):
    """Get cost forecasts for cloud instances."""
    if await _no_cloud_data():
        return {"forecasts": [], **_NOT_COLLECTED}
    from nomad.console.app.services.cloud_analytics import analyze_cost_forecast

    db_path = str(get_db_path())

    if instance_id:
        fc = analyze_cost_forecast(db_path, instance_id, days)
        if fc is None:
            return {"error": f"No cost data for {instance_id}"}
        return {"forecast": asdict(fc)}

    # All instances
    instances = await query(
        "SELECT DISTINCT node_name FROM cloud_metrics "
        "WHERE node_name NOT LIKE 'EC2/%' AND instance_type IS NOT NULL"
    )

    results = []
    for inst in instances:
        fc = analyze_cost_forecast(db_path, inst["node_name"], days)
        if fc:
            results.append(asdict(fc))

    return {"forecasts": results}


@router.get("/report")
async def cloud_report(days: int = 7):
    """Get aggregate cloud analytics report."""
    if await _no_cloud_data():
        return {"report": None, "error": "No cloud data available", **_NOT_COLLECTED}
    from nomad.console.app.services.cloud_analytics import analyze_cloud_group

    db_path = str(get_db_path())
    report = analyze_cloud_group(db_path, days)

    if report is None:
        return {"error": "No cloud data available"}

    return {"report": asdict(report)}


def saving_words(usd: float, pct: float) -> str:
    """A smaller type's saving in words (1.81.0). An instance whose cost
    isn't recorded saves "$0.00" by the arithmetic: its share alone."""
    if usd > 0:
        return f"Save ~${usd:.2f}/week ({pct:.0f}%)"
    return f"About {pct:.0f}% cheaper (its cost isn't recorded here)"


@router.get("/recommendations")
async def cloud_recommendations(days: int = 7):
    """Get prioritized cloud optimization recommendations."""
    if await _no_cloud_data():
        return {"recommendations": [], "total_potential_savings_weekly": 0,
                "n_instances": 0, **_NOT_COLLECTED}
    from nomad.console.app.services.cloud_analytics import (
        analyze_instance_proficiency, analyze_cost_forecast, INSTANCE_SPECS
    )

    db_path = str(get_db_path())

    instances = await query(
        "SELECT DISTINCT node_name, instance_type FROM cloud_metrics "
        "WHERE node_name NOT LIKE 'EC2/%' AND instance_type IS NOT NULL"
    )

    recommendations = []
    total_potential_savings = 0

    for inst in instances:
        prof = analyze_instance_proficiency(db_path, inst["node_name"], days)
        fc = analyze_cost_forecast(db_path, inst["node_name"], days)

        if prof:
            total_potential_savings += prof.potential_savings_usd

            # Right-sizing
            if prof.right_size_suggestion:
                recommendations.append({
                    "priority": "high" if prof.potential_savings_pct > 40 else "medium",
                    "category": "right-sizing",
                    "instance": prof.instance_id,
                    "current_type": prof.instance_type,
                    "action": f"Downsize to {prof.right_size_suggestion}",
                    "impact": saving_words(prof.potential_savings_usd, prof.potential_savings_pct),
                    "detail": f"Avg CPU: {prof.avg_cpu:.0f}%, Avg Memory: {prof.avg_memory:.0f}%",
                })

            # Idle detection
            if prof.idle_hours > prof.active_hours:
                idle_pct = prof.idle_hours / (prof.idle_hours + prof.active_hours) * 100
                recommendations.append({
                    "priority": "high",
                    "category": "scheduling",
                    "instance": prof.instance_id,
                    "current_type": prof.instance_type,
                    "action": "Enable auto-stop or use spot instances",
                    "impact": f"Instance idle {idle_pct:.0f}% of the time",
                    "detail": f"{prof.idle_hours:.0f}h idle vs {prof.active_hours:.0f}h active",
                })

            # GPU waste
            if prof.gpu_score is not None and prof.avg_gpu is not None and prof.avg_gpu < 20:
                recommendations.append({
                    "priority": "high",
                    "category": "gpu-optimization",
                    "instance": prof.instance_id,
                    "current_type": prof.instance_type,
                    "action": "Batch GPU workloads or switch to CPU instance",
                    "impact": f"GPU at {prof.avg_gpu:.0f}% — paying for unused GPU capacity",
                    "detail": f"GPU instances cost ${INSTANCE_SPECS.get(prof.instance_type, {}).get('cost_hr', 0):.2f}/hr",
                })

        # Cost anomalies
        if fc and fc.anomaly_detected:
            recommendations.append({
                "priority": "medium",
                "category": "cost-anomaly",
                "instance": fc.entity,
                "action": "Investigate recent cost spike",
                "impact": fc.anomaly_detail or "Unusual spending pattern detected",
                "detail": f"Daily avg: ${fc.current_daily_avg:.2f}, trend: {fc.trend}",
            })

    # Sort by priority
    priority_order = {"high": 0, "medium": 1, "low": 2}
    recommendations.sort(key=lambda r: priority_order.get(r["priority"], 3))

    return {
        "recommendations": recommendations,
        "total_potential_savings_weekly": round(total_potential_savings, 2),
        "n_instances": len(instances),
    }
