# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""A person's own RStudio and Jupyter use, for My Activity (Console fix 41).

Read from nomad's interactive totals (``interactive_daily`` by day and
session type, ``interactive_person_hourly`` by hour), the person's rows only:

- the last WINDOW_DAYS days: time with a session open, time computing (a
  notebook kernel or RStudio session using the processor, nomad's measure;
  the Jupyter server's own process is not counted, fix 42: it polls all
  the time, just over nomad's 2% of a core, and a collector before nomad
  1.13.2 counted it into a person's busy time), the idle share, the most
  memory held at once; the week before's idle share, for a trend;
- tips, only when they apply, in the order My Activity shows them (it shows
  at most two):
  ``overnight``  left open and idle through the night on two nights or more;
  ``long``       LONG_HOURS hours or more in a row each using at least
                 LONG_CORES of a core on average: work that belongs on the
                 cluster as a batch job;
  ``kernels``    KERNELS notebook kernels or more opened in the week and
                 idle nearly all the time, each holding its memory.

None when the person has no RStudio or Jupyter use in the last two weeks.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta

WINDOW_DAYS = 7
NIGHT = range(0, 6)          # 00:00-05:59, local time
NIGHT_HOURS = 3              # idle-open hours that make a night
LONG_HOURS = 2               # computing this many hours in a row...
LONG_CORES = 0.5             # ...at this much of a core on average
IDLE_CORES = 0.05            # a night hour below this much of a core is idle
KERNELS = 10                 # notebook kernels in the week
KERNELS_IDLE = 0.9
MIN_MEASURED = 600           # seconds of measured time before an idle share is given
KERNEL_TYPES = ("Jupyter (Python)", "Jupyter (R)")
COMPUTING_TYPES = KERNEL_TYPES + ("RStudio",)
ANY = "(any)"


def _columns(conn, table) -> set:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _idle(busy, measured):
    return None if measured < MIN_MEASURED else max(0.0, 1.0 - busy / measured)


def summary(db_path, username: str, now: datetime | None = None,
            idle_close_hours: float | None = None) -> dict | None:
    if not username:
        return None
    now = now or datetime.now()
    today = now.date()
    start = today - timedelta(days=WINDOW_DAYS - 1)
    before = start - timedelta(days=WINDOW_DAYS)
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=10)
    except sqlite3.Error:
        return None
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "interactive_daily" not in tables:
            return None
        # Site by site on a hub, so its (source_site, day) and (source_site,
        # hour) indexes keep this to the last two weeks' rows.
        by_site = "source_site" in _columns(conn, "interactive_daily")
        sites_ = ([r[0] for r in conn.execute("SELECT DISTINCT source_site FROM interactive_daily")]
                  if by_site else [None])
        hourly_site = ("interactive_person_hourly" in tables
                       and "source_site" in _columns(conn, "interactive_person_hourly"))
        daily, hourly = [], []
        none = "''"                       # no site column: one site, unnamed
        for s_ in sites_:
            where = "source_site IS ? AND " if by_site else ""
            args = [s_] if by_site else []
            daily += conn.execute(
                f"SELECT {'source_site' if by_site else none}, day, session_type, sessions, "
                "session_seconds, busy_seconds, cpu_measured_seconds, peak_mem_mb FROM interactive_daily "
                f"WHERE {where}day >= ? AND user = ?", args + [before.isoformat(), username]).fetchall()
        if "interactive_person_hourly" in tables:
            for s_ in (sites_ if hourly_site else [None]):
                where = "source_site IS ? AND " if hourly_site else ""
                args = [s_] if hourly_site else []
                hourly += conn.execute(
                    f"SELECT {'source_site' if hourly_site else none}, server_id, hour, "
                    "open_seconds, busy_seconds, measured_seconds, cpu_seconds FROM interactive_person_hourly "
                    f"WHERE {where}hour >= ? AND user = ?", args + [start.isoformat(), username]).fetchall()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    if not daily:
        return None

    week = defaultdict(float)
    prev = defaultdict(float)
    sites, kinds = set(), defaultdict(float)
    peak = 0.0
    for s, day, kind, sessions, open_s, busy, measured, peak_mb in daily:
        try:
            d = date.fromisoformat(str(day)[:10])
        except ValueError:
            continue
        bucket = week if d >= start else prev
        if kind == ANY:
            bucket["open"] += open_s or 0
            bucket["measured"] += measured or 0
            if d >= start:
                peak = max(peak, peak_mb or 0)
                if (open_s or 0) > 0 and s:
                    sites.add(s)
        if kind in COMPUTING_TYPES:
            bucket["busy"] += busy or 0
        if kind != ANY and d >= start:
            if kind == "RStudio":
                kinds["RStudio"] += open_s or 0
            elif kind == "Jupyter Server":
                kinds["Jupyter"] += open_s or 0
            elif kind in KERNEL_TYPES:
                week["kernels"] += sessions or 0
                week["kernel_busy"] += busy or 0
                week["kernel_measured"] += measured or 0
    if week["open"] <= 0:
        return None

    tips = []
    nights, by_site = _overnight(hourly)
    if nights >= 2:
        tips.append({"kind": "overnight", "nights": nights, "site": by_site})
    long_run = _longest_computing(hourly)
    if long_run and long_run["hours"] >= LONG_HOURS:
        tips.append({"kind": "long", **long_run})
    kernel_idle = _idle(week["kernel_busy"], week["kernel_measured"])
    if week["kernels"] >= KERNELS and kernel_idle is not None and kernel_idle >= KERNELS_IDLE:
        tips.append({"kind": "kernels", "count": int(week["kernels"]),
                     "idle_pct": round(100 * kernel_idle), "site": ""})

    # Kernels' and RStudio's computing, never more than the time open.
    for b in (week, prev):
        b["busy"] = min(b["busy"], b["measured"] or b["open"])
    idle = _idle(week["busy"], week["measured"])
    previous = _idle(prev["busy"], prev["measured"])
    return {
        "window_days": WINDOW_DAYS,
        "sites": sorted(sites),
        "open_hours": round(week["open"] / 3600, 1),
        "busy_hours": round(week["busy"] / 3600, 1),
        "idle_pct": None if idle is None else round(100 * idle),
        "previous_idle_pct": None if previous is None else round(100 * previous),
        "peak_gb": round(peak / 1024, 1) if peak else None,
        "by_kind": {k: round(v / 3600, 1) for k, v in sorted(kinds.items()) if v > 0},
        "tips": tips,
        "idle_close_hours": idle_close_hours,
    }


def _hour(text) -> datetime | None:
    try:
        return datetime.strptime(str(text)[:13], "%Y-%m-%dT%H")
    except ValueError:
        return None


def _overnight(hourly) -> tuple[int, str]:
    """Nights (dates) with NIGHT_HOURS or more night hours open and idle."""
    idle_hours = defaultdict(int)
    where = defaultdict(int)
    for site, _server, hour, open_s, _busy, measured, cpu in hourly:
        t = _hour(hour)
        if t is None or t.hour not in NIGHT:
            continue
        # By the processor time used, not the busy flag: a Jupyter server
        # polling counts as busy, and a night it sat open is still idle.
        if (open_s or 0) >= 1800 and (cpu or 0) <= IDLE_CORES * max(measured or 0, open_s or 0):
            idle_hours[t.date()] += 1
            where[site or ""] += 1
    nights = sum(1 for n in idle_hours.values() if n >= NIGHT_HOURS)
    return nights, (max(where, key=where.get) if where else "")


def _longest_computing(hourly) -> dict | None:
    """The longest run of consecutive hours computing hard (LONG_CORES of a
    core on average, by the processor time used), on one server."""
    best = None
    by_server = defaultdict(list)
    for site, server, hour, _open, _busy, measured, cpu in hourly:
        t = _hour(hour)
        if t is not None and (measured or 0) >= 1800 and (cpu or 0) >= LONG_CORES * measured:
            by_server[(site or "", server or "")].append(t)
    for (site, _server), hours in by_server.items():
        hours = sorted(set(hours))
        run_start, run_len = hours[0], 1
        for a, b in zip(hours, hours[1:] + [None]):
            if b is not None and b - a == timedelta(hours=1):
                run_len += 1
                continue
            if best is None or run_len > best["hours"]:
                best = {"hours": run_len, "day": run_start.date().isoformat(),
                        "start": run_start.strftime("%H:00"), "site": site}
            if b is not None:
                run_start, run_len = b, 1
    return best


def advice(summary_: dict | None, shown: int = 2) -> list[dict]:
    """The tips My Activity shows, as entries for the advice log."""
    out = []
    for tip in ((summary_ or {}).get("tips") or [])[:shown]:
        value = {"overnight": tip.get("nights"), "long": tip.get("hours"),
                 "kernels": tip.get("count")}.get(tip["kind"])
        out.append({"site": tip.get("site") or "", "dimension": f"interactive:{tip['kind']}",
                    "directive": "", "current": value})
    return out
