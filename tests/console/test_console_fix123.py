"""Fix 123: other people's running jobs on a node, as squeue shows them.

    python -m pytest -q tests/console/test_console_fix123.py

A node's panel names other people's running jobs as Slurm's squeue shows
anyone signed in (the job, its person and name), but never what they use;
other people's ended jobs stay unnamed. A cluster listed in [console]
private_queues (Slurm's PrivateData=jobs) keeps them unnamed. Built on fix
120's (test_console_fix120.world).
"""
import json

import pytest

import test_console_fix120 as T
from nomad.console.app.api.routes import nodes

world = T.world


@pytest.fixture
def toml(monkeypatch):
    cfg = {}
    import nomad.config
    monkeypatch.setattr(nomad.config, "load_config", lambda *a, **k: cfg)
    return cfg


def test_others_running_named_as_squeue_shows(world, toml):
    client, who, _ = world
    who["v"] = {"username": "ann", "role": "viewer"}
    d = client.get("/api/nodes/detail?node_name=cn01").json()["diag"]
    kims = [j for j in d["running_jobs"] if j.get("other")]
    assert kims and kims[0]["job_id"] == "89639" and kims[0]["user_name"] == "kim"
    assert "live" not in kims[0] and "exit_code" not in kims[0]
    assert '"kim"' not in json.dumps(d["recent_jobs"])


def test_a_private_queue_keeps_them_unnamed(world, toml):
    client, who, _ = world
    toml["console"] = {"private_queues": ["hpc1", 7, ""]}
    assert nodes.private_queues() == {"hpc1"}
    who["v"] = {"username": "ann", "role": "viewer"}
    r = client.get("/api/nodes/detail?node_name=cn01")
    d = r.json()["diag"]
    kims = [j for j in d["running_jobs"] if j.get("other")]
    assert kims and set(kims[0]) <= set(nodes.RUNNING_SEEN) | {"other"}
    assert '"kim"' not in r.text and "89639" not in r.text


def test_staff_unchanged_and_settings_that_arent_lists(world, toml):
    client, who, _ = world
    for bad in ("hpc1", None, {"hpc1": True}):
        toml["console"] = {"private_queues": bad}
        assert nodes.private_queues() == set()
    toml["console"] = {"private_queues": ["hpc1"]}
    who["v"] = {"username": "olive", "role": "operator"}
    d = client.get("/api/nodes/detail?node_name=cn01").json()["diag"]
    assert {j["user_name"] for j in d["running_jobs"]} == {"kim", "ann"} and "scoped" not in d
