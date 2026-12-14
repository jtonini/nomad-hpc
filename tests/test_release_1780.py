"""1.78.0.

* The users' install waits for PyPI's index to list a new release
  (scripts/install_nomad_for_users.sh): uv was told there is "no version" of
  a release minutes after pip had found it, and stopped two deploys. It now
  asks again, with its copy of the index refreshed; any other error stops at
  once.
* My lab's "What could be cleaned up" (nomad.storage.lab_view): the lab's
  data on shared storage unchanged for a year, with those the lab check says
  have left, the room on the lab's own storage, and no backup known yet.
"""
import re
import sqlite3
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "install_nomad_for_users.sh"
NO_VERSION = ("  x No solution found when resolving dependencies:\\n  `-> Because there is no version of "
              "nomad-hpc==1.78.0 and you require nomad-hpc==1.78.0, we can conclude that your requirements "
              "are unsatisfiable.")


def _part():
    text = SCRIPT.read_text()
    got = re.search(r"# --- installing nomad-hpc \(tests run this part alone\) ---\n(.*?)"
                    r"# --- end of installing nomad-hpc ---", text, re.S)
    assert got, "the install part's markers are gone"
    return got.group(1)


def _run(tmp_path, fails: int, error: str = NO_VERSION, tries: int = 20):
    """The install part with a uv that fails ``fails`` times, then installs."""
    uv = tmp_path / "uv"
    count = tmp_path / "count"
    calls = tmp_path / "calls"
    uv.write_text(f"""#!/bin/sh
echo "$*" >> {calls}
n=$(cat {count} 2>/dev/null || echo 0); n=$((n + 1)); echo $n > {count}
if [ $n -le {fails} ]; then printf '{error}\\n' >&2; exit 1; fi
exit 0
""")
    uv.chmod(0o755)
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    script = ("set -euo pipefail\nstop() { echo \"$*: stopping\" >&2; exit 1; }\n"
              f"UV={uv}\nwork={work}\nR={tmp_path}/r\nV=1.78.0\nnew=1.78.0\nGATE_ONLY=\n" + _part())
    r = subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                       env={"PATH": "/usr/bin:/bin", "NOMAD_INDEX_WAIT": "0", "NOMAD_INDEX_TRIES": str(tries)})
    return r, calls.read_text().splitlines() if calls.exists() else []


def test_installed_at_once(tmp_path):
    r, calls = _run(tmp_path, fails=0)
    assert r.returncode == 0 and r.stdout == "" and len(calls) == 1
    assert "--refresh-package" not in calls[0] and calls[0].endswith("nomad-hpc==1.78.0")


def test_a_release_not_listed_yet_is_waited_for(tmp_path):
    r, calls = _run(tmp_path, fails=3)
    assert r.returncode == 0, r.stderr
    assert "PyPI's index doesn't list nomad-hpc 1.78.0 here yet: asking again every 0 s" in r.stdout
    assert "listed now, after 3 more tries" in r.stdout
    assert len(calls) == 4 and "--refresh-package nomad-hpc" not in calls[0]
    assert all("--refresh-package nomad-hpc" in c for c in calls[1:])


def test_still_not_listed_it_stops_and_says_so(tmp_path):
    r, calls = _run(tmp_path, fails=99, tries=2)
    assert r.returncode == 1 and len(calls) == 3
    assert "PyPI still doesn't list nomad-hpc 1.78.0 here after 2 tries: stopping" in r.stderr


def test_any_other_error_stops_at_once(tmp_path):
    r, calls = _run(tmp_path, fails=1, error="error: Failed to fetch: https://pypi.org/simple/numpy/")
    assert r.returncode == 1 and len(calls) == 1
    assert "Failed to fetch" in r.stderr and "couldn't be installed in releases/1.78.0: stopping" in r.stderr


# -- My lab: what could be cleaned up ---------------------------------------------------

NOW = datetime(2026, 12, 14, 9, 0)
GB = 10 ** 9


def _storage(tmp_path):
    from nomad.collectors.storage_use import SCHEMA
    conn = sqlite3.connect(tmp_path / "combined.db")
    conn.executescript(SCHEMA)
    stamp = (NOW - timedelta(hours=3)).isoformat()
    for server, path, total, used in (("hpc1", "/scratch", 500_000, 300_000), ("nas1", "/mnt/lab", 20_000, 18_500),
                                      ("nas1", "/mnt/lab_shared", 20_000, 18_500), ("bk1", "/copies", 900_000, 1)):
        conn.execute("INSERT INTO storage_paths (timestamp, server, path, fs, total_bytes, used_bytes, "
                     "available_bytes, accounting) VALUES (?, ?, ?, 'zfs', ?, ?, ?, 1)",
                     (stamp, server, path, total * GB, used * GB, (total - used) * GB))
    tops = (("hpc1", "/scratch", "ann", 9000, 8500, 400), ("hpc1", "/scratch", "bo", 2500, 2400, 500),
            ("hpc1", "/scratch", "zed", 7000, 7000, 900), ("hpc1", "/scratch", "cy", 300, 0, 3),
            ("hpc1", "/scratch", "gus", 80, 70, 600), ("nas1", "/mnt/lab", "ann", 6000, 5000, 30),
            ("bk1", "/copies", "ann", 9000, 9000, 30))
    for server, path, who, size, old, days_ago in tops:
        conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, "
                     "older1_bytes, older2_bytes, age1_days, age2_days, complete, newest) "
                     "VALUES (?, ?, ?, ?, ?, ?, 10, ?, ?, 180, 365, ?, ?)",
                     (stamp, server, path, who, who, size * GB, old * GB, old * GB, int(who != "bo"),
                      (NOW - timedelta(days=days_ago)).isoformat()))
    # bk1 holds copies of nas1: no one's place.
    conn.execute("INSERT INTO storage_reports (server, mode, started, finished, host, read_at, paths, owners, "
                 "copy_of) VALUES ('bk1', 'usage', ?, ?, 'bk1', ?, 1, 1, 'nas1')", (stamp, stamp, stamp))
    conn.execute("CREATE TABLE jobs (job_id TEXT, user_name TEXT, submit_time TEXT)")
    conn.execute("INSERT INTO jobs VALUES ('1', 'cy', '2026-12-10T08:00:00')")
    conn.commit()
    return conn


def _answers(tmp_path, rows):
    from nomad import lab_check
    rec = sqlite3.connect(tmp_path / "lab_check.db")
    rec.executescript(lab_check.SCHEMA)
    for netid, lab, answer, data, at in rows:
        rec.execute("INSERT INTO lab_check_answers (round, lab, netid, kind, answer, data, note, by, at) "
                    "VALUES ('2026-fall', ?, ?, 'member', ?, ?, ?, 'pmorgan', ?)",
                    (lab, netid, answer, data, "Graduated in May." if answer == "left" else None, at))
    rec.commit()
    return rec


def test_the_labs_data_unchanged_a_year_with_those_who_left(tmp_path):
    from nomad.storage import lab_view as V
    conn = _storage(tmp_path)
    rec = _answers(tmp_path, [("bo", "pmorgan$", "left", "keep", "2026-10-02T10:00:00"),
                              ("gus", "pmorgan$", "not_mine", None, "2026-10-02T10:00:00"),
                              ("zed", "other$", "left", None, "2026-10-02T10:00:00")])
    got = V.overview(conn, rec, {}, ["ann", "cy", "pmorgan"], ["pmorgan$"], ["nas1"], now=NOW)
    shared = [r for r in got["rows"] if not r["own"]]
    # ann and cy are members; bo has left (the lab check, this lab); zed left another lab;
    # gus was never in it; the copies on bk1 are no one's place.
    assert [(r["person"], r["server"], r["unchanged_bytes"] // GB) for r in shared] == [
        ("ann", "hpc1", 8500), ("bo", "hpc1", 2400), ("cy", "hpc1", 0)]
    bo = shared[1]
    assert bo["former"] is True and bo["lab_check"]["answer"] == "left"
    assert bo["lab_check"]["said"] == "has left the lab; keep their data for the lab"
    assert bo["lab_check"]["note"] == "Graduated in May." and bo["complete"] is False
    assert shared[0]["former"] is False and shared[0]["lab_check"] is None
    assert bo["left"] is True and shared[0]["left"] is False and got["left"] == 1
    assert shared[2]["last_job"] == "2026-12-10T08:00:00" and shared[0]["last_job"] is None
    assert all(r["backup"] is None for r in got["rows"]) and got["backups"] == {"known": 0, "systems": []}
    assert got["people"] == 4 and got["former"] == 1
    assert got["shared_unchanged_bytes"] == 10_900 * GB and got["shared_bytes"] == 11_800 * GB
    # The lab's own NAS: its lines apart, its room (two paths on one pool: the most free is the room).
    own = [r for r in got["rows"] if r["own"]]
    assert [(r["person"], r["path"]) for r in own] == [("ann", "/mnt/lab")]
    assert {(o["server"], o["path"]) for o in got["own"]} == {("nas1", "/mnt/lab"), ("nas1", "/mnt/lab_shared")}
    assert got["own_available_bytes"] == 1_500 * GB and got["fits"] is False
    assert [(p["server"], p["path"], p["own"], p["people"]) for p in got["places"]] == [
        ("hpc1", "/scratch", False, 3), ("nas1", "/mnt/lab", True, 1)]
    assert got["places"][0]["complete"] is False and got["places"][0]["unchanged_days"] == 365
    assert any("nas1:/mnt/lab_shared" in n for n in got["not_measured"])
    conn.close()
    rec.close()


def test_a_lab_without_its_own_storage_or_old_data(tmp_path):
    from nomad.storage import lab_view as V
    conn = _storage(tmp_path)
    got = V.overview(conn, None, {}, ["cy"], ["pmorgan$"], [], now=NOW)
    assert [(r["person"], r["unchanged_bytes"]) for r in got["rows"]] == [("cy", 0)]
    assert got["own"] == [] and got["own_available_bytes"] is None and got["fits"] is None
    assert got["shared_unchanged_bytes"] == 0
    # Room enough: it fits.
    got = V.overview(conn, None, {}, ["ann"], [], ["nas1"], days=180, now=NOW)
    assert got["days"] == 180 and got["fits"] is False
    got = V.overview(conn, None, {}, ["cy", "pmorgan"], [], ["nas1"], now=NOW)
    assert got["fits"] is None                     # nothing unchanged: nothing to fit
    # No scans at all.
    empty = sqlite3.connect(":memory:")
    got = V.overview(empty, None, {}, ["ann"], [], ["nas1"], now=NOW)
    assert got["rows"] == [] and got["not_measured"] == ["no storage scans read yet"]
    conn.close()


def test_people_counted_as_the_labs():
    from nomad.storage import lab_view as V
    answers = {"bo": {"answer": "left"}, "di": {"answer": "mine"}, "gus": {"answer": "not_mine"},
               "hal": {"answer": "guest"}, "ann": {"answer": "here"}}
    people, former = V.people_of(["ann", "gus", ""], answers)
    assert people == {"ann", "gus", "bo", "di"} and former == {"bo", "di"}
