"""Fix 129: research computing's policies, Help > Policies (nomad 1.48.3).

    python -m pytest -q tests/console/test_console_fix129.py

GET /api/policies lists [[console.policies]] for everyone signed in (staff
also see where each file is and why one doesn't show); GET /api/policies/{id}
serves a listed file by its id only, HTML sandboxed, never a path from the
request.
"""
import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from nomad.console.app.api.routes import policies
from nomad.console.app.services.access import require_user

pytest.importorskip("nomad.config.policies")


@pytest.fixture
def world(tmp_path, monkeypatch):
    d = tmp_path / "policies"
    d.mkdir()
    (d / "usage.pdf").write_bytes(b"%PDF-1.4 the usage policy\n")
    (d / "storage.html").write_text("<h1>Storage</h1><script>alert(1)</script>")
    (d / "notes.md").write_text("# Notes\n\nKeep what you need.\n")
    cfg = {"console": {"policies": [
        {"title": "Usage policy", "file": str(d / "usage.pdf"), "about": "Who may use the clusters",
         "updated": "2026-09-01"},
        {"title": "Storage", "file": str(d / "storage.html")},
        {"title": "Notes", "file": str(d / "notes.md")},
        {"title": "Gone", "file": str(d / "gone.pdf")},
        {"title": "Elsewhere", "url": "https://example.edu/policy"},
        {"title": "", "url": "https://example.edu/x"},
    ]}}
    import nomad.config
    monkeypatch.setattr(nomad.config, "load_config", lambda *a, **k: cfg)
    who = {"v": {"username": "kim", "role": "viewer"}}
    app = FastAPI()
    app.include_router(policies.router, prefix="/api/policies", dependencies=[Depends(require_user)])
    app.dependency_overrides[require_user] = lambda: who["v"]
    return TestClient(app), who, d


def test_everyone_reads_the_list_staff_see_where(world):
    client, who, d = world
    got = client.get("/api/policies").json()
    assert got["available"] and not got["staff"] and "problems" not in got
    assert [p["id"] for p in got["policies"]] == ["usage-policy", "storage", "notes", "elsewhere"]
    assert all(not ({"file", "problem"} & set(p)) for p in got["policies"])
    assert got["policies"][0] == {"id": "usage-policy", "title": "Usage policy", "about": "Who may use the clusters",
                                  "kind": "pdf", "url": None, "updated": "2026-09-01"}
    who["v"] = {"username": "op", "role": "operator"}
    got = client.get("/api/policies").json()
    assert got["staff"] and [p["id"] for p in got["policies"]][3] == "gone"
    gone = got["policies"][3]
    assert gone["problem"] == "no such file" and gone["file"].endswith("gone.pdf")
    assert any("no title" in x for x in got["problems"])


def test_a_document_by_its_id(world):
    client, who, d = world
    r = client.get("/api/policies/usage-policy")
    assert r.status_code == 200 and r.content.startswith(b"%PDF") and r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'inline; filename="usage-policy.pdf"'
    assert "content-security-policy" not in r.headers          # a browser shows no PDF in a sandbox
    r = client.get("/api/policies/usage-policy?download=true")
    assert r.headers["content-disposition"] == 'attachment; filename="usage-policy.pdf"'
    r = client.get("/api/policies/storage")
    assert r.headers["content-type"].startswith("text/html") and "sandbox" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"
    r = client.get("/api/policies/notes")
    assert r.headers["content-type"].startswith("text/plain") and "Keep what you need" in r.text


def test_nothing_else(world):
    client, who, d = world
    for pid in ("elsewhere", "nope", "..%2F..%2Fetc%2Fhostname", "USAGE-POLICY", "a" * 65):
        assert client.get(f"/api/policies/{pid}").status_code == 404, pid
    r = client.get("/api/policies/gone")
    assert r.status_code == 404                                 # not listed for a viewer either
    who["v"] = {"username": "op", "role": "operator"}
    r = client.get("/api/policies/gone")
    assert r.status_code == 409 and "no such file" in r.json()["detail"]


def test_an_older_nomad(world, monkeypatch):
    client, who, d = world
    monkeypatch.setattr(policies, "available", lambda: False)
    got = client.get("/api/policies").json()
    assert not got["available"] and "1.48.3" in got["why"] and got["policies"] == []
    assert client.get("/api/policies/usage-policy").status_code == 409
