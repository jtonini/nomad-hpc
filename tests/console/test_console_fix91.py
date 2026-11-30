"""Fix 91: practice runs from the Submit page (nomad 1.35.0 here and there).

    python -m pytest -q tests/console/test_console_fix91.py

`kits` asks the cluster's gate which practice kits are ready there, with the
site's own built ones in the folder the hub names ([submit.demos] site_dirs:
never one the caller gives). `practice` copies a kit, as the person, into a
new or empty folder of theirs; `mkdir` makes a new folder of theirs. Both
write: audited, one at a time, and only where editing is on. `make` with
`practice` (the kit as the gate described it: the hub may not have a site's
own kit) writes that kit's script with the kit's own size, the partition
practice runs go to there and its choices -- a different choice of the
person's sized as the template sizes it -- and says in the script that it is
a practice run.
"""
import sqlite3

import pytest

from nomad.console.app.api.routes import submit
from test_console_fix75 import _wait, world  # noqa: F401  (fixture)

CONFIG = {"submit": {
    "demos": {"partition": {"hpc1": "condos"}, "gpu_partition": "gpunodes",
              "site_dirs": {"hpc1": "/usr/local/sw/nomad-demos"}},
    "templates": [
        {"program": "R", "modules": ["R/*"], "default": "R/4.4.2", "inputs": [".R"],
         "run": "Rscript {input}", "cpus": 1, "mem": "16G", "time": "1-00:00:00",
         "options": [{"name": "cores", "label": "Cores",
                      "choices": [{"label": "One core"}, {"label": "8 cores", "cpus": 8}]}]},
        {"program": "GROMACS", "modules": ["gromacs/*"], "default": "gromacs/2026.2-gpu", "inputs": [".tpr"],
         "run": "gmx mdrun -s {input} -deffnm {stem}", "outputs": ["{stem}.log"], "cpus": 16, "mem": "32G",
         "time": "2-00:00:00", "gpus": 1},
    ]}}


@pytest.fixture
def hub(tmp_path, monkeypatch):
    db = tmp_path / "combined.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE modules_available (module TEXT, is_default INTEGER, first_seen TEXT, source_site TEXT)")
    for m in ("R/4.4.2", "gromacs/2026.2-gpu"):
        conn.execute("INSERT INTO modules_available VALUES (?, 0, '', 'hpc1')", (m,))
    conn.commit()
    conn.close()
    from nomad.console.app.services import database
    monkeypatch.setattr(database, "get_combined_db_path", lambda: db)
    import nomad.actions.remote as nr
    monkeypatch.setattr(nr, "_config", lambda path=None: CONFIG)
    return db


R_KIT = {"name": "r-bootstrap", "program": "R", "cpus": 1, "mem": "2G", "time": "00:20:00", "gpus": 0, "choose": {}}
G_KIT = {"name": "gromacs-water", "program": "GROMACS", "cpus": 4, "mem": "8G", "time": "00:15:00", "gpus": 1}


def test_the_kits_there_are_a_read_with_the_hubs_folder(world, hub):  # noqa: F811
    client, who, calls, audit, _ = world
    rid = client.post("/api/submit/ask", json={"site": "hpc1", "op": "kits"}).json()["id"]
    assert _wait(client, rid)["done"]
    assert calls == [("hpc1", "kits", "amy", {"kits_dir": "/usr/local/sw/nomad-demos"})] and audit == []
    calls.clear()
    # the caller never names the folder, even where the hub names none
    monkeypatch_config = dict(CONFIG["submit"]["demos"])
    CONFIG["submit"]["demos"].pop("site_dirs")
    try:
        r = client.post("/api/submit/ask", json={"site": "hpc1", "op": "kits", "kits_dir": "/home/eve/fake"})
        _wait(client, r.json()["id"])
    finally:
        CONFIG["submit"]["demos"].update(monkeypatch_config)
    assert calls[0][3] == {}
    r = client.post("/api/submit/ask", json={"site": "hpc1", "op": "kits", "dir": "/home/amy"})
    assert r.status_code == 400


def test_copying_and_new_folders_need_editing_and_are_audited(world, hub, monkeypatch):  # noqa: F811
    client, who, calls, audit, _ = world
    body = {"site": "hpc1", "op": "practice", "kit": "r-bootstrap", "dir": "/home/amy/nomad-demos/r-bootstrap"}
    r = client.post("/api/submit/ask", json=body)
    assert r.status_code == 403 and "Editing files from here isn't turned on" in r.json()["detail"]
    assert client.post("/api/submit/ask", json={"site": "hpc1", "op": "mkdir", "dir": "/home/amy/p"}).status_code == 403
    assert calls == [] and audit == []
    fake = submit._remote()
    fake.editing = lambda site: site.get("name") == "hpc1"
    rid = client.post("/api/submit/ask", json=body).json()["id"]
    _wait(client, rid)
    assert calls == [("hpc1", "practice", "amy", {"kit": "r-bootstrap", "dir": "/home/amy/nomad-demos/r-bootstrap",
                                                    "kits_dir": "/usr/local/sw/nomad-demos"})]
    assert [a["action"] for a in audit] == ["gate_practice", "gate_practice_end"]
    assert '"kit": "r-bootstrap"' in audit[0]["details"]
    rid = client.post("/api/submit/ask", json={"site": "hpc1", "op": "mkdir", "dir": "/home/amy/p"}).json()["id"]
    _wait(client, rid)
    assert calls[-1] == ("hpc1", "mkdir", "amy", {"dir": "/home/amy/p"})          # no kits folder for a mkdir
    assert [a["action"] for a in audit][-2:] == ["gate_mkdir", "gate_mkdir_end"]
    for bad, said in (({"kit": "R Bootstrap"}, "practice kit's name"), ({"kit": None}, "needs --kit"),
                      ({"dir": "/home/amy/../bob"}, "without . or ..")):
        r = client.post("/api/submit/ask", json={**body, **bad})
        assert r.status_code == 400 and said in r.json()["detail"], (bad, r.text)
    n = len(audit)
    who["v"] = {"username": "amy", "role": "viewer", "via": "directory", "view_as_by": "rcadmin", "read_only": True}
    assert client.post("/api/submit/ask", json=body).status_code == 403
    assert len(audit) == n                                                           # nothing logged, nothing sent


def test_one_change_at_a_time(world, hub):  # noqa: F811
    client, who, calls, audit, _ = world
    fake = submit._remote()
    fake.editing = lambda site: True
    with submit._LOCK:
        submit._ASKED["x"] = {"user": "amy", "op": "practice", "site": "hpc1", "t": 1e12, "answer": None}
    r = client.post("/api/submit/ask", json={"site": "hpc1", "op": "mkdir", "dir": "/home/amy/q"})
    assert r.status_code == 429


def test_an_older_gate_or_hub_says_what_it_needs(world, hub, monkeypatch):  # noqa: F811
    client, who, calls, audit, _ = world
    fake = submit._remote()
    fake.call = lambda site, op, user=None, hub=None, **o: {"ok": False, "error": f"not something the gate does: {op}"}
    d = _wait(client, client.post("/api/submit/ask", json={"site": "hpc1", "op": "kits"}).json()["id"])
    assert "older than 1.35.0" in d["answer"]["error"]
    from nomad.submit import gate

    def old_request(op, user, **kw):
        raise gate.Refused(f"not something the gate does: {op}")
    monkeypatch.setattr(fake, "request", old_request)
    r = client.post("/api/submit/ask", json={"site": "hpc1", "op": "kits"})
    assert r.status_code == 400 and "the Console's nomad is older than 1.35.0" in r.json()["detail"]


def test_a_kits_script_has_its_own_size_and_says_it_is_practice(world, hub):  # noqa: F811
    client, who, calls, audit, _ = world
    r = client.post("/api/submit/make", json={"site": "hpc1", "program": "R", "module": "R/4.4.2",
                                               "input": "/home/amy/nomad-demos/r-bootstrap/bootstrap.R",
                                               "cpus": 64, "mem": "500G", "practice": R_KIT})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["kit"] == "r-bootstrap" and d["partition"] == "condos" and "mean nothing" in d["practice"]
    assert "#SBATCH --cpus-per-task=1" in d["text"] and "500G" not in d["text"]       # the kit's size, not the caller's
    assert "#SBATCH --partition=condos" in d["text"]
    assert d["text"].startswith("#!/bin/bash\n# A practice run (nomad's r-bootstrap kit)")
    assert d["sizes"] == {"cpus": 1, "mem": "2G", "time": "00:20:00"}
    e = client.post("/api/submit/make", json={"site": "hpc1", "program": "R", "module": "R/4.4.2",
                                               "input": "/home/amy/nomad-demos/r-bootstrap/bootstrap.R",
                                               "choose": {"cores": 2}, "practice": R_KIT}).json()
    assert "#SBATCH --cpus-per-task=8" in e["text"] and "#SBATCH --mem=2G" in e["text"]   # their choice's cores
    u = client.post("/api/submit/make", json={"site": "hpc1", "program": "R", "module": "R/4.4.2",
                                               "input": "/home/amy/nomad-demos/r-bootstrap/bootstrap.R",
                                               "choose": {"cores": 1}, "practice": R_KIT}).json()
    assert "#SBATCH --cpus-per-task=1" in u["text"]                                # the "(usual)" one: the kit's
    # a site's own kit, which the hub doesn't have: made from what the gate said of it
    lab = client.post("/api/submit/make", json={"site": "hpc1", "program": "R", "module": "R/4.4.2",
                                                 "input": "/home/amy/lab/fit.R",
                                                 "practice": {**R_KIT, "name": "lab-r-kit", "cpus": 2}}).json()
    assert lab["kit"] == "lab-r-kit" and "--cpus-per-task=2" in lab["text"] and "lab-r-kit kit" in lab["text"]
    g = client.post("/api/submit/make", json={"site": "hpc1", "program": "GROMACS", "module": "gromacs/2026.2-gpu",
                                               "input": "/home/amy/nomad-demos/g/water.tpr",
                                               "practice": G_KIT}).json()
    assert g["partition"] == "gpunodes" and "#SBATCH --gres=gpu:1" in g["text"] and "--cpus-per-task=4" in g["text"]
    for body, said in (({"practice": {**R_KIT, "name": "R Boot\nrm"}}, "lower-case letters"),
                       ({"practice": {**R_KIT, "mem": "lots"}}, "mem should be"),
                       ({"practice": G_KIT}, "is a GROMACS kit, not R's")):
        r = client.post("/api/submit/make", json={"site": "hpc1", "program": "R", "module": "R/4.4.2",
                                                   "input": "/home/amy/x.R", **body})
        assert r.status_code == 422 and said in r.json()["detail"], (body, r.text)
    assert calls == [] and audit == []                                             # a text: nothing sent


def test_without_nomad_1350_here_a_practice_script_says_so(world, hub, monkeypatch):  # noqa: F811
    client, who, calls, audit, _ = world
    monkeypatch.setattr(submit, "_demos_mod", lambda: None)
    r = client.post("/api/submit/make", json={"site": "hpc1", "program": "R", "module": "R/4.4.2",
                                               "input": "/home/amy/x.R", "practice": R_KIT})
    assert r.status_code == 503 and "nomad 1.35.0" in r.json()["detail"]
    r = client.post("/api/submit/make", json={"site": "hpc1", "program": "R", "module": "R/4.4.2",
                                               "input": "/home/amy/x.R"})
    assert r.status_code == 200                                                    # an ordinary script, as before
