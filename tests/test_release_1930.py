"""1.93.0: Check it yourself, and the rsync reader's unprefixed messages.

A place of a match of folders in more than one place gets the machines a
person sees it from (their mounts, or seen_on) and the command that takes
its fingerprint there as nomad's nightly scan does; a machine that sees two
places of a match gets their names-and-sizes and every-byte comparisons.
The reader of a nightly rsync copy's log recognises rsync's own words
without its name in front (a folder on the copy's side where the source now
has a link), and rsync: lines after the summary."""
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from nomad.collectors import backup_results as br
from nomad.storage import selfcheck as S

SCRIPT = Path(__file__).resolve().parents[1] / "nomad" / "storage" / "nomad-storage.sh"
GNU = shutil.which("md5sum") and subprocess.run(["find", "/", "-maxdepth", "0", "-printf", ""],
                                                capture_output=True).returncode == 0


def _tree(root: Path):
    (root / "ann" / "proj" / "sub").mkdir(parents=True)
    (root / "ann" / "other").mkdir()
    (root / "ann" / "proj" / "a.txt").write_text("aaa")
    (root / "ann" / "proj" / "sub" / "b.bin").write_bytes(b"bbbbbb")
    (root / "ann" / "proj" / "sub" / "with tab\tand ctrl\x01 x").write_text("c")
    (root / "ann" / "top.txt").write_text("top")
    (root / "ann" / "7 seven").write_text("7")
    (root / "ann" / "other" / "café").write_text("é")
    (root / "ann" / "other" / "empty").write_text("")
    (root / "ann" / "other" / "z").write_text("o")
    os.link(root / "ann" / "proj" / "a.txt", root / "ann" / "proj" / "a-link.txt")
    (root / "ann" / "sym").symlink_to("proj/a.txt")


def _run(cmd: str) -> str:
    return subprocess.run(["bash", "-c", cmd], capture_output=True, text=True, check=True).stdout.strip()


@pytest.mark.skipif(not GNU, reason="GNU find and md5sum (the machines people check from)")
@pytest.mark.parametrize("flavour", ["gnu", "bsd"])
def test_the_command_takes_the_same_fingerprint_as_the_scan(tmp_path, flavour):
    """On a Linux NAS and on a TrueNAS one (its find has no -printf: stat)."""
    from test_storage import _bsd_env
    from test_storage import _run as scan
    _tree(tmp_path / "data")
    out = tmp_path / "out"
    scan(tmp_path, "-d", str(out), "scan", str(tmp_path / "data"), env=_bsd_env(tmp_path) if flavour == "bsd" else None)
    prints = {}
    for line in (out / "scan.txt").read_text().splitlines():
        f = line.split("\t")
        if f[0] == "H":
            prints[f[1]] = f[2].split()[0]
    assert set(prints) == {"", "proj", "other"}
    ann = tmp_path / "data" / "ann"
    assert _run(S.fingerprint_command(str(ann))).split()[0] == prints[""]
    assert _run(S.fingerprint_command(str(ann / "proj"))).split()[0] == prints["proj"]
    assert _run(S.fingerprint_command(str(ann / "other"))).split()[0] == prints["other"]


@pytest.mark.skipif(not (GNU and shutil.which("diff")), reason="GNU find, diff and md5sum (a bare container may have no diff)")
def test_two_places_on_one_machine(tmp_path):
    _tree(tmp_path / "a")
    shutil.copytree(tmp_path / "a", tmp_path / "b", symlinks=True)
    a, b = str(tmp_path / "a" / "ann"), str(tmp_path / "b" / "ann")
    assert _run(S.names_command(a, b)) == "the same names and sizes"
    assert _run(S.bytes_command(a, b)) == "the same files, byte for byte"
    (tmp_path / "b" / "ann" / "top.txt").write_text("TOP")             # same size, other bytes
    assert _run(S.names_command(a, b)) == "the same names and sizes"
    assert _run(S.bytes_command(a, b)) == "they differ"
    (tmp_path / "b" / "ann" / "new").write_text("n")
    assert _run(S.names_command(a, b)) == "they differ"
    odd = tmp_path / "it's here"
    shutil.copytree(tmp_path / "a", odd, symlinks=True)
    assert _run(S.names_command(a, str(odd / "ann"))) == "the same names and sizes"   # quoted


def test_where_a_place_is_seen():
    mounts = [{"host": "ws1", "mountpoint": "/home", "server": "192.0.2.10", "export": "/mnt/pool/home"},
              {"host": "ws2", "mountpoint": "/home/", "server": "nas1", "export": "/mnt/pool/home/"},
              {"host": "ws3", "mountpoint": "/data", "server": "192.0.2.99", "export": "/mnt/pool/home"},
              {"host": "ws4", "mountpoint": "/old", "server": "nas2", "export": "/mnt/pool/home"},
              {"host": "jm", "mountpoint": "/all", "server": "nas1", "export": "/"}]
    known = {"nas1": {"nas1", "192.0.2.10"}}
    got = S.seen("nas1", "/mnt/pool/home/ann", mounts, {"nas1": ["head"]}, known)
    assert got == [{"machine": "head", "path": "/mnt/pool/home/ann"}, {"machine": "ws1", "path": "/home/ann"},
                   {"machine": "ws2", "path": "/home/ann"}, {"machine": "jm", "path": "/all/mnt/pool/home/ann"}]
    assert S.seen("nas1", "/mnt/pool/homework/x", mounts, {}, known) == [
        {"machine": "jm", "path": "/all/mnt/pool/homework/x"}]                   # /home is no prefix of /homework
    assert S.seen("cluster1", "/home/bob", mounts, {}, {"cluster1": {"cluster1"}}) == []


def test_the_answer_gets_its_commands_only_on_the_callers_machines():
    answer = {"groups": [{"places": [
        {"server": "nas1", "where": "/mnt/pool/home/ann", "fingerprint": "9da890aa4393"},
        {"server": "nas2", "where": "/mnt/pool/home/ann", "fingerprint": "9da890aa4393"},
        {"server": "cluster1", "where": "/home/ann", "fingerprint": None}]}]}
    mounts = [{"host": "ws1", "mountpoint": "/home", "server": "nas1", "export": "/mnt/pool/home"},
              {"host": "ws1", "mountpoint": "/backup", "server": "nas2", "export": "/mnt/pool/home"},
              {"host": "ws9", "mountpoint": "/home", "server": "nas1", "export": "/mnt/pool/home"}]
    known = {"nas1": {"nas1"}, "nas2": {"nas2"}, "cluster1": {"cluster1"}}
    got = S.attach(json.loads(json.dumps(answer)), mounts, {"cluster1": ["cluster1"]}, known, {"ws1", "cluster1"})
    a, b, c = got["groups"][0]["places"]
    assert a["check"]["on"] == [{"machine": "ws1", "path": "/home/ann"}] and "ws9" not in str(got)
    assert a["check"]["command"].startswith("cd /home/ann && find . -xdev -type f")
    assert a["check"]["fingerprint"] == "9da890aa4393"
    assert b["check"]["on"] == [{"machine": "ws1", "path": "/backup/ann"}]
    assert c["check"]["on"] == [{"machine": "cluster1", "path": "/home/ann"}] and c["check"]["fingerprint"] is None
    t = got["groups"][0]["together"]
    assert t["machine"] == "ws1" and t["paths"] == ["/home/ann", "/backup/ann"]
    assert "diff <(cd /home/ann" in t["names_command"] and t["bytes_command"].startswith("diff -rq --no-dereference")
    none = S.attach(json.loads(json.dumps(answer)), mounts, {}, known, set())
    assert all(p["check"]["on"] == [] and p["check"]["command"] is None for p in none["groups"][0]["places"])
    assert none["groups"][0]["together"] is None
    staff = S.attach(json.loads(json.dumps(answer)), mounts, {}, known, None)
    assert {x["machine"] for x in staff["groups"][0]["places"][0]["check"]["on"]} == {"ws1", "ws9"}


def test_the_settings_and_the_mounts(tmp_path):
    seen_on, addresses, problems = S.settings({"console": {"storage_copies": {
        "seen_on": {"spdr01": ["cluster1"]}, "addresses": {"nas1": "192.0.2.10"}}}})
    assert seen_on == {"spdr01": ["cluster1"]} and addresses == {"nas1": "192.0.2.10"} and problems == []
    _, _, problems = S.settings({"console": {"storage_copies": {"seen_on": {"a": "b"}, "addresses": ["x"]}}})
    assert len(problems) == 2
    assert S.names_of("nas1", {"nas1": "192.0.2.10"}, resolve=False) == {"nas1", "192.0.2.10"}
    conn = sqlite3.connect(tmp_path / "m.db")
    conn.execute("CREATE TABLE workstation_mount_state (id INTEGER PRIMARY KEY, timestamp TEXT, hostname TEXT, "
                 "mountpoint TEXT, fstype TEXT, source TEXT, is_mounted INTEGER, is_responsive INTEGER)")
    from datetime import datetime, timedelta
    now = datetime(2026, 12, 23, 12)
    for when, host, mp, src, on in (((now - timedelta(days=10)).isoformat(" "), "ws1", "/old", "nas1:/x", 1),
                                    ((now - timedelta(hours=2)).isoformat(" "), "ws1.lab.example", "/home", "nas1:/mnt/h", 1),
                                    ((now - timedelta(hours=1)).isoformat(" "), "ws1", "/home", "nas1:/mnt/h", 1),
                                    ((now - timedelta(hours=1)).isoformat(" "), "ws2", "/home", "nas1:/mnt/h", 0),
                                    ((now - timedelta(hours=1)).isoformat(" "), "ws3", "/tmpfs", "tmpfs", 1)):
        conn.execute("INSERT INTO workstation_mount_state (timestamp, hostname, mountpoint, source, is_mounted) "
                     "VALUES (?, ?, ?, ?, ?)", (when, host, mp, src, on))
    assert S.mounts(conn, now) == [{"host": "ws1", "mountpoint": "/home", "server": "nas1", "export": "/mnt/h"}]


def test_rsyncs_own_words_without_its_name_and_after_its_summary():
    lines = ["--- Job: /h/ ---", "a/b", "cannot delete non-empty directory: scratch",
             "could not make way for new symlink: scratch", "Number of regular files transferred: 3",
             "total size is 10  speedup is 1",
             "rsync error: some files/attrs were not transferred (see previous errors) (code 23) at main.c(1336)"]
    got = br.parse_rsync(lines, "--- Job: /h/ ---")
    assert got["failed"] == 2 and got["rc"] == 23 and got["why"] == "a link"
    assert br.judge_rsync(got) == (False, "a folder on the copy's side where the source now has a link "
                                          "(rsync won't delete it)")
    late = ["--- Job: /h/ ---", "total size is 10  speedup is 1", 'rsync: [generator] failed to set times on "x"',
            "rsync error: some files/attrs were not transferred (code 23)"]
    got = br.parse_rsync(late, "--- Job: /h/ ---")
    assert got["failed"] == 1 and br.judge_rsync(got) == (False, "1 file not copied")


DEMO_PAGES = '''
import json, os, sys
from pathlib import Path
where = Path(sys.argv[1])
from nomad.demo import console_demo_env
os.environ.update(console_demo_env(where))
from fastapi.testclient import TestClient
from nomad.console.app.main import app
c = TestClient(app, base_url="http://127.0.0.1:8800")
out = {}
for who, path in (("eve", "/api/storage/me/copies"), ("grace", "/api/storage/lab/copies"),
                  ("adam", "/api/diagnostics/storage-use/copies")):
    tok = c.post("/api/auth/demo", json={"username": who}).json()["token"]
    out[who] = c.get(path, headers={"Authorization": "Bearer " + tok}).json()
print(json.dumps(out))
'''


def test_the_demo_shows_check_it_yourself(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "HOME": str(tmp_path / "home"),
           "PYTHONPATH": os.pathsep.join([str(root), os.environ.get("PYTHONPATH", "")])}
    where = tmp_path / "demo"
    r = subprocess.run([sys.executable, "-m", "nomad.cli", "demo", "--console", str(where), "--days", "2"],
                       capture_output=True, text=True, timeout=600, env=env, cwd="/")
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    r = subprocess.run([sys.executable, "-c", DEMO_PAGES, str(where)], capture_output=True, text=True,
                       timeout=300, env=env, cwd="/")
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    (eve,) = out["eve"]["groups"]
    on = {p["server"]: sorted(x["machine"] for x in p["check"]["on"]) for p in eve["places"]}
    assert on == {"demo-cluster": ["demo-cluster"], "nas-02": ["chem-ws03", "chem-ws04"],
                  "nas-01": ["chem-ws03", "chem-ws04", "demo-cluster"]}, on
    assert all(p["check"]["fingerprint"] == "5e9a" * 3 and p["check"]["command"] for p in eve["places"])
    assert eve["together"]["machine"] in ("chem-ws03", "demo-cluster")
    assert all("check" in p for g in out["grace"]["groups"] for p in g["places"])
    assert all("check" in p for g in out["adam"]["groups"] for p in g["places"])
