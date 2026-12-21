# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.89.0: a lab's NAS copy from a cluster's /home and /scratch, where every
person has a folder: only the lab's people's folders.

- ``people = "GROUP"`` in [nas_backups.NAME]: the gate lists only the folders
  owned by the group's members and by the lead (never the loose files at the
  top), the PI's picker shows only those, and backup-send refuses anything
  else, chosen or not.
- A gate request's end is in the audit log before its answer is shown (a busy
  machine showed the answer first, and a test read the log in between).
"""
from __future__ import annotations

import json
import os
import pwd
import sys
import types
from pathlib import Path

import pytest
from click.testing import CliRunner

from nomad.storage import nas_backups as NB
from nomad.submit import gate as G
from nomad.submit import gate_backup as GB

ME = pwd.getpwuid(os.getuid()).pw_name
KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIEeq54xZenMjvOum3+N5MOKEuZ2c468lA5erY9swaivx nomad-backup@nas1"
TABLE = {"copies": {"/home": "/mnt/pool/lab1/hpc-home"}, "lead": "pi1", "chosen_by": "lead", "people": "pi1$"}
FLAGS = ["-logDtpre.LsfxCIvu", "--timeout=1800", "--numeric-ids"]


def test_the_tables_people():
    got, problems = NB.one("nas1", TABLE)
    assert not problems and got["people"] == "pi1$"
    assert NB.one("nas1", {k: v for k, v in TABLE.items() if k != "people"})[0]["people"] is None
    for bad, why in (({"people": "a lab"}, "people, a group"), ({"people": 7}, "people, a group"),
                     ({"lead": None, "chosen_by": None}, "people needs lead")):
        raw = {k: v for k, v in {**TABLE, **bad}.items() if v is not None}
        got, problems = NB.one("nas1", raw)
        assert got is None and any(why in p for p in problems), (bad, problems)


def test_who_is_one_of_the_labs_people(monkeypatch):
    import grp
    group = types.SimpleNamespace(gr_mem=["ann"], gr_gid=4242)
    monkeypatch.setattr(grp, "getgrnam", lambda n: group if n == "pi1$" else (_ for _ in ()).throw(KeyError(n)))
    gids = {"bo": 4242, "cy": 100}
    monkeypatch.setattr(pwd, "getpwnam", lambda n: types.SimpleNamespace(pw_gid=gids[n]) if n in gids
                        else (_ for _ in ()).throw(KeyError(n)))
    assert NB.in_lab("pi1", "pi1$", "pi1")                 # the lead
    assert NB.in_lab("ann", "pi1$", "pi1")                 # a member
    assert NB.in_lab("bo", "pi1$", "pi1")                  # the group is their own
    assert not NB.in_lab("cy", "pi1$", "pi1") and not NB.in_lab("dee", "pi1$", "pi1") and not NB.in_lab("", "pi1$", "pi1")
    assert NB.in_lab("pi1", "gone$", "pi1") and not NB.in_lab("ann", "gone$", "pi1")


def test_the_listing_words_in_any_order():
    w = GB._list_words(["--root", "/home", "--lead", "pi1", "--people", "pi1$", "--all", "--choice", "nas1",
                        "--until", "nothing"])
    assert (w["people"], w["choice"], w["until"], w["all"]) == ("pi1$", "nas1", "nothing", True)
    assert GB._list_words(["--root", "/home", "--lead", "pi1", "--people", "pi1$"])["choice"] is None
    for bad in (["--people", "a b"], ["--choice", "nas1"], ["--until", "nothing"], ["--people", "x", "--people", "y"],
                ["--all", "--all"], ["--whatever", "1"]):
        with pytest.raises(G.Refused):
            GB._list_words(["--root", "/home", "--lead", "pi1", *bad])


def _doc(root, lead):
    entries = [{"name": n, "kind": k, "owner": o, "id": GB.token_of(n) if k == "dir" else "@files", "as": o}
               for n, k, o in (("ann", "dir", "ann"), ("cy", "dir", "cy"), ("pi1", "dir", "pi1"),
                               ("README", "file", "root"), ("old", "link", "ann"))]
    return {"root": root, "lead": lead, "entries": entries, "more": False}


def test_only_the_labs_peoples_folders_are_listed(monkeypatch, tmp_path):
    monkeypatch.setattr(GB, "list_root", _doc)
    monkeypatch.setattr(NB, "in_lab", lambda owner, group, lead, cache=None: owner in ("ann", "pi1"))
    monkeypatch.setenv("HOME", str(tmp_path))
    doc = GB.listed(["--root", "/home", "--lead", "pi1", "--people", "pi1$"])
    assert [e["name"] for e in doc["entries"]] == ["ann", "pi1"] and doc["people"] == "pi1$"     # no files, no link
    doc = GB.listed(["--root", "/home", "--lead", "pi1", "--people", "pi1$", "--choice", "nas1", "--until",
                     "nothing", "--all"])
    assert [(e["name"], e["chosen"]) for e in doc["entries"]] == [("ann", False), ("pi1", False)]
    assert doc["files"] is False
    # Before they pick, "everything" is still only the lab's people's
    doc = GB.listed(["--root", "/home", "--lead", "pi1", "--people", "pi1$", "--choice", "nas1", "--until",
                     "everything"])
    assert [e["name"] for e in doc["entries"]] == ["ann", "pi1"]


class Ran:
    def __init__(self, entries):
        self.calls, self.entries = [], entries

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        if "-l" in argv:
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        return types.SimpleNamespace(returncode=0, stderr="", stdout=json.dumps(
            {"ok": True, "root": "/home", "lead": "pi1", "entries": self.entries}))


def test_the_nas_is_sent_none_of_anyone_elses(monkeypatch, capsys):
    monkeypatch.setattr(G, "person", lambda name: types.SimpleNamespace(pw_name=name, pw_uid=5001))
    monkeypatch.setattr(G, "_sudo", lambda: "/usr/bin/sudo")
    monkeypatch.setattr(G, "_log", lambda msg: None)
    # people without chosen_by: everything of the lab's people, still checked at each send
    table = {k: v for k, v in TABLE.items() if k != "chosen_by"}
    monkeypatch.setattr(GB, "nas_settings", lambda name, config: NB.one("nas1", table)[0])
    ann = GB.token_of("ann")
    ran = Ran([{"id": ann, "name": "ann", "owner": "ann", "as": "ann"}])

    def serve(cmd, **kw):
        return GB.serve("/g/nomad-gate", None, "nas1", env={"SSH_ORIGINAL_COMMAND": cmd}, check_=lambda me: None,
                        config="/x/nomad.toml", run_=ran, **kw)
    assert serve("backup-list --root /home") == 0
    assert ran.calls[-1][-2:] == ["--people", "pi1$"] and "--choice" not in ran.calls[-1]
    capsys.readouterr()
    sent = []
    assert serve(f"backup-send --as ann -- rsync --server --sender {' '.join(FLAGS)} . /home/{ann}/",
                 exec_=lambda p, argv, env: sent.append(argv)) == 0 and sent
    sent.clear()
    cy = GB.token_of("cy")
    assert serve(f"backup-send --as cy -- rsync --server --sender {' '.join(FLAGS)} . /home/{cy}/",
                 exec_=lambda *a: sent.append(a)) != 0
    assert not sent and "not one of the folders the lead chose" in capsys.readouterr().err


def test_the_hub_asks_with_the_labs_people_and_learns_no_group(tmp_path, monkeypatch):
    toml = tmp_path / "nomad.toml"
    toml.write_text('[nas_backups.nas1]\nnas_key = "' + KEY + '"\nnas_address = "10.0.0.9"\n'
                    'copies = { "/home" = "/mnt/p/home", "/scratch" = "/mnt/p/scratch" }\nlead = "pi1"\n'
                    'chosen_by = "lead"\npeople = "pi1$"\n')
    toml.chmod(0o600)
    monkeypatch.setenv("NOMAD_GATE_CONFIG", str(toml))
    monkeypatch.setattr(G, "private_groups", lambda account: set(), raising=False)
    monkeypatch.setattr(G, "_account", lambda: ME)
    (c,) = GB.for_lead("nas-copies", {}, "pi1")
    assert c["people"] is True and "group" not in c and c["roots"] == ["/home", "/scratch"]
    words = GB.for_lead("nas-folders", {"--nas": "nas1", "--root": "/scratch"}, "pi1")
    assert words[-3:] == ["--people", "pi1$", "--all"] and words[:3] == ["backup-list", "--root", "/scratch"]


def test_nas_backup_writes_the_labs_people(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / ".ssh").mkdir(parents=True)
    home.chmod(0o700)
    gate = tmp_path / "sw" / "bin" / "nomad-gate"
    gate.parent.mkdir(parents=True)
    gate.write_text("#!/bin/sh\n")
    gate.chmod(0o755)
    toml = tmp_path / "nomad.toml"
    toml.write_text('[general]\ncluster_name = "hpc1"\n')
    monkeypatch.setenv("HOME", str(home))
    from nomad.cli import cli
    run = lambda *a: CliRunner().invoke(cli, ["-c", str(toml), "storage", "nas-backup", *a])   # noqa: E731
    r = run("nas1", "--nas-key", KEY, "--nas-address", "10.0.0.9", "--copy", "/home=/mnt/p/home",
            "--copy", "/scratch=/mnt/p/scratch", "--lead", "pi1", "--gate", str(gate), "--chosen-by", "lead",
            "--people", "pi1$", "--apply")
    assert r.exit_code == 0, r.output
    assert "Only the folders of pi1$'s people (and pi1's) are offered and copied." in r.output
    assert NB.load_toml(str(toml))["nas_backups"]["nas1"]["people"] == "pi1$"
    r = run("nas1", "--people", "none", "--apply")
    assert "people" not in NB.load_toml(str(toml))["nas_backups"]["nas1"]
    assert run("nas1", "--people", "two words", "--apply").exit_code != 0


# ── the audit log before the answer ─────────────────────────────────────────

def test_a_requests_end_is_logged_before_its_answer_is_shown(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    sys.path.insert(0, str(Path(__file__).resolve().parent / "console"))
    import test_console_fix148 as F
    from nomad.console.app.api.routes import submit
    w = F.world.__wrapped__(monkeypatch, tmp_path)
    seen = []

    async def log_action(**kw):
        if kw.get("action", "").endswith("_end"):
            with submit._LOCK:
                seen.append(any(v.get("answer") for v in submit._ASKED.values()))
        w.audit.append(kw)
    monkeypatch.setattr(submit, "log_action", log_action)
    a = F._ask(w, site="labws01", op="start", script="/home/sam/job.sh", sha256=F.H, cpus=2, mem="4G",
               time="2:00:00")
    assert a["ok"] and seen == [False]
    assert [x["action"] for x in w.audit] == ["gate_start", "gate_start_end"]
