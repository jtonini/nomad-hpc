"""Fix 153: staff's side of a help request by its own name, "staff" (nomad 1.68.0).

    python -m pytest -q tests/console/test_console_fix153.py

The Console answers as "staff" and calls nomad's tell_staff; with a nomad
older than 1.68.0 the help pages say what to upgrade, rather than failing.
"""
import pytest
from fastapi import HTTPException
from nomad import account_requests as A
from nomad import help_requests as H

from nomad.console.app.api.routes import help as route


def test_staff_by_its_own_name():
    assert route._H() is H and "staff" in H.SIDES and hasattr(A, "tell_staff")


def test_an_older_nomad_is_named(monkeypatch):
    monkeypatch.delattr(H, "tell_staff")
    with pytest.raises(HTTPException) as e:
        route._H()
    assert e.value.status_code == 503 and "nomad 1.68.0" in e.value.detail
