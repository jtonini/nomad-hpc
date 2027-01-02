"""1.99.0: Set aside. A lab's PI (or its research assistant) sets aside a
folder whose NAS copy checks out: renamed where it is, as its owner, to a
hidden name, put back as it was until its days are up, then emptied. Never
on the NAS. And the hand-over of someone's data when they leave."""
from __future__ import annotations

import json
import os
import subprocess
import time
import types
from pathlib import Path

import pytest

from nomad.storage import nas_backups as NB
from nomad.submit import gate as G
from nomad.submit import gate_backup as GB

KEY = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIB1pYlmT0kW7qsH6G8tXfJ4nT4mYy0Qm0a5W7F8n1lE9 nas1"


def test_set_aside_names_and_settings():
    n = GB.set_aside_name("ann", now=time.mktime((2027, 1, 2, 8, 30, 0, 0, 0, -1)))
    assert n == ".nomad-set-aside.20270102T083000.ann" and GB.SET_ASIDE_RE.fullmatch(n)
    long = GB.set_aside_name("é" * 200)
    assert len(os.fsencode(long)) <= 255 and long.encode().decode()           # cut on a character's edge
    got, why = NB.one("nas1", {"copies": {"/home": "/mnt/p/h"}, "set_aside_days": 14})
    assert got["set_aside_days"] == 14 and not why
    assert NB.one("nas1", {"copies": {"/home": "/mnt/p/h"}})[0]["set_aside_days"] == 30
    assert NB.one("nas1", {"copies": {"/home": "/mnt/p/h"}, "set_aside_days": 0})[1]


def test_the_copy_state_comes_from_the_reports_and_when_each_copy_began(tmp_path):
    place = tmp_path / "nas1"
    place.mkdir()
    ann, bo, cy = GB.token_of("ann"), GB.token_of("bo"), GB.token_of("cy")
    (place / GB.SENT).write_text(json.dumps({"/home": {ann: "2027-01-02T23:41:00", bo: "2027-01-02T23:50:00",
                                                        cy: "2027-01-04T00:10:00"}}))
    (place / "20270103T031500.json").write_text(json.dumps({"nomad_backup": 1, "copies": [
        {"root": "/home", "kind": "dir", "id": ann, "entry": "ann", "rc": 0, "unreadable": 0},
        {"root": "/home", "kind": "dir", "entry": "bo", "rc": 23, "unreadable": 4},
        {"root": "/home", "kind": "dir", "id": cy, "entry": "cy", "rc": 0}]}))
    (place / GB.ONCE_DONE).write_text("{}")                             # never taken as a report
    got = GB.copy_state("nas1", "/home", [ann, bo, cy, "nope"], place=str(place))
    assert got[ann] == {"at": "2027-01-03T03:15:00", "rc": 0, "unreadable": 0, "ok": True,
                        "began": "2027-01-02T23:41:00", "running": False}
    assert got[bo]["ok"] is False and got[bo]["unreadable"] == 4          # by its name (an older NAS script)
    assert got[cy]["running"] is True                                     # began again, not reported yet
    assert "nope" not in got


def test_the_once_done_file_is_a_dot_file_now(tmp_path):
    place = tmp_path / "nas1"
    place.mkdir()
    (place / GB.ONCE_DONE_BEFORE).write_text(json.dumps({"/x": {GB.token_of("a"): "2027-01-03T00:00:00"}}))
    got = GB.once_done("nas1", "/x", {GB.token_of("a"): "2027-01-02T00:00:00"}, place=str(place))
    assert got and (place / GB.ONCE_DONE).exists() and not (place / GB.ONCE_DONE_BEFORE).exists()
    assert NB.reports("nas1", home="/h").endswith("*.json") and GB.ONCE_DONE.startswith(".")


def test_the_run_side_renames_puts_back_and_empties(tmp_path):
    root = tmp_path / "home"
    (root / "ann" / "run1").mkdir(parents=True)
    (root / "ann" / "run1" / "out.dat").write_text("x" * 100)
    os.symlink("/etc", root / "link")
    new = GB.set_aside_name("ann")
    assert GB.run_set_aside("set-aside-dir", ["--dir", str(root / "ann"), "--as", new]) == {"ok": True, "as": new}
    assert not (root / "ann").exists() and (root / new / "run1" / "out.dat").exists()
    for bad, why in ((["--dir", str(root / "link"), "--as", GB.set_aside_name("link")], "not a folder"),
                     (["--dir", str(root / "new"), "--as", "plain-name"], "set-aside name"),
                     (["--dir", str(root / ".." / "x"), "--as", new], "plain full path")):
        with pytest.raises(G.Refused, match=why):
            GB.run_set_aside("set-aside-dir", bad)
    (root / "ann").mkdir()
    (root / "ann" / "new.txt").write_text("new")
    with pytest.raises(G.Refused, match="something new has that name"):
        GB.run_set_aside("put-back-dir", ["--dir", str(root / new), "--to", "ann"])
    (root / "ann" / "new.txt").unlink()
    (root / "ann").rmdir()
    assert GB.run_set_aside("put-back-dir", ["--dir", str(root / new), "--to", "ann"])["ok"]
    assert (root / "ann" / "run1" / "out.dat").exists()
    with pytest.raises(G.Refused, match="a folder set aside"):
        GB.run_set_aside("empty-dir", ["--dir", str(root / "ann")])          # only a set-aside name, ever
    GB.run_set_aside("set-aside-dir", ["--dir", str(root / "ann"), "--as", new])
    assert GB.run_set_aside("empty-dir", ["--dir", str(root / new)]) == {"ok": True, "emptying": True}
    for _ in range(100):
        if not (root / new).exists():
            break
        time.sleep(0.05)
    assert not (root / new).exists() and os.path.islink(root / "link")
    assert GB.run_set_aside("empty-dir", ["--dir", str(root / new)]) == {"ok": True, "gone": True}
    seen = GB.run_set_aside("newest", ["--dir", str(tmp_path), "--seconds", "5"])
    assert seen["ok"] and seen["done"] and seen["seen"] >= 2 and seen["closed"] == 0


# ── the hub's key, for the lead: the whole way, with a stand-in sudo ─────────

@pytest.fixture
def lab(tmp_path, monkeypatch):
    root = tmp_path / "home"
    for n in ("ann", "bo"):
        (root / n).mkdir(parents=True)
        (root / n / "data.txt").write_text(n)
    me = tmp_path / "me"
    me.mkdir()
    monkeypatch.setenv("HOME", str(me))
    toml = tmp_path / "nomad.toml"
    toml.write_text('[nas_backups.nas1]\nnas_key = "' + KEY + '"\nnas_address = "10.0.0.9"\n'
                    f'copies = {{ "{root}" = "/mnt/pool/copies/home" }}\nlead = "pi1"\nchosen_by = "lead"\n'
                    'set_aside_days = 30\n')
    toml.chmod(0o600)
    monkeypatch.setenv("NOMAD_GATE_CONFIG", str(toml))
    monkeypatch.setattr(G, "private_groups", lambda account: set(), raising=False)
    monkeypatch.setattr(G, "_account", lambda: "gateacct")
    monkeypatch.setattr(G, "_log", lambda m: None)
    monkeypatch.setattr(G, "_uid", lambda: os.getuid())
    monkeypatch.setattr(GB, "_lead_uid", lambda lead: os.getuid())
    # whose account a folder's owner is: none unless a test says so (the folders here are owned by
    # whoever runs the tests: root in one place, a person's account in another)
    owners = {}
    monkeypatch.setattr(GB, "_person_or_none", lambda owner: owners.get(owner))
    calls = []

    def run_(argv, **kw):
        calls.append(argv)
        if "-l" in argv:
            return subprocess.CompletedProcess(argv, 0, "", "")
        i = argv.index("run")
        op, rest = argv[i + 1], argv[i + 2:]
        try:
            if op == "backup-list":
                doc = {"ok": True, **GB.listed(rest)}
            else:
                doc = GB.run_set_aside(op, rest)
        except G.Refused as e:
            doc = {"ok": False, "error": str(e)}
        return subprocess.CompletedProcess(argv, 0, json.dumps(doc) + "\n", "")

    # the lead's choice: ann's folder is on the copy, bo's isn't
    GB.choose(["--nas", "nas1", "--roots", str(root)],
              json.dumps({"roots": {str(root): {"files": False, "folders": [GB.token_of("ann")]}}}))
    return types.SimpleNamespace(root=str(root), run_=run_, calls=calls, me=me, owners=owners)


def _copied(lab, began: float, report_at: float, rc=0, unreadable=0, name="ann"):
    place = Path(GB._report_dir("nas1"))
    place.mkdir(parents=True, exist_ok=True)
    GB.note_sent("nas1", lab.root, GB.token_of(name), now=began)
    stamp = time.strftime("%Y%m%dT%H%M%S", time.localtime(report_at))
    (place / f"{stamp}.json").write_text(json.dumps({"nomad_backup": 1, "copies": [
        {"root": lab.root, "kind": "dir", "id": GB.token_of(name), "entry": name, "rc": rc,
         "unreadable": unreadable}]}))


def serve_(lab, op, entry="ann", now=None):
    got = {"--nas": "nas1"} if op == "set-asides" else {"--nas": "nas1", "--root": lab.root,
                                                          "--entry": GB.token_of(entry)}
    return GB.set_aside_serve(op, got, "pi1", "/g/nomad-gate", "/usr/bin/sudo", lab.run_, {}, now=now)


def test_a_folder_is_set_aside_only_when_its_copy_checks_out(lab):
    t = time.time()
    with pytest.raises(G.Refused, match="no night's copy"):
        serve_(lab, "set-aside")
    with pytest.raises(G.Refused, match="isn't on nas1's copy"):
        serve_(lab, "set-aside", entry="bo")
    # a copy that began before the last change (ctime is now): not taken as copied
    _copied(lab, began=t - 50, report_at=t + 10)
    with pytest.raises(G.Refused, match="changed since its last copy"):
        serve_(lab, "set-aside")
    # a copy with files it couldn't read
    _copied(lab, began=t + 1000, report_at=t + 2000, rc=23, unreadable=3)
    with pytest.raises(G.Refused, match="3 of its files couldn't be read"):
        serve_(lab, "set-aside")
    # a copy that began and hasn't reported yet
    _copied(lab, began=t + 3000, report_at=t + 2500)
    with pytest.raises(G.Refused, match="hasn't reported yet"):
        serve_(lab, "set-aside")
    assert (Path(lab.root) / "ann").exists()
    # whole, reported after it began, nothing changed since: set aside, as the lead here (no owner account)
    _copied(lab, began=t + 4000, report_at=t + 5000)
    got = serve_(lab, "set-aside", now=t + 6000)
    rec = got["record"]
    assert got["ok"] and rec["state"] == "set aside" and rec["by"] == "pi1" and rec["nas"] == "nas1"
    assert not (Path(lab.root) / "ann").exists() and (Path(lab.root) / rec["as"] / "data.txt").read_text() == "ann"
    assert GB._epoch(rec["empty_after"]) - GB._epoch(rec["at"]) == 30 * 86400
    # the NAS never lists it again (so never copies it again as a new folder)
    assert [e["name"] for e in GB.listed(["--root", lab.root, "--lead", "pi1"])["entries"]] == ["bo"]
    listed = serve_(lab, "set-asides", now=t + 7000)
    assert [r["name"] for r in listed["set_aside"]] == ["ann"] and listed["days"] == 30
    # put back, as it was
    assert serve_(lab, "put-back")["record"]["state"] == "put back"
    assert (Path(lab.root) / "ann" / "data.txt").read_text() == "ann"
    with pytest.raises(G.Refused, match="no folder set aside"):
        serve_(lab, "put-back")


def test_it_is_set_aside_as_its_owner_where_they_have_an_account(lab):
    import pwd
    me = pwd.getpwuid(os.getuid())
    lab.owners[me.pw_name] = me                 # the folders are this account's: as if it were a person's
    t = time.time()
    _copied(lab, began=t + 1000, report_at=t + 2000)
    rec = serve_(lab, "set-aside", now=t + 3000)["record"]
    assert rec["by"] == me.pw_name and rec["owner"] == me.pw_name and rec["lead"] == "pi1"
    walked = [a for a in lab.calls if a[-1] != "run" and "run" in a and a[a.index("run") + 1] in ("newest", "set-aside-dir")]
    assert walked and all(a[a.index("-u") + 1] == me.pw_name for a in walked)    # looked through and renamed as them
    assert serve_(lab, "put-back")["record"]["state"] == "put back"


def test_its_days_up_it_is_emptied_and_never_anything_else(lab):
    t = time.time()
    _copied(lab, began=t + 1000, report_at=t + 2000)
    rec = serve_(lab, "set-aside", now=t + 3000)["record"]
    kept = Path(lab.root) / rec["as"]
    # before its days are up: still there
    assert serve_(lab, "set-asides", now=t + 3000 + 29 * 86400)["set_aside"][0]["state"] == "set aside"
    assert kept.exists()
    # after: emptied in the background, as whoever set it aside
    doc = serve_(lab, "set-asides", now=t + 3000 + 31 * 86400)
    assert doc["set_aside"][0]["state"] in ("emptying", "emptied")
    for _ in range(100):
        if not kept.exists():
            break
        time.sleep(0.05)
    assert not kept.exists() and (Path(lab.root) / "bo" / "data.txt").exists()
    assert serve_(lab, "set-asides", now=t + 3000 + 32 * 86400)["set_aside"][0]["state"] == "emptied"


def test_emptied_at_once_when_the_pi_says_so(lab):
    t = time.time()
    _copied(lab, began=t + 1000, report_at=t + 2000)
    rec = serve_(lab, "set-aside", now=t + 3000)["record"]
    assert serve_(lab, "empty-now")["record"]["state"] in ("emptying", "emptied")
    for _ in range(100):
        if not (Path(lab.root) / rec["as"]).exists():
            break
        time.sleep(0.05)
    assert not (Path(lab.root) / rec["as"]).exists()


def test_the_hub_asks_for_it_through_serve_edit_only(lab, monkeypatch):
    out = []
    monkeypatch.setattr(G, "person", lambda name: types.SimpleNamespace(pw_name=name))
    monkeypatch.setattr(G, "_sudo", lambda: "/usr/bin/sudo")
    monkeypatch.setattr(G, "answer", lambda doc, code=0: out.append(doc) or code)

    def serve(cmd, edit=True):
        return G.serve("/g/nomad-gate", env={"SSH_ORIGINAL_COMMAND": cmd}, run_=lab.run_, edit=edit,
                       slot_=lambda: os.open(os.devnull, os.O_RDONLY), check_=lambda me: None)
    assert serve("nomad-gate set-asides --user pi1 --nas nas1") == 0 and out[-1]["set_aside"] == []
    assert serve("nomad-gate set-asides --user pi1 --nas nas1", edit=False) != 0
    assert serve(f"nomad-gate set-aside --user pi1 --nas nas1 --root {lab.root} --entry nope") != 0
    assert serve(f"nomad-gate set-aside --user ann --nas nas1 --root {lab.root} --entry {GB.token_of('ann')}") != 0
    assert (Path(lab.root) / "ann").exists()
    # the copies a lead leads say Set aside is there, and its days
    assert GB.for_lead("nas-copies", {}, "pi1")[0]["set_aside_days"] == 30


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
hg, he, hb = tok("grace"), tok("eve"), tok("bob")
out = {}
copies = {x["nas"]: x for x in c.get("/api/storage/lab/nas-copies", headers=hg).json()["copies"]}
n2, n3 = copies["nas-02"], copies["nas-03"]
out["offered"] = [n2["set_aside"], n2["set_aside_days"]]
folders = {f["name"]: f for f in n2["roots"][0]["folders"]}
out["copied"] = sorted(n for n, f in folders.items() if f.get("copied") and f["copied"]["ok"])
root = n2["roots"][0]["root"]
def body(copy, name, **more):
    f = next(f for f in copy["roots"][0]["folders"] if f["name"] == name)
    return {"site": copy["site"], "nas": copy["nas"], "lead": copy["lead"], "root": copy["roots"][0]["root"], "entry": f["id"], **more}
# not copied whole to nas-03 yet: refused
out["no_copy"] = c.post("/api/storage/lab/nas-copies/set-aside", headers=hg, json=body(n3, "alice")).status_code
# the research assistant can't set aside her PI's own folder
out["pi_own"] = c.post("/api/storage/lab/nas-copies/set-aside", headers=he, json=body(n2, "grace")).status_code
out["student"] = c.post("/api/storage/lab/nas-copies/set-aside", headers=hb, json=body(n2, "alice")).status_code
b = body(n2, "alice")
r = c.post("/api/storage/lab/nas-copies/set-aside", headers=hg, json=b)
rec = r.json()["record"]
out["done"] = [r.status_code, rec["state"], rec["as"].startswith(".nomad-set-aside."), rec["as"].endswith(".alice"),
               rec["empty_after"] > rec["at"]]
listed = {x["nas"]: x for x in c.get("/api/storage/lab/nas-copies", headers=hg).json()["copies"]}["nas-02"]
out["listed_after"] = sorted(f["name"] for f in listed["roots"][0]["folders"])
out["eve_sees"] = [x["name"] for x in c.get("/api/storage/lab/nas-copies/set-aside", headers=he).json()["set_aside"]]
out["wrong_name"] = c.post("/api/storage/lab/nas-copies/set-aside/empty", headers=hg, json={**b, "confirm": "alic"}).status_code
r = c.post("/api/storage/lab/nas-copies/set-aside/put-back", headers=hg, json=b)
out["put_back"] = [r.status_code, r.json()["record"]["state"]]
again = {x["nas"]: x for x in c.get("/api/storage/lab/nas-copies", headers=hg).json()["copies"]}["nas-02"]
out["back"] = "alice" in [f["name"] for f in again["roots"][0]["folders"]]
r = c.post("/api/storage/lab/nas-copies/set-aside", headers=hg, json=body(again, "charlie"))
r = c.post("/api/storage/lab/nas-copies/set-aside/empty", headers=hg, json={**body(n2, "charlie"), "confirm": "charlie"})
out["emptied"] = [r.status_code, r.json()["record"]["state"]]
print(json.dumps(out))
'''


def test_the_demo_sets_aside_puts_back_and_empties(tmp_path):
    root = Path(__file__).resolve().parents[1]
    env = {**os.environ, "HOME": str(tmp_path / "home"),
           "PYTHONPATH": os.pathsep.join([str(root), os.environ.get("PYTHONPATH", "")])}
    where = tmp_path / "demo"
    r = subprocess.run([__import__("sys").executable, "-m", "nomad.cli", "demo", "--console", str(where), "--days", "2"],
                       capture_output=True, text=True, timeout=600, env=env, cwd="/")
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    r = subprocess.run([__import__("sys").executable, "-c", DEMO, str(where)], capture_output=True, text=True,
                       timeout=300, env=env, cwd="/")
    assert r.returncode == 0, r.stderr[-3000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    assert out["offered"] == [True, 30]
    assert out["copied"] == ["alice", "charlie", "eve", "grace"]
    assert out["no_copy"] == 409 and out["pi_own"] == 403 and out["student"] in (403, 404)
    assert out["done"] == [200, "set aside", True, True, True]
    assert out["listed_after"] == ["charlie", "eve", "grace"]       # never copied again while set aside
    assert out["eve_sees"] == ["alice"]
    assert out["wrong_name"] == 422
    assert out["put_back"] == [200, "put back"] and out["back"] is True
    assert out["emptied"][0] == 200 and out["emptied"][1] in ("emptying", "emptied")


def test_the_pages_say_set_aside_not_move():
    root = Path(__file__).resolve().parents[1]
    page = (root / "console/frontend/src/components/StorageUse.jsx").read_text()
    assert "Set aside…" in page and "Put back" in page and "Empty now…" in page
    assert "export function SetAsideList" in page and "export function HandOver" in page
    assert "Move to" not in page and ">Move<" not in page
    check = (root / "console/frontend/src/components/LabCheck.jsx").read_text()
    assert "Their data: save it to your NAS, then set it aside…" in check and "<HandOver person=" in check
