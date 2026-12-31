"""1.94.0: My lab > Storage in two parts. "Data in shared places": the
lab's data on the clusters and shared storage, place by place, with "Move
to..." (the PI or a research assistant puts someone's folders on the lab's
nightly NAS copy; nothing leaves the cluster). "Your lab's storage": the lab's
own servers, one card each, with their room, what the lab's people hold there
and the copies landing on them; never offered for cleaning. A research
assistant picks what the NAS copies, as the lab's PI."""
import json
import os
import subprocess
import sys
from pathlib import Path

from nomad.storage import lab_view
from tests.test_release_1920 import GB, lab  # noqa: F401  (the 1.92.0 lab: nas1, nas2, cluster1)


def test_the_labs_own_storage_one_card_per_server(lab):  # noqa: F811
    out = lab_view.overview(lab, None, {}, ["ann", "bob", "cy"], ["lab$"], ["nas1", "nas2"])
    nas1, nas2 = out["devices"]
    assert nas1["server"] == "nas1" and nas1["paths"] == ["/mnt/pool/home", "/mnt/pool/scratch"]
    assert nas1["lab_bytes"] == 10 * GB and nas1["people"] == 3 and nas1["copies"] == []
    # nas2 holds only a copy of nas1's homes: still the lab's, with its room and what's on it
    assert nas2["server"] == "nas2" and nas2["paths"] == ["/mnt/pool/home"]
    assert nas2["lab_bytes"] == 5 * GB and nas2["people"] == 1
    (copy,) = nas2["copies"]
    # "nas2: shared home" lands on nas2: named for its NAS
    assert copy["name"] == "nas2: shared home" and copy["from"] == "nas1:/mnt/pool/home" and copy["ok"]
    assert copy["format"] == "rsync" and copy["late"] is False
    assert {(r["server"], r["own"]) for r in out["rows"]} == {("nas1", True), ("cluster1", False)}
    assert not any(r["server"] == "nas2" for r in out["rows"])  # the copy is still no line of its own


def test_no_own_storage_no_cards(lab):  # noqa: F811
    assert lab_view.overview(lab, None, {}, ["ann", "bob", "cy"], ["lab$"], [])["devices"] == []


def test_each_line_carries_each_folders_size(lab):  # noqa: F811
    out = lab_view.overview(lab, None, {}, ["ann", "bob", "cy"], ["lab$"], [])
    rows = {(r["person"], r["server"], r["path"]): r for r in out["rows"]}
    assert rows[("bob", "nas1", "/mnt/pool/scratch")]["folder_bytes"] == {"bob": 3 * GB}
    assert rows[("cy", "nas1", "/mnt/pool/scratch")]["folder_bytes"] == {"cy": 2 * GB}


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
for who in ("grace", "eve", "bob"):
    h = {"Authorization": "Bearer " + c.post("/api/auth/demo", json={"username": who}).json()["token"]}
    out[who] = {"cleanup": c.get("/api/storage/lab/cleanup", headers=h).json(),
                "copies": c.get("/api/storage/lab/nas-copies", headers=h).json()}
    if who == "eve":
        (cp,) = [x for x in out[who]["copies"]["copies"] if x["nas"] == "nas-02"]
        root = cp["roots"][0]
        pick = [f["id"] for f in root["folders"] if f["name"] == "alice"]
        r = c.post("/api/storage/lab/nas-copies/choose", headers=h,
                   json={"site": cp["site"], "nas": cp["nas"], "lead": cp["lead"],
                         "roots": {root["root"]: {"files": False, "folders": pick}}})
        out[who]["chose"] = [r.status_code, r.json()]
    if who == "grace":
        out[who]["after"] = None
hg = {"Authorization": "Bearer " + c.post("/api/auth/demo", json={"username": "grace"}).json()["token"]}
(cp,) = [x for x in c.get("/api/storage/lab/nas-copies", headers=hg).json()["copies"] if x["nas"] == "nas-02"]
out["grace"]["after"] = sorted(f["name"] for f in cp["roots"][0]["folders"] if f["chosen"])
print(json.dumps(out))
'''


def test_the_demo_moves_and_shows_the_labs_storage(tmp_path):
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
    for who in ("grace", "eve"):
        cl = out[who]["cleanup"]
        assert cl["can_move"] is True
        assert [d["server"] for d in cl["devices"]] == ["nas-02", "nas-03"]       # 1.95.0: two
        assert all(p["own"] for p in cl["places"] if p["server"] == "nas-02")
        assert cl["devices"][0]["copies"] and cl["devices"][0]["copies"][0]["name"] == "nas-02"
    (gc,) = [x for x in out["grace"]["copies"]["copies"] if x["nas"] == "nas-02"]
    (ec,) = [x for x in out["eve"]["copies"]["copies"] if x["nas"] == "nas-02"]
    assert (gc["lead"], gc["as"]) == ("grace", "pi") and (ec["lead"], ec["as"]) == ("grace", "assistant")
    assert "grace" in [f["name"] for f in gc["roots"][0]["folders"]]
    assert "grace" not in [f["name"] for f in ec["roots"][0]["folders"]]      # the PI's own: not the assistant's
    assert out["eve"]["chose"][0] == 200 and out["eve"]["chose"][1]["demo"] is True
    assert out["grace"]["after"] == ["alice", "grace"]          # the assistant's pick, and the PI's own kept
    assert out["bob"]["copies"] == {"copies": []}               # nobody else picks
