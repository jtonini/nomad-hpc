"""Fix 141: whether licensed programs run on the lab machines (nomad 1.59.0).

    python -m pytest -q tests/console/test_console_fix141.py

- Licenses (staff): every program's install, where it runs and where it
  doesn't with why, and the machines not reached at the last try.
- Each lab's page: only its own workstations' tries.
"""
import sqlite3

import pytest
from nomad.console.app.api.routes import licenses as lic_routes
from nomad.console.app.api.routes import v1

T = pytest.importorskip("nomad.license_tries")


def _hub(path):
    conn = sqlite3.connect(path)
    T.ensure(conn)
    for table in (T.TABLE, T.HOSTS):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN source_site TEXT")
    rows = [("kevin", "/q64", "runs", "", "2026-11-20T08:00:00"),
            ("erica", "/q64", "license", "this machine isn't in the license", "2026-11-20T08:00:00"),
            ("kevin", "/q70", "license", "the license expired on 12 Sep 2026", "2026-11-20T08:00:00"),
            ("otherlab1", "/q64", "runs", "", "2026-11-20T08:00:00")]
    for m, inst, res, why, since in rows:
        conn.execute(f"INSERT INTO {T.TABLE} (machine, program, install, version, result, reason, seconds, tried_at, "
                     "since, source_site) VALUES (?, 'Q-Chem', ?, ?, ?, ?, 1, ?, ?, 'labhead1')",
                     (m, inst, T.version_of(inst), res, why, since, since))
    conn.execute(f"INSERT INTO {T.HOSTS} (machine, tried_at, reached, note, reached_at, source_site) "
                 "VALUES ('labws03', '2026-11-20T08:00:00', 0, 'no answer', '2026-11-18T08:00:00', 'labhead1')")
    conn.commit()
    return conn


def test_the_licenses_page_says_where_each_runs(monkeypatch, tmp_path):
    db = tmp_path / "combined.db"
    _hub(db).close()
    import nomad.console.app.services.database as database
    import nomad.config
    monkeypatch.setattr(database, "get_combined_db_path", lambda: db)
    monkeypatch.setattr(nomad.config, "load_config", lambda: {})
    got = lic_routes._read()
    assert got["available"] is True
    tries = {g["label"]: g for g in got["tries"]}
    assert set(tries) == {"Q-Chem 7.0", "Q-Chem 6.4"}
    assert tries["Q-Chem 6.4"]["runs"] == ["kevin", "otherlab1"]
    assert tries["Q-Chem 6.4"]["not"] == [{"machine": "erica", "result": "license",
                                          "reason": "this machine isn't in the license",
                                          "since": "2026-11-20T08:00:00"}]
    assert got["tries_unreached"] == [{"site": "labhead1", "machine": "labws03", "since": "2026-11-18T08:00:00"}]


def test_a_lab_sees_only_its_own_machines(tmp_path):
    conn = _hub(tmp_path / "combined.db")
    data = {"labs": [{"group": "kim$", "workstations": [{"name": "kevin.example.edu"}, {"name": "erica"}]},
                     {"group": "pat$", "workstations": []}]}
    v1._tries_of_labs(data, conn)
    mine = data["labs"][0]["license_tries"]
    assert {g["label"] for g in mine} == {"Q-Chem 7.0", "Q-Chem 6.4"}
    assert all("otherlab1" not in g["runs"] for g in mine)
    assert "license_tries" not in data["labs"][1]
