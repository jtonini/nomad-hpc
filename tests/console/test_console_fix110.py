"""Fix 110: training the model from Data readiness (nomad 1.45.0).

    python -m pytest -q tests/console/test_console_fix110.py

Operators see where training stands; administrators ask for it (audited
first). The worker (gpuws1) speaks only with its key: it takes a request,
downloads the jobs' request-time figures (no person, job name or ID,
partition or cluster name), and sends back the result. Here the worker's own
pass (nomad.learn.worker) runs against these routes, end to end.
"""
import gzip
import json
import sqlite3
from datetime import datetime, timedelta

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import ml
from nomad.console.app.services.access import require_user

learn = pytest.importorskip("nomad.learn.records")
KEY = "k" * 43


def _jobs(path, n=300):
    import random
    rnd = random.Random(1)
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE jobs (job_id TEXT, user_name TEXT, job_name TEXT, partition TEXT, req_cpus INTEGER, "
              "req_gpus INTEGER, req_mem_mb INTEGER, req_time_seconds INTEGER, runtime_seconds INTEGER, "
              "submit_time TEXT, end_time TEXT, state TEXT, source_site TEXT)")
    now = datetime.now()
    for i in range(n):
        sub = now - timedelta(days=200) + timedelta(hours=i * 15)
        cpus = rnd.choice([1, 4, 32])
        state = "FAILED" if (cpus == 32 and rnd.random() < 0.7) or rnd.random() < 0.05 else "COMPLETED"
        c.execute("INSERT INTO jobs VALUES (?, 'annsmith', 'thesis_run', 'somepart', ?, 0, 4096, 36000, ?, ?, ?, ?, "
                  "'hpc1')", (str(5000 + i), cpus, 3600 if cpus == 1 else 30000, sub.isoformat(),
                                (sub + timedelta(hours=2)).isoformat(), state))
    c.execute("INSERT INTO jobs VALUES ('7777', 'annsmith', 'now_run', 'somepart', 32, 0, 4096, 36000, NULL, ?, NULL, "
              "'RUNNING', 'hpc1')", (now.isoformat(),))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    from nomad import config as nomad_config
    from nomad.learn import records as R

    from nomad.console.app.services import condos, database
    key = tmp_path / "ml_worker_key"
    key.write_text(KEY + "\n")
    cfg = {"v": {"ml": {"train": {"enabled": True, "engine": "baseline", "trainer": "gpuws1", "key_file": str(key),
                                  "db": str(tmp_path / "ml.db")}}}}
    monkeypatch.setattr(nomad_config, "load_config", lambda *a, **k: cfg["v"])
    monkeypatch.setattr(condos, "config_path", lambda: str(tmp_path / "nomad.toml"))
    _jobs(tmp_path / "combined.db")
    monkeypatch.setattr(database, "get_combined_db_path", lambda: tmp_path / "combined.db")
    monkeypatch.setattr(R.os, "geteuid", lambda: 1000)
    audit = []

    async def log_action(user, action, target="", details="{}"):
        audit.append((user, action, target))
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    who = {"v": {"username": "adam", "role": "admin"}}
    app = FastAPI()
    app.include_router(ml.router, prefix="/api/ml", dependencies=[Depends(require_user)])
    app.include_router(ml.worker_router, prefix="/api/ml/worker")
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, audit, cfg, tmp_path


def worker_post(client, path, body=None, key=KEY, headers=None):
    return client.post(f"/api/ml/worker{path}", content=json.dumps(body or {"worker": "gpuws1"}),
                       headers={"X-ML-Worker-Key": key, "Content-Type": "application/json", **(headers or {})})


def test_status_for_operators_and_asking_for_administrators(world):
    client, who, audit, cfg, _ = world
    st = client.get("/api/ml/status").json()
    assert st["enabled"] is True and st["engine"] == "baseline" and st["key_ready"] is True and st["can_train"]
    from nomad.learn.settings import DEFAULT_TARGETS          # failure and waste; idle from 1.46.0
    assert st["current"] is None and st["plan"]["predicts"] == list(DEFAULT_TARGETS)
    r = client.post("/api/ml/train", json={"note": "first"})
    assert r.status_code == 200 and r.json()["state"] == "queued" and r.json()["asked_by"] == "adam"
    assert audit[-1] == ("adam", "ml_train", "gpuws1")
    r = client.post("/api/ml/train", json={})
    assert r.status_code == 409 and "queued already" in r.json()["detail"]
    assert client.post("/api/ml/cancel", json={"id": 1}).json()["state"] == "cancelled"
    assert client.post("/api/ml/cancel", json={"id": 1}).status_code == 409
    who["v"] = {"username": "olive", "role": "operator"}
    assert client.get("/api/ml/status").json()["can_train"] is False
    assert client.post("/api/ml/train", json={}).status_code == 403
    who["v"] = {"username": "adam", "role": "admin", "view_as_by": "adam"}
    assert client.post("/api/ml/train", json={}).status_code == 403
    who["v"] = {"username": "ann", "role": "viewer"}
    assert client.get("/api/ml/status").status_code == 403


def test_asking_is_refused_when_off_or_without_a_worker_key(world):
    client, who, audit, cfg, tmp = world
    cfg["v"]["ml"]["train"]["enabled"] = False
    r = client.post("/api/ml/train", json={})
    assert r.status_code == 409 and "off" in r.json()["detail"]
    cfg["v"]["ml"]["train"]["enabled"] = True
    (tmp / "ml_worker_key").write_text("short")
    r = client.post("/api/ml/train", json={})
    assert r.status_code == 409 and "nomad ml key" in r.json()["detail"] and not audit


def test_the_workers_routes_take_its_key_only(world):
    client, who, audit, cfg, _ = world
    for path in ("/hello", "/claim", "/1/data", "/1/progress", "/1/result", "/1/fail"):
        assert worker_post(client, path, key="").status_code == 401
        assert worker_post(client, path, key="x" * 43).status_code == 401
        assert client.post(f"/api/ml/worker{path}", json={}).status_code == 401      # a session is no key
    assert worker_post(client, "/hello", {"worker": "bad name!"}).status_code == 400
    got = worker_post(client, "/hello").json()
    assert got == {"enabled": True, "engine": "baseline", "queued": 0}
    assert worker_post(client, "/claim").json() == {"request": None}
    cfg["v"]["ml"]["train"]["enabled"] = False
    client.post("/api/ml/train", json={})
    assert worker_post(client, "/claim").json() == {"request": None}


def test_the_data_has_no_person_and_comes_gzipped(world):
    client, who, audit, cfg, _ = world
    client.post("/api/ml/train", json={})
    rid = worker_post(client, "/claim").json()["request"]["id"]
    assert audit[-1] == ("ml-worker:gpuws1", "ml_claim", f"request {rid}")
    r = worker_post(client, f"/{rid}/data", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    data = r.json()                                       # the test client undoes the gzip
    text = json.dumps(data)
    for word in ("annsmith", "thesis_run", "somepart", "hpc1", "5001", "7777", "now_run"):
        assert word not in text, word
    assert data["counts"]["now"] == 1 and len(data["rows"]) == 301
    raw = client.post(f"/api/ml/worker/{rid}/data", content=json.dumps({"worker": "gpuws1"}),
                      headers={"X-ML-Worker-Key": KEY, "Accept-Encoding": "gzip"}, )
    assert raw.headers.get("content-encoding") == "gzip" and json.loads(gzip.decompress(raw.content) if
                                                                         raw.content[:2] == b"\x1f\x8b" else raw.content)
    assert worker_post(client, f"/{rid}/data", {"worker": "someone"}).status_code == 409   # not its request


def test_a_worker_pass_end_to_end(world):
    """nomad ml work's own pass, through these routes."""
    from nomad.learn import records as R
    from nomad.learn.settings import WorkerSettings
    from nomad.learn.worker import work_once
    client, who, audit, cfg, tmp = world

    class Via:
        def post(self, path, body=None, timeout=None):
            r = client.post(path, content=json.dumps(body or {}), headers={"X-ML-Worker-Key": KEY})
            assert r.status_code == 200, (path, r.text)
            return r.json()
    ws = WorkerSettings(console="https://x", name="gpuws1", device="cpu")
    assert work_once(ws, say=lambda t: None, client=Via()) == "no training request"
    client.post("/api/ml/train", json={"note": "end to end"})
    assert work_once(ws, say=lambda t: None, client=Via()) == "request 1: done"
    st = client.get("/api/ml/status").json()
    last = st["last"]
    assert st["current"] is None and last["state"] == "done" and last["worker"] == "gpuws1"
    f = last["summary"]["targets"]["failure"]
    assert f["auc"]["baseline"] > 0.6 and f["holdout"] > 0
    assert ("ml-worker:gpuws1", "ml_result", "request 1") in audit
    rec = R.open_records(tmp / "ml.db")
    assert R.scores(rec, 1, "failure", "now")[0]["job_id"] == "7777"     # on the hub: which job it was


def test_a_failed_pass_is_said(world):
    client, who, audit, cfg, _ = world
    client.post("/api/ml/train", json={})
    rid = worker_post(client, "/claim").json()["request"]["id"]
    assert worker_post(client, f"/{rid}/progress", {"worker": "gpuws1", "text": "training"}).json() == {"ok": True}
    assert worker_post(client, f"/{rid}/fail", {"worker": "gpuws1", "error": "no GPU"}).status_code == 200
    st = client.get("/api/ml/status").json()
    assert st["history"][0]["state"] == "failed" and st["history"][0]["error"] == "no GPU"
    assert worker_post(client, f"/{rid}/result", {"worker": "gpuws1", "summary": {}}).status_code == 409


def test_without_nomad_145(world, monkeypatch):
    from fastapi import HTTPException
    client, *_ = world

    def no():
        raise HTTPException(status_code=503, detail=ml.NEED)
    monkeypatch.setattr(ml, "_learn", no)
    r = client.get("/api/ml/status")
    assert r.status_code == 503 and "1.45.0" in r.json()["detail"]
