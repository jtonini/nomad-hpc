"""1.92.0: a nightly rsync copy of whole places, read from its logs (counts
only: never the file names rsync -v lists), each night said in its own
words, a PI's lines on the place it copies marked "copied nightly"; and a
line with no backup known says where the same files are found instead, or
"no copy known"."""
import json
import os
import sqlite3
import time

import pytest

from nomad.collectors import backup_results as br
from nomad.collectors.storage_use import SCHEMA as STORAGE
from nomad.storage import backups, lab_view

GB = 10**9
HOME = "--- Job: /mnt/pool/home/ ---"
SCRATCH = "--- Job: /mnt/pool/scratch/ ---"


def _stats(files="1,234,567", reg="1,000,000", sent="10", size="59.98T", moved="12.34G"):
    return [f"Number of files: {files} (reg: {reg}, dir: 234,567)",
            "Number of created files: 12 (reg: 10, dir: 2)",
            "Number of deleted files: 0",
            f"Number of regular files transferred: {sent}",
            f"Total file size: {size} bytes",
            f"Total transferred file size: {moved} bytes",
            "Literal data: 12.34G bytes",
            "",
            "sent 12.35G bytes  received 1.23M bytes  1.23M bytes/sec",
            f"total size is {size}  speedup is 4,856.12"]


def _log(*parts):
    lines = ["===========================================================",
             "Backup run started: Wed Dec 23 02:00:01 EST 2026", "==========="]
    for p in parts:
        lines += p
    lines += ["", "Overall exit code: 0"]
    return "\n".join(lines) + "\n"


def _job(marker, body, rc=None):
    out = ["", marker, "Start: Wed Dec 23 02:00:01 EST 2026", "sending incremental file list",
           "ann/thesis/ch1.tex", "bob/run7/out.log"] + body
    if rc is not None:
        out.append(f"WARNING: rsync exited {rc} for {marker.split()[2]}")
    return out + ["End: Wed Dec 23 02:20:00 EST 2026"]


def test_each_jobs_part_counts_only():
    text = _log(_job(HOME, _stats()), _job(SCRATCH, _stats(sent="0", moved="0", size="14.94T")))
    home = br.parse_rsync(text.splitlines(), HOME, [SCRATCH])
    assert home == {"summary": True, "files": 1_000_000, "sent": 10, "bytes": 12_340_000_000, "failed": 0, "rc": 0,
                    "no_room": False, "found": True, "why": None}
    scratch = br.parse_rsync(text.splitlines(), SCRATCH, [HOME])
    assert scratch["summary"] and scratch["sent"] == 0 and scratch["bytes"] == 0
    assert br.judge_rsync(home) == (True, None)
    assert br.parse_rsync(text.splitlines(), "--- Job: /elsewhere/ ---") is None
    assert not any("ann/" in str(v) for v in home.values())        # the names rsync lists are never kept


def test_no_room_files_not_copied_and_a_copy_that_never_ran():
    full = _job(SCRATCH, ['rsync: [receiver] write failed on "/mnt/pool/scratch/x": No space left on device (28)']
                + _stats() + ["rsync error: error in file IO (code 11) at receiver.c(381) [receiver=3.2.7]"], rc=11)
    got = br.parse_rsync(_log(full).splitlines(), SCRATCH)
    assert got["no_room"] and got["rc"] == 11 and got["failed"] == 1
    assert br.judge_rsync(got) == (False, "no room left where it copies to")
    some = _job(HOME, ['rsync: [sender] send_files failed to open "a": Permission denied (13)'] + _stats()
                + ["rsync error: some files/attrs were not transferred (see previous errors) (code 23) at main.c(1338)"],
                rc=23)
    assert br.judge_rsync(br.parse_rsync(_log(some).splitlines(), HOME)) == (False, "1 file not copied")
    vanished = _job(HOME, _stats() + ["rsync warning: some files vanished before they could be transferred (code 24)"])
    assert br.judge_rsync(br.parse_rsync(_log(vanished).splitlines(), HOME)) == (True, None)
    # The first copy couldn't log in: nothing of rsync's, then the next job's summary, which is not its own.
    never = _log(_job(HOME, ["ssh: connect to host nas1 port 22: Connection timed out"], rc=255),
                 _job(SCRATCH, _stats()))
    got = br.parse_rsync(never.splitlines(), HOME, [SCRATCH])
    assert not got["summary"] and got["rc"] == 255
    assert br.judge_rsync(got) == (False, "the copy stopped: rsync exited 255")
    assert br.parse_rsync(never.splitlines(), SCRATCH, [HOME])["summary"]


def _systems(tmp_path):
    cfg = {"systems": [
        {"name": "nas2: shared home", "format": "rsync", "results": str(tmp_path / "logs" / "backup-*.log"),
         "job": HOME, "on": "nas1:/mnt/pool/home"},
        {"name": "nas2: scratch", "format": "rsync", "results": str(tmp_path / "logs" / "backup-*.log"),
         "job": SCRATCH, "on": "nas1:/mnt/pool/scratch", "late_hours": 30}]}
    return cfg


def test_the_settings():
    got, problems = br.systems_from({"systems": [
        {"name": "a", "format": "rsync", "results": "/l/b-*.log", "job": "--- Job: /x/ ---", "on": "s:/x/"},
        {"name": "b", "format": "rsync", "results": "/l/b-*.log", "job": "--- Job: /y/ ---"},
        {"name": "c", "format": "rsync", "results": "/l/{user}.log", "job": "j"},
        {"name": "d", "format": "rsync", "results": "/l/b-*.log"}]})
    assert [s["name"] for s in got] == ["a", "b"]
    assert got[0]["covers"] == ["/x"] and got[1]["covers"] == []
    assert got[0]["others"] == ["--- Job: /y/ ---"] and got[1]["others"] == ["--- Job: /x/ ---"]
    assert any("c: results" in p for p in problems) and any("d: job" in p for p in problems)


def test_the_collector_keeps_one_result_a_night_and_reads_a_log_once(tmp_path, monkeypatch):
    logs = tmp_path / "logs"
    logs.mkdir()
    old = time.time() - 3 * 3600
    a = logs / "backup-20261222_020001.log"
    a.write_text(_log(_job(HOME, _stats()), _job(SCRATCH, ['rsync: write failed on "x": No space left on device (28)']
                                                  + _stats() + ["rsync error: error in file IO (code 11)"], rc=11)))
    os.utime(a, (old, old))
    b = logs / "backup-20261223_020001.log"                       # still being written: read later
    b.write_text(_log(_job(HOME, ["sending incremental file list"])))
    sent = []
    monkeypatch.setattr(br.BackupResultsCollector, "_send", lambda self, s, m, subj: sent.append(m))
    c = br.BackupResultsCollector(_systems(tmp_path), str(tmp_path / "n.db"))
    rows = c.collect()
    assert len(rows) == 2 and {r["system"] for r in rows} == {"nas2: shared home", "nas2: scratch"}
    c.store(rows)
    conn = sqlite3.connect(tmp_path / "n.db")
    got = {r[0]: r[1:] for r in conn.execute("SELECT system, user_name, ok, problem, uploaded, bytes FROM backup_results")}
    assert got["nas2: shared home"] == ("*", 1, None, 10, 12_340_000_000)
    assert got["nas2: scratch"][:3] == ("*", 0, "no room left where it copies to")
    assert len(sent) == 1 and "nas2: scratch copy of" in sent[0] and "no room left" in sent[0]
    assert c.collect() == []                                      # read once: not again every few minutes
    nights = backups.nights(conn, now=None)
    scratch = [n for n in nights if n["system"] == "nas2: scratch"][0]
    assert scratch["format"] == "rsync" and scratch["problems"][0]["user"] == "*"
    last = backups.last_night(conn, "nas2: scratch")
    assert last["problem"] == "no room left where it copies to" and not last["ok"] and last["people"] is None
    assert backups.last_night(conn, "nas2: shared home")["ok"]
    assert backups.latest(conn, ["*", "ann"]).get("ann") is None    # nobody's own line


@pytest.fixture
def lab(tmp_path):
    db = tmp_path / "lab.db"
    conn = sqlite3.connect(db)
    conn.executescript(STORAGE)
    br.BackupResultsCollector.migrate(conn)
    when = "2026-12-23T01:30:00"
    for server, copies in (("nas1", None),
                           ("nas2", {"/mnt/pool/home": "nas1:/mnt/pool/home"}),
                           ("cluster1", None)):
        conn.execute("INSERT INTO storage_reports (server, mode, started, copies) VALUES (?, 'scan', ?, ?)",
                     (server, when, json.dumps(copies) if copies else None))

    def top(server, path, name, owner, size, fp):
        conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, newest, "
                     "complete, stands, fingerprint) VALUES (?, ?, ?, ?, ?, ?, 100, '2026-12-01T00:00:00', 1, 1, ?)",
                     (when, server, path, name, owner, size, fp))
    top("nas1", "/mnt/pool/home", "ann", "ann", 5 * GB, "md5:" + "a" * 32)
    top("nas2", "/mnt/pool/home", "ann", "ann", 5 * GB, "md5:" + "a" * 32)
    top("nas1", "/mnt/pool/scratch", "bob", "bob", 3 * GB, "md5:" + "b" * 32)
    top("cluster1", "/home", "bob", "bob", 3 * GB, "md5:" + "b" * 32)
    top("nas1", "/mnt/pool/scratch", "cy", "cy", 2 * GB, "md5:" + "c" * 32)
    conn.execute("INSERT INTO backup_systems (system, covers, place, late_hours, host, seen_at, format) VALUES "
                 "('nas2: shared home', ?, 'nas1:/mnt/pool/home', 30, 'j', ?, 'rsync')",
                 (json.dumps(["/mnt/pool/home"]), when))
    finished = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 3600))
    conn.execute("INSERT INTO backup_results (system, user_name, finished_at, uploaded, bytes, failed, errors, summary, "
                 "ok, read_at, host) VALUES ('nas2: shared home', '*', ?, 10, 100, 0, 0, 1, 1, ?, 'j')",
                 (finished, finished))
    conn.commit()
    yield conn
    conn.close()


def test_a_pis_lines_say_copied_nightly_also_on_or_no_copy_known(lab):
    out = lab_view.overview(lab, None, {}, ["ann", "bob", "cy"], ["lab$"], [])
    rows = {(r["person"], r["server"], r["path"]): r for r in out["rows"]}
    ann = rows[("ann", "nas1", "/mnt/pool/home")]
    assert ann["backup"]["nightly"] and ann["backup"]["said"] == "nas2: shared home" and ann["backup"]["ok"]
    assert ann["also_in"] == [{"place": "nas2:/mnt/pool/home", "backup": True}]
    assert ("ann", "nas2", "/mnt/pool/home") not in rows     # the copy is no line of its own
    bob = rows[("bob", "nas1", "/mnt/pool/scratch")]
    assert bob["backup"] is None and bob["also_in"] == [{"place": "cluster1:/home", "backup": False}]
    assert bob["copied_folders"] == 1
    cy = rows[("cy", "nas1", "/mnt/pool/scratch")]
    assert cy["backup"] is None and cy["also_in"] == [] and cy["copied_folders"] == 0
