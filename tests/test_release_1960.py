"""1.96.0: repeated files, a NAS copy that names its NAS, the PI's own
machines only, and the demo showing a real lab's harder cases: a folder too
big for one NAS split between two, a place with no copy set up, repeats, and
a lab machine that doesn't answer."""
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from nomad.storage import repeats_scan as R

ROOT = Path(__file__).resolve().parents[1]


def _files(top: Path):
    big = os.urandom(3 << 20)
    head = os.urandom(1 << 20)
    (top / "a" / "b").mkdir(parents=True)
    for p in ("x1", "a/x2", "a/b/x3"):
        (top / p).write_bytes(big)                             # three of one file: two extra
    os.link(top / "x1", top / "x1-name")                       # another name of one file: not extra
    (top / "y1").write_bytes(head + os.urandom(2 << 20))       # the same first MiB, then not
    (top / "y2").write_bytes(head + os.urandom(2 << 20))
    (top / "z").write_bytes(os.urandom(3 << 20))
    (top / "small1").write_bytes(b"x" * 10)                    # under the size
    (top / "small2").write_bytes(b"x" * 10)
    (top / "link").symlink_to("x1")


def test_the_scan_counts_repeats_within_a_folder_and_reads_only_what_changed(tmp_path):
    place = tmp_path / "place"
    (place / "ann").mkdir(parents=True)
    _files(place / "ann")
    out = tmp_path / "out"
    out.mkdir()
    args = ["scan", "--place", str(place), "--out", str(out), "--server", "fs1", "--min-uid", "0", "--sharing"]
    assert R.main(args) == 0
    doc = json.loads((out / "repeats.json").read_text())
    (t,) = doc["places"][0]["tops"]
    assert (t["groups"], t["extra_files"], t["extra_bytes"], t["complete"]) == (1, 2, 2 * (3 << 20), True)
    assert t["files"] == 6                                     # x (one file, two names), x2, x3, y1, y2, z
    first = t["read_bytes"]
    assert first == 6 * (1 << 20) + 5 * (3 << 20)              # every first MiB; x1-3, y1-2 whole
    assert doc["sharing"] is True and doc["server"] == "fs1"
    store = out / ".repeats"
    assert oct(store.stat().st_mode & 0o777) == "0o700"
    groups = [json.loads(x) for g in store.glob("*.groups") for x in g.read_text().splitlines()]
    assert [sorted(map(tuple, g["files"])) for g in groups] == [[("a/b/x3",), ("a/x2",), ("x1", "x1-name")]]
    assert "x1" not in "".join(p.read_text() for p in store.glob("*.read"))   # what was read: no names
    assert R.main(args) == 0                                   # again: nothing changed, nothing read
    t2 = json.loads((out / "repeats.json").read_text())["places"][0]["tops"][0]
    assert t2["read_bytes"] == 0 and t2["extra_files"] == 2
    (place / "ann" / "a" / "x2").write_bytes(os.urandom(3 << 20))   # one changes: it alone is read again
    assert R.main(args) == 0
    t3 = json.loads((out / "repeats.json").read_text())["places"][0]["tops"][0]
    assert t3["extra_files"] == 1 and 0 < t3["read_bytes"] <= 2 * (3 << 20) + (1 << 20)


def test_a_second_scan_on_the_same_out_stops_while_one_runs(tmp_path, capsys):
    import fcntl
    (tmp_path / "place" / "ann").mkdir(parents=True)
    out = tmp_path / "out"
    (out / ".repeats").mkdir(parents=True)
    held = open(out / ".repeats" / "scan.lock", "a")
    fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)            # a scan running (1.98.1)
    try:
        assert R.main(["scan", "--place", str(tmp_path / "place"), "--out", str(out), "--min-uid", "0"]) == 0
        assert "another scan is writing" in capsys.readouterr().out and not (out / "repeats.json").exists()
    finally:
        held.close()
    assert R.main(["scan", "--place", str(tmp_path / "place"), "--out", str(out), "--min-uid", "0"]) == 0
    assert (out / "repeats.json").exists()


def test_an_empty_list_of_people_reads_no_one(tmp_path):
    (tmp_path / "place" / "ann").mkdir(parents=True)
    empty = tmp_path / "labs.txt"
    empty.write_text("# none yet\n")
    assert R.main(["scan", "--place", str(tmp_path / "place"), "--out", str(tmp_path), "--people-file", str(empty),
                   "--min-uid", "0"]) == 1
    assert not (tmp_path / "repeats.json").exists()


def test_the_scan_runs_on_a_storage_servers_own_python():
    src = (ROOT / "nomad/storage/repeats_scan.py").read_text()
    assert "import nomad" not in src and "from nomad" not in src
    assert "capture_output" not in src and "text=True" not in src and ":=" not in src   # Python 3.6
    assert "O_NOATIME" in src and "nice" in src and "ionice" in src


def test_the_collector_keeps_the_repeats_and_the_lab_sees_them(tmp_path):
    from nomad.collectors.storage_use import SCHEMA, StorageUseCollector, parse_repeats
    from nomad.storage import lab_view, views
    with pytest.raises(ValueError):
        parse_repeats('{"nomad_repeats": 2}')
    with pytest.raises(ValueError):
        parse_repeats('{"nomad_repeats": 1, "started": "x", "places": [{"path": "rel", "tops": []}]}')
    doc = parse_repeats(json.dumps({"nomad_repeats": 1, "started": "2026-12-30T01:00:00",
                                    "finished": "2026-12-30T03:00:00", "sharing": True, "min_size": 1048576,
                                    "places": [{"path": "/scratch", "tops": [
                                        {"top": "ann", "uid": 1500, "groups": 3, "extra_files": 7,
                                         "extra_bytes": 9 * 10 ** 12, "complete": True}]}]}))
    db = tmp_path / "s.db"
    conn = sqlite3.connect(db)
    conn.executescript(SCHEMA)
    conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, complete, newest) "
                 "VALUES ('2026-12-30T04:00:00', 'fs1', '/scratch', 'ann', 'ann', 20000000000000, 9, 1, "
                 "'2025-01-01T00:00:00')")
    c = StorageUseCollector.__new__(StorageUseCollector)
    c._names = {}
    c._owner = lambda uid: "ann" if uid == 1500 else None
    c._store_repeats(conn, {"server": "fs1", "doc": doc, "names": "local"})
    conn.commit()
    got = views.repeats(conn, "fs1", "/scratch")
    assert got["ann"]["extra_bytes"] == 9 * 10 ** 12 and got["ann"]["sharing"] is True
    assert got["ann"]["owner"] == "ann"
    assert conn.execute("SELECT COUNT(*) FROM storage_reports").fetchone()[0] == 0   # copies' list untouched
    out = lab_view.overview(conn, None, {}, ["ann"], ["lab$"], [])
    (row,) = out["rows"]
    assert row["repeats"]["extra_bytes"] == 9 * 10 ** 12 and row["repeats"]["folders"] == {"ann": 9 * 10 ** 12}
    assert out["places"][0]["repeat_bytes"] == 9 * 10 ** 12


def test_a_copy_names_the_nas_it_lands_on():
    from nomad.storage import lab_view, nas_backups
    got, problems = nas_backups.from_config({"nas_backups": {"nas1-scratch": {
        "copies": {"/scratch/ann": "/mnt/pool/ann"}, "nas": "nas1", "on": "fs1:/scratch"}}})
    assert not problems and got[0]["to"] == "nas1"
    got, _p = nas_backups.from_config({"nas_backups": {"nas2": {"copies": {"/home": "/mnt/pool/home"}}}})
    assert got[0]["to"] == "nas2"
    _g, problems = nas_backups.from_config({"nas_backups": {"x": {"copies": {"/home": "/m/h"}, "nas": "bad name!"}}})
    assert any("nas, the NAS" in p for p in problems)
    devices = {"nas1": {}, "nas10": {}}
    assert lab_view._lands_on("nas1-scratch", devices) == "nas1"
    assert lab_view._lands_on("nas10-home", devices) == "nas10"
    assert lab_view._lands_on("nas1: shared home", devices) == "nas1"
    assert lab_view._lands_on("other", devices) is None


def test_a_pis_copies_are_asked_of_their_own_machines_only(monkeypatch):
    from nomad.console.app.api.routes import files as FR
    from nomad.console.app.api.routes import nas_copies as NC
    seen = []
    monkeypatch.setattr(FR, "_remote", lambda: "remote")
    monkeypatch.setattr(FR, "_sites", lambda remote, caller: (seen.append(caller) or ([{"name": "c1"}], {})))
    NC._gate_sites("pi1")
    NC._gate_sites()
    assert seen == [{"username": "pi1", "role": "viewer"}, None]

    async def ask(remote, site, hub, user, op, timeout, **o):
        if site["name"] == "ws9":
            return {"ok": False, "error": "no account pi1 here"}
        if site["name"] == "ws8":
            return {"ok": False, "error": "didn't answer in time"}
        if op == "nas-copies":
            return {"ok": True, "copies": [{"name": "nas1-scratch", "to": "nas1", "roots": [], "at": "23:40"}]}
        return {"ok": True}
    monkeypatch.setattr(NC, "_gate_sites", lambda user=None: ("remote", [{"name": "c1"}, {"name": "ws8"},
                                                                         {"name": "ws9"}], {}))
    monkeypatch.setattr(FR, "_ask", ask)
    monkeypatch.setattr(NC, "_last_copies", lambda names: {})
    got = asyncio.run(NC._copies_of("pi1"))
    assert [(c["nas"], c["to"]) for c in got["copies"]] == [("nas1-scratch", "nas1")]
    assert got["problems"] == ["ws8: didn't answer in time"]           # no account there: not a problem


DEMO = '''
import json, os, sys
from pathlib import Path
where = Path(sys.argv[1])
from nomad.demo import console_demo_env
os.environ.update(console_demo_env(where))
from fastapi.testclient import TestClient
from nomad.console.app.main import app
c = TestClient(app, base_url="http://127.0.0.1:8800")
def tok(who):
    return {"Authorization": "Bearer " + c.post("/api/auth/demo", json={"username": who}).json()["token"]}
hg, he = tok("grace"), tok("eve")
out = {}
cl = c.get("/api/storage/lab/cleanup", headers=hg).json()
out["places"] = [[p["server"], p["path"], p["own"], p.get("repeat_bytes", 0)] for p in cl["places"]]
out["devices"] = [[d["server"], d["available_bytes"], sorted(x["name"] for x in d["copies"])] for d in cl["devices"]]
out["rows"] = {f'{r["person"]}:{r["path"]}': [r["bytes"], (r.get("repeats") or {}).get("extra_bytes"), r["folders"]]
               for r in cl["rows"] if not r["own"]}
nc = c.get("/api/storage/lab/nas-copies", headers=hg).json()
out["copies"] = {x["nas"]: [x["to"], x["on"], x["until_chosen"], [r["root"] for r in x["roots"]],
                            [f["name"] for r in x["roots"] for f in r["folders"]]] for x in nc["copies"]}
out["problems"] = nc.get("problems")
out["eve_problems"] = c.get("/api/storage/lab/nas-copies", headers=he).json().get("problems")
# Grace splits her big folder: runs-2024 to nas-02, the rest to the archive
for name, want in (("nas-02-scratch", ["runs-2024"]), ("nas-03-scratch", ["frames", "inputs", "logs", "runs-2023"])):
    x = next(y for y in nc["copies"] if y["nas"] == name)
    ids = [f["id"] for r in x["roots"] for f in r["folders"] if f["name"] in want]
    r = c.post("/api/storage/lab/nas-copies/choose", headers=hg, json={"site": x["site"], "nas": name, "lead": "grace",
               "roots": {x["roots"][0]["root"]: {"files": False, "folders": ids}}})
    out.setdefault("saved", []).append(r.status_code)
again = c.get("/api/storage/lab/nas-copies", headers=hg).json()
out["after"] = {x["nas"]: sorted(f["name"] for r in x["roots"] for f in r["folders"] if f["chosen"])
                for x in again["copies"] if x["nas"].endswith("-scratch")}
print(json.dumps(out))
'''


def test_the_demo_shows_a_labs_harder_cases(tmp_path):
    env = {**os.environ, "HOME": str(tmp_path / "home"),
           "PYTHONPATH": os.pathsep.join([str(ROOT), os.environ.get("PYTHONPATH", "")])}
    where = tmp_path / "demo"
    r = subprocess.run([sys.executable, "-m", "nomad.cli", "demo", "--console", str(where), "--days", "2"],
                       capture_output=True, text=True, timeout=600, env=env, cwd="/")
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    r = subprocess.run([sys.executable, "-c", DEMO, str(where)], capture_output=True, text=True, timeout=300,
                       env=env, cwd="/")
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    TB, GB = 10 ** 12, 10 ** 9
    scratch = [p for p in out["places"] if p[:2] == ["demo-cluster", "/scratch"]]
    assert scratch and scratch[0][2] is False and scratch[0][3] == 2300 * GB
    # the PI's folder is bigger than either NAS's room, not than both
    big = out["rows"]["grace:/scratch"]
    rooms = {d[0]: d[1] for d in out["devices"]}
    assert big[0] == 5200 * GB and big[1] == 2300 * GB
    assert big[0] > max(rooms.values()) and big[0] < sum(rooms.values())
    assert {d[0]: d[2] for d in out["devices"]} == {"nas-02": ["nas-02", "nas-02-scratch"],
                                                     "nas-03": ["nas-03", "nas-03-scratch"]}
    # a copy of the PI's folder itself to each NAS: the folders inside it offered
    for name, to in (("nas-02-scratch", "nas-02"), ("nas-03-scratch", "nas-03")):
        assert out["copies"][name][:4] == [to, "demo-cluster:/scratch", "nothing", ["/scratch/grace"]]
        assert out["copies"][name][4] == ["frames", "inputs", "logs", "runs-2023", "runs-2024"]
    # Eve's own folder on the whole scratch: no copy reads it (Move to... says so)
    assert "eve:/scratch" in out["rows"] and not any(
        v[1] == "demo-cluster:/scratch" and v[3] == ["/scratch"] for v in out["copies"].values())
    assert out["problems"] == ["chem-ws04: didn't answer in time"] == out["eve_problems"]
    assert out["saved"] == [200, 200]
    assert out["after"] == {"nas-02-scratch": ["runs-2024"], "nas-03-scratch": ["frames", "inputs", "logs", "runs-2023"]}
