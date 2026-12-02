"""Shared test setup for the backend's tests.

Submit a job is open to staff only by default since fix 122 ([console]
submit in nomad.toml). The tests written before it send jobs as students, on
a site that opened Submit to everyone; test_console_fix122.py tests the setting
itself.

The Console's activity log (its audit log too) is a file under the home
folder (~/.nomad-console/activity.db): each test has its own, empty, in its
tmp_path (1.68.3), never the real one of whoever runs the tests. Without it,
on a machine where the Console never ran, every action that must be logged
first was refused ("The audit log can't be written just now").
"""
import sqlite3

import pytest


@pytest.fixture(autouse=True)
def _own_activity_log(monkeypatch, tmp_path):
    try:
        from nomad.console.app.models import activity
    except Exception:                         # a test that never loads the app
        return
    path = tmp_path / ".nomad-console" / "activity.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    c.executescript(activity.SCHEMA)
    c.close()
    monkeypatch.setattr(activity, "DB_PATH", path)
    try:
        from nomad.console.app.models import advice
    except Exception:
        return
    monkeypatch.setattr(advice, "DB_PATH", path)


@pytest.fixture(autouse=True)
def _submit_open_to_everyone(monkeypatch, request):
    if request.module.__name__.endswith("test_console_fix122"):
        return
    try:
        from nomad.console.app.api.routes import submit
    except Exception:                         # a test that never loads the app
        return
    monkeypatch.setattr(submit, "submit_open", lambda: "everyone")
