"""Fix 140: My jobs now says where a job runs; My files groups its machines.

    python -m pytest -q tests/console/test_console_fix140.py

- My jobs now: each job's partition and nodes; what the cluster's gate says
  now (nomad 1.58.1: partition, cores, GPUs) as well as nomad's reading.
- My files: the machines grouped by lab; staff are told they see every
  lab's, and which of the hub's clusters aren't offered, and why.
"""
from types import SimpleNamespace

import pytest
from nomad.console.app.api.routes import files as files_routes
from nomad.console.app.api.routes import home
from nomad.console.app.services.access import require_user
from fastapi import FastAPI
from fastapi.testclient import TestClient

SITES = [{"name": "c1", "host": "c1.example.edu", "submit": "gate", "edit": True},
         {"name": "c2", "host": "c2.example.edu", "submit": "gate"},
         {"name": "c3", "host": "c3.example.edu"}]


@pytest.fixture
def world(monkeypatch, tmp_path):
    from nomad.console.app.api.routes import submit
    from nomad.submit import remote as real
    fake = SimpleNamespace(hub_sites=lambda: (SITES, {}), mode=real.mode, editing=real.editing,
                           site_named=real.site_named, call=lambda *a, **k: {"ok": True})
    monkeypatch.setattr(files_routes, "_remote", lambda: fake)
    config = {"console": {"files": {"open": "everyone", "machines": [
        {"name": "ws-b", "host": "ws-b"}, {"name": "ws-a", "host": "ws-a"},
        {"name": "ws-p", "host": "ws-p", "groups": ["pat$"]}]}}}
    monkeypatch.setattr(files_routes, "_config", lambda: config)
    member = {"groups": {"kim$"}}
    monkeypatch.setattr(files_routes, "_groups_and_labs",
                        lambda F, s, user: (member["groups"], {"ws-a": "kim$", "ws-b": "kim$"}))
    monkeypatch.setattr(submit, "submit_open", lambda: "everyone")
    who = {"username": "amy", "role": "viewer", "via": "directory"}
    app = FastAPI()
    app.include_router(files_routes.router, prefix="/api/files")
    app.dependency_overrides[require_user] = lambda: who
    yield SimpleNamespace(client=TestClient(app), who=who, member=member)


def test_machines_with_their_lab_and_staff_told(world):
    got = world.client.get("/api/files/config").json()
    assert got["staff"] is False and got["not_offered"] == []
    assert [(c["name"], c.get("lab")) for c in got["clusters"]] == [("c1", None), ("ws-b", "kim$"), ("ws-a", "kim$")]
    world.who.update(role="admin")
    got = world.client.get("/api/files/config").json()
    assert got["staff"] is True
    assert {c["name"]: c.get("lab") for c in got["clusters"] if c.get("machine")} == {
        "ws-b": "kim$", "ws-a": "kim$", "ws-p": "pat$"}
    why = {x["name"]: x["why"] for x in got["not_offered"]}
    assert why["c3"] == "no gate there" and "moving files" in why["c2"] and "c1" not in why


def test_the_gates_answer_says_partition_cores_gpus(monkeypatch):
    home._LIVE.clear()
    jobs = [{"job": "93034_6", "name": "dd_sdm", "state": "RUNNING", "time": "3:00", "limit": "12:00:00",
             "nodes": "1", "where": "cn55", "workdir": "/scratch/kim/x", "partition": "condos", "cpus": "8",
             "gres": "gres/gpu:1"},
            {"job": "77", "name": "old", "state": "RUNNING", "time": "1:00", "limit": "1:00:00", "nodes": "1",
             "where": "cn02", "workdir": "/w"}]
    fake = SimpleNamespace(call=lambda site, op, user, hub=None, timeout=None: {"ok": True, "jobs": jobs})
    got = home._live_site(fake, {"name": "hpc1"}, {}, "kim")
    assert got["jobs"][0]["partition"] == "condos" and got["jobs"][0]["cpus"] == "8"
    assert got["jobs"][0]["gres"] == "gres/gpu:1" and "workdir" not in got["jobs"][0]
    assert got["jobs"][1]["partition"] == "" and got["jobs"][1]["where"] == "cn02"     # an older gate
    home._LIVE.clear()
