"""Fix 148: jobs on lab machines, from Submit a job (nomad 1.67.0).

    python -m pytest -q tests/console/test_console_fix148.py

The lab machines of [[console.files.machines]] are offered on the Submit page
where [console.machine_runs] open lets the caller in ("staff", or "labs":
each lab's members on their own lab's machines); a machine is asked only
what it does (version, ls, show, machine, start, runs, run, stop), never a
Slurm request, and a cluster never a machine's; the hub's share goes with a
start, never the caller's; a time past most_hours is refused; starting and
stopping are in the audit log first; the Console keeps which machine each
job is on, and Home asks only those machines.
"""
import time
import types
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import files as files_routes, submit
from nomad.console.app.services.access import require_user

H = "c" * 64
USERS = {"amy": {"source": "directory"}, "sam": {"source": "directory"}}
SITES = [{"name": "hpc1", "host": "hpc1.example.edu", "ssh_user": "hpcadmin", "submit": "gate"}]
# The fake gate's times: an hour ago, not a fixed day (1.75.1). The day it had,
# 24 November 2026, fell out of Home's two weeks on 8 December.
STARTED = (datetime.now() - timedelta(hours=1)).isoformat(timespec="seconds")
ENDED = (datetime.now() - timedelta(minutes=55)).isoformat(timespec="seconds")


@pytest.fixture
def world(monkeypatch, tmp_path):
    from nomad.submit import machine_runs as R, remote as real
    calls, audit = [], []
    jobs = {}

    def call(site, op, user=None, hub=None, **opts):
        calls.append((site["name"], op, user, opts))
        if op == "version":
            return {"ok": True, "home": f"/home/{user}", "runs": True, "edit": True}
        if op == "machine":
            return {"ok": True, "machine": site["name"], "cpus": 16, "share": opts.get("share"), "free_cpus": 8}
        if op == "start":
            jobs[(site["name"], user)] = {"run": "r0123456789", "state": "running", "started": STARTED,
                                          "script": opts.get("script"), "cpus": opts.get("cpus"), "mem": 1}
            return {"ok": True, "run": "r0123456789", "cores": [15], "started": STARTED,
                    "output": "/home/amy/nomad-run-r0123456789.out"}
        if op == "runs":
            r = jobs.get((site["name"], user))
            return {"ok": True, "runs": [r] if r else []}
        if op == "stop":
            jobs[(site["name"], user)].update(state="ended", why="stopped", ended=ENDED)
            return {"ok": True, "run": opts["run"], "state": "ended", "why": "stopped", "ended": ENDED}
        return {"ok": True, "jobs": []}
    fake = types.SimpleNamespace(hub_sites=lambda: (SITES, {}), site_named=real.site_named, mode=real.mode,
                                 editing=real.editing, request=real.request, call=call)
    monkeypatch.setattr(submit, "_remote", lambda: fake)
    cfg = {"console": {"files": {"machines": [{"name": "labws01", "host": "labws01.example.edu"},
                                              {"name": "labws02", "host": "labws02.example.edu"}]},
                       "machine_runs": {"open": "staff", "share": 40, "most_hours": 24}}}
    import nomad.config
    monkeypatch.setattr(nomad.config, "load_config", lambda *a, **k: cfg)
    monkeypatch.setattr(files_routes, "_config", lambda: cfg)
    lab = {"groups": {"ames$"}}
    monkeypatch.setattr(files_routes, "_groups_and_labs",
                        lambda F, s, user: (lab["groups"], {"labws01": "ames$", "labws02": "chen$"}))
    store = R.Store(str(tmp_path / "machine_runs.db"))
    monkeypatch.setattr(submit, "_runs_store", lambda: store)
    submit._RUNS_CACHE.clear()

    async def log_action(**kw):
        audit.append(kw)
    monkeypatch.setattr(submit, "log_action", log_action)
    from nomad.console.app.api.routes import auth
    monkeypatch.setattr(auth, "_load_users", lambda: USERS)
    submit._ASKED.clear()
    who = {"v": {"username": "sam", "role": "operator", "via": "directory"}}
    app = FastAPI()
    app.include_router(submit.router, prefix="/api/submit")
    app.dependency_overrides[require_user] = lambda: who["v"]
    return types.SimpleNamespace(client=TestClient(app), who=who, calls=calls, audit=audit, cfg=cfg, store=store,
                                 lab=lab)


def _ask(w, **body):
    r = w.client.post("/api/submit/ask", json=body)
    if r.status_code != 200:
        return r
    rid = r.json()["id"]
    for _ in range(200):
        d = w.client.get(f"/api/submit/ask/{rid}").json()
        if d.get("done"):
            return d["answer"]
        time.sleep(0.02)
    raise AssertionError("no answer")


def test_staff_are_offered_the_lab_machines(world):
    d = world.client.get("/api/submit/clusters").json()
    assert [c["name"] for c in d["clusters"]] == ["hpc1"]
    assert [(m["name"], m["mode"], m["lab"]) for m in d["machines"]] == [("labws01", "machine", "ames$"),
                                                                         ("labws02", "machine", "chen$")]
    assert d["machine_runs"] == {"share": 40, "most_hours": 24}
    world.cfg["console"]["machine_runs"]["open"] = "off"
    assert world.client.get("/api/submit/clusters").json()["machines"] == []


def test_a_start_carries_the_hubs_share_and_is_audited_and_kept(world):
    a = _ask(world, site="labws01", op="machine", share=90)
    assert a["ok"] and world.calls[-1][3]["share"] == 40                     # the hub's, not the caller's
    a = _ask(world, site="labws01", op="start", script="/home/sam/job.sh", sha256=H, cpus=2, mem="4G",
             time="2:00:00", share=90)
    assert a["ok"] and a["run"] == "r0123456789"
    assert world.calls[-1][1:] == ("start", "sam", {"script": "/home/sam/job.sh", "sha256": H, "cpus": 2, "mem": "4G",
                                                     "time": "2:00:00", "share": 40})
    assert [x["action"] for x in world.audit] == ["gate_start", "gate_start_end"]
    a = _ask(world, site="labws02", op="start", script="/home/sam/gpu.sh", sha256=H, cpus=1, mem="4G",
             time="1:00:00", gpus=1)
    assert a["ok"] and world.calls[-1][3]["gpus"] == 1                      # a GPU asked for goes with it
    assert world.audit[0]["target"] == "labws01"
    assert sorted((r["machine"], r["run"], r["cpus"]) for r in world.store.mine("sam")) == [
        ("labws01", "r0123456789", 2), ("labws02", "r0123456789", 1)]
    # Home: only the machine with a job of theirs is asked
    n = len(world.calls)
    d = world.client.get("/api/submit/machine-runs").json()
    assert [(r["machine"], r["run"], r["state"]) for r in d["runs"]] == [("labws01", "r0123456789", "running"),
                                                                         ("labws02", "r0123456789", "running")]
    assert sorted(c[:2] for c in world.calls[n:]) == [("labws01", "runs"), ("labws02", "runs")]
    a = _ask(world, site="labws01", op="stop", run="r0123456789")
    assert a["ok"] and world.audit[-2]["action"] == "gate_stop"
    assert {r["machine"]: r["ended"] for r in world.store.mine("sam")}["labws01"] == ENDED


def test_what_a_machine_and_a_cluster_are_not_asked(world):
    r = _ask(world, site="labws01", op="submit", script="/home/sam/job.sh", sha256=H)
    assert r.status_code == 400 and "no Slurm" in r.json()["detail"]
    r = _ask(world, site="hpc1", op="start", script="/home/sam/job.sh", sha256=H, cpus=1, mem="1G", time="5:00")
    assert r.status_code == 400 and "through Slurm" in r.json()["detail"]
    r = _ask(world, site="labws01", op="start", script="/home/sam/job.sh", sha256=H, cpus=1, mem="1G",
             time="1-01:00:00")
    assert r.status_code == 400 and "at most 24 hours" in r.json()["detail"]
    r = _ask(world, site="labws09", op="runs")
    assert r.status_code == 404
    assert not [c for c in world.calls if c[1] in ("start", "submit")]


def test_who_else_may(world):
    world.who["v"] = {"username": "amy", "role": "viewer", "via": "directory"}
    d = world.client.get("/api/submit/clusters").json()
    assert d["machines"] == [] and "open to staff" in d["machines_why"]
    r = _ask(world, site="labws01", op="runs")
    assert r.status_code == 403
    world.cfg["console"]["machine_runs"]["open"] = "labs"
    d = world.client.get("/api/submit/clusters").json()
    assert [m["name"] for m in d["machines"]] == ["labws01"]                 # her lab's, not another's
    assert _ask(world, site="labws01", op="runs")["ok"]
    assert _ask(world, site="labws02", op="runs").status_code == 404
    # a Console account, or viewing as someone: never
    world.who["v"] = {"username": "amy", "role": "viewer", "via": "password"}
    assert _ask(world, site="labws01", op="runs").status_code == 403
    world.who["v"] = {"username": "amy", "role": "viewer", "via": "directory", "view_as_by": "sam"}
    assert _ask(world, site="labws01", op="runs").status_code == 403
