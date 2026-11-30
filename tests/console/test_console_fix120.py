"""Fix 120: a node's panel on the Nodes page, the same for everyone.

    python -m pytest -q tests/console/test_console_fix120.py

GET /api/nodes/detail: staff get nomad's whole answer about the node, as
Diagnostics does; anyone else gets the node, their own (and their lab's)
jobs running and ended there, and other people's as other people's: running
ones as Slurm's squeue shows anyone (fix 123: their job, person and name too,
never what they use), ended ones unnamed; counts, and no diagnosis or drain
reason.
"""
import json

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

import test_console_fix111 as T
from nomad.console.app.api.routes import diagnostics, nodes
from nomad.console.app.services import access, database
from nomad.console.app.services.access import require_operator, require_user


@pytest.fixture
def world(tmp_path, monkeypatch):
    db = tmp_path / "c.db"
    T._db(db)
    monkeypatch.setattr(database, "_active_db_path", db)
    monkeypatch.setattr(diagnostics, "get_db_path", lambda: db)
    lab = {"people": []}

    async def scope(caller):
        return None if caller.get("role") in ("admin", "operator") else {"people": lab["people"], "labs": []}
    monkeypatch.setattr(access, "lab_scope", scope)
    monkeypatch.setattr(access.settings, "GROUPS_PATTERN", None, raising=False)
    who = {"v": {"username": "olive", "role": "operator"}}
    app = FastAPI()
    app.include_router(nodes.router, prefix="/api/nodes", dependencies=[Depends(require_user)])
    app.dependency_overrides[require_user] = lambda: who["v"]
    app.dependency_overrides[require_operator] = lambda: who["v"]
    return TestClient(app), who, lab


def _panel(client, node="cn01"):
    r = client.get(f"/api/nodes/detail?node_name={node}")
    assert r.status_code == 200, r.text
    return r.json(), r.text


def test_staff_get_the_whole_answer(world):
    client, _, _ = world
    d, text = _panel(client)
    d = d["diag"]
    assert {j["user_name"] for j in d["running_jobs"]} == {"kim", "ann"}
    assert "potential_causes" in d and "scoped" not in d
    assert "89639" in text and '"opa"' in text


def test_a_viewer_sees_their_own_jobs_and_others_as_others(world):
    client, who, _ = world
    who["v"] = {"username": "kim", "role": "viewer"}
    d, text = _panel(client)
    d = d["diag"]
    assert d["scoped"] is True and d["running_people"] == 2
    own = [j for j in d["running_jobs"] if not j.get("other")]
    other = [j for j in d["running_jobs"] if j.get("other")]
    assert [j["job_id"] for j in own] == ["89639"] and own[0]["live"]["busy_now"] == 51.6
    assert len(other) == 1
    # ann's running job as squeue shows it (fix 123), not what it uses
    assert set(other[0]) <= set(nodes.SQUEUE_SEEN) | {"other"} and "live" not in other[0]
    assert other[0]["user_name"] == "ann" and other[0]["req_cpus"] == 4 and other[0]["nodes"] == 2
    # kim's own ended jobs, by number; none of ann's named among the ended
    assert [j["job_id"] for j in d["recent_jobs"]] == ["89000", "89001", "89002"]
    assert d["failure_summary"] == {"total_jobs": 3, "failed_jobs": 3}
    for gone in ("potential_causes", "recommendations", "active_users", "state_history", "drain_reason"):
        assert gone not in d
    assert "reason" not in d["node"] and d["node"]["memory_total_mb"] == 384000


def test_another_viewer_sees_nothing_of_kims(world):
    client, who, _ = world
    who["v"] = {"username": "ann", "role": "viewer"}
    d, text = _panel(client)
    d = d["diag"]
    import json
    ended = json.dumps(d["recent_jobs"])
    for word in ('"kim"', "89000", "89001", "89002"):
        assert word not in ended
    # kim's running job as squeue shows it (fix 123), not what it uses
    kims = [j for j in d["running_jobs"] if j.get("other")]
    assert [j["user_name"] for j in kims] == ["kim"] and all("live" not in j for j in kims)
    assert [j.get("job_id") for j in d["running_jobs"] if not j.get("other")] == ["89640"]
    assert [j["state"] for j in d["recent_jobs"]] == ["FAILED"] * 3
    assert all(set(j) == {"state", "end_time", "runtime_seconds", "other"} for j in d["recent_jobs"])


def test_a_pi_sees_their_labs_jobs_by_name(world):
    client, who, lab = world
    who["v"] = {"username": "olive", "role": "viewer"}
    lab["people"] = ["kim"]
    d, text = _panel(client)
    named = {j["user_name"] for j in d["diag"]["running_jobs"] if not j.get("other")}
    assert named == {"kim"}
    assert all("live" not in j for j in d["diag"]["running_jobs"] if j.get("other"))


def test_a_node_that_isnt_there(world):
    client, who, _ = world
    who["v"] = {"username": "kim", "role": "viewer"}
    d, _ = _panel(client, "nowhere01")
    assert d["diag"] is None and "not found" in d["error"]


def test_others_states_lose_who_did_it():
    d = {"running_jobs": [], "recent_jobs": [{"job_id": "1", "user_name": "pat", "state": "CANCELLED by 238474",
                                              "end_time": "t", "runtime_seconds": 5, "exit_code": 0}]}
    out = nodes.for_viewer(d, {"kim"})
    assert out["recent_jobs"] == [{"state": "CANCELLED", "end_time": "t", "runtime_seconds": 5, "other": True}]
    assert "238474" not in json.dumps(out)
