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
* ``nomad`` (1.80.0): the night's report a lab's NAS sends through
  nomad-gate (nomad.storage.nas_pull, kept by the gate as JSON, one file a
  night): ``results`` is then a pattern of those files, with no {user}.
  Each person's folders are added up: files copied, bytes, files it
  couldn't read, folders not copied. Folder names stay in the report.

A result file this account can't read (a person's own, private) is kept as
that: a result nomad can't read, said apart from those it read and from
people with no result (1.80.0).

Tables: backup_results (a person's run), backup_runs (a run's log: when,
how many it started, whom; for a NAS's report, the folders it couldn't
list), backup_systems (each system's name, what it copies, where, its
format; a new row only when that changes). A failed upload, a run that
stopped before its summary, a folder a NAS couldn't copy or list, or no
result for ``late_hours`` raises a warning once a night. (Files a NAS
couldn't read in someone's folder are shown, not alerted: they are
someone else's, kept from that person.)

A NAS copying from a machine where nomad doesn't collect (a lab's
workstation, 1.87.4): its system names ``host`` (and ``ssh_user``), and the
reports the gate keeps there are read over ssh, from the machine this
collector runs on.

* ``rsync`` (1.92.0): a nightly copy of whole places with rsync ``--stats``
  (one storage box to another, say), from the log each run writes:
  ``results`` is a pattern of those logs (no {user}), and ``job`` the line
  that starts this copy's part of a log (a script copying two places writes
  two parts: one system each, the same logs). The part ends with rsync's
  ``total size is`` line (and the error lines after it), an ``rsync error``
  line, or another system's ``job`` line. Only rsync's summary is read: the
  files it changed, how much, what it couldn't copy, its exit code; the
  file names rsync -v lists are never kept. ``on`` is the place it copies
  (server:path, as the storage scans name it), so a PI's lines on it say
  "copied nightly"; ``covers`` defaults to that path.

        [[collectors.backup_results.systems]]
        name = "nas2: home"
        format = "rsync"
        results = "/var/log/nightly-copy/backup-*.log"
        job = "--- Job: /mnt/pool/home/ ---"
        on = "nas1:/mnt/pool/home"
"""
from __future__ import annotations

import ast
import glob
import json
import logging
import os
import re
import shlex
import socket
import subprocess
from datetime import datetime, timedelta
from typing import Any

from nomad.collectors.base import BaseCollector, find_tool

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
# Columns added since (1.80.0): a result this account can't read; a NAS's
# folders it couldn't list; each system's format.
ADDED = {"backup_results": [("unread", "INTEGER DEFAULT 0")], "backup_runs": [("problems", "TEXT")],
         "backup_systems": [("format", "TEXT")]}

FORMATS = ("clusterbackup", "nomad", "rsync")
RSYNC_LOG_MB = 256                         # an rsync -v log lists every file it copied: read line by line
EVERYONE = "*"                             # an rsync copy's result is the whole place's, nobody's own
UNREAD_AFTER = 3600                        # a result file unchanged this long that can't be read: said so
KEEP_REPORTS_DAYS = 21                     # a NAS's reports read back this far
USER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SETTLE_HOURS = 20.0
LATE_HOURS = 30.0
KEEP_RUN_LOGS = 21                         # days of run logs read (each night's: the same people)
HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,252}$")
SSH_USER_RE = re.compile(r"^[a-z_][a-z0-9_.-]{0,31}$")
# A remote system's reports: a folder of plain characters, and a file pattern of them (no quotes, no spaces).
REMOTE_DIR_RE = re.compile(r"^/[A-Za-z0-9._/+@,:=-]+$")
REMOTE_NAME_RE = re.compile(r"^[A-Za-z0-9._*?-]+$")
MARK = "@@NOMAD-BACKUP-REPORT"
SSH_TIMEOUT = 30


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t).isoformat(timespec="seconds")


def systems_from(config: dict) -> tuple[list[dict], list[str]]:
    """The systems in [[collectors.backup_results.systems]], each checked, and
    each lab NAS's copy in [nas_backups] (1.80.1, handed in as nas_backups)."""
    out, problems = [], []
    raw = (config or {}).get("systems") or []
    if not isinstance(raw, list):
        return [], ["[collectors.backup_results] systems: a list of tables ([[...systems]])"]
    names = set()
    if (config or {}).get("nas_backups"):
        from nomad.storage import nas_backups
        nas, why = nas_backups.from_config({"nas_backups": config["nas_backups"]})
        problems += why
        for n in nas:
            names.add(n["name"])
            out.append({"name": n["name"], "results": nas_backups.reports(n["name"]), "format": "nomad",
                        "covers": list(n["copies"]), "runs": "", "started": "u='{user}'",
                        "late_hours": n["late_hours"], "settle_hours": SETTLE_HOURS, "on": n["on"] or "",
                        "host": None, "ssh_user": None})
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
            problems.append(f"{where}: {name} twice (or also in [nas_backups], which is the one read)")
            continue
        if fmt not in FORMATS:
            problems.append(f"{name}: format, one of {', '.join(FORMATS)}")
            continue
        job = str(s.get("job") or "").strip()
        if fmt == "rsync" and (not results.startswith("/") or "{user}" in results):
            problems.append(f"{name}: results, a full path pattern of the copy's logs (no {{user}}), e.g. "
                            "/var/log/nightly-copy/backup-*.log")
            continue
        if fmt == "rsync" and (not job or len(job) > 200 or "\n" in job):
            problems.append(f"{name}: job, the log's line that starts this copy (one line, e.g. "
                            "\"--- Job: /mnt/pool/home/ ---\")")
            continue
        if fmt == "nomad" and (not results.startswith("/") or "{user}" in results):
            problems.append(f"{name}: results, a full path pattern of the NAS's reports (no {{user}}), e.g. "
                            "/home/hpcadmin/.local/state/nomad-gate/backups/nas1/*.json")
            continue
        if fmt not in ("nomad", "rsync") and (not results.startswith("/") or results.count("{user}") != 1):
            problems.append(f"{name}: results, a full path pattern with {{user}} once, e.g. /tmp/.backup.*.{{user}}")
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
        host = s.get("host")
        user = s.get("ssh_user")
        if host is not None or user is not None:
            folder, pattern = os.path.split(results)
            if fmt != "nomad":
                problems.append(f"{name}: host, only for format nomad (a NAS's reports kept on another machine)")
                continue
            if not isinstance(host, str) or not HOST_RE.match(host):
                problems.append(f"{name}: host, the machine whose gate keeps the reports (a name like ws1)")
                continue
            if user is not None and (not isinstance(user, str) or not SSH_USER_RE.match(user)):
                problems.append(f"{name}: ssh_user, an account name")
                continue
            if not REMOTE_DIR_RE.match(folder) or "/../" in folder + "/" or not REMOTE_NAME_RE.match(pattern):
                problems.append(f"{name}: results, a folder and a file pattern of letters, digits and . _ - * "
                                "only, when read from another machine")
                continue
        covers = [c.strip() for c in covers if c.strip()]
        if fmt == "rsync" and not covers and on:
            covers = [on.split(":", 1)[1].rstrip("/") or "/"]   # the place it copies, whole
        names.add(name)
        out.append({"name": name, "results": results, "format": fmt, "covers": covers,
                    "runs": runs if fmt != "rsync" else "", "started": started, "late_hours": late,
                    "settle_hours": settle, "on": on, "host": host, "ssh_user": user, "job": job})
    # Each rsync system's neighbours: the other jobs in the same logs, where its part ends at the latest.
    for x in out:
        if x["format"] == "rsync":
            x["others"] = [y["job"] for y in out if y is not x and y["format"] == "rsync"
                           and y["results"] == x["results"] and y["job"] != x["job"]]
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

_RS_NUM = re.compile(r"([\d][\d,]*(?:\.\d+)?)\s*([KMGTPE]?)(?:i?B)?\b")
_RS_UNITS = {"": 1, "K": 10 ** 3, "M": 10 ** 6, "G": 10 ** 9, "T": 10 ** 12, "P": 10 ** 15, "E": 10 ** 18}


def _rs_number(text: str) -> int | None:
    """A number as rsync's --stats prints it: 1,234,567 or (with -h) 12.34G."""
    m = _RS_NUM.search(text or "")
    if not m:
        return None
    try:
        return int(float(m.group(1).replace(",", "")) * _RS_UNITS[m.group(2)])
    except (ValueError, KeyError):
        return None


_RS_MAKE_WAY = re.compile(r"^(?:could not make way for new (symlink|regular file|directory|device|special file)"
                          r"|cannot delete non-empty directory):")
_RS_WAY_WORDS = {"symlink": "a link", "regular file": "a file", "directory": "a folder", "device": "a device",
                 "special file": "a special file"}


def parse_rsync(lines, job: str, others=()) -> dict | None:
    """This job's part of an rsync log (``lines``: the log, line by line):
    counts only, the names rsync -v lists left out. None when the log has
    no part for it. The part starts at the first line holding ``job`` and
    ends with rsync's "total size is" line (and the rsync error lines just
    after it), an "rsync error" line, or a line holding another job's text."""
    out = {"summary": False, "files": None, "sent": None, "bytes": None, "failed": 0, "rc": None,
           "no_room": False, "found": False, "why": None}
    after = -1                                 # lines read since "total size is"
    for line in lines:
        s = line.rstrip("\n").strip()
        if not out["found"]:
            if job in s:
                out["found"] = True
            continue
        if any(o in s for o in others if o):
            break
        if after >= 0:
            after += 1
            if s.startswith("rsync: ") or s.startswith("rsync:["):
                out["failed"] += 1                 # reported after the summary (1.93.0)
                continue
            if s.startswith("rsync error:") or s.startswith("rsync warning:"):
                m = re.search(r"\(code (\d+)\)", s)
                if m:
                    out["rc"] = int(m.group(1))
                continue
            m = re.search(r"\brsync exited (\d+)", s)
            if m and out["rc"] is None:
                out["rc"] = int(m.group(1))
            if after >= 3:
                break
            continue
        if "No space left on device" in s:
            out["no_room"] = True
        if s.startswith("rsync: ") or s.startswith("rsync:["):
            out["failed"] += 1                 # a file it couldn't copy (its name is not kept)
            continue
        # rsync's own words without its name in front (1.93.0): a folder on
        # the copy's side where the source now has a link, or something else.
        m = _RS_MAKE_WAY.match(s)
        if m:
            out["failed"] += 1
            out["why"] = out["why"] or (_RS_WAY_WORDS.get(m.group(1), "something else") if m.group(1) else None)
            continue
        if s.startswith("rsync error:"):
            m = re.search(r"\(code (\d+)\)", s)
            out["rc"] = int(m.group(1)) if m else out["rc"]
            break
        m = re.search(r"\brsync exited (\d+)", s)
        if m:
            out["rc"] = int(m.group(1))
            continue
        if s.startswith("Number of files:"):
            reg = re.search(r"reg:\s*([\d,.]+\s*[KMGTPE]?)", s)
            out["files"] = _rs_number(reg.group(1) if reg else s.split(":", 1)[1])
        elif s.startswith("Number of regular files transferred:"):
            out["sent"] = _rs_number(s.split(":", 1)[1])
        elif s.startswith("Total transferred file size:"):
            out["bytes"] = _rs_number(s.split(":", 1)[1])
        elif s.startswith("total size is "):
            out["summary"] = True
            after = 0
    if not out["found"]:
        return None
    if out["summary"] and out["rc"] is None:
        out["rc"] = 0
    return out


def judge_rsync(r: dict) -> tuple[bool, str | None]:
    """(ok, the problem in words) of an rsync copy: done (0), or done with
    files that vanished while it ran (24), is well."""
    if r["no_room"]:
        return False, "no room left where it copies to"
    rc = r["rc"]
    if r.get("why"):
        return False, f"a folder on the copy's side where the source now has {r['why']} (rsync won't delete it)"
    if rc == 23 or (rc in (0, 24) and r["failed"]):
        n = r["failed"]
        return False, f"{n} {'file' if n == 1 else 'files'} not copied" if n else "some files not copied"
    if not r["summary"]:
        return False, (f"the copy stopped: rsync exited {rc}" if rc is not None
                       else "the copy stopped before rsync's summary")
    if rc not in (0, 24):
        return False, f"rsync exited {rc}"
    return True, None

OK_EXITS = (0, 23, 24)                     # rsync: done; done but some files unreadable; some vanished


def _iso_text(v) -> str | None:
    try:
        return datetime.fromisoformat(str(v)).isoformat(timespec="seconds") if v else None
    except ValueError:
        return None


def parse_nomad(doc: dict) -> tuple[list[dict], dict]:
    """A NAS's night (nomad.storage.nas_pull's report): each person's
    results (counts only) and the run (whom it read, what it couldn't list)."""
    people: dict[str, dict] = {}
    for c in doc.get("copies") or []:
        if not isinstance(c, dict):
            continue
        user = str(c.get("owner") or "")
        if not USER.match(user):
            continue
        p = people.setdefault(user, {"uploaded": 0, "bytes": 0, "unchanged": 0, "skipped": 0, "failed": 0,
                                     "errors": 0, "folders": 0})
        sent, files = _count(c.get("sent")), _count(c.get("files"))
        p["uploaded"] += sent
        p["bytes"] += _count(c.get("bytes"))
        p["unchanged"] += max(0, files - sent)
        p["failed"] += _count(c.get("unreadable"))
        p["folders"] += 1
        try:
            rc = int(c.get("rc"))
        except (TypeError, ValueError):
            rc = -1
        if rc not in OK_EXITS:
            p["errors"] += 1
    out = []
    for user, p in sorted(people.items()):
        if p["errors"]:
            problem = (f"{p['errors']} of {p['folders']} {'folder' if p['folders'] == 1 else 'folders'} "
                       "not copied")
        elif p["failed"]:
            problem = f"{p['failed']} {'file' if p['failed'] == 1 else 'files'} it couldn't read (someone else's)"
        else:
            problem = None
        out.append(dict(p, user_name=user, previous_run=None, summary=True, ok=not p["errors"] and not p["failed"],
                        problem=problem))
    problems = []
    for r in doc.get("roots") or []:
        if isinstance(r, dict) and r.get("error"):
            problems.append("a folder of the cluster couldn't be listed" if not r.get("listed")
                            else "a folder of the cluster wasn't copied")
    if not isinstance(doc.get("roots"), list):
        problems.append("the report names no folders")
    if doc.get("settings") == "differ":                # 1.80.1: the cluster's nomad.toml changed since
        problems.append("the NAS hasn't taken the newest settings (on the NAS: nomad-backup.py fetch --apply)")
    run = {"people": sorted(people), "problems": problems}
    return out, run


def remote_command(results: str) -> str:
    """The command, run over ssh with sh, that prints each report matching
    ``results`` (checked by systems_from: a plain folder and pattern) written
    in the last KEEP_REPORTS_DAYS days and under 4 MB: a MARK line with its
    time and size, then the report. sh -c, whatever the account's shell
    (zsh refuses a pattern that matches nothing)."""
    folder, pattern = os.path.split(results)
    script = (f"cd {shlex.quote(folder)} 2>/dev/null || exit 0; "
              f"find . -maxdepth 1 -type f -name {shlex.quote(pattern)} -size -4096k -mtime -{KEEP_REPORTS_DAYS + 1} "
              "| while IFS= read -r f; do "
              "t=$(stat -c %Y \"$f\" 2>/dev/null || stat -f %m \"$f\") || continue; "
              f"printf '\\n{MARK} %s\\n' \"$t\"; cat \"$f\"; done")
    return "sh -c " + shlex.quote(script)


def split_reports(out: str) -> list[tuple[float, str]]:
    """(when written, text) of each report in remote_command's output; what
    comes before the first MARK (a login banner) is left out."""
    got, when, lines = [], None, []
    for line in out.split("\n"):
        if line.startswith(MARK + " "):
            if when is not None:
                got.append((when, "\n".join(lines)))
            try:
                when = float(line.split()[1])
            except (IndexError, ValueError):
                when = None
            lines = []
        elif when is not None:
            lines.append(line)
    if when is not None:
        got.append((when, "\n".join(lines)))
    return got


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
        self._notes = []
        self._max_retries = 1
        self.host = socket.gethostname().split(".")[0]

    # -- reading ------------------------------------------------------------------

    def _rsync_results(self, s: dict, now: float) -> list[dict]:
        """Each rsync log's part for this copy (format rsync, 1.92.0): one
        result for the whole place, finished when the log was last written.
        A log still being written (changed in the last 10 minutes) waits."""
        out = []
        have = self._kept(s["name"])
        for path in sorted(glob.glob(s["results"])):
            try:
                st = os.stat(path)
                if (not os.path.isfile(path) or st.st_size > RSYNC_LOG_MB * 1024 * 1024
                        or now - st.st_mtime > KEEP_RUN_LOGS * 86400 or now - st.st_mtime < 600
                        or _iso(st.st_mtime) in have):
                    continue
                with open(path, encoding="utf-8", errors="replace") as f:
                    got = parse_rsync(f, s["job"], s.get("others") or ())
            except OSError:
                continue
            if got is None:
                continue
            ok, problem = judge_rsync(got)
            out.append({"system": s["name"], "user_name": EVERYONE, "finished_at": _iso(st.st_mtime),
                        "previous_run": None, "uploaded": got["sent"], "bytes": got["bytes"],
                        "unchanged": (max(0, got["files"] - got["sent"]) if got["files"] is not None
                                      and got["sent"] is not None else None),
                        "skipped": 0, "failed": got["failed"], "errors": 0 if ok else 1, "summary": got["summary"],
                        "ok": ok, "problem": problem, "unread": 0})
        return out

    def _kept(self, system: str) -> set:
        """The finished times already kept for a system: a log read once
        isn't read again every few minutes."""
        try:
            conn = self.get_db_connection()
        except Exception:                       # noqa: BLE001 -- nothing kept yet: read them all
            return set()
        try:
            return {r[0] for r in conn.execute("SELECT finished_at FROM backup_results WHERE system = ?", (system,))}
        except Exception:                       # noqa: BLE001 -- no table yet
            return set()
        finally:
            conn.close()

    def _results(self, s: dict, now: float) -> list[dict]:
        if s["format"] == "nomad":
            return self._reports(s, now)[0]
        if s["format"] == "rsync":
            return self._rsync_results(s, now)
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
            except OSError:
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except OSError:
                # Another person's file this account can't read (1.80.0): said
                # as that, once it has stopped changing, so the night counts it
                # neither as a result nor as no result.
                if now - st.st_mtime >= UNREAD_AFTER:
                    out.append({"system": s["name"], "user_name": m.group("user"), "finished_at": _iso(st.st_mtime),
                                "previous_run": None, "uploaded": None, "bytes": None, "unchanged": None,
                                "skipped": None, "failed": 0, "errors": 0, "summary": False, "ok": False,
                                "problem": None, "unread": 1})
                continue
            got = PARSERS[s["format"]](text)
            if not got["summary"] and now - st.st_mtime < s["settle_hours"] * 3600:
                continue                  # still running, or not settled: read later
            ok, problem = judge(got)
            out.append(dict(got, system=s["name"], user_name=m.group("user"), finished_at=_iso(st.st_mtime),
                            ok=ok, problem=problem, unread=0))
        return out

    def _local_reports(self, s: dict, now: float) -> list[tuple[float, str]]:
        """(when written, text) of each report kept on this machine."""
        out = []
        for path in sorted(glob.glob(s["results"])):
            try:
                st = os.stat(path)
                if (not os.path.isfile(path) or st.st_size > 4 * 1024 * 1024
                        or now - st.st_mtime > KEEP_REPORTS_DAYS * 86400):
                    continue
                with open(path, encoding="utf-8") as f:
                    out.append((st.st_mtime, f.read()))
            except (OSError, ValueError):
                continue
        return out

    def _remote_reports(self, s: dict) -> list[tuple[float, str]]:
        """(when written, text) of each report the gate keeps on ``host``
        (1.87.4), read over ssh as ``ssh_user`` (else as ssh's settings say).
        A machine that doesn't answer leaves a note, and nothing is read."""
        ssh = find_tool("ssh")
        if not ssh:
            self._notes.append(f"{s['name']}: ssh not found")
            return []
        argv = [ssh, "-n", "-T", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={SSH_TIMEOUT}"]
        if s.get("ssh_user"):
            argv += ["-l", s["ssh_user"]]
        argv += ["--", s["host"], remote_command(s["results"])]
        try:
            r = subprocess.run(argv, capture_output=True, timeout=SSH_TIMEOUT + 120)
        except (OSError, subprocess.TimeoutExpired):
            self._notes.append(f"{s['name']}: {s['host']} didn't answer in time")
            return []
        out = r.stdout.decode("utf-8", errors="replace")
        if r.returncode != 0 and MARK not in out:
            why = (r.stderr.decode("utf-8", errors="replace").strip().splitlines() or ["no answer"])[-1][:160]
            self._notes.append(f"{s['name']}: {s['host']}: {why}")
            return []
        return split_reports(out)

    def _reports(self, s: dict, now: float) -> tuple[list[dict], list[dict]]:
        """A NAS's nightly reports (format nomad): (results, runs)."""
        results, runs = [], []
        files = self._remote_reports(s) if s.get("host") else self._local_reports(s, now)
        for mtime, text in files:
            if now - mtime > KEEP_REPORTS_DAYS * 86400:
                continue
            try:
                doc = json.loads(text)
            except ValueError:
                continue
            if not isinstance(doc, dict) or doc.get("nomad_backup") != 1 or doc.get("dry_run"):
                continue
            finished = _iso_text(doc.get("finished")) or _iso(mtime)
            people, run = parse_nomad(doc)
            for r in people:
                results.append(dict(r, system=s["name"], finished_at=finished, unread=0))
            runs.append({"system": s["name"], "run_at": finished, "started": len(run["people"]),
                         "people": json.dumps(run["people"]), "problems": json.dumps(run["problems"])})
        return results, runs

    def _runs(self, s: dict, now: float) -> list[dict]:
        if s["format"] == "nomad":
            return self._reports(s, now)[1]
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
                        "people": json.dumps(people), "problems": None})
        return out

    def collect(self) -> list[dict[str, Any]]:
        if not self.systems:
            self.note = "; ".join(self.problems) or "no systems ([[collectors.backup_results.systems]])"
            return []
        now = datetime.now().timestamp()
        out = []
        self._notes = []
        for s in self.systems:
            if s["format"] == "nomad":
                results, runs = self._reports(s, now)
            else:
                results, runs = self._results(s, now), self._runs(s, now)
            out.extend({"kind": "result", **r} for r in results)
            out.extend({"kind": "run", **r} for r in runs)
        if self.problems or self._notes:
            self.note = "; ".join(self.problems + self._notes)
        return out

    # -- keeping ------------------------------------------------------------------

    @staticmethod
    def migrate(conn) -> None:
        conn.executescript(SCHEMA)
        for table, cols in ADDED.items():
            have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
            for col, kind in cols:
                if col not in have:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")

    def store(self, data: list[dict[str, Any]]) -> None:
        now = datetime.now().isoformat(timespec="seconds")
        conn = self.get_db_connection()
        try:
            self.migrate(conn)
            new_results = 0
            for r in data:
                if r.get("kind") == "result":
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO backup_results (system, user_name, finished_at, previous_run, uploaded, "
                        "bytes, unchanged, skipped, failed, errors, summary, ok, problem, read_at, host, unread) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (r["system"], r["user_name"], r["finished_at"], r["previous_run"], r["uploaded"], r["bytes"],
                         r["unchanged"], r["skipped"], r["failed"], r["errors"], int(r["summary"]), int(r["ok"]),
                         r["problem"], now, self.host, int(r.get("unread") or 0)))
                    new_results += cur.rowcount
                elif r.get("kind") == "run":
                    conn.execute("INSERT OR IGNORE INTO backup_runs (system, run_at, started, people, host, problems) "
                                 "VALUES (?, ?, ?, ?, ?, ?)",
                                 (r["system"], r["run_at"], r["started"], r["people"], self.host, r.get("problems")))
            for s in self.systems:
                covers = json.dumps(s["covers"])
                last = conn.execute("SELECT covers, place, late_hours, format FROM backup_systems WHERE system = ? "
                                    "ORDER BY seen_at DESC, id DESC LIMIT 1", (s["name"],)).fetchone()
                if last is None or tuple(last) != (covers, s["on"] or None, s["late_hours"], s["format"]):
                    conn.execute("INSERT INTO backup_systems (system, covers, place, late_hours, host, seen_at, format) "
                                 "VALUES (?, ?, ?, ?, ?, ?, ?)",
                                 (s["name"], covers, s["on"] or None, s["late_hours"], self.host, now, s["format"]))
            conn.commit()
            self._alerts(conn)
        finally:
            conn.close()

    def _alerts(self, conn) -> None:
        """A warning once a night for each system: files not copied, runs that
        stopped before their summary, a NAS's folders not copied or listed, or
        no result for late_hours."""
        for s in self.systems:
            row = conn.execute("SELECT MAX(finished_at) FROM backup_results WHERE system = ?", (s["name"],)).fetchone()
            last = row[0] if row else None
            if s["format"] == "nomad":
                r2 = conn.execute("SELECT MAX(run_at) FROM backup_runs WHERE system = ?", (s["name"],)).fetchone()
                if r2 and r2[0] and (not last or r2[0] > last):
                    last = r2[0]                   # a night that listed nothing still came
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
            if s["format"] == "nomad":
                bad = conn.execute("SELECT COUNT(*), COALESCE(SUM(errors), 0) FROM backup_results WHERE system = ? "
                                   "AND finished_at > ? AND errors > 0", (s["name"], since)).fetchone()
                notes = []
                for (problems,) in conn.execute("SELECT problems FROM backup_runs WHERE system = ? AND run_at > ?",
                                                (s["name"], since)):
                    try:
                        notes += [p for p in json.loads(problems or "[]") if isinstance(p, str)]
                    except ValueError:
                        pass
                if (bad and bad[0]) or notes:
                    said = []
                    if bad and bad[0]:
                        said.append(f"{bad[1]} {'folder' if bad[1] == 1 else 'folders'} of "
                                    f"{bad[0]} {'person' if bad[0] == 1 else 'people'} not copied")
                    counts: dict[str, int] = {}
                    for note in notes:
                        counts[note] = counts.get(note, 0) + 1
                    said += [t if n == 1 else f"{t} ({n} times)" for t, n in counts.items()]
                    self._send(s, f"{s['name']} backup of {night}: {'; '.join(said)}; the Console's Storage page "
                                  "says whose", f"night {night}")
                continue
            if s["format"] == "rsync":
                row = conn.execute("SELECT problem FROM backup_results WHERE system = ? AND finished_at > ? "
                                   "AND ok = 0 ORDER BY finished_at DESC LIMIT 1", (s["name"], since)).fetchone()
                if row:
                    self._send(s, f"{s['name']} copy of {night}: {row[0] or 'a problem'}; the Console's Storage page "
                                  "has each night", f"night {night}")
                continue
            bad = conn.execute("SELECT COUNT(*), COALESCE(SUM(failed), 0) FROM backup_results WHERE system = ? "
                               "AND finished_at > ? AND ok = 0 AND COALESCE(unread, 0) = 0",
                               (s["name"], since)).fetchone()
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
