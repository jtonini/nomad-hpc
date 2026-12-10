# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""What has happened in the demo (1.73.0): the records the Console's pages
read besides the clusters' readings, written through each feature's own
code, as nomad itself would have written them.

    licences        nomad.licenses.store: one ending soon, one not renewed,
                    one ended, one that never ends, one that couldn't be read;
                    and whether Q-Chem runs on the Grace Lab's workstations
                    (nomad.license_tries.store)
    policy watch    what the watch found on the login and compute nodes
                    (the collector's own tables)
    maintenance     a window coming tomorrow (nomad.maintenance.declare)
    help requests   three, answered or not (nomad.help_requests)
    lab check       this term's check of the Grace Lab, half answered
                    (nomad.lab_check)
    activity        the Console's log: sign-ins, a role changed, a view as
    databases       the database's own readings over two weeks (nomad.db_health)

It runs in the environment the demo's Console runs in (its HOME, its
nomad.toml, its database: nomad.demo.console_demo_env), so every record is
where the Console looks for it, by the same code that finds it:

    python -m nomad.demo_world DIR

`nomad demo` runs it when it makes a demo. Everyone in it is made up, and
every address ends in .example, which no mail is ever delivered to.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from nomad.demo_cast import LAB_GROUP, LAB_WORKSTATIONS, NAMES, SITE


def _now_of(conn) -> datetime:
    """The demo's "now": when it was made (demo_info), so what happened
    lines up with its readings."""
    try:
        row = conn.execute("SELECT value FROM demo_info WHERE key = 'made_at'").fetchone()
        return datetime.fromisoformat(row[0]).replace(microsecond=0)
    except (sqlite3.Error, TypeError, ValueError):
        return datetime.now().replace(microsecond=0)


class _clock:
    """A module's own clock set to a moment of the demo's past while its
    functions keep a record (they stamp with _now())."""

    def __init__(self, module, when: datetime):
        self.module, self.when = module, when

    def __enter__(self):
        self.was = self.module._now
        when = self.when
        self.module._now = lambda: when.isoformat(timespec="seconds")
        return self

    def __exit__(self, *exc):
        self.module._now = self.was
        return False


# -- licences ---------------------------------------------------------------------------------

def licences(conn, now: datetime) -> int:
    from nomad import licenses as L
    day = now.date()

    def on(days: int) -> str:
        return (day + timedelta(days=days)).isoformat()

    items = [
        L.Item(name="Posit Workbench", kind="posit", about="RStudio for the classes and the labs"),
        L.Item(name="MATLAB", kind="flexlm", file="/opt/matlab/licenses/network.lic",
               about="campus licence, every department"),
        L.Item(name="Gurobi", kind="gurobi", file="/opt/gurobi/gurobi.lic", renew=False,
               about="the optimisation course's; the course has ended"),
        L.Item(name="Console certificate", kind="cert", host="console.demo.example",
               about="the Console's https certificate"),
        L.Item(name="Mathematica", kind="date", ends="never", about="perpetual licence, version 13"),
        L.Item(name="Q-Chem", kind="command", command=("qchem", "-v"), pattern=r"expires? (\S+)",
               about="the Grace Lab's"),
    ]
    readings = {
        "Posit Workbench": L.Reading(ends=on(18), detail="Posit Workbench, 2 named users per seat, 50 seats"),
        "MATLAB": L.Reading(ends=on(240), detail="INCREMENT MATLAB ... 31-jul"),
        "Gurobi": L.Reading(ends=on(40), detail="academic site licence"),
        "Console certificate": L.Reading(ends=on(-3), detail="CN=console.demo.example"),
        "Mathematica": L.Reading(never=True, detail="perpetual"),
        "Q-Chem": L.Reading(problem="no answer in 60 s"),
    }
    # Posit is read on the RStudio server; the rest on the login node.
    L.store(conn, items, {"Posit Workbench": readings["Posit Workbench"]}, now=now - timedelta(hours=2),
            host="rstudio-server")
    rest = {k: v for k, v in readings.items() if k != "Posit Workbench"}
    L.store(conn, items, rest, now=now - timedelta(hours=1), host="login-node-01")
    conn.commit()
    return len(items)


def license_tries(conn, now: datetime) -> int:
    """Whether Q-Chem runs on the lab's workstations: on one, and on the
    other not (its licence doesn't list it)."""
    from nomad import license_tries as T
    rows = {
        LAB_WORKSTATIONS[0]: [{"program": "qchem", "install": "/opt/qchem/6.2", "version": "6.2",
                               "result": "runs", "reason": "", "seconds": 14}],
        LAB_WORKSTATIONS[1]: [{"program": "qchem", "install": "/opt/qchem/6.2", "version": "6.2",
                               "result": "license",
                               "reason": "the licence doesn't list this machine", "seconds": 3}],
    }
    results = [{"machine": m, "reached": True, "note": "", "rows": r} for m, r in rows.items()]
    T.store(conn, results, [SimpleNamespace(name="qchem")], now=now - timedelta(hours=5))
    return sum(len(r) for r in rows.values())


# -- the policy watch ---------------------------------------------------------------------------

def policy_watch(conn, now: datetime) -> int:
    """What the watch found, as its collector keeps it: a VS Code tunnel
    on the login node, an ssh reverse forward from a compute node, heavy
    use of the login node, jobs failing within seconds, and an AI agent
    (only listed)."""
    from nomad.collectors.policy_watch import SEVERITY, ensure_schema
    ensure_schema(conn)

    def at(**kw) -> str:
        return (now - timedelta(**kw)).isoformat(timespec="seconds")

    hosts = ["login-node-01", "login-node-02"] + [f"node0{i}" for i in range(1, 9)] + ["gpu01", "gpu02"]
    for k in range(6, 0, -1):                       # a sweep every ten minutes, the last ones
        when = at(minutes=10 * k)
        conn.execute("INSERT INTO policy_watch_sweeps (timestamp, asked, answered) VALUES (?, ?, ?)",
                     (when, len(hosts), len(hosts)))
    for h in hosts:
        login = h.startswith("login")
        conn.execute("INSERT INTO policy_watch_hosts (timestamp, host, role, answered, processes, others, "
                     "others_readable, hidepid, listener_programs, error) VALUES (?, ?, ?, 1, ?, ?, ?, 0, ?, NULL)",
                     (at(minutes=10), h, "login" if login else "compute", 420 if login else 160,
                      310 if login else 40, 310 if login else 40, 3 if login else 1))
    # (host, role, person, uid, kind, program, detail, reach, verified, note, first seen, sweeps)
    found = [
        ("login-node-01", "login", "frank", 2006, "code_tunnel", "code", "tunnel to vscode.dev", "outside", 0,
         "1 connection outside", at(days=2, hours=3), 290),
        ("node02", "compute", "diana", 2004, "ssh_reverse", "ssh", "-R 8888:localhost:8888 to a campus host",
         "campus", 0, "1 connection on campus", at(hours=9), 52),
        ("login-node-02", "login", "eve", 2005, "heavy", "python3", "12 cores for 3 h on the login node",
         None, None, None, at(hours=4), 22),
        ("login-node-01", "login", "bob", 2002, "fail_fast", "sbatch", "18 jobs failed within 10 s in an hour",
         None, None, None, at(hours=6), 8),
        ("gpu01", "compute", "alice", 2001, "agent", "agent", "an AI coding agent in her job", None, None, None,
         at(days=1), 140),
    ]
    for host, role, person, uid, kind, prog, detail, reach, verified, note, first, sweeps in found:
        conn.execute("INSERT INTO policy_findings (host, role, username, uid, kind, program, detail, reach, "
                     "verified, note, procs, away, first_seen, last_seen, sweeps, severity) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, 0, ?, ?, ?, ?)",
                     (host, role, person, uid, kind, prog, detail, reach, verified, note, first,
                      at(minutes=10), sweeps, SEVERITY.get(kind, "warning")))
    conn.commit()
    return len(found)


# -- maintenance --------------------------------------------------------------------------------

def maintenance(config: dict, now: datetime) -> int:
    """Tomorrow morning: updates on the demo cluster, declared yesterday."""
    from nomad import maintenance as M
    start = (now + timedelta(days=1)).replace(hour=7, minute=0, second=0)
    M.declare(SITE, start + timedelta(hours=6), "Operating system updates, and new firmware on the GPU nodes",
              start=start, by="adam", config=config, now=now - timedelta(days=1))
    return 1


# -- help requests --------------------------------------------------------------------------------

def _records_path(config: dict) -> Path:
    """lab_check.db, where the Console keeps help requests and the lab
    check (as the help and lab check pages find it)."""
    from nomad import lab_check as L
    from nomad.config import find_config
    return L.db_path(L.settings(config), find_config())


def _records(path: Path):
    """The records, made by this account (the one the demo's Console runs
    as), readable by it only, as nomad makes them."""
    from nomad import help_requests as H
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(mode=0o600)
    return H.open_records(path, write=True)


def help_requests(config: dict, now: datetime) -> int:
    from nomad import help_requests as H
    s = H.settings(config)
    rec = _records(_records_path(config))
    try:
        with _clock(H, now - timedelta(days=3, hours=2)):
            a = H.ask(rec, "alice", "genome_align waits for days on highmem",
                      "My genome_align jobs on highmem have waited since Monday. Is something wrong with the "
                      "partition, or should I ask for less memory?", about="job", site=SITE, s=s)
        with _clock(H, now - timedelta(days=2, hours=20)):
            H.say(rec, a["number"], "olive", "staff",
                  "Nothing is wrong: both big-memory nodes are busy with two long jobs. Your jobs ask for "
                  "400 GB; the last ten used at most 180 GB. Ask for 200 GB and they can start sooner.", s=s)
        with _clock(H, now - timedelta(days=2, hours=18)):
            H.say(rec, a["number"], "alice", "person", "Thanks, I'll try 200 GB.", s=s)
        with _clock(H, now - timedelta(days=2, hours=17)):
            H.set_state(rec, a["number"], "olive", "closed", s=s)
        with _clock(H, now - timedelta(hours=26)):
            b = H.ask(rec, "bob", "Out of memory in assignment 3",
                      "My assignment3 job ends with OUT_OF_MEMORY after a few minutes. How much memory should "
                      "I ask for?", about="job", site=SITE, s=s)
        with _clock(H, now - timedelta(hours=22)):
            H.say(rec, b["number"], "olive", "note", "Course job: check with henry before changing limits.", s=s)
            H.say(rec, b["number"], "olive", "staff",
                  "Your job used all of the 4 GB it asked for. Ask for 16 GB (--mem=16G); My activity shows "
                  "each job's peak memory after it ends.", s=s)
        with _clock(H, now - timedelta(hours=3)):
            H.ask(rec, "grace", "Space on the lab's NAS",
                  "nas-02 is filling up. Can we see who holds what, and is there room for 2 TB more?",
                  about="storage", s=s)
    finally:
        rec.close()
    return 3


# -- the lab check --------------------------------------------------------------------------------

def lab_check(conn, config: dict, now: datetime) -> int:
    """This term's check of the Grace Lab: grace has said two of her
    people are still in the lab, and that kim and omar have left (keep
    their data for the lab): staff's to-do has "take kim out" and "take
    omar out" (1.77.0: Take out buttons, one at a time or both at once);
    the rest is still to answer."""
    from nomad import lab_check as L
    s = L.settings(config)
    rnd = L.round_of(s, now.date())
    if rnd is None:
        return 0
    labs = L.labs(conn, config, s=s, now=now, only={LAB_GROUP})
    if not labs:
        return 0
    lab = labs[0]
    rec = _records(_records_path(config))
    n = 0
    try:
        with _clock(L, now - timedelta(days=2)):
            for netid, answer in (("alice", "here"), ("eve", "here"), ("kim", "left"), ("omar", "left")):
                try:
                    L.record(rec, rnd, lab, netid, answer, by="grace", as_role="pi",
                             **({"data": "keep", "note": "Graduated in December."} if answer == "left" else {}))
                    n += 1
                except L.CheckError:
                    pass
    finally:
        rec.close()
    return n


# -- account requests (1.76.0) --------------------------------------------------------------------

def account_asks(conn, config: dict, now: datetime) -> int:
    """Jack asked yesterday for an account on the demo cluster, naming the
    Grace Lab: it waits for Grace, on My lab. (Ivy has none yet: she asks.)"""
    from nomad import account_requests as A
    s = A.settings(config)
    if not s.enabled or not s.people_ask:
        return 0
    sites = list(s.sites) or A.sites_with_nodes(conn, now=now)
    if SITE not in sites:
        return 0
    path = _records_path(config)
    _records(path).close()
    rec = A.open_records(path, write=True)
    try:
        with _clock(A, now - timedelta(days=1)):
            A.ask_own(rec, "jack", NAMES["jack"], LAB_GROUP, [SITE], s, allowed_sites=sites,
                      note="Summer research with the Grace Lab: protein folding runs, until August.",
                      now=now - timedelta(days=1))
        # Grace asked for Leo's and Mia's accounts this morning: research computing's
        # to make (Make it, one at a time, or Make them for both).
        with _clock(A, now - timedelta(hours=3)):
            A.ask(rec, LAB_GROUP, [{"netid": n, "name": NAMES[n]} for n in ("leo", "mia")], [SITE], s, by="grace",
                  as_role="pi", note="Two new lab members from January.", allowed_sites=sites)
    except A.RequestError:
        return 0
    finally:
        rec.close()
    return 2


# -- the Console's activity log ---------------------------------------------------------------------

def activity(now: datetime) -> int:
    """The last week's sign-ins and changes, as the Console logs them."""
    try:
        from nomad.console.app.models.activity import DB_PATH, SCHEMA
    except ImportError:                           # no Console here: nothing to log
        return 0
    base = now.astimezone(timezone.utc)           # the log keeps UTC, as SQLite's CURRENT_TIMESTAMP

    def at(**kw) -> str:
        return (base - timedelta(**kw)).strftime("%Y-%m-%d %H:%M:%S")

    rows = [
        (at(days=6, hours=5), "adam", "login", "auth", {"method": "password"}),
        (at(days=6, hours=5), "adam", "role_change", "olive", {"from": "viewer", "to": "operator"}),
        (at(days=5, hours=2), "olive", "login", "auth", {"method": "sso"}),
        (at(days=4, hours=8), "grace", "login", "auth", {"method": "sso"}),
        (at(days=4, hours=7), "grace", "lab_assistant", LAB_GROUP, {"added": "eve"}),
        (at(days=3, hours=3), "alice", "login", "auth", {"method": "sso"}),
        (at(days=2, hours=20), "olive", "login", "auth", {"method": "sso"}),
        (at(days=2, hours=1), "bob", "login_failed", "auth", {"method": "password", "why": "wrong password"}),
        (at(days=2), "bob", "login", "auth", {"method": "sso"}),
        (at(days=1, hours=4), "bob", "notices_email", "bob", {"on": True}),
        (at(days=1, hours=2), "henry", "login", "auth", {"method": "sso"}),
        (at(hours=20), "olive", "view_as", "bob", {"read_only": True}),
        (at(hours=5), "grace", "login", "auth", {"method": "sso"}),
    ]
    path = Path(DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(path)
    try:
        c.executescript(SCHEMA)
        c.executemany("INSERT INTO activity_log (timestamp, user, action, target, details) VALUES (?, ?, ?, ?, ?)",
                      [(t, u, a, tg, json.dumps(d)) for t, u, a, tg, d in rows])
        c.commit()
    finally:
        c.close()
    return len(rows)


# -- the database's own readings ---------------------------------------------------------------------

def databases(conn, db_path: Path, now: datetime) -> int:
    """nomad's readings of its database, daily for two weeks, as `nomad
    collect` keeps them (the demo's file, under the name a site's has)."""
    from nomad import db_health as D
    D.ensure(conn)
    conn.commit()
    reading = D.measure(db_path)
    shown = "/var/lib/nomad/nomad.db"
    n = 0
    for k in range(14, -1, -1):
        share = 1 - 0.02 * k                       # it grew about 2% a day
        r = dict(reading, path=shown, bytes=int(reading["bytes"] * share),
                 tables=[dict(t, max_rowid=int((t["max_rowid"] or 0) * share) or t["max_rowid"])
                         for t in reading["tables"]])
        D.record(conn, r, "site", now - timedelta(days=k, hours=1))
        n += 1
    conn.commit()
    return n


# -- all of it ------------------------------------------------------------------------------------------

def _start_afresh(where: Path, config: dict) -> list:
    """A demo made again starts its records afresh: this module's files,
    and only in the demo's own folder."""
    from nomad import maintenance as M
    paths = [_records_path(config), M.state_path(config)]
    try:
        from nomad.console.app.models.activity import DB_PATH
        paths.append(Path(DB_PATH))
    except ImportError:
        pass
    gone = []
    for p in paths:
        p = Path(p).resolve()
        if where not in p.parents:
            continue
        for x in ("", "-wal", "-shm", "-journal", ".lock"):
            f = Path(f"{p}{x}")
            if f.is_file() and not f.is_symlink():
                f.unlink()
                gone.append(f.name)
    return gone


def run(where) -> dict:
    """Everything above, in the demo in WHERE; run in the Console's
    environment (see the module's docstring). The database is
    NOMAD_CONSOLE_COMBINED_DB: the demo's, or the one being built beside it."""
    from nomad.config import load_config
    where = Path(where).expanduser().resolve()
    db = Path(os.environ.get("NOMAD_CONSOLE_COMBINED_DB") or where / "nomad_demo.db").resolve()
    if db not in (where / "nomad_demo.db", where / ".nomad_demo.db.building") or Path.home().resolve() != where:
        raise SystemExit("run in the demo's environment: HOME and NOMAD_CONSOLE_COMBINED_DB the demo's "
                         "(nomad.demo.console_demo_env)")
    config = load_config() or {}
    _start_afresh(where, config)
    conn = sqlite3.connect(db)
    try:
        now = _now_of(conn)
        done = {"licences": licences(conn, now), "license_tries": license_tries(conn, now),
                "policy_watch": policy_watch(conn, now), "maintenance": maintenance(config, now),
                "help_requests": help_requests(config, now), "lab_check": lab_check(conn, config, now),
                "account_asks": account_asks(conn, config, now),
                "activity": activity(now), "databases": databases(conn, db, now)}
    finally:
        conn.close()
    return done


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("python -m nomad.demo_world DIR   (in the demo's environment)")
    print(json.dumps(run(sys.argv[1])))
