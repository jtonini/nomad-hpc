"""Fix 108: request numbers (REQ-0012), finding a request, and the report (nomad 1.44.0).

    python -m pytest -q tests/console/test_console_fix108.py

Each request a lab's PI makes has a number, ``ref``, from nomad; staff find
requests of any age by number, NetID, name, lab or PI (GET /all?q=), and see
a period's report (GET /report) or download it as one row per account (GET
/report.csv, in the audit log). With an older nomad: #12, no search, no report.
"""
import csv
import io
from datetime import date, timedelta

import pytest
from nomad import account_requests as _A

from nomad.console.app.api.routes import lab_accounts
from test_console_fix102 import world  # noqa: F401  (the fixture)

needs_144 = pytest.mark.skipif(not lab_accounts._numbered(_A), reason="nomad 1.44.0 or later")


def ask(client, netids, sites=("hpc1",), note=None):
    r = client.post("/api/v1/lab/accounts/request", json={"group": "pmorgan$", "sites": list(sites),
                                                          "netids": netids, "note": note})
    assert r.status_code == 200, r.text
    return r.json()["request"]


@needs_144
def test_each_request_has_its_number(world):  # noqa: F811
    client, who, audit, sent, cfg = world
    req = ask(client, ["ann"])
    assert req["ref"] == "REQ-0001" and sent[-1]["Subject"].startswith("[REQ-0001] Account request: pmorgan$")
    assert audit[-1] == ("pmorgan", "lab_accounts_requested", "pmorgan$")
    mine = client.get("/api/v1/lab/accounts?group=pmorgan$").json()["labs"][0]["requests"]
    assert mine[0]["ref"] == "REQ-0001"
    cfg["v"] = {**cfg["v"], "console": {**cfg["v"]["console"], "tickets": {"prefix": "URC", "digits": 3}}}
    assert ask(client, ["bo"])["ref"] == "URC-002"                       # the setting's; one sequence
    who["v"] = {"username": "olive", "role": "operator"}
    got = client.get("/api/v1/lab/accounts/all").json()
    assert [r["ref"] for r in got["requests"]] == ["URC-002", "URC-001"] and got["numbered"] is True
    assert got["example"] == "URC-012" and got["q"] is None
    r = client.post("/api/v1/lab/accounts/close", json={"request": 2, "state": "made",
                                                        "items": [{"netid": "bo", "site": "hpc1"}]})
    assert r.status_code == 200 and sent[-1]["Subject"] == "[URC-002] The account for bo on hpc1 is ready"


@needs_144
def test_staff_find_by_number_netid_name_lab_or_pi(world):  # noqa: F811
    client, who, *_ = world
    ask(client, ["ann"])
    ask(client, ["bo", "cy2"], sites=("hpc0",))
    who["v"] = {"username": "olive", "role": "operator"}
    find = lambda q: [r["ref"] for r in client.get("/api/v1/lab/accounts/all", params={"q": q}).json()["requests"]]  # noqa: E731
    assert find("REQ-0002") == ["REQ-0002"] and find("#1") == ["REQ-0001"] and find("REQ-0099") == []
    assert find("Cyrus") == ["REQ-0002"] and find("ann") == ["REQ-0001"]
    assert find("pmorgan") == ["REQ-0002", "REQ-0001"]                   # the lab and its PI, newest first
    got = client.get("/api/v1/lab/accounts/all", params={"q": "  bo  "}).json()
    assert got["q"] == "bo" and got["most"] == 50
    assert client.get("/api/v1/lab/accounts/all", params={"q": "x" * 81}).status_code == 422
    who["v"] = {"username": "pmorgan", "role": "viewer"}
    assert client.get("/api/v1/lab/accounts/all", params={"q": "ann"}).status_code == 403


@needs_144
def test_the_report_and_its_download(world):  # noqa: F811
    client, who, audit, *_ = world
    a = ask(client, ["ann", "bo"], note="=cmd|' /C calc'!A0")
    ask(client, ["cy"], sites=("hpc0",))
    who["v"] = {"username": "olive", "role": "operator"}
    client.post("/api/v1/lab/accounts/close", json={"request": a["id"], "state": "made",
                                                    "items": [{"netid": "ann", "site": "hpc1"}]})
    today = date.today().isoformat()
    r = client.get("/api/v1/lab/accounts/report").json()
    assert r["first_day"] == (date.today() - timedelta(days=365)).isoformat() and r["last_day"] == today
    t = r["totals"]
    assert (t["requests"], t["accounts"], t["made"], t["open"], t["labs"], t["pis"]) == (2, 3, 1, 2, 1, 1)
    assert [x["site"] for x in r["by_cluster"]] == ["hpc0", "hpc1"] and r["open_now"]["accounts"] == 2
    one = client.get("/api/v1/lab/accounts/report", params={"site": "hpc0"}).json()
    assert one["totals"]["accounts"] == 1 and one["site"] == "hpc0"
    n = len(audit)
    r = client.get("/api/v1/lab/accounts/report.csv", params={"since": today, "until": today})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"] == f'attachment; filename="account-requests-{today}-to-{today}.csv"'
    assert r.headers["cache-control"] == "no-store"
    rows = list(csv.DictReader(io.StringIO(r.text.lstrip("﻿"))))
    assert len(rows) == 3 and {x["ref"] for x in rows} == {"REQ-0001", "REQ-0002"}
    assert next(x for x in rows if x["netid"] == "ann")["state"] == "made"
    assert all(x["request_note"].startswith("'=") for x in rows if x["ref"] == "REQ-0001")   # never a formula
    assert audit[n:] == [("olive", "lab_accounts_export", "all clusters")]
    r = client.get("/api/v1/lab/accounts/report.csv", params={"site": "hpc1"})
    assert 'filename="account-requests-' in r.headers["content-disposition"] and "-hpc1.csv" in \
        r.headers["content-disposition"]


@needs_144
def test_the_report_refuses_what_isnt_a_period(world):  # noqa: F811
    client, who, audit, *_ = world
    who["v"] = {"username": "olive", "role": "operator"}
    for params in ({"since": "July"}, {"since": "2026-12-01", "until": "2026-11-01"},
                   {"since": "2000-01-01", "until": "2026-01-01"}, {"site": "a b"}):
        assert client.get("/api/v1/lab/accounts/report", params=params).status_code == 400, params
        assert client.get("/api/v1/lab/accounts/report.csv", params=params).status_code == 400, params
    assert not audit
    who["v"] = {"username": "pmorgan", "role": "viewer"}
    assert client.get("/api/v1/lab/accounts/report").status_code == 403
    assert client.get("/api/v1/lab/accounts/report.csv").status_code == 403


def test_with_an_older_nomad(world, monkeypatch):  # noqa: F811
    """nomad 1.42/1.43: no numbers (the page shows #12), no search, no report; the rest as before."""
    client, who, audit, sent, _ = world
    monkeypatch.setattr(lab_accounts, "_numbered", lambda A: False)      # as nomad 1.43 is (and is, run against it)
    req = ask(client, ["ann"])
    assert audit[-1] == ("pmorgan", "lab_accounts_requested", "pmorgan$")
    who["v"] = {"username": "olive", "role": "operator"}
    got = client.get("/api/v1/lab/accounts/all").json()
    assert got["numbered"] is False and got["example"] == "#12"
    r = client.get("/api/v1/lab/accounts/all", params={"q": "ann"})
    assert r.status_code == 503 and "1.44.0" in r.json()["detail"]
    assert client.get("/api/v1/lab/accounts/report").status_code == 503
    assert client.get("/api/v1/lab/accounts/report.csv").status_code == 503
    r = client.post("/api/v1/lab/accounts/close", json={"request": req["id"], "state": "made",
                                                        "items": [{"netid": "ann", "site": "hpc1"}]})
    assert r.status_code == 200
