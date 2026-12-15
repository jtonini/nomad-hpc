"""1.80.0: a lab's NAS copies the lab's folders from a cluster each night.

nomad-gate gets a backup mode (nomad.submit.gate_backup): a key only the NAS
holds lists the lab's folders as its lead and lets rsync read each folder as
its owner, through a short list of rsync options that only read; it keeps
the NAS's report. nomad-backup.py (nomad.storage.nas_pull) runs on the NAS:
it never deletes there. The backup_results collector reads the reports
(format nomad), counts a result file it can't read apart, and a PI's list
marks the line holding the lab's folders.
"""
import json
import os
import pwd
import sqlite3
import types
from datetime import datetime, timedelta

import pytest
from click.testing import CliRunner

from nomad.collectors import backup_results as B
from nomad.storage import nas_pull as N
from nomad.submit import gate as G
from nomad.submit import gate_backup as GB

ME = pwd.getpwuid(os.getuid()).pw_name
FLAGS = ["-logDtpre.LsfxCIvu", "--timeout=1800", "--numeric-ids"]


def pw(name, uid=5001, gid=5001):
    return types.SimpleNamespace(pw_name=name, pw_uid=uid, pw_gid=gid, pw_dir=f"/home/{name}")


# ── the key's line ──────────────────────────────────────────────────────────

def test_the_keys_line_and_its_words():
    assert GB.backup_argv(["--edit"]) is None
    assert GB.backup_argv(["--backup", "/scratch/lab1,/scratch/lab2", "--name", "nas1"]) == {
        "roots": ["/scratch/lab1", "/scratch/lab2"], "name": "nas1", "lead": None}
    assert GB.backup_argv(["--name", "nas1", "--lead", "ann", "--backup", "/scratch/lab1"])["lead"] == "ann"
    for bad in (["--backup", "/", "--name", "x"], ["--backup", "/a/../b", "--name", "x"], ["--backup", "/a b", "--name", "x"],
                ["--backup", "/a", "--name", "x y"], ["--backup", "/a"], ["--backup", "/a", "--name", "x", "--edit", "1"],
                ["--backup", "/a", "--name", "x", "--lead", "Not A Name"]):
        with pytest.raises(ValueError):
            GB.backup_argv(bad)
    assert GB.forced_command("/opt/g/bin/nomad-gate", ["/scratch/lab1", "/scratch/lab1"], "nas1", "ann") == \
        "/opt/g/bin/nomad-gate serve --backup /scratch/lab1 --name nas1 --lead ann"


def test_install_key_writes_the_nas_line_and_keeps_the_hubs(tmp_path, monkeypatch):
    from nomad.submit import remote
    monkeypatch.setattr(remote, "forced_command", lambda *a, **k: "x")
    ak = tmp_path / "authorized_keys"
    hub = "restrict,command=\"/opt/g/bin/nomad-gate serve --edit\",from=\"10.0.0.1\" ssh-ed25519 " \
          "AAAAC3NzaC1lZDI1NTE5AAAAIHUBHUBHUBHUBHUBHUBHUBHUBHUBHUBHUBHUBHUBHUBH hub"
    ak.write_text(hub + "\n")
    key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAINASNASNASNASNASNASNASNASNASNASNASNASNASNASN nomad-backup@nas1"
    status, lines = remote.install_key(key, origins="10.0.0.9", gate_path="/opt/g/bin/nomad-gate", path=ak,
                                       backup={"roots": ["/scratch/lab1"], "name": "nas1", "lead": None})
    assert status == "would-change" and "Nothing written" in lines[-1]
    status, _ = remote.install_key(key, origins="10.0.0.9", gate_path="/opt/g/bin/nomad-gate", path=ak, apply=True,
                                   backup={"roots": ["/scratch/lab1"], "name": "nas1", "lead": None})
    text = ak.read_text().splitlines()
    assert status == "changed" and text[0] == hub
    assert text[1].startswith('restrict,command="/opt/g/bin/nomad-gate serve --backup /scratch/lab1 --name nas1",'
                              'from="10.0.0.9" ssh-ed25519 ')
    again, _ = remote.install_key(key, origins="10.0.0.9", gate_path="/opt/g/bin/nomad-gate", path=ak, apply=True,
                                  backup={"roots": ["/scratch/lab1"], "name": "nas1", "lead": None})
    assert again == "present"
    with pytest.raises(ValueError):
        remote.install_key(key, origins=None, gate_path="/opt/g/bin/nomad-gate", path=ak,
                           backup={"roots": ["/scratch/lab1"], "name": "nas1", "lead": None})


# ── rsync's words ───────────────────────────────────────────────────────────

def test_only_options_that_read():
    assert GB.check_flags(FLAGS) == FLAGS
    assert GB.check_flags(["-nlHogDtpAXrxze.iLsfxCIvu", "--info=STATS2", "--bwlimit=51200", "--compress-level=3"])
    for bad in (["-slogDtpre.iLsfxCIvu"], ["-lLogDtpre.i"], ["-logDtpRe.Ls"], ["-logDtpre.L", "-v"],
                ["--remove-source-files"], ["--log-file=/tmp/x"], ["--files-from=-"], ["--temp-dir=/tmp"],
                ["--timeout=x"], ["-a"]):
        with pytest.raises(G.Refused):
            GB.check_flags(bad)


def test_a_folder_is_named_by_its_id():
    t = GB.token_of("ann")
    assert len(t) == 25 and t.startswith("@") and GB.token_of(b"ann") == t
    words = ["rsync", "--server", "--sender", *FLAGS, ".", f"/scratch/lab1/{t}/"]
    assert GB.rsync_words(words, ["/scratch/lab1"]) == (FLAGS, "/scratch/lab1", t)
    assert GB.rsync_words(words[:-1] + ["/scratch/lab1/@files/"], ["/scratch/lab1"])[2] == "@files"
    for path in ("/scratch/lab1/ann/", "/scratch/lab2/@files/", "/scratch/lab1/@files", "/scratch/@files/",
                 f"/scratch/lab1/{t}/x/"):
        with pytest.raises(G.Refused):
            GB.rsync_words(words[:-1] + [path], ["/scratch/lab1"])
    for w in (["sh", "-c", "id"], ["rsync", "--server", "-logDtpr", ".", "/scratch/lab1/@files/"],
              ["rsync", "--server", "--sender", "-slogDtpre.iLsfxCIvu"],
              ["rsync", "--server", "--sender", *FLAGS, ".", "/scratch/lab1/@files/", "/etc/"]):
        with pytest.raises(G.Refused):
            GB.rsync_words(w, ["/scratch/lab1"])


# ── serve (the cluster's account) ───────────────────────────────────────────

class Ran:
    def __init__(self, out='{"ok": true, "root": "/scratch/lab1", "lead": "ann", "entries": []}', code=0, pre=0):
        self.calls, self.out, self.code, self.pre = [], out, code, pre

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        if "-l" in argv:
            return types.SimpleNamespace(returncode=self.pre, stdout="", stderr="")
        return types.SimpleNamespace(returncode=self.code, stdout=self.out, stderr="")


@pytest.fixture
def served(monkeypatch, tmp_path):
    monkeypatch.setattr(G, "person", lambda name: pw(name) if name not in G.NEVER else (_ for _ in ()).throw(
        G.Refused(f"not for {name}")))
    monkeypatch.setattr(G, "_sudo", lambda: "/usr/bin/sudo")
    monkeypatch.setattr(G, "state_dir", lambda: str(tmp_path / "state"))
    monkeypatch.setattr(G, "_log", lambda msg: None)

    def serve(cmd, lead="ann", **kw):
        env = {"SSH_ORIGINAL_COMMAND": cmd}
        return GB.serve("/opt/g/bin/nomad-gate", ["/scratch/lab1"], "nas1", lead, env=env,
                        check_=lambda me: None, **kw)
    return serve


def test_listing_is_as_the_lead(served, capsys):
    ran = Ran()
    assert served("backup-list --root /scratch/lab1", run_=ran) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert ran.calls[-1] == ["/usr/bin/sudo", "-n", "-u", "ann", "/opt/g/bin/nomad-gate", "run", "backup-list",
                             "--root", "/scratch/lab1", "--lead", "ann"]
    assert served("backup-list --root /scratch", run_=ran) == 2
    assert "one of the folders this key may copy" in capsys.readouterr().out
    assert served("backup-list --root /scratch/lab1", run_=Ran(pre=1)) == 5
    assert "may not act as ann" in capsys.readouterr().out


def test_sending_replaces_the_gate_with_sudo_as_the_person(served, capsys):
    t = GB.token_of("bo")
    got = []
    code = served(f"backup-send --as bo -- rsync --server --sender {' '.join(FLAGS)} . /scratch/lab1/{t}/",
                  run_=Ran(), exec_=lambda path, argv, env: got.append((path, argv, env)))
    assert code == 0 and capsys.readouterr().out == ""            # standard output is rsync's own
    path, argv, env = got[0]
    assert path == "/usr/bin/sudo" and env["PATH"] == G.TOOL_PATH
    assert argv == ["/usr/bin/sudo", "-n", "-u", "bo", "/opt/g/bin/nomad-gate", "run", "backup-send", "--root",
                    "/scratch/lab1", "--entry", t, "--lead", "ann", "--", *FLAGS]
    for cmd, why in ((f"backup-send --as root -- rsync --server --sender {FLAGS[0]} . /scratch/lab1/{t}/", "not for root"),
                     (f"backup-send --as bo -- rsync --server --sender -slogDtpre.i . /scratch/lab1/{t}/", "-s"),
                     ("backup-send --as bo -- sh -c id", "rsync's own request"),
                     (f"backup-send --as bo rsync --server --sender {FLAGS[0]} . /scratch/lab1/{t}/", "--rsync-path")):
        got.clear()
        assert served(cmd, run_=Ran(), exec_=lambda *a: got.append(a)) != 0
        out = capsys.readouterr()
        assert out.out == "" and why in out.err and not got


def test_nothing_else_is_served(served, capsys):
    for cmd in ("ls --dir /scratch", "submit --script /x --sha256 " + "a" * 64, "version --user ann", ""):
        assert served(cmd, run_=Ran()) == 2
        assert "not something this key may ask" in capsys.readouterr().out
    assert served("version", run_=Ran()) == 0
    v = json.loads(capsys.readouterr().out)
    assert v["backup"] is True and v["roots"] == ["/scratch/lab1"] and v["name"] == "nas1"


def test_the_report_is_kept_and_pruned(served, capsys, tmp_path, monkeypatch):
    import io
    rep = json.dumps({"nomad_backup": 1, "copies": []}).encode()
    assert served("backup-report", stdin=io.BytesIO(rep)) == 0
    kept = json.loads(capsys.readouterr().out)["kept"]
    place = tmp_path / "state" / "backups" / "nas1"
    assert (place / kept).read_bytes() == rep and oct((place / kept).stat().st_mode)[-3:] == "600"
    for bad in (b"not json", b'{"other": 1}', b"[1]"):
        assert served("backup-report", stdin=io.BytesIO(bad)) == 2
        capsys.readouterr()
    assert served("backup-report extra", stdin=io.BytesIO(rep)) == 2
    capsys.readouterr()
    monkeypatch.setattr(GB, "KEEP_REPORTS", 3)
    for i in range(5):
        GB.keep_report("nas1", rep, now=1_700_000_000 + i * 86400)
    assert len(list(place.glob("*.json"))) == 3


def test_the_gate_routes_serve_backup(monkeypatch):
    seen = {}
    monkeypatch.setattr(GB, "serve", lambda me, roots, name, lead: seen.update(roots=roots, name=name, lead=lead) or 0)
    assert G.main(["serve", "--backup", "/scratch/lab1", "--name", "nas1"], me="/opt/g/bin/nomad-gate") == 0
    assert seen == {"roots": ["/scratch/lab1"], "name": "nas1", "lead": None}
    assert G.main(["serve", "--backup", "/", "--name", "nas1"], me="/opt/g/bin/nomad-gate") == 2


# ── run (as the lead, or a folder's owner) ──────────────────────────────────

@pytest.fixture
def lab(tmp_path, monkeypatch):
    root = tmp_path / "lab1"
    (root / "ann").mkdir(parents=True)
    (root / "ann" / "a.txt").write_text("a")
    (root / "notes.txt").write_text("n")
    os.symlink("/etc", root / "etclink")
    monkeypatch.setattr(G, "_uid", lambda: os.getuid())
    return str(root)


def test_the_list_names_folders_by_id(lab):
    got = GB.list_root(lab, ME)
    rows = {r["name"]: r for r in got["entries"]}
    assert rows["ann"]["kind"] == "dir" and rows["ann"]["id"] == GB.token_of("ann")
    assert rows["ann"]["raw"] == b"ann".hex()
    assert rows["notes.txt"]["id"] == "@files" and rows["notes.txt"]["as"] == ME
    assert rows["etclink"]["kind"] == "link" and rows["etclink"]["id"] == "@files"
    with pytest.raises(G.Refused):
        GB.list_root(lab + "/../lab1", ME)


def test_send_reads_the_folder_itself_and_never_a_link(lab, monkeypatch):
    monkeypatch.setattr(GB, "_rsync", lambda: "/usr/bin/rsync")
    got = []
    GB.send(lab, GB.token_of("ann"), ME, FLAGS, exec_=lambda p, argv, env: got.append(argv))
    assert got[0] == [b"rsync", b"--server", b"--sender", *[f.encode() for f in FLAGS], b".",
                      os.fsencode(lab + "/ann/")]
    GB.send(lab, "@files", ME, FLAGS, exec_=lambda p, argv, env: got.append(argv))
    assert got[1][-1] == os.fsencode(lab + "/")
    for token in (GB.token_of("etclink"), GB.token_of("notes.txt"), GB.token_of("gone")):
        with pytest.raises(G.Refused):
            GB.send(lab, token, ME, FLAGS, exec_=lambda *a: None)
    monkeypatch.setattr(GB, "_lead_uid", lambda lead: os.getuid() + 1)
    with pytest.raises(G.Refused, match="lead"):
        GB.send(lab, "@files", ME, FLAGS, exec_=lambda *a: None)
    with pytest.raises(G.Refused):
        GB.send(lab, GB.token_of("ann"), ME, ["--remove-source-files"], exec_=lambda *a: None)


# ── nomad-backup.py (on the NAS) ────────────────────────────────────────────

STATS = """Number of files: 1,205 (reg: 1,202, dir: 3)
Number of created files: 3 (reg: 3)
Number of regular files transferred: 12
Total file size: 3,150,623 bytes
Total transferred file size: 4,096 bytes
"""
DENIED = 'rsync: [sender] send_files failed to open "/scratch/lab1/bo/x.dat": Permission denied (13)\n' \
         "rsync error: some files/attrs were not transferred (see previous errors) (code 23) at main.c(1338)\n"


def test_reading_rsyncs_counts():
    got = N.parse_stats(STATS, DENIED)
    assert (got["files"], got["sent"], got["total_bytes"], got["bytes"], got["unreadable"]) == (1202, 12, 3150623, 4096, 1)
    assert got["_denied"] == {"/scratch/lab1/bo/x.dat"}
    old = N.parse_stats("Number of files: 40\nNumber of files transferred: 2\nTotal file size: 9 bytes\n", "")
    assert (old["files"], old["sent"], old["total_bytes"]) == (40, 2, 9)
    assert N._reason("x\nnomad-gate: no such folder in /scratch/lab1 now\nrsync error: ...") \
        == "nomad-gate: no such folder in /scratch/lab1 now"


def test_copies_are_cluster_folder_to_nas_folder():
    assert N.parse_copy("/scratch/lab1=/mnt/pool/lab1/") == {"from": "/scratch/lab1", "to": "/mnt/pool/lab1"}
    for bad in ("/scratch/lab1", "scratch=/mnt/x", "/a/../b=/mnt/x", "/a=/mnt/../etc", "/a=/", "/a=rel"):
        with pytest.raises(SystemExit):
            N.parse_copy(bad)


@pytest.fixture
def nas(tmp_path, monkeypatch):
    state = tmp_path / "state"
    state.mkdir(mode=0o700)
    dest = tmp_path / "pool" / "lab1"
    dest.mkdir(parents=True)
    monkeypatch.setattr(N, "STATE", str(state))
    monkeypatch.setattr(N.os, "geteuid", lambda: 0)
    (state / "settings.json").write_text(json.dumps({
        "version": 1, "cluster": "hpcadmin@hpc1.example", "name": "nas1", "port": 22,
        "copies": [{"from": "/scratch/lab1", "to": str(dest)}], "excludes": ["Rtmp*/", ".nfs*"]}))
    return state, dest


def test_the_nightly_copy_never_deletes_and_reports(nas, monkeypatch):
    state, dest = nas
    entries = [{"name": "ann", "raw": b"ann".hex(), "kind": "dir", "owner": "ann", "uid": 5001, "as": "ann",
                "id": GB.token_of("ann")},
               {"name": "bo", "raw": b"bo".hex(), "kind": "dir", "owner": "bo", "uid": 5002, "as": "bo",
                "id": GB.token_of("bo")},
               {"name": "gone", "raw": b"gone".hex(), "kind": "dir", "owner": "gone", "uid": 5003, "as": "gone",
                "id": GB.token_of("gone")},
               {"name": "notes.txt", "raw": b"notes.txt".hex(), "kind": "file", "owner": "pi", "uid": 5000,
                "as": "pi", "id": "@files"}]
    asked, reports = [], []

    def gate(s, words, data=None, timeout=900):
        if words[0] == "backup-settings":
            return {"ok": False, "error": "this key's settings aren't in nomad.toml"}
        if words[0] == "backup-list":
            return {"ok": True, "lead": "pi", "entries": entries}
        reports.append(json.loads(data))
        return {"ok": True, "kept": "x.json"}
    monkeypatch.setattr(N, "gate", gate)
    monkeypatch.setattr(N, "tool", lambda name: "/usr/bin/" + name)

    def run(argv, **kw):
        asked.append(argv)
        as_ = argv[argv.index("--rsync-path") + 1].split()[2]
        src = argv[-2]
        if src.endswith(GB.token_of("bo") + "/") and as_ == "bo":
            return types.SimpleNamespace(returncode=23, stdout=STATS.encode(), stderr=DENIED.encode())
        if src.endswith(GB.token_of("gone") + "/") and as_ == "gone":
            return types.SimpleNamespace(returncode=12, stdout=b"", stderr=b"nomad-gate: can't list /scratch/lab1 as gone\n")
        return types.SimpleNamespace(returncode=0, stdout=STATS.encode(), stderr=b"")
    monkeypatch.setattr(N.subprocess, "run", run)
    code = N.main(["run"])
    assert code == 0
    assert all(not any(isinstance(w, str) and w.startswith(("--delete", "--remove")) for w in a) for a in asked)
    first = asked[0]
    assert first[-2] == "hpcadmin@hpc1.example:/scratch/lab1/@files/" and "--exclude=/*/" in first
    assert first[-1] == os.fsencode(str(dest)) + b"/"
    assert ["--rsync-path", "backup-send --as pi -- rsync"] == first[first.index("--rsync-path"):first.index("--rsync-path") + 2]
    ann = next(a for a in asked if a[-2].endswith(GB.token_of("ann") + "/"))
    assert ann[-1] == os.fsencode(str(dest)) + b"/ann/" and "--exclude=Rtmp*/" in ann
    # bo's folder: what bo couldn't read, read again as the lead; gone's: refused as gone, then as the lead
    assert [a[a.index("--rsync-path") + 1].split()[2] for a in asked if a[-2].endswith(GB.token_of("bo") + "/")] == ["bo", "pi"]
    assert [a[a.index("--rsync-path") + 1].split()[2] for a in asked if a[-2].endswith(GB.token_of("gone") + "/")] == ["gone", "pi"]
    rep = reports[0]
    assert rep["nomad_backup"] == 1 and rep["name"] == "nas1" and rep["dry_run"] is False
    by = {(c["kind"], c["owner"]): c for c in rep["copies"]}
    assert by[("dir", "bo")]["unreadable"] == 0 and by[("dir", "bo")]["rc"] == 0 and by[("dir", "bo")]["sent"] == 24
    assert by[("dir", "gone")]["as"] == "pi" and by[("dir", "gone")]["rc"] == 0
    assert all("_denied" not in c for c in rep["copies"])
    assert list((state / "reports").glob("*.json")) and list((state / "logs").glob("*.log"))


def test_a_dry_run_sends_no_report(nas, monkeypatch):
    sent = []
    monkeypatch.setattr(N, "gate", lambda s, words, data=None, timeout=900: sent.append(words) or
                        {"ok": True, "lead": "pi", "entries": []})
    monkeypatch.setattr(N, "tool", lambda name: "/usr/bin/" + name)
    assert N.main(["run", "--dry-run"]) == 0
    assert sent == [["backup-settings"], ["backup-list", "--root", "/scratch/lab1"]]
    # A quick try: only the files at the top, as the lead, and no night's report either.
    ran = []
    monkeypatch.setattr(N.subprocess, "run", lambda argv, **kw: ran.append(argv) or types.SimpleNamespace(
        returncode=0, stdout=STATS.encode(), stderr=b""))
    sent.clear()
    assert N.main(["run", "--top-only"]) == 0
    assert sent == [["backup-settings"], ["backup-list", "--root", "/scratch/lab1"]] and len(ran) == 1
    assert ran[0][-2].endswith("/scratch/lab1/@files/") and "--exclude=/*/" in ran[0]


def test_the_cron_job_on_truenas(nas, monkeypatch, capsys):
    calls, jobs = [], []

    def midclt(*words):
        calls.append(words)
        if words[0] == "cronjob.query":
            return jobs
        return {"id": 7}
    monkeypatch.setattr(N, "_midclt", midclt)
    monkeypatch.setattr(N, "tool", lambda name: "/usr/local/bin/" + name)
    assert N.main(["cron", "--at", "23:40"]) == 0
    assert "Would add a TrueNAS Cron Job" in capsys.readouterr().out and len(calls) == 1
    assert N.main(["cron", "--at", "23:40", "--apply"]) == 0
    made = json.loads(calls[-1][1])
    assert calls[-1][0] == "cronjob.create" and made["user"] == "root" and made["schedule"]["hour"] == "23"
    assert made["command"].endswith("nas_pull.py run") and " -I " in made["command"]
    jobs.append({**made, "id": 7, "schedule": {k: str(v) for k, v in made["schedule"].items()}})
    capsys.readouterr()
    assert N.main(["cron", "--at", "23:40", "--apply"]) == 0
    assert "unchanged" in capsys.readouterr().out and calls[-1][0] == "cronjob.query"
    assert N.main(["cron", "--at", "1:15", "--apply"]) == 0
    assert calls[-1][0] == "cronjob.update" and calls[-1][1] == "7" and json.loads(calls[-1][2])["schedule"]["minute"] == "15"


def test_setup_is_idempotent(tmp_path, monkeypatch, capsys):
    state = tmp_path / "state"
    dest = tmp_path / "pool" / "lab1"
    dest.mkdir(parents=True)
    monkeypatch.setattr(N, "STATE", str(state))
    monkeypatch.setattr(N.os, "geteuid", lambda: 0)
    made = []

    def keygen(argv, **kw):
        made.append(argv)
        open(argv[-1], "w").close()
        with open(argv[-1] + ".pub", "w") as f:
            f.write("ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKEYKEYKEYKEYKEYKEYKEYKEYKEYKEYKEYKEYKEYKEYKEY nomad-backup@nas1\n")
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
    monkeypatch.setattr(N.subprocess, "run", keygen)
    monkeypatch.setattr(N, "tool", lambda name: "/usr/bin/" + name)
    args = ["setup", "--cluster", "hpcadmin@hpc1.example", "--host-key",
            "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIHOSTHOSTHOSTHOSTHOSTHOSTHOSTHOSTHOSTHOSTHOST", "--name", "nas1",
            "--copy", f"/scratch/lab1={dest}"]
    assert N.main(args) == 0 and "Nothing written" in capsys.readouterr().out and not state.exists()
    assert N.main(args + ["--apply"]) == 0
    out = capsys.readouterr().out
    assert "A key for this NAS made" in out and "nomad-backup@nas1" in out and len(made) == 1
    assert oct(state.stat().st_mode)[-3:] == "700"
    assert (state / "known_hosts").read_text() == "hpc1.example ssh-ed25519 " \
        "AAAAC3NzaC1lZDI1NTE5AAAAIHOSTHOSTHOSTHOSTHOSTHOSTHOSTHOSTHOSTHOSTHOST\n"
    assert N.main(args + ["--apply"]) == 0 and "unchanged" in capsys.readouterr().out and len(made) == 1
    with pytest.raises(SystemExit):
        N.main(args[:-2] + ["--copy", "/scratch/lab1=" + str(tmp_path / "missing"), "--apply"])


# ── the collector, the nights, a PI's list ──────────────────────────────────

def _report(path, finished, copies, roots=None):
    path.write_text(json.dumps({"nomad_backup": 1, "name": "nas1", "started": finished, "finished": finished,
                                "roots": roots if roots is not None else [{"root": "/scratch/lab1", "listed": True,
                                                                          "error": None}],
                                "copies": copies}))


def _copy(owner, rc=0, sent=1, files=10, bytes_=100, unreadable=0):
    return {"owner": owner, "rc": rc, "sent": sent, "files": files, "bytes": bytes_, "unreadable": unreadable,
            "kind": "dir", "entry": f"{owner}-folder", "error": None if rc in (0, 23, 24) else "x"}


@pytest.fixture
def nas_reports(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr("nomad.alerts.dispatcher.send_alert", lambda **kw: sent.append(kw))
    rep = tmp_path / "reports"
    rep.mkdir()
    y = (datetime.now() - timedelta(hours=10)).replace(microsecond=0)
    _report(rep / "a.json", y.isoformat(), [_copy("ann"), _copy("ann", sent=2), _copy("bo", rc=23, unreadable=3),
                                             _copy("cy", rc=12), _copy("bad name")])
    _report(rep / "dry.json", y.isoformat(), [_copy("zed")])
    d = json.loads((rep / "dry.json").read_text())
    d["dry_run"] = True
    (rep / "dry.json").write_text(json.dumps(d))
    config = {"systems": [{"name": "nas1", "format": "nomad", "results": str(rep / "*.json"),
                           "covers": ["/scratch/lab1"], "on": "fs1:/scratch"}]}
    return tmp_path, config, sent


def test_a_nas_report_is_each_persons_result(nas_reports):
    tmp, config, sent = nas_reports
    c = B.BackupResultsCollector(config, tmp / "site.db")
    c.store(c.collect())
    c.store(c.collect())                                       # read again: nothing twice
    conn = sqlite3.connect(tmp / "site.db")
    rows = {r[0]: r[1:] for r in conn.execute(
        "SELECT user_name, uploaded, unchanged, failed, errors, ok, problem FROM backup_results")}
    assert set(rows) == {"ann", "bo", "cy"}
    assert rows["ann"] == (3, 17, 0, 0, 1, None)
    assert rows["bo"] == (1, 9, 3, 0, 0, "3 files it couldn't read (someone else's)")
    assert rows["cy"][3:] == (1, 0, "1 of 1 folder not copied")
    assert conn.execute("SELECT started, people FROM backup_runs").fetchall() == [(3, '["ann", "bo", "cy"]')]
    # bo's files: shown, not alerted; one warning a night (the dispatcher keeps it once)
    assert sent and len({x["subject"] for x in sent}) == 1
    assert all(x["message"].startswith("nas1 backup of ") and "1 folder of 1 person not copied;" in x["message"]
               for x in sent)
    from nomad.storage import backups
    n = backups.nights(conn, days=3)[0]
    assert n["format"] == "nomad" and n["results"] == 3 and n["ok"] == 1
    assert {p["user"]: p["told"] for p in n["problems"]} == {"bo": False, "cy": True}
    last = backups.last_night(conn, "nas1")
    assert last["ok"] is False and last["problem"] == ("1 person with folders not copied; "
                                                       "3 files it couldn't read (someone else's)")
    me = backups.latest(conn, ["bo"])["bo"][0]
    assert me["in_folders"] is True and me["told"] is False and me["format"] == "nomad"
    conn.close()


def test_a_folder_not_listed_is_alerted(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr("nomad.alerts.dispatcher.send_alert", lambda **kw: sent.append(kw))
    rep = tmp_path / "r"
    rep.mkdir()
    _report(rep / "a.json", (datetime.now() - timedelta(hours=2)).isoformat(timespec="seconds"), [],
            roots=[{"root": "/scratch/lab1", "listed": False, "error": "no answer"}])
    config = {"systems": [{"name": "nas1", "format": "nomad", "results": str(rep / "*.json")}]}
    c = B.BackupResultsCollector(config, tmp_path / "site.db")
    c.store(c.collect())
    assert "a folder of the cluster couldn't be listed;" in sent[0]["message"]


def test_a_result_this_account_cant_read(tmp_path, monkeypatch):
    monkeypatch.setattr("nomad.alerts.dispatcher.send_alert", lambda **kw: None)
    res = tmp_path / "res"
    res.mkdir()
    for who in ("ann", "bo"):
        p = res / f".backup.100.{who}"
        p.write_text("Last run x\nuploadstats={'uploaded': 1, 'size': 5, 'nochange': 0, 'failed': 0}\n")
        old = datetime.now().timestamp() - 7200
        os.utime(p, (old, old))
    real = open

    def fake(path, *a, **k):
        if str(path).endswith(".bo"):
            raise PermissionError(13, "Permission denied")
        return real(path, *a, **k)
    monkeypatch.setattr(B, "open", fake, raising=False)
    config = {"systems": [{"name": "S3", "results": str(res / ".backup.*.{user}"), "covers": ["~/backedup"]}]}
    c = B.BackupResultsCollector(config, tmp_path / "site.db")
    c.store(c.collect())
    from nomad.storage import backups
    conn = sqlite3.connect(tmp_path / "site.db")
    n = backups.nights(conn, days=3)[0]
    assert n["results"] == 1 and n["unread"] == 1 and n["problems"] == [] and n["missing"] == []
    bo = backups.latest(conn, ["bo"])["bo"][0]
    assert bo["unread"] is True and bo["told"] is False
    conn.close()


def test_the_pis_line_holding_the_labs_folder(nas_reports):
    tmp, config, _sent = nas_reports
    c = B.BackupResultsCollector(config, tmp / "site.db")
    c.store(c.collect())
    from nomad.collectors.storage_use import SCHEMA
    from nomad.storage import lab_view
    conn = sqlite3.connect(tmp / "site.db")
    conn.executescript(SCHEMA)
    stamp = datetime.now().isoformat()
    conn.execute("INSERT INTO storage_paths (timestamp, server, path, fs, total_bytes, used_bytes, available_bytes, "
                 "accounting) VALUES (?, 'fs1', '/scratch', 'xfs', 100, 50, 50, 0)", (stamp,))
    for top, who in (("lab1", "pi"), ("pi-own", "pi"), ("ann", "ann")):
        conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, older1_bytes, "
                     "older2_bytes, age1_days, age2_days, complete, newest) VALUES (?, 'fs1', '/scratch', ?, ?, 10, 1, "
                     "5, 5, 180, 365, 1, ?)", (stamp, top, who, stamp))
    conn.commit()
    got = lab_view.overview(conn, None, {}, ["pi", "ann"], [], [])
    marked = {r["person"]: r["backup"] for r in got["rows"]}
    assert marked["ann"] is None                                  # her own /scratch/ann: not the lab's folder
    pi = marked["pi"]
    assert pi["system"] == "nas1" and pi["folders"] is True and pi["covers"] == ["/scratch/lab1"]
    assert pi["said"] == "nas1: /scratch/lab1 only" and pi["ok"] is False and "not copied" in pi["problem"]
    assert got["backups"] == {"known": 1, "systems": [{"name": "nas1", "covers": ["/scratch/lab1"]}]}
    conn.close()


def test_the_systems_settings(tmp_path):
    ok, problems = B.systems_from({"systems": [
        {"name": "nas1", "format": "nomad", "results": "/h/.local/state/nomad-gate/backups/nas1/*.json"},
        {"name": "nas2", "format": "nomad", "results": "/tmp/.backup.*.{user}"},
        {"name": "S3", "results": "/tmp/x/*.json"}]})
    assert [s["name"] for s in ok] == ["nas1"] and len(problems) == 2
    from nomad.cli import cli
    r = CliRunner().invoke(cli, ["storage", "script", "--nas-backup"])
    assert r.exit_code == 0 and r.output.startswith("#!/usr/bin/env python3") and "def cmd_run" in r.output
    toml = tmp_path / "nomad.toml"
    toml.write_text('[general]\ncluster_name = "hpc1"\n')
    r = CliRunner().invoke(cli, ["-c", str(toml), "storage", "backup-system", "nas1", "--format", "nomad",
                                 "--results", "/h/.local/state/nomad-gate/backups/nas1/*.json", "--covers",
                                 "/scratch/lab1", "--on", "fs1:/scratch", "--apply"])
    assert r.exit_code == 0, r.output
    assert 'format = "nomad"' in toml.read_text() and 'covers = ["/scratch/lab1"]' in toml.read_text()


def test_the_demo_has_a_labs_nas(tmp_path):
    from nomad import demo_cast
    from nomad.storage import backups
    conn = sqlite3.connect(tmp_path / "d.db")
    now = datetime(2026, 12, 14, 9, 0)
    demo_cast._backups(conn, now)
    nas = [n for n in backups.nights(conn, days=7, now=now) if n["system"] == "nas-02"]
    # 1.83.0: the lab's four members (each one's folders in the lab's scratch folder), charlie's unreadable two
    assert len(nas) == 7 and all(n["results"] == 4 for n in nas)
    assert any(p["user"] == "charlie" and not p["told"] for n in nas for p in n["problems"])
    charlie = [b for b in backups.latest(conn, ["charlie"], now=now)["charlie"] if b["system"] == "nas-02"][0]
    assert charlie["in_folders"] is True and charlie["ok"] is True and charlie["covers"] == ["/scratch/grace-lab"]
    assert charlie["place"] == "demo-cluster:/scratch/grace-lab"
