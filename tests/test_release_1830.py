"""1.83.0: the Console's demo, ready for a tutorial.

Its jobs are run as a cluster would have run them (nomad.demo_schedule):
no node holds more than it has, the nodes are read from the jobs, every job
numbered in the order sent, a month of it by default; the Grace Lab has a
condo; its storage tells one story (its scratch folder, its NAS holding its
data and a nightly copy of that folder, the NAS's free space the same on
every page); and fixes the demo showed: Cluster use names a single cluster
as nomad.toml does, not "this-cluster"; one path's copies no longer make a
server's other paths copies; a backup of a line's whole path covers it.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    from nomad.demo import make_console_demo
    return make_console_demo(tmp_path_factory.mktemp("d") / "demo", days=10, seed=5)


def _conn(made):
    c = sqlite3.connect(made["db"])
    c.row_factory = sqlite3.Row
    return c


def test_no_node_ever_holds_more_than_it_has(made):
    from nomad.demo_schedule import layout
    c = _conn(made)
    assert c.execute("SELECT COUNT(*) FROM node_state WHERE cpus_alloc > cpus_total "
                     "OR memory_alloc_mb > memory_total_mb").fetchone()[0] == 0
    caps = {n["name"]: (n["cores"], n["memory_gb"] * 1024, n["gpus"]) for n in layout()}
    events = defaultdict(list)
    for r in c.execute("SELECT node_list, start_time, end_time, req_cpus, req_mem_mb, req_gpus FROM jobs "
                       "WHERE node_list IS NOT NULL AND start_time IS NOT NULL"):
        need = (r["req_cpus"], r["req_mem_mb"], r["req_gpus"] or 0)
        events[r["node_list"]].append((r["start_time"], 1, need))
        if r["end_time"]:
            events[r["node_list"]].append((r["end_time"], 0, need))
    assert set(events) <= set(caps)
    for node, ev in events.items():
        used = [0, 0, 0]
        for _t, starts, need in sorted(ev, key=lambda e: (e[0], e[1])):     # ends before starts at one moment
            used = [u + (n if starts else -n) for u, n in zip(used, need)]
            assert all(u <= cap for u, cap in zip(used, caps[node])), node


def test_jobs_are_numbered_in_the_order_sent_and_named_as_people_name_them(made):
    c = _conn(made)
    rows = c.execute("SELECT job_id, job_name FROM jobs ORDER BY submit_time, CAST(job_id AS INTEGER)").fetchall()
    ids = [int(r["job_id"]) for r in rows]
    assert ids == sorted(ids) and len(set(ids)) == len(ids) and 100_000 < ids[0] and ids[-1] < 1_000_000
    assert not any((r["job_name"] or "").endswith(f"_{r['job_id']}") for r in rows)
    # Every job number in the other tables is one of the jobs'
    for t in ("job_summary", "job_accounting"):
        stray = c.execute(f"SELECT COUNT(*) FROM {t} WHERE job_id NOT IN (SELECT job_id FROM jobs)").fetchone()[0]
        assert stray == 0, t


def test_time_limits_are_hit_at_different_times(made):
    c = _conn(made)
    rows = c.execute("SELECT start_time, end_time, runtime_seconds, req_time_seconds FROM jobs "
                     "WHERE state = 'TIMEOUT'").fetchall()
    assert rows and all(r["runtime_seconds"] == r["req_time_seconds"] for r in rows)
    assert len({(r["start_time"], r["end_time"]) for r in rows}) == len(rows)


def test_everyone_sends_work_and_the_cast_is_there(made):
    from nomad.demo_cast import NOW_JOBS
    c = _conn(made)
    users = {r[0] for r in c.execute("SELECT DISTINCT user_name FROM jobs")}
    assert users >= {"alice", "bob", "charlie", "diana", "eve", "frank", "grace", "henry",
                     "rosa", "sam", "tara", "umar"}
    assert not any(u.startswith(("gpuuser", "mluser")) for u in users)      # no scenario people in it
    assert c.execute("SELECT COUNT(*) FROM jobs WHERE user_name = 'henry' AND end_time IS NOT NULL").fetchone()[0]
    for user, part, node, state, name, *_ in NOW_JOBS:
        assert c.execute("SELECT COUNT(*) FROM jobs WHERE user_name = ? AND job_name = ? AND state = ? "
                         "AND end_time IS NULL", (user, name, state)).fetchone()[0], (user, name)
    # The nodes now hold what the running jobs hold; one node drained, and why
    now = c.execute("SELECT MAX(timestamp) FROM node_state").fetchone()[0]
    drained = c.execute("SELECT state, reason FROM node_state WHERE timestamp = ? AND node_name = 'node03'",
                        (now,)).fetchone()
    assert drained["state"] in ("drained", "draining") and drained["reason"]


def test_a_month_of_readings_by_default():
    from click.testing import CliRunner
    from nomad.cli import demo
    opts = {p.name: p for p in demo.params}
    assert opts["days"].default is None and opts["jobs"].default is None
    assert "default 30" in opts["days"].help
    assert CliRunner().invoke(demo, ["--days", "0", "--no-launch"]).exit_code != 0


def test_the_labs_condo_and_cluster_use_name_the_cluster(made):
    from nomad.condo.config import load
    from nomad.config import read_toml
    from nomad.facts.share import share
    toml = Path(made["toml"])
    config = read_toml(toml)                # tomllib is 3.11's: CI runs 3.10 too
    settings = load(toml.with_name("report.toml"))
    c = _conn(made)
    out = share(c, config, "grace", days=7, condos=settings, min_others=3)
    cl = out["labs"][0]["clusters"][0]
    assert cl["label"] == "demo-cluster" and cl["own_condos"]
    # Without report.toml too: nomad.toml's name, never "this-cluster"
    out = share(c, config, "grace", days=7)
    assert out["labs"][0]["clusters"][0]["label"] == "demo-cluster"


def test_a_site_of_its_own_is_called_by_nomad_tomls_name():
    from nomad.condo.discover import LOCAL, local_label
    assert local_label(None, {"general": {"cluster_name": "hpc9"}}) == "hpc9"
    assert local_label(None, {"cluster": {"name": "c2"}}) == "c2"
    assert local_label(None, {}) == LOCAL


def test_the_labs_nas_has_the_same_room_on_every_page(made):
    from nomad.storage import views
    c = sqlite3.connect(made["db"])
    paths = {(p["server"], p["path"]): p for p in views.paths(c)}
    data, backup = paths[("nas-02", "/data")], paths[("nas-02", "/backup")]
    state = c.execute("SELECT total_bytes, free_bytes FROM storage_state WHERE hostname = 'nas-02' "
                      "ORDER BY timestamp DESC LIMIT 1").fetchone()
    assert state == (data["total_bytes"], data["available_bytes"]) == (backup["total_bytes"], backup["available_bytes"])
    assert data["copy_of"] is None
    assert (backup["copy_of"], backup["copy_of_path"]) == ("demo-cluster", "/scratch/grace-lab")
    # The lab's scratch folder is read, and the lab's NAS copies its members' folders there, no one else's
    assert ("demo-cluster", "/scratch/grace-lab") in paths
    people = {r[0] for r in c.execute("SELECT DISTINCT user_name FROM backup_results WHERE system = 'nas-02'")}
    assert people == {"alice", "charlie", "eve", "grace"}


def test_one_paths_copies_dont_make_its_servers_other_paths_copies(made):
    from nomad.console.app.services import storage_use as svc
    meta = svc.servers(made["db"])
    nas = next(s for s in meta["servers"] if s["server"] == "nas-02")
    assert nas["copy_of"] is None
    tables = {(s["server"], p["path"]): svc.table(made["db"], s["server"], p["path"])
              for s in meta["servers"] for p in s["paths"]}
    grace = svc.gather(meta, tables, ["grace"], {})[0]
    by = {(p["server"], p["path"]): p for p in grace["paths"]}
    assert by[("nas-02", "/data")]["copy_of"] is None
    assert (by[("nas-02", "/backup")]["copy_of"], by[("nas-02", "/backup")]["copy_of_path"]) == \
        ("demo-cluster", "/scratch/grace-lab")
    # 1.97.0: the archive's older copy of the same folder is a copy too
    copies = {k for k, p in by.items() if p["copy_of"]}
    assert copies == {("nas-02", "/backup"), ("nas-03", "/old-backup")}
    assert grace["copies_bytes"] == sum(by[k]["used_bytes"] for k in copies)
    assert grace["total_bytes"] == sum(p["used_bytes"] for k, p in by.items() if k not in copies)


def test_a_backup_of_a_lines_whole_path_covers_it(made):
    from nomad.storage import lab_view
    c = sqlite3.connect(made["db"])
    out = lab_view.overview(c, None, {}, ["alice", "charlie", "eve", "grace"], ["grace$"], ["nas-02"])
    scratch = [r for r in out["rows"] if r["path"] == "/scratch/grace-lab"]
    assert scratch and all(r["backup"] and r["backup"]["system"] == "nas-02" for r in scratch)
    assert all(r["backup"]["covers"] == ["/scratch/grace-lab"] and "only" not in r["backup"]["said"] for r in scratch)
    assert any(s["name"] == "nas-02" for s in out["backups"]["systems"])
