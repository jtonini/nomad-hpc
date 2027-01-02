# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.88.0: a lab's NAS like the first one, for any lab, copying from where
the lab's data is, and only the folders its PI picks.

- With ``chosen_by = "lead"``, the PI picks in the Console which folders go to
  the NAS. Their choice is a file of their own on that machine, written as
  them through the gate (nas-choose) and read as them each night: the gate
  lists the NAS nothing else (backup-list) and refuses to send anything else
  (backup-send). The hub asks, for the lead alone: nas-copies, nas-folders.

- One NAS may copy from several places (a cluster, a lab's workstation):
  each nomad-backup.py in a folder of its own finds its own Cron Job by the
  script it runs, and says its source in the job's description.
- The copy gives way to anything else on the machine it reads from: the
  gate's rsync sender runs at the lowest priority (and idle disk on Linux).
- A copy from a machine where nomad doesn't collect: the backup_results
  collector reads the reports its gate keeps over ssh (a system's ``host``),
  and ``nomad storage backup-system --host`` writes it.
- ``nomad storage source NAME``: the hub reads a storage server's scans,
  written in nomad.toml as everything else is.
"""
from __future__ import annotations

import json
import os
import sqlite3
import stat
from datetime import datetime, timedelta

import pytest
from click.testing import CliRunner

import io
import pwd
import subprocess
import types

from nomad.collectors import backup_results as B
from nomad.config.edit import loads
from nomad.storage import nas_backups as NB
from nomad.storage import nas_pull as N
from nomad.submit import gate as G
from nomad.submit import gate_backup as GB

FLAGS = ["-logDtpre.LsfxCIvu", "--timeout=1800", "--numeric-ids"]


# ── one NAS, two copies: each its own Cron Job ──────────────────────────────

def _settings(state, cluster):
    state.mkdir(mode=0o700, parents=True)
    (state / "settings.json").write_text(json.dumps({
        "version": 1, "cluster": cluster, "name": "nas1", "port": 22, "copies": [], "excludes": []}))


def test_two_copies_on_one_nas_keep_their_own_cron_jobs(tmp_path, monkeypatch, capsys):
    jobs, calls = [], []

    def midclt(*words):
        calls.append(words)
        if words[0] == "cronjob.query":
            return jobs
        if words[0] == "cronjob.create":
            job = json.loads(words[1])
            job = {**job, "id": len(jobs) + 1, "schedule": {k: str(v) for k, v in job["schedule"].items()}}
            jobs.append(job)
            return job
        if words[0] == "cronjob.update":
            j = next(j for j in jobs if str(j["id"]) == words[1])
            j.update(json.loads(words[2]))
            return j
        raise AssertionError(words)
    monkeypatch.setattr(N, "_midclt", midclt)
    monkeypatch.setattr(N, "tool", lambda name: "/usr/bin/" + name)
    # The first install's job, as 1.80 made it: the old description
    first = tmp_path / "pool" / "nomad" / "cluster" / "nomad-backup.py"
    jobs.append({"id": 1, "user": "root", "command": f"/usr/bin/python3 -I {first} run",
                 "description": N.DESCRIPTION, "enabled": True, "stdout": True, "stderr": True,
                 "schedule": {"minute": "40", "hour": "23", "dom": "*", "month": "*", "dow": "*"}})
    # A second copy in a folder of its own, from a lab's workstation
    second = tmp_path / "pool" / "nomad" / "ws" / "nomad-backup.py"
    _settings(second.parent / "nomad-backup.d", "nomad@ws1.example")
    monkeypatch.setattr(N, "STATE", str(second.parent / "nomad-backup.d"))
    monkeypatch.setattr(N.os.path, "abspath", lambda p: str(second) if p == N.__file__ else os.path.realpath(p))
    assert N.main(["cron", "--at", "23:50", "--apply"]) == 0
    assert calls[-1][0] == "cronjob.create" and len(jobs) == 2
    assert jobs[0]["command"].endswith(f"{first} run") and jobs[0]["schedule"]["minute"] == "40"   # untouched
    assert jobs[1]["description"] == f"{N.DESCRIPTION}, from ws1.example"
    assert N.main(["cron", "--at", "23:50", "--apply"]) == 0
    assert "unchanged" in capsys.readouterr().out and len(jobs) == 2
    # The first install again: its own job, found by its script, given its source
    _settings(first.parent / "nomad-backup.d", "hpcadmin@hpc1.example")
    monkeypatch.setattr(N, "STATE", str(first.parent / "nomad-backup.d"))
    monkeypatch.setattr(N.os.path, "abspath", lambda p: str(first) if p == N.__file__ else os.path.realpath(p))
    assert N.main(["cron", "--at", "23:40", "--apply"]) == 0
    assert calls[-1][:2] == ("cronjob.update", "1") and len(jobs) == 2
    assert jobs[0]["description"] == f"{N.DESCRIPTION}, from hpc1.example"
    assert jobs[1]["description"].endswith("from ws1.example")


# ── the copy gives way ──────────────────────────────────────────────────────

def test_the_sender_runs_at_the_lowest_priority(tmp_path, monkeypatch):
    root = tmp_path / "home"
    (root / "ann").mkdir(parents=True)
    monkeypatch.setattr(G, "_uid", lambda: os.getuid())
    monkeypatch.setattr(GB, "_rsync", lambda: "/usr/bin/rsync")
    order = []
    monkeypatch.setattr(GB, "gentle", lambda: order.append("gentle") or ["nice 19"])
    me = __import__("pwd").getpwuid(os.getuid()).pw_name
    GB.send(str(root), GB.token_of("ann"), me, FLAGS, exec_=lambda p, argv, env: order.append("rsync"))
    assert order == ["gentle", "rsync"]


def test_gentle_asks_for_nice_19(monkeypatch):
    asked = []
    monkeypatch.setattr(GB.os, "nice", lambda n: asked.append(n) or (5 if n == 0 else 19))
    done = GB.gentle()
    assert asked == [0, 14] and "nice 19" in done


# ── the reports of a copy from a lab's workstation, read over ssh ───────────

def _report(finished, owners):
    return json.dumps({"nomad_backup": 1, "name": "nas2", "started": finished, "finished": finished,
                       "roots": [{"root": "/home", "listed": True, "error": None}],
                       "copies": [{"owner": o, "rc": 0, "sent": 1, "files": 10, "bytes": 100, "unreadable": 0,
                                   "kind": "dir", "entry": f"{o}-folder", "error": None} for o in owners]})


@pytest.fixture
def fake_ssh(tmp_path, monkeypatch):
    """An ssh that runs the command here (a banner first, as a lab machine prints one), and keeps its words."""
    words = tmp_path / "ssh-words"
    ssh = tmp_path / "ssh"
    ssh.write_text("#!/bin/sh\n"
                   f"printf '%s\\n' \"$@\" > {words}\n"
                   "while [ \"$1\" != \"--\" ]; do shift; done\n"
                   "shift; shift\n"
                   "echo ' ____ the lab workstation ____ '\n"
                   "exec /bin/sh -c \"$1\"\n")
    ssh.chmod(ssh.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(B, "find_tool", lambda name: str(ssh) if name == "ssh" else None)
    monkeypatch.setattr("nomad.alerts.dispatcher.send_alert", lambda **kw: None)
    return words


def test_reports_kept_on_a_workstation_are_read_over_ssh(tmp_path, fake_ssh):
    kept = tmp_path / "gate-home" / ".local" / "state" / "nomad-gate" / "backups" / "nas2"
    kept.mkdir(parents=True)
    y = (datetime.now() - timedelta(hours=8)).replace(microsecond=0).isoformat()
    (kept / "night1.json").write_text(_report(y, ["ann", "bo"]))
    old = kept / "old.json"
    old.write_text(_report("2026-01-01T23:40:00", ["cy"]))
    t = (datetime.now() - timedelta(days=40)).timestamp()
    os.utime(old, (t, t))
    config = {"systems": [{"name": "nas2", "format": "nomad", "results": str(kept / "*.json"),
                           "covers": ["/home"], "on": "ws1:/home", "host": "ws1", "ssh_user": "root"}]}
    c = B.BackupResultsCollector(config, tmp_path / "site.db")
    c.store(c.collect())
    conn = sqlite3.connect(tmp_path / "site.db")
    assert sorted(r[0] for r in conn.execute("SELECT user_name FROM backup_results")) == ["ann", "bo"]
    assert conn.execute("SELECT system, started FROM backup_runs").fetchall() == [("nas2", 2)]
    conn.close()
    said = fake_ssh.read_text().split("\n")
    assert said[:2] == ["-n", "-T"] and "BatchMode=yes" in said and said[said.index("-l") + 1] == "root"
    assert said[said.index("--") + 1] == "ws1" and said[said.index("--") + 2].startswith("sh -c ")


def test_a_workstation_that_refuses_leaves_a_note(tmp_path, monkeypatch):
    ssh = tmp_path / "ssh"
    ssh.write_text("#!/bin/sh\necho 'root@ws1: Permission denied (publickey).' >&2\nexit 255\n")
    ssh.chmod(ssh.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(B, "find_tool", lambda name: str(ssh))
    config = {"systems": [{"name": "nas2", "format": "nomad", "results": "/var/lib/nomad/r/*.json",
                           "host": "ws1"}]}
    c = B.BackupResultsCollector(config, tmp_path / "site.db")
    assert c.collect() == [] and "nas2: ws1: root@ws1: Permission denied" in c.note


def test_a_remote_systems_settings_are_checked():
    ok = {"name": "nas2", "format": "nomad", "results": "/var/lib/nomad/r/*.json", "host": "ws1"}
    got, problems = B.systems_from({"systems": [ok]})
    assert not problems and got[0]["host"] == "ws1" and got[0]["ssh_user"] is None
    for bad, why in (({"format": "clusterbackup", "results": "/tmp/.b.*.{user}"}, "only for format nomad"),
                     ({"host": "ws1; rm"}, "host, the machine"),
                     ({"ssh_user": "Root Account"}, "ssh_user"),
                     ({"results": "/var/lib/my reports/*.json"}, "a folder and a file pattern"),
                     ({"results": "/var/lib/nomad/r/$(id).json"}, "a folder and a file pattern")):
        got, problems = B.systems_from({"systems": [{**ok, **bad}]})
        assert not got and why in problems[0], (bad, problems)


def test_writing_a_remote_backup_system(tmp_path):
    from nomad.cli import cli
    toml = tmp_path / "nomad.toml"
    toml.write_text('[general]\ncluster_name = "hub"\n')
    run = lambda *a: CliRunner().invoke(cli, ["-c", str(toml), "storage", "backup-system", *a])   # noqa: E731
    args = ["nas2", "--format", "nomad", "--results", "/var/lib/nomad/.local/state/nomad-gate/backups/nas2/*.json",
            "--covers", "/home", "--on", "ws1:/home", "--host", "ws1", "--ssh-user", "root"]
    r = run(*args, "--apply")
    assert r.exit_code == 0 and "Written in" in r.output, r.output
    sec = loads(toml.read_text())["collectors"]["backup_results"]
    assert sec["enabled"] is True and sec["systems"] == [{
        "name": "nas2", "results": "/var/lib/nomad/.local/state/nomad-gate/backups/nas2/*.json", "format": "nomad",
        "covers": ["/home"], "on": "ws1:/home", "host": "ws1", "ssh_user": "root"}]
    assert "so already" in run(*args, "--apply").output
    r = run("S3", "--results", "/tmp/.b.*.{user}", "--host", "ws1", "--apply")
    assert r.exit_code != 0 and "only for format nomad" in r.output


# ── nomad storage source ────────────────────────────────────────────────────

def test_a_storage_source_written_in_nomad_toml(tmp_path):
    from nomad.cli import cli
    toml = tmp_path / "nomad.toml"
    toml.write_text('[general]\ncluster_name = "hub"\n\n[collectors.storage_use]\nenabled = true\n\n'
                    '[[collectors.storage_use.sources]]\nserver = "nas1"\nhost = "nas1"\ndir = "/mnt/p/nomad"\n'
                    'copy_of = "fs1"\n')
    run = lambda *a: CliRunner().invoke(cli, ["-c", str(toml), "storage", "source", *a])   # noqa: E731
    args = ["nas2", "--host", "nas2", "--ssh-user", "truenas_admin", "--dir", "/mnt/ocean/nomad-storage/out"]
    r = run(*args)
    assert r.exit_code == 0 and "Would write" in r.output and "nas2" not in toml.read_text(), r.output
    r = run(*args, "--apply")
    assert r.exit_code == 0 and "Written in" in r.output, r.output
    rows = loads(toml.read_text())["collectors"]["storage_use"]["sources"]
    assert rows == [{"server": "nas1", "host": "nas1", "dir": "/mnt/p/nomad", "copy_of": "fs1"},
                    {"server": "nas2", "host": "nas2", "ssh_user": "truenas_admin",
                     "dir": "/mnt/ocean/nomad-storage/out"}]
    assert list(tmp_path.glob("nomad.toml.bak-storage-source-*"))
    assert "so already" in run(*args, "--apply").output
    r = run("nas1", "--dir", "/mnt/p/nomad2", "--apply")                   # changed; its copy_of kept
    rows = loads(toml.read_text())["collectors"]["storage_use"]["sources"]
    assert {"server": "nas1", "host": "nas1", "dir": "/mnt/p/nomad2", "copy_of": "fs1"} in rows and len(rows) == 2
    r = run("bad name", "--apply")
    assert r.exit_code != 0
    r = run("nas2", "--off", "--apply")
    rows = loads(toml.read_text())["collectors"]["storage_use"]["sources"]
    assert [x["server"] for x in rows] == ["nas1"]
    assert "Nothing to change" in run("nas2", "--off", "--apply").output


# ── the lead's choice ───────────────────────────────────────────────────────

ME = pwd.getpwuid(os.getuid()).pw_name
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEeq54xZenMjvOum3+N5MOKEuZ2c468lA5erY9swaivx nomad-backup@nas1"
TABLE = {"copies": {"/home": "/mnt/pool/lab1/ws-home"}, "lead": "pi1", "chosen_by": "lead"}


def test_the_tables_who_picks():
    got, problems = NB.one("nas1", TABLE)
    assert not problems and got["chosen_by"] == "lead" and got["until_chosen"] == "nothing"
    got, _ = NB.one("nas1", {**TABLE, "until_chosen": "everything"})
    assert got["until_chosen"] == "everything"
    got, _ = NB.one("nas1", {"copies": TABLE["copies"]})
    assert got["chosen_by"] is None                       # as before 1.88.0: everything, nobody picks
    for bad, why in (({"chosen_by": "anyone"}, "chosen_by"), ({"lead": None}, "needs lead"),
                     ({"until_chosen": "some"}, "until_chosen")):
        raw = {k: v for k, v in {**TABLE, **bad}.items() if v is not None}
        got, problems = NB.one("nas1", raw)
        assert got is None and any(why in p for p in problems), (bad, problems)


def test_a_choice_is_the_leads_own_file(tmp_path):
    a, b = GB.token_of("ann"), GB.token_of("bo")
    assert NB.read_choice("nas1", str(tmp_path)) is None
    saved = NB.write_choice("nas1", {"/home": {"files": True, "folders": [b, a, a]}}, str(tmp_path))
    path = tmp_path / ".config" / "nomad" / "nas-copies" / "nas1.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    got = NB.read_choice("nas1", str(tmp_path))
    assert got == {"roots": {"/home": {"files": True, "folders": sorted([a, b])}}, "saved": saved}
    path.chmod(0o622)
    with pytest.raises(ValueError, match="yours alone"):
        NB.read_choice("nas1", str(tmp_path))
    path.chmod(0o600)
    os.rename(path, tmp_path / "real.json")
    os.symlink(tmp_path / "real.json", path)
    with pytest.raises(ValueError, match="yours alone"):
        NB.read_choice("nas1", str(tmp_path))
    for bad in ({"roots": {"/home": {"folders": ["ann"]}}}, {"roots": {"relative": {}}}, {"roots": []},
                {"roots": {"/home": {"files": "yes"}}}):
        with pytest.raises(ValueError):
            NB.clean_choice(bad)
    with pytest.raises(ValueError, match="isn't one of the folders"):
        NB.clean_choice({"roots": {"/scratch": {}}}, ["/home"])


def test_what_is_chosen():
    a, b = GB.token_of("ann"), GB.token_of("bo")
    entries = [{"id": a, "name": "ann"}, {"id": b, "name": "bo"}, {"id": "@files", "name": "notes.txt"}]
    assert NB.chosen(entries, None, "nothing", "/home") == ([], False)
    assert NB.chosen(entries, None, "everything", "/home") == (entries, True)
    choice = {"roots": {"/home": {"files": False, "folders": [b]}}}
    assert NB.chosen(entries, choice, "everything", "/home") == ([entries[1]], False)
    assert NB.chosen(entries, choice, "everything", "/other") == ([], False)
    marked, files = NB.chosen(entries, choice, "nothing", "/home", mark=True)
    assert [e["chosen"] for e in marked] == [False, True, False] and files is False


# ── the gate, as the lead (run side) ────────────────────────────────────────

@pytest.fixture
def lab_home(tmp_path, monkeypatch):
    root = tmp_path / "home"
    for name in ("ann", "bo"):
        (root / name).mkdir(parents=True)
    (root / "notes.txt").write_text("n")
    me = tmp_path / "me"
    me.mkdir()
    monkeypatch.setenv("HOME", str(me))
    monkeypatch.setattr(G, "_uid", lambda: os.getuid())
    return str(root), me


def test_the_leads_listing_is_what_they_chose(lab_home):
    root, me = lab_home
    words = ["--root", root, "--lead", ME, "--choice", "nas1", "--until", "nothing"]
    assert GB.listed(words)["entries"] == []                       # nothing until they pick
    doc = GB.listed(words + ["--all"])
    assert {e["name"]: e["chosen"] for e in doc["entries"]} == {"ann": False, "bo": False, "notes.txt": False}
    assert doc["chose"] is False and doc["saved"] is None
    got = GB.choose(["--nas", "nas1", "--roots", f"{root},/elsewhere"],
                    json.dumps({"roots": {root: {"files": True, "folders": [GB.token_of("bo")]}}}))
    assert got["ok"] and got["chosen"] == {root: 2}
    doc = GB.listed(words)
    assert sorted(e["name"] for e in doc["entries"]) == ["bo", "notes.txt"] and doc["chose"] is True
    assert GB.listed(["--root", root, "--lead", ME])["entries"].__len__() == 3     # no choice asked: all
    with pytest.raises(G.Refused, match="isn't one of the folders"):
        GB.choose(["--nas", "nas1", "--roots", "/elsewhere"], json.dumps({"roots": {root: {}}}))
    with pytest.raises(G.Refused):
        GB.listed(words[:4] + ["--choice", "nas1", "--until", "maybe"])


# ── the gate, serving the NAS ───────────────────────────────────────────────

class Ran:
    def __init__(self, entries):
        self.calls, self.entries = [], entries

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        if "-l" in argv:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(
            {"ok": True, "root": "/home", "lead": "pi1", "entries": self.entries}))


@pytest.fixture
def nas_served(monkeypatch, tmp_path):
    monkeypatch.setattr(G, "person", lambda name: types.SimpleNamespace(pw_name=name, pw_uid=5001))
    monkeypatch.setattr(G, "_sudo", lambda: "/usr/bin/sudo")
    monkeypatch.setattr(G, "_log", lambda msg: None)
    monkeypatch.setattr(GB, "nas_settings", lambda name, config: {**NB.one("nas1", TABLE)[0]})

    def serve(cmd, **kw):
        return GB.serve("/g/nomad-gate", None, "nas1", env={"SSH_ORIGINAL_COMMAND": cmd}, check_=lambda me: None,
                        config="/x/nomad.toml", **kw)
    return serve


def test_the_nas_is_listed_and_sent_only_what_the_lead_chose(nas_served, capsys):
    bo = GB.token_of("bo")
    ran = Ran([{"id": bo, "name": "bo", "owner": "bo", "as": "bo"}])
    assert nas_served("backup-list --root /home", run_=ran) == 0
    assert ran.calls[-1][-4:] == ["--choice", "nas1", "--until", "nothing"]
    capsys.readouterr()
    got = []
    send = f"backup-send --as bo -- rsync --server --sender {' '.join(FLAGS)} . /home/{bo}/"
    assert nas_served(send, run_=ran, exec_=lambda path, argv, env: got.append(argv)) == 0 and got
    ann = GB.token_of("ann")
    got.clear()
    code = nas_served(f"backup-send --as ann -- rsync --server --sender {' '.join(FLAGS)} . /home/{ann}/",
                      run_=ran, exec_=lambda *a: got.append(a))
    assert code != 0 and not got and "not one of the folders the lead chose" in capsys.readouterr().err
    code = nas_served(f"backup-send --as pi1 -- rsync --server --sender {' '.join(FLAGS)} . /home/@files/",
                      run_=ran, exec_=lambda *a: got.append(a))
    assert code != 0 and not got                                    # the files at the top: not chosen


# ── the hub's key, for the lead ─────────────────────────────────────────────

@pytest.fixture
def account(tmp_path, monkeypatch):
    toml = tmp_path / "nomad.toml"
    toml.write_text(
        '[nas_backups.nas1]\nnas_key = "' + KEY + '"\nnas_address = "10.0.0.9"\n'
        'copies = { "/home" = "/mnt/pool/lab1/ws-home" }\nlead = "pi1"\nchosen_by = "lead"\n\n'
        '[nas_backups.nas2]\nnas_key = "' + KEY + '"\nnas_address = "10.0.0.9"\n'
        'copies = { "/scratch/lab2" = "/mnt/p/lab2" }\nlead = "pi2"\n')
    toml.chmod(0o600)
    monkeypatch.setenv("NOMAD_GATE_CONFIG", str(toml))
    monkeypatch.setattr(G, "private_groups", lambda account: set(), raising=False)
    monkeypatch.setattr(G, "_account", lambda: ME)
    return toml


def test_the_hub_learns_only_the_copies_a_person_leads(account):
    assert GB.for_lead("nas-copies", {}, "pi1") == [
        {"name": "nas1", "to": "nas1", "roots": ["/home"], "at": "23:40", "until_chosen": "nothing", "on": None, "people": False,
         "once": True, "set_aside": True, "set_aside_days": 30,
                     "bring_back": False}]    # 1.98.0: once; 1.99.0: Set aside; 1.100.0: Bring it back
    assert GB.for_lead("nas-copies", {}, "pi2") == []               # nas2: nobody picks, so none to show
    assert GB.for_lead("nas-copies", {}, "ann") == []
    assert GB.for_lead("nas-folders", {"--nas": "nas1", "--root": "/home"}, "pi1") == [
        "backup-list", "--root", "/home", "--lead", "pi1", "--choice", "nas1", "--until", "nothing", "--all"]
    assert GB.for_lead("nas-choose", {"--nas": "nas1"}, "pi1") == ["nas-choose", "--nas", "nas1", "--roots", "/home"]
    for op, got, who, why in (("nas-folders", {"--nas": "nas1", "--root": "/etc"}, "pi1", "not one of the folders"),
                              ("nas-folders", {"--nas": "nas1", "--root": "/home"}, "ann", "whose folders ann picks"),
                              ("nas-choose", {"--nas": "nas2"}, "pi2", "whose folders pi2 picks")):
        with pytest.raises(G.Refused, match=why):
            GB.for_lead(op, got, who)


def test_the_hub_asks_through_serve_edit(account, monkeypatch):
    monkeypatch.setattr(G, "person", lambda name: types.SimpleNamespace(pw_name=name))
    monkeypatch.setattr(G, "_sudo", lambda: "/usr/bin/sudo")
    monkeypatch.setattr(G, "_log", lambda m: None)
    calls, out = [], []
    monkeypatch.setattr(G, "answer", lambda doc, code=0: out.append(doc) or code)

    def run_(argv, **kw):
        calls.append((argv, kw.get("input")))
        return subprocess.CompletedProcess(argv, 0, '{"ok": true}\n', "")

    def serve(cmd, body=b"", edit=True):
        return G.serve("/g/nomad-gate", env={"SSH_ORIGINAL_COMMAND": cmd}, run_=run_, edit=edit,
                       slot_=lambda: os.open(os.devnull, os.O_RDONLY), check_=lambda me: None, stdin=io.BytesIO(body))
    assert serve("nomad-gate nas-copies --user pi1") == 0
    assert out[-1]["copies"][0]["name"] == "nas1" and calls == []          # answered here, as no one
    assert serve("nomad-gate nas-folders --user pi1 --nas nas1 --root /home") == 0
    assert calls[-1][0][-11:] == ["run", "backup-list", "--root", "/home", "--lead", "pi1", "--choice", "nas1",
                                  "--until", "nothing", "--all"]
    body = json.dumps({"roots": {"/home": {"files": False, "folders": [GB.token_of("bo")]}}})
    sha = __import__("hashlib").sha256(body.encode()).hexdigest()
    assert serve(f"nomad-gate nas-choose --user pi1 --nas nas1 --body-sha256 {sha}", body.encode()) == 0
    assert calls[-1][0][-6:] == ["run", "nas-choose", "--nas", "nas1", "--roots", "/home"] and calls[-1][1] == body
    n = len(calls)
    assert serve(f"nomad-gate nas-choose --user pi1 --nas nas1 --body-sha256 {'0' * 64}", body.encode()) != 0
    assert serve("nomad-gate nas-folders --user ann --nas nas1 --root /home") != 0
    assert serve("nomad-gate nas-copies --user pi1", edit=False) != 0          # the cluster's say: serve --edit
    assert len(calls) == n


# ── the commands ────────────────────────────────────────────────────────────

def test_nas_backup_writes_who_picks(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    home.chmod(0o700)
    gate = tmp_path / "sw" / "bin" / "nomad-gate"
    gate.parent.mkdir(parents=True)
    gate.write_text("#!/bin/sh\n")
    gate.chmod(0o755)
    toml = tmp_path / "nomad.toml"
    toml.write_text('[general]\ncluster_name = "ws1"\n')
    monkeypatch.setenv("HOME", str(home))
    from nomad.cli import cli
    run = lambda *a: CliRunner().invoke(cli, ["-c", str(toml), "storage", "nas-backup", *a])   # noqa: E731
    r = run("nas1", "--nas-key", KEY, "--nas-address", "10.0.0.9", "--copy", "/home=/mnt/pool/lab1/ws-home",
            "--lead", "pi1", "--on", "ws1:/home", "--gate", str(gate), "--chosen-by", "lead", "--apply")
    assert r.exit_code == 0, r.output
    assert "pi1 picks its folders in the Console" in r.output and "nothing is copied" in r.output
    t = NB.load_toml(str(toml))["nas_backups"]["nas1"]
    assert t["chosen_by"] == "lead" and "until_chosen" not in t
    r = run("nas1", "--until-chosen", "everything", "--apply")
    assert NB.load_toml(str(toml))["nas_backups"]["nas1"]["until_chosen"] == "everything"
    r = run("nas1", "--chosen-by", "nobody", "--apply")
    t = NB.load_toml(str(toml))["nas_backups"]["nas1"]
    assert "chosen_by" not in t and "until_chosen" not in t


def test_a_lab_machine_written_for_the_hub(tmp_path):
    from nomad.cli import cli
    toml = tmp_path / "nomad.toml"
    toml.write_text('[general]\ncluster_name = "hub"\n\n[console.files]\nopen = "labs"\nlabs = ["kim$"]\n')
    run = lambda *a: CliRunner().invoke(cli, ["-c", str(toml), "files", "machine", *a])   # noqa: E731
    r = run("ws1", "--host", "ws1.example.edu", "--group", "kim$", "--folder", "~")
    assert r.exit_code == 0 and "Would write" in r.output and "machines" not in toml.read_text(), r.output
    r = run("ws1", "--host", "ws1.example.edu", "--group", "kim$", "--folder", "~", "--apply")
    assert r.exit_code == 0, r.output
    files = loads(toml.read_text())["console"]["files"]
    assert files["open"] == "labs" and files["machines"] == [
        {"name": "ws1", "host": "ws1.example.edu", "groups": ["kim$"], "folders": ["~"]}]
    assert "so already" in run("ws1", "--apply").output
    r = run("ws2", "--host", "bad host", "--apply")
    assert r.exit_code != 0
    r = run("ws1", "--off", "--apply")
    assert "machines" not in loads(toml.read_text())["console"]["files"] or \
        loads(toml.read_text())["console"]["files"]["machines"] == []
