"""1.80.1: a lab NAS's copy, all its settings in nomad.toml.

[nas_backups.NAME] holds them (nomad.storage.nas_backups); `nomad storage
nas-backup NAME ...` writes the table and the NAS key's line (nomad-gate
serve --nas NAME --config NOMAD-TOML); the gate reads the folders and the
lead from there at each request and answers backup-settings; the
backup_results collector reads the NAS's reports from the same table; the
NAS takes the settings only with fetch --apply, and its report says when
they differ.
"""
import json
import os
import types

import pytest
from click.testing import CliRunner

from nomad.collectors import backup_results as B
from nomad.collectors import plan as P
from nomad.storage import nas_backups as NB
from nomad.storage import nas_pull as N
from nomad.submit import gate as G
from nomad.submit import gate_backup as GB

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEeq54xZenMjvOum3+N5MOKEuZ2c468lA5erY9swaivx nomad-backup@nas1"
GOOD = {"nas_key": KEY, "nas_address": "10.0.0.9", "copies": {"/scratch/lab1": "/mnt/pool/lab1"},
        "lead": "pi1", "on": "fs1:/scratch", "at": "23:40", "excludes": ["Rtmp*/", ".nfs*"]}


def test_the_settings_are_checked():
    got, problems = NB.one("nas1", GOOD)
    assert problems == [] and got["copies"] == {"/scratch/lab1": "/mnt/pool/lab1"} and got["late_hours"] == 30.0
    assert got["gate"] == NB.DEFAULT_GATE
    defaults, _ = NB.one("nas1", {"copies": {"/scratch/lab1": "/mnt/pool/lab1"}})
    assert defaults["at"] == "23:40" and defaults["excludes"] == [".nfs*"] and defaults["lead"] is None
    for bad in ({**GOOD, "copies": {}}, {**GOOD, "copies": {"/scratch/../x": "/mnt/a"}},
                {**GOOD, "copies": {"/scratch/a": "/mnt/x", "/scratch/b": "/mnt/x"}}, {**GOOD, "at": "25:00"},
                {**GOOD, "lead": "Not A User"}, {**GOOD, "excludes": "x"}, {**GOOD, "on": "/scratch"},
                {**GOOD, "gate": "/usr/bin/sh"}, {**GOOD, "colour": "blue"}, "x"):
        assert NB.one("nas1", bad)[1]
    assert NB.one("bad name", GOOD)[1]
    ok, problems = NB.from_config({"nas_backups": {"nas1": GOOD, "nas2": {"copies": {}}}})
    assert [n["name"] for n in ok] == ["nas1"] and problems
    assert NB.reports("nas1", home="/home/hpcadmin") == "/home/hpcadmin/.local/state/nomad-gate/backups/nas1/*.json"


# ── nomad storage nas-backup ────────────────────────────────────────────────

@pytest.fixture
def cluster(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    home.chmod(0o700)
    gate = tmp_path / "sw" / "bin" / "nomad-gate"
    gate.parent.mkdir(parents=True)
    gate.write_text("#!/bin/sh\n")
    gate.chmod(0o755)
    toml = tmp_path / "nomad.toml"
    toml.write_text('[general]\ncluster_name = "hpc1"\n\n[collectors.disk]\nenabled = true\n')
    monkeypatch.setenv("HOME", str(home))
    from nomad.cli import cli

    def run(*args):
        return CliRunner().invoke(cli, ["-c", str(toml), "storage", "nas-backup", *args])
    return run, toml, home / ".ssh" / "authorized_keys", str(gate)


def test_the_command_writes_the_table_and_the_key_line(cluster):
    run, toml, ak, gate = cluster
    args = ["nas1", "--nas-key", KEY, "--nas-address", "10.0.0.9", "--copy", "/scratch/lab1=/mnt/pool/lab1/",
            "--copy", "/scratch/lab2=/mnt/pool/lab2", "--lead", "pi1", "--on", "fs1:/scratch", "--at", "1:15",
            "--exclude", "Rtmp*/", "--exclude", ".nfs*", "--gate", gate]
    r = run(*args)
    assert r.exit_code == 0, r.output
    assert "Would write" in r.output and "[nas_backups.nas1]" in r.output and "Run again with --apply" in r.output
    assert "nas_backups" not in toml.read_text() and not ak.exists()
    r = run(*args, "--apply")
    assert r.exit_code == 0, r.output
    data = NB.load_toml(str(toml))["nas_backups"]["nas1"]
    assert data["copies"] == {"/scratch/lab1": "/mnt/pool/lab1", "/scratch/lab2": "/mnt/pool/lab2"}
    assert data["at"] == "01:15" and data["excludes"] == ["Rtmp*/", ".nfs*"] and data["lead"] == "pi1"
    line = ak.read_text().strip()
    assert line.startswith(f'restrict,command="{gate} serve --nas nas1 --config {toml.resolve()}",from="10.0.0.9" ')
    r = run("nas1", "--apply")
    assert "is so already, and its key's line too" in r.output
    r = run("nas1", "--at", "02:30", "--apply")
    assert r.exit_code == 0 and NB.load_toml(str(toml))["nas_backups"]["nas1"]["at"] == "02:30"
    assert len(ak.read_text().splitlines()) == 1
    r = run()
    assert "nas1: 2 folder(s), every night at 02:30, from fs1:/scratch, listed as pi1" in r.output
    r = run("nas1", "--copy", "/scratch/lab1", "--apply")
    assert r.exit_code != 0
    r = run("nas1", "--off", "--apply")
    assert r.exit_code == 0 and "nas_backups" not in toml.read_text() and ak.read_text() == ""
    r = run("nas2", "--copy", "/scratch/x=/mnt/x", "--apply")
    assert r.exit_code != 0 and "--nas-key is needed" in r.output


# ── the gate, from nomad.toml ───────────────────────────────────────────────

@pytest.fixture
def served(tmp_path, monkeypatch):
    toml = tmp_path / "nomad.toml"
    toml.write_text('[nas_backups.nas1]\ncopies = { "/scratch/lab1" = "/mnt/pool/lab1" }\nlead = "pi1"\n'
                    'at = "23:40"\nexcludes = [".nfs*"]\n')
    toml.chmod(0o600)
    monkeypatch.setattr(G, "person", lambda name: types.SimpleNamespace(pw_name=name, pw_uid=5001, pw_gid=5001))
    monkeypatch.setattr(G, "_sudo", lambda: "/usr/bin/sudo")
    monkeypatch.setattr(G, "state_dir", lambda: str(tmp_path / "state"))
    monkeypatch.setattr(G, "_log", lambda msg: None)

    def serve(cmd, **kw):
        return GB.serve("/opt/g/bin/nomad-gate", None, "nas1", env={"SSH_ORIGINAL_COMMAND": cmd},
                        check_=lambda me: None, config=str(toml), **kw)
    return serve, toml


def ran_ok(argv, **kw):
    if "-l" in argv:
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")
    return types.SimpleNamespace(returncode=0, stdout='{"ok": true, "entries": []}', stderr="")


def test_the_gate_takes_its_folders_from_nomad_toml(served, capsys, monkeypatch):
    serve, toml = served
    assert serve("backup-settings") == 0
    got = json.loads(capsys.readouterr().out)
    assert got == {"ok": True, "name": "nas1", "copies": {"/scratch/lab1": "/mnt/pool/lab1"}, "excludes": [".nfs*"],
                   "at": "23:40", "lead": "pi1", "bring_back": False}
    calls = []
    assert serve("backup-list --root /scratch/lab1", run_=lambda a, **k: calls.append(a) or ran_ok(a)) == 0
    assert calls[-1][-2:] == ["--lead", "pi1"]
    capsys.readouterr()
    assert serve("backup-list --root /scratch/lab2", run_=ran_ok) == 2
    capsys.readouterr()
    # A folder taken out of nomad.toml can't be read any more, from the next request on.
    toml.write_text('[nas_backups.nas1]\ncopies = { "/scratch/lab2" = "/mnt/pool/lab2" }\n')
    t = GB.token_of("x")
    got = []
    code = serve(f"backup-send --as bo -- rsync --server --sender -logDtpr . /scratch/lab1/{t}/", run_=ran_ok,
                 exec_=lambda *a: got.append(a))
    out = capsys.readouterr()
    assert code == 2 and not got and out.out == "" and "not a folder this key may copy" in out.err
    toml.write_text("[general]\n")
    assert serve("backup-settings") == 2 and "no [nas_backups.nas1]" in capsys.readouterr().out
    assert serve("backup-send --as bo -- rsync", exec_=lambda *a: got.append(a)) == 2
    assert "no [nas_backups.nas1]" in capsys.readouterr().err and not got
    toml.write_text('[nas_backups.nas1]\ncopies = { "/scratch/lab1" = "/mnt/pool/lab1" }\n')
    toml.chmod(0o666)
    assert serve("backup-settings") == 2 and "aren't safe to take" in capsys.readouterr().out
    # Writable by its group: refused, unless that group is the account's own (no one else in it).
    toml.chmod(0o664)
    monkeypatch.setattr(G, "private_groups", lambda name: set())
    assert serve("backup-settings") == 2 and "aren't safe to take" in capsys.readouterr().out
    monkeypatch.setattr(G, "private_groups", lambda name: {toml.stat().st_gid})
    assert serve("backup-settings") == 0 and json.loads(capsys.readouterr().out)["ok"] is True


def test_the_gate_routes_serve_nas(monkeypatch):
    seen = {}
    monkeypatch.setattr(GB, "serve", lambda me, roots, name, lead=None, config=None:
                        seen.update(roots=roots, name=name, config=config) or 0)
    assert G.main(["serve", "--nas", "nas1", "--config", "/home/a/.config/nomad/nomad.toml"], me="/g/nomad-gate") == 0
    assert seen == {"roots": None, "name": "nas1", "config": "/home/a/.config/nomad/nomad.toml"}
    assert G.main(["serve", "--nas", "nas 1", "--config", "/x"], me="/g/nomad-gate") == 2
    assert G.main(["serve", "--nas", "nas1"], me="/g/nomad-gate") == 2


def test_an_old_key_line_has_no_settings(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(G, "_log", lambda msg: None)
    code = GB.serve("/g/nomad-gate", ["/scratch/lab1"], "nas1", env={"SSH_ORIGINAL_COMMAND": "backup-settings"},
                    check_=lambda me: None)
    assert code == 2 and "aren't in nomad.toml" in capsys.readouterr().out


# ── the collector ───────────────────────────────────────────────────────────

def test_the_collector_reads_the_table():
    config = {"nas_backups": {"nas1": GOOD}, "collectors": {"disk": {"enabled": True}}}
    planned = {p.name: p for p in P.plan(config)}
    assert planned["backup_results"].enabled and "[nas_backups]" in planned["backup_results"].why
    systems, problems = B.systems_from(planned["backup_results"].config)
    assert problems == [] and systems[0]["format"] == "nomad" and systems[0]["covers"] == ["/scratch/lab1"]
    assert systems[0]["on"] == "fs1:/scratch" and systems[0]["results"].endswith("/nomad-gate/backups/nas1/*.json")
    off = {p.name: p for p in P.plan({**config, "collectors": {"backup_results": {"enabled": False}}})}
    assert not off["backup_results"].enabled
    both, problems = B.systems_from({"nas_backups": {"nas1": GOOD},
                                     "systems": [{"name": "nas1", "format": "nomad", "results": "/x/*.json"}]})
    assert len(both) == 1 and "also in [nas_backups]" in problems[0]


def test_a_report_with_settings_that_differ():
    people, run = B.parse_nomad({"nomad_backup": 1, "roots": [], "copies": [], "settings": "differ"})
    assert run["problems"] == ["the NAS hasn't taken the newest settings (on the NAS: nomad-backup.py fetch --apply)"]


# ── the NAS takes them ──────────────────────────────────────────────────────

@pytest.fixture
def nas(tmp_path, monkeypatch):
    state = tmp_path / "script" / "nomad-backup.d"
    state.mkdir(parents=True, mode=0o700)
    pool = tmp_path / "pool"
    (pool / "lab1").mkdir(parents=True)
    (pool / "lab2").mkdir()
    monkeypatch.setattr(N, "STATE", str(state))
    monkeypatch.setattr(N.os, "geteuid", lambda: 0)
    monkeypatch.setattr(N, "tool", lambda name: None if name == "midclt" else "/usr/bin/" + name)
    (state / "settings.json").write_text(json.dumps({
        "version": 1, "cluster": "hpcadmin@hpc1.example", "name": "nas1", "port": 22,
        "copies": [{"from": "/scratch/lab1", "to": str(pool / "lab1")}], "excludes": [".nfs*"]}))
    return state, pool


def answer(pool, **more):
    return {"ok": True, "name": "nas1", "copies": {"/scratch/lab1": str(pool / "lab1"),
                                                  "/scratch/lab2": str(pool / "lab2")},
            "excludes": ["Rtmp*/", ".nfs*"], "at": "1:15", "lead": "pi1", **more}


def test_fetch_shows_then_takes(nas, monkeypatch, capsys):
    state, pool = nas
    monkeypatch.setattr(N, "gate", lambda s, words, data=None, timeout=900: answer(pool))
    assert N.main(["fetch"]) == 0
    out = capsys.readouterr().out
    assert "2 folder(s), every night at 01:15" in out and "new: /scratch/lab2 ->" in out and "Nothing taken" in out
    assert len(json.loads((state / "settings.json").read_text())["copies"]) == 1
    assert N.main(["fetch", "--apply"]) == 0
    s = json.loads((state / "settings.json").read_text())
    assert len(s["copies"]) == 2 and s["at"] == "01:15" and s["excludes"] == ["Rtmp*/", ".nfs*"]
    assert s["cluster"] == "hpcadmin@hpc1.example" and "Taken" in capsys.readouterr().out
    assert N.main(["fetch", "--apply"]) == 0 and "has them already" in capsys.readouterr().out


@pytest.mark.parametrize("where", ["missing", "link", "parent", "relative"])
def test_fetch_never_writes_where_the_nas_hasnt_a_folder(nas, monkeypatch, where, tmp_path):
    state, pool = nas
    bad = {"missing": str(pool / "nope"), "parent": str(tmp_path / "script"), "relative": "pool/lab1"}.get(where)
    if where == "link":
        os.symlink(pool / "lab1", pool / "linked")
        bad = str(pool / "linked")
    got = answer(pool)
    got["copies"]["/scratch/lab2"] = bad
    monkeypatch.setattr(N, "gate", lambda s, words, data=None, timeout=900: got)
    with pytest.raises(SystemExit):
        N.main(["fetch", "--apply"])
    assert len(json.loads((state / "settings.json").read_text())["copies"]) == 1


def test_the_night_says_when_the_settings_differ(nas, monkeypatch):
    state, pool = nas
    sent = []

    def gate(s, words, data=None, timeout=900):
        if words[0] == "backup-settings":
            return answer(pool)
        if words[0] == "backup-list":
            return {"ok": True, "lead": "pi1", "entries": []}
        sent.append(json.loads(data))
        return {"ok": True}
    monkeypatch.setattr(N, "gate", gate)
    monkeypatch.setattr(N.subprocess, "run", lambda argv, **kw: types.SimpleNamespace(returncode=0, stdout=b"",
                                                                                       stderr=b""))
    assert N.main(["run"]) == 0
    assert sent[0]["settings"] == "differ" and [r["root"] for r in sent[0]["roots"]] == ["/scratch/lab1"]


def test_setup_keeps_the_folders_it_took(nas, monkeypatch, capsys):
    state, pool = nas
    monkeypatch.setattr(N.subprocess, "run", lambda argv, **kw: types.SimpleNamespace(returncode=0, stdout=b"",
                                                                                       stderr=b""))
    (state / "key").write_text("")
    assert N.main(["setup", "--cluster", "hpcadmin@hpc1.example", "--host-key",
                   "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHOSTHOSTHOSTHOSTHOSTHOSTHOST", "--name", "nas1",
                   "--apply"]) == 0
    assert json.loads((state / "settings.json").read_text())["copies"][0]["from"] == "/scratch/lab1"
    assert "1 folder(s)" in capsys.readouterr().out


def test_the_report_reader_is_unchanged_for_old_reports():
    people, run = B.parse_nomad({"nomad_backup": 1, "roots": [{"root": "/scratch/lab1", "listed": True}],
                                 "copies": [{"owner": "ann", "rc": 0, "sent": 1, "files": 2, "bytes": 3,
                                             "unreadable": 0}]})
    assert people[0]["ok"] is True and run["problems"] == []


def test_the_key_line_can_be_taken_out(tmp_path):
    from nomad.submit import remote
    ak = tmp_path / "authorized_keys"
    ak.write_text("other line\n" + f'restrict,command="x" {KEY}\n')
    status, lines = remote.remove_key(KEY, path=ak)
    assert status == "would-change" and len(ak.read_text().splitlines()) == 2
    status, _ = remote.remove_key(KEY, path=ak, apply=True)
    assert status == "changed" and ak.read_text() == "other line\n"
    assert remote.remove_key(KEY, path=ak)[0] == "absent"
    assert list(tmp_path.glob("authorized_keys.bak-*"))
