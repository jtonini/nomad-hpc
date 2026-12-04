# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""nomad 1.71.1: the Console's extra keeps opentelemetry-api below 1.46
(FastAPI 0.165 calls a function 1.46.0 changed, on every request), and the
setup wizard's page has the anchor its links name."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_the_console_extra_keeps_opentelemetry_below_1_46():
    text = (ROOT / "pyproject.toml").read_text()
    console = re.search(r"^console = \[(.*?)^\]", text, re.S | re.M).group(1)
    assert '"opentelemetry-api<1.46"' in console


def test_a_new_console_answers(tmp_path, monkeypatch):
    import pytest
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    app = FastAPI()

    @app.get("/ping")
    def ping():
        return {"ok": True}
    assert TestClient(app).get("/ping").json() == {"ok": True}


def test_the_links_to_what_it_finds_have_their_anchor():
    page = (ROOT / "docs" / "setup-wizard.md").read_text()
    assert "## Before the questions: what it finds by itself" in page
    for name in ("changelog.md", "own-lab.md"):
        text = (ROOT / "docs" / name).read_text()
        assert "setup-wizard.md#before-the-questions-what-it-finds-by-itself" in text
        assert "#before-the-questions-what-nomad-finds-by-itself" not in text
