# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""What nomad knows of the backups another tool makes (1.79.0), from the
backup_results collector's tables: each system (what it copies, where),
each night (whom a run started, who has a result, what was copied, what
failed, who left no result), and a person's latest line.

A night is a run of the tool: its run log's time when it has one (the
people it started), else the results themselves grouped by the night they
finished in (a result finished before noon belongs to the night before).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta


def _has(conn, table: str) -> bool:
    try:
        return bool(conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                                 (table,)).fetchone())
    except sqlite3.Error:
        return False


def available(conn) -> bool:
    return _has(conn, "backup_results")


def _when(text) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace(" ", "T")) if text else None
    except ValueError:
        return None


def night_of(text) -> str | None:
    """The night a result finished in: before noon, the day before."""
    t = _when(text)
    return (t - timedelta(hours=12)).date().isoformat() if t else None


def systems(conn) -> dict[str, dict]:
    """name -> {name, covers, place, late_hours}: each system's latest settings."""
    out: dict[str, dict] = {}
    if _has(conn, "backup_systems"):
        for name, covers, place, late in conn.execute(
                "SELECT system, covers, place, late_hours FROM backup_systems ORDER BY seen_at, id"):
            try:
                cov = json.loads(covers) if covers else []
            except ValueError:
                cov = []
            out[name] = {"name": name, "covers": cov, "place": place, "late_hours": late or 30}
    if available(conn):
        for (name,) in conn.execute("SELECT DISTINCT system FROM backup_results"):
            out.setdefault(name, {"name": name, "covers": [], "place": None, "late_hours": 30})
    return out


def _result(row) -> dict:
    keys = ("system", "user_name", "finished_at", "previous_run", "uploaded", "bytes", "unchanged", "skipped",
            "failed", "errors", "summary", "ok", "problem")
    r = dict(zip(keys, row))
    r["summary"], r["ok"] = bool(r["summary"]), bool(r["ok"])
    return r


_COLS = ("system, user_name, finished_at, previous_run, uploaded, bytes, unchanged, skipped, failed, errors, "
         "summary, ok, problem")


def nights(conn, days: int = 14, now: datetime | None = None) -> list[dict]:
    """Each system's nights, newest first: people started (from the run log),
    results, ok, with a problem, files and bytes copied, and who left no result."""
    if not available(conn):
        return []
    now = now or datetime.now()
    since = (now - timedelta(days=days + 1)).isoformat(timespec="seconds")
    out = []
    systems_ = systems(conn)
    for name, s in sorted(systems_.items()):
        by_night: dict[str, dict] = {}
        for row in conn.execute(f"SELECT {_COLS} FROM backup_results WHERE system = ? AND finished_at >= ? "
                                "ORDER BY finished_at", (name, since)):
            r = _result(row)
            n = by_night.setdefault(night_of(r["finished_at"]), {
                "night": night_of(r["finished_at"]), "results": 0, "ok": 0, "problems": [], "files": 0, "bytes": 0,
                "failed": 0, "people": set(), "first": r["finished_at"], "last": r["finished_at"]})
            n["results"] += 1
            n["people"].add(r["user_name"])
            n["ok"] += r["ok"]
            n["files"] += r["uploaded"] or 0
            n["bytes"] += r["bytes"] or 0
            n["failed"] += r["failed"] or 0
            n["last"] = max(n["last"], r["finished_at"])
            if not r["ok"]:
                n["problems"].append({"user": r["user_name"], "problem": r["problem"], "failed": r["failed"]})
        started: dict[str, list] = {}
        if _has(conn, "backup_runs"):
            for run_at, people in conn.execute("SELECT run_at, people FROM backup_runs WHERE system = ? AND run_at >= ?",
                                               (name, since)):
                try:
                    started[night_of(run_at)] = json.loads(people or "[]")
                except ValueError:
                    started[night_of(run_at)] = []
        for night in sorted(set(by_night) | set(started), reverse=True)[:days]:
            n = by_night.get(night) or {"night": night, "results": 0, "ok": 0, "problems": [], "files": 0, "bytes": 0,
                                        "failed": 0, "people": set(), "first": None, "last": None}
            who = started.get(night)
            missing = sorted(set(who) - n["people"]) if who is not None else []
            out.append({"system": name, "covers": s["covers"], "night": night, "started": len(who) if who is not None else None,
                        "results": n["results"], "ok": n["ok"], "problems": n["problems"], "missing": missing,
                        "files": n["files"], "bytes": n["bytes"], "failed": n["failed"], "first": n["first"],
                        "last": n["last"]})
    return out


def latest(conn, users, now: datetime | None = None) -> dict[str, list]:
    """user -> each system's latest result for them, with whether it is late."""
    users = [u for u in set(users or ()) if u]
    if not users or not available(conn):
        return {}
    now = now or datetime.now()
    systems_ = systems(conn)
    out: dict[str, list] = {}
    marks = ",".join("?" * len(users))
    for row in conn.execute(
            f"SELECT {_COLS} FROM backup_results r WHERE user_name IN ({marks}) AND finished_at = "
            "(SELECT MAX(finished_at) FROM backup_results WHERE user_name = r.user_name AND system = r.system)",
            tuple(users)):
        r = _result(row)
        s = systems_.get(r["system"]) or {}
        t = _when(r["finished_at"])
        r["late"] = bool(t and now - t > timedelta(hours=float(s.get("late_hours") or 30)))
        r["covers"], r["place"] = s.get("covers") or [], s.get("place")
        out.setdefault(r["user_name"], []).append(r)
    return out
