# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Backups another tool makes, as nomad sees them (1.79.0).

Many centers already copy people's folders somewhere every night with a
script of their own (to S3, to tape, to another server). nomad doesn't run
it. It reads what each run leaves behind: one small file per person and
run, and, when there is one, the run's own log naming whom it started. It
keeps who was copied when, how many files and how much, how many failed,
and whom a run started that left no result. The Console says so: staff see
each night, each person their own line, a PI the lab's lines.

    [collectors.backup_results]
    enabled = true

    [[collectors.backup_results.systems]]
    name = "S3"                           # as people read it: "copied to S3"
    results = "/tmp/.backup.*.{user}"     # one file per person and run; {user}: the person
    format = "clusterbackup"              # how a result file reads (FORMATS)
    covers = ["~/backedup", "~/shared"]   # what it copies, in people's words
    on = "fs1:/home"                      # where those folders are, as the storage
                                          #   scans name the place (server:path), so
                                          #   a PI's list marks them as backed up
    # runs = "/home/backup/.clusterbackup.*"   # each run's own log, naming whom it started
    # started = "u='{user}'"              # how that log names each one
    # late_hours = 30                     # no result this long after the last: said, and an alert

A result file is read once it holds the run's summary, or once it has not
changed for ``settle_hours`` (20 by default: a run that stopped before its
summary). Formats:

* ``clusterbackup``: a ``Last run TIME`` line, a ``uploadstats={...}`` line
  (uploaded, size, nochange, failed, nomatch, excluded, hardlink) and an
  ``upload of FILE failed`` line for each file that didn't go. A file's
  names are never kept: only counts.

Tables: backup_results (a person's run), backup_runs (a run's log: when,
how many it started, whom), backup_systems (each system's name, what it
copies, where; a new row only when that changes). A failed upload, a run
that stopped before its summary, or no result for ``late_hours`` raises a
warning once a night.
"""
from __future__ import annotations

import ast
import glob
import json
import logging
import os
import re
import socket
from datetime import datetime, timedelta
from typing import Any

from nomad.collectors.base import BaseCollector

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS backup_results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    system TEXT NOT NULL, user_name TEXT NOT NULL, finished_at TEXT NOT NULL,
    previous_run TEXT, uploaded INTEGER, bytes INTEGER, unchanged INTEGER, skipped INTEGER,
    failed INTEGER, errors INTEGER, summary INTEGER, ok INTEGER, problem TEXT, read_at TEXT,
    host TEXT,
    UNIQUE (system, user_name, finished_at));
CREATE INDEX IF NOT EXISTS idx_backup_results_user ON backup_results (user_name, system, finished_at);
CREATE TABLE IF NOT EXISTS backup_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    system TEXT NOT NULL, run_at TEXT NOT NULL, started INTEGER, people TEXT, host TEXT,
    UNIQUE (system, run_at));
CREATE TABLE IF NOT EXISTS backup_systems (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    system TEXT NOT NULL, covers TEXT, place TEXT, late_hours REAL, host TEXT, seen_at TEXT NOT NULL);
"""

FORMATS = ("clusterbackup",)
USER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SETTLE_HOURS = 20.0
LATE_HOURS = 30.0
KEEP_RUN_LOGS = 21                         # days of run logs read (each night's: the same people)


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t).isoformat(timespec="seconds")


def systems_from(config: dict) -> tuple[list[dict], list[str]]:
    """The systems in [[collectors.backup_results.systems]], each checked."""
    out, problems = [], []
    raw = (config or {}).get("systems") or []
    if not isinstance(raw, list):
        return [], ["[collectors.backup_results] systems: a list of tables ([[...systems]])"]
    names = set()
    for i, s in enumerate(raw, 1):
        where = f"systems #{i}"
        if not isinstance(s, dict):
            problems.append(f"{where}: a table")
            continue
        name = str(s.get("name") or "").strip()
        results = str(s.get("results") or "").strip()
        fmt = str(s.get("format") or "clusterbackup").strip()
        if not name or len(name) > 40:
            problems.append(f"{where}: name, a short word people read (\"S3\")")
            continue
        if name in names:
            problems.append(f"{where}: {name} twice")
            continue
        if not results.startswith("/") or results.count("{user}") != 1:
            problems.append(f"{name}: results, a full path pattern with {{user}} once, e.g. /tmp/.backup.*.{{user}}")
            continue
        if fmt not in FORMATS:
            problems.append(f"{name}: format, one of {', '.join(FORMATS)}")
            continue
        covers = s.get("covers") or []
        if isinstance(covers, str):
            covers = [covers]
        if not isinstance(covers, list) or not all(isinstance(c, str) for c in covers):
            problems.append(f"{name}: covers, a list of folders in people's words")
            continue
        runs = str(s.get("runs") or "").strip()
        started = str(s.get("started") or "u='{user}'")
        if runs and (not runs.startswith("/") or started.count("{user}") != 1):
            problems.append(f"{name}: runs, a full path pattern; started, with {{user}} once")
            continue
        try:
            late = float(s.get("late_hours", LATE_HOURS))
            settle = float(s.get("settle_hours", SETTLE_HOURS))
        except (TypeError, ValueError):
            problems.append(f"{name}: late_hours and settle_hours, hours")
            continue
        on = str(s.get("on") or "").strip()
        if on and (":" not in on or not on.split(":", 1)[1].startswith("/")):
            problems.append(f"{name}: on, the place as the storage scans name it (server:/path)")
            continue
        names.add(name)
        out.append({"name": name, "results": results, "format": fmt, "covers": [c.strip() for c in covers if c.strip()],
                    "runs": runs, "started": started, "late_hours": late, "settle_hours": settle, "on": on})
    return out, problems


def _pattern(results: str) -> tuple[str, re.Pattern]:
    """(the glob, a regex that takes the person out of a file's path)."""
    pre, _, post = results.partition("{user}")
    rx = re.compile("^" + re.escape(pre).replace(r"\*", ".*?") + "(?P<user>[^/]+?)"
                    + re.escape(post).replace(r"\*", ".*?") + "$")
    return pre + "*" + post, rx


def _count(v) -> int:
    try:
        return max(0, int(v or 0))
    except (TypeError, ValueError):
        return 0


def parse_clusterbackup(text: str) -> dict:
    """A clusterbackup.py result (its error output): counts only."""
    out = {"previous_run": None, "uploaded": None, "bytes": None, "unchanged": None, "skipped": None,
           "failed": 0, "errors": 0, "summary": False}
    upload_failed = 0
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("Last run "):
            out["previous_run"] = s[len("Last run "):].strip()[:32] or None
            continue
        if s.startswith("uploadstats="):
            try:
                d = ast.literal_eval(s[len("uploadstats="):])
            except (ValueError, SyntaxError):
                out["errors"] += 1
                continue
            if isinstance(d, dict):
                n = {k: _count(d.get(k)) for k in ("uploaded", "size", "nochange", "nomatch", "excluded",
                                                   "hardlink", "failed")}
                out.update(uploaded=n["uploaded"], bytes=n["size"], unchanged=n["nochange"],
                           skipped=n["nomatch"] + n["excluded"] + n["hardlink"], summary=True)
                out["failed"] = max(n["failed"], upload_failed)
            continue
        if s.startswith("upload of ") and " failed" in s:
            upload_failed += 1
            continue
        if re.search(r"Traceback|Error|error|denied|No space", s):
            out["errors"] += 1
    if not out["summary"]:
        out["failed"] = upload_failed
    return out


PARSERS = {"clusterbackup": parse_clusterbackup}


def judge(r: dict) -> tuple[bool, str | None]:
    """(ok, the problem in words)."""
    if not r["summary"]:
        return False, "the run stopped before its summary"
    if r["failed"]:
        return False, f"{r['failed']} {'file' if r['failed'] == 1 else 'files'} not copied"
    if r["errors"]:
        return False, "errors in its output"
    return True, None


class BackupResultsCollector(BaseCollector):
    name = "backup_results"
    description = "Backups another tool makes: each run's result, person by person"
    default_interval = 300

    def __init__(self, config: dict[str, Any], db_path):
        super().__init__(config, db_path)
        self.systems, self.problems = systems_from(self.config)
        self._max_retries = 1
        self.host = socket.gethostname().split(".")[0]

    # -- reading ------------------------------------------------------------------

    def _results(self, s: dict, now: float) -> list[dict]:
        pattern, rx = _pattern(s["results"])
        out = []
        for path in glob.glob(pattern):
            m = rx.match(path)
            if not m or not USER.match(m.group("user")):
                continue
            try:
                st = os.stat(path)
                if not os.path.isfile(path) or st.st_size > 4 * 1024 * 1024:
                    continue
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue                  # another person's file this account can't read
            got = PARSERS[s["format"]](text)
            if not got["summary"] and now - st.st_mtime < s["settle_hours"] * 3600:
                continue                  # still running, or not settled: read later
            ok, problem = judge(got)
            out.append(dict(got, system=s["name"], user_name=m.group("user"), finished_at=_iso(st.st_mtime),
                            ok=ok, problem=problem))
        return out

    def _runs(self, s: dict, now: float) -> list[dict]:
        if not s["runs"]:
            return []
        rx = re.compile(re.escape(s["started"]).replace(re.escape("{user}"), r"(?P<user>[A-Za-z0-9][A-Za-z0-9._-]{0,63})"))
        out = []
        for path in glob.glob(s["runs"]):
            try:
                st = os.stat(path)
                if now - st.st_mtime > KEEP_RUN_LOGS * 86400 or st.st_size > 8 * 1024 * 1024:
                    continue
                if now - st.st_mtime < 600:
                    continue              # still being written
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                continue
            people = sorted({m.group("user") for m in rx.finditer(text)})
            out.append({"system": s["name"], "run_at": _iso(st.st_mtime), "started": len(people),
                        "people": json.dumps(people)})
        return out

    def collect(self) -> list[dict[str, Any]]:
        if not self.systems:
            self.note = "; ".join(self.problems) or "no systems ([[collectors.backup_results.systems]])"
            return []
        now = datetime.now().timestamp()
        out = []
        for s in self.systems:
            out.extend({"kind": "result", **r} for r in self._results(s, now))
            out.extend({"kind": "run", **r} for r in self._runs(s, now))
        if self.problems:
            self.note = "; ".join(self.problems)
        return out

    # -- keeping ------------------------------------------------------------------

    def store(self, data: list[dict[str, Any]]) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        conn = self.get_db_connection()
        try:
            conn.executescript(SCHEMA)
            new_results = 0
            for r in data:
                if r.get("kind") == "result":
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO backup_results (system, user_name, finished_at, previous_run, uploaded, "
                        "bytes, unchanged, skipped, failed, errors, summary, ok, problem, read_at, host) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (r["system"], r["user_name"], r["finished_at"], r["previous_run"], r["uploaded"], r["bytes"],
                         r["unchanged"], r["skipped"], r["failed"], r["errors"], int(r["summary"]), int(r["ok"]),
                         r["problem"], now, self.host))
                    new_results += cur.rowcount
                elif r.get("kind") == "run":
                    conn.execute("INSERT OR IGNORE INTO backup_runs (system, run_at, started, people, host) "
                                 "VALUES (?, ?, ?, ?, ?)",
                                 (r["system"], r["run_at"], r["started"], r["people"], self.host))
            for s in self.systems:
                covers = json.dumps(s["covers"])
                last = conn.execute("SELECT covers, place, late_hours FROM backup_systems WHERE system = ? "
                                    "ORDER BY seen_at DESC, id DESC LIMIT 1", (s["name"],)).fetchone()
                if last is None or tuple(last) != (covers, s["on"] or None, s["late_hours"]):
                    conn.execute("INSERT INTO backup_systems (system, covers, place, late_hours, host, seen_at) "
                                 "VALUES (?, ?, ?, ?, ?, ?)",
                                 (s["name"], covers, s["on"] or None, s["late_hours"], self.host, now))
            conn.commit()
            self._alerts(conn)
        finally:
            conn.close()

    def _alerts(self, conn) -> None:
        """A warning once a night for each system: files not copied, runs that
        stopped before their summary, or no result for late_hours."""
        for s in self.systems:
            row = conn.execute("SELECT MAX(finished_at) FROM backup_results WHERE system = ?", (s["name"],)).fetchone()
            last = row[0] if row else None
            if not last:
                continue
            try:
                last_t = datetime.fromisoformat(last)
            except ValueError:
                continue
            night = (last_t - timedelta(hours=12)).date().isoformat()
            if datetime.now() - last_t > timedelta(hours=s["late_hours"]):
                self._send(s, f"{s['name']} backup: no result since {last[:16].replace('T', ' ')}",
                           f"late {datetime.now().date().isoformat()}")
                continue
            since = (last_t - timedelta(hours=12)).isoformat(timespec="seconds")
            bad = conn.execute("SELECT COUNT(*), COALESCE(SUM(failed), 0) FROM backup_results WHERE system = ? "
                               "AND finished_at > ? AND ok = 0", (s["name"], since)).fetchone()
            if bad and bad[0]:
                self._send(s, f"{s['name']} backup of {night}: {bad[0]} {'person' if bad[0] == 1 else 'people'} "
                              f"with a problem ({bad[1]} files not copied); the Console's Storage page says whose",
                           f"night {night}")

    def _send(self, s: dict, message: str, subject: str) -> None:
        try:
            from nomad.alerts.dispatcher import send_alert
            send_alert(severity="warning", source="backup", message=message, host=self.host,
                       subject=f"{s['name']} {subject}")
        except Exception as e:                    # noqa: BLE001 -- a note, never the reading
            logger.warning("backup_results: alert not sent: %s", e)
