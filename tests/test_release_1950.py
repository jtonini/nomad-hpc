"""1.95.0: Move to... with more than one NAS. Each of a person's folders gets
its own "Goes to": one NAS or another, so a lab with several NAS splits its
data between them. A folder sent to a new NAS switches: it joins that NAS's
copy first, then leaves the one it was on (which keeps the copy it has, no
longer updated). The demo's lab has a second NAS, an archive, whose nightly
copy takes nothing until the PI picks."""
import json
import os
import subprocess
import sys
from pathlib import Path

DEMO_PAGES = '''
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
def copies(h):
    return {x["nas"]: x for x in c.get("/api/storage/lab/nas-copies", headers=h).json()["copies"]}
def chosen(x):
    return sorted(f["name"] for r in x["roots"] for f in r["folders"] if f["chosen"])
out = {}
hg, he = tok("grace"), tok("eve")
first = copies(hg)
out["first"] = {n: [x["until_chosen"], x["chose"], chosen(x), x["on"]] for n, x in first.items()}
out["cards"] = [(d["server"], d["people"]) for d in c.get("/api/storage/lab/cleanup", headers=hg).json()["devices"]]
# Grace switches alice's folder from nas-02 to the archive: the archive takes it first, then nas-02 lets it go
a2, a3 = first["nas-02"], first["nas-03"]
root = a3["roots"][0]["root"]
alice = next(f["id"] for f in a3["roots"][0]["folders"] if f["name"] == "alice")
r3 = c.post("/api/storage/lab/nas-copies/choose", headers=hg, json={"site": a3["site"], "nas": "nas-03", "lead": "grace",
            "roots": {root: {"files": False, "folders": [alice]}}})
keep = [f["id"] for f in a2["roots"][0]["folders"] if f["chosen"] and f["name"] != "alice"]
r2 = c.post("/api/storage/lab/nas-copies/choose", headers=hg, json={"site": a2["site"], "nas": "nas-02", "lead": "grace",
            "roots": {root: {"files": True, "folders": keep}}})
out["saved"] = [r3.status_code, r2.status_code]
out["grace"] = {n: chosen(x) for n, x in copies(hg).items()}
# Eve, for her PI, sends charlie's folder to the archive too
e3 = copies(he)["nas-03"]
ch = next(f["id"] for f in e3["roots"][0]["folders"] if f["name"] == "charlie")
mine = [f["id"] for f in e3["roots"][0]["folders"] if f["chosen"]] + [ch]
re3 = c.post("/api/storage/lab/nas-copies/choose", headers=he, json={"site": e3["site"], "nas": "nas-03", "lead": "grace",
             "roots": {root: {"files": False, "folders": mine}}})
out["eve"] = [re3.status_code, chosen(copies(hg)["nas-03"])]
print(json.dumps(out))
'''


def test_the_demo_splits_a_labs_folders_between_its_two_nas(tmp_path):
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
    everyone = ["alice", "charlie", "eve", "grace"]
    # nas-02 copies everything until the PI picks; the archive nothing; both read the lab's scratch folder
    assert out["first"]["nas-02"][:3] == ["everything", False, everyone]
    assert out["first"]["nas-03"][:3] == ["nothing", False, []]
    assert out["first"]["nas-02"][3] == out["first"]["nas-03"][3]
    assert out["cards"] == [["nas-02", 4], ["nas-03", 2]]
    assert out["saved"] == [200, 200]
    assert out["grace"] == {"nas-02": ["charlie", "eve", "grace"], "nas-03": ["alice"],
                            "nas-02-scratch": [], "nas-03-scratch": []}      # 1.96.0: copies of the PI's own folder
    assert out["eve"] == [200, ["alice", "charlie"]]


def test_the_page_says_what_switching_does():
    page = (Path(__file__).resolve().parents[1] / "console/frontend/src/components/StorageUse.jsx").read_text()
    assert "Goes to" in page and "Stays only here" in page
    assert "the one it leaves keeps the copy it has, no longer updated" in page
    assert "new folders don't go there by themselves" in page
    lib = (Path(__file__).resolve().parents[1] / "console/frontend/src/lib/moves.js").read_text()
    assert "a folder leaves a NAS only once" in lib and "export function planSaves" in lib
