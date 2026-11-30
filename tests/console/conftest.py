"""Shared test setup for the backend's tests.

Submit a job is open to staff only by default since fix 122 ([console]
submit in nomad.toml). The tests written before it send jobs as students, on
a site that opened Submit to everyone; test_console_fix122.py tests the setting
itself.
"""
import pytest


@pytest.fixture(autouse=True)
def _submit_open_to_everyone(monkeypatch, request):
    if request.module.__name__.endswith("test_console_fix122"):
        return
    try:
        from nomad.console.app.api.routes import submit
    except Exception:                         # a test that never loads the app
        return
    monkeypatch.setattr(submit, "submit_open", lambda: "everyone")
