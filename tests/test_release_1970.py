"""1.97.0: a lab's storage card says the lab's own data apart from its
people's files inside copies of another server kept there (a backup of a
shared home, say): the same files held twice, not more of the lab's data."""
from nomad.storage import lab_view
from tests.test_release_1920 import GB, lab  # noqa: F401  (the 1.92.0 lab: nas1, nas2, cluster1)


def test_a_card_says_the_labs_own_apart_from_copies_of_another_server(lab):  # noqa: F811
    out = lab_view.overview(lab, None, {}, ["ann", "bob", "cy"], ["lab$"], ["nas1", "nas2"])
    nas1, nas2 = out["devices"]
    # nas1: the lab's own places only
    assert nas1["lab_bytes"] == nas1["own_bytes"] == 10 * GB and nas1["in_copies"] == []
    # nas2 holds only a copy of nas1's homes: all of it inside that copy, said as such
    assert nas2["lab_bytes"] == 5 * GB and nas2["own_bytes"] == 0
    assert nas2["in_copies"] == [{"of": "nas1", "bytes": 5 * GB}]
    # the total stays what it was
    assert nas2["lab_bytes"] == nas2["own_bytes"] + sum(c["bytes"] for c in nas2["in_copies"])


def test_zfs_datasets_say_their_data_before_compression_and_snapshots(tmp_path):
    """1.97.0: nomad-storage.sh asks ZFS for logicalreferenced and
    usedbysnapshots too (a ZFS without them gives the old seven columns)."""
    import os
    import sqlite3

    from nomad import storage
    from nomad.storage import views
    from tests.test_storage import _collector, _run, _shims, _tree
    home = _tree(tmp_path)
    d = _shims(tmp_path)
    (d / "zfs").write_text(f"""#!/bin/sh
case "$*" in
  "list -H -o name {home}") echo tank/home ;;
  "get -H -o value mountpoint tank/home") echo {home} ;;
  "list -H -p -o name,mountpoint,used,available,quota,refquota,referenced,logicalreferenced,usedbysnapshots -r -t filesystem tank/home")
     printf 'tank/home\\t{home}\\t5000\\t9000\\t0\\t0\\t4000\\t6600\\t1000\\n' ;;
  "userspace -H -p -o type,name,used,quota tank/home") printf 'POSIX User\\tjsmith\\t3000\\tnone\\n' ;;
  "groupspace -H -p -o type,name,used,quota tank/home") printf 'POSIX Group\\tpeople\\t3000\\tnone\\n' ;;
  *) echo "unexpected: $*" >&2; exit 1 ;;
esac
""")
    (d / "zfs").chmod(0o755)
    out = tmp_path / "out"
    _run(tmp_path, "-d", str(out), "usage", str(home), env={"PATH": f"{d}{os.pathsep}{os.environ['PATH']}"})
    (x,) = storage.parse((out / "usage.txt").read_text()).datasets
    assert (x.referenced_bytes, x.logical_bytes, x.snapshot_bytes) == (4000, 6600, 1000)
    c, db = _collector(tmp_path, out)
    c.store(c.collect())
    (got,) = views.datasets(sqlite3.connect(db), "fs1", str(home))
    assert (got["logical_bytes"], got["snapshot_bytes"]) == (6600, 1000)


def _copies(tmp_path):
    """Two copies of one server's /home on two NAS (nas1 the older), their
    lists made by nomad-copycheck.py with one key."""
    import subprocess
    import sys
    script = Path(__file__).resolve().parents[1] / "nomad" / "storage" / "copycheck.py"
    trees = {"old": tmp_path / "nas1" / "home", "new": tmp_path / "nas2" / "home"}
    both = {"ann/a.txt": 100, "ann/sub/b.dat": 2000, "bo/x": 5, "top-file": 3}
    files = {"old": dict(both, **{"bo/y": 50, "cy/gone/f1": 1000, "cy/gone/f2": 3000, "bo/old-only": 70}),
             "new": dict(both, **{"bo/y": 60, "dee/new1": 400, "ann/sub/new2": 40})}
    for k, root in trees.items():
        for rel, n in files[k].items():
            f = root / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_bytes(b"\0" * n)
    os.utime(trees["new"] / "ann/a.txt", (1577836800, 1577836800))      # the older copy's is newer
    key = tmp_path / "copycheck.key"
    key.write_text(subprocess.run([sys.executable, "-I", str(script), "key"], capture_output=True, text=True,
                                  check=True).stdout)
    outs = {}
    for k, root in trees.items():
        outs[k] = root.parent / "out"
        subprocess.run([sys.executable, "-I", str(script), "manifest", "--place", str(root), "--out", str(outs[k]),
                        "--key-file", str(key)], check=True, capture_output=True)
    return script, key, trees, outs


import os  # noqa: E402
from pathlib import Path  # noqa: E402


def test_copies_of_one_server_are_compared_file_by_file(tmp_path):
    """1.97.0: nomad-copycheck.py's lists (no names) on two NAS; the
    collector fetches each when new and says, for each copy, what the other
    has too and what only it has."""
    import json
    import sqlite3

    from nomad.collectors import storage_use as su
    _script, _key, trees, outs = _copies(tmp_path)
    assert b"ann" not in b"".join(p.read_bytes() for p in outs["old"].glob("copies/*.list"))   # no names
    index = json.loads((outs["old"] / "copies.json").read_text())
    assert index["places"][0]["files"] == 8 and index["key_id"]
    db = tmp_path / "site.db"
    srcs = [{"server": "nas1", "dir": str(outs["old"]), "copies": {str(trees["old"]): "fs0:/home"}},
            {"server": "nas2", "dir": str(outs["new"]), "copies": {str(trees["new"]): "fs0:/home"}}]
    c = su.StorageUseCollector({"sources": srcs, "every_minutes": 0.001}, db)
    c.store(c.collect())
    conn = sqlite3.connect(db)
    rows = {r[0]: r[1:] for r in conn.execute(
        "SELECT server, files, same_files, other_size_files, newer_files, only_files, only_bytes, only_tops, "
        "copy_of, compared_with FROM storage_copy_checks")}
    assert rows["nas1"][:7] == (8, 3, 1, 1, 3, 4070, 2) and rows["nas1"][7] == "fs0:/home"
    assert json.loads(rows["nas1"][8])[0]["server"] == "nas2"
    assert rows["nas2"][:7] == (7, 4, 1, 0, 2, 440, 2)
    # the same lists again: nothing new to compare
    c.store(c.collect())
    assert conn.execute("SELECT COUNT(*) FROM storage_copy_checks").fetchone()[0] == 2
    # a list fetched with the wrong bytes is not kept
    (lst,) = outs["new"].glob("copies/*.list")
    meta = json.loads((outs["new"] / "copies.json").read_text())
    meta["places"][0]["sha256"] = "0" * 64
    (outs["new"] / "copies.json").write_text(json.dumps(meta))
    c.collect()
    assert "changed while it was read" in (c.note or "")


def test_keep_copies_only_what_the_other_copy_lacks(tmp_path):
    """nomad-copycheck.py keep: a dry run says what only the older copy has;
    --do copies just that, keeping times, and checks it."""
    import shutil
    import subprocess
    import sys

    import pytest
    if not shutil.which("rsync"):
        pytest.skip("no rsync")
    script, key, trees, outs = _copies(tmp_path)
    (lst,) = outs["new"].glob("copies/*.list")
    kept = tmp_path / "nas1" / "kept"
    args = [sys.executable, "-I", str(script), "keep", "--place", str(trees["old"]), "--against", str(lst),
            "--to", str(kept), "--key-file", str(key)]
    dry = subprocess.run(args, capture_output=True, text=True, check=True).stdout
    assert "to keep: 5 files" in dry and "A dry run" in dry and not kept.exists()
    kept.mkdir()
    done = subprocess.run(args + ["--do"], capture_output=True, text=True)
    assert done.returncode == 0 and "CHECK OK: all 5 files" in done.stdout
    got = sorted(str(p.relative_to(kept)) for p in kept.rglob("*") if p.is_file())
    assert got == ["ann/a.txt", "bo/old-only", "bo/y", "cy/gone/f1", "cy/gone/f2"]
    assert (kept / "bo/y").stat().st_mtime == (trees["old"] / "bo/y").stat().st_mtime
    assert sorted(p.name for p in kept.iterdir()) == ["ann", "bo", "cy"]          # its own work folder gone
    # nothing under the older copy changed
    assert (trees["old"] / "cy/gone/f1").exists()


def test_repeats_share_counts_first_and_never_changes_a_file(tmp_path):
    """nomad-repeats.py share (1.97.0): without --do it only counts; with
    --do, where the filesystem can't share blocks, it says so and changes
    nothing (on XFS with reflink it shares: tried by hand)."""
    import subprocess
    import sys
    script = Path(__file__).resolve().parents[1] / "nomad" / "storage" / "repeats_scan.py"
    top = tmp_path / "scratch" / "ann"
    (top / "a").mkdir(parents=True)
    (top / "b").mkdir()
    data = os.urandom(2 << 20)
    for rel in ("a/run.dat", "b/run.dat", "copy.dat"):
        (top / rel).write_bytes(data)
    out = tmp_path / "out"
    run = [sys.executable, "-I", str(script)]
    subprocess.run(run + ["scan", "--place", str(tmp_path / "scratch"), "--out", str(out), "--min-uid", "0"],
                   check=True, capture_output=True)
    before = {p.name: (p.stat().st_mtime_ns, p.stat().st_size) for p in top.rglob("*.dat")}
    share = run + ["share", "--place", str(tmp_path / "scratch"), "--top", "ann", "--out", str(out)]
    dry = subprocess.run(share, capture_output=True, text=True, check=True).stdout
    assert "would be shared: 2 files" in dry and "A dry run" in dry
    done = subprocess.run(share + ["--do"], capture_output=True, text=True, check=True).stdout
    assert "shared: 2 files" in done or "refused" in done
    assert before == {p.name: (p.stat().st_mtime_ns, p.stat().st_size) for p in top.rglob("*.dat")}
    assert all((top / rel).read_bytes() == data for rel in ("a/run.dat", "b/run.dat", "copy.dat"))
    bad = subprocess.run(run + ["share", "--place", str(tmp_path / "scratch"), "--top", "../x", "--out", str(out)],
                         capture_output=True, text=True)
    assert bad.returncode == 2


PLAN_PAGE = r'''
import json, os, sys
from pathlib import Path
from nomad.demo import console_demo_env
os.environ.update(console_demo_env(Path(sys.argv[1])))
from fastapi.testclient import TestClient
from nomad.console.app.main import app
c = TestClient(app, base_url="http://127.0.0.1:8800")
out = {}
for who in ("grace", "bob"):
    h = {"Authorization": "Bearer " + c.post("/api/auth/demo", json={"username": who}).json()["token"]}
    out[who] = c.get("/api/storage/lab/cleanup", headers=h).json()
h = {"Authorization": "Bearer " + c.post("/api/auth/demo", json={"username": "grace"}).json()["token"]}
scope = c.get("/api/diagnostics/scope", headers=h).json()
print(json.dumps({"grace": out["grace"].get("plan"), "devices": out["grace"].get("devices"),
                  "bob": "plan" in out["bob"], "scope_storage": scope.get("storage")}))
'''


def test_the_demo_gives_its_pi_a_plan_with_each_kind_of_step(tmp_path):
    """The demo's lab (1.97.0): repeated files on the cluster, an older copy
    on the archive compared with nas-02's, and where the biggest folders
    could go, each with its by-hand steps and how NØMAÐ reached it."""
    import json
    import subprocess
    import sys
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "HOME": str(tmp_path / "home"),
           "PYTHONPATH": os.pathsep.join([str(root), os.environ.get("PYTHONPATH", "")])}
    where = tmp_path / "demo"
    r = subprocess.run([sys.executable, "-m", "nomad.cli", "demo", "--console", str(where), "--days", "2"],
                       capture_output=True, text=True, timeout=600, env=env, cwd="/")
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    r = subprocess.run([sys.executable, "-c", PLAN_PAGE, str(where)], capture_output=True, text=True, timeout=300,
                       env=env, cwd="/")
    assert r.returncode == 0, r.stderr[-3000:]
    got = json.loads(r.stdout.strip().splitlines()[-1])
    plan, devices = got["grace"], {d["server"]: d for d in got["devices"]}
    assert not got["bob"]                                  # no lab of theirs: no plan
    kinds = [s["kind"] for s in plan["steps"]]
    assert kinds[:3] == ["repeats", "repeats", "older-copy"] and set(kinds[3:]) == {"room"}
    assert [s["n"] for s in plan["steps"]] == list(range(1, len(kinds) + 1))
    for s in plan["steps"]:
        assert s["found"] and s["todo"] and s["reached"] and s["risk"] and s["summary"] and s["short"] and s["gain"]
    assert plan["steps"][2]["short"] == "Retire nas-03's older copy of demo-cluster, keeping what's only there"
    assert plan["steps"][2]["gain"] == "830.0 GB on nas-03"
    rep = plan["steps"][0]
    assert rep["frees"] == 2300 * 10**9 and rep["risk"] == "Changes no file."
    assert rep["todo"][0]["commands"] == ["/usr/bin/python3 /opt/nomad-storage/nomad-repeats.py share --place /scratch "
                                          "--top grace --out /var/lib/nomad-storage"]
    assert rep["todo"][1]["commands"][0].endswith(" --do") and rep["todo"][1]["changes"] == "changes no file"
    old = plan["steps"][2]
    assert old["title"].startswith("nas-03's older copy of demo-cluster")
    assert "207,600 files (270.0 GB)" in old["summary"] and "frees about 830.0 GB" in old["summary"]
    assert any("204,600 files (241.0 GB), in 2 top folders, are only here" in f for f in old["found"])
    cmds = [c for t in old["todo"] for c in t["commands"]]
    assert "zfs create -o compression=lz4 -o mountpoint=/kept-from-old-backup vault/kept-from-old-backup" in cmds
    assert cmds[-1] == "zfs destroy vault/old-backup" and old["todo"][-1]["changes"] == "can't be undone"
    assert old["todo"][-2]["changes"] == "can be undone"
    assert any("file names never leave the NAS" in x for x in old["reached"])
    # 1.97.2: one room step a shared place, each big folder placed; the room is shared between them
    room = [s for s in plan["steps"] if s["kind"] == "room"]
    assert "nas-03" in room[0]["summary"] and "3.7 TB" in room[0]["summary"]
    assert len({s["frees_where"] for s in room}) == len(room) >= 2
    assert any("no room for it on your lab's storage now" in f for s in room for f in s["found"])
    # the cards: the archive's older copy counted apart from the lab's own
    assert devices["nas-03"]["in_copies"] == [{"of": "demo-cluster", "bytes": 1100 * 10**9}]
    # 1.97.3: the lab's card counts its own storage devices (nas-02, nas-03), not the clusters' places
    assert got["scope_storage"] == 2
    # 1.97.3: the older copy's steps say how NØMAÐ logs in to each NAS
    assert "NØMAÐ logs in to it as root@nas-03" in old["todo"][2]["where"]
    assert "root@nas-02 and root@nas-03" in old["todo"][1]["where"]
    # 1.97.3: each room step suggests, folder by folder, where it could go and into which of the lab's places
    sug = [x for s in room for x in s["suggest"]]
    assert {"person", "bytes", "nas", "how", "into", "words"} <= set(sug[0])
    first = room[0]["suggest"][0]
    assert (first["person"], first["nas"], first["how"], first["into"]) == ("grace", "nas-03", "compressed", "/archive")
    assert any(x["nas"] is None and x["words"] == "no room for it now" for x in sug)
