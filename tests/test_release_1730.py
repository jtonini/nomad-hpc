# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""nomad 1.73.0: the demo, rebuilt. `nomad demo` makes it and starts the
Console on it; it has nomad's own tables, so every page the Console has
answers on it, for each of the demo's people."""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

# GET routes that reach a cluster over ssh, or a running process: not for a demo's test.
REMOTE = ("/api/files/", "/api/submit/", "/api/admin/shell", "/api/actions/runs", "/api/gate",
          "/api/display", "/api/ml/worker")


def _port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _get(url, token=None, timeout=30):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _post(url, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    pytest.importorskip("fastapi")
    pytest.importorskip("uvicorn")
    from nomad.console.serve import web_built
    where = tmp_path_factory.mktemp("demo") / "d"
    from nomad.demo import make_console_demo
    make_console_demo(where, n_jobs=150, days=3, seed=11)
    port = _port()
    env = {k: v for k, v in os.environ.items() if not k.startswith("NOMAD_CONSOLE_")}
    proc = subprocess.Popen([sys.executable, "-m", "nomad.cli", "demo", "--dir", str(where), "--as-is",
                             "--port", str(port)], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True)
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            if _get(base + "/api/health", timeout=2)[0] == 200:
                break
        except OSError:
            pass
        if proc.poll() is not None:
            raise AssertionError(proc.stdout.read())
        time.sleep(0.5)
    yield {"base": base, "dir": where, "proc": proc, "pages": web_built()}
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


def test_the_demo_has_nomads_own_tables(demo):
    db = sqlite3.connect(demo["dir"] / "nomad_demo.db")
    cols = {r[1] for r in db.execute("PRAGMA table_info(alerts)")}
    assert {"category", "rule_id", "acknowledged", "dedup_key"} <= cols       # the Console asks for these
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"alert_history", "licenses", "storage_state", "workstation_state", "demo_info"} <= tables


def test_nomads_ddl_is_read_from_its_own_modules():
    from nomad.demo import nomads_ddl
    names = {n for n, _ in nomads_ddl()}
    assert {"storage_state", "workstation_state", "network_perf", "cloud_metrics"} <= names
    assert all("{" not in ddl for _n, ddl in nomads_ddl())


def test_nomad_demo_starts_the_console_and_its_people_sign_in(demo):
    base = demo["base"]
    assert _get(base + "/api/health")[0] == 200
    for who in ("adam", "grace", "bob"):
        got = _post(base + "/api/auth/demo", {"username": who})
        assert got["user"]["username"] == who


def test_every_page_answers_for_each_of_the_demos_people(demo):
    from nomad.console.app.main import app
    # openapi(): full paths on every FastAPI version (newer ones nest app.routes)
    paths = sorted(p for p, ops in app.openapi().get("paths", {}).items()
                   if "get" in ops and p.startswith("/api/") and "{" not in p and not p.startswith(REMOTE))
    assert len(paths) > 80
    broken = []
    for who in ("adam", "grace", "bob", "henry"):
        token = _post(demo["base"] + "/api/auth/demo", {"username": who})["token"]
        for path in paths:
            status, body = _get(demo["base"] + path, token)
            if status >= 500:
                broken.append(f"{who} {path} {status} {body[:120]!r}")
    assert not broken, "\n".join(broken)


def _json(base, path, token):
    status, body = _get(base + path, token)
    assert status == 200, (path, status, body[:200])
    return json.loads(body)


def _token(base, who):
    return _post(base + "/api/auth/demo", {"username": who})["token"]


def test_what_happened_in_the_demo_shows_on_its_pages(demo):
    base = demo["base"]
    adam, grace, bob, henry = (_token(base, w) for w in ("adam", "grace", "bob", "henry"))
    lic = _json(base, "/api/licenses", adam)
    assert {r["name"] for r in lic["licenses"]} >= {"Posit Workbench", "MATLAB", "Console certificate"}
    assert lic["counts"] and not lic["problems"] and lic["tries"]          # a support address: someone to remind
    assert len(_json(base, "/api/watch/", adam)["findings"]) >= 4
    assert _json(base, "/api/maintenance", bob)["windows"]
    assert len(_json(base, "/api/help/all", adam)["requests"]) == 3
    assert [r["subject"] for r in _json(base, "/api/help/mine", grace)["requests"]] == ["Space on the lab's NAS"]
    assert _json(base, "/api/issue/config", bob)["support_configured"]
    assert len(_json(base, "/api/activity/", adam)["entries"]) >= 10
    assert _json(base, "/api/infrastructure/databases", adam)["databases"]
    # Help > Policies: both documents, and each one's file
    pols = _json(base, "/api/policies", bob)["policies"]
    assert len(pols) == 2
    for p in pols:
        assert _get(base + f"/api/policies/{p['id']}", bob)[0] == 200
    # The Grace Lab: its workstations, this term's check half answered
    assert len(_json(base, "/api/diagnostics/workstation", grace)["workstations"]) == 2
    check = _json(base, "/api/v1/lab/check", grace)["labs"][0]
    assert sum(1 for q in check["questions"] if q["answer"]) == 4          # alice and eve here; kim and omar left (1.77.0)
    # Everyone's own: the instructor's jobs, a month of storage, groups weighed against each other
    assert _json(base, "/api/home", henry)["finished"]
    assert _json(base, "/api/storage/me", bob)["me"]["paths"]
    assert _json(base, "/api/dynamics/externality", adam)["available"]


def test_the_demos_records_start_afresh_when_it_is_made_again(tmp_path):
    from nomad.demo import make_console_demo
    where = tmp_path / "again"
    for _ in range(2):
        made = make_console_demo(where, n_jobs=40, days=2, seed=3)
    assert made["world"]["help_requests"] == 3
    rec = sqlite3.connect(where / ".local" / "share" / "nomad" / "lab_check.db")
    assert rec.execute("SELECT COUNT(*) FROM help_requests").fetchone()[0] == 3
    maint = json.loads((where / ".local" / "share" / "nomad" / "maintenance.json").read_text())
    assert len(maint["windows"]) == 1
    assert (where / "policies" / "usage-policy.md").is_file()


def test_its_records_are_written_only_in_the_demos_own_environment(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("NOMAD_")}
    r = subprocess.run([sys.executable, "-m", "nomad.demo_world", str(tmp_path)], env=env,
                       capture_output=True, text=True, timeout=120)
    assert r.returncode != 0 and "demo's environment" in r.stderr
    assert list(tmp_path.iterdir()) == []


def test_its_sign_in_page_offers_the_setups_walk_through(demo):
    # 1.74.0: nomad.setup.tryout, in the demo's Console only, with the key its sign-in page gives
    base = demo["base"]
    with urllib.request.urlopen(base + "/api/auth/status", timeout=30) as r:
        status = json.load(r)
    link = status["demo_setup"]
    assert link.startswith("/setup#")
    assert _get(base + "/api/setup/hello")[0] == 403
    req = urllib.request.Request(base + "/api/setup/hello", headers={"X-Nomad-Setup": link.split("#", 1)[1]})
    with urllib.request.urlopen(req, timeout=30) as r:
        hello = json.load(r)
    assert hello["demo"] and hello["user"] == "grace"
