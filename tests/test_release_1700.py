"""nomad 1.70.0: one person, several usernames ([usernames] in nomad.toml).

A student is jdoe on the lab's machines and jd123 on the condo cluster. The
hub files the condo's rows under jdoe as it merges them, in the columns that
hold usernames only, at that site only; a whole copy uses [usernames] as it
is now and notes it, changes since use what the site was copied with, and a
site whose mapping changed is copied whole once at the next sync. When the
Console acts at the condo as jdoe, the gate is asked as jd123. Without
[usernames] the hub merges exactly as before.

(Names here are made up.)
"""
import json
import sqlite3

import pytest

from nomad import people
from nomad.db import delta_hub as H

CONFIG = {
    "hub": {"sites": [{"name": "lab"}, {"name": "condo"}]},
    "usernames": {"jdoe": {"condo": "jd123"}, "amy": {"condo": "ak77", "lab": "amyk"}},
}


# ── [usernames] ──

def test_who_is_who():
    found, problems = people.parse(CONFIG)
    assert problems == []
    assert found == {"jdoe": {"condo": "jd123"}, "amy": {"condo": "ak77", "lab": "amyk"}}
    assert people.by_site(CONFIG) == {"condo": {"jd123": "jdoe", "ak77": "amy"}, "lab": {"amyk": "amy"}}
    assert people.at_site("jdoe", "condo", CONFIG) == "jd123"
    assert people.at_site("jdoe", "lab", CONFIG) == "jdoe"          # their own name elsewhere
    assert people.at_site("zed", "condo", CONFIG) == "zed"
    assert people.at_site(None, "condo", CONFIG) is None
    assert people.unknown_sites(CONFIG) == []
    assert people.parse({}) == ({}, [])


@pytest.mark.parametrize("raw, problem", [
    ({"jdoe": "jd123"}, "should be { site"),
    ({"jdoe": {}}, "should be { site"),
    ({"bad name": {"condo": "x"}}, "isn't a username"),
    ({"jdoe": {"-x": "jd123"}}, "isn't a site's name"),
    ({"jdoe": {"condo": "jd 123"}}, "isn't a username"),
    ({"jdoe": {"condo": 7}}, "isn't a username"),
])
def test_entries_that_are_left_out(raw, problem):
    found, problems = people.parse({"usernames": raw})
    assert found == {} and len(problems) == 1 and problem in problems[0]


def test_one_username_at_one_site_is_one_persons():
    found, problems = people.parse({"usernames": {"a": {"condo": "x1"}, "b": {"condo": "x1", "lab": "b2"}}})
    assert found == {"b": {"lab": "b2"}}                     # x1 at condo: given to both, so to neither
    assert problems == ["[usernames]: x1 at condo is given to a, b: left out for all of them"]
    found, problems = people.parse({"usernames": {"a": {"condo": "b"}, "b": {"lab": "bb"}}})
    assert found == {"b": {"lab": "bb"}} and "is a person of its own" in problems[0]
    found, problems = people.parse({"usernames": {"a": {"condo": "a"}}})
    assert (found, problems) == ({}, [])                     # the same name: nothing to do
    assert people.parse({"usernames": "x"})[1] == ['[usernames] should be a table: name = { site = "username" }']
    assert people.unknown_sites({**CONFIG, "usernames": {"jdoe": {"condoo": "jd123"}}}) == ["condoo"]


# ── The hub's merge ──

SCHEMA = [
    "CREATE TABLE jobs (job_id TEXT PRIMARY KEY, user_name TEXT, job_name TEXT)",
    "CREATE TABLE group_membership (username TEXT, group_name TEXT)",
    "CREATE TABLE storage_folders (path TEXT, owner TEXT, top_owner TEXT)",
]


def _site(path, rows):
    with sqlite3.connect(path) as c:
        for sql in SCHEMA:
            c.execute(sql)
        for job_id, user, name in rows:
            c.execute("INSERT INTO jobs VALUES (?, ?, ?)", (job_id, user, name))
            c.execute("INSERT INTO group_membership VALUES (?, 'smithlab')", (user,))
        c.execute("INSERT INTO storage_folders VALUES ('/scratch/x', 'jd123', 'jd123')")
    return path


def _rows(hub, site, sql):
    c = sqlite3.connect(hub)
    try:
        return sorted(c.execute(sql + " WHERE _sync_site = ?", (site,)).fetchall())
    finally:
        c.close()


def test_a_whole_copy_files_the_site_under_peoples_names(tmp_path):
    condo = _site(tmp_path / "condo.db", [("1", "jd123", "jd123"), ("2", "zz9", "run")])
    lab = _site(tmp_path / "lab.db", [("1", "jd123", "x")])          # someone else, jd123 at the lab
    hub = tmp_path / "hub.db"
    conn = H.connect(hub)
    H.want_usernames(conn, people.by_site(CONFIG))
    H.apply_snapshot(conn, "condo", condo)
    H.apply_snapshot(conn, "lab", lab)
    conn.close()
    # Usernames renamed; a job named like a username is not; other people are not.
    assert _rows(hub, "condo", "SELECT job_id, user_name, job_name FROM jobs") == [
        ("1", "jdoe", "jd123"), ("2", "zz9", "run")]
    assert _rows(hub, "condo", "SELECT username FROM group_membership") == [("jdoe",), ("zz9",)]
    assert _rows(hub, "condo", "SELECT owner, top_owner FROM storage_folders") == [("jdoe", "jdoe")]
    # Only that site's: jd123 at the lab is someone else's username there.
    assert _rows(hub, "lab", "SELECT user_name FROM jobs") == [("jd123",)]
    conn = H.connect(hub)
    assert H.applied_usernames(conn, "condo") == {"ak77": "amy", "jd123": "jdoe"}
    assert H.usernames_changed(conn, "condo") is False and H.usernames_changed(conn, "lab") is False
    conn.close()


def test_without_usernames_the_hub_merges_as_before(tmp_path):
    condo = _site(tmp_path / "condo.db", [("1", "jd123", "a")])
    hub = tmp_path / "hub.db"
    conn = H.connect(hub)
    H.apply_snapshot(conn, "condo", condo)
    H.want_usernames(conn, {})
    assert H.get_meta(conn, "usernames_applied:condo") is None      # nothing noted
    assert H.usernames_changed(conn, "condo") is False
    conn.close()
    assert _rows(hub, "condo", "SELECT user_name FROM jobs") == [("jd123",)]


def test_changes_since_use_what_the_site_was_copied_with(tmp_path):
    from nomad.db import delta_site as S
    condo = _site(tmp_path / "condo.db", [("1", "jd123", "a")])
    site = {"name": "condo", "host": "localhost", "db_path": str(condo)}
    hub = tmp_path / "hub.db"
    token = H.init_site(site)["token"]
    conn = H.connect(hub)
    H.want_usernames(conn, {"condo": {"jd123": "jdoe"}})
    H.apply_snapshot(conn, "condo", condo, token=token)
    with sqlite3.connect(condo) as c:
        c.execute("INSERT INTO jobs VALUES ('2', 'jd123', 'b')")
        c.execute("INSERT INTO jobs VALUES ('3', 'zz9', 'c')")
    with H.fetch_delta(site, H.get_state(conn, "condo"), hub=S.DEFAULT_HUB) as answer:
        got = H.apply_delta(conn, "condo", answer.records())
    assert got["rows"] >= 2
    assert _rows(hub, "condo", "SELECT job_id, user_name FROM jobs") == [("1", "jdoe"), ("2", "jdoe"), ("3", "zz9")]
    # [usernames] changed since: changes keep the site's mapping, and it must be copied whole.
    H.want_usernames(conn, {"condo": {"jd123": "john"}})
    assert H.usernames_changed(conn, "condo") is True
    with sqlite3.connect(condo) as c:
        c.execute("INSERT INTO jobs VALUES ('4', 'jd123', 'd')")
    with H.fetch_delta(site, H.get_state(conn, "condo"), hub=S.DEFAULT_HUB) as answer:
        H.apply_delta(conn, "condo", answer.records())
    assert ("4", "jdoe") in _rows(hub, "condo", "SELECT job_id, user_name FROM jobs")     # never two mappings
    H.apply_snapshot(conn, "condo", condo, token=token)
    assert {u for _j, u in _rows(hub, "condo", "SELECT job_id, user_name FROM jobs")} == {"john", "zz9"}
    assert H.usernames_changed(conn, "condo") is False
    conn.close()


def _cli(tmp_path, monkeypatch):
    import nomad.cli as cli_mod
    from click.testing import CliRunner

    from tests.test_sync_incremental import _nomad_site
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    db = tmp_path / "condo.db"
    _nomad_site(db)
    with sqlite3.connect(db) as c:
        c.execute("INSERT INTO jobs (job_id, user_name, job_name, state) VALUES ('7', 'jd123', 'fit', 'COMPLETED')")
    cfg = tmp_path / "nomad.toml"
    out = tmp_path / "combined.db"

    def run(usernames=""):
        cfg.write_text(f'[hub]\n\n[[hub.sites]]\nname = "condo"\nhost = "localhost"\ndb_path = "{db}"\n'
                       + (f"\n[usernames]\n{usernames}\n" if usernames else ""))
        return CliRunner().invoke(cli_mod.cli, ["-c", str(cfg), "sync", "-o", str(out)])
    return run, db, out


def test_nomad_sync_follows_usernames(tmp_path, monkeypatch):
    run, db, out = _cli(tmp_path, monkeypatch)
    who = lambda: _rows(out, "condo", "SELECT user_name FROM jobs")      # noqa: E731
    r = run('jdoe = { condo = "jd123" }')
    assert r.exit_code == 0, r.output
    assert who() == [("jdoe",)]
    r = run('jdoe = { condo = "jd123" }')                                  # unchanged: only changes
    assert r.exit_code == 0 and "condo: OK (0 rows" in r.output, r.output
    r = run()                                                              # taken out: copied whole once
    assert r.exit_code == 0 and "its usernames in [usernames] changed" in r.output, r.output
    assert who() == [("jd123",)]
    r = run()
    assert "changed" not in r.output and "condo: OK (0 rows" in r.output, r.output
    r = run('jdoe = { condoo = "jd123" }\nbad = "x"')                     # a typo, a wrong entry: said
    assert "[usernames] names condoo, which isn't one of [[hub.sites]]" in r.output
    assert "[usernames] bad: should be" in r.output and who() == [("jd123",)]


def test_a_full_rebuild_files_them_too(tmp_path, monkeypatch):
    import nomad.cli as cli_mod
    from click.testing import CliRunner
    run, db, out = _cli(tmp_path, monkeypatch)
    assert run('jdoe = { condo = "jd123" }').exit_code == 0
    cfg = tmp_path / "nomad.toml"
    full = tmp_path / "full.db"
    r = CliRunner().invoke(cli_mod.cli, ["-c", str(cfg), "sync", "--full", "-o", str(full)])
    assert r.exit_code == 0, r.output
    assert _rows(full, "condo", "SELECT user_name FROM jobs") == [("jdoe",)]


# ── Acting at a site as the person ──

def test_the_gate_is_asked_as_their_username_there(monkeypatch):
    from nomad.actions import remote as actions_remote
    from nomad.submit import remote
    monkeypatch.setattr(actions_remote, "_config", lambda path=None: CONFIG)
    asked = []
    monkeypatch.setattr(remote, "ask", lambda site, words, hub=None, **kw: asked.append(words) or {"ok": True})
    remote.call({"name": "condo"}, "jobs", "jdoe")
    remote.call({"name": "lab"}, "jobs", "jdoe")
    remote.call({"name": "lab"}, "jobs", "amy")
    remote.call({"name": "condo"}, "version")
    assert asked == [["jobs", "--user", "jd123"], ["jobs", "--user", "jdoe"], ["jobs", "--user", "amyk"],
                     ["version"]]


def test_settings_check_counts_without_names(tmp_path, monkeypatch):
    import nomad.cli as cli_mod
    from click.testing import CliRunner
    cfg = tmp_path / "nomad.toml"
    cfg.write_text('[hub]\n[[hub.sites]]\nname = "condo"\nhost = "h"\n\n[usernames]\n'
                   'jdoe = { condo = "jd123" }\nbad = "x"\nzed = { elsewhere = "z1" }\n')
    r = CliRunner().invoke(cli_mod.cli, ["-c", str(cfg), "config", "check"])
    assert "usernames: 2 people have another username at condo, elsewhere" in r.output, r.output
    assert "! [usernames]: 1 entry left out" in r.output
    assert "! [usernames] names elsewhere, which isn't one of [[hub.sites]]" in r.output
    assert "jdoe" not in r.output and "jd123" not in r.output and "bad" not in r.output


def test_the_example_and_the_docs_name_it():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    assert "# [usernames]" in (root / "nomad.toml.example").read_text()
    assert "[usernames]" in (root / "docs" / "config.md").read_text()
    json.dumps(people.by_site(CONFIG))                      # what the hub notes is plain JSON
