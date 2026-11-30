"""Cloud analytics engine — proficiency, cost, anomaly detection, recommendations.

Analyzes cloud instance utilization patterns to score efficiency,
predict cost trends, detect anomalies, and generate actionable
recommendations for right-sizing and cost optimization.

Architecture mirrors the on-prem edu module:
- Instance sessions map to "jobs"
- Utilization efficiency maps to "proficiency"
- Cost trajectory maps to "user trajectory"
- Lab/team spending maps to "group reports"
"""

import sqlite3
import math
from datetime import datetime, timedelta
from dataclasses import dataclass, field
from typing import Optional
import logging

logger = logging.getLogger(__name__)

# ── Instance Specifications ──
# Used for right-sizing recommendations
INSTANCE_SPECS = {
    # Compute optimized
    "c5.xlarge":   {"vcpus": 4,  "mem_gb": 8,   "gpu": 0, "cost_hr": 0.170},
    "c5.2xlarge":  {"vcpus": 8,  "mem_gb": 16,  "gpu": 0, "cost_hr": 0.340},
    "c5.4xlarge":  {"vcpus": 16, "mem_gb": 32,  "gpu": 0, "cost_hr": 0.680},
    "c5.9xlarge":  {"vcpus": 36, "mem_gb": 72,  "gpu": 0, "cost_hr": 1.530},
    "c5.18xlarge": {"vcpus": 72, "mem_gb": 144, "gpu": 0, "cost_hr": 3.060},
    # Memory optimized
    "r5.xlarge":   {"vcpus": 4,  "mem_gb": 32,  "gpu": 0, "cost_hr": 0.252},
    "r5.2xlarge":  {"vcpus": 8,  "mem_gb": 64,  "gpu": 0, "cost_hr": 0.504},
    "r5.4xlarge":  {"vcpus": 16, "mem_gb": 128, "gpu": 0, "cost_hr": 1.008},
    # GPU instances
    "g4dn.xlarge": {"vcpus": 4,  "mem_gb": 16,  "gpu": 1, "cost_hr": 0.526},
    "g4dn.2xlarge":{"vcpus": 8,  "mem_gb": 32,  "gpu": 1, "cost_hr": 0.752},
    "p3.2xlarge":  {"vcpus": 8,  "mem_gb": 61,  "gpu": 1, "cost_hr": 3.060},
    "p3.8xlarge":  {"vcpus": 32, "mem_gb": 244, "gpu": 4, "cost_hr": 12.24},
}


@dataclass
class InstanceProficiency:
    """Proficiency scores for a single cloud instance."""
    instance_id: str
    instance_type: str
    period_start: str
    period_end: str
    n_samples: int

    # Dimension scores (0-100)
    cpu_score: float = 0.0
    memory_score: float = 0.0
    gpu_score: Optional[float] = None
    cost_score: float = 0.0
    idle_score: float = 0.0  # How well they avoid paying for idle time
    overall_score: float = 0.0

    # Dimension levels
    cpu_level: str = "unknown"
    memory_level: str = "unknown"
    gpu_level: Optional[str] = None
    cost_level: str = "unknown"
    overall_level: str = "unknown"

    # Raw metrics
    avg_cpu: float = 0.0
    avg_memory: float = 0.0
    avg_gpu: Optional[float] = None
    peak_cpu: float = 0.0
    peak_memory: float = 0.0
    peak_gpu: Optional[float] = None
    total_cost: float = 0.0
    idle_hours: float = 0.0
    active_hours: float = 0.0

    # Recommendations
    recommendations: list = field(default_factory=list)
    right_size_suggestion: Optional[str] = None
    potential_savings_pct: float = 0.0
    potential_savings_usd: float = 0.0


@dataclass
class CostForecast:
    """Cost prediction for an instance or group."""
    entity: str  # instance or group name
    current_daily_avg: float
    trend: str  # "increasing", "decreasing", "stable"
    trend_pct: float  # daily change rate
    forecast_7d: float
    forecast_30d: float
    anomaly_detected: bool = False
    anomaly_detail: Optional[str] = None


@dataclass
class CloudGroupReport:
    """Aggregate cloud analytics for a team/group."""
    group_name: str
    instances: list
    total_cost_7d: float
    total_cost_30d_forecast: float
    avg_cpu_efficiency: float
    avg_memory_efficiency: float
    avg_gpu_efficiency: Optional[float]
    waste_pct: float  # % of spending on under-utilized resources
    waste_usd: float
    top_wasters: list  # Instances with worst efficiency
    improving: int  # Instances improving over time
    declining: int
    recommendations: list


def _score_to_level(score: float) -> str:
    if score >= 90: return "Excellent"
    if score >= 70: return "Good"
    if score >= 50: return "Developing"
    return "Needs Work"


def _compute_utilization_score(avg_util: float, peak_util: float) -> float:
    """Score utilization efficiency.

    Ideal: avg 60-85%, peak > 70%.
    Penalize both over-provisioning (low util) and under-provisioning (constant 100%).
    """
    if avg_util <= 0:
        return 0.0

    # Base score from average utilization
    # Sweet spot: 60-85% average
    if 60 <= avg_util <= 85:
        base = 90 + (avg_util - 60) * 0.4  # 90-100
    elif avg_util > 85:
        # High util is OK but risky (might need more headroom)
        base = 85 - (avg_util - 85) * 0.5  # 85-77.5
    elif avg_util >= 40:
        base = 50 + (avg_util - 40) * 2.0  # 50-90
    elif avg_util >= 20:
        base = 20 + (avg_util - 20) * 1.5  # 20-50
    else:
        base = avg_util  # 0-20

    # Bonus for good peak utilization (shows the instance is actually needed)
    if peak_util >= 70:
        base = min(100, base + 5)

    return round(min(100, max(0, base)), 1)


def _compute_cost_score(avg_util: float, instance_type: str, total_cost: float,
                        active_hours: float, total_hours: float) -> float:
    """Score cost efficiency.

    Considers: utilization vs cost, idle time, right-sizing potential.
    """
    if total_hours <= 0 or total_cost <= 0:
        return 50.0

    # Active ratio (penalize paying for idle time)
    active_ratio = active_hours / total_hours if total_hours > 0 else 0
    active_score = active_ratio * 100

    # Utilization-weighted cost (are you getting value for money?)
    util_score = min(100, avg_util * 1.2)  # Boost for high utilization

    # Combine: 40% utilization, 40% active time, 20% right-sizing
    spec = INSTANCE_SPECS.get(instance_type, {})
    sizing_score = 80  # Default: assume OK
    if spec and avg_util < 30:
        sizing_score = 30  # Over-provisioned
    elif spec and avg_util > 90:
        sizing_score = 60  # Under-provisioned (risking failures)

    score = util_score * 0.4 + active_score * 0.4 + sizing_score * 0.2
    return round(min(100, max(0, score)), 1)


def _compute_idle_score(metrics_by_hour: dict) -> tuple[float, float, float]:
    """Detect idle periods (CPU < 5% for sustained time).

    Returns: (idle_hours, active_hours, idle_score)
    """
    if not metrics_by_hour:
        return 0, 0, 50.0

    idle_count = 0
    active_count = 0

    for hour, cpu_vals in metrics_by_hour.items():
        avg_cpu = sum(cpu_vals) / len(cpu_vals) if cpu_vals else 0
        if avg_cpu < 5:
            idle_count += 1
        else:
            active_count += 1

    total = idle_count + active_count
    if total == 0:
        return 0, 0, 50.0

    idle_ratio = idle_count / total
    # Score: 100 = no idle time, 0 = always idle
    idle_score = round((1 - idle_ratio) * 100, 1)

    return idle_count, active_count, idle_score


def _suggest_right_size(instance_type: str, avg_cpu: float, avg_memory: float,
                        has_gpu: bool, avg_gpu: float = 0) -> tuple[Optional[str], float]:
    """Suggest a better instance type based on utilization.

    Returns: (suggested_type, savings_pct)
    """
    spec = INSTANCE_SPECS.get(instance_type)
    if not spec:
        return None, 0.0

    current_cost = spec["cost_hr"]

    # Find best fit
    candidates = []
    for itype, ispec in INSTANCE_SPECS.items():
        if itype == instance_type:
            continue
        # Must have GPU if current has GPU
        if has_gpu and ispec["gpu"] < 1:
            continue
        if not has_gpu and ispec["gpu"] > 0:
            continue
        # Must have enough headroom (peak needs ~80% of new capacity)
        needed_vcpus = max(1, spec["vcpus"] * (avg_cpu / 100) * 1.3)  # 30% headroom
        needed_mem = max(1, spec["mem_gb"] * (avg_memory / 100) * 1.3)
        if ispec["vcpus"] >= needed_vcpus and ispec["mem_gb"] >= needed_mem:
            savings = (current_cost - ispec["cost_hr"]) / current_cost * 100
            if savings > 10:  # Only suggest if >10% savings
                candidates.append((itype, ispec, savings))

    if not candidates:
        return None, 0.0

    # Pick cheapest that fits
    candidates.sort(key=lambda x: x[1]["cost_hr"])
    best = candidates[0]
    return best[0], round(best[2], 1)


def analyze_instance_proficiency(db_path: str, instance_id: str,
                                  days: int = 30) -> Optional[InstanceProficiency]:
    """Compute proficiency scores for a cloud instance."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    cutoff = (datetime.now() - timedelta(days=days)).isoformat()

    # Get instance info
    info = conn.execute(
        "SELECT DISTINCT instance_type, availability_zone FROM cloud_metrics "
        "WHERE (node_name = ? OR node_name = 'EC2/' || ?) AND timestamp > ? LIMIT 1",
        (instance_id, instance_id, cutoff)
    ).fetchone()

    if not info:
        conn.close()
        return None

    instance_type = info["instance_type"] or "unknown"

    # Get all metrics for this instance
    rows = conn.execute(
        "SELECT timestamp, metric_name, value FROM cloud_metrics "
        "WHERE (node_name = ? OR node_name = 'EC2/' || ?) AND timestamp > ? ORDER BY timestamp",
        (instance_id, instance_id, cutoff)
    ).fetchall()
    conn.close()

    if not rows:
        return None

    # Organize metrics
    cpu_vals, mem_vals, gpu_vals, gpu_mem_vals, cost_vals = [], [], [], [], []
    cpu_by_hour = {}

    for row in rows:
        ts = row["timestamp"]
        metric = row["metric_name"]
        val = row["value"]
        hour_key = ts[:13]  # YYYY-MM-DDTHH

        if metric == "cpu_util":
            cpu_vals.append(val)
            cpu_by_hour.setdefault(hour_key, []).append(val)
        elif metric == "mem_util":
            mem_vals.append(val)
        elif metric == "gpu_util":
            gpu_vals.append(val)
        elif metric == "gpu_mem_util":
            gpu_mem_vals.append(val)
        elif metric == "daily_cost_usd":
            cost_vals.append(val)

    # Compute scores
    avg_cpu = sum(cpu_vals) / len(cpu_vals) if cpu_vals else 0
    avg_mem = sum(mem_vals) / len(mem_vals) if mem_vals else 0
    peak_cpu = max(cpu_vals) if cpu_vals else 0
    peak_mem = max(mem_vals) if mem_vals else 0

    has_gpu = len(gpu_vals) > 0
    avg_gpu = sum(gpu_vals) / len(gpu_vals) if gpu_vals else None
    peak_gpu = max(gpu_vals) if gpu_vals else None

    total_cost = sum(cost_vals) if cost_vals else 0
    total_hours = days * 24
    idle_hours, active_hours, idle_score = _compute_idle_score(cpu_by_hour)

    cpu_score = _compute_utilization_score(avg_cpu, peak_cpu)
    mem_score = _compute_utilization_score(avg_mem, peak_mem)
    gpu_score = _compute_utilization_score(avg_gpu, peak_gpu) if has_gpu else None
    cost_score = _compute_cost_score(avg_cpu, instance_type, total_cost, active_hours, total_hours)

    # Overall: weighted average
    weights = {"cpu": 0.25, "memory": 0.20, "cost": 0.30, "idle": 0.25}
    overall = (cpu_score * weights["cpu"] + mem_score * weights["memory"] +
               cost_score * weights["cost"] + idle_score * weights["idle"])
    if gpu_score is not None:
        # Redistribute weights to include GPU
        overall = (cpu_score * 0.20 + mem_score * 0.15 + gpu_score * 0.20 +
                   cost_score * 0.25 + idle_score * 0.20)

    # Right-sizing
    suggested, savings_pct = _suggest_right_size(
        instance_type, avg_cpu, avg_mem, has_gpu, avg_gpu or 0
    )
    savings_usd = total_cost * (savings_pct / 100) if savings_pct > 0 else 0

    # Generate recommendations
    recs = []
    if avg_cpu < 20:
        recs.append(f"CPU utilization averages {avg_cpu:.0f}% — instance is significantly over-provisioned")
    elif avg_cpu < 40:
        recs.append(f"CPU utilization averages {avg_cpu:.0f}% — consider downsizing")

    if avg_mem < 20:
        recs.append(f"Memory utilization averages {avg_mem:.0f}% — over-provisioned")

    if has_gpu and avg_gpu is not None and avg_gpu < 20:
        recs.append(f"GPU utilization averages {avg_gpu:.0f}% — consider batching workloads or using a CPU instance")

    if idle_hours > total_hours * 0.3:
        recs.append(f"Instance idle {idle_hours:.0f} of {total_hours:.0f} hours ({idle_hours/total_hours*100:.0f}%) — use spot instances or auto-scaling")

    if suggested:
        recs.append(f"Right-size to {suggested} for ~{savings_pct:.0f}% cost reduction (${savings_usd:.2f} over {days}d)")

    if not recs:
        recs.append("Instance is well-utilized — no changes recommended")

    timestamps = [r["timestamp"] for r in rows]

    prof = InstanceProficiency(
        instance_id=instance_id,
        instance_type=instance_type,
        period_start=min(timestamps) if timestamps else "",
        period_end=max(timestamps) if timestamps else "",
        n_samples=len(rows),
        cpu_score=cpu_score,
        memory_score=mem_score,
        gpu_score=gpu_score,
        cost_score=cost_score,
        idle_score=idle_score,
        overall_score=round(overall, 1),
        cpu_level=_score_to_level(cpu_score),
        memory_level=_score_to_level(mem_score),
        gpu_level=_score_to_level(gpu_score) if gpu_score is not None else None,
        cost_level=_score_to_level(cost_score),
        overall_level=_score_to_level(overall),
        avg_cpu=round(avg_cpu, 1),
        avg_memory=round(avg_mem, 1),
        avg_gpu=round(avg_gpu, 1) if avg_gpu is not None else None,
        peak_cpu=round(peak_cpu, 1),
        peak_memory=round(peak_mem, 1),
        peak_gpu=round(peak_gpu, 1) if peak_gpu is not None else None,
        total_cost=round(total_cost, 2),
        idle_hours=round(idle_hours, 1),
        active_hours=round(active_hours, 1),
        recommendations=recs,
        right_size_suggestion=suggested,
        potential_savings_pct=savings_pct,
        potential_savings_usd=round(savings_usd, 2),
    )

    return prof


def analyze_cost_forecast(db_path: str, instance_id: str,
                          days: int = 30) -> Optional[CostForecast]:
    """Predict future costs based on recent trends."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    cutoff = (datetime.now() - timedelta(days=days)).isoformat()

    rows = conn.execute(
        "SELECT timestamp, value FROM cloud_metrics "
        "WHERE node_name LIKE ? AND metric_name = 'daily_cost_usd' "
        "AND timestamp > ? ORDER BY timestamp",
        (f"EC2/{instance_id}" if not instance_id.startswith("EC2/") else instance_id, cutoff)
    ).fetchall()
    conn.close()

    if len(rows) < 3:
        return None

    costs = [r["value"] for r in rows]
    avg_cost = sum(costs) / len(costs)

    # Linear regression for trend
    n = len(costs)
    x_mean = (n - 1) / 2
    y_mean = avg_cost
    numerator = sum((i - x_mean) * (costs[i] - y_mean) for i in range(n))
    denominator = sum((i - x_mean) ** 2 for i in range(n))
    slope = numerator / denominator if denominator != 0 else 0

    # Trend classification
    daily_change_pct = (slope / avg_cost * 100) if avg_cost > 0 else 0
    if daily_change_pct > 2:
        trend = "increasing"
    elif daily_change_pct < -2:
        trend = "decreasing"
    else:
        trend = "stable"

    # Forecast
    forecast_7d = max(0, avg_cost * 7 + slope * sum(range(n, n + 7)))
    forecast_30d = max(0, avg_cost * 30 + slope * sum(range(n, n + 30)))

    # Anomaly detection: any day > 2 std deviations
    if n >= 3:
        std = (sum((c - avg_cost) ** 2 for c in costs) / n) ** 0.5
        anomaly = any(abs(c - avg_cost) > 2 * std for c in costs[-3:])
        anomaly_detail = None
        if anomaly:
            max_cost = max(costs[-3:])
            anomaly_detail = f"Recent cost spike: ${max_cost:.2f} (avg: ${avg_cost:.2f})"
    else:
        anomaly = False
        anomaly_detail = None

    return CostForecast(
        entity=instance_id,
        current_daily_avg=round(avg_cost, 2),
        trend=trend,
        trend_pct=round(daily_change_pct, 2),
        forecast_7d=round(forecast_7d, 2),
        forecast_30d=round(forecast_30d, 2),
        anomaly_detected=anomaly,
        anomaly_detail=anomaly_detail,
    )


def analyze_cloud_group(db_path: str, days: int = 7) -> Optional[CloudGroupReport]:
    """Aggregate cloud analytics across all instances."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row

    # Get all unique instances (exclude EC2/ prefixed duplicates)
    instances = conn.execute(
        "SELECT DISTINCT node_name, instance_type FROM cloud_metrics "
        "WHERE node_name NOT LIKE 'EC2/%' AND instance_type IS NOT NULL"
    ).fetchall()
    conn.close()

    if not instances:
        return None

    proficiencies = []
    total_cost = 0
    total_waste = 0
    cpu_scores = []
    mem_scores = []
    gpu_scores = []

    for inst in instances:
        prof = analyze_instance_proficiency(db_path, inst["node_name"], days)
        if prof:
            proficiencies.append(prof)
            total_cost += prof.total_cost
            cpu_scores.append(prof.cpu_score)
            mem_scores.append(prof.memory_score)
            if prof.gpu_score is not None:
                gpu_scores.append(prof.gpu_score)
            total_waste += prof.potential_savings_usd

    if not proficiencies:
        return None

    # Cost forecast for total
    forecasts = []
    for inst in instances:
        fc = analyze_cost_forecast(db_path, inst["node_name"], days)
        if fc:
            forecasts.append(fc)

    total_forecast_30d = sum(f.forecast_30d for f in forecasts)

    # Top wasters (sorted by savings potential)
    top_wasters = sorted(proficiencies, key=lambda p: p.potential_savings_usd, reverse=True)[:3]

    # Group recommendations
    recs = []
    waste_pct = (total_waste / total_cost * 100) if total_cost > 0 else 0

    if waste_pct > 30:
        recs.append(f"${total_waste:.2f} ({waste_pct:.0f}%) of spending could be saved through right-sizing")
    if any(p.idle_hours > p.active_hours for p in proficiencies):
        idle_instances = [p.instance_id for p in proficiencies if p.idle_hours > p.active_hours]
        recs.append(f"{len(idle_instances)} instances are idle more than 50% of the time — consider spot instances or scheduling")
    if any(p.gpu_score is not None and p.gpu_score < 30 for p in proficiencies):
        recs.append("GPU instances with low utilization detected — batch inference workloads or switch to CPU instances")

    avg_overall = sum(p.overall_score for p in proficiencies) / len(proficiencies)
    if avg_overall < 50:
        recs.append("Overall cloud efficiency is low — review instance sizing across the board")

    if not recs:
        recs.append("Cloud spending is efficient — continue monitoring for changes")

    return CloudGroupReport(
        group_name="All Cloud Instances",
        instances=[{
            "id": p.instance_id,
            "type": p.instance_type,
            "overall_score": p.overall_score,
            "overall_level": p.overall_level,
            "cpu_score": p.cpu_score,
            "memory_score": p.memory_score,
            "gpu_score": p.gpu_score,
            "cost_score": p.cost_score,
            "total_cost": p.total_cost,
            "savings_pct": p.potential_savings_pct,
            "savings_usd": p.potential_savings_usd,
            "right_size": p.right_size_suggestion,
            "recommendations": p.recommendations,
        } for p in proficiencies],
        total_cost_7d=round(total_cost, 2),
        total_cost_30d_forecast=round(total_forecast_30d, 2),
        avg_cpu_efficiency=round(sum(cpu_scores) / len(cpu_scores), 1) if cpu_scores else 0,
        avg_memory_efficiency=round(sum(mem_scores) / len(mem_scores), 1) if mem_scores else 0,
        avg_gpu_efficiency=round(sum(gpu_scores) / len(gpu_scores), 1) if gpu_scores else None,
        waste_pct=round(waste_pct, 1),
        waste_usd=round(total_waste, 2),
        top_wasters=[{
            "id": p.instance_id,
            "type": p.instance_type,
            "savings_usd": p.potential_savings_usd,
            "right_size": p.right_size_suggestion,
        } for p in top_wasters],
        improving=0,  # TODO: track over time
        declining=0,
        recommendations=recs,
    )
