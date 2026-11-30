# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Interactive sessions endpoints — Jupyter/RStudio session monitoring.

Surfaces the interactive-session data collected by nomad's interactive
collector (interactive_sessions / interactive_summary tables). Mirrors the
collector's get_report() shape, reconstructed from the persisted tables so it
works from the Console's synced DB.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from nomad.console.app.services.access import require_user
from nomad.console.app.services.database import query, query_one, table_columns

router = APIRouter()

# Thresholds (match the collector defaults; could be config-driven later).
IDLE_STALE_HOURS = 24
MEMORY_HOG_MB = 4096
MAX_IDLE_SESSIONS = 5


# An mpstat reading older than this is not "now".
CPU_FRESH_HOURS = 2


async def _idle(sessions: list, now: datetime) -> bool:
    """How long each session has been idle (fix 104, nomad 1.43): when it
    last used CPU, from interactive_idle (the collector's, synced): its
    ``idle_hours``, and ``idle_at_least`` when it was already open before
    nomad began watching it and hasn't been busy since. False when the hub
    has no such table yet (a nomad older than 1.43 on the server)."""
    cols = await table_columns("interactive_idle")
    if not cols:
        return False
    by_site = "source_site" in cols
    rows = await query("SELECT " + ("source_site, " if by_site else "")
                       + "server_id, pid, start_time, busy_at, busy_known FROM interactive_idle")
    seen = {((r.get("source_site") if by_site else None), r["server_id"], r["pid"], r["start_time"]):
            (r["busy_at"], r["busy_known"]) for r in rows}
    for s in sessions:
        key = ((s.get("source_site") if by_site else None), s.get("server_id"), s.get("pid"), s.get("start_time"))
        busy_at, known = seen.get(key, (None, None))
        try:
            h = (now - datetime.fromisoformat(busy_at)).total_seconds() / 3600 if busy_at else None
        except (TypeError, ValueError):
            h = None
        s["idle_hours"] = round(max(0.0, h), 1) if h is not None else None
        s["idle_at_least"] = bool(busy_at) and known == 0
    return True


def _stale(s: dict) -> bool:
    """Open IDLE_STALE_HOURS or more and idle that long: by when it last used
    CPU where that is known, else by ps's lifetime average (is_idle)."""
    if (s.get("age_hours") or 0) < IDLE_STALE_HOURS:
        return False
    h = s.get("idle_hours")
    if h is not None and (h >= IDLE_STALE_HOURS or not s.get("idle_at_least")):
        return h >= IDLE_STALE_HOURS
    return bool(s["is_idle"])


async def _cpus(site) -> dict | None:
    """How many of the interactive server's CPUs are busy now (fix 53): its
    latest mpstat summary, the machine as a whole (sessions or not). mpstat
    counts logical CPUs (two per core with hyperthreading), so these are
    CPUs, not cores."""
    cols = await table_columns("mpstat_summary")
    if not {"timestamp", "num_cores", "avg_busy_percent"} <= cols:
        return None
    by_site = "source_site" in cols
    if by_site and not site:
        return None                     # a hub, but which site's machine is unknown
    row = await query_one(
        "SELECT timestamp, num_cores, avg_busy_percent, "
        + ("cores_idle, " if "cores_idle" in cols else "NULL AS cores_idle, ")
        + ("cores_saturated " if "cores_saturated" in cols else "NULL AS cores_saturated ")
        + "FROM mpstat_summary " + ("WHERE source_site = ? " if by_site else "")
        + "ORDER BY timestamp DESC LIMIT 1", (site,) if by_site else ())
    if not row or not row["num_cores"] or row["avg_busy_percent"] is None:
        return None
    try:
        age = (datetime.now() - datetime.fromisoformat(str(row["timestamp"]))).total_seconds() / 3600
    except (TypeError, ValueError):
        age = None
    return {
        "total": row["num_cores"],
        "in_use": round(row["num_cores"] * row["avg_busy_percent"] / 100, 1),
        "busy_percent": round(row["avg_busy_percent"], 1),
        "idle": row["cores_idle"], "saturated": row["cores_saturated"],
        "as_of": row["timestamp"], "age_hours": None if age is None else round(age, 1),
        "stale": age is None or age > CPU_FRESH_HOURS,
    }


@router.get("/")
async def get_interactive(caller: dict = Depends(require_user)):
    """Current interactive-session report: summary, by-type, per-user, alerts."""
    # Names who is doing what, with no meaningful per-person version.
    if caller.get("role") not in ("admin", "operator"):
        raise HTTPException(status_code=403,
                            detail="Available to administrators only")
    summary_row = await query_one(
        "SELECT * FROM interactive_summary ORDER BY timestamp DESC LIMIT 1"
    )
    sessions = await query(
        "SELECT * FROM interactive_sessions "
        "WHERE timestamp = (SELECT MAX(timestamp) FROM interactive_sessions) "
        "ORDER BY mem_mb DESC"
    )

    where = (sessions[0].get("source_site") if sessions else None) \
        or (summary_row.get("source_site") if summary_row else None)
    cpus = await _cpus(where)
    idle_known = await _idle(sessions, datetime.now())
    if not sessions:
        return {
            "cpus": cpus,
            "summary": {
                "total_sessions": 0, "idle_sessions": 0,
                "total_memory_gb": 0, "unique_users": 0,
            },
            "by_type": {}, "users": [], "sessions": [],
            "alerts": {"stale_sessions": [], "memory_hogs": [], "idle_session_hogs": []},
            "thresholds": {
                "idle_session_hours": IDLE_STALE_HOURS,
                "memory_hog_mb": MEMORY_HOG_MB,
                "max_idle_sessions": MAX_IDLE_SESSIONS,
            },
        }

    # By session type.
    by_type = {}
    for s in sessions:
        t = s["session_type"]
        bucket = by_type.setdefault(t, {"total": 0, "idle": 0, "memory_mb": 0})
        bucket["total"] += 1
        bucket["memory_mb"] += s["mem_mb"]
        if s["is_idle"]:
            bucket["idle"] += 1

    # Per-user aggregation.
    users = {}
    for s in sessions:
        u = users.setdefault(
            s["user"], {"user": s["user"], "sessions": 0, "memory_mb": 0, "idle": 0}
        )
        u["sessions"] += 1
        u["memory_mb"] += s["mem_mb"]
        if s["is_idle"]:
            u["idle"] += 1
    user_list = sorted(users.values(), key=lambda x: -x["memory_mb"])

    # Alerts.
    stale = sorted(
        [s for s in sessions if _stale(s)],
        key=lambda x: (-(x.get("idle_hours") or 0), -(x.get("age_hours") or 0)),
    )
    hogs = sorted(
        [s for s in sessions if s["mem_mb"] >= MEMORY_HOG_MB],
        key=lambda x: -x["mem_mb"],
    )
    idle_hogs = [u for u in user_list if u["idle"] > MAX_IDLE_SESSIONS]

    total_mem_mb = sum(s["mem_mb"] for s in sessions)
    return {
        "cpus": cpus,
        # ps's %CPU is each process's average over its whole life, not now:
        # summed, what the sessions have used on average since they opened.
        "sessions_lifetime_cpus": round(sum((s.get("cpu_percent") or 0) for s in sessions) / 100, 1),
        "summary": {
            "total_sessions": len(sessions),
            "idle_sessions": sum(1 for s in sessions if s["is_idle"]),
            "total_memory_gb": round(total_mem_mb / 1024, 1),
            "unique_users": len(users),
            "server_id": summary_row["server_id"] if summary_row else None,
            # The site the sessions came from, when the hub synced them.
            "source_site": (sessions[0].get("source_site") if sessions else None)
                           or (summary_row.get("source_site") if summary_row else None),
        },
        "by_type": by_type,
        "users": user_list,
        "sessions": sessions,
        "idle_known": idle_known,
        "alerts": {
            "stale_sessions": stale,
            "memory_hogs": hogs,
            "idle_session_hogs": idle_hogs,
        },
        "thresholds": {
            "idle_session_hours": IDLE_STALE_HOURS,
            "memory_hog_mb": MEMORY_HOG_MB,
            "max_idle_sessions": MAX_IDLE_SESSIONS,
        },
    }
