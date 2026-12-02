"""nomad 1.68.3: what GitHub's checks found.

- The weekly incremental vacuum gave back one page, not all the free ones,
  on Python 3.11 (execute + fetchall stepped it once): both ways of running
  it now run it to its end.
- nomad finds itself without the `which` command (Rocky's containers lack it).
"""
import os
import sqlite3

from nomad import db_health as H


def _freed_db(path):
    c = sqlite3.connect(path)
    c.execute("PRAGMA auto_vacuum=INCREMENTAL")
    c.execute("VACUUM")
    c.execute("CREATE TABLE b (x BLOB)")
    c.executemany("INSERT INTO b VALUES (?)", [(os.urandom(4096),) for _ in range(2000)])
    c.commit()
    c.execute("DELETE FROM b")
    c.commit()
    free = c.execute("PRAGMA freelist_count").fetchone()[0]
    c.close()
    return free


def test_incremental_gives_back_every_free_page(tmp_path):
    db = tmp_path / "site.db"
    assert _freed_db(db) > 1000
    before, after = H.incremental(db)
    assert after < before / 4
    c = sqlite3.connect(db)
    assert c.execute("PRAGMA freelist_count").fetchone()[0] == 0
    c.close()


def test_incremental_leaves_a_database_not_set_for_it(tmp_path):
    db = tmp_path / "plain.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE b (x BLOB)")
    c.executemany("INSERT INTO b VALUES (?)", [(os.urandom(4096),) for _ in range(200)])
    c.commit()
    c.execute("DELETE FROM b")
    c.commit()
    c.close()
    before, after = H.incremental(db)
    assert before == after


def test_nomad_finds_itself_without_which(monkeypatch, tmp_path):
    from nomad import install
    monkeypatch.setattr(install.shutil, "which", lambda name, *a, **k: "/opt/x/bin/nomad" if name == "nomad" else None)

    def no_which(*a, **k):
        raise FileNotFoundError("which")
    monkeypatch.setattr(install.subprocess, "run", no_which)
    assert install.get_nomad_bin_path() == "/opt/x/bin/nomad"
