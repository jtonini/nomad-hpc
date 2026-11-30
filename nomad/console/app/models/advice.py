# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Which advice the Console showed each person about their own jobs, and when.

Whether advice helps can only be told from what happened after someone saw
it: did their next jobs on that partition ask for closer to what they used?
Slurm keeps the jobs for years; a page view not written down when it
happens is gone. So the Console notes, once a day per person and page, the
advice it showed them about their own work (My Activity, Recommendations,
Job Explanation) -- not what staff opened about someone else.

Kept beside the activity log, in the Console's own database on the host it
runs on; nothing leaves it. Staff see counts only (``summary``).
"""
from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

import aiosqlite

from nomad.console.app.models.activity import DB_PATH

log = logging.getLogger(__name__)

PAGES = ("my_activity", "recommendations", "explain")

SCHEMA = """
CREATE TABLE IF NOT EXISTS pages_viewed (
    day TEXT NOT NULL,              -- the host's local date
    username TEXT NOT NULL,
    page TEXT NOT NULL,
    first_at TEXT NOT NULL,
    last_at TEXT NOT NULL,
    times INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (day, username, page)
);
CREATE TABLE IF NOT EXISTS advice_shown (
    day TEXT NOT NULL,
    username TEXT NOT NULL,
    page TEXT NOT NULL,
    site TEXT NOT NULL DEFAULT '',
    partition TEXT NOT NULL DEFAULT '',
    dimension TEXT NOT NULL,        -- cpu, memory, time, gpu, io; verdict:<kind>
    directive TEXT NOT NULL DEFAULT '',   -- mem, time, cpus-per-task, ntasks, cores, gres
    current_value REAL,             -- in nomad's units: MB, seconds, cores, GPUs
    suggested_value REAL,
    job_id TEXT NOT NULL DEFAULT '',      -- Job Explanation: the job explained
    first_at TEXT NOT NULL,
    last_at TEXT NOT NULL,
    times INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY (day, username, page, site, partition, dimension, directive, job_id)
);
"""

_ready = False


async def _db():
    global _ready
    if not _ready:
        DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = await aiosqlite.connect(DB_PATH)
    if not _ready:
        await db.executescript(SCHEMA)
        await db.commit()
        _ready = True
    return db


def from_insights(issues) -> list[dict]:
    """The advice in nomad's user_insights issues (dicts, as the routes
    return them): one entry per issue."""
    out = []
    for i in issues or []:
        kind = i.get("kind") or "dimension"
        if kind == "verdict":
            ctx = i.get("context") or {}
            out.append({"site": ctx.get("target_cluster") or "",
                        "partition": ctx.get("target_partition") or "",
                        "dimension": f"verdict:{ctx.get('verdict') or 'verdict'}",
                        "directive": ctx.get("reason") or ""})
            continue
        out.append({"site": i.get("cluster") or "", "partition": i.get("partition") or "",
                    "dimension": i.get("dimension_key") or i.get("dimension") or "",
                    "directive": i.get("directive") or "",
                    "current": i.get("current_value_typical"),
                    "suggested": i.get("suggested_value") if i.get("suggested_display") else None})
    return out


def from_explain(data: dict, site: str | None = None) -> list[dict]:
    """The advice in one job's explanation (nomad's explain JSON): each
    dimension that came with a suggestion. ``site``: the job's site, which
    the JSON doesn't carry."""
    out = []
    for name, dim in ((data or {}).get("dimensions") or {}).items():
        s = (dim or {}).get("suggestion")
        if not s:
            continue
        out.append({"site": site or data.get("cluster") or data.get("site") or "",
                    "partition": data.get("partition") or "",
                    "dimension": name, "directive": s.get("directive") or "",
                    "current": s.get("current_value"), "suggested": s.get("suggested_value"),
                    "job_id": str(data.get("job_id") or "")})
    return out


async def record(username: str, page: str, advice: list[dict], now: datetime | None = None):
    """Note that ``username`` saw ``page`` and the advice on it. Never
    raises: a page must not fail because its note couldn't be written."""
    if not username or page not in PAGES:
        return
    from nomad.console.app.services.viewing import viewing_as
    if viewing_as.get():
        return          # an administrator viewing as them: they saw nothing (fix 57)
    now = now or datetime.now()
    day, at = now.date().isoformat(), now.isoformat(timespec="seconds")
    try:
        db = await _db()
        try:
            await db.execute(
                "INSERT INTO pages_viewed (day, username, page, first_at, last_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(day, username, page) DO UPDATE SET "
                "last_at = excluded.last_at, times = times + 1",
                (day, username, page, at, at))
            for a in advice:
                await db.execute(
                    "INSERT INTO advice_shown (day, username, page, site, partition, dimension, "
                    "directive, current_value, suggested_value, job_id, first_at, last_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(day, username, page, site, partition, dimension, directive, job_id) "
                    "DO UPDATE SET last_at = excluded.last_at, times = times + 1, "
                    "current_value = excluded.current_value, "
                    "suggested_value = excluded.suggested_value",
                    (day, username, page, a.get("site") or "", a.get("partition") or "",
                     a.get("dimension") or "", a.get("directive") or "", a.get("current"),
                     a.get("suggested"), a.get("job_id") or "", at, at))
            await db.commit()
        finally:
            await db.close()
    except Exception as exc:
        log.warning("advice shown to a person was not recorded: %s", exc)


async def summary(days: int = 90, today: date | None = None) -> dict:
    """Counts by week: people who opened each page, people shown advice,
    advice shown by dimension. No names."""
    today = today or date.today()
    since = (today - timedelta(days=days)).isoformat()
    db = await _db()
    try:
        week = "date(day, 'weekday 1', '-7 days')"          # the Monday on or before
        views = await (await db.execute(
            f"SELECT {week} AS week, page, COUNT(DISTINCT username) FROM pages_viewed "
            "WHERE day >= ? GROUP BY 1, 2 ORDER BY 1", (since,))).fetchall()
        shown = await (await db.execute(
            f"SELECT {week} AS week, dimension, COUNT(DISTINCT username), COUNT(*) "
            "FROM advice_shown WHERE day >= ? GROUP BY 1, 2 ORDER BY 1", (since,))).fetchall()
        people = await (await db.execute(
            "SELECT COUNT(DISTINCT username) FROM advice_shown WHERE day >= ?",
            (since,))).fetchone()
        first = await (await db.execute("SELECT MIN(day) FROM pages_viewed")).fetchone()
    finally:
        await db.close()
    weeks: dict = {}
    for wk, page, n in views:
        weeks.setdefault(wk, {"week": wk, "viewed": {}, "advice": {}})["viewed"][page] = n
    for wk, dim, n_people, n_rows in shown:
        weeks.setdefault(wk, {"week": wk, "viewed": {}, "advice": {}})["advice"][dim] = {
            "people": n_people, "times": n_rows}
    return {"days": days, "recorded_since": first[0] if first else None,
            "people_shown_advice": people[0] if people else 0,
            "weeks": [weeks[k] for k in sorted(weeks)]}
