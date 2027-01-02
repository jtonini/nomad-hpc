# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Who uses each storage server's space, and on what (1.16).

Reads the files ``nomad-storage.sh`` writes on each storage server from
root's cron (``nomad storage script``; nomad itself never runs as root
there): ``usage.txt``, each owner's space by the filesystem's own accounting,
and ``scan.txt``, the folders inside each top folder (``/home/USER/FOLDER``)
with their size, files and age. Over ssh with an ordinary account in the
group the script was told (-g), or from this machine when the files are
here.

    [collectors.storage_use]
    enabled = true
    # every_minutes = 60          # how often each server's files are read
    # keep_days = 30              # every reading kept this long; one a day after
    # timeout = 30                # seconds a server has to answer

    [[collectors.storage_use.sources]]
    server = "fs1"                # the name nomad shows
    host = "fs1"                  # ssh to it; leave out for files on this machine
    dir = "/var/lib/nomad-storage"
    # usage_dir = "..."           # usage.txt's own folder, when it isn't dir
    # scan_dir = "..."            # (usage run as root, the scan as another account)
    # ssh_user = "..."            # default: this account
    # copy_of = "fs0"             # it holds copies (replicas, backups) of fs0's
    #                             # files: shown, never added to anyone's totals
    # copies = {"/backup/home" = "fs0:/home"}   # or only some of its paths are
    # same_accounts = true        # it and this machine share their accounts (one
    #                             # directory): owners it gives only as a number
    #                             # are named as this machine knows them
    # account_floor = 1000        # ... those numbered this or above (below it,
    #                             # each machine's own system accounts); also
    #                             # under [collectors.storage_use], for every source

A file is stored once (by when its run started); one a run didn't finish
(no #finished line) is left for the next read, and one that can't be stored
is noted without holding up the others. Tables: storage_reports (each
file read), storage_paths (each path's size), storage_owners (each owner's
space, quotas), storage_datasets (ZFS filesystems, quotas), storage_tops
(each scan of a top folder; past keep_days, one a week) and storage_folders
(the latest scan of each top folder's folders). Owners in the scan are uids: named here as this
machine knows them when the files are this machine's (no host), or when the
server shares this machine's accounts (same_accounts) and the number is at or
above account_floor; otherwise left numbers, shown as "uid N".
"""
from __future__ import annotations

try:
    import grp
except ImportError:                 # Windows: no Unix groups (1.86.0)
    grp = None
import hashlib
import json
import os
import logging
try:
    import pwd
except ImportError:                 # Windows: no Unix accounts (1.86.0)
    pwd = None
import re
import socket
import shlex
import shutil
import sqlite3
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from nomad.collectors.base import BaseCollector, CollectionError, find_tool
from nomad.storage import ReportError, parse

logger = logging.getLogger(__name__)

HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,252}$")
ACCOUNT_FLOOR = 1000             # below: each machine's own system accounts (most Linux systems)
# A short scan (a folder its owner can't read all of) gives way to the
# earlier, larger one standing for this long at most.
SHORT_STANDS = timedelta(days=28)
MARK = "__NOMAD_STORAGE_FILE__"
UNREADABLE = "__NOMAD_STORAGE_UNREADABLE__"

SCHEMA = """
CREATE TABLE IF NOT EXISTS storage_reports (
    server TEXT NOT NULL,
    mode TEXT NOT NULL,
    started TEXT NOT NULL,
    finished TEXT,
    host TEXT,
    os TEXT,
    version INTEGER,
    read_at TEXT,
    paths INTEGER,
    owners INTEGER,
    tops INTEGER,
    not_scanned INTEGER,
    run_by TEXT,
    run_uid INTEGER,
    copy_of TEXT,
    odd_names INTEGER,
    unreadable TEXT,
    copies TEXT,
    nested TEXT,
    scan_as TEXT,
    carried INTEGER,
    not_measured TEXT,
    contains TEXT,
    naming TEXT,
    short_tops INTEGER,
    fingerprints TEXT,
    reached_as TEXT
);
CREATE INDEX IF NOT EXISTS idx_storage_reports ON storage_reports(server, mode, started);
CREATE TABLE IF NOT EXISTS storage_reads (
    server TEXT NOT NULL,
    read_at TEXT NOT NULL,
    note TEXT,
    found INTEGER
);
CREATE TABLE IF NOT EXISTS storage_paths (
    timestamp TEXT NOT NULL,
    server TEXT NOT NULL,
    path TEXT NOT NULL,
    fs TEXT,
    dataset TEXT,
    mount TEXT,
    total_bytes INTEGER,
    used_bytes INTEGER,
    available_bytes INTEGER,
    accounting INTEGER,
    note TEXT,
    covers TEXT,
    errors TEXT
);
CREATE INDEX IF NOT EXISTS idx_storage_paths ON storage_paths(server, path, timestamp);
CREATE INDEX IF NOT EXISTS idx_storage_paths_time ON storage_paths(timestamp);
CREATE TABLE IF NOT EXISTS storage_owners (
    timestamp TEXT NOT NULL,
    server TEXT NOT NULL,
    path TEXT NOT NULL,
    dataset TEXT,
    kind TEXT NOT NULL,
    name TEXT NOT NULL,
    used_bytes INTEGER,
    soft_bytes INTEGER,
    hard_bytes INTEGER
);
CREATE INDEX IF NOT EXISTS idx_storage_owners ON storage_owners(server, path, kind, name, timestamp);
CREATE INDEX IF NOT EXISTS idx_storage_owners_time ON storage_owners(timestamp);
CREATE INDEX IF NOT EXISTS idx_storage_owners_read ON storage_owners(server, path, kind, timestamp);
CREATE TABLE IF NOT EXISTS storage_datasets (
    timestamp TEXT NOT NULL,
    server TEXT NOT NULL,
    path TEXT,
    dataset TEXT NOT NULL,
    mountpoint TEXT,
    used_bytes INTEGER,
    available_bytes INTEGER,
    quota_bytes INTEGER,
    refquota_bytes INTEGER,
    referenced_bytes INTEGER,
    logical_bytes INTEGER,
    snapshot_bytes INTEGER
);
CREATE INDEX IF NOT EXISTS idx_storage_datasets ON storage_datasets(server, path, timestamp);
CREATE TABLE IF NOT EXISTS storage_tops (
    scanned_at TEXT NOT NULL,
    server TEXT NOT NULL,
    path TEXT NOT NULL,
    top TEXT NOT NULL,
    top_uid INTEGER,
    top_owner TEXT,
    bytes INTEGER,
    files INTEGER,
    newest TEXT,
    older1_bytes INTEGER,
    older2_bytes INTEGER,
    age1_days INTEGER,
    age2_days INTEGER,
    seconds INTEGER,
    complete INTEGER,
    denied INTEGER,
    why_short TEXT,
    stands INTEGER,
    fingerprint TEXT
);
CREATE INDEX IF NOT EXISTS idx_storage_tops ON storage_tops(server, path, top, scanned_at);
CREATE TABLE IF NOT EXISTS storage_folders (
    scanned_at TEXT NOT NULL,
    server TEXT NOT NULL,
    path TEXT NOT NULL,
    top TEXT NOT NULL,
    top_uid INTEGER,
    top_owner TEXT,
    folder TEXT NOT NULL,
    owner_uid INTEGER,
    owner TEXT,
    bytes INTEGER,
    files INTEGER,
    newest TEXT,
    older1_bytes INTEGER,
    older2_bytes INTEGER,
    age1_days INTEGER,
    age2_days INTEGER,
    complete INTEGER,
    fingerprint TEXT
);
CREATE INDEX IF NOT EXISTS idx_storage_folders ON storage_folders(server, path, top);
-- The repeated files in each top folder (1.96.0, nomad-repeats.py's
-- repeats.json): files whose every byte is another's, within one person's
-- folder; extra_bytes is what all but one of each group take.
CREATE TABLE IF NOT EXISTS storage_repeats (
    measured_at TEXT NOT NULL,
    server TEXT NOT NULL,
    path TEXT NOT NULL,
    top TEXT NOT NULL,
    top_uid INTEGER,
    top_owner TEXT,
    groups INTEGER,
    extra_files INTEGER,
    extra_bytes INTEGER,
    files INTEGER,
    bytes INTEGER,
    read_bytes INTEGER,
    complete INTEGER,
    why TEXT,
    sharing INTEGER,
    min_size INTEGER,
    script TEXT,
    out_dir TEXT,
    python TEXT
);
CREATE INDEX IF NOT EXISTS idx_storage_repeats ON storage_repeats(server, path, top, measured_at);
-- Copies of one server compared file by file (1.97.0, nomad-copycheck.py's
-- lists: no names): for each copy, how many of its files the other copies
-- have too (same path and size), have with another size, have older, or
-- don't have at all (only_*: what would be lost with it). Counts only.
CREATE TABLE IF NOT EXISTS storage_copy_checks (
    checked_at TEXT NOT NULL,
    server TEXT NOT NULL,
    path TEXT NOT NULL,
    copy_of TEXT,
    listed_at TEXT,
    compared_with TEXT,
    files INTEGER,
    bytes INTEGER,
    tops INTEGER,
    same_files INTEGER,
    same_bytes INTEGER,
    other_size_files INTEGER,
    other_size_bytes INTEGER,
    newer_files INTEGER,
    newer_bytes INTEGER,
    only_files INTEGER,
    only_bytes INTEGER,
    only_tops INTEGER,
    unreadable INTEGER,
    script TEXT,
    python TEXT,
    key_file TEXT,
    list_file TEXT
);
CREATE INDEX IF NOT EXISTS idx_storage_copy_checks ON storage_copy_checks(server, path, checked_at);
"""


def parse_repeats(text: str) -> dict:
    """repeats.json (nomad-repeats.py): checked, its figures as numbers."""
    try:
        doc = json.loads(text)
    except ValueError:
        raise ValueError("not JSON") from None
    if not isinstance(doc, dict) or doc.get("nomad_repeats") != 1:
        raise ValueError("not a nomad-repeats file (version 1)")
    if not isinstance(doc.get("started"), str) or not isinstance(doc.get("places"), list):
        raise ValueError("no start time or places")
    places = []
    for p in doc["places"]:
        if not isinstance(p, dict) or not isinstance(p.get("path"), str) or not p["path"].startswith("/"):
            raise ValueError("a place without its path")
        tops = []
        for t in p.get("tops") or []:
            if not isinstance(t, dict) or not isinstance(t.get("top"), str) or "/" in t["top"]:
                raise ValueError("a top folder without its name")
            row = {"top": t["top"], "complete": bool(t.get("complete")),
                   "why": str(t["why"])[:200] if t.get("why") else None}
            for k in ("uid", "groups", "extra_files", "extra_bytes", "files", "bytes", "read_bytes"):
                v = t.get(k)
                row[k] = int(v) if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None
            tops.append(row)
        places.append({"path": p["path"], "tops": tops,
                       # 1.97.2: each place says whether its filesystem shares blocks
                       "sharing": bool(p["sharing"]) if isinstance(p.get("sharing"), bool) else None})
    def where(k):                          # 1.97.0: an absolute path of plain characters, or nothing
        v = doc.get(k)
        return v if isinstance(v, str) and v.startswith("/") and not any(c in v for c in _PATH_BAD) else None
    return {"started": doc["started"], "finished": doc.get("finished") if isinstance(doc.get("finished"), str) else None,
            "sharing": bool(doc.get("sharing")), "min_size": doc.get("min_size") if isinstance(doc.get("min_size"), int)
            else None, "places": places, "script": where("script"), "out": where("out"), "python": where("python")}


def _iso(epoch: int | None) -> str | None:
    if not epoch:
        return None
    try:
        return datetime.fromtimestamp(int(epoch)).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return None


# storage_reports' columns since 1.16.0, added to a table made before them.
REPORT_COLUMNS = (("copies", "TEXT"), ("nested", "TEXT"), ("scan_as", "TEXT"), ("carried", "INTEGER"),
                  ("not_measured", "TEXT"), ("contains", "TEXT"), ("naming", "TEXT"),
                  ("short_tops", "INTEGER"), ("fingerprints", "TEXT"), ("reached_as", "TEXT"))

_PATH_BAD = "\n\0'\"$`\\!"


def _floor(v) -> int | None:
    """An account_floor: a whole number, 0 or more."""
    if isinstance(v, bool) or not isinstance(v, int) or v < 0:
        return None
    return v


def _copies_from(server: str, v) -> tuple[dict[str, str], str | None]:
    """copies = {"/its/path" = "OTHER:/other/path"} (or just "OTHER": the
    same path there): its paths that hold copies of another server's."""
    if v is None:
        return {}, None
    if not isinstance(v, dict):
        return {}, f"{server}: copies is a table, {{\"/its/path\" = \"OTHER:/path\"}}"
    out = {}
    for path, of in v.items():
        path = str(path)
        if not path.startswith("/") or any(c in path for c in _PATH_BAD):
            return {}, f"{server}: copies: {path!r} isn't an absolute path without quotes"
        of = str(of) if isinstance(of, str) else ""
        other, _, opath = of.partition(":")
        if not HOST_RE.match(other) or (opath and (not opath.startswith("/")
                                                   or any(c in opath for c in _PATH_BAD))):
            return {}, f"{server}: copies: {of!r} isn't a server, or SERVER:/path"
        out[path.rstrip("/") or "/"] = f"{other}:{opath.rstrip('/') or '/'}" if opath else other
    return out, None


def sources_from(config: dict) -> tuple[list[dict], list[str]]:
    """The sources to read, and what was left out and why."""
    out, problems, names = [], [], set()
    floor0 = _floor(config.get("account_floor", ACCOUNT_FLOOR))
    if floor0 is None:
        problems.append(f"account_floor {config.get('account_floor')!r} isn't a number of 0 or more: "
                        f"{ACCOUNT_FLOOR} is used")
        floor0 = ACCOUNT_FLOOR
    for i, s in enumerate(config.get("sources") or []):
        if not isinstance(s, dict):
            problems.append(f"sources[{i}]: a table (server, host, dir)")
            continue
        server = str(s.get("server") or s.get("host") or "").strip()
        host = s.get("host")
        d = str(s.get("dir") or "/var/lib/nomad-storage")
        if not server or not HOST_RE.match(server):
            problems.append(f"sources[{i}]: server is a name like fs1")
            continue
        if host is not None and not HOST_RE.match(str(host)):
            problems.append(f"{server}: host {host!r} isn't a host name")
            continue
        dirs = {m: str(s.get(f"{m}_dir") or d) for m in ("usage", "scan")}
        dirs["repeats"] = str(s.get("repeats_dir") or dirs["scan"])
        bad = [x for x in (d, *dirs.values()) if not x.startswith("/") or any(c in x for c in _PATH_BAD)]
        if bad:
            problems.append(f"{server}: dir {bad[0]!r} isn't an absolute path without quotes")
            continue
        if server in names:
            problems.append(f"{server}: listed twice")
            continue
        copy_of = s.get("copy_of")
        if copy_of is not None and not HOST_RE.match(str(copy_of)):
            problems.append(f"{server}: copy_of {copy_of!r} isn't a server name")
            continue
        same = s.get("same_accounts")
        if same is not None and not isinstance(same, bool):
            problems.append(f"{server}: same_accounts is true or false")
            continue
        floor = _floor(s.get("account_floor", floor0))
        if floor is None:
            problems.append(f"{server}: account_floor is a number of 0 or more (as 1000)")
            continue
        copies, why = _copies_from(server, s.get("copies"))
        if why:
            problems.append(why)
            continue
        names.add(server)
        user = s.get("ssh_user")
        # How owners given as numbers are named: the files of this machine
        # (no host) as it knows them; a server sharing its accounts, those at
        # or above the floor; any other server's never (its numbers may be
        # other people here).
        naming = "local" if not host and same is not False else "same" if same else "none"
        out.append({"server": server, "host": str(host) if host else None, "dir": d.rstrip("/") or "/",
                    "dirs": {m: x.rstrip("/") or "/" for m, x in dirs.items()},
                    "ssh_user": str(user) if user else None,
                    "copy_of": str(copy_of) if copy_of else None, "same_accounts": bool(same),
                    "names": naming, "account_floor": floor, "copies": copies})
    return out, problems


# Each file the collector reads, by its kind (1.96.0: repeats.json, from
# nomad-repeats.py, beside scan.txt unless repeats_dir says otherwise).
REPORT_FILES = {"usage": "usage.txt", "scan": "scan.txt", "repeats": "repeats.json", "copies": "copies.json"}


def split_files(output: str) -> dict[str, str]:
    """{usage|scan: text} from the fetch's output."""
    files, cur, buf = {}, None, []
    for line in output.split("\n"):
        line += "\n"
        if line.startswith(MARK + " "):
            if cur:
                files[cur] = "".join(buf)
            cur, buf = line.split(" ", 1)[1].strip(), []
        elif cur is not None:
            buf.append(line)
    if cur:
        files[cur] = "".join(buf)
    return files


def fetch_command(d: str | dict) -> str:
    """One command that prints both files, each after a mark line; a file
    that is there but can't be read (this account not in the script's -g
    group) says so, rather than looking like one not written yet."""
    dirs = d if isinstance(d, dict) else {"usage": d, "scan": d}
    parts = []
    for m in ("usage", "scan", "repeats", "copies"):
        if m not in dirs and m not in ("repeats", "copies"):
            continue
        f = shlex.quote((dirs.get(m) or dirs["scan"]) + "/" + REPORT_FILES[m])
        parts.append(f"echo '{MARK} {m}'; if [ -e {f} ]; then cat {f} 2>/dev/null || echo '{UNREADABLE}'; fi")
    return "sh -c " + shlex.quote("; ".join(parts))


class StorageUseCollector(BaseCollector):
    name = "storage_use"
    description = "Who uses each storage server's space (files from nomad-storage.sh)"
    default_interval = 3600

    def __init__(self, config: dict[str, Any], db_path):
        super().__init__(config, db_path)
        self.sources, self.problems = sources_from(self.config)
        self.every = timedelta(minutes=float(self.config.get("every_minutes", 60) or 60))
        self.keep = timedelta(days=float(self.config.get("keep_days", 30) or 30))
        self.timeout = max(5, int(self.config.get("timeout", 30) or 30))
        self._max_retries = 1
        self._names: dict[int, str | None] = {}

    # -- reading ------------------------------------------------------------------

    def _last(self, conn) -> dict[tuple[str, str], str]:
        return {(s, m): t for s, m, t in conn.execute(
            "SELECT server, mode, MAX(started) FROM storage_reports GROUP BY server, mode")}

    @staticmethod
    def _working_state(conn) -> None:
        """storage_reads is this collector's own (not synced): columns added
        since 1.16.0 are added here."""
        conn.executescript(SCHEMA)
        cols = {r[1] for r in conn.execute("PRAGMA table_info(storage_reads)")}
        if "found" not in cols:
            conn.execute("ALTER TABLE storage_reads ADD COLUMN found INTEGER")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(storage_reports)")}
        for col, kind in REPORT_COLUMNS:
            if col not in cols:
                conn.execute(f"ALTER TABLE storage_reports ADD COLUMN {col} {kind}")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(storage_tops)")}
        for col, kind in (("why_short", "TEXT"), ("stands", "INTEGER"), ("fingerprint", "TEXT")):
            if col not in cols:
                conn.execute(f"ALTER TABLE storage_tops ADD COLUMN {col} {kind}")
        # 1.91.0: each folder's file-list fingerprint.
        if "fingerprint" not in {r[1] for r in conn.execute("PRAGMA table_info(storage_folders)")}:
            conn.execute("ALTER TABLE storage_folders ADD COLUMN fingerprint TEXT")
        # 1.97.0: where the repeats scan ran from (the plan's by-hand steps).
        cols = {r[1] for r in conn.execute("PRAGMA table_info(storage_repeats)")}
        for col in ("script", "out_dir", "python"):
            if col not in cols:
                conn.execute(f"ALTER TABLE storage_repeats ADD COLUMN {col} TEXT")
        # 1.97.0: a ZFS dataset's data before compression, and what its snapshots keep.
        cols = {r[1] for r in conn.execute("PRAGMA table_info(storage_datasets)")}
        for col in ("logical_bytes", "snapshot_bytes"):
            if col not in cols:
                conn.execute(f"ALTER TABLE storage_datasets ADD COLUMN {col} INTEGER")

    def _read_recently(self, conn, server: str) -> bool:
        # A read that found no file at all (the script not run there yet)
        # doesn't hold back the next one.
        row = conn.execute("SELECT MAX(read_at) FROM storage_reads WHERE server = ? "
                           "AND (found IS NULL OR found > 0)", (server,)).fetchone()
        if not row or not row[0]:
            return False
        try:
            t = datetime.fromisoformat(row[0])
        except ValueError:
            return False
        return timedelta(0) <= datetime.now() - t < self.every - timedelta(seconds=30)

    def _fetch(self, src: dict) -> dict[str, str]:
        if not src["host"]:
            out = {}
            for mode in ("usage", "scan", "repeats", "copies"):
                p = Path(src["dirs"].get(mode) or src["dirs"]["scan"]) / REPORT_FILES[mode]
                try:
                    out[mode] = p.read_text(encoding="utf-8", errors="replace")
                except FileNotFoundError:
                    continue
                except PermissionError:
                    out[mode] = UNREADABLE + "\n"
                except OSError as e:
                    raise CollectionError(f"{p}: {e.strerror or e}") from None
            return out
        ssh = find_tool("ssh")
        if not ssh:
            raise CollectionError("ssh not found")
        argv = [ssh, "-n", "-T", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={self.timeout}"]
        if src["ssh_user"]:
            argv += ["-l", src["ssh_user"]]
        argv += ["--", src["host"], fetch_command(src["dirs"])]
        try:
            r = subprocess.run(argv, capture_output=True, text=True, errors="replace",
                               timeout=self.timeout + 60)
        except subprocess.TimeoutExpired:
            raise CollectionError(f"{src['host']} didn't answer in time") from None
        if r.returncode != 0 and MARK not in r.stdout:
            why = (r.stderr.strip().splitlines() or ["no answer"])[-1][:160]
            raise CollectionError(f"{src['host']}: {why}")
        return split_files(r.stdout)

    @staticmethod
    def _naming(src: dict) -> tuple[str, int]:
        """(local|same|none, the floor) for a source or a record of one."""
        naming = src.get("names") or ("same" if src.get("same_accounts") else "none")
        floor = _floor(src.get("account_floor", ACCOUNT_FLOOR))
        return naming, ACCOUNT_FLOOR if floor is None else floor

    @staticmethod
    def _may_name(number: int, naming: str, floor: int) -> bool:
        return naming == "local" or (naming == "same" and number >= floor)

    def _name_of(self, kind: str, name: str, naming: str = "same", floor: int = ACCOUNT_FLOOR) -> str:
        """An owner the storage server gave only as a number: named as this
        machine knows it when it may be (_may_name: this machine's own files,
        or a server sharing its accounts and a number at or above the floor;
        it often has the directory the server lacks), else left a number (an
        account that no longer exists anywhere here, or one of the server's
        own)."""
        if not name.isdigit() or not self._may_name(int(name), naming, floor):
            return name
        if kind == "user":
            return self._owner(int(name)) or name
        if kind == "group":
            try:
                return grp.getgrgid(int(name)).gr_name
            except (KeyError, OverflowError, ValueError):
                return name
        return name

    def _uid_name(self, uid: int | None, naming: str, floor: int) -> str | None:
        """A scan's owner (a uid) as this machine names it, when it may be."""
        if uid is None or not self._may_name(uid, naming, floor):
            return None
        return self._owner(uid)

    def _owner(self, uid: int | None) -> str | None:
        if uid is None:
            return None
        if uid not in self._names:
            try:
                self._names[uid] = pwd.getpwuid(uid).pw_name
            except (KeyError, OverflowError, ValueError):
                self._names[uid] = None
        return self._names[uid]

    def collect(self) -> list[dict[str, Any]]:
        if not self.sources:
            self.note = "; ".join(self.problems) or "no sources ([collectors.storage_use] sources)"
            return []
        records, notes, failed = [], list(self.problems), 0
        with self.get_db_connection() as conn:
            self._working_state(conn)
            last = self._last(conn)
            last_repeats = dict(conn.execute("SELECT server, MAX(measured_at) FROM storage_repeats GROUP BY server"))
            due = [s for s in self.sources if not self._read_recently(conn, s["server"])]
        if not due:
            self.note = f"read within the last {self.every.total_seconds() / 60:.0f} minutes"
            return []
        now = datetime.now().isoformat(timespec="seconds")
        changed_lists = False
        for src in due:
            server = src["server"]
            try:
                files = self._fetch(src)
            except CollectionError as e:
                failed += 1
                notes.append(f"{server}: {e}")
                records.append({"type": "storage_read", "server": server, "read_at": now, "note": str(e)})
                continue
            said = []
            found = 0
            rep_text = files.get("repeats")
            if rep_text and rep_text.strip() and rep_text.strip() != UNREADABLE:
                try:
                    doc = parse_repeats(rep_text)
                except ValueError as e:
                    said.append(f"repeats.json: {e}")
                else:
                    when = doc["finished"] or doc["started"]
                    if not last_repeats.get(server) or when > last_repeats[server]:
                        records.append({"type": "storage_repeats", "server": server, "doc": doc,
                                        "names": src.get("names"), "same_accounts": src.get("same_accounts", False),
                                        "account_floor": src.get("account_floor")})
                        said.append(f"repeats of {doc['started'][:16].replace('T', ' ')}")
            cc = files.get("copies")
            if cc and cc.strip() and cc.strip() != UNREADABLE:
                try:
                    got = self._copy_lists(src, cc)
                except (ValueError, CollectionError, OSError) as e:
                    said.append(f"copies.json: {e}")
                else:
                    if got:
                        changed_lists = True
                        said.append(f"{got} new copy list(s)")
            for mode in ("usage", "scan"):
                text = files.get(mode)
                if not text or not text.strip():
                    said.append(f"no {mode}.txt yet")
                    continue
                found += 1
                if text.strip() == UNREADABLE:
                    said.append(f"{mode}.txt is there but this account can't read it "
                                "(is it in the group given to the script's -g?)")
                    continue
                try:
                    rep = parse(text)
                except ReportError as e:
                    said.append(f"{mode}.txt: {e}")
                    continue
                if rep.mode != mode:
                    said.append(f"{mode}.txt is a {rep.mode} file")
                    continue
                started = _iso(rep.started)
                if started is None or (last.get((server, mode)) and started <= last[(server, mode)]):
                    continue                     # stored already
                records.append({"type": "storage_report", "server": server, "read_at": now,
                                "report": rep, "copy_of": src.get("copy_of"),
                                # 1.98.1: where it was read from and as whom, for reached_as (1.97.3 kept none)
                                "host": src.get("host"), "ssh_user": src.get("ssh_user"),
                                "same_accounts": src.get("same_accounts", False),
                                "names": src.get("names"), "account_floor": src.get("account_floor"),
                                "copies": src.get("copies") or {}})
                said.append(f"{mode} of {started[:16].replace('T', ' ')}")
            records.append({"type": "storage_read", "server": server, "read_at": now,
                            "note": "; ".join(said) or None, "found": found})
            if said:
                notes.append(f"{server}: " + ", ".join(said))
        if changed_lists:
            try:
                checks = self._compare_copies(now)
            except (OSError, ValueError) as e:
                notes.append(f"copies not compared: {e}")
            else:
                records += checks
                if checks:
                    notes.append(f"{len(checks)} copies compared file by file")
        if failed and failed == len(due):
            raise CollectionError("; ".join(notes))
        self.note = "; ".join(notes) or None
        return records

    # -- copies compared (1.97.0) -------------------------------------------------

    def _lists_dir(self) -> Path:
        d = Path(self.db_path).parent / "copy-lists"
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
        return d

    @staticmethod
    def _copy_what(src: dict, place: str) -> str | None:
        """What a place of this source holds copies of ("SERVER" or
        "SERVER:/path"), as its settings say; None when it holds none."""
        what = (src.get("copies") or {}).get(place)
        return str(what) if what else (str(src["copy_of"]) if src.get("copy_of") else None)

    def _copy_lists(self, src: dict, text: str) -> int:
        """copies.json read: each list of a place that holds copies fetched
        when it is new (its sha256 says), kept here with what it is. How
        many were new."""
        from nomad.storage import copy_compare as CC
        doc = CC.parse_index(text)
        d = self._lists_dir()
        new = 0
        for p in doc["places"]:
            what = self._copy_what(src, p["place"])
            if not what:
                continue                 # not a copy: nothing to compare it with
            stem = hashlib.sha256(f"{src['server']}\0{p['place']}".encode()).hexdigest()[:24]
            meta_path, list_path = d / f"{stem}.json", d / f"{stem}.list"
            try:
                old = json.loads(meta_path.read_text())
            except (OSError, ValueError):
                old = {}
            if old.get("sha256") == p["sha256"] and list_path.exists():
                continue
            tmp = d / f"{stem}.list.part"
            self._fetch_file(src, (src["dirs"].get("copies") or src["dirs"]["scan"]) + "/" + p["file"], tmp)
            if CC.sha256_of(tmp) != p["sha256"]:
                tmp.unlink(missing_ok=True)
                raise ValueError(f"{p['file']} changed while it was read; next time")
            os.replace(tmp, list_path)
            meta = {"server": src["server"], "place": p["place"], "copy_of": what, "key_id": doc["key_id"],
                    **{k: p.get(k) for k in ("sha256", "files", "bytes", "tops", "unreadable", "started", "finished")},
                    "script": doc.get("script"), "python": doc.get("python"), "key_file": doc.get("key_file"),
                    "list_file": ((doc.get("out") or src["dirs"]["scan"]).rstrip("/") + "/" + p["file"]),
                    "compared": False}
            meta_path.write_text(json.dumps(meta))
            new += 1
        return new

    def _fetch_file(self, src: dict, remote: str, to: Path) -> None:
        """One of the server's files, byte for byte, into to (mode 600)."""
        if not src["host"]:
            with open(remote, "rb") as a, open(to, "wb") as b:
                shutil.copyfileobj(a, b, 1 << 20)
            os.chmod(to, 0o600)
            return
        ssh = find_tool("ssh")
        if not ssh:
            raise CollectionError("ssh not found")
        argv = [ssh, "-n", "-T", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={self.timeout}"]
        if src["ssh_user"]:
            argv += ["-l", src["ssh_user"]]
        argv += ["--", src["host"], "cat " + shlex.quote(remote)]
        fd = os.open(to, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "wb") as out:
                r = subprocess.run(argv, stdout=out, stderr=subprocess.PIPE, timeout=3600)
        except subprocess.TimeoutExpired:
            to.unlink(missing_ok=True)
            raise CollectionError(f"{src['host']}: a copy list took over an hour") from None
        if r.returncode != 0:
            to.unlink(missing_ok=True)
            why = (r.stderr.decode(errors="replace").strip().splitlines() or ["no answer"])[-1][:160]
            raise CollectionError(f"{src['host']}: {why}")

    def _compare_copies(self, now: str) -> list[dict]:
        """Copies of the same thing (one server, or one of its paths), with
        lists made with the same key, compared file by file, when one of
        them is new. One record per copy."""
        from nomad.storage import copy_compare as CC
        d = self._lists_dir()
        groups: dict[tuple, list[dict]] = {}
        for meta_path in sorted(d.glob("*.json")):
            try:
                m = json.loads(meta_path.read_text())
            except (OSError, ValueError):
                continue
            lst = meta_path.with_suffix(".list")
            if not lst.exists() or not m.get("copy_of"):
                continue
            m["_list"], m["_meta"] = lst, meta_path
            groups.setdefault((m["copy_of"], m.get("key_id")), []).append(m)
        out = []
        for (_what, _key), members in sorted(groups.items()):
            if len(members) < 2 or all(m.get("compared") for m in members):
                continue
            counts = CC.compare([m["_list"] for m in members])
            for m, c in zip(members, counts):
                others = [{"server": o["server"], "path": o["place"], "listed_at": o.get("finished")}
                          for o in members if o is not m]
                out.append({"type": "storage_copy_check", "checked_at": now, "server": m["server"],
                            "path": m["place"], "copy_of": m["copy_of"], "listed_at": m.get("finished"),
                            "compared_with": others, "unreadable": m.get("unreadable"),
                            "script": m.get("script"), "python": m.get("python"), "key_file": m.get("key_file"),
                            "list_file": m.get("list_file"), **c})
            for m in members:
                meta = {k: v for k, v in m.items() if not k.startswith("_")}
                meta["compared"] = True
                m["_meta"].write_text(json.dumps(meta))
        return out

    # -- storing ------------------------------------------------------------------

    def store(self, data: list[dict[str, Any]]) -> None:
        if not data:
            return
        self._names = {}             # a lookup that failed once (a directory hiccup) is tried again
        with self.get_db_connection() as conn:
            self._working_state(conn)
            failed: dict[str, list[str]] = {}
            for d in data:
                if d.get("type") == "storage_repeats":
                    self._store_repeats(conn, d)
                    continue
                if d.get("type") == "storage_copy_check":
                    self._store_copy_check(conn, d)
                    continue
                if d.get("type") != "storage_report":
                    continue
                # Each file on its own: one that can't be stored (figures no
                # filesystem has, a database error) is noted and skipped, and
                # the others go in.
                conn.execute("SAVEPOINT storage_report")
                try:
                    self._store_report(conn, d["server"], d["read_at"], d["report"], d)
                except (sqlite3.Error, ValueError, OverflowError, TypeError) as e:
                    conn.execute("ROLLBACK TO storage_report")
                    failed.setdefault(d["server"], []).append(f"{d['report'].mode}.txt not stored: {e}")
                    logger.warning("storage_use: %s %s.txt not stored: %s", d["server"], d["report"].mode, e)
                conn.execute("RELEASE storage_report")
            for d in data:
                if d.get("type") == "storage_read":
                    note = "; ".join(x for x in [d.get("note")] + failed.get(d["server"], []) if x) or None
                    conn.execute("INSERT INTO storage_reads (server, read_at, note, found) VALUES (?, ?, ?, ?)",
                                 (d["server"], d["read_at"], note, d.get("found")))
            conn.execute("DELETE FROM storage_reads WHERE read_at < ?",
                         ((datetime.now() - timedelta(days=7)).isoformat(),))
            self._thin(conn)
            conn.commit()

    def _store_repeats(self, conn, d: dict) -> None:
        """repeats.json's figures, one row per top folder; its owner named as
        the scan's are."""
        naming, floor = self._naming(d)
        doc = d["doc"]
        rows = []
        for place in doc["places"]:
            shares = place["sharing"] if place.get("sharing") is not None else doc.get("sharing")
            for t in place["tops"]:
                owner = self._uid_name(t.get("uid"), naming, floor) if t.get("uid") is not None else None
                rows.append((doc["finished"] or doc["started"], d["server"], place["path"], t["top"], t.get("uid"),
                             owner, t.get("groups"), t.get("extra_files"), t.get("extra_bytes"), t.get("files"),
                             t.get("bytes"), t.get("read_bytes"), int(bool(t.get("complete"))), t.get("why"),
                             int(bool(shares)), doc.get("min_size"), doc.get("script"), doc.get("out"),
                             doc.get("python")))
        conn.executemany(
            "INSERT INTO storage_repeats (measured_at, server, path, top, top_uid, top_owner, groups, extra_files, "
            "extra_bytes, files, bytes, read_bytes, complete, why, sharing, min_size, script, out_dir, python) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        # (not a storage_reports row: the views take a server's latest report
        # for its copies, and this file says nothing of them)
        # Each folder's last few measures are enough
        conn.execute("DELETE FROM storage_repeats WHERE server = ? AND measured_at < ? AND EXISTS ("
                     "SELECT 1 FROM storage_repeats n WHERE n.server = storage_repeats.server AND "
                     "n.path = storage_repeats.path AND n.top = storage_repeats.top AND n.measured_at > "
                     "storage_repeats.measured_at)", (d["server"], (datetime.now() - timedelta(days=90)).isoformat()))

    @staticmethod
    def _store_copy_check(conn, d: dict) -> None:
        cols = ("checked_at", "server", "path", "copy_of", "listed_at", "compared_with", "files", "bytes", "tops",
                "same_files", "same_bytes", "other_size_files", "other_size_bytes", "newer_files", "newer_bytes",
                "only_files", "only_bytes", "only_tops", "unreadable", "script", "python", "key_file", "list_file")
        row = dict(d, compared_with=json.dumps(d.get("compared_with") or []))
        conn.execute(f"INSERT INTO storage_copy_checks ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                     tuple(row.get(c) for c in cols))
        conn.execute("DELETE FROM storage_copy_checks WHERE checked_at < ?",
                     ((datetime.now() - timedelta(days=400)).isoformat(),))

    @staticmethod
    def _short(host: str | None) -> str:
        return str(host or "").split(".")[0].lower()

    def _store_report(self, conn, server: str, read_at: str, rep, src: dict | None = None) -> None:
        """One file; src: the source's settings (copy_of, copies, naming)."""
        src = src or {}
        naming, floor = self._naming(src)
        # Read here (no host) but written on another machine (a folder it
        # shares over NFS, say): its numbers are named as for a server that
        # shares this machine's accounts, from the floor up.
        if naming == "local" and rep.host and self._short(rep.host) != self._short(socket.gethostname()):
            naming = "same"
        started = _iso(rep.started)
        if started is None:
            raise ValueError("no start time")
        copies = src.get("copies") or {}
        nested = getattr(rep, "nested", None) or []
        contains = getattr(rep, "contains", None) or []
        not_measured = getattr(rep, "not_measured", None) or []
        conn.execute(
            "INSERT INTO storage_reports (server, mode, started, finished, host, os, version, read_at, "
            "paths, owners, tops, not_scanned, run_by, run_uid, copy_of, odd_names, unreadable, copies, "
            "nested, scan_as, carried, not_measured, contains, naming, short_tops, fingerprints, reached_as) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (server, rep.mode, started, _iso(rep.finished), rep.host, rep.os, rep.version, read_at,
             len(rep.paths), len(rep.owners), len(rep.tops), rep.not_scanned, rep.run_by, rep.run_uid,
             src.get("copy_of"), rep.odd_names, "\n".join(rep.unreadable) or None,
             json.dumps(copies, sort_keys=True) if copies else None,
             json.dumps([list(n) for n in nested]) if nested else None,
             getattr(rep, "scan_as", None), getattr(rep, "carried", None) if rep.mode == "scan" else None,
             json.dumps([list(n) for n in not_measured]) if not_measured else None,
             json.dumps([list(n) for n in contains]) if contains else None, naming,
             sum(1 for t in rep.tops if not t.complete) if rep.mode == "scan" else None,
             getattr(rep, "fingerprints", None),
             # 1.97.3: how this collector logs in to it ("root@nas1"), for the plan's by-hand steps
             (f"{src['ssh_user']}@{src['host']}" if src.get("ssh_user") else src["host"]) if src.get("host") else None))
        if rep.mode == "usage":
            conn.executemany(
                "INSERT INTO storage_paths (timestamp, server, path, fs, dataset, mount, total_bytes, "
                "used_bytes, available_bytes, accounting, note, covers, errors) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(started, server, p.path, p.fs, p.dataset, p.mount, p.total_bytes, p.used_bytes,
                  p.available_bytes, int(p.accounting), p.note, p.covers,
                  "; ".join(p.errors) or None) for p in rep.paths])
            conn.executemany(
                "INSERT INTO storage_owners (timestamp, server, path, dataset, kind, name, used_bytes, "
                "soft_bytes, hard_bytes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(started, server, o.path, o.dataset, o.kind,
                  self._name_of(o.kind, o.name, naming, floor), o.used_bytes,
                  o.soft_bytes, o.hard_bytes) for o in rep.owners])
            conn.executemany(
                "INSERT INTO storage_datasets (timestamp, server, path, dataset, mountpoint, used_bytes, "
                "available_bytes, quota_bytes, refquota_bytes, referenced_bytes, logical_bytes, snapshot_bytes) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(started, server, x.path, x.name, x.mountpoint, x.used_bytes, x.available_bytes,
                  x.quota_bytes, x.refquota_bytes, x.referenced_bytes, x.logical_bytes, x.snapshot_bytes)
                 for x in rep.datasets])
            return
        # Top folders gone from a path (a departed account's home, removed):
        # their figures go too. Not when the path listed nothing at all (not
        # mounted that night, say) or couldn't be listed: that is no news of
        # any folder.
        # A path given twice (the same folder by another name, which an
        # older script scanned as a path of its own): its figures go, the
        # other name has them.
        kept = set(rep.present) | set(rep.unreadable) | {o for _p, _n, o in nested}
        for path, name, _other in nested:
            if not name and path not in kept:
                for table in ("storage_folders", "storage_tops"):
                    conn.execute(f"DELETE FROM {table} WHERE server = ? AND path = ?", (server, path))
        for path, names in rep.present.items():
            if not names or path in rep.unreadable:
                continue
            keep = set(names)
            for table in ("storage_folders", "storage_tops"):
                gone = [t for (t,) in conn.execute(
                    f"SELECT DISTINCT top FROM {table} WHERE server = ? AND path = ?", (server, path))
                    if t not in keep]
                conn.executemany(f"DELETE FROM {table} WHERE server = ? AND path = ? AND top = ?",
                                 [(server, path, t) for t in gone])
        a1, a2 = rep.ages
        for t in rep.tops:
            when = _iso(t.scanned_at) or started
            owner = self._uid_name(t.owner_uid, naming, floor)
            fs = t.folders
            newest = max((f.newest or 0 for f in fs), default=0)
            total = sum(f.bytes for f in fs)
            # Which scan stands for the folder, decided here once (the views
            # read `stands`, storage_folders holds its folders): a whole one;
            # a short one, which is at least what is there, when it is no
            # smaller than the one standing (the largest of the latest whole
            # one and every short one since), when the folder has a new
            # owner (the old one's figure is no bound on the new one's; both
            # must be known), or, short because its owner can't read all of
            # it, when the one standing is SHORT_STANDS old (a folder that
            # keeps part of itself unreadable can't hold an old figure
            # forever: after that it shows what is read, still flagged
            # short). One stopped at the time budget is a partial walk that
            # says nothing of what it didn't reach: the larger one stands. So a
            # folder made unreadable to hide it keeps its figure for weeks;
            # one that grew is shown as it is now, flagged short.
            stands = True
            if not t.complete:
                row = conn.execute("SELECT COUNT(*), SUM(bytes), MAX(top_uid), MAX(scanned_at) FROM storage_folders "
                                   "WHERE server = ? AND path = ? AND top = ?", (server, t.path, t.name)).fetchone()
                try:
                    old = (t.why_short == "unreadable"
                           and datetime.fromisoformat(when) - datetime.fromisoformat(row[3]) >= SHORT_STANDS)
                except (TypeError, ValueError):
                    old = False
                new_owner = row[2] is not None and t.owner_uid is not None and row[2] != t.owner_uid
                stands = not row[0] or (row[1] or 0) <= total or new_owner or old
            cur = conn.execute(
                "INSERT INTO storage_tops (scanned_at, server, path, top, top_uid, top_owner, bytes, files, "
                "newest, older1_bytes, older2_bytes, age1_days, age2_days, seconds, complete, denied, why_short, "
                "stands, fingerprint) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (when, server, t.path, t.name, t.owner_uid, owner, total,
                 sum(f.files for f in fs), _iso(newest), sum(f.older1_bytes for f in fs),
                 sum(f.older2_bytes for f in fs), a1, a2, t.seconds, int(t.complete), t.denied, t.why_short,
                 int(stands), t.fingerprint if t.complete else None))
            if not stands:
                continue
            conn.execute("UPDATE storage_tops SET stands = 0 WHERE server = ? AND path = ? AND top = ? "
                         "AND stands = 1 AND rowid != ?", (server, t.path, t.name, cur.lastrowid))
            conn.execute("DELETE FROM storage_folders WHERE server = ? AND path = ? AND top = ?",
                         (server, t.path, t.name))
            conn.executemany(
                "INSERT INTO storage_folders (scanned_at, server, path, top, top_uid, top_owner, folder, "
                "owner_uid, owner, bytes, files, newest, older1_bytes, older2_bytes, age1_days, age2_days, "
                "complete, fingerprint) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [(when, server, t.path, t.name, t.owner_uid, owner, f.name, f.owner_uid,
                  self._uid_name(f.owner_uid, naming, floor), f.bytes, f.files, _iso(f.newest), f.older1_bytes,
                  f.older2_bytes, a1, a2, int(t.complete), f.fingerprint if t.complete else None) for f in fs])

    def _thin(self, conn) -> None:
        """Past keep_days, one reading a day: each path's first whole reading
        of the day (every owner and dataset in it, so a comparison with that
        day sees everyone), for the two weeks just past the line (those
        before were thinned already, if the collector hasn't been off for
        longer)."""
        cut = datetime.now() - self.keep
        lo = (cut - timedelta(days=14)).isoformat()
        hi = cut.isoformat()
        conn.execute("CREATE TEMP TABLE IF NOT EXISTS storage_keep (server TEXT, path TEXT, ts TEXT)")
        conn.execute("CREATE INDEX IF NOT EXISTS temp.storage_keep_i ON storage_keep(server, path, ts)")
        for table in ("storage_owners", "storage_paths", "storage_datasets"):
            conn.execute("DELETE FROM storage_keep")
            conn.execute(
                f"INSERT INTO storage_keep SELECT server, path, MIN(timestamp) FROM {table} "
                f"WHERE timestamp >= ? AND timestamp < ? GROUP BY server, path, substr(timestamp, 1, 10)",
                (lo, hi))
            conn.execute(
                f"DELETE FROM {table} WHERE timestamp >= ? AND timestamp < ? AND NOT EXISTS ("
                f"SELECT 1 FROM storage_keep k WHERE k.server = {table}.server AND k.path IS {table}.path "
                f"AND k.ts = {table}.timestamp)", (lo, hi))
        self._thin_tops(conn, cut)

    @staticmethod
    def _thin_tops(conn, cut: datetime) -> None:
        """storage_tops, one row per scan of a top folder (a night's, for
        every folder scanned that night), past keep_days: one a week per top
        folder, the latest finished scan of that week (else the latest), so
        a folder's history stays readable week by week and its latest
        finished scan, which stands for it, is never dropped. Five weeks
        just past the line each time, from a Monday (those before were thinned
        already)."""
        lo = cut - timedelta(days=35)
        lo = (lo - timedelta(days=lo.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
        best: dict[tuple, tuple] = {}
        seen = []
        stands = "stands" if "stands" in {r[1] for r in conn.execute("PRAGMA table_info(storage_tops)")} \
            else "NULL"
        for rid, server, path, top, complete, when, standing in conn.execute(
                f"SELECT rowid, server, path, top, COALESCE(complete, 0), scanned_at, {stands} FROM storage_tops "
                "WHERE scanned_at >= ? AND scanned_at < ?", (lo.isoformat(), cut.isoformat())).fetchall():
            if standing:
                continue                       # the scan that stands for its folder: kept
            try:
                week = datetime.fromisoformat(when).isocalendar()[:2]
            except (TypeError, ValueError):
                continue                       # not a time: left alone
            seen.append(rid)
            key = (server, path, top, week)
            cur = best.get(key)
            if cur is None or (complete, when) > (cur[1], cur[2]):
                best[key] = (rid, complete, when)
        keep = {v[0] for v in best.values()}
        conn.executemany("DELETE FROM storage_tops WHERE rowid = ?", [(r,) for r in seen if r not in keep])
