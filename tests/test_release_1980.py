"""1.98.0: a lab's PI (or its research assistant) saves a person's folders
to the lab's NAS every night or once, from the Members page as well as My
lab > Storage ("Save to NAS…", "Move to…" before). A folder copied once is
listed to the NAS until a report of a copy that went well comes back; then
no longer (the NAS keeps what it copied). And Admin > People finds anyone
with an account on the clusters."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from nomad.storage import nas_backups
from nomad.submit import gate_backup

A, B, C = "@" + "a" * 24, "@" + "b" * 24, "@" + "c" * 24


def test_a_choice_keeps_the_folders_copied_once_among_its_folders():
    got = nas_backups.clean_choice({"roots": {"/scratch/lab1": {"files": False, "folders": [A, B],
                                                                 "once": [B, C]}}})
    # C isn't among the folders: left out; a list comes out as {id: when}, the when still to be given
    assert got == {"/scratch/lab1": {"files": False, "folders": [A, B], "once": {B: ""}}}
    got = nas_backups.clean_choice({"roots": {"/scratch/lab1": {"folders": [A], "once": {A: "2027-01-02T10:00:00"}}}})
    assert got["/scratch/lab1"]["once"] == {A: "2027-01-02T10:00:00"}
    # none once: no "once" at all (a file a gate before 1.98.0 reads as it always did)
    assert "once" not in nas_backups.clean_choice({"roots": {"/x": {"folders": [A], "once": []}}})["/x"]
    for bad in ({A: "yesterday"}, ["not-an-id"], "B"):
        with pytest.raises(ValueError):
            nas_backups.clean_choice({"roots": {"/x": {"folders": [A], "once": bad}}})


def test_the_lists_mark_a_folder_copied_once():
    entries = [{"id": A, "name": "ann"}, {"id": B, "name": "bo"}, {"id": "@files"}]
    choice = {"roots": {"/x": {"files": True, "folders": [A, B], "once": {B: "2027-01-02T10:00:00"}}}}
    kept, _files = nas_backups.chosen(entries, choice, "nothing", "/x")
    assert [e.get("once") for e in kept] == [None, "2027-01-02T10:00:00", None]
    marked, _ = nas_backups.chosen(entries, choice, "nothing", "/x", mark=True)
    assert marked[1] == {"id": B, "name": "bo", "chosen": True, "once": "2027-01-02T10:00:00"}


def test_when_each_folder_was_picked_once_is_kept_from_before(tmp_path, monkeypatch):
    nas_backups.write_choice("nas1", {"/x": {"files": False, "folders": [A, B], "once": {A: "2027-01-01T09:00:00"}}},
                             home=str(tmp_path))
    clean = nas_backups.clean_choice({"roots": {"/x": {"files": False, "folders": [A, B, C], "once": [A, C]}}})
    monkeypatch.setattr(nas_backups, "choice_path", lambda name, home=None: str(tmp_path / ".config/nomad/nas-copies"
                                                                              / f"{name}.json"))
    gate_backup._stamp_once("nas1", clean, now="2027-01-03T12:00:00")
    # A was picked once before: its time stays (a copy that went well since still counts); C is new
    assert clean["/x"]["once"] == {A: "2027-01-01T09:00:00", C: "2027-01-03T12:00:00"}


def _report(place: Path, stamp: str, copies: list, **more):
    place.mkdir(parents=True, exist_ok=True)
    (place / f"{stamp}.json").write_text(json.dumps({"nomad_backup": 1, "copies": copies, **more}))


def test_a_folder_copied_once_is_no_longer_listed_after_a_copy_of_it_went_well(tmp_path):
    place = tmp_path / "backups" / "nas1"
    once = {A: "2027-01-02T10:00:00", B: "2027-01-02T10:00:00", C: "2027-01-02T10:00:00"}
    # before it was picked: doesn't count
    _report(place, "20270102T013000", [{"root": "/x", "kind": "dir", "entry": "ann", "id": A, "rc": 0}])
    assert gate_backup.once_done("nas1", "/x", once, place=str(place)) == {}
    # a try (dry run) doesn't count; a failed copy doesn't; a copy that went well does (by its id, or by
    # its name from a NAS script before 1.98.0, whose report has no id)
    _report(place, "20270102T233000", [{"root": "/x", "kind": "dir", "entry": "ann", "id": A, "rc": 0}], dry_run=True)
    _report(place, "20270103T020000", [
        {"root": "/x", "kind": "dir", "entry": "ann", "id": A, "rc": 0},
        {"root": "/x", "kind": "dir", "entry": "bo", "rc": 23},
        {"root": "/x", "kind": "dir", "entry": "cy", "id": C, "rc": 12},
        {"root": "/other", "kind": "dir", "entry": "dee", "rc": 0}])
    bo = gate_backup.token_of("bo")
    done = gate_backup.once_done("nas1", "/x", {**once, bo: "2027-01-02T10:00:00"}, place=str(place))
    assert done == {A: "2027-01-03T02:00:00", bo: "2027-01-03T02:00:00"}
    # kept beside the reports: it outlasts them
    for f in place.glob("2027*.json"):
        f.unlink()
    assert gate_backup.once_done("nas1", "/x", once, place=str(place)) == {A: "2027-01-03T02:00:00"}
    # picked once again later: that copy no longer counts
    assert gate_backup.once_done("nas1", "/x", {A: "2027-01-04T08:00:00"}, place=str(place)) == {}
    assert oct((place / gate_backup.ONCE_DONE).stat().st_mode & 0o777) == "0o600"


def test_the_gate_leaves_out_what_was_copied_once(tmp_path, monkeypatch):
    monkeypatch.setattr(gate_backup, "_report_dir", lambda name: str(tmp_path / name))
    _report(tmp_path / "nas1", "20270103T020000", [{"root": "/x", "kind": "dir", "entry": "ann", "id": A, "rc": 0}])
    entries = [{"id": A, "name": "ann", "once": "2027-01-02T10:00:00"}, {"id": B, "name": "bo"},
               {"id": "@files"}]
    kept, done = gate_backup.without_done_once("nas1", "/x", entries)
    assert [e["id"] for e in kept] == [B, "@files"] and list(done) == [A]


def test_a_research_assistants_choice_keeps_the_pis_own_once():
    from nomad.console.app.api.routes.nas_copies import _merge
    now = {"/x": {"files": True, "folders": [A, B], "once": [A]}}
    owners = {"/x": {A: "pi1", B: "ann", C: "bo"}}
    theirs = {"/x": {"files": False, "folders": [B, C], "once": [C, A]}}
    got = _merge(theirs, now, "pi1", owners)
    # the PI's own folder (A) stays as the PI left it, once; bo's goes once as the assistant said
    assert got == {"/x": {"files": True, "folders": [A, B, C], "once": [A, C]}}


def test_the_nas_report_names_each_folder_by_its_id():
    src = (Path(__file__).resolve().parents[1] / "nomad/storage/nas_pull.py").read_text()
    assert 'id=e.get("id") if kind == "dir" else None' in src


def _db(path: Path):
    import sqlite3
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE group_membership (username TEXT, group_name TEXT, gid INTEGER, cluster TEXT, "
                 "has_account INTEGER)")
    conn.executemany("INSERT INTO group_membership VALUES (?, ?, ?, ?, ?)", [
        ("ann", "lab1$", 3001, "cluster1", 1), ("ann", "users", 100, "cluster2", 1),
        ("annex", "lab1$", 3001, "cluster1", 0), ("bo", "lab1$", 3001, "cluster1", None)])
    conn.execute("CREATE TABLE jobs (user_name TEXT, source_site TEXT)")
    conn.executemany("INSERT INTO jobs VALUES (?, ?)", [("ann", "cluster3"), ("annie", "cluster1"), ("zed", "cluster1")])
    conn.commit()
    conn.close()


def test_people_are_found_in_the_groups_and_the_jobs(tmp_path, monkeypatch):
    from nomad.console.app.api.routes import auth
    from nomad.console.app.services import database
    db = tmp_path / "combined.db"
    _db(db)
    monkeypatch.setattr(database, "get_combined_db_path", lambda: db)
    found, more = auth._cluster_people("ann")
    assert sorted(found) == ["ann", "annex", "annie"] and not more
    assert found["ann"]["clusters"] == {"cluster1", "cluster2", "cluster3"}
    # listed in a group, with no account anywhere it lives
    assert found["annex"]["account"] is False and found["annex"]["clusters"] == set()
    assert found["annie"]["clusters"] == {"cluster1"} and found["annie"]["account"] is True
    # a part of the name in the groups; the jobs only by its start
    assert sorted(auth._cluster_people("nn")[0]) == ["ann", "annex"]


SEARCH = '''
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
ha, hg = tok("adam"), tok("grace")
out = {}
out["short"] = c.get("/api/auth/users/search?q=a", headers=ha).json()
got = c.get("/api/auth/users/search?q=gr", headers=ha).json()
out["gr"] = [(p["username"], p["signed_in"], p["role"], bool(p["clusters"]), p["labs"]) for p in got["people"]]
out["viewer"] = c.get("/api/auth/users/search?q=gr", headers=hg).status_code
# once, from the PI's Save to NAS: the archive takes alice's folder once
copies = {x["nas"]: x for x in c.get("/api/storage/lab/nas-copies", headers=hg).json()["copies"]}
a3 = copies["nas-03"]
root = a3["roots"][0]["root"]
alice = next(f["id"] for f in a3["roots"][0]["folders"] if f["name"] == "alice")
r = c.post("/api/storage/lab/nas-copies/choose", headers=hg, json={"site": a3["site"], "nas": "nas-03", "lead": "grace",
           "roots": {root: {"files": False, "folders": [alice], "once": [alice]}}})
out["once_saved"] = r.status_code
again = {x["nas"]: x for x in c.get("/api/storage/lab/nas-copies", headers=hg).json()["copies"]}["nas-03"]
f = next(f for f in again["roots"][0]["folders"] if f["name"] == "alice")
out["once"] = [again["once"], f["chosen"], bool(f["once"]), f["once_done"]]
print(json.dumps(out))
'''


def test_the_demo_finds_people_and_copies_a_folder_once(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "HOME": str(tmp_path / "home"),
           "PYTHONPATH": os.pathsep.join([str(root), os.environ.get("PYTHONPATH", "")])}
    where = tmp_path / "demo"
    r = subprocess.run([sys.executable, "-m", "nomad.cli", "demo", "--console", str(where), "--days", "2"],
                       capture_output=True, text=True, timeout=600, env=env, cwd="/")
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    r = subprocess.run([sys.executable, "-c", SEARCH, str(where)], capture_output=True, text=True,
                       timeout=300, env=env, cwd="/")
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["short"]["people"] == [] and out["short"]["short"] is True
    grace = next(p for p in out["gr"] if p[0] == "grace")
    assert grace[2] == "viewer" and grace[3] and grace[4]          # on the cluster, and leads her lab
    assert out["viewer"] == 403
    assert out["once_saved"] == 200
    assert out["once"] == [True, True, True, None]


def test_the_pages_say_save_to_nas_and_how_often():
    root = Path(__file__).resolve().parents[1]
    page = (root / "console/frontend/src/components/StorageUse.jsx").read_text()
    assert page.count("Save to NAS…") >= 3 and "Move to…\n" not in page
    assert "How often" in page and "Every night" in page and 'value="once"' in page
    assert "function PersonSave" in page and "save={user}" in page and "save={m.name}" in page
    settings = (root / "console/frontend/src/pages/SettingsPage.jsx").read_text()
    assert "Find anyone with an account on the clusters" in settings and "/api/auth/users/search" in settings


def test_staff_find_anyone_on_the_clusters_on_admin_people():
    page = (Path(__file__).resolve().parents[1] / "console/frontend/src/pages/EduTrajectoryPage.jsx").read_text()
    assert "On the clusters, no finished jobs in the last" in page and "/api/search?q=" in page
    assert "Find anyone on the clusters" in page
    # someone with no finished job lately: View as, and their jobs
    assert "View as {name}</ViewAsButton>" in page
