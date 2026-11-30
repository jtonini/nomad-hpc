"""Fix 105: the corridor display tells GPU nodes apart, and their models.

    python -m pytest -q tests/console/test_console_fix105.py

Each cluster's nodes carry, beside their levels, their GPUs: [model, how
many] or null, in the same order; the model as a person would write it.
Hardware only: nothing about who runs what.
"""
import json

from nomad.console.app.api.routes import display
from test_console_fix99 import KEY, make_db, world  # noqa: F401  (the fixture)


def test_each_nodes_gpus_beside_its_level(world):  # noqa: F811
    make_db(world["db"], world["now"])
    d = world["get"]({"X-Display-Key": KEY}, token=False).json()
    sites = {s["name"]: s for s in d["now"]["sites"]}
    ar, sp = sites["hpc0"]["nodes"], sites["hpc1"]["nodes"]
    assert ar["gpus"] == [["A100", 4], ["A100", 4]] and len(ar["gpus"]) == len(ar["levels"])
    assert sp["gpus"] == [None] * 6
    assert "jsmith" not in json.dumps(d)


def test_gpu_models_as_written():
    m = display._gpu_model
    assert m("gpu:a100:4(S:0-1)") == "A100"
    assert m("gpu:tesla_a100:2") == "Tesla A100"
    assert m("gpu:rtx_a6000:4") == "RTX A6000"
    assert m("gpu:h100.80gb:4") == "H100 80GB"
    assert m("gpu:4") is None and m("") is None and m(None) is None


def test_the_sign_in_page_says_where_it_leads(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from nomad.console.app.api.routes import branding
    config = {"console": {"branding": {"institution": "Example University"}}}
    monkeypatch.setattr(branding, "_nomad_config", lambda: config)
    app = FastAPI()
    app.include_router(branding.router, prefix="/api/branding")
    get = lambda: TestClient(app).get("/api/branding").json()  # noqa: E731
    assert get()["about"] == branding.ABOUT                                   # the Console's own words
    config["console"]["branding"]["about"] = ["Your jobs on Hpc1", "  ", "x" * 300, 5, "a", "b", "c"]
    assert get()["about"] == ["Your jobs on Hpc1", "x" * 120, "a", "b"]       # four lines, each one line, at most 120
    config["console"]["branding"]["about"] = []
    assert get()["about"] == []                                               # none
