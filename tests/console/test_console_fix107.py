"""Fix 107: under View as, a lab's "Request accounts" card shows as its PI sees it, read only.

    python -m pytest -q tests/console/test_console_fix107.py

GET /api/v1/lab/accounts says whether the person (the one viewed, under View
as) leads the lab (``leads``); asking stays refused under View as.
"""
from test_console_fix102 import world  # noqa: F401  (the fixture)


def test_the_card_under_view_as(world):  # noqa: F811
    client, who, audit, sent, _ = world
    lab = client.get("/api/v1/lab/accounts?group=pmorgan$").json()["labs"][0]
    assert lab["leads"] is True and lab["may_ask"] is True                   # the PI, signed in
    who["v"] = {"username": "pmorgan", "role": "viewer", "view_as_by": "adam"}
    lab = client.get("/api/v1/lab/accounts?group=pmorgan$").json()["labs"][0]
    assert lab["leads"] is True and lab["may_ask"] is False                  # viewed: shown, not asked
    r = client.post("/api/v1/lab/accounts/request", json={"group": "pmorgan$", "sites": ["hpc1"], "netids": ["bo"]})
    assert r.status_code == 403 and not audit and not sent
    who["v"] = {"username": "adam", "role": "admin"}
    lab = client.get("/api/v1/lab/accounts?group=pmorgan$").json()["labs"][0]
    assert lab["leads"] is False and lab["may_ask"] is False                 # staff: not their lab
