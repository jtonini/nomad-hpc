"""Fix 134: Ask for help (nomad 1.54.0's help requests).

    python -m pytest -q tests/console/test_console_fix134.py

A person asks the computing center (its name the site's: [support] team);
what goes with the request is read again on the server, for them only; the
request gets a number, emails go out, and the conversation is kept. Each
person sees their own; staff see all and answer; a View as is read only.
"""
from types import SimpleNamespace

import pytest
from nomad.console.app.api.routes import help as help_routes
from nomad.console.app.services.access import require_user
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

CONFIG = {"support": {"email": "help@example.edu", "user_email_domain": "example.edu", "team": "Helpdesk"},
          "mail": {"from": "nomad@example.edu"}}

JOB = {"job": {"job_id": "123", "site": "hpc1", "user_name": "amy", "state": "TIMEOUT", "partition": "basic",
               "submit_time": "2026-11-17T08:00:00", "start_time": "2026-11-17T09:00:00",
               "end_time": "2026-11-17T10:00:00", "req_cpus": 4, "req_mem_mb": 8192, "req_time_seconds": 3600,
               "runtime_seconds": 3600, "node_list": "cn12", "active": False, "mine": True},
       "nodes": [{"node": "cn12", "state": "mixed", "cpus_total": 52, "cpus_alloc": 40, "cpu_load": 38.5,
                  "memory_total_mb": 384000, "memory_alloc_mb": 200000}],
       "node_count": 1, "site": {"name": "hpc1", "as_of": "2026-11-17T10:05:00", "stale": False},
       "summary": {"peak_memory_gb": 3.2, "avg_cpu_percent": 91.0}}


@pytest.fixture
def world(monkeypatch, tmp_path):
    from nomad import help_requests as H
    from nomad import lab_check as L
    from nomad import mail
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    sent, audit = [], []
    monkeypatch.setattr(mail, "send", lambda msg, cfg: sent.append(msg))
    path = tmp_path / "lab_check.db"
    monkeypatch.setattr(help_routes, "_setup", lambda: (H, CONFIG, H.settings(CONFIG), path))

    async def job(caller, job_id, site, submit_time):
        if job_id != "123" or caller["username"] not in ("amy", "rcadmin"):
            raise HTTPException(status_code=404, detail="Job not found.")
        return JOB
    monkeypatch.setattr(help_routes, "_job", job)
    monkeypatch.setattr(help_routes, "_gate_output",
                        lambda caller, site, job_id: (("The end of /home/amy/run/slurm-123.out (2.0 KB):\n"
                                                       "slurmstepd: error: *** JOB 123 CANCELLED DUE TO TIME LIMIT ***"),
                                                      None))

    async def log_action(user, action, target="", details="{}"):
        audit.append((user, action, target))
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    who = {"username": "amy", "role": "viewer", "via": "directory"}
    app = FastAPI()
    app.include_router(help_routes.router, prefix="/api/help")
    app.dependency_overrides[require_user] = lambda: who
    return SimpleNamespace(client=TestClient(app), who=who, sent=sent, audit=audit)


def test_the_center_is_the_sites(world):
    got = world.client.get("/api/help/config").json()
    assert got["team"] == "Helpdesk" and got["emails"] and got["answers"] is False
    assert "job" in got["about"]


def test_what_goes_with_it_is_read_here_for_them(world):
    parts = world.client.get("/api/help/context?job_id=123&site=hpc1&page=/edu/explain").json()["parts"]
    assert [p["key"] for p in parts] == ["job", "nodes", "output", "page"]
    assert "Job 123 on hpc1, of amy: TIMEOUT" in parts[0]["text"] and "8.0 GB memory" in parts[0]["text"]
    assert "cn12: mixed, 40/52 cores given out" in parts[1]["text"]
    assert "TIME LIMIT" in parts[2]["text"]
    world.who["username"] = "pat"                                    # not a job pat may see
    assert world.client.get("/api/help/context?job_id=123&site=hpc1").status_code == 404
    assert world.client.get("/api/help/context?job_id=1;rm&site=hpc1").status_code == 422
    assert world.client.get("/api/help/context?page=https://evil.example").status_code == 422


def test_a_request_and_its_answer(world):
    c = world.client
    got = c.post("/api/help", json={"subject": "My job stopped", "message": "It stopped after an hour.",
                                    "about": "job", "job_id": "123", "site": "hpc1",
                                    "page": "/edu/explain", "include": ["job", "output", "page"]}).json()
    assert got["ref"] == "REQ-0001" and got["email_team"] == "sent" and got["email_you"] == "sent"
    to_team, to_amy = world.sent
    assert to_team["To"] == "help@example.edu" and to_team["Subject"] == "[REQ-0001] My job stopped"
    body = to_team.get_content()
    assert "TIME LIMIT" in body and "Job 123 on hpc1" in body and "cn12: mixed" not in body   # nodes not kept
    assert to_amy["To"] == "amy@example.edu" and "Helpdesk has your request" in to_amy.get_content()
    assert ("amy", "help_request", "My job stopped") in world.audit
    mine = c.get("/api/help/mine").json()["requests"]
    assert [r["ref"] for r in mine] == ["REQ-0001"] and mine[0]["said"] == "waiting for Helpdesk"
    n = got["number"]
    # Someone else's request is not there for them; staff see all
    world.who.update(username="pat")
    assert c.get(f"/api/help/{n}").status_code == 404
    assert c.post(f"/api/help/{n}/say", json={"text": "me too"}).status_code == 404
    assert c.get("/api/help/all").status_code == 403
    world.who.update(username="rcadmin", role="operator")
    assert [r["ref"] for r in c.get("/api/help/all?open=true").json()["requests"]] == ["REQ-0001"]
    one = c.get(f"/api/help/{n}").json()["request"]
    assert "TIME LIMIT" in one["context"]
    c.post(f"/api/help/{n}/say", json={"text": "Check its time limit.", "side": "note"})
    r = c.post(f"/api/help/{n}/say", json={"text": "Ask for two hours: --time=2:00:00.", "side": "staff"}).json()
    assert r["request"]["state"] == "answered" and r["email"] == "sent"
    assert world.sent[-1]["To"] == "amy@example.edu" and "Ask for two hours" in world.sent[-1].get_content()
    assert c.post(f"/api/help/{n}/say", json={"text": "x"}).status_code == 400         # staff: answer or note
    # The person sees the answer, not the note; their message opens it again; they may close it
    world.who.update(username="amy", role="viewer")
    seen = c.get(f"/api/help/{n}").json()["request"]
    assert [m["side"] for m in seen["messages"]] == ["person", "staff"]
    assert c.post(f"/api/help/{n}/say", json={"text": "Thanks!"}).json()["request"]["state"] == "open"
    assert c.post(f"/api/help/{n}/state", json={"state": "answered"}).status_code == 403
    assert c.post(f"/api/help/{n}/state", json={"state": "closed"}).json()["request"]["state"] == "closed"


def test_view_as_is_read_only(world):
    world.who["view_as_by"] = "rcadmin"
    r = world.client.post("/api/help", json={"subject": "x", "message": "x"})
    assert r.status_code == 403 and world.sent == []


def test_without_nomad_154(world, monkeypatch):
    def old():
        raise HTTPException(status_code=503, detail=help_routes.NEED)
    monkeypatch.setattr(help_routes, "_setup", old)
    got = world.client.get("/api/help/config").json()
    assert got["available"] is False and got["team"] == "Research Computing"
    assert world.client.post("/api/help", json={"subject": "x", "message": "x"}).status_code == 503


def test_a_persons_messages_are_limited(world, monkeypatch):
    c = world.client
    n = c.post("/api/help", json={"subject": "x", "message": "x"}).json()["number"]
    monkeypatch.setattr(help_routes, "SAY_PER_HOUR", 2)
    help_routes._said.clear()
    assert c.post(f"/api/help/{n}/say", json={"text": "one"}).status_code == 200
    assert c.post(f"/api/help/{n}/say", json={"text": "two"}).status_code == 200
    assert c.post(f"/api/help/{n}/say", json={"text": "three"}).status_code == 429

