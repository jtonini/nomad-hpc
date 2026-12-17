# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""
NØMAÐ Edu Insights — User-Facing Recommendation Aggregator

Aggregates per-job recommendations (already computed in scoring.py) into a
structured summary across a user's recent jobs. Powers `nomad edu me` for
self-service users who want to know "how am I doing on this cluster?"

Aggregation strategy is dimension-aware:

    Discrete (cores, GPUs)     → mode of suggested_value
    Continuous (mem, time)     → quantile of actual_usage × buffer factor

This lets continuous quantities aggregate sensibly. Mode-of-string fails on
continuous values because each job produces a unique recommendation; the
distribution is what carries the signal.

Per threshold baseline 2026-05-01:
    Default threshold = 40 across all dimensions
    Configurable via [thresholds] section in nomad.toml
    A dimension surfaces only if >50% of recent jobs scored below threshold
"""

from __future__ import annotations

import logging
import sqlite3
import math
import statistics
from collections import Counter
from itertools import groupby
from dataclasses import dataclass, field
from typing import Any, Optional

from nomad.edu.population import score_person, trend
from nomad.edu.progress import _count_user_jobs, _load_user_jobs, _load_user_sessions, _score_sessions
from nomad.edu.scoring import (
    DimensionScore,
    JobFingerprint,
    SessionFingerprint,
    Suggestion,
    dimension_weights,
    format_duration_human,
    format_memory,
    format_time_slurm,
    MEMORY_ROOM,
    round_memory_up,
    round_time_up,
)

logger = logging.getLogger(__name__)


# ── Defaults ─────────────────────────────────────────────────────────

DEFAULT_THRESHOLDS: dict[str, float] = {
    "cpu":             40.0,
    "memory":          40.0,
    "time":            40.0,
    "io":              40.0,
    "gpu":             40.0,
    "memory_pressure": 40.0,   # workstation: how saturated host RAM was
    "duration_fit":    40.0,   # workstation: how long the session ran
}

DEFAULT_SYSTEMIC_RATIO = 0.5
SEVERITY_CRITICAL_AVG = 15.0
SEVERITY_HIGH_AVG     = 30.0
SEVERITY_CRITICAL_RATIO = 0.8

# Buffer factors for continuous-quantity recommendations.
# Configurable in future via TOML; constants for now.
MEMORY_BUFFER_FACTOR = MEMORY_ROOM          # 1.67.1: was 2.0; the single job's room (scoring)
TIME_BUFFER_FACTOR = 1.5
USAGE_QUANTILE = 0.95  # use p95 of usage (covers most of the user's jobs)


# Map short dim keys (used in fingerprints) to display names
KEY_TO_DISPLAY = {
    "cpu":             "CPU Efficiency",
    "memory":          "Memory Efficiency",
    "time":            "Time Limit",
    "io":              "Filesystem I/O",
    "gpu":             "GPU Utilization",
    "memory_pressure": "Workstation Memory Pressure",
    "duration_fit":    "Workstation Session Duration",
}

# Human-readable labels for directives (NØMAÐ is for non-specialists too):
# directive -> (SLURM flag shown to the user, singular unit, plural unit).
DIRECTIVE_LABEL = {
    "ntasks": ("--ntasks", "core", "cores"),
    "cpus-per-task": ("--cpus-per-task", "core", "cores"),
    # How the job asked for its cores isn't known: name both.
    "cores": ("--cpus-per-task (or --ntasks)", "core", "cores"),
    "gres":   ("--gres=gpu", "GPU", "GPUs"),
    "mem":    ("--mem", "", ""),      # value already carries a unit (e.g. 32G)
    "time":   ("--time", "", ""),     # value is HH:MM:SS
}

# Aggregation strategy per directive type.
#   "mode"          -> pick the most common suggested_value (integers)
#   "quantile"      -> p95 of actual_usage × buffer factor (continuous)
DIRECTIVE_STRATEGY = {
    "ntasks": "mode",
    "cpus-per-task": "mode",
    "cores": "mode",
    "gres":   "mode",
    "mem":    "quantile",
    "time":   "quantile",
}

# Verdict thresholds — stricter than per-dimension threshold of 40, because
# verdicts fire only when a dimension is genuinely bad (not borderline).
VERDICT_MEMORY_PRESSURE_MAX = 20.0   # score <= 20 means peak >= 80% of host RAM
VERDICT_DURATION_FIT_MAX    = 30.0   # score <= 30 means span >= 12h
VERDICT_MIN_SESSIONS        = 2      # pattern, not a one-off
VERDICT_CHRONIC_MIN_SESSIONS = 10   # many pressured sessions (any duration) = chronic
VERDICT_HEADROOM_MIN        = 2.0    # cluster tier must be >= 2x peak to fire Verdict A
# Long compute without memory pressure: sessions of 12 h or more that kept at
# least half the workstation's cores busy (and 2 or more), adding up to a day
# or more in the window. One long run counts: a simulation left running for
# three days is one session.
VERDICT_COMPUTE_MIN_SPAN_HOURS  = 12.0
VERDICT_COMPUTE_HOST_SHARE      = 0.5
VERDICT_COMPUTE_MIN_CORES       = 2.0
VERDICT_COMPUTE_MIN_TOTAL_HOURS = 24.0



# ── Data classes ─────────────────────────────────────────────────────

@dataclass
class UsageStats:
    """Distribution of actual usage across affected jobs."""
    median: float
    p25: float
    p75: float
    min: float
    max: float
    unit: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "median": self.median,
            "p25": self.p25,
            "p75": self.p75,
            "min": self.min,
            "max": self.max,
            "unit": self.unit,
        }


@dataclass
class Issue:
    """One systemic recommendation across a user's recent jobs."""
    dimension: str
    dimension_key: str
    affected_jobs: int
    total_applicable: int
    avg_score: float
    severity: str           # "critical" / "high" / "medium"
    trajectory: str         # "improving" / "stable" / "worsening"

    # Recommendation: structured numeric + display strings
    directive: str = ""               # "mem", "time", "ntasks", "gres"
    suggested_value: float = 0.0      # final recommendation in canonical units
    suggested_display: str = ""       # "4G", "18:00:00", "1"
    directive_label: str = ""         # human phrase: "--ntasks from 8 to 1 core"
    current_value_typical: float = 0.0  # modal/median of current requests
    current_display: str = ""         # "200 GB"
    usage_stats: UsageStats | None = None
    strategy: str = ""                # "mode" / "p95_with_buffer"
    rationale: str = ""               # why the problem matters (educational framing)
    suggestion_rationale: str = ""    # how the suggested value was chosen
    kind: str = "dimension"           # "dimension" (per-dim aggregate) or "verdict" (cross-cutting)
    context: dict[str, Any] | None = None  # structured payload for verdict-kind issues (target cluster, sbatch snippet, ...)
    cluster: str | None = None        # scope: which cluster this dimension issue came from (None = unscoped/verdict)
    partition: str | None = None      # scope: which partition within that cluster
    direction: str = ""               # "lower" (asked for more than used) / "raise" (ran short)
    other_direction_jobs: int = 0     # flagged jobs pointing the other way
    advice_jobs: int = 0              # flagged jobs the suggested value is worked out from
    # 1.45.0: the measured jobs where this issue was found, by how they ended. Sizing advice
    # (cores, memory, time, GPUs) comes only from jobs whose use says what they need (SIZED_FROM):
    # a job that failed at setup never reached its real work, so it looks like it needed little.
    completed_jobs: int = 0
    failed_jobs: int = 0              # FAILED (and, for advice they don't inform, TIMEOUT / OUT_OF_MEMORY)
    # 1.47.0: the jobs this was found in (a "failed" card: the jobs that failed), newest first,
    # at most FLAGGED_JOBS_MAX: each {job_id, site, partition, name, ended, state} and, for a
    # dimension, its score, what was asked and used (asked, used, unit; GPUs: busy_pct) where
    # the score says, and its detail. How much this dimension counts in the overall: weight.
    jobs: list[dict[str, Any]] = field(default_factory=list)
    weight: float = 1.0

    @property
    def affected_ratio(self) -> float:
        return (self.affected_jobs / self.total_applicable
                if self.total_applicable else 0.0)


@dataclass
class UserInsights:
    """Aggregate insight summary for a user across recent jobs and sessions.

    Only jobs NØMAÐ measured are scored -- the rule Trajectory and Group
    Reports follow -- and the overall score, dimensions and change are
    computed exactly as there (nomad.edu.population), so a person's own
    page and their line in a list agree.
    """
    username: str
    job_count: int              # jobs scored: finished in the window AND measured
    window_days: int
    session_count: int = 0
    session_window_days: int = 7
    total_job_count: int = 0    # all of the user's jobs ending in the window,
                                # any state -- matching the dashboard
    issues: list[Issue] = field(default_factory=list)
    # improving / steady / declining over the window's weeks, or
    # too_few_weeks when there aren't two weeks with measured jobs
    overall_trajectory: str = "too_few_weeks"
    overall_score: float | None = None    # None: nothing measured to score
    weights: dict[str, float] = field(default_factory=dict)   # [edu.weights] the overall used (1.47.0)
    finished_job_count: int = 0           # COMPLETED/FAILED/TIMEOUT/OUT_OF_MEMORY in the window;
                                          # job_count of these were measured
    overall_change: float | None = None   # last week with jobs minus the first
    dimensions: dict[str, float] = field(default_factory=dict)  # average per dimension

    @property
    def has_issues(self) -> bool:
        return bool(self.issues)


# ── Configuration ────────────────────────────────────────────────────

def _load_thresholds(config: dict[str, Any] | None = None) -> dict[str, float]:
    """Load thresholds from config, falling back to defaults."""
    thresholds = dict(DEFAULT_THRESHOLDS)
    if config and isinstance(config.get("thresholds"), dict):
        for key, value in config["thresholds"].items():
            if key in thresholds:
                try:
                    thresholds[key] = float(value)
                except (TypeError, ValueError):
                    logger.warning(
                        f"Invalid threshold for {key}: {value!r}; using default"
                    )
    return thresholds


def _load_cluster_capacities(db_path: str) -> list[dict[str, Any]]:
    """
    Load distinct cluster memory tiers from node_state.

    Returns a list of {cluster, memory_mb, memory_gb, node_count, partitions,
    partition} dicts, sorted ascending by memory_mb. Used by the verdict
    builder to pick a promotion target. Site-agnostic: reads whatever
    clusters the DB has been syncing. cluster is the site (source_site) in a
    combined database, where node_state's own cluster is often 'default'.

    partition is the tier's own partition, the one to suggest: of the
    partitions with only this tier's nodes, the one with the most (a lab's
    condo partition holds a few of them; an overlay partition spans tiers);
    when every partition spans tiers, the one with most of this tier's nodes
    and fewest others. (Until 1.13 the first name among the tier's nodes'
    partitions, which could be an overlay or a lab's own.) partitions, all
    the tier's nodes' partitions, stays for callers that read it.

    Empty list means no recent node_state data — verdict builder will
    treat this as "cannot promote anywhere" rather than crashing.
    """
    capacities: list[dict[str, Any]] = []
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(node_state)")}
            site = ("source_site" if "source_site" in cols
                    else "cluster" if "cluster" in cols else "NULL")
            rows = con.execute(
                f"""
                SELECT {site}, node_name, memory_total_mb, partitions, timestamp
                FROM node_state
                WHERE timestamp > datetime('now', '-1 day')
                  AND memory_total_mb > 0
                ORDER BY timestamp
                """
            ).fetchall()
        finally:
            con.close()
    except sqlite3.Error as e:
        logger.warning(f"_load_cluster_capacities: DB error: {e}")
        return capacities

    # Each node as last seen: its memory and partitions.
    nodes: dict[tuple, tuple[int, set[str]]] = {}
    for cluster, node, mem_mb, partitions, _ts in rows:
        names = {p.strip().rstrip("*") for p in str(partitions or "").split(",")}
        nodes[(cluster, node)] = (int(mem_mb), {p for p in names if p})

    members: dict[tuple, set] = {}          # (cluster, partition) -> nodes
    for (cluster, node), (_mem, parts) in nodes.items():
        for p in parts:
            members.setdefault((cluster, p), set()).add(node)
    tiers: dict[tuple, set] = {}            # (cluster, memory) -> nodes
    for (cluster, node), (mem, _parts) in nodes.items():
        tiers.setdefault((cluster, mem), set()).add(node)

    for (cluster, mem_mb), tier_nodes in sorted(tiers.items(), key=lambda t: (t[0][1], str(t[0][0]))):
        names = sorted({p for n in tier_nodes for p in nodes[(cluster, n)][1]})
        own = [p for p in names if p != "all" and members[(cluster, p)] <= tier_nodes]
        if own:
            partition = max(own, key=lambda p: (len(members[(cluster, p)]), -names.index(p)))
        else:
            spanning = [p for p in names if p != "all"] or names
            partition = max(spanning, key=lambda p: (
                len(members[(cluster, p)] & tier_nodes),
                -len(members[(cluster, p)] - tier_nodes), -names.index(p))) if spanning else ""
        capacities.append({
            "cluster": cluster,
            "memory_mb": mem_mb,
            "memory_gb": round(mem_mb / 1024.0, 1),
            "node_count": len(tier_nodes),
            "partitions": ",".join(names),
            "partition": partition,
        })
    return capacities


def _tier_partition(target: dict[str, Any]) -> str:
    """The partition to suggest for a memory tier (see _load_cluster_capacities)."""
    if target.get("partition"):
        return target["partition"]
    partitions = (target.get("partitions") or "").split(",")
    return next((p for p in partitions if p and p != "all"), partitions[0] if partitions else "")


def _load_partition_wait(db_path: str) -> dict[tuple[str | None, str], float]:
    """
    Historical queue wait per (site, partition), in SECONDS: how long jobs
    waited to start once they could (nomad.db.jobkeys.queue_wait_sql). Used
    by the queue-aware promotion verdict to weigh "how long would I wait if
    I moved to the cluster?". The site is source_site in a combined database
    and None in a single site's own (its jobs carry no site); look a wait up
    with _partition_wait. (Until 1.13 this asked jobs for a cluster column,
    which only demo databases have, so it never found a wait.)

    Uses the MEDIAN (robust to outliers) over recent completed jobs.

    Returns {} when there is no jobs table, no wait data, or any error — a
    common case for smaller institutions that register only workstations and
    no HPC cluster. An empty result means "no queue signal": the verdict then
    falls back to the memory-only recommendation and makes NO queue claims.
    Never crashes, never fabricates.
    """
    from nomad.db.jobkeys import queue_wait_sql
    waits: dict[tuple[str | None, str], list[float]] = {}
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            cols = {r[1] for r in con.execute("PRAGMA table_info(jobs)")}
            if "wait_time_seconds" not in cols:
                return {}
            site = ("source_site" if "source_site" in cols
                    else "cluster" if "cluster" in cols else "NULL")
            wait = queue_wait_sql(cols)
            rows = con.execute(
                f"""
                SELECT {site}, partition, {wait} AS w
                FROM jobs
                WHERE wait_time_seconds IS NOT NULL
                  AND partition IS NOT NULL
                """
            ).fetchall()
            for cluster, partition, wait_s in rows:
                if wait_s is not None and wait_s >= 0:
                    waits.setdefault((cluster, partition), []).append(float(wait_s))
        finally:
            con.close()
    except sqlite3.Error as e:
        logger.warning(f"_load_partition_wait: DB error: {e}")
        return {}
    return {
        key: statistics.median(vals)
        for key, vals in waits.items()
        if vals
    }


def _partition_wait(waits: dict, cluster: str | None, partition: str) -> float | None:
    """The median wait of a partition at a site, from _load_partition_wait:
    by site and partition, else (a single site's database, whose jobs carry
    no site) by partition alone."""
    if (cluster, partition) in waits:
        return waits[(cluster, partition)]
    return waits.get((None, partition))


# Thresholds for detecting workstation memory-thrashing (tunable constants,
# portable across deployments — describe a pattern, not a site).
THRASH_SWAP_MB_MIN    = 2048.0   # active swap well above idle baseline
THRASH_IOWAIT_PCT_MIN = 15.0     # CPU stalled on I/O (paging) this fraction


def _assess_thrashing(db_path: str, hostname: str) -> dict[str, Any] | None:
    """
    Assess whether a workstation host is memory-THRASHING — i.e. slow *because*
    of memory pressure (paging to disk), not merely at the RAM ceiling.

    This is the evidence that distinguishes "the cluster is genuinely faster
    even with a queue" (thrashing: the workstation wastes time swapping) from
    "at the ceiling but fine" (no thrashing: an honest tradeoff).

    Reads the latest workstation_state row for the host: swap_used_mb and
    cpu_iowait_pct. Thrashing = active swap AND elevated iowait.

    Returns None when there is no host state at all (can't assess — the
    verdict then makes NO thrashing claim and uses tradeoff wording). Never
    fabricates: absence of evidence is reported as absence, not as "fine".
    """
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = con.execute(
                """
                SELECT swap_used_mb, cpu_iowait_pct
                FROM workstation_state
                WHERE hostname = ?
                ORDER BY timestamp DESC
                LIMIT 1
                """,
                (hostname,),
            ).fetchone()
        finally:
            con.close()
    except sqlite3.Error as e:
        logger.warning(f"_assess_thrashing: DB error: {e}")
        return None

    if row is None:
        return None  # no host state — cannot assess, make no claim

    swap_mb = float(row[0] or 0.0)
    iowait_pct = float(row[1] or 0.0)
    thrashing = (swap_mb >= THRASH_SWAP_MB_MIN
                 and iowait_pct >= THRASH_IOWAIT_PCT_MIN)
    return {
        "thrashing": thrashing,
        "swap_used_mb": swap_mb,
        "iowait_pct": iowait_pct,
        # Fraction of CPU time lost to I/O stall — used to estimate recovered
        # time on the cluster. Only meaningful when thrashing.
        "iowait_fraction": iowait_pct / 100.0 if thrashing else 0.0,
    }


# Queue-wait decision zones (SECONDS). Fixed at HEALTHY-SYSTEM ideals — NOT
# recalibrated to any deployment's reality. A partition whose real wait sits
# far above these is a capacity-constraint signal the verdict surfaces
# honestly, rather than normalizing a long queue as "fine".
QUEUE_ZONE_CLEAN_S  = 1 * 3600     # < 1h  — promote cleanly
QUEUE_ZONE_NOTE_S   = 4 * 3600     # 1-4h  — promote, note the wait
QUEUE_ZONE_CAVEAT_S = 24 * 3600    # 4-24h — promote, prominent caveat
# > 24h — HEDGE: promote only if thrashing recovery clearly beats the wait.


def _time_to_results(
    queue_wait_s: float | None,
    thrash: dict[str, Any] | None,
    compute_hours: float | None = None,
) -> dict[str, Any]:
    """
    Decide how queue wait modulates a promotion recommendation, weighted by
    thrashing evidence. Returns a structured verdict-modulation dict — NEVER a
    fabricated speedup number.

    Inputs (all optional; the function degrades honestly on missing data):
      queue_wait_s  — median queue wait for the target partition, or None if
                      no wait history (then no modulation: 'unknown' zone).
      thrash        — result of _assess_thrashing, or None if host state
                      couldn't be assessed (then no thrashing claim).
      compute_hours — measured actual compute time, if available. Used ONLY to
                      strengthen a confident message; never required, never the
                      sole basis (its production reliability is unverified).

    Returns {zone, thrashing, wait_hours, recommend, confidence, ...} where:
      zone       — 'unknown'|'clean'|'note'|'caveat'|'hedge'
      recommend  — 'promote' | 'promote_hedged'
      confidence — 'high' (thrashing proven, cluster clearly wins)
                   'moderate' (short/no queue)
                   'tradeoff' (long queue, no thrashing — honest tradeoff)
    """
    thrashing = bool(thrash and thrash.get("thrashing"))
    iowait_frac = float(thrash.get("iowait_fraction", 0.0)) if thrash else 0.0

    # No wait history -> no queue modulation. Memory-only verdict stands.
    if queue_wait_s is None:
        return {
            "zone": "unknown", "thrashing": thrashing,
            "wait_hours": None, "recommend": "promote",
            "confidence": "moderate",
        }

    wait_h = queue_wait_s / 3600.0

    # Zone from the fixed healthy-system thresholds.
    if queue_wait_s < QUEUE_ZONE_CLEAN_S:
        zone = "clean"
    elif queue_wait_s < QUEUE_ZONE_NOTE_S:
        zone = "note"
    elif queue_wait_s < QUEUE_ZONE_CAVEAT_S:
        zone = "caveat"
    else:
        zone = "hedge"

    # Short queues: promote (the memory case wins easily).
    if zone in ("clean", "note", "caveat"):
        return {
            "zone": zone, "thrashing": thrashing, "wait_hours": wait_h,
            "recommend": "promote",
            "confidence": "high" if thrashing else "moderate",
        }

    # HEDGE zone (>24h): promotion only clearly wins if the workstation is
    # thrashing badly enough that recovered compute time exceeds the wait.
    # We do NOT fabricate a runtime; we compare only when compute_hours is
    # available AND thrashing is proven. Otherwise: honest tradeoff.
    if thrashing and compute_hours and iowait_frac > 0:
        ws_effective_h = compute_hours / max(1e-6, (1.0 - iowait_frac))
        recovered_h = ws_effective_h - compute_hours  # time lost to paging
        # Cluster wins if the paging penalty (per the SAME work, and it
        # recurs every run) outweighs the one-time queue wait.
        if recovered_h >= wait_h:
            return {
                "zone": "hedge", "thrashing": True, "wait_hours": wait_h,
                "recommend": "promote",
                "confidence": "high",
                "recovered_hours": round(recovered_h, 1),
            }

    # Long queue, and we cannot show the cluster clearly wins -> hedge.
    return {
        "zone": "hedge", "thrashing": thrashing, "wait_hours": wait_h,
        "recommend": "promote_hedged",
        "confidence": "tradeoff",
    }


def _user_compute_hours(db_path: str, username: str) -> float | None:
    """
    Total ACTUAL compute time (hours) for a user's recent workstation sessions,
    from the cpu_usage_usec delta (MAX-MIN) per session (the slice while its
    counters grow: nomad.workstation_sessions, 1.13.2; by session_epoch the
    time between two logins was lost). This is measured compute time,
    distinct from wall-clock session span.

    Returns None when there is no usable cpu_usage data (so the time-to-results
    comparison degrades to evidence-only wording rather than fabricating a
    number). Production reliability of cpu_usage under load is unverified, so a
    None here is expected and handled honestly downstream.
    """
    from nomad.workstation_sessions import split
    try:
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            snaps = con.execute(
                """
                SELECT COALESCE(hostname, '') || char(0) || uid, timestamp, session_epoch,
                       cpu_usage_usec, memory_peak_bytes
                FROM workstation_user_snapshot
                WHERE username = ?
                ORDER BY hostname, uid, timestamp
                """,
                (username,),
            )
            deltas = []
            for rows in split(snaps):
                cpus = [r[3] for r in rows if r[3] is not None]
                if cpus and max(cpus) > min(cpus):
                    deltas.append(float(max(cpus) - min(cpus)))
        finally:
            con.close()
    except sqlite3.Error as e:
        logger.warning(f"_user_compute_hours: DB error: {e}")
        return None
    if not deltas:
        return None
    total_usec = sum(deltas)
    return total_usec / 1_000_000 / 3600.0


# ── Aggregation strategies ───────────────────────────────────────────

def _quantile(values: list[float], q: float) -> float:
    """Compute the q-th quantile of values (0 <= q <= 1). Linear interpolation."""
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    sorted_vals = sorted(values)
    pos = q * (len(sorted_vals) - 1)
    lower_idx = int(pos)
    frac = pos - lower_idx
    if lower_idx + 1 >= len(sorted_vals):
        return sorted_vals[-1]
    return sorted_vals[lower_idx] + frac * (
        sorted_vals[lower_idx + 1] - sorted_vals[lower_idx]
    )


def _aggregate_mode(suggestions: list[Suggestion]) -> tuple[float, str, str]:
    """
    Mode-based aggregation for discrete quantities (cores, GPUs).

    Returns (suggested_value, strategy_label, rationale).
    """
    values = [s.suggested_value for s in suggestions]
    counter = Counter(values)
    modal_value, modal_count = counter.most_common(1)[0]
    # Each value is one job's own suggestion, from what it used. This used to
    # read "the most common request across your flagged jobs": the value is
    # what the jobs needed, not what they asked for.
    n = len(suggestions)
    if n == 1:
        rationale = "what the flagged job needed, from what it used"
    elif modal_count == n:
        rationale = f"what each of the {n} flagged jobs needed, from what they used"
    else:
        rationale = (f"what {modal_count} of the {n} flagged jobs needed, "
                     "from what they used")
    return modal_value, "mode", rationale


def _aggregate_quantile(
    suggestions: list[Suggestion],
    buffer_factor: float,
    rounder,
) -> tuple[float, str, str]:
    """
    Quantile-based aggregation for continuous quantities (memory, time).

    Take p95 of actual_usage across jobs, multiply by buffer, round up to a
    SLURM-friendly value. Returns (suggested_value, strategy_label, rationale).
    """
    usages = [s.actual_usage for s in suggestions if s.actual_usage > 0]
    if not usages:
        # Fallback: use median of suggested_value as the engine had nothing else
        return _aggregate_mode(suggestions)
    p95 = _quantile(usages, USAGE_QUANTILE)
    target = p95 * buffer_factor
    suggested_value = rounder(target)
    pct_label = int(USAGE_QUANTILE * 100)
    # Say how many jobs the value actually fits. "covers 95% of your jobs"
    # was printed for a single job, where a percentile means nothing.
    n = len(usages)
    fits = sum(1 for u in usages if u <= suggested_value)
    buffer = f"with a {buffer_factor:g}x safety buffer"
    if n == fits == 1:
        rationale = f"fits what the flagged job used, {buffer}"
    elif fits == n:
        rationale = f"fits what each of the {n} flagged jobs used, {buffer}"
    else:
        rationale = (f"fits what {fits} of the {n} flagged jobs used, {buffer} "
                     f"over the {pct_label}th percentile")
    return suggested_value, f"p{pct_label}_with_{buffer_factor:g}x_buffer", rationale


def _build_usage_stats(suggestions: list[Suggestion]) -> UsageStats | None:
    """Compute the distribution of actual_usage across suggestions."""
    usages = [s.actual_usage for s in suggestions if s.actual_usage > 0]
    if not usages:
        return None
    sorted_u = sorted(usages)
    return UsageStats(
        median=statistics.median(sorted_u),
        p25=_quantile(sorted_u, 0.25),
        p75=_quantile(sorted_u, 0.75),
        min=sorted_u[0],
        max=sorted_u[-1],
        unit=suggestions[0].unit,
    )


def _typical_current_value(suggestions: list[Suggestion]) -> float:
    """
    Pick the typical current_value (what the user usually requests). Mode for
    discrete, median for continuous. Both use suggestion list directly.
    """
    values = [s.current_value for s in suggestions if s.current_value > 0]
    if not values:
        return 0.0
    counter = Counter(values)
    modal_value, modal_count = counter.most_common(1)[0]
    if modal_count >= len(values) * 0.5:
        return modal_value  # clearly typical
    return statistics.median(sorted(values))


CORE_DIRECTIVES = ("ntasks", "cpus-per-task", "cores")


def _directive_family(directive: str) -> str:
    return "cores" if directive in CORE_DIRECTIVES else directive


def sbatch_lines(directive: str, display: str) -> list[str]:
    """The #SBATCH line(s) for an issue's suggestion: the flag as Slurm
    takes it ("cores", the flag not known, names --cpus-per-task and says
    when --ntasks is the one; GPUs are --gres=gpu:N)."""
    if directive == "cores":
        return [f"#SBATCH --cpus-per-task={display}",
                f"(or --ntasks={display}, if the job runs several tasks: srun, MPI)"]
    if directive == "gres":
        return [f"#SBATCH --gres=gpu:{display}"]
    return [f"#SBATCH --{directive}={display}"]


def _format_value_for_directive(directive: str, value: float) -> str:
    """Render a numeric value as a human-readable string for the directive."""
    if directive == "mem":
        return format_memory(value)
    if directive == "time":
        return format_time_slurm(value)
    if directive in ("ntasks", "cpus-per-task", "cores", "gres"):
        return str(int(value))
    return str(value)


# ── Aggregation: per-dimension Issue construction ────────────────────

def _compute_dimension_trajectory(
    fingerprints: list[JobFingerprint],
    dim_key: str,
) -> str:
    """First-half-vs-second-half comparison on this dimension's score."""
    if dim_key not in KEY_TO_DISPLAY:
        return "stable"
    scores = []
    for fp in fingerprints:
        d = fp.dimensions.get(dim_key)
        if d is not None and d.applicable:
            scores.append(d.score)
    if len(scores) < 4:
        return "stable"
    midpoint = len(scores) // 2
    first_half = sum(scores[:midpoint]) / midpoint
    second_half = sum(scores[midpoint:]) / (len(scores) - midpoint)
    delta = second_half - first_half
    if delta > 5:
        return "improving"
    if delta < -5:
        return "worsening"
    return "stable"


def _classify_severity(avg_score: float, affected_ratio: float) -> str:
    """Critical only if both avg score is severe AND prevalence is high."""
    if (avg_score <= SEVERITY_CRITICAL_AVG
            and affected_ratio >= SEVERITY_CRITICAL_RATIO):
        return "critical"
    if avg_score <= SEVERITY_HIGH_AVG:
        return "high"
    return "medium"


FLAGGED_JOBS_MAX = 50       # the jobs a card lists, newest first (1.47.0)


def _job_entry(fp, d: DimensionScore | None = None) -> dict[str, Any]:
    """One job a card was found in, as the card lists it."""
    e: dict[str, Any] = {
        "job_id": getattr(fp, "job_id", None),
        "site": getattr(fp, "_site", None) or getattr(fp, "cluster", None),
        "partition": getattr(fp, "partition", None),
        "name": getattr(fp, "_name", None),
        "ended": getattr(fp, "_end_time", None) or None,
        "state": _state_of(fp),
    }
    if d is not None:
        e["score"] = round(d.score, 1)
        sg = d.suggestion
        if sg is not None and sg.current_value:
            if sg.directive == "gres":                  # what a GPU score says is how busy they were
                e.update(asked=sg.current_value, unit="GPUs", busy_pct=sg.actual_usage)
            else:
                e.update(asked=sg.current_value, used=sg.actual_usage, unit=sg.unit)
        e["detail"] = d.detail
    return e


def _newest(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(entries, key=lambda e: e.get("ended") or "", reverse=True)[:FLAGGED_JOBS_MAX]


def _aggregate_dimension(
    dim_key: str,
    fingerprints: list[JobFingerprint] | list[SessionFingerprint],
    threshold: float,
) -> Issue | None:
    """Build an Issue for one dimension, or None if not systemic."""
    dim_name = KEY_TO_DISPLAY.get(dim_key, dim_key)
    affected_scores: list[float] = []
    affected_suggestions: list[Suggestion] = []
    total_applicable = 0

    flagged: list[dict[str, Any]] = []

    for fp in fingerprints:
        d = fp.dimensions.get(dim_key)
        if d is None or not d.applicable:
            continue
        total_applicable += 1
        if d.score < threshold:
            affected_scores.append(d.score)
            flagged.append(_job_entry(fp, d))
            if d.suggestion is not None:
                affected_suggestions.append(d.suggestion)

    if total_applicable == 0:
        return None

    affected_ratio = len(affected_scores) / total_applicable
    if affected_ratio < DEFAULT_SYSTEMIC_RATIO:
        return None

    avg_score = sum(affected_scores) / len(affected_scores)
    severity = _classify_severity(avg_score, affected_ratio)
    trajectory = _compute_dimension_trajectory(fingerprints, dim_key)

    # Rationale = why it matters (DIMENSION_FRAMING) + what to do
    # (DIMENSION_REMEDY, for dimensions with no single SLURM directive).
    # Portable across deployments; no site-specific paths.
    rationale = DIMENSION_FRAMING.get(dim_key, "")
    remedy = DIMENSION_REMEDY.get(dim_key, "")
    if remedy:
        rationale = f"{rationale} {remedy}".strip() if rationale else remedy

    issue = Issue(
        dimension=dim_name,
        dimension_key=dim_key,
        affected_jobs=len(affected_scores),
        total_applicable=total_applicable,
        avg_score=avg_score,
        severity=severity,
        trajectory=trajectory,
        rationale=rationale,
        jobs=_newest(flagged),
        weight=dimension_weights().get(dim_key, 1.0),
    )

    # If we have no structured suggestions to aggregate, return the issue
    # without a recommendation — the score is bad but we can't synthesize
    # a typical SLURM directive from no data (e.g. I/O dimension).
    if not affected_suggestions:
        return issue

    # All affected suggestions should share a directive (each scorer uses one).
    # Sanity check; if mixed, take the modal directive. The cores of a job
    # are one thing however it asked for them (--cpus-per-task, --ntasks, or
    # unknown: "cores", 1.13): taken together, and named by the flag the jobs
    # used when they all used the same one, by both otherwise.
    directives = Counter(_directive_family(s.directive) for s in affected_suggestions)
    primary_directive = directives.most_common(1)[0][0]
    same_directive = [s for s in affected_suggestions
                      if _directive_family(s.directive) == primary_directive]
    if primary_directive == "cores":
        flags = {s.directive for s in same_directive}
        primary_directive = flags.pop() if len(flags) == 1 else "cores"

    # Which way the flagged jobs point: asked for more than they used
    # ("lower") or ran out, came close, or used more than they asked for
    # ("raise"). One piece of advice can only go one way, so it is worked
    # out from the jobs that point the way most of them do.
    lower = [s for s in same_directive
             if s.current_value and s.suggested_value < s.current_value]
    raise_ = [s for s in same_directive
              if s.current_value and s.suggested_value > s.current_value]
    if not lower and not raise_:
        return issue            # nothing to change: every suggestion is the request
    direction = "lower" if len(lower) >= len(raise_) else "raise"
    group = lower if direction == "lower" else raise_
    issue.direction = direction
    issue.other_direction_jobs = len(raise_) if direction == "lower" else len(lower)

    # Jobs that ask for very different amounts can't share one value
    # ("3.9G -> 128G" came from jobs asking 3.9G and 160G together). The
    # advice is for the most common request, from the jobs that make it.
    requests = Counter(s.current_value for s in group)
    typical_current, typical_n = requests.most_common(1)[0]
    if typical_n >= 0.5 * len(group):
        core = [s for s in group if s.current_value == typical_current]
    else:
        core = group
        typical_current = statistics.median(sorted(s.current_value for s in group))
    issue.advice_jobs = len(core)

    issue.directive = primary_directive
    issue.usage_stats = _build_usage_stats(core)
    issue.current_value_typical = typical_current
    issue.current_display = _format_value_for_directive(
        primary_directive, typical_current
    )

    # Aggregate using the strategy for this directive
    strategy = DIRECTIVE_STRATEGY.get(primary_directive, "mode")
    if strategy == "mode":
        value, strategy_label, rationale = _aggregate_mode(core)
    elif strategy == "quantile":
        if primary_directive == "mem":
            buffer = MEMORY_BUFFER_FACTOR
            rounder = round_memory_up
        elif primary_directive == "time":
            buffer = TIME_BUFFER_FACTOR
            rounder = round_time_up
        else:
            buffer = 1.5
            rounder = lambda x: int(x)
        value, strategy_label, rationale = _aggregate_quantile(
            core, buffer, rounder,
        )
    else:
        value, strategy_label, rationale = _aggregate_mode(core)

    if direction == "lower" and _directive_family(primary_directive) in ("cores", "gres") \
            and issue.usage_stats is not None:
        # Never fewer cores (GPUs) than the most any of these jobs used (1.65.0):
        # most jobs needing one core while one used ten is no reason to tell
        # the ten-core job to ask for one. When that is the request or more,
        # there is nothing to ask less of.
        most = math.ceil(issue.usage_stats.max - 1e-9)
        if value < most:
            value = most
            n = len(core)
            rationale = ("the most the flagged job used" if n == 1 else
                         f"the most any of the {n} flagged jobs used")

    if direction == "raise" and dim_key in DIMENSION_FRAMING_UNDER:
        # Raising the request: say why in those terms, not "you asked too much".
        issue.rationale = DIMENSION_FRAMING_UNDER[dim_key]

    # Advice has to move the request the way the jobs point. Rounded to a
    # value Slurm takes, it can land on the request itself ("32G -> 32G") or
    # past it; then there is nothing concrete to say, only the finding.
    if (direction == "lower" and value >= typical_current) or \
            (direction == "raise" and value <= typical_current):
        return issue

    issue.suggested_value = value
    issue.suggested_display = _format_value_for_directive(
        primary_directive, value
    )
    issue.strategy = strategy_label
    notes = [rationale]
    if len(core) < len(group):
        notes.append(f"from your {len(core)} flagged jobs that request {issue.current_display}")
    if issue.other_direction_jobs:
        other = "ran short" if direction == "lower" else "asked for much more than they used"
        notes.append(f"{issue.other_direction_jobs} other flagged "
                     f"{'job' if issue.other_direction_jobs == 1 else 'jobs'} {other}")
    issue.suggestion_rationale = "; ".join(notes)

    # Human phrase for the card (NØMAÐ serves non-specialists): name the flag
    # and the unit, not a bare number. e.g. "--ntasks from 8 to 1 core".
    flag, unit_s, unit_p = DIRECTIVE_LABEL.get(primary_directive, ("", "", ""))
    def _u(display, canonical):
        # Append a unit word for count-style directives (ntasks/gres).
        if unit_s and unit_p:
            try:
                n = int(float(canonical))
            except (TypeError, ValueError):
                n = None
            word = unit_s if n == 1 else unit_p
            return f"{display} {word}"
        return display
    cur = _u(issue.current_display, issue.current_value_typical)
    sug = _u(issue.suggested_display, issue.suggested_value)
    if flag:
        issue.directive_label = f"{flag} from {cur} to {sug}"

    return issue


# ── Public API ───────────────────────────────────────────────────────


def _select_verdict_kind(
    peak_gb: float,
    host_gb: float,
    cluster_capacities: list[dict[str, Any]],
) -> tuple[str, dict[str, Any] | None]:
    """
    Decide which verdict fires based on cluster headroom.

    Returns (kind, target_or_None) where kind is one of:
        "promote"             — cluster has >= 2x headroom for peak_gb
        "workload_fits_tool"  — cluster lacks meaningful headroom; workstation
                                is the right tool. Positive framing.
        "exhausted_everywhere" — peak exceeds even largest cluster tier
                                 AND workstation is already top-of-fleet.
                                 Suggest external resources.
    """
    if not cluster_capacities:
        return ("workload_fits_tool", None)

    peak_mb = peak_gb * 1024
    threshold_mb = peak_mb * VERDICT_HEADROOM_MIN

    fitting = [c for c in cluster_capacities if c["memory_mb"] >= threshold_mb]
    if fitting:
        # smallest-fit selection — first element since list is ascending
        return ("promote", fitting[0])

    largest_cluster = cluster_capacities[-1]
    largest_cluster_gb = largest_cluster["memory_gb"]

    # Exhausted-everywhere: peak exceeds even the largest cluster node.
    if peak_gb >= largest_cluster_gb:
        return ("exhausted_everywhere", None)

    # Otherwise: cluster exists but lacks 2x headroom — workstation is right tool.
    return ("workload_fits_tool", None)


def _format_wait(hours: float) -> str:
    """Human-readable queue wait: '45 minutes', '5 hours', '2.5 days'."""
    if hours < 1:
        mins = max(1, int(round(hours * 60)))
        return f"{mins} minutes"
    if hours < 48:
        return f"{hours:.0f} hours" if hours >= 2 else "1 hour"
    return f"{hours / 24:.0f} days"


def _verdict_promote_message(
    peak_gb: float, host_gb: float, span_hours: float,
    target: dict[str, Any], session_count: int, reason: str = "acute",
    queue_mod: dict[str, Any] | None = None,
) -> tuple[str, str, dict[str, Any]]:
    """Verdict A: cluster has meaningful headroom; recommend promotion."""
    headroom = target["memory_gb"] / peak_gb
    sbatch_mem_gb = int(peak_gb * 2)  # 2x peak as starting recommendation
    sbatch_time_h = min(span_hours * 1.5, 7 * 24)  # buffer, cap at 7 days
    sbatch_days = int(sbatch_time_h // 24)
    sbatch_hh = int(sbatch_time_h - sbatch_days * 24)
    time_str = f"{sbatch_days}-{sbatch_hh:02d}:00:00" if sbatch_days else f"{sbatch_hh:02d}:00:00"

    # Pick smallest representative partition name
    partition = _tier_partition(target)

    if reason == "chronic":
        # Chronic: many short sessions repeatedly at the ceiling. Duration is
        # not the story — the recurring pressure is. Don't lean on span length.
        detail = (
            f"Across {session_count} recent sessions your work repeatedly ran "
            f"near this workstation's memory ceiling — peaking at "
            f"{peak_gb:.0f} GB on a {host_gb:.0f} GB host "
            f"({(peak_gb/host_gb)*100:.0f}% saturation). Each session is short, "
            f"but the pattern is consistent: your workflow has outgrown the box. "
            f"{target['cluster']}'s {target['memory_gb']:.0f} GB tier offers "
            f"{headroom:.1f}x headroom, so the same work would run without "
            f"crowding your workstation's RAM."
        )
    else:
        detail = (
            f"Across {session_count} recent sessions, your workload peaked at "
            f"{peak_gb:.0f} GB on a {host_gb:.0f} GB host ({(peak_gb/host_gb)*100:.0f}% saturation) "
            f"with spans averaging {span_hours:.1f}h. "
            f"{target['cluster']}'s {target['memory_gb']:.0f} GB tier offers "
            f"{headroom:.1f}x headroom and would let your work complete without "
            f"competing for your workstation's RAM."
        )
    # Queue-aware wording (plain language — never name-drops "thrashing").
    # Appends a sentence reflecting the target partition's queue and whether
    # the workstation is genuinely memory-bound. Skipped when no queue signal.
    if queue_mod and queue_mod.get("zone") not in (None, "unknown"):
        zone = queue_mod["zone"]
        wh = queue_mod.get("wait_hours")
        wait_str = _format_wait(wh) if wh is not None else "an unknown time"
        if queue_mod.get("recommend") == "promote_hedged":
            if queue_mod.get("thrashing"):
                # Memory-bound, but the queue is so long even the recovered
                # time can't beat it. Honest: acknowledge the bottleneck AND
                # that the queue defeats the move for now.
                detail += (
                    f" One caveat: although your sessions are running out of "
                    f"memory and losing time moving data to and from disk, "
                    f"this partition's queue is currently so long (typically "
                    f"~{wait_str}) that even that recovered time wouldn't beat "
                    f"the wait. For quick turnaround the workstation stays "
                    f"pragmatic right now — but a queue this long, on top of "
                    f"your memory pressure, is worth raising with your research "
                    f"computing team."
                )
            else:
                detail += (
                    f" One caveat: this partition's queue is currently very "
                    f"long (typically ~{wait_str}). Your sessions aren't "
                    f"memory-starved enough for the cluster to clearly beat "
                    f"that wait, so the workstation stays the pragmatic choice "
                    f"for quick turnaround right now — but a queue this long is "
                    f"worth raising with your research computing team."
                )
        elif zone == "hedge" and queue_mod.get("confidence") == "high":
            detail += (
                f" Even though this partition's queue is long (~{wait_str}), "
                f"your sessions are running out of memory and spending much of "
                f"their time moving data to and from disk instead of computing. "
                f"The cluster's headroom recovers that lost time, so you'd "
                f"likely finish sooner there despite the wait."
            )
        elif zone == "caveat":
            detail += (
                f" Note: this partition's queue typically runs ~{wait_str}, so "
                f"factor that into when you'll get results."
            )
        else:  # clean / note
            detail += f" The queue here is short (typically ~{wait_str})."

    sbatch_snippet = (
        f"#SBATCH --mem={sbatch_mem_gb}G\n"
        f"#SBATCH --time={time_str}\n"
        f"#SBATCH --partition={partition}"
    ) if partition else (
        f"#SBATCH --mem={sbatch_mem_gb}G\n"
        f"#SBATCH --time={time_str}"
    )
    context = {
        "verdict": "promote",
        "peak_gb": peak_gb,
        "host_gb": host_gb,
        "span_hours": span_hours,
        "session_count": session_count,
        "target_cluster": target["cluster"],
        "target_memory_gb": target["memory_gb"],
        "target_partition": partition,
        "headroom_ratio": round(headroom, 2),
        "sbatch_snippet": sbatch_snippet,
        "reason": reason,
        "queue": queue_mod,  # structured queue-modulation (or None)
    }
    return ("Cluster Promotion Recommended", detail, context)


def _verdict_workload_fits_tool_message(
    peak_gb: float, host_gb: float, span_hours: float,
    cluster_capacities: list[dict[str, Any]], session_count: int,
) -> tuple[str, str, dict[str, Any]]:
    """Verdict B: cluster lacks meaningful headroom; workstation is right tool."""
    largest_gb = cluster_capacities[-1]["memory_gb"] if cluster_capacities else 0
    detail = (
        f"Across {session_count} recent sessions, your workload's memory "
        f"footprint ({peak_gb:.0f} GB peak) is well-matched to your "
        f"workstation's capacity ({host_gb:.0f} GB)."
    )
    if largest_gb > 0:
        detail += (
            f" The cluster's largest tier ({largest_gb:.0f} GB) offers only "
            f"{largest_gb/peak_gb:.1f}x headroom, which doesn't justify migration "
            f"overhead."
        )
    detail += (
        " The workstation is the right tool here. Consider best-neighbor "
        "practices: nice levels, cgroup memory limits, and off-hours "
        "scheduling if others share the host."
    )
    context = {
        "verdict": "workload_fits_tool",
        "peak_gb": peak_gb,
        "host_gb": host_gb,
        "span_hours": span_hours,
        "session_count": session_count,
        "largest_cluster_gb": largest_gb,
    }
    return ("Workstation Is The Right Tool", detail, context)


def _verdict_exhausted_message(
    peak_gb: float, host_gb: float, span_hours: float, session_count: int,
) -> tuple[str, str, dict[str, Any]]:
    """Verdict C: peak exceeds even largest cluster; suggest external resources."""
    detail = (
        f"Your workload ({peak_gb:.0f} GB peak across {session_count} sessions) "
        f"exceeds the memory capacity of every cluster node available locally. "
        f"For sustained needs at this scale, consider national-scale resources "
        f"(ACCESS allocations, Bridges-2) or memory-optimized cloud instances."
    )
    context = {
        "verdict": "exhausted_everywhere",
        "peak_gb": peak_gb,
        "host_gb": host_gb,
        "span_hours": span_hours,
        "session_count": session_count,
    }
    return ("Workload Exceeds Local Capacity", detail, context)


def _build_cluster_promotion_verdict(
    fingerprints: list[SessionFingerprint],
    cluster_capacities: list[dict[str, Any]],
    db_path: str | None = None,
) -> Issue | None:
    """
    Build a cluster-promotion verdict if the user shows a pattern of
    sessions with co-occurring memory pressure AND long duration.

    Returns None when the verdict doesn't fire. Otherwise returns an
    Issue with kind="verdict" carrying structured context for Console
    and CLI to render.
    """
    if not fingerprints:
        return None

    # Find sessions where BOTH dimensions are below the verdict thresholds.
    qualifying: list[tuple[SessionFingerprint, float, float, float]] = []
    for fp in fingerprints:
        mp = fp.dimensions.get("memory_pressure")
        df = fp.dimensions.get("duration_fit")
        if mp is None or df is None:
            continue
        if not mp.applicable or not df.applicable:
            continue
        if mp.score > VERDICT_MEMORY_PRESSURE_MAX:
            continue
        if df.score > VERDICT_DURATION_FIT_MAX:
            continue
        peak_b = (mp.raw or {}).get("peak_bytes", 0)
        host_b = (mp.raw or {}).get("host_total_bytes", 0)
        span_h = (df.raw or {}).get("span_hours", 0.0)
        if peak_b <= 0 or host_b <= 0:
            continue
        peak_gb = peak_b / 1024 / 1024 / 1024
        host_gb = host_b / 1024 / 1024 / 1024
        qualifying.append((fp, peak_gb, host_gb, span_h))

    # Acute path: >= VERDICT_MIN_SESSIONS sessions each pressured AND long.
    # If that doesn't fire, fall back to the CHRONIC path: many pressured
    # sessions regardless of duration. A user whose workflow repeatedly sits
    # near the RAM ceiling has outgrown the workstation even when no single
    # session is long (each is "fine" alone; the pattern is not).
    reason = "acute"
    if len(qualifying) < VERDICT_MIN_SESSIONS:
        chronic: list[tuple[SessionFingerprint, float, float, float]] = []
        for fp in fingerprints:
            mp = fp.dimensions.get("memory_pressure")
            df = fp.dimensions.get("duration_fit")
            if mp is None or not mp.applicable:
                continue
            if mp.score > VERDICT_MEMORY_PRESSURE_MAX:
                continue  # not pressured — duration is NOT required here
            peak_b = (mp.raw or {}).get("peak_bytes", 0)
            host_b = (mp.raw or {}).get("host_total_bytes", 0)
            span_h = (df.raw or {}).get("span_hours", 0.0) if df is not None else 0.0
            if peak_b <= 0 or host_b <= 0:
                continue
            chronic.append((fp, peak_b / 1024**3, host_b / 1024**3, span_h))
        if len(chronic) < VERDICT_CHRONIC_MIN_SESSIONS:
            # No memory story: maybe a compute one.
            return _build_compute_verdict(fingerprints, cluster_capacities, db_path)
        qualifying = chronic
        reason = "chronic"

    # Take the peak case as the headline (max peak_gb across qualifying)
    headline = max(qualifying, key=lambda q: q[1])
    _, peak_gb, host_gb, span_hours = headline
    session_count = len(qualifying)

    kind, target = _select_verdict_kind(peak_gb, host_gb, cluster_capacities)

    # Queue-aware modulation: how long is the target partition's queue, and is
    # the workstation actually memory-bound (worth the wait)? Computed only
    # when we have a DB to read; degrades to plain promote otherwise (e.g.
    # workstation-only institutions with no cluster job history).
    queue_mod = None
    if db_path is not None and kind == "promote" and target is not None:
        headline_fp = headline[0]
        _hostname = getattr(headline_fp, "hostname", None)
        _username = getattr(headline_fp, "username", None)
        _tpart = _tier_partition(target)
        _wait_s = _partition_wait(_load_partition_wait(db_path),
                                  target.get("cluster"), _tpart)
        _thrash = _assess_thrashing(db_path, _hostname) if _hostname else None
        _comp_h = _user_compute_hours(db_path, _username) if _username else None
        queue_mod = _time_to_results(_wait_s, _thrash, _comp_h)

    if kind == "promote":
        title, detail, context = _verdict_promote_message(
            peak_gb, host_gb, span_hours, target, session_count, reason,
            queue_mod,
        )
        severity = "high"
    elif kind == "exhausted_everywhere":
        title, detail, context = _verdict_exhausted_message(
            peak_gb, host_gb, span_hours, session_count
        )
        severity = "medium"
    else:
        title, detail, context = _verdict_workload_fits_tool_message(
            peak_gb, host_gb, span_hours, cluster_capacities, session_count
        )
        severity = "medium"

    return Issue(
        dimension=title,
        dimension_key="cluster_promotion",
        affected_jobs=session_count,
        total_applicable=len(fingerprints),
        avg_score=0.0,  # not a per-dim score
        severity=severity,
        trajectory="stable",
        rationale=detail,
        kind="verdict",
        context=context,
    )

def _runs_of(fp: SessionFingerprint) -> list[tuple]:
    """A session's long CPU-heavy runs as (hours, cores): the stretches
    inside it the loader found (1.13.3), else the session itself."""
    if fp.long_runs is not None:
        return [(run[0], run[1]) for run in fp.long_runs]
    return [(fp.span_hours, fp.busy_cores)]


def _compute_sessions(fingerprints: list[SessionFingerprint]) -> list[SessionFingerprint]:
    """Sessions with a stretch of VERDICT_COMPUTE_MIN_SPAN_HOURS or more that
    kept at least VERDICT_COMPUTE_HOST_SHARE of the host's cores (and
    VERDICT_COMPUTE_MIN_CORES) busy on average. Where the loader found the
    stretches inside a session (long_runs), those; else the whole session."""
    out = []
    for fp in fingerprints:
        if fp.long_runs is not None:
            if fp.long_runs and fp.host_cores:
                out.append(fp)
            continue
        if fp.busy_cores is None or not fp.host_cores or not fp.span_hours:
            continue
        if fp.span_hours < VERDICT_COMPUTE_MIN_SPAN_HOURS:
            continue
        if fp.busy_cores < max(VERDICT_COMPUTE_MIN_CORES,
                               VERDICT_COMPUTE_HOST_SHARE * fp.host_cores):
            continue
        out.append(fp)
    return out


def _build_compute_verdict(
    fingerprints: list[SessionFingerprint],
    cluster_capacities: list[dict[str, Any]],
    db_path: str | None = None,
) -> Issue | None:
    """Long, CPU-heavy workstation sessions without memory pressure: the
    memory verdict never saw them. Fires when such sessions add up to
    VERDICT_COMPUTE_MIN_TOTAL_HOURS in the window and there is a cluster to
    move to (a workstation-only site gets nothing: there is nowhere better)."""
    heavy = _compute_sessions(fingerprints)
    stretches = [(fp, h, c) for fp in heavy for h, c in _runs_of(fp)]
    hours = sum(h for _fp, h, _c in stretches)
    if not heavy or hours < VERDICT_COMPUTE_MIN_TOTAL_HOURS or not cluster_capacities:
        return None

    headline, _h, busy = max(stretches, key=lambda r: r[2])
    host_cores = headline.host_cores
    # The workstation's own memory, when its readings have it: the card says
    # "of N GB host" only then (it said "0 GB host" before 1.84.2).
    mp_head = headline.dimensions.get("memory_pressure")
    host_b = ((mp_head.raw or {}).get("host_total_bytes") or 0) if mp_head is not None else 0
    longest = max(h for _fp, h, _c in stretches)
    # The programs' own memory (1.13.2); without it, memory.peak, which
    # counts the file cache too, as an upper bound: --mem is then generous,
    # never short.
    peaks = []
    for fp in heavy:
        raw = (fp.dimensions.get("memory_pressure").raw or {}) \
            if fp.dimensions.get("memory_pressure") is not None else {}
        peaks.append(raw.get("peak_bytes") or raw.get("cache_included_peak_bytes") or 0)
    peak_gb = max(peaks, default=0) / 1024 ** 3

    # Where to: the smallest node with room for twice the memory peak.
    kind, target = _select_verdict_kind(max(peak_gb, 0.5), 0.0, cluster_capacities)
    if kind != "promote" or target is None:
        return None
    partition = _tier_partition(target)

    cores = max(1, math.ceil(busy))
    mem_gb = max(1, math.ceil(peak_gb * 2))
    time_h = min(longest * 1.5, 7 * 24)
    days, hh = int(time_h // 24), int(time_h % 24) + (1 if time_h % 1 else 0)
    if hh == 24:
        days, hh = days + 1, 0
    time_str = f"{days}-{hh:02d}:00:00" if days else f"{hh:02d}:00:00"
    snippet = "\n".join(
        # One program using several cores, as it did on the workstation:
        # cores per task, not tasks.
        [f"#SBATCH --cpus-per-task={cores}", f"#SBATCH --mem={mem_gb}G", f"#SBATCH --time={time_str}"]
        + ([f"#SBATCH --partition={partition}"] if partition else []))

    n = len(heavy)
    k = len(stretches)
    runs = ("one session" if n == 1 else f"{n} sessions") if k == n else \
        f"{k} runs in {'one session' if n == 1 else f'{n} sessions'}"
    detail = (
        f"In your recent sessions, long computation ran for {hours:.0f} hours "
        f"({runs}, the longest {longest:.0f} h), at its heaviest keeping about "
        f"{busy:.0f} of {headline.hostname}'s {host_cores} cores busy. Work like "
        f"this is what {target['cluster']} is for: a batch job keeps running "
        f"through disconnects, reboots and other people's work, and the "
        f"workstation stays usable for whoever sits at it."
    )
    wait_s = _partition_wait(_load_partition_wait(db_path), target.get("cluster"), partition) \
        if db_path is not None else None
    if wait_s is not None:
        detail += f" Jobs there typically wait ~{_format_wait(wait_s / 3600)} to start."

    context = {
        "verdict": "promote",
        "reason": "compute",
        "busy_cores": round(busy, 1),
        "host_cores": host_cores,
        "compute_hours": round(hours, 1),
        "peak_gb": peak_gb,
        "host_gb": round(host_b / 1024 ** 3, 1) if host_b > 0 else None,
        "span_hours": longest,
        "session_count": n,
        "target_cluster": target["cluster"],
        "target_memory_gb": target["memory_gb"],
        "target_partition": partition,
        "headroom_ratio": None,
        "sbatch_snippet": snippet,
        "queue": None,
    }
    return Issue(
        dimension="Cluster Recommended For Long Runs",
        dimension_key="cluster_promotion",
        affected_jobs=n,
        total_applicable=len(fingerprints),
        avg_score=0.0,
        severity="medium",
        trajectory="stable",
        rationale=detail,
        kind="verdict",
        context=context,
    )


def user_insights(
    db_path: str,
    username: str,
    days: int = 90,
    config: dict[str, Any] | None = None,
    session_days: int = 7,
    cluster_capacities: list[dict[str, Any]] | None = None,
) -> UserInsights:
    """
    Compute systemic insights for a user across recent jobs AND workstation
    sessions.

    Returns UserInsights with issues ordered: cluster-promotion verdict
    first (when it fires), then per-dimension job issues sorted by severity.

    Workstation sessions are loaded unconditionally. A user with cluster
    jobs but no workstation sessions simply gets no verdict; a user with
    sessions but no cluster jobs still gets their verdict (the early
    return only short-circuits when BOTH are empty).

    cluster_capacities, if provided, overrides the live node_state lookup
    (used by tests and by callers who cache capacities, e.g. the Console).
    """
    thresholds = _load_thresholds(config)
    rows = _load_user_jobs(db_path, username, days=days)
    # Every finished job is counted; only the ones NØMAÐ measured are scored.
    # A job without measurements would be judged on its walltime alone and
    # pull the score toward whatever that says.
    person, fingerprints = score_person(username, rows, days=days)

    # Workstation sessions — loaded regardless of whether the user has jobs.
    session_rows = _load_user_sessions(db_path, username, days=session_days)
    session_fingerprints = _score_sessions(session_rows)

    total_jobs = _count_user_jobs(db_path, username, days=days)
    insights = UserInsights(
        username=username,
        job_count=len(fingerprints),
        total_job_count=total_jobs,
        finished_job_count=len(rows),
        window_days=days,
        session_count=len(session_fingerprints),
        session_window_days=session_days,
    )

    # Build the cross-cutting cluster-promotion verdict from sessions.
    if cluster_capacities is None:
        cluster_capacities = _load_cluster_capacities(db_path)
    verdict = _build_cluster_promotion_verdict(
        session_fingerprints, cluster_capacities, db_path=db_path
    )

    # Short-circuit only when there's nothing at all to report.
    if not fingerprints and verdict is None:
        return insights

    issues: list[Issue] = []

    if fingerprints:
        insights.overall_score = person.overall
        insights.weights = dimension_weights()
        insights.overall_change = person.change
        insights.dimensions = person.dimensions
        insights.overall_trajectory = trend(person.change)

        # Group job fingerprints by (cluster, partition) so each dimension
        # issue is scoped to where it actually occurs. Blending clusters
        # would hide which one is the problem (e.g. a user wasteful on
        # hpc1/compute but fine on hpc2/gpu would show one muddied issue).
        def _group_key(fp: JobFingerprint) -> tuple[str, str]:
            return (fp.cluster or "", fp.partition or "")
        for (grp_cluster, grp_partition), group_iter in groupby(
            sorted(fingerprints, key=_group_key), key=_group_key
        ):
            group = list(group_iter)
            states = [_state_of(fp) for fp in group]
            completed = sum(1 for s in states if s == "COMPLETED")
            for dim_key in KEY_TO_DISPLAY:
                # Workstation dimensions live in session fingerprints, not
                # job fingerprints — skip them; signal surfaces via verdict.
                if dim_key in ("memory_pressure", "duration_fit"):
                    continue
                # Sizing advice only from jobs whose use says what they need
                # (1.45.0): a failed job's cores, memory and time say nothing of it.
                ends = SIZED_FROM.get(dim_key)
                source = group if ends is None else [fp for fp, s in zip(group, states) if s in ends]
                issue = _aggregate_dimension(
                    dim_key, source,
                    threshold=thresholds[dim_key],
                )
                if issue is not None:
                    issue.cluster = grp_cluster or None
                    issue.partition = grp_partition or None
                    issue.completed_jobs = completed
                    issue.failed_jobs = len(group) - len(source) if ends is not None else \
                        sum(1 for s in states if s != "COMPLETED")
                    issues.append(issue)
            failed = _failed_issue(group, states, grp_cluster, grp_partition)
            if failed is not None:
                issues.append(failed)

        severity_rank = {"critical": 0, "high": 1, "medium": 2}
        # Location first (cluster, partition), then severity within — reads
        # as "what's wrong on hpc1/compute, then hpc2/gpu".
        # Within a place, a "these jobs failed" card leads (1.45.0): fixing
        # that comes before any advice about size. Then (1.47.0) the
        # dimensions that count fully in the overall (cores, memory, GPUs),
        # before those that count less (I/O, the time limit).
        issues.sort(key=lambda i: (
            i.cluster or "", i.partition or "",
            i.dimension_key != "failed",
            i.weight < 1.0,
            severity_rank[i.severity], i.avg_score,
        ))

    # Option 1: verdict always leads when present.
    if verdict is not None:
        insights.issues = [verdict] + issues
    else:
        insights.issues = issues

    return insights


# ── Jobs that failed (1.45.0) ────────────────────────────────────────

# Which ended jobs each sizing dimension's advice may come from. A job that
# failed (or was killed for memory, or stopped at its time limit) didn't do
# its real work, so how little it used says nothing of what the work needs;
# except that running out of memory says the memory was short, and stopping
# at the limit says the time was. Dimensions not here (I/O) use every job.
SIZED_FROM = {
    "cpu": ("COMPLETED",),
    "gpu": ("COMPLETED",),
    "memory": ("COMPLETED", "OUT_OF_MEMORY"),
    "time": ("COMPLETED", "TIMEOUT"),
}
FAILED_MIN_JOBS = 2          # a "these jobs failed" card from this many failed jobs ...
FAILED_MIN_SHARE = 0.5       # ... when they are at least this share of the place's measured jobs
FAILED_RATIONALE = ("These jobs failed before they finished, so how much they used says little "
                    "about what they need: no advice to ask for less is drawn from them. What made "
                    "them fail comes first; each job's page shows how it ended and its last lines "
                    "of output.")


def _state_of(fp) -> str:
    """How a scored job ended (population._add keeps it); COMPLETED when not known."""
    return getattr(fp, "_state", "") or "COMPLETED"


def _failed_issue(group, states, cluster, partition) -> Issue | None:
    """A card for a place where most of the measured jobs failed."""
    failed = sum(1 for s in states if s == "FAILED")
    if failed < FAILED_MIN_JOBS or failed < FAILED_MIN_SHARE * len(group):
        return None
    share = failed / len(group)
    return Issue(
        dimension="Jobs that failed", dimension_key="failed", affected_jobs=failed,
        total_applicable=len(group), avg_score=round(100 * (1 - share), 1),
        severity="high" if share >= 0.75 else "medium", trajectory="stable",
        rationale=FAILED_RATIONALE, cluster=cluster or None, partition=partition or None,
        completed_jobs=sum(1 for s in states if s == "COMPLETED"), failed_jobs=failed,
        jobs=_newest([_job_entry(fp) for fp, s in zip(group, states) if s == "FAILED"]))


# ── Formatting ───────────────────────────────────────────────────────

# Per-dimension educational framing — one line each, shown in default output
DIMENSION_FRAMING = {
    "cpu": ("You allocated cores but didn't use them; jobs that could "
            "have used them waited."),
    "memory": ("Memory you don't use is unavailable to other jobs on the node."),
    "time": ("Your jobs finished well before the time limit they asked for. A "
             "limit closer to how long they run lets Slurm start them sooner, in "
             "gaps between other jobs; it doesn't change how fast they run."),
    "io": ("Heavy NFS use slows your job and saturates shared storage "
           "for other users."),
    "gpu": ("GPUs are scarce; reserving them without using them blocks "
            "other GPU-needy jobs."),
    "memory_pressure": ("Your interactive sessions are pushing your "
            "workstation's RAM close to capacity, which can slow other "
            "users on the same host and risk OOM kills."),
    "duration_fit": ("Long-running interactive sessions on shared "
            "workstations hold resources for others and lack the "
            "scheduling fairness of cluster jobs."),
}

# When the jobs asked for too LITTLE -- they ran out of walltime or memory,
# or came close -- the suggestion raises the request, and the framing above
# (written for asking too much) would contradict it. Chosen by the direction
# of the aggregated suggestion.
DIMENSION_FRAMING_UNDER = {
    "time": ("Your jobs reached their time limit or came close to it; a job "
             "stopped at its limit loses the work since its last checkpoint."),
    "memory": ("Your jobs ran out of memory, or used as much as they asked "
               "for or more; a job killed for memory loses its work."),
}

# Actionable remedies for dimensions that have no single SLURM directive to
# suggest (cpu/time/memory/gpu already emit concrete #SBATCH changes). Kept
# portable across deployments — describes the pattern, not a site path.
DIMENSION_REMEDY = {
    "io": ("Stage inputs to node-local scratch at the start of the job and "
           "write results there, copying back at the end — this keeps heavy "
           "I/O off the shared filesystem and usually runs faster too."),
}


def _format_usage_line(stats: UsageStats, directive: str) -> str:
    """Render usage distribution as a human-readable line."""
    if directive == "mem":
        return (f"use {format_memory(stats.median)} median "
                f"(range {format_memory(stats.min)} – "
                f"{format_memory(stats.max)})")
    if directive == "time":
        return (f"run for {format_duration_human(stats.median)} median "
                f"(range {format_duration_human(stats.min)} – "
                f"{format_duration_human(stats.max)})")
    return (f"use {stats.median:.1f} median "
            f"(range {stats.min:.1f}–{stats.max:.1f} {stats.unit})")


_DIMENSION_SHORT = {"cpu": "CPU", "memory": "memory", "time": "time", "io": "I/O", "gpu": "GPU"}


def _trend_words(insights: UserInsights) -> str:
    change = insights.overall_change
    return {
        "improving": f"improving, {change:+.0f} since your first week" if change is not None else "improving",
        "declining": f"declining, {change:+.0f} since your first week" if change is not None else "declining",
        "steady": "steady",
    }.get(insights.overall_trajectory, "not enough weeks to compare yet")


def weights_words(weights: dict[str, float]) -> str:
    """'CPU 1, memory 1, GPU 1, I/O 0.5, time limit 0.25'."""
    names = {"cpu": "CPU", "memory": "memory", "gpu": "GPU", "io": "I/O", "time": "time limit"}
    return ", ".join(f"{names.get(k, k)} {v:g}" for k, v in weights.items())


def _job_ids(issue: Issue, shown: int = 5) -> str:
    """'Jobs: 4521, 4519, 4502 and 3 more (newest first; nomad edu explain JOB)'."""
    ids = [str(j["job_id"]) for j in issue.jobs[:shown]]
    more = max(len(issue.jobs), issue.affected_jobs) - len(ids)
    return ("Jobs: " + ", ".join(ids) + (f" and {more} more" if more > 0 else "")
            + " (newest first; nomad edu explain JOB for one)")


def format_user_insights(insights: UserInsights, detailed: bool = False) -> str:
    """Render UserInsights as text suitable for terminal output."""
    lines: list[str] = []

    if insights.job_count == 0 and not insights.issues:
        if insights.total_job_count:
            return (f"{insights.username}: {insights.total_job_count} jobs in the last "
                    f"{insights.window_days} days, none of them measured by NØMAÐ,\n"
                    f"so there is nothing to score yet. If that is unexpected, check "
                    f"that the cluster's job_metrics collector is running.")
        return (f"No recent jobs found for {insights.username} "
                f"in the last {insights.window_days} days.\n"
                f"If you've run jobs recently, ensure the cluster's "
                f"job_metrics collector is current (>= v1.5.6).")

    lines.append(f"  Your NØMAÐ Profile — {insights.username}")
    lines.append(f"  {'─' * 56}")
    jobs = insights.total_job_count or insights.job_count
    if jobs:
        lines.append(f"  {jobs} jobs in the last {insights.window_days} days, "
                     f"{insights.job_count} measured and scored")
        if insights.overall_score is not None:
            lines.append(f"  Overall score: {insights.overall_score:.0f} / 100  "
                         f"({_trend_words(insights)})")
        if detailed and insights.dimensions:
            dims = ", ".join(f"{_DIMENSION_SHORT.get(d, d)} {s:.0f}"
                             for d, s in insights.dimensions.items())
            lines.append(f"  By dimension (average over measured jobs): {dims}")
            if insights.weights:
                lines.append(f"  The overall counts each by its weight: {weights_words(insights.weights)}")
    else:
        lines.append("  Based on your recent workstation sessions")
    lines.append("")

    if not insights.issues:
        lines.append("  No systemic issues detected.")
        lines.append("  Either you're doing great, or your jobs vary too much")
        lines.append("  to flag any single dimension.")
        return "\n".join(lines)

    lines.append("  Top issues across your measured jobs:")
    lines.append(f"  {'─' * 56}")

    for issue in insights.issues:
        # Verdicts (cluster-promotion) carry full guidance in the rationale —
        # including the queue-aware caveat. Render directly, not through the
        # per-dimension job template.
        if issue.kind == "verdict":
            import textwrap
            lines.append("")
            lines.append(f"  [RECOMMENDATION] {issue.dimension}")
            if issue.rationale:
                for para in textwrap.wrap(issue.rationale, width=72):
                    lines.append(f"    {para}")
            ctx = issue.context or {}
            snippet = ctx.get("sbatch_snippet")
            if snippet:
                lines.append("")
                lines.append("    Suggested batch script header:")
                for sl in snippet.split("\n"):
                    lines.append(f"      {sl}")
            continue
        traj_arrow = {
            "improving": "↑ improving",
            "stable":    "→ not improving",
            "worsening": "↓ getting worse",
        }.get(issue.trajectory, issue.trajectory)
        sev_marker = {
            "critical": "[CRITICAL]",
            "high":     "[HIGH]    ",
            "medium":   "[MEDIUM]  ",
        }.get(issue.severity, "[?]       ")

        scope = ""
        if issue.cluster and issue.partition:
            scope = f" ({issue.cluster}/{issue.partition})"
        lines.append("")
        if issue.dimension_key == "failed":
            import textwrap
            lines.append(f"  {sev_marker} {issue.dimension}{scope}")
            lines.append(f"    {issue.failed_jobs} of {issue.total_applicable} measured jobs failed"
                         + (f" ({issue.completed_jobs} completed)" if issue.completed_jobs else ""))
            if issue.jobs:
                lines.append(f"    {_job_ids(issue)}")
            lines.append("")
            lines.extend(f"    {line}" for line in textwrap.wrap(issue.rationale, width=72))
            continue
        lines.append(f"  {sev_marker} {issue.dimension}{scope} — {traj_arrow}")
        lines.append(
            f"    {issue.affected_jobs}/{issue.total_applicable} jobs "
            f"scored below threshold (avg score: {issue.avg_score:.1f})"
        )
        if issue.dimension_key in SIZED_FROM and issue.failed_jobs:
            lines.append(f"    (from the jobs that completed; {issue.failed_jobs} that didn't aren't counted)")
        if issue.jobs:
            lines.append(f"    {_job_ids(issue)}")

        # Show usage context if we have it
        if issue.usage_stats and issue.current_display:
            lines.append("")
            lines.append(f"    Your jobs:    "
                         f"request {issue.current_display} (typical)")
            lines.append(f"                  "
                         f"{_format_usage_line(issue.usage_stats, issue.directive)}")
            if issue.current_value_typical > 0 and issue.usage_stats.median > 0:
                util = (issue.usage_stats.median /
                        issue.current_value_typical * 100)
                lines.append(f"                  that's {util:.1f}% utilization")

        # Educational framing -- the issue's own, which follows the direction
        # of the suggestion (asked too much vs ran out)
        framing = issue.rationale or DIMENSION_FRAMING.get(issue.dimension_key)
        if framing:
            import textwrap
            lines.append("")
            lines.extend(f"    {line}" for line in textwrap.wrap(framing, width=72))

        # Recommendation
        if issue.suggested_display:
            lines.append("")
            first, *more = sbatch_lines(issue.directive, issue.suggested_display)
            lines.append(f"    Try:          {first}")
            lines.extend(f"                  {line}" for line in more)
            if issue.directive_label:
                lines.append(f"                  change {issue.directive_label}")
            if issue.suggestion_rationale:
                lines.append(f"                  ({issue.suggestion_rationale})")

    if not detailed:
        lines.append("")
        lines.append(
            "  Run with --detailed for your score in each dimension."
        )
        lines.append(
            "  Run `nomad edu explain <job_id>` for a single-job analysis."
        )

    return "\n".join(lines)
