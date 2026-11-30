"""Fix 142: My files open to some labs' people first (nomad 1.60.0).

    python -m pytest -q tests/console/test_console_fix142.py

With [console.files] open = "labs", besides staff, My files is open to the
people of [console.files] labs that nomad.submit.files.lab_people lets in
(members now and those their PI said are in the lab, less those said to have
left; with active_days, only those seen at work lately). Who they are is
asked again every ten minutes; staff are told how many.
"""
import time

import pytest
from nomad.console.app.api.routes import files as files_routes
from test_console_fix139 import world  # noqa: F401 -- the fixture: a cluster and two lab machines, amy signed in


@pytest.fixture
def labs(world, monkeypatch):  # noqa: F811
    asked = []
    people = {"open": {"amy", "kim"}, "since": "2025-11-21",
              "labs": {"kim$": {"open": {"amy", "kim"}}}}

    def now(F, s):
        asked.append((tuple(s.labs), s.active_days))
        if people.get("fail"):
            raise RuntimeError("no database")
        return people
    monkeypatch.setattr(files_routes, "_lab_people_now", now)
    files_routes._lab_open_cache.update(key=None, at=0.0, open=None, labs={}, since=None, busy=False)
    world.config["console"]["files"].update(open="labs", labs=["kim$"])
    yield world, people, asked
    files_routes._lab_open_cache.update(key=None, at=0.0, open=None, labs={}, since=None, busy=False)


def test_a_labs_people_and_no_one_else(labs):
    w, people, asked = labs
    c = w.client
    got = c.get("/api/files/config").json()
    assert got["may"] is True and got["open_note"] is None             # amy: one of them; not staff: no note
    assert c.get("/api/files/start?site=c1").json()["home"].endswith("/home/amy")
    people["open"] = {"kim"}
    # ten minutes on (fix 145: from now, not from 0: the clock counts from when the machine started)
    files_routes._lab_open_cache["at"] = time.monotonic() - files_routes.LAB_OPEN_SECONDS - 1
    c.get("/api/files/config")                                          # the answer before, while it's asked again
    for _ in range(50):
        if not files_routes._lab_open_cache["busy"]:
            break
        time.sleep(0.05)
    got = c.get("/api/files/config").json()
    assert got["may"] is False and "isn't open to everyone yet" in got["why"]
    assert c.post("/api/files/mkdir", json={"site": "c1", "dir": "/x"}).status_code == 403
    assert len(asked) == 2 and asked[0] == (("kim$",), 365)


def test_staff_are_told_how_many(labs):
    w, people, asked = labs
    w.who.update(role="operator")
    got = w.client.get("/api/files/config").json()
    assert got["may"] is True
    assert got["open_note"].startswith("Open to staff and 2 people of kim$, those seen at work since 2025-11-21.")
    w.client.get("/api/files/config")
    assert len(asked) == 1                                              # asked once in ten minutes


def test_not_known_is_staff_only(labs):
    w, people, asked = labs
    people["fail"] = True
    got = w.client.get("/api/files/config").json()
    assert got["may"] is False
    assert files_routes._lab_open_cache["open"] == set()
    assert time.monotonic() - files_routes._lab_open_cache["at"] > files_routes.LAB_OPEN_SECONDS - 120   # again soon
    w.who.update(role="admin")
    assert w.client.get("/api/files/config").json()["may"] is True


def test_no_labs_listed_and_other_opens(labs, monkeypatch):
    w, people, asked = labs
    w.config["console"]["files"]["labs"] = []
    assert w.client.get("/api/files/config").json()["may"] is False     # staff only until labs are listed
    w.config["console"]["files"].update(open="everyone")
    from nomad.submit import files as F
    monkeypatch.setattr(F, "opens_to", lambda s, role, submit_open: True)   # an older nomad's: three arguments
    assert w.client.get("/api/files/config").json()["may"] is True
    assert asked == []                                                  # not asked unless open = "labs"


def test_worked_out_from_the_databases(world, tmp_path, monkeypatch):  # noqa: F811
    """_lab_people_now itself: the combined database's groups and jobs, through nomad's lab_people."""
    import sqlite3

    from nomad.console.app.services import condos as condo_svc
    from nomad.console.app.services import database
    db = sqlite3.connect(tmp_path / "combined.db")
    db.executescript("""
        CREATE TABLE group_membership (username TEXT, group_name TEXT, source_site TEXT, cluster TEXT,
                                       collected_at TEXT, has_account INTEGER, first_seen TEXT);
        CREATE TABLE jobs (user_name TEXT, submit_time TEXT, source_site TEXT);""")
    for user, job in (("amy", time.strftime("%Y-%m-%dT09:00:00")), ("kim", "2020-01-01T09:00:00")):
        db.execute("INSERT INTO group_membership VALUES (?, 'kim$', 'c1', 'c1', '2026-11-20 10:00:00', 1, NULL)",
                   (user,))
        db.execute("INSERT INTO jobs VALUES (?, ?, 'c1')", (user, job))
    db.commit()
    db.close()
    monkeypatch.setattr(database, "get_combined_db_path", lambda: tmp_path / "combined.db")
    monkeypatch.setattr(condo_svc, "config_path", lambda: tmp_path / "nomad.toml")
    from nomad.submit import files as F
    s = F.settings({"console": {"files": {"open": "labs", "labs": ["kim$"]}}})
    got = files_routes._lab_people_now(F, s)
    assert got["open"] == {"amy"} and got["labs"]["kim$"]["quiet"] == {"kim"}
