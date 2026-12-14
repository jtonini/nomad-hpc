"""1.79.0: backups another tool makes, as nomad sees them.

The backup_results collector reads each run's result file, one per person
(a nightly copy to S3: clusterbackup.py's error output), and the run's own
log naming whom it started; nomad.storage.backups gives the nights and a
person's latest line; a PI's What could be cleaned up marks the lines a
backup covers; `nomad storage backups` says it in the terminal.
"""
import json
import os
import sqlite3
import time
from datetime import datetime, timedelta

import pytest
from click.testing import CliRunner

from nomad.collectors import backup_results as B

OK = "Last run 2026-12-13 00:01:04\nuploadstats={'nomatch': 23, 'excluded': 1, 'nochange': 111, 'hardlink': 0, " \
     "'uploaded': 3, 'size': 120000000, 'failed': 0}\n"
FAILED = "Last run 2026-12-13 00:01:04\nupload of /home/ann/backedup/a.dat failed. Error An error occurred\n" \
         "upload of /home/ann/backedup/b.dat failed. Error An error occurred\n" \
         "uploadstats={'nomatch': 0, 'excluded': 0, 'nochange': 4, 'hardlink': 0, 'uploaded': 1, 'size': 10, 'failed': 2}\n"
STOPPED = "Last run 2026-12-13 00:01:04\nTraceback (most recent call last):\n  ...\nOSError: [Errno 28] No space left on device\n"


def test_reading_one_result():
    r = B.parse_clusterbackup(OK)
    assert r == {"previous_run": "2026-12-13 00:01:04", "uploaded": 3, "bytes": 120000000, "unchanged": 111,
                 "skipped": 24, "failed": 0, "errors": 0, "summary": True}
    assert B.judge(r) == (True, None)
    f = B.parse_clusterbackup(FAILED)
    assert f["failed"] == 2 and f["uploaded"] == 1 and f["errors"] == 0
    assert B.judge(f) == (False, "2 files not copied")
    s = B.parse_clusterbackup(STOPPED)
    assert s["summary"] is False and s["errors"] == 2 and s["uploaded"] is None
    assert B.judge(s) == (False, "the run stopped before its summary")
    odd = B.parse_clusterbackup("uploadstats={'uploaded': oops}\n")
    assert odd["summary"] is False and odd["errors"] == 1


def test_settings_checked():
    got, problems = B.systems_from({"systems": [
        {"name": "S3", "results": "/tmp/.backup.*.{user}", "covers": ["~/backedup", "~/shared"], "on": "fs1:/home",
         "runs": "/home/backup/.clusterbackup.*"},
        {"name": "S3", "results": "/tmp/x.{user}"},
        {"name": "Tape", "results": "relative/{user}"},
        {"name": "Odd", "results": "/r/{user}", "format": "tar"},
        {"name": "Where", "results": "/r/{user}", "on": "fs1"},
        "not a table"]})
    assert [s["name"] for s in got] == ["S3"]
    s = got[0]
    assert s["covers"] == ["~/backedup", "~/shared"] and s["on"] == "fs1:/home" and s["started"] == "u='{user}'"
    assert s["late_hours"] == 30 and s["settle_hours"] == 20
    assert len(problems) == 5 and any("S3 twice" in p for p in problems)
    assert B.systems_from({"systems": "x"})[1]


def _write(path, text, hours_ago):
    path.write_text(text)
    t = time.time() - hours_ago * 3600
    os.utime(path, (t, t))


@pytest.fixture
def tool(tmp_path):
    """A backup tool's leftovers: three people's results, one run log."""
    res = tmp_path / "tmp"
    res.mkdir()
    _write(res / ".backup.100.ann", OK, 9)
    _write(res / ".backup.100.bo", FAILED, 9)
    _write(res / ".backup.100.cy", STOPPED, 2)          # no summary, not settled: read later
    _write(res / ".backup.090.ann", OK, 33)             # the night before
    _write(res / ".backup.100.bad name", OK, 9)         # not a username: left out
    logs = tmp_path / "logs"
    logs.mkdir()
    _write(logs / ".clusterbackup.100", "examining u='ann'\nLaunched pid=1 to backup u='ann' with cmd='sudo -u ann x'\n"
           "Launched pid=2 to backup u='bo' with cmd='x'\nLaunched pid=3 to backup u='cy' with cmd='x'\n"
           "Launched pid=4 to backup u='dee' with cmd='x'\n", 9.1)
    config = {"systems": [{"name": "S3", "results": f"{res}/.backup.*.{{user}}", "covers": ["~/backedup", "~/shared"],
                           "on": "fs1:/home", "runs": f"{logs}/.clusterbackup.*"}]}
    return tmp_path, config


def test_the_collector_keeps_each_result_once(tool, monkeypatch):
    tmp, config = tool
    sent = []
    monkeypatch.setattr("nomad.alerts.dispatcher.send_alert", lambda **kw: sent.append(kw))
    c = B.BackupResultsCollector(config, tmp / "site.db")
    data = c.collect()
    assert sorted((d["kind"], d.get("user_name")) for d in data) == [
        ("result", "ann"), ("result", "ann"), ("result", "bo"), ("run", None)]
    c.store(data)
    c.store(c.collect())                                  # again: nothing new
    conn = sqlite3.connect(tmp / "site.db")
    rows = conn.execute("SELECT user_name, uploaded, failed, ok, problem FROM backup_results ORDER BY user_name, finished_at").fetchall()
    assert rows == [("ann", 3, 0, 1, None), ("ann", 3, 0, 1, None), ("bo", 1, 2, 0, "2 files not copied")]
    run = conn.execute("SELECT started, people FROM backup_runs").fetchall()
    assert run == [(4, json.dumps(["ann", "bo", "cy", "dee"]))]
    assert conn.execute("SELECT COUNT(*), covers, place FROM backup_systems").fetchone() == (
        1, json.dumps(["~/backedup", "~/shared"]), "fs1:/home")
    # Bo's two files: one warning for the night, said in counts.
    assert len(sent) == 2 and all(s["source"] == "backup" for s in sent)
    assert "1 person with a problem (2 files not copied)" in sent[0]["message"]
    # Cy's run, settled (20 hours on): kept as one that stopped.
    os.utime(tmp / "tmp" / ".backup.100.cy", (time.time() - 21 * 3600,) * 2)
    c.store(c.collect())
    assert conn.execute("SELECT problem FROM backup_results WHERE user_name = 'cy'").fetchone() == (
        "the run stopped before its summary",)
    conn.close()


def test_nights_and_a_persons_line(tool, monkeypatch):
    tmp, config = tool
    monkeypatch.setattr("nomad.alerts.dispatcher.send_alert", lambda **kw: None)
    c = B.BackupResultsCollector(config, tmp / "site.db")
    c.store(c.collect())
    from nomad.storage import backups
    conn = sqlite3.connect(tmp / "site.db")
    assert backups.available(conn)
    assert backups.systems(conn)["S3"]["covers"] == ["~/backedup", "~/shared"]
    nights = backups.nights(conn, days=7)
    last = nights[0]
    assert last["system"] == "S3" and last["started"] == 4 and last["results"] == 2 and last["ok"] == 1
    assert last["files"] == 4 and last["failed"] == 2
    assert last["problems"] == [{"user": "bo", "problem": "2 files not copied", "failed": 2, "told": True}]
    assert last["missing"] == ["cy", "dee"]
    assert len(nights) == 2 and nights[1]["started"] is None and nights[1]["results"] == 1
    got = backups.latest(conn, ["ann", "bo", "zed"])
    assert set(got) == {"ann", "bo"}
    assert got["ann"][0]["ok"] is True and got["ann"][0]["late"] is False and got["ann"][0]["place"] == "fs1:/home"
    late = backups.latest(conn, ["ann"], now=datetime.now() + timedelta(hours=40))
    assert late["ann"][0]["late"] is True
    assert backups.night_of("2026-12-14T00:01:30") == "2026-12-13" and backups.night_of("2026-12-14T23:00") == "2026-12-14"
    conn.close()


def test_the_pis_list_marks_what_a_backup_covers(tool, monkeypatch):
    tmp, config = tool
    monkeypatch.setattr("nomad.alerts.dispatcher.send_alert", lambda **kw: None)
    c = B.BackupResultsCollector(config, tmp / "site.db")
    c.store(c.collect())
    from nomad.collectors.storage_use import SCHEMA
    from nomad.storage import lab_view
    conn = sqlite3.connect(tmp / "site.db")
    conn.executescript(SCHEMA)
    stamp = datetime.now().isoformat()
    for server, path in (("fs1", "/home"), ("fs1", "/scratch")):
        conn.execute("INSERT INTO storage_paths (timestamp, server, path, fs, total_bytes, used_bytes, available_bytes, "
                     "accounting) VALUES (?, ?, ?, 'xfs', 100, 50, 50, 0)", (stamp, server, path))
        for who in ("ann", "bo"):
            conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, older1_bytes, "
                         "older2_bytes, age1_days, age2_days, complete, newest) VALUES (?, ?, ?, ?, ?, 10, 1, 5, 5, 180, 365, 1, ?)",
                         (stamp, server, path, who, who, stamp))
    conn.commit()
    got = lab_view.overview(conn, None, {}, ["ann", "bo"], [], [])
    marked = {(r["person"], r["path"]): r["backup"] for r in got["rows"]}
    assert marked[("ann", "/scratch")] is None and marked[("bo", "/scratch")] is None
    ann = marked[("ann", "/home")]
    assert ann["system"] == "S3" and ann["ok"] is True and ann["said"] == "S3: ~/backedup, ~/shared only"
    assert marked[("bo", "/home")]["ok"] is False and marked[("bo", "/home")]["problem"] == "2 files not copied"
    assert got["backups"] == {"known": 2, "systems": [{"name": "S3", "covers": ["~/backedup", "~/shared"]}]}
    conn.close()


def test_in_the_terminal(tool, monkeypatch):
    tmp, config = tool
    monkeypatch.setattr("nomad.alerts.dispatcher.send_alert", lambda **kw: None)
    c = B.BackupResultsCollector(config, tmp / "site.db")
    c.store(c.collect())
    from nomad.cli import cli
    r = CliRunner().invoke(cli, ["storage", "backups", "--db", str(tmp / "site.db")])
    assert r.exit_code == 0, r.output
    assert "S3: copies ~/backedup, ~/shared on fs1:/home" in r.output
    assert "problems 1" in r.output and "no result 2" in r.output and "bo" not in r.output
    r = CliRunner().invoke(cli, ["storage", "backups", "--db", str(tmp / "site.db"), "--person", "bo"])
    assert "S3 (~/backedup, ~/shared)" in r.output and "2 not copied: 2 files not copied" in r.output
    empty = tmp / "empty.db"
    sqlite3.connect(empty).close()
    r = CliRunner().invoke(cli, ["storage", "backups", "--db", str(empty)])
    assert "No backup results read yet" in r.output


def test_nothing_set_up():
    c = B.BackupResultsCollector({}, "/nonexistent/x.db")
    assert c.collect() == [] and "no systems" in c.note


def test_the_demo_has_a_backup(tmp_path):
    from nomad import demo_cast
    conn = sqlite3.connect(tmp_path / "d.db")
    demo_cast._backups(conn, datetime(2026, 12, 14, 9, 0))
    from nomad.storage import backups
    nights = [n for n in backups.nights(conn, days=7, now=datetime(2026, 12, 14, 9, 0)) if n["system"] == "S3"]
    assert len(nights) == 7 and nights[0]["missing"] == ["frank"]
    assert any(p["user"] == "henry" for n in nights for p in n["problems"])
    got = backups.latest(conn, ["grace"], now=datetime(2026, 12, 14, 9, 0))
    s3 = [b for b in got["grace"] if b["system"] == "S3"]
    assert s3[0]["place"] == "nas-01:/home" and s3[0]["ok"] is True


def test_writing_a_backup_system(tmp_path):
    """nomad storage backup-system: a dry run first, then written, the same
    again changes nothing, another option changes it, --off takes it out."""
    from nomad.cli import cli
    toml = tmp_path / "nomad.toml"
    toml.write_text('[general]\ncluster_name = "hpc1"\n\n[collectors.disk]\nenabled = true\n')
    run = lambda *a: CliRunner().invoke(cli, ["-c", str(toml), "storage", "backup-system", *a])   # noqa: E731
    args = ["S3", "--results", "/tmp/.backup.*.{user}", "--covers", "~/backedup", "--covers", "~/shared",
            "--on", "fs1:/home", "--runs", "/home/backup/.clusterbackup.*"]
    r = run(*args)
    assert r.exit_code == 0, r.output
    assert "Would write" in r.output and "[[collectors.backup_results.systems]]" in r.output
    assert "backup_results" not in toml.read_text()
    r = run(*args, "--apply")
    assert r.exit_code == 0 and "Written in" in r.output, r.output
    from nomad.config.edit import loads
    d = loads(toml.read_text())
    sec = d["collectors"]["backup_results"]
    assert sec["enabled"] is True and sec["systems"] == [{
        "name": "S3", "results": "/tmp/.backup.*.{user}", "covers": ["~/backedup", "~/shared"], "on": "fs1:/home",
        "runs": "/home/backup/.clusterbackup.*"}]
    assert d["collectors"]["disk"] == {"enabled": True} and d["general"]["cluster_name"] == "hpc1"
    assert list(tmp_path.glob("nomad.toml.bak-backup-system-*"))
    r = run(*args, "--apply")
    assert "so already" in r.output
    r = run("S3", "--covers", "~/backedup", "--apply")
    assert loads(toml.read_text())["collectors"]["backup_results"]["systems"][0]["covers"] == ["~/backedup"]
    r = run("Tape", "--results", "relative", "--apply")
    assert r.exit_code != 0 and "full path pattern" in r.output
    r = run("S3", "--off", "--apply")
    assert r.exit_code == 0 and "systems" not in loads(toml.read_text())["collectors"]["backup_results"]
