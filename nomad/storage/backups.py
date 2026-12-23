# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""What nomad knows of the backups another tool makes (1.79.0), from the
backup_results collector's tables: each system (what it copies, where),
each night (whom a run started, who has a result, what was copied, what
failed, who left no result), and a person's latest line.

A night is a run of the tool: its run log's time when it has one (the
people it started), else the results themselves grouped by the night they
finished in (a result finished before noon belongs to the night before).

A lab's NAS copying the lab's folders (1.80.0, format ``nomad``): its
``covers`` are those folders' full paths, so a PI's line is marked only for
them, with how the whole night went (every person's folders in them); a
result nomad can't read (a person's own, private) is counted apart.

A nightly rsync copy of whole places (1.92.0, format ``rsync``): one result
a night for the whole place (user_name "*", nobody's own), its problem in
its own words; a PI's lines on the place it copies say it.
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


def _cols(conn, table: str) -> set:
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.Error:
        return set()


def systems(conn) -> dict[str, dict]:
    """name -> {name, covers, place, late_hours, format}: each system's latest settings."""
    out: dict[str, dict] = {}
    if _has(conn, "backup_systems"):
        fmt = "format" if "format" in _cols(conn, "backup_systems") else "NULL"
        for name, covers, place, late, form in conn.execute(
                f"SELECT system, covers, place, late_hours, {fmt} FROM backup_systems ORDER BY seen_at, id"):
            try:
                cov = json.loads(covers) if covers else []
            except ValueError:
                cov = []
            out[name] = {"name": name, "covers": cov, "place": place, "late_hours": late or 30,
                         "format": form or "clusterbackup"}
    if available(conn):
        for (name,) in conn.execute("SELECT DISTINCT system FROM backup_results"):
            out.setdefault(name, {"name": name, "covers": [], "place": None, "late_hours": 30,
                                  "format": "clusterbackup"})
    return out


def folders_of(s: dict) -> list:
    """A system's folders, when what it copies is named by full path (a NAS
    copying a lab's folders): [] for one that copies ~/folders of each person."""
    covers = s.get("covers") or []
    return list(covers) if covers and all(str(c).startswith("/") for c in covers) else []


def _result(row) -> dict:
    keys = ("system", "user_name", "finished_at", "previous_run", "uploaded", "bytes", "unchanged", "skipped",
            "failed", "errors", "summary", "ok", "problem", "unread")
    r = dict(zip(keys, row))
    r["summary"], r["ok"], r["unread"] = bool(r["summary"]), bool(r["ok"]), bool(r["unread"])
    return r


def _sel(conn) -> str:
    """The result columns (unread: 0 where an older collector kept none)."""
    unread = "COALESCE(unread, 0)" if "unread" in _cols(conn, "backup_results") else "0"
    return ("system, user_name, finished_at, previous_run, uploaded, bytes, unchanged, skipped, failed, errors, "
            f"summary, ok, problem, {unread}")


def told(r: dict, fmt: str | None) -> bool:
    """Whether staff were warned of this result (the collector's alert rule)."""
    if r.get("unread"):
        return False
    if fmt == "nomad":
        return bool(r.get("errors"))
    return not r.get("ok")


def nights(conn, days: int = 14, now: datetime | None = None) -> list[dict]:
    """Each system's nights, newest first: people started (from the run log),
    results, ok, with a problem, files and bytes copied, and who left no result."""
    if not available(conn):
        return []
    now = now or datetime.now()
    since = (now - timedelta(days=days + 1)).isoformat(timespec="seconds")
    out = []
    systems_ = systems(conn)
    cols = _sel(conn)
    run_notes = "problems" if "problems" in _cols(conn, "backup_runs") else "NULL"
    for name, s in sorted(systems_.items()):
        by_night: dict[str, dict] = {}
        # A person's latest result of each night (a night run twice: its last run says how it went).
        each: dict[tuple, dict] = {}
        for row in conn.execute(f"SELECT {cols} FROM backup_results WHERE system = ? AND finished_at >= ? "
                                "ORDER BY finished_at", (name, since)):
            r = _result(row)
            each[(night_of(r["finished_at"]), r["user_name"])] = r
        for (night, _user), r in sorted(each.items(), key=lambda kv: kv[1]["finished_at"]):
            n = by_night.setdefault(night, {
                "night": night, "results": 0, "ok": 0, "problems": [], "files": 0, "bytes": 0,
                "failed": 0, "people": set(), "first": r["finished_at"], "last": r["finished_at"], "unread": 0})
            n["people"].add(r["user_name"])
            n["last"] = max(n["last"], r["finished_at"])
            if r["unread"]:
                n["unread"] += 1           # a result this account can't read: neither a result nor none
                continue
            n["results"] += 1
            n["ok"] += r["ok"]
            n["files"] += r["uploaded"] or 0
            n["bytes"] += r["bytes"] or 0
            n["failed"] += r["failed"] or 0
            if not r["ok"]:
                n["problems"].append({"user": r["user_name"], "problem": r["problem"], "failed": r["failed"],
                                      "told": told(r, s.get("format"))})
        started: dict[str, list] = {}
        notes: dict[str, list] = {}
        if _has(conn, "backup_runs"):
            for run_at, people, probs in conn.execute(
                    f"SELECT run_at, people, {run_notes} FROM backup_runs WHERE system = ? AND run_at >= ?",
                    (name, since)):
                try:
                    started[night_of(run_at)] = json.loads(people or "[]")
                except ValueError:
                    started[night_of(run_at)] = []
                try:
                    said = [p for p in json.loads(probs or "[]") if isinstance(p, str)]
                except ValueError:
                    said = []
                notes.setdefault(night_of(run_at), []).extend(said)
        for night in sorted(set(by_night) | set(started), reverse=True)[:days]:
            n = by_night.get(night) or {"night": night, "results": 0, "ok": 0, "problems": [], "files": 0, "bytes": 0,
                                        "failed": 0, "people": set(), "first": None, "last": None, "unread": 0}
            who = started.get(night)
            missing = sorted(set(who) - n["people"]) if who is not None else []
            out.append({"system": name, "covers": s["covers"], "format": s.get("format"), "night": night,
                        "started": len(who) if who is not None else None,
                        "results": n["results"], "ok": n["ok"], "problems": n["problems"], "missing": missing,
                        "unread": n["unread"], "notes": notes.get(night, []),
                        "files": n["files"], "bytes": n["bytes"], "failed": n["failed"], "first": n["first"],
                        "last": n["last"]})
    return out


def last_night(conn, name: str, now: datetime | None = None) -> dict | None:
    """How one system's latest night went, for everyone in it: when it
    finished, whether all went well, whether it is late, and the problem in
    words (a NAS copying a lab's folders: what a PI's line shows)."""
    got = nights(conn, days=2, now=now)
    mine = [n for n in got if n["system"] == name and (n["last"] or n["notes"])]
    if not mine:
        return None
    n = mine[0]
    now = now or datetime.now()
    s = systems(conn).get(name) or {}
    t = _when(n["last"])
    late = bool(t and now - t > timedelta(hours=float(s.get("late_hours") or 30))) or t is None
    said = []
    if s.get("format") == "rsync":
        # A copy of a whole place (1.92.0): its own words ("no room left where it copies to").
        said = [p["problem"] for p in n["problems"] if p.get("problem")] + list(n["notes"])
        return {"finished_at": n["last"], "ok": not n["problems"] and not n["notes"], "late": late,
                "problem": "; ".join(said) or None, "people": None}
    hard = [p for p in n["problems"] if p.get("told")]
    soft = [p for p in n["problems"] if not p.get("told")]
    if hard:
        said.append(f"{len(hard)} {'person' if len(hard) == 1 else 'people'} with folders not copied")
    if soft:
        k = sum(p.get("failed") or 0 for p in soft)
        said.append(f"{k} {'file' if k == 1 else 'files'} it couldn't read (someone else's)")
    said += n["notes"]
    return {"finished_at": n["last"], "ok": not n["problems"] and not n["notes"] and not n["missing"],
            "late": late, "problem": "; ".join(said) or None, "people": n["results"]}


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
            f"SELECT {_sel(conn)} FROM backup_results r WHERE user_name IN ({marks}) AND finished_at = "
            "(SELECT MAX(finished_at) FROM backup_results WHERE user_name = r.user_name AND system = r.system)",
            tuple(users)):
        r = _result(row)
        s = systems_.get(r["system"]) or {}
        t = _when(r["finished_at"])
        r["late"] = bool(t and now - t > timedelta(hours=float(s.get("late_hours") or 30)))
        r["covers"], r["place"] = s.get("covers") or [], s.get("place")
        r["format"] = s.get("format")
        r["in_folders"] = bool(folders_of(s))      # covers are folders by path: "your folders in ..."
        r["told"] = told(r, s.get("format"))
        out.setdefault(r["user_name"], []).append(r)
    return out
