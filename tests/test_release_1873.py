# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""1.87.3: a job in a node's panel opens below its row (Nodes, Diagnostics >
Nodes), as on My jobs: one's own (a PI's lab's, anyone's for staff) whole;
someone else's running job as Slurm's queue shows it to anyone; someone
else's ended job doesn't open. An ended job now carries the time it was
sent, which tells it from another with the same number."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PAGES = ROOT / "console" / "frontend" / "src"


def _db(tmp_path, with_sent=True):
    db = tmp_path / "jobs.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE jobs (job_id TEXT, user_name TEXT, job_name TEXT, state TEXT, exit_code TEXT, "
              "start_time TEXT, end_time TEXT, runtime_seconds INTEGER, failure_reason TEXT, node_list TEXT"
              + (", submit_time TEXT" if with_sent else "") + ")")
    rows = [("101", "kim", "a", "COMPLETED", "0:0", "2026-12-19T10:00:00", "2026-12-19T11:00:00", 3600, None,
             "cn[01-02]"), ("102", "ann", "b", "FAILED", "1:0", "2026-12-19T12:00:00", "2026-12-19T12:30:00",
                            1800, "NonZeroExitCode", "cn01"), ("103", "ann", "c", "RUNNING", None,
                                                               "2026-12-19T13:00:00", None, None, None, "cn01")]
    for r in rows:
        c.execute(f"INSERT INTO jobs VALUES ({','.join('?' * (len(r) + with_sent))})",
                  r + ((f"2026-12-19T09:5{r[0][-1]}:00",) if with_sent else ()))
    c.commit()
    c.close()
    return str(db)


def test_a_nodes_ended_jobs_carry_when_they_were_sent(tmp_path):
    from nomad.diag.node import get_recent_jobs
    jobs = get_recent_jobs(_db(tmp_path), "c1", "cn01")
    assert [j["job_id"] for j in jobs] == ["102", "101"]                    # ended only, newest first
    assert jobs[1]["submit_time"] == "2026-12-19T09:51:00"
    (tmp_path / "old").mkdir()
    old = get_recent_jobs(_db(tmp_path / "old", with_sent=False), "c1", "cn01")   # an older collector's table
    assert [j["job_id"] for j in old] == ["102", "101"] and "submit_time" not in old[0]


def test_ones_own_ended_job_keeps_it_and_others_lose_everything():
    pytest.importorskip("fastapi")
    from nomad.console.app.api.routes import nodes
    d = {"node_name": "cn01", "cluster": "c1", "running_jobs": [],
         "recent_jobs": [{"job_id": "101", "user_name": "kim", "state": "COMPLETED", "submit_time": "t0",
                          "end_time": "t1", "runtime_seconds": 60, "job_name": "a"},
                         {"job_id": "102", "user_name": "ann", "state": "FAILED", "submit_time": "t2",
                          "end_time": "t3", "runtime_seconds": 30, "job_name": "b"}]}
    out = nodes.for_viewer(d, {"kim"})
    mine, other = out["recent_jobs"]
    assert mine["submit_time"] == "t0" and mine["job_id"] == "101"
    assert other == {"state": "FAILED", "end_time": "t3", "runtime_seconds": 30, "other": True}


def test_the_panel_opens_jobs_below_their_rows():
    panel = (PAGES / "components" / "NodeDetail.jsx").read_text()
    assert "import { JobDetail } from '@/pages/EduExplainPage'" in panel
    assert "opensAs(j, { ended: true })" in panel and "<QueueJob j={j} />" in panel
    assert "aria-expanded" in panel and "InlineDetail" in panel
    helper = (PAGES / "lib" / "nodeJobs.js").read_text()
    assert "return ended ? null : 'queue'" in helper                         # others' ended jobs don't open


def test_the_panels_route_gives_when_each_job_was_sent(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    import sys
    sys.path.insert(0, str(ROOT / "tests" / "console"))
    import test_console_fix120 as F
    client, who, _ = F.world.__wrapped__(tmp_path, monkeypatch)
    who["v"] = {"username": "kim", "role": "viewer"}
    d = F._panel(client)[0]["diag"]
    own = [j for j in d["running_jobs"] if not j.get("other")]
    other = [j for j in d["running_jobs"] if j.get("other")]
    assert own[0]["submit_time"] and other[0]["submit_time"]                # squeue shows it to anyone
    assert all(j["submit_time"] for j in d["recent_jobs"])                  # kim's own ended jobs
    who["v"] = {"username": "olive", "role": "operator"}
    d = F._panel(client)[0]["diag"]
    assert all(j.get("submit_time") for j in d["recent_jobs"])
