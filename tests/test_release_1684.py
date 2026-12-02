"""nomad 1.68.4: where staff start in the Console.

[console] staff_start: "overview" (the clusters, the default) or "home" (their
own work, as everyone else). It reaches the pages through /api/branding, which
answers before signing in; anything else is the default.
"""
import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from nomad.console.app.api.routes import branding  # noqa: E402


def _start(monkeypatch, config):
    monkeypatch.setattr(branding, "_nomad_config", lambda: config)
    app = FastAPI()
    app.include_router(branding.router, prefix="/api/branding")
    return TestClient(app).get("/api/branding").json()["staff_start"]


@pytest.mark.parametrize("config, want", [
    ({}, "overview"),
    ({"console": {}}, "overview"),
    ({"console": {"staff_start": "home"}}, "home"),
    ({"console": {"staff_start": "overview"}}, "overview"),
    ({"console": {"staff_start": "Home"}}, "overview"),        # only the two words, as written
    ({"console": {"staff_start": ["home"]}}, "overview"),
    ({"console": "home"}, "overview"),
])
def test_where_staff_start(monkeypatch, config, want):
    assert _start(monkeypatch, config) == want


def test_the_example_names_it():
    from pathlib import Path
    text = (Path(__file__).resolve().parent.parent / "nomad.toml.example").read_text()
    assert '# staff_start = "overview"' in text
