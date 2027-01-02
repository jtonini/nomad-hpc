"""1.100.0: Bring it back. A lab's PI (or its research assistant) asks that a
folder the lab's NAS holds a copy of come back to the cluster, from the
newest copy or a snapshot. The NAS, when it next looks, sends it into a new
folder beside where it was, written as the folder's owner: nothing is ever
written over, and the NAS's key writes nothing else."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
import types
from pathlib import Path

import pytest

from nomad.storage import nas_backups as NB
from nomad.storage import nas_pull as NP
from nomad.submit import gate as G
from nomad.submit import gate_backup as GB

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIB1pYlmT0kW7qsH6G8tXfJ4nT4mYy0Qm0a5W7F8n1lE9 nas1"
FLAGS = ["-logDtpre.iLsfxCIvu", "--numeric-ids", "--timeout=1800"]


def test_the_setting_is_off_unless_said_and_needs_the_lead_to_pick():
    base = {"copies": {"/home": "/mnt/p/h"}, "lead": "pi1", "chosen_by": "lead"}
    assert NB.one("nas1", base)[0]["bring_back"] is False
    assert NB.one("nas1", {**base, "bring_back": True})[0]["bring_back"] is True
    assert NB.one("nas1", {**base, "bring_back": "yes"})[1]
    assert "needs chosen_by" in " ".join(NB.one("nas1", {"copies": {"/home": "/mnt/p/h"}, "bring_back": True})[1])


# ── the gate ────────────────────────────────────────────────────────────────

@pytest.fixture
def lab(tmp_path, monkeypatch):
    root = tmp_path / "home"
    root.mkdir()
    (root / "ann").mkdir()
    toml = tmp_path / "nomad.toml"

    def settings(on=True):
        toml.write_text('[nas_backups.nas1]\nnas_key = "' + KEY + '"\nnas_address = "10.0.0.9"\n'
                        f'copies = {{ "{root}" = "/mnt/pool/copies/home" }}\nlead = "pi1"\nchosen_by = "lead"\n'
                        + ("bring_back = true\n" if on else ""))
        toml.chmod(0o600)
    settings()
    monkeypatch.setenv("NOMAD_GATE_CONFIG", str(toml))
    monkeypatch.setattr(G, "private_groups", lambda account: set(), raising=False)
    monkeypatch.setattr(G, "_account", lambda: "gateacct")
    monkeypatch.setattr(G, "_log", lambda m: None)
    monkeypatch.setattr(G, "state_dir", lambda: str(tmp_path / "state"))
    monkeypatch.setattr(G, "person", lambda name: types.SimpleNamespace(pw_name=name, pw_uid=5001, pw_gid=5001))
    monkeypatch.setattr(G, "_sudo", lambda: "/usr/bin/sudo")
    owners = {}
    monkeypatch.setattr(GB, "_person_or_none", lambda owner: owners.get(owner))
    calls = []
    place = {"where": "beside"}

    def run_(argv, **kw):
        calls.append(argv)
        if "bring-back-where" in argv:
            return subprocess.CompletedProcess(argv, 0, json.dumps({"ok": True, **place}) + "\n", "")
        return subprocess.CompletedProcess(argv, 0, "", "")
    return types.SimpleNamespace(root=str(root), toml=toml, settings=settings, owners=owners, run_=run_, calls=calls,
                                 tmp=tmp_path, place=place)


def _report(lab, copies, snapshots=None, at=None, dry=False):
    place = Path(GB._report_dir("nas1"))
    place.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%S", time.localtime(at or time.time()))
    row = {"root": lab.root, "dest": "/mnt/pool/copies/home"}
    if snapshots is not None:
        row["snapshots"] = snapshots
    (place / f"{stamp}.json").write_text(json.dumps({"nomad_backup": 1, "dry_run": dry, "roots": [row], "copies": [
        {"root": lab.root, "kind": "dir", "id": GB.token_of(n), "entry": n, "owner": o, "rc": rc, "unreadable": u}
        for n, o, rc, u in copies]}))


def ask(lab, op, **opts):
    got = {"--nas": "nas1", **{"--" + k: v for k, v in opts.items()}}
    return GB.bring_back_serve(op, got, "pi1", "/g/nomad-gate", "/usr/bin/sudo", lab.run_, {})


def test_what_the_nas_holds_comes_from_its_reports(lab):
    t = time.time()
    _report(lab, [("ann", "ann", 0, 0), ("bo", "bo", 23, 2), ("cy", "cy", 12, 0)],
            snapshots=[{"name": "auto-2027-01-01_03-00", "at": "2027-01-01T03:00:00"}, {"name": "bad name!", "at": None}],
            at=t - 86400)
    _report(lab, [("ann", "ann", 0, 0)], at=t)                       # a newer night without snapshots said
    _report(lab, [("dee", "dee", 0, 0)], at=t + 10, dry=True)        # a dry run: not a copy
    h = ask(lab, "nas-held", root=lab.root)
    assert h["on"] is True and h["nas"] == "nas1"
    assert [(f["name"], f["ok"], f["unreadable"]) for f in h["folders"]] == [("ann", True, 0), ("bo", False, 2)]
    assert h["snapshots"] == [{"name": "auto-2027-01-01_03-00", "at": "2027-01-01T03:00:00"}]
    with pytest.raises(G.Refused, match="not one of the folders"):
        ask(lab, "nas-held", root="/elsewhere")


def test_a_folder_is_asked_back_only_as_the_table_allows(lab):
    _report(lab, [("ann", "ann", 0, 0)], snapshots=[{"name": "auto-2027-01-01_03-00", "at": "2027-01-01T03:00:00"}])
    lab.settings(on=False)
    with pytest.raises(G.Refused, match="isn't turned on"):
        ask(lab, "bring-back", root=lab.root, entry=GB.token_of("ann"))
    lab.settings(on=True)
    with pytest.raises(G.Refused, match="holds a copy of that folder"):
        ask(lab, "bring-back", root=lab.root, entry=GB.token_of("zed"))
    with pytest.raises(G.Refused, match="not a snapshot"):
        ask(lab, "bring-back", root=lab.root, entry=GB.token_of("ann"), snapshot="auto-2026-12-01_03-00")
    # ann has no account here: as the lead
    rec = ask(lab, "bring-back", root=lab.root, entry=GB.token_of("ann"), snapshot="auto-2027-01-01_03-00",
              by="ra1")["record"]
    assert rec["state"] == "asked" and rec["as"] == "pi1" and rec["by"] == "ra1" and rec["snapshot_at"]
    assert rec["into"].startswith("ann.brought-back.") and bytes.fromhex(rec["into_hex"]).decode() == rec["into"]
    assert GB.TOKEN_RE.fullmatch(rec["id"])
    with pytest.raises(G.Refused, match="asked for already"):
        ask(lab, "bring-back", root=lab.root, entry=GB.token_of("ann"))
    listed = ask(lab, "bring-backs")
    assert [r["id"] for r in listed["brought_back"]] == [rec["id"]] and listed["on"] is True
    assert ask(lab, "bring-back-cancel", id=rec["id"])["record"]["state"] == "called off"
    with pytest.raises(G.Refused, match="only one still waiting"):
        ask(lab, "bring-back-cancel", id=rec["id"])
    # with an account the gate may act as, as its owner
    lab.owners["ann"] = types.SimpleNamespace(pw_name="ann")
    assert ask(lab, "bring-back", root=lab.root, entry=GB.token_of("ann"))["record"]["as"] == "ann"


def test_a_long_name_is_cut_on_a_characters_edge():
    n = GB.brought_name(("é" * 200).encode(), now=time.mktime((2027, 1, 2, 10, 5, 0, 0, 0, -1)))
    assert len(n) <= 255 and n.endswith(b".brought-back.20270102-1005") and n.decode()
    for bad in (b"", b"a/b.brought-back.x", b"..", b"plain", b"a\x00.brought-back.x"):
        with pytest.raises(G.Refused):
            GB._into_ok(bad)


def nas(lab, cmd, stdin=None):
    """The NAS's key's request, as sshd would hand it to the gate."""
    out = io.StringIO()
    execs = []
    old = sys.stdout
    sys.stdout = out
    try:
        code = GB.serve("/g/nomad-gate", None, "nas1", env={"SSH_ORIGINAL_COMMAND": cmd}, run_=lab.run_,
                        exec_=lambda path, argv, env: execs.append(argv), check_=lambda me: None,
                        stdin=io.BytesIO(stdin or b""), config=str(lab.toml))
    finally:
        sys.stdout = old
    text = out.getvalue().strip()
    return code, (json.loads(text.splitlines()[-1]) if text else None), execs


def test_the_nas_sends_only_what_was_asked_once_into_its_new_folder(lab, capsys):
    _report(lab, [("ann", "ann", 0, 0)])
    rec = ask(lab, "bring-back", root=lab.root, entry=GB.token_of("ann"))["record"]
    rid = rec["id"]
    code, doc, _ = nas(lab, "bring-back-list")
    assert doc == {"ok": True, "asked": [{"id": rid, "root": lab.root, "entry": rec["entry"], "snapshot": "",
                                          "at": rec["at"]}]}
    good = f"bring-back-receive --id {rid} -- rsync --server {' '.join(FLAGS)} . {lab.root}/{rid}/"
    for cmd, why in ((good.replace(f"{lab.root}/{rid}/", f"{lab.root}/ann/"), "ROOT/ID/"),
                     (good.replace("--server", "--server --sender"), "rsync's own request"),
                     (good.replace("-logDtpre.iLsfxCIvu", "-slogDtpre.iLsfxCIvu"), "-s"),
                     (good.replace("--numeric-ids", "--delete"), "--delete"),
                     (good.replace(rid, "@" + "0" * 24), "no request by that id"),
                     (f"bring-back-receive --id {rid} rsync --server . x/", "--rsync-path")):
        code, _doc, execs = nas(lab, cmd)
        assert code != 0 and not execs and why in capsys.readouterr().err, cmd
    code, _doc, execs = nas(lab, good)
    assert code == 0 and execs == [["/usr/bin/sudo", "-n", "-u", "pi1", "/g/nomad-gate", "run", "bring-back-into",
                                    "--root", lab.root, "--into-hex", rec["into_hex"], "--", *FLAGS]]
    assert [a for a in lab.calls if "bring-back-where" in a][-1][-4:] == ["--root", lab.root, "--name-hex",
                                                                          b"ann".hex()]
    code, _doc, execs = nas(lab, good)
    assert code != 0 and not execs and "each is sent once" in capsys.readouterr().err
    code, doc, _ = nas(lab, f"bring-back-done --id {rid}", json.dumps({"rc": 0, "files": 3, "bytes": 12}).encode())
    assert doc == {"ok": True, "state": "brought back"}
    r = ask(lab, "bring-backs")["brought_back"][0]
    assert (r["state"], r["files"], r["bytes"]) == ("brought back", 3, 12)
    # one the NAS couldn't send: failed, with why
    lab.owners["ann"] = types.SimpleNamespace(pw_name="ann")
    rid2 = ask(lab, "bring-back", root=lab.root, entry=GB.token_of("ann"))["record"]["id"]
    nas(lab, f"bring-back-done --id {rid2}", json.dumps({"rc": -1, "error": "no such snapshot here"}).encode())
    r = next(x for x in ask(lab, "bring-backs")["brought_back"] if x["id"] == rid2)
    assert r["state"] == "failed" and r["error"] == "no such snapshot here"


def test_one_the_nas_started_and_never_finished_is_failed_when_it_next_looks(lab):
    _report(lab, [("ann", "ann", 0, 0)])
    rid = ask(lab, "bring-back", root=lab.root, entry=GB.token_of("ann"))["record"]["id"]
    nas(lab, f"bring-back-receive --id {rid} -- rsync --server {' '.join(FLAGS)} . {lab.root}/{rid}/")
    _c, doc, _ = nas(lab, "bring-back-list")
    assert doc["asked"] == []
    r = ask(lab, "bring-backs")["brought_back"][0]
    assert r["state"] == "failed" and "stopped before it was done" in r["error"]


def test_where_its_place_takes_no_new_folder_it_comes_inside_the_folder(lab, capsys):
    _report(lab, [("ann", "ann", 0, 0)])
    rec = ask(lab, "bring-back", root=lab.root, entry=GB.token_of("ann"))["record"]
    lab.place.update(where="inside")
    _c, _d, execs = nas(lab, f"bring-back-receive --id {rec['id']} -- rsync --server {' '.join(FLAGS)} . "
                             f"{lab.root}/{rec['id']}/")
    assert execs[0][-len(FLAGS) - 4:-len(FLAGS)] == ["--into-hex", rec["into_hex"], "--inside-hex", b"ann".hex()] \
        or execs[0][-len(FLAGS) - 3:-len(FLAGS) - 1] == ["--inside-hex", b"ann".hex()]
    r = ask(lab, "bring-backs")["brought_back"][0]
    assert r["into"] == f"ann/{rec['into']}" and r["inside"] is True
    # nowhere at all: failed, and said
    lab.owners["ann"] = types.SimpleNamespace(pw_name="ann")
    nas(lab, f"bring-back-done --id {rec['id']}", json.dumps({"rc": 0}).encode())
    rec2 = ask(lab, "bring-back", root=lab.root, entry=GB.token_of("ann"))["record"]
    lab.place.clear()
    lab.place.update(where=None, why="ann can make a folder neither in /home nor in ann there")
    code, _d, execs = nas(lab, f"bring-back-receive --id {rec2['id']} -- rsync --server {' '.join(FLAGS)} . "
                               f"{lab.root}/{rec2['id']}/")
    assert code != 0 and not execs and "research computing can bring it back by hand" in capsys.readouterr().err
    r = next(x for x in ask(lab, "bring-backs")["brought_back"] if x["id"] == rec2["id"])
    assert r["state"] == "failed" and "neither in /home" in r["error"]


def test_the_run_side_says_where_it_can_make_the_new_folder(lab, monkeypatch):
    monkeypatch.setattr(G, "_uid", lambda: os.getuid())
    assert GB.where(lab.root, b"ann".hex()) == {"ok": True, "where": "beside"}
    real = os.access
    monkeypatch.setattr(GB.os, "access", lambda p, m: False if os.fsencode(p) == os.fsencode(lab.root) else real(p, m))
    assert GB.where(lab.root, b"ann".hex())["where"] == "inside"
    assert GB.where(lab.root, b"zed".hex())["where"] is None
    monkeypatch.setattr(GB, "_rsync", lambda: "/usr/bin/rsync")
    monkeypatch.setattr(GB, "gentle", lambda: [])
    execs = []
    into = b"ann.brought-back.20270102-1005"
    GB.receive(lab.root, into.hex(), FLAGS, exec_=lambda p, argv, env: execs.append(argv), inside_hex=b"ann".hex())
    assert (Path(lab.root) / "ann" / into.decode()).is_dir()
    with pytest.raises(G.Refused, match="No such file"):
        GB.receive(lab.root, into.hex(), FLAGS, exec_=lambda *a: None, inside_hex=b"zed".hex())
    (Path(lab.root) / "cy").symlink_to("/tmp")
    with pytest.raises(G.Refused, match="not a folder of"):
        GB.receive(lab.root, into.hex(), FLAGS, exec_=lambda *a: None, inside_hex=b"cy".hex())


def test_with_the_setting_off_the_nas_key_writes_nothing(lab, capsys):
    _report(lab, [("ann", "ann", 0, 0)])
    rid = ask(lab, "bring-back", root=lab.root, entry=GB.token_of("ann"))["record"]["id"]
    lab.settings(on=False)
    _c, doc, _ = nas(lab, "bring-back-list")
    assert doc == {"ok": True, "off": True, "asked": []}
    code, _doc, execs = nas(lab, f"bring-back-receive --id {rid} -- rsync --server {' '.join(FLAGS)} . {lab.root}/{rid}/")
    assert code != 0 and not execs and "isn't turned on" in capsys.readouterr().err


def test_the_run_side_makes_a_new_folder_and_never_writes_over_one(lab, monkeypatch):
    monkeypatch.setattr(GB, "_rsync", lambda: "/usr/bin/rsync")
    monkeypatch.setattr(GB, "gentle", lambda: [])
    into = b"ann.brought-back.20270102-1005"
    execs = []
    GB.receive(lab.root, into.hex(), FLAGS, exec_=lambda path, argv, env: execs.append(argv))
    made = Path(lab.root) / into.decode()
    assert made.is_dir() and oct(made.stat().st_mode & 0o777) == "0o700"
    assert execs[0] == [b"rsync", b"--server", *[f.encode() for f in FLAGS], b".", os.fsencode(str(made)) + b"/"]
    with pytest.raises(G.Refused, match="there already"):
        GB.receive(lab.root, into.hex(), FLAGS, exec_=lambda *a: None)
    with pytest.raises(G.Refused, match="not an option"):
        GB.receive(lab.root, b"x.brought-back.1".hex(), ["--delete"], exec_=lambda *a: None)


# ── the NAS ─────────────────────────────────────────────────────────────────

def test_the_nas_finds_a_folder_by_its_id_in_the_copy_or_a_snapshot(tmp_path):
    top = tmp_path / "pool"
    dest = top / "copies" / "home"
    (dest / "ann").mkdir(parents=True)
    snap = top / ".zfs" / "snapshot" / "auto-2027-01-01_03-00" / "copies" / "home" / "ann"
    snap.mkdir(parents=True)
    (top / ".zfs" / "snapshot" / "manual").mkdir()
    assert NP.dataset_root(str(dest)) == (str(top), "copies/home")
    assert NP.snapshots(str(dest)) == [{"name": "auto-2027-01-01_03-00", "at": "2027-01-01T03:00:00"},
                                       {"name": "manual", "at": None}]
    t = NP.token_of(b"ann")
    assert t == GB.token_of("ann")
    assert NP.held_dir(str(dest), t) == (os.fsencode(str(dest / "ann")), None)
    assert NP.held_dir(str(dest), t, "auto-2027-01-01_03-00")[0] == os.fsencode(str(snap))
    assert "no such snapshot" in NP.held_dir(str(dest), t, "auto-2026-01-01_03-00")[1]
    assert "holds no copy" in NP.held_dir(str(dest), NP.token_of(b"bo"))[1]
    assert NP.snapshots(str(tmp_path / "elsewhere")) == []


def test_the_bring_back_cron_job_is_apart_from_the_nights(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(NP, "STATE", str(tmp_path))
    (tmp_path / "settings.json").write_text(json.dumps({"cluster": "hpcadmin@hpc1.example.edu", "name": "nas1"}))
    me = os.path.abspath(NP.__file__)
    jobs = [{"id": 7, "command": f"/usr/bin/python3 -I {me} run"}]
    made = []
    monkeypatch.setattr(NP, "tool", lambda n: "/usr/bin/" + n)

    def midclt(*words):
        if words[0] == "cronjob.query":
            return jobs
        made.append(words)
        return {"id": 8}
    monkeypatch.setattr(NP, "_midclt", midclt)
    a = types.SimpleNamespace(bring_back=True, every=None, at=None, apply=False)
    NP.cmd_cron(a)
    assert "Would add a TrueNAS Cron Job, as root, every 10 minutes" in capsys.readouterr().out and not made
    a.apply = True
    NP.cmd_cron(a)
    want = json.loads(made[0][1])
    assert made[0][0] == "cronjob.create" and want["command"].endswith(f"{me} bring-back")
    assert want["schedule"]["minute"] == "*/10" and want["schedule"]["hour"] == "*"
    a.every = 7
    with pytest.raises(SystemExit):
        NP.cmd_cron(a)


# ── the whole way, with rsync ───────────────────────────────────────────────

FAKE_SSH = r'''#!{py}
import os, subprocess, sys
args = sys.argv[1:]
while args and args[0].startswith("-"):
    args = args[2:] if args[0] in ("-F", "-i", "-p", "-o", "-l") else args[1:]
cmd = " ".join(args[1:])
env = dict(os.environ, SSH_ORIGINAL_COMMAND=cmd)
sys.exit(subprocess.run([{py!r}, {gate!r}, "serve"], env=env).returncode)
'''

GATE = r'''#!{py}
import os, sys
sys.path.insert(0, {src!r})
from nomad.submit import gate as G
from nomad.submit import gate_backup as GB
G.state_dir = lambda: {state!r}
G._log = lambda m: None
G._sudo = lambda: {sudo!r}
G.person = lambda n: __import__("pwd").getpwuid(os.getuid())
G.private_groups = lambda a: set()
G.MIN_UID = 0
GB._rsync = lambda: "/usr/bin/rsync"
me = os.path.abspath(__file__)
if sys.argv[1] == "serve":
    sys.exit(GB.serve(me, None, "nas1", check_=lambda m: None, config={toml!r}))
sys.exit(GB.run(sys.argv[2:], me))
'''

SUDO = r'''#!/bin/sh
# a stand-in: -n -l -u USER ... (may act: yes); -n -u USER PROGRAM ARGS (as this account)
if [ "$2" = "-l" ]; then exit 0; fi
shift 3
exec "$@"
'''


def test_the_whole_way_with_rsync(tmp_path, monkeypatch):
    """The NAS script sends a folder from its copy (and from a snapshot)
    through the gate, as sshd and sudo would run it, with real rsync: it
    comes into a new folder with its files as they were, and a second try of
    the same request is refused."""
    if not os.path.exists("/usr/bin/rsync"):
        pytest.skip("no rsync")
    src = str(Path(__file__).resolve().parents[1])
    py = sys.executable
    cluster = tmp_path / "cluster" / "home"
    cluster.mkdir(parents=True)
    (cluster / "ann").mkdir()
    (cluster / "ann" / "now.txt").write_text("the folder as it is now")
    pool = tmp_path / "pool"
    dest = pool / "copies" / "home"
    (dest / "ann" / "sub").mkdir(parents=True)
    (dest / "ann" / "data.txt").write_text("last night's copy")
    (dest / "ann" / "sub" / "deep.txt").write_text("deep")
    os.utime(dest / "ann" / "data.txt", (1_700_000_000, 1_700_000_000))
    snap = pool / ".zfs" / "snapshot" / "auto-2027-01-01_03-00" / "copies" / "home" / "ann"
    snap.mkdir(parents=True)
    (snap / "data.txt").write_text("the copy of 1 January")
    state = tmp_path / "state"
    toml = tmp_path / "nomad.toml"
    toml.write_text('[nas_backups.nas1]\nnas_key = "' + KEY + '"\nnas_address = "10.0.0.9"\n'
                    f'copies = {{ "{cluster}" = "{dest}" }}\nlead = "pi1"\nchosen_by = "lead"\nbring_back = true\n')
    toml.chmod(0o600)
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    sudo = bin_ / "sudo"
    gate = bin_ / "nomad-gate"
    ssh = bin_ / "ssh"
    sudo.write_text(SUDO)
    gate.write_text(GATE.format(py=py, src=src, state=str(state), sudo=str(sudo), toml=str(toml)))
    ssh.write_text(FAKE_SSH.format(py=py, gate=str(gate)))
    for f in (sudo, gate, ssh):
        f.chmod(0o755)
    monkeypatch.setattr(G, "state_dir", lambda: str(state))
    monkeypatch.setattr(G, "_log", lambda m: None)
    monkeypatch.setattr(G, "private_groups", lambda a: set(), raising=False)
    monkeypatch.setenv("NOMAD_GATE_CONFIG", str(toml))
    monkeypatch.setattr(G, "_account", lambda: "gateacct")
    lead = __import__("pwd").getpwuid(os.getuid()).pw_name

    def ask_(entry, snapshot=""):
        got = {"--nas": "nas1", "--root": str(cluster), "--entry": entry, **({"--snapshot": snapshot} if snapshot else {})}
        return GB.bring_back_serve("bring-back", got, "pi1", str(gate), str(sudo),
                                   lambda a, **k: subprocess.CompletedProcess(a, 0, "", ""), {})["record"]
    # what the nights' reports said: ann copied, and the snapshot its dataset has
    place = Path(state) / "backups" / "nas1"
    place.mkdir(parents=True)
    (place / "20270102T005500.json").write_text(json.dumps({"nomad_backup": 1, "roots": [
        {"root": str(cluster), "snapshots": NP.snapshots(str(dest))}], "copies": [
        {"root": str(cluster), "kind": "dir", "id": GB.token_of("ann"), "entry": "ann", "owner": lead, "rc": 0,
         "unreadable": 0}]}))
    nstate = tmp_path / "nas-state"
    nstate.mkdir()
    (nstate / "settings.json").write_text(json.dumps({"cluster": f"{lead}@hpc1.example.edu", "name": "nas1",
                                                      "copies": [{"from": str(cluster), "to": str(dest)}]}))
    monkeypatch.setattr(NP, "STATE", str(nstate))
    monkeypatch.setattr(NP, "ssh_words", lambda s: [str(ssh)])
    monkeypatch.setattr(NP.os, "geteuid", lambda: 0)
    rec = ask_(GB.token_of("ann"))
    assert NP.cmd_bring_back(types.SimpleNamespace()) == 0
    back = cluster / rec["into"]
    assert (back / "data.txt").read_text() == "last night's copy" and (back / "sub" / "deep.txt").read_text() == "deep"
    assert int((back / "data.txt").stat().st_mtime) == 1_700_000_000               # as it was
    assert (cluster / "ann" / "now.txt").read_text() == "the folder as it is now"   # the folder itself untouched
    done = json.loads((Path(state) / "bring-back" / "nas1.json").read_text())
    assert [(r["state"], r["rc"]) for r in done] == [("brought back", 0)]
    # from the snapshot: its own new folder (a minute later: its own name)
    (Path(state) / "bring-back" / "nas1.json").write_text("[]")
    monkeypatch.setattr(GB.time, "localtime", lambda t=None: time.struct_time((2027, 1, 2, 10, 6, 0, 5, 2, 0)))
    rec2 = ask_(GB.token_of("ann"), "auto-2027-01-01_03-00")
    assert NP.cmd_bring_back(types.SimpleNamespace()) == 0
    assert (cluster / rec2["into"] / "data.txt").read_text() == "the copy of 1 January"
    # its new folder there already (say, made by hand): not written over
    (Path(state) / "bring-back" / "nas1.json").write_text("[]")
    rec3 = ask_(GB.token_of("ann"))
    assert rec3["into"] == rec2["into"]
    assert NP.cmd_bring_back(types.SimpleNamespace()) == 1
    r = json.loads((Path(state) / "bring-back" / "nas1.json").read_text())[0]
    assert r["state"] == "failed" and "there already" in r["error"]
    assert (cluster / rec2["into"] / "data.txt").read_text() == "the copy of 1 January"


# ── the Console, in the demo ────────────────────────────────────────────────

DEMO = '''
import json, os, sys, time
from pathlib import Path
where = Path(sys.argv[1])
from nomad.demo import console_demo_env
os.environ.update(console_demo_env(where))
from fastapi.testclient import TestClient
from nomad.console.app.main import app
from nomad.console.app.api.routes import nas_copies as NC
c = TestClient(app, base_url="http://127.0.0.1:8800")
def tok(who):
    return {"Authorization": "Bearer " + c.post("/api/auth/demo", json={"username": who}).json()["token"]}
hg, he, hb = tok("grace"), tok("eve"), tok("bob")
out = {}
got = c.get("/api/storage/lab/nas-copies/bring-back", headers=hg).json()
cp = got["copies"][0]
r = cp["roots"][0]
out["held"] = [cp["nas"], sorted(f["name"] for f in r["folders"]), len(r["snapshots"]) > 7, got["asked"]]
out["flag"] = {x["nas"]: x.get("bring_back") for x in c.get("/api/storage/lab/nas-copies", headers=hg).json()["copies"]}
def body(name, **more):
    f = next(f for f in r["folders"] if f["name"] == name)
    return {"site": cp["site"], "nas": cp["nas_copy"], "lead": "grace", "root": r["root"], "entry": f["id"], **more}
out["bob"] = c.post("/api/storage/lab/nas-copies/bring-back", headers=hb, json=body("alice")).status_code
out["pi_own"] = c.post("/api/storage/lab/nas-copies/bring-back", headers=he, json=body("grace")).status_code
out["eve_sees"] = sorted(f["name"] for f in c.get("/api/storage/lab/nas-copies/bring-back", headers=he).json()["copies"][0]["roots"][0]["folders"])
snap = r["snapshots"][2]["name"]
a = c.post("/api/storage/lab/nas-copies/bring-back", headers=he, json=body("alice", snapshot=snap))
rec = a.json()["record"]
out["asked"] = [a.status_code, rec["state"], rec["into"].startswith("alice.brought-back."), rec["snapshot"] == snap,
                rec["by"], "into_hex" in rec]
out["again"] = c.post("/api/storage/lab/nas-copies/bring-back", headers=hg, json=body("alice")).status_code
out["bad_snap"] = c.post("/api/storage/lab/nas-copies/bring-back", headers=hg, json=body("charlie", snapshot="auto-1999-01-01_03-00")).status_code
b = c.post("/api/storage/lab/nas-copies/bring-back", headers=hg, json=body("charlie")).json()["record"]
cancel = c.post("/api/storage/lab/nas-copies/bring-back/cancel", headers=hg,
                json={"site": cp["site"], "nas": cp["nas_copy"], "lead": "grace", "id": b["id"]})
out["cancel"] = [cancel.status_code, cancel.json()["record"]["state"]]
NC.BRING_SOON = 0
states = {x["name"]: x["state"] for x in c.get("/api/storage/lab/nas-copies/bring-back", headers=hg).json()["asked"]}
out["later"] = states
print(json.dumps(out))
'''


def test_the_demo_brings_a_folder_back(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "HOME": str(tmp_path / "home"),
           "PYTHONPATH": os.pathsep.join([str(root), os.environ.get("PYTHONPATH", "")])}
    where = tmp_path / "demo"
    r = subprocess.run([sys.executable, "-m", "nomad.cli", "demo", "--console", str(where), "--days", "2"],
                       capture_output=True, text=True, timeout=600, env=env, cwd="/")
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    r = subprocess.run([sys.executable, "-c", DEMO, str(where)], capture_output=True, text=True, timeout=300, env=env,
                       cwd="/")
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["held"] == ["nas-02", ["alice", "charlie", "eve", "grace"], True, []]
    assert out["flag"]["nas-02"] is True and not any(v for k, v in out["flag"].items() if k != "nas-02")
    assert out["bob"] == 403 and out["pi_own"] == 403
    assert out["eve_sees"] == ["alice", "charlie", "eve"]
    assert out["asked"] == [200, "asked", True, True, "eve", False]
    assert out["again"] == 409 and out["bad_snap"] == 409
    assert out["cancel"] == [200, "called off"]
    assert out["later"] == {"alice": "brought back", "charlie": "called off"}
