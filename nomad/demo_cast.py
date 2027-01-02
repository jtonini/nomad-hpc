# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""The demo's cast (1.17.4): one person for each way the Console is seen.

`nomad demo --console DIR` makes a demo the Console can run on: the demo
cluster's data in DIR/nomad_demo.db, with these people in it, and the
nomad.toml (DIR/.config/nomad/nomad.toml) that makes each of them what they
are -- the PI's lab, the instructor's course, staff roles. Started with
HOME=DIR and NOMAD_CONSOLE_DEMO=1, the Console signs anyone in as one of
them from its sign-in page, with no password: for trying it, tutorials and
screenshots. Nothing here is a real person.

    student             bob     takes CS 101; his own jobs, some running now
    research assistant  eve     Grace's lab's research assistant: sees it as
                                its PI does, but for Grace's own work
    PI                  grace   leads the Grace Lab (group grace$): alice,
                                charlie and eve
    instructor          henry   teaches CS 101 this term
    operator            olive   runs the systems: sees everything, changes
                                no settings
    admin               adam    everything, settings included

The database says it is a demo (table demo_info, with the cast in it): the
Console offers its sign-in picker only on such a database.
"""
from __future__ import annotations

import json
import random
import sqlite3
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

DEMO_INFO = "demo_info"
LAB_GROUP = "grace$"
LAB_NAME = "Grace Lab"
LAB_MEMBERS = ("alice", "charlie", "eve", "grace", "kim", "omar")   # kim and omar have left: Grace says so
COURSE = "cs101"
COURSE_NAME = "Introduction to Computing"
FACULTY_GROUP = "faculty"
FACULTY = ("grace", "henry")
SITE = "demo-cluster"
# The Grace Lab's own workstations, and the computing center (1.73.0).
LAB_WORKSTATIONS = ("chem-ws03", "chem-ws04")
SUPPORT = "research-computing@demo.example"
TEAM = "Demo Research Computing"
# A node out of service now, and why (1.73.0).
DRAINED = ("node03", "bad memory module: a new one is on its way")
# The Grace Lab's condo (1.83.0): two nodes it bought, in a partition of its
# own, lent to everyone else through the guest partition when it doesn't use
# them (report.toml says whose it is: write_report_toml).
CONDO = ("grace", ("node05", "node06"))
GUEST_PARTITION = "condo"
# The group each person's jobs run under (jobs.group_name, 1.73.0).
JOB_GROUPS = {"alice": LAB_GROUP, "charlie": LAB_GROUP, "eve": LAB_GROUP, "grace": LAB_GROUP,
              "bob": COURSE, "henry": COURSE, "diana": "physics-lab", "frank": "physics-lab",
              "rosa": "biochem-lab", "tara": "biochem-lab", "sam": "data-science", "umar": "data-science"}
# The demo's nomad.toml begins so: the only one `nomad demo --console` replaces.
TOML_MARK = "# nomad.toml for the Console's demo (nomad demo --console): made-up people."


@dataclass(frozen=True)
class Person:
    user: str
    label: str          # what they are, as the sign-in picker says it
    about: str          # one line on what they see
    role: str           # the Console's role: viewer, operator or admin


CAST = (
    Person("bob", "Student", "Takes CS 101. Sees his own jobs, some running now.", "viewer"),
    Person("eve", "Research assistant",
           "The Grace Lab's research assistant: sees its members, one by one, but not Grace's own work.",
           "viewer"),
    Person("grace", "PI", "Leads the Grace Lab: sees its members, one by one, and its work.", "viewer"),
    Person("henry", "Instructor", "Teaches CS 101 this term: sees his class.", "viewer"),
    Person("ivy", "New student", "No account on the cluster yet: asks for one, and Grace approves it.", "viewer"),
    Person("olive", "Operator", "Runs the systems: sees everything, changes no settings.", "operator"),
    Person("adam", "Admin", "Everything, settings included.", "admin"),
)


# Everyone's full name (1.76.0): the demo's directory, as a list in its
# nomad.toml (there is no campus directory to ask). jack is no one to sign
# in as: he asked for an account yesterday, and Grace has yet to decide.
NAMES = {"adam": "Adam Reyes", "alice": "Alice Moreau", "bob": "Bob Hughes", "charlie": "Charlie Okafor",
         "diana": "Diana Cruz", "eve": "Eve Lindqvist", "frank": "Frank Weber", "grace": "Grace Ames",
         "henry": "Henry Park", "ivy": "Ivy Novak", "jack": "Jack Ortiz", "kim": "Kim Ito", "olive": "Olive Grant",
         "leo": "Leo Marsh", "mia": "Mia Santos", "omar": "Omar Haddad",
         # Other departments' people on the cluster (1.83.0).
         "rosa": "Rosa Lima", "sam": "Sam Becker", "tara": "Tara Nolan", "umar": "Umar Khan"}
# Their groups: two people each, as a lab's or a programme's are.
OTHERS = {"rosa": "biochem-lab", "tara": "biochem-lab", "sam": "data-science", "umar": "data-science"}


def cast_dicts() -> list[dict]:
    return [asdict(p) for p in CAST]


def term_start(now: datetime) -> str:
    """This demo term's first day: three weeks ago."""
    return (now - timedelta(days=21)).strftime("%Y-%m-%d")


# The demo's policy documents (1.73.0): files in its folder, which Help >
# Policies serves. (file name, title, what it covers, the text)
POLICIES = (
    ("usage-policy.md", "Research computing usage policy", "who may use the clusters, and for what",
     "# Research computing usage policy\n\nA made-up policy for nomad's demo.\n\n"
     "- The clusters are for research and teaching at Demo University.\n"
     "- Run work in jobs, not on the login nodes: they are for editing files and sending jobs.\n"
     "- An account is personal: don't share it, or your password.\n"
     "- Tunnels and services open to the network need research computing's yes first.\n"),
    ("storage-policy.md", "Data storage and retention", "what is kept where, and for how long",
     "# Data storage and retention\n\nA made-up policy for nomad's demo.\n\n"
     "- $HOME (nas-01): 100 GB each, backed up nightly.\n"
     "- Lab storage (nas-02, and the archive nas-03): the lab's own; its PI decides what stays.\n"
     "- Scratch: not backed up; files not used in 60 days are removed.\n"),
)


def write_policies(where) -> list[Path]:
    """The policy documents in WHERE/policies (readable by anyone, as Help >
    Policies wants them)."""
    folder = Path(where) / "policies"
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o755)
    out = []
    for name, _title, _about, text in POLICIES:
        f = folder / name
        f.write_text(text, encoding="utf-8")
        f.chmod(0o644)
        out.append(f)
    return out


def demo_toml(now: datetime | None = None, where=None) -> str:
    """nomad.toml for the cast: staff roles, the PI's lab, the instructor's
    course (docs/config.md, Console access and Courses); and (1.73.0) the
    computing center's support address, licences, policies (files in
    WHERE/policies) and the lab check."""
    now = now or datetime.now()
    admins = [p.user for p in CAST if p.role == "admin"]
    operators = [p.user for p in CAST if p.role == "operator"]
    policies = "".join(
        f"""
[[console.policies]]
title = {json.dumps(title)}
file = {json.dumps(str(Path(where).resolve() / "policies" / name))}
about = {json.dumps(about)}
updated = "{(now - timedelta(days=60)).strftime('%Y-%m-%d')}"
""" for name, title, about, _t in POLICIES) if where is not None else ""
    opens = sorted({term_start(now)[5:], (now + timedelta(days=130)).strftime("%m-%d")})
    return f"""{TOML_MARK}

[cluster]
name = "{SITE}"

[general]
cluster_name = "{SITE}"            # what the Console's pages call the demo cluster

[console.roles]
admin = {json.dumps(admins)}
operator = {json.dumps(operators)}

[console.labs]
group_pattern = "{{netid}}$"           # grace leads grace$

[console.labs.resources."{LAB_GROUP}"]
name = "{LAB_NAME}"
storage = ["{STORAGE_LAB[0]}", "{STORAGE_ARCHIVE[0]}"]   # the lab's own storage servers (1.95.0: two)
workstations = {json.dumps(list(LAB_WORKSTATIONS))}   # and its own workstations (1.73.0)

# Each term the PI says who is still in the lab (the lab check, 1.73.0).
[console.labs.check]
opens = {json.dumps(opens)}
names = {{ grace = "Grace Ames" }}             # how its emails greet the PI

[console.storage."{STORAGE_HOME[0]}"]
note = "everyone's $HOME"

# The same folders in more than one place (nomad 1.90.0): the cluster's
# scratch has no backup of its own, so one copy of a folder of it elsewhere
# is that folder's backup.
[console.storage_copies]
no_backup = ["{SITE}"]
# Check it yourself (1.93.0): the cluster shows its scratch and everyone's
# $HOME at their own paths; the lab's machines' mounts say the rest.
seen_on = {{ "{SITE}" = ["{SITE}"], "{STORAGE_HOME[0]}" = ["{SITE}"] }}

[console.storage."{STORAGE_SCRATCH[0]}"]
note = "the cluster's scratch"

# What each machine is, shown beside its name (nomad 1.17.7)
[console.machines."{SITE}"]
note = "the demo's cluster"

[console.machines."{STORAGE_LAB[0]}"]
note = "the Grace Lab's NAS"

[console.machines."{STORAGE_ARCHIVE[0]}"]
note = "the Grace Lab's archive NAS"

[console.machines."login-node-01"]
note = "a login node: for editing and submitting jobs, not for running them"

[console.labs.assistants]
"{LAB_GROUP}" = ["eve"]                # sees the lab as its PI does (nomad 1.17.5)

[console.courses]
sources = ["groups"]
pattern = "^[a-z]{{2,6}}[0-9]{{3}}[a-z]?$"
faculty_group = "{FACULTY_GROUP}"
term_start = "{term_start(now)}"
names = true

[console.courses.groups."{COURSE}"]
name = "{COURSE_NAME}"
instructors = ["henry"]

# The computing center (1.73.0): its name and address (.example: no mail
# is ever delivered there), for Ask for help, Report Issue and licences.
[support]
email = "{SUPPORT}"
team = "{TEAM}"
institution = "Demo University"
user_email_domain = "demo.example"

[licenses]
to = ["{SUPPORT}"]

# The demo's directory: a list (1.76.0), so nomad can say who each person is.
[directory]
people = {{ {", ".join(f'{k} = "{v}"' for k, v in sorted(NAMES.items()))} }}

# People ask for their own account; their PI approves it first (1.76.0).
[console.labs.accounts]
people_ask = true
notify = ["{SUPPORT}"]
welcome = "https://hpc.demo.example/start"

# The commands the buttons run (1.77.0): Make it, Take out. The demo runs
# nothing: it shows what would run, and where.
[console.labs.accounts.run.{SITE}]
machine = "{SITE}"
folder = "/usr/local/sw/addusers"
make = ["python3", "addusers.py", "-f", "{{pi}}", "-i", "{{netid}}", "--do-it"]
make_preview = ["python3", "addusers.py", "-f", "{{pi}}", "-i", "{{netid}}"]
remove = ["sudo", "/usr/sbin/gpasswd", "-d", "{{netid}}", "{{group}}"]
remove_preview = ["id", "-nG", "{{netid}}"]
{policies}"""


# The cast's jobs now (what squeue would show), and others' beside them so
# the nodes are busy as a cluster is: (user, partition, node, state, name,
# cores, memory GB, GPUs, limit h, sent this long ago, started this long ago,
# why it waits). The demo's other jobs are planned around these
# (nomad.demo_schedule).
NOW_JOBS = (
    ("bob", "compute", "node02", "RUNNING", "assignment3", 4, 16, 0, 4, timedelta(hours=2, minutes=10),
     timedelta(hours=2), None),
    ("bob", "compute", None, "PENDING", "assignment3-big", 32, 128, 0, 8, timedelta(minutes=25), None, "Priority"),
    ("eve", "gpu", "gpu02", "RUNNING", "train_unet", 8, 64, 2, 24, timedelta(hours=6), timedelta(hours=5), None),
    ("alice", "highmem", None, "PENDING", "genome_align", 32, 400, 0, 48, timedelta(hours=1), None, "Resources"),
    # Grace's own work, on the lab's own nodes.
    ("grace", CONDO[0], CONDO[1][0], "RUNNING", "md_prod_rep3", 16, 32, 0, 12, timedelta(hours=3),
     timedelta(hours=3), None),
    # alice's 400 GB waits because the big-memory nodes are full.
    ("diana", "highmem", "node07", "RUNNING", "genome_align", 48, 420, 0, 72, timedelta(hours=20),
     timedelta(hours=19), None),
    ("frank", "highmem", "node08", "RUNNING", "md_sim_big", 40, 380, 0, 48, timedelta(hours=9), timedelta(hours=8),
     None),
    ("charlie", "compute", "node04", "RUNNING", "relax_Fe2O3", 24, 96, 0, 24, timedelta(hours=4), timedelta(hours=4),
     None),
    # One that will never start: the job it waits for failed (My lab's
    # Needs attention, 1.17.6).
    ("charlie", "compute", None, "PENDING", "post_process", 4, 16, 0, 4, timedelta(days=2, hours=3), None,
     "DependencyNeverSatisfied"),
    ("frank", "gpu", "gpu01", "RUNNING", "inference", 8, 48, 1, 8, timedelta(hours=1, minutes=30),
     timedelta(hours=1, minutes=20), None),
)


REPORT_MARK = "# report.toml for the Console's demo (nomad demo --console): made-up people."


def report_toml(where=None) -> str:
    """report.toml for the demo (1.83.0): the Grace Lab's condo on the demo
    cluster (its own nodes, lent to everyone through the guest partition),
    confirmed, so its pages show the lab's own nodes apart from the shared
    ones. Reports, if anyone makes them, go in WHERE/reports."""
    lab, nodes = CONDO
    out = f"\nout_dir = {json.dumps(str(Path(where).resolve() / 'reports'))}" if where is not None else ""
    return f"""{REPORT_MARK}

[report.labs]
institution = "{TEAM}"
contact = "Questions: {SUPPORT}"
mail_domain = "demo.example"{out}

# The demo's database is a site's own: the cluster report.toml calls this-cluster.
[report.clusters.this-cluster]
label = "{SITE}"
guest_partitions = ["{GUEST_PARTITION}"]

[report.clusters.this-cluster.condos.{lab}]
owner = "{lab}"
partition = "{lab}"
nodes = {json.dumps(",".join(nodes))}
members = "group:{LAB_GROUP}"
label = "{LAB_NAME}'s nodes"
confirmed = true
"""


def _room(conn, node: str, start: datetime, end: datetime, need: tuple, skip: str, caps: dict) -> bool:
    """Whether NODE has room for NEED (cpus, memory MB, GPUs) from START to
    END beside the jobs it holds then (1.86.0): a job moved back in time
    lands only where the node could have run it."""
    cap = caps.get(node)
    if cap is None:
        return True
    events = []
    for s_, e_, c, m, g in conn.execute(
            "SELECT start_time, end_time, req_cpus, req_mem_mb, req_gpus FROM jobs "
            "WHERE node_list = ? AND job_id != ? AND start_time IS NOT NULL", (node, skip)):
        try:
            s_t = datetime.fromisoformat(s_)
            e_t = datetime.fromisoformat(e_) if e_ else end
        except (TypeError, ValueError):
            continue
        if s_t < end and e_t > start:
            n = (c or 0, m or 0, g or 0)
            events += [(max(s_t, start), 1, n), (min(e_t, end), 0, n)]
    used = list(need)
    if any(u > k for u, k in zip(used, cap)):
        return False
    for _t, starts, n in sorted(events, key=lambda x: (x[0], x[1])):     # ends before starts at one moment
        used = [u + (x if starts else -x) for u, x in zip(used, n)]
        if any(u > k for u, k in zip(used, cap)):
            return False
    return True


def _columns(conn, table) -> set:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _after_readings(conn, tables: set, now: datetime) -> datetime:
    """The demo's "now": whole seconds, after every reading the generator
    and the stress scenarios wrote just before (so the cast's node reading
    is the latest one), and nothing after it. GPU samples, whose window ran
    to the generator's latest job end, stop at now."""
    if "gpu_stats" in tables and "timestamp" in _columns(conn, "gpu_stats"):
        conn.execute("DELETE FROM gpu_stats WHERE timestamp > ?", (now.isoformat(),))
    latest = now
    soon = now + timedelta(minutes=1)
    for table in sorted(tables):
        if "timestamp" not in _columns(conn, table):
            continue
        t = conn.execute(f'SELECT MAX(timestamp) FROM "{table}" WHERE timestamp <= ?',
                         (soon.isoformat(),)).fetchone()[0]
        try:
            t = datetime.fromisoformat(str(t)) if t else None
        except ValueError:
            continue
        if t and t.tzinfo is None and t > latest:
            latest = t
    whole = latest.replace(microsecond=0)
    return whole if whole >= latest else whole + timedelta(seconds=1)


def add_cast(db_path, now: datetime | None = None, seed: int | None = None, days: int = 7) -> dict:
    """Put the cast in a demo database: their groups (the lab, the faculty,
    CS 101), jobs of theirs running and waiting now (with others' running
    beside them), the nodes as those jobs hold them, and the demo_info
    table. Ended jobs that the generator let end after now are moved back
    within the last `days`. Returns what was done (counts)."""
    now = now or datetime.now()
    rnd = random.Random(seed)
    conn = sqlite3.connect(db_path)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        now = _after_readings(conn, tables, now)
        conn.execute("""CREATE TABLE IF NOT EXISTS group_membership (
            username TEXT, group_name TEXT, gid INTEGER, cluster TEXT,
            PRIMARY KEY (username, group_name, cluster))""")
        # One name for the demo cluster everywhere (its nodes and groups were "demo").
        for table in ("node_state", "nodes", "group_membership"):
            if table in tables | {"group_membership"} and "cluster" in _columns(conn, table):
                conn.execute(f"UPDATE OR REPLACE {table} SET cluster = ? WHERE cluster = 'demo'", (SITE,))
        groups = [(u, LAB_GROUP, 4001) for u in LAB_MEMBERS] + \
                 [(u, FACULTY_GROUP, 4002) for u in FACULTY] + [("henry", COURSE, 2001)] + \
                 [(u, "physics-lab", 3002) for u in ("diana", "frank")] + \
                 [(u, g, 5001 if g == "biochem-lab" else 5002) for u, g in sorted(OTHERS.items())]
        for user, group, gid in groups:
            conn.execute("INSERT OR REPLACE INTO group_membership (username, group_name, gid, cluster) "
                         "VALUES (?, ?, ?, ?)", (user, group, gid, SITE))

        # The demo's ended jobs end before now: the generator lets a long one
        # end in the future, which pages show as "ended 0 m ago". Each is
        # moved back whole to end at a moment anywhere in the window (one
        # longer than the window, just before now), its accounting with it:
        # a moment when its node had room for it beside the jobs it held
        # then (1.86.0; before, it could land on a full node). One that fits
        # nowhere is left out.
        shifted = dropped = 0
        window = timedelta(days=days)
        acct = "job_accounting" in tables and {"job_id", "cluster", "submit_time"} <= _columns(conn, "job_accounting")
        from nomad.demo_schedule import layout
        caps = {n["name"]: (n["cores"], n["memory_gb"] * 1024, n["gpus"]) for n in layout()}
        again = random.Random(f"{seed}:room")     # the next tries: the rest of the cast draws as before
        # Nor at a second another job starts (1.87.0: two would hit the same time limit together).
        taken = {r[0][:19] for r in conn.execute("SELECT start_time FROM jobs WHERE start_time IS NOT NULL")}
        for jid, site, sub, start, end, node, c, m, g in conn.execute(
                "SELECT job_id, cluster, submit_time, start_time, end_time, node_list, req_cpus, req_mem_mb, "
                "req_gpus FROM jobs WHERE end_time > ?", (now.isoformat(),)).fetchall():
            try:
                t_sub, t_end = datetime.fromisoformat(sub), datetime.fromisoformat(end)
            except (TypeError, ValueError):
                continue
            room = window - (t_end - t_sub) - timedelta(minutes=10)
            moved = None
            for n_try in range(60):
                pick = (rnd if n_try == 0 else again).random()
                lands = now - timedelta(minutes=10) - (room * pick if room > timedelta(0) else timedelta(0))
                back = t_end - lands
                there = [(datetime.fromisoformat(t) - back).isoformat() if t else t for t in (sub, start, end)]
                if not node or not there[1] or (
                        there[1][:19] not in taken
                        and _room(conn, node, datetime.fromisoformat(there[1]), datetime.fromisoformat(there[2]),
                                  (c or 0, m or 0, g or 0), jid, caps)):
                    moved = there
                    break
            if moved is None:
                conn.execute("DELETE FROM jobs WHERE job_id = ? AND cluster = ?", (jid, site))
                if acct:
                    conn.execute("DELETE FROM job_accounting WHERE job_id = ? AND cluster = ?", (jid, site))
                dropped += 1
                continue
            conn.execute("UPDATE jobs SET submit_time = ?, start_time = ?, end_time = ? "
                         "WHERE job_id = ? AND cluster = ?", (*moved, jid, site))
            if moved[1]:
                taken.discard((start or "")[:19])
                taken.add(moved[1][:19])
            if acct:
                conn.execute("UPDATE job_accounting SET submit_time = ? WHERE job_id = ? AND cluster = ?",
                             (moved[0], jid, site))
            shifted += 1

        # What squeue would show now: the waiting reason and nodes asked for.
        cols = _columns(conn, "jobs")
        for col, kind in (("pending_reason", "TEXT"), ("req_nodes", "INTEGER"), ("ready_since", "TEXT")):
            if col not in cols:
                conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {kind}")

        def at(ago):
            return (now - ago).isoformat(timespec="seconds") if ago is not None else None

        # The cast's jobs now (NOW_JOBS), numbered with the rest below.
        for n, (user, part, node, state, name, cpus, mem, gpus, hours, sub, start, reason) in enumerate(NOW_JOBS):
            conn.execute(
                "INSERT OR REPLACE INTO jobs (job_id, cluster, user_name, partition, node_list, job_name, state, "
                "submit_time, start_time, end_time, req_cpus, req_mem_mb, req_gpus, req_time_seconds, "
                "runtime_seconds, wait_time_seconds, pending_reason, req_nodes, ready_since) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, NULL, ?, ?, 1, ?)",
                (f"cast{n}", SITE, user, part, node, name, state, at(sub), at(start), cpus, mem * 1024, gpus,
                 hours * 3600, int((sub - start).total_seconds()) if start is not None else None,
                 reason, at(sub) if reason in ("Priority", "Resources") else None))
        # Others' jobs still waiting now: for their turn, or for room on the big nodes.
        conn.execute("UPDATE jobs SET pending_reason = CASE WHEN partition IN ('highmem', 'gpu') THEN 'Resources' "
                     "ELSE 'Priority' END, ready_since = submit_time, req_nodes = 1 "
                     "WHERE state = 'PENDING' AND pending_reason IS NULL")
        renumbered = _renumber(conn)

        # The group each job ran under, as Slurm records it (1.73.0): the
        # lab's, the course's, the physics lab's; the stress scenarios' ML
        # people share one. Pages that weigh groups against each other
        # (Dynamics) need it.
        if "group_name" in _columns(conn, "jobs"):
            for user, group in JOB_GROUPS.items():
                conn.execute("UPDATE jobs SET group_name = ? WHERE user_name = ? AND "
                             "(group_name IS NULL OR group_name = '')", (group, user))
            conn.execute("UPDATE jobs SET group_name = 'ml-group' WHERE (group_name IS NULL OR group_name = '') "
                         "AND (user_name GLOB 'gpuuser*' OR user_name GLOB 'mluser*')")

        # The nodes as nomad last read them, under the jobs' site name: what
        # the running jobs hold, and nothing else.
        nodes = 0
        if "node_state" in tables:
            from nomad.demo_schedule import layout
            held = {}
            for node, cpus, mem, gpus in conn.execute(
                    "SELECT node_list, SUM(req_cpus), SUM(req_mem_mb), SUM(req_gpus) FROM jobs "
                    "WHERE state = 'RUNNING' AND end_time IS NULL AND node_list IS NOT NULL GROUP BY node_list"):
                held[node] = (cpus or 0, mem or 0, gpus or 0)
            stamp = now.isoformat()
            ncols = _columns(conn, "node_state")
            for n in layout():
                cpus, mem, _gpus = held.get(n["name"], (0, 0, 0))
                cpus, total = min(cpus, n["cores"]), n["memory_gb"] * 1024
                mem = min(mem, total)
                state = "allocated" if cpus >= n["cores"] else "mixed" if cpus else "idle"
                reason, healthy = None, 1
                if n["name"] == DRAINED[0]:
                    # One node out of service now (1.73.0), as sinfo says it: draining
                    # while its last jobs run.
                    state, reason, healthy = "draining" if cpus else "drained", DRAINED[1], 0
                row = {"timestamp": stamp, "node_name": n["name"], "state": state, "cpus_total": n["cores"],
                       "cpus_alloc": cpus, "cpu_load": round(cpus * rnd.uniform(0.7, 1.0), 2),
                       "memory_total_mb": total, "memory_alloc_mb": mem,
                       # Jobs use part of what they hold; the system a little (as the readings before).
                       "memory_free_mb": int(total - mem * rnd.uniform(0.35, 0.8) - total * rnd.uniform(0.03, 0.08)),
                       "cpu_alloc_percent": round(100 * cpus / n["cores"], 1),
                       "memory_alloc_percent": round(100 * mem / total, 1), "cluster": SITE,
                       "partitions": n["partition"], "gres": f"gpu:{n['gpus']}" if n["gpus"] else "",
                       "reason": reason, "is_healthy": healthy}
                row = {k: v for k, v in row.items() if k in ncols}
                conn.execute(f"INSERT INTO node_state ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                             tuple(row.values()))
                nodes += 1

        # The queue as squeue would count it now, from the jobs held (the
        # generator's readings run to just before).
        if "queue_state" in tables and {"timestamp", "partition", "pending_jobs", "running_jobs",
                                        "total_jobs"} <= _columns(conn, "queue_state"):
            counts = {}
            for part, state, k in conn.execute(
                    "SELECT partition, state, COUNT(*) FROM jobs WHERE end_time IS NULL "
                    "AND state IN ('RUNNING', 'PENDING') GROUP BY partition, state"):
                counts.setdefault(part, {"RUNNING": 0, "PENDING": 0})[state] = k
            from nomad.demo import DEMO_CLUSTER
            for part in sorted(({n["partition"] for n in DEMO_CLUSTER["nodes"]} | set(counts)) - {None}):
                c = counts.get(part, {"RUNNING": 0, "PENDING": 0})
                conn.execute("INSERT INTO queue_state (timestamp, partition, pending_jobs, running_jobs, "
                             "total_jobs) VALUES (?, ?, ?, ?, ?)",
                             (now.isoformat(), part, c["PENDING"], c["RUNNING"], c["PENDING"] + c["RUNNING"]))

        # The workstations as nomad last read them (1.73.0): one reading of
        # each at now, as its collector's last round, so pages that show the
        # latest round show every machine (the generator's last readings and
        # the stress scenarios' were minutes apart).
        if "workstation_state" in tables:
            cols = [c for c in _columns(conn, "workstation_state") if c not in ("id", "timestamp")]
            names = ", ".join(cols)
            for host, last in conn.execute("SELECT hostname, MAX(timestamp) FROM workstation_state "
                                           "GROUP BY hostname").fetchall():
                if last != now.isoformat():
                    conn.execute(f"INSERT INTO workstation_state (timestamp, {names}) SELECT ?, {names} "
                                 "FROM workstation_state WHERE hostname = ? AND timestamp = ? LIMIT 1",
                                 (now.isoformat(), host, last))

        owners = _storage_use(conn, now)
        _backups(conn, now)

        conn.execute(f"CREATE TABLE IF NOT EXISTS {DEMO_INFO} (key TEXT PRIMARY KEY, value TEXT)")
        for key, value in (("made_by", "nomad demo --console"), ("made_at", now.isoformat()),
                           ("cast", json.dumps(cast_dicts()))):
            conn.execute(f"INSERT OR REPLACE INTO {DEMO_INFO} (key, value) VALUES (?, ?)", (key, value))
        conn.commit()
    finally:
        conn.close()
    return {"groups": len(groups), "jobs_now": len(NOW_JOBS), "node_readings": nodes, "moved_back": shifted,
            "renumbered": renumbered, "storage_owners": owners}


def _renumber(conn) -> int:
    """Every job numbered in the order it was sent (1.83.0), from the demo's
    first number, a few apart (array tasks and other clusters share Slurm's
    counter): the generated ones, the stress scenarios' and the cast's
    alike, in every table that keeps a job's number."""
    from nomad.demo_schedule import FIRST_ID
    rows = conn.execute("SELECT job_id, cluster FROM jobs ORDER BY submit_time, job_id").fetchall()
    rnd = random.Random(len(rows))
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS renumbered (old TEXT, site TEXT, new TEXT)")
    conn.execute("DELETE FROM renumbered")
    n, pairs = FIRST_ID, []
    for jid, site in rows:
        pairs.append((jid, site, str(n)))
        n += rnd.choice((1, 1, 1, 2, 3))
    conn.executemany("INSERT INTO renumbered (old, site, new) VALUES (?, ?, ?)", pairs)
    conn.execute("CREATE INDEX IF NOT EXISTS temp.renumbered_old ON renumbered (old, site)")
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
    for t in tables:
        cols = _columns(conn, t)
        if "job_id" not in cols:
            continue
        same = "r.site = t.cluster" if "cluster" in cols else "1"
        # Through a mark first, so a new number never meets an old one still there.
        conn.execute(f'UPDATE "{t}" AS t SET job_id = \'#\' || (SELECT r.new FROM renumbered r WHERE r.old = t.job_id '
                     f'AND {same} LIMIT 1) WHERE EXISTS (SELECT 1 FROM renumbered r WHERE r.old = t.job_id AND {same})')
        conn.execute(f'UPDATE "{t}" SET job_id = substr(job_id, 2) WHERE job_id LIKE \'#%\'')
    conn.execute("DROP TABLE renumbered")
    return len(pairs)


# Who holds what on the demo's storage (1.17.6; 1.83.0 the lab's scratch
# folder and its copy), as the storage_use collector would have stored it:
# everyone's $HOME on nas-01; the Grace Lab's own folder on the cluster's
# scratch; and its own NAS, nas-02, holding the lab's data and, each night, a
# copy of that scratch folder (which keeps what was deleted there: it is a
# little bigger). Sizes in GB (10**9 bytes).
STORAGE_HOME = ("nas-01", "/home")
STORAGE_LAB = ("nas-02", "/data")
STORAGE_COPY = ("nas-02", "/backup")
STORAGE_SCRATCH = (SITE, "/scratch/grace-lab")
# And a second NAS of the lab's own (1.95.0), bigger and mostly empty: an
# archive, with a nightly copy of the lab's scratch folder set up that copies
# nothing until the PI picks (Save to NAS... sends folders to one NAS or the other).
STORAGE_ARCHIVE = ("nas-03", "/archive")
# And the cluster's whole scratch (1.96.0), where people keep folders of their
# own besides the lab's: the PI's holds 5.2 TB, more than either NAS has room
# for (nas-02 2.0 TB free, the archive 4.1 TB), and much of it is repeats of
# the same files. A nightly copy of that folder itself is set up to each NAS,
# so Save to NAS... offers the folders inside it, to split between them; Eve's
# own folder there has no copy set up.
STORAGE_SCRATCH_ALL = (SITE, "/scratch")
SIZES_GB = {STORAGE_HOME: 50_000, STORAGE_LAB: 12_000, STORAGE_COPY: 12_000, STORAGE_SCRATCH: 20_000,
            STORAGE_ARCHIVE: 6_500, STORAGE_SCRATCH_ALL: 30_000}
# (user, GB) of the people's own folders on the whole scratch; the PI's insides
_SCRATCH_OWN_GB = (("grace", 5200), ("eve", 120), ("bob", 800))
_PI_INSIDE_GB = (("runs-2023", 2100, 400), ("runs-2024", 1500, 120), ("frames", 900, 500), ("inputs", 450, 700),
                 ("logs", 250, 30))                          # (folder, GB, days since its last change)
# The repeats nomad-repeats.py found (1.96.0): (server, path, top, groups, extra files, extra GB)
_REPEATS = ((STORAGE_SCRATCH_ALL, "grace", 3_900, 21_400, 2_300), (STORAGE_SCRATCH, "alice", 260, 1_150, 140))
# (user, GB on nas-03's /archive: old projects)
_ARCHIVE_GB = (("grace", 1800), ("alice", 600))
# A lab's storage plan (1.97.0): an older copy of the lab's scratch folder on
# the archive, from before nas-02's nightly copy (nothing in it changed for
# 14 months), compared file by file with nas-02's: most of it is there, some
# only here. (user, GB) in it; and the copy check's counts.
STORAGE_OLD_COPY = ("nas-03", "/old-backup")
_OLD_COPY_GB = (("alice", 700), ("grace", 400))
_OLD_COPY_CHECK = {"files": 1_210_000, "same_files": 1_002_400, "same_gb": 830, "other_size_files": 2_100,
                   "other_size_gb": 25, "newer_files": 900, "newer_gb": 4, "only_files": 204_600, "only_gb": 241,
                   "only_tops": 2}
# ZFS's own figures for the lab's NAS datasets (1.97.0): (server, path, dataset, its data before compression
# over the space it takes, GB its snapshots keep)
_DATASETS = ((STORAGE_LAB, "tank/data", 1.6, 310), (STORAGE_COPY, "tank/backup", 1.05, 120),
             (STORAGE_ARCHIVE, "vault/archive", 1.4, 0), (STORAGE_OLD_COPY, "vault/old-backup", 1.0, 0))
# Where the NAS's scripts are, as their files say (the plan's by-hand steps)
_NAS_TOOLS = {"nas-02": "/mnt/tank/nomad-storage", "nas-03": "/mnt/vault/nomad-storage"}
# How each of the demo's NAS copies starts before the PI picks (until_chosen).
NAS_COPY_UNTIL = {STORAGE_LAB[0]: "everything", STORAGE_ARCHIVE[0]: "nothing",
                  "nas-02-scratch": "nothing", "nas-03-scratch": "nothing"}
# The NAS each copy lands on, where its name isn't the NAS's (1.96.0: `nas = `)
NAS_COPY_TO = {"nas-02-scratch": "nas-02", "nas-03-scratch": "nas-03"}
# One of the lab's machines doesn't answer the Console just now (1.96.0)
SLOW_WORKSTATION = LAB_WORKSTATIONS[1]
# (user, $HOME now, a week ago, unchanged for a year; nas-02 /data now, a week
# ago; scratch now, a week ago)
_HELD = (("alice", 1800, 1350, 1100, 1400, 1380, 2600, 2100), ("charlie", 420, 410, 40, 600, 590, 900, 850),
         ("eve", 160, 150, 5, 300, 220, 1200, 900), ("grace", 2600, 2590, 2000, 2300, 2300, 400, 400),
         ("bob", 12, 9, 0, 0, 0, 0, 0), ("henry", 35, 35, 20, 0, 0, 0, 0), ("diana", 950, 940, 300, 0, 0, 0, 0),
         ("frank", 610, 400, 100, 0, 0, 0, 0), ("olive", 18, 17, 10, 0, 0, 0, 0), ("adam", 25, 25, 15, 0, 0, 0, 0))
# Everyone else's $HOME on nas-01 (it is everyone's), and the copy's extra: files gone from scratch.
_OTHERS_HOME_GB = 24_500
_COPY_EXTRA = 1.06


def _storage_use(conn, now: datetime) -> int:
    from nomad.collectors.storage_use import SCHEMA
    conn.executescript(SCHEMA)
    gb = 10 ** 9
    stamp, before = now.isoformat(), (now - timedelta(days=8)).isoformat()
    # And five weeks back (1.73.0): My storage compares with a month ago.
    month = (now - timedelta(days=35)).isoformat()
    lab = [h for h in _HELD if h[4] or h[6]]
    used = {STORAGE_HOME: sum(h[1] for h in _HELD) + _OTHERS_HOME_GB,
            STORAGE_LAB: sum(h[4] for h in _HELD),
            STORAGE_COPY: round(sum(h[6] for h in lab) * _COPY_EXTRA),
            STORAGE_SCRATCH: sum(h[6] for h in _HELD),
            STORAGE_ARCHIVE: sum(gb_ for _u, gb_ in _ARCHIVE_GB),
            STORAGE_SCRATCH_ALL: sum(gb_ for _u, gb_ in _SCRATCH_OWN_GB)}
    # nas-02's two paths are one pool: its free space is theirs both.
    nas_free = SIZES_GB[STORAGE_LAB] - used[STORAGE_LAB] - used[STORAGE_COPY]
    for (server, path), total in SIZES_GB.items():
        free = nas_free if server == STORAGE_LAB[0] else total - used[(server, path)]
        conn.execute("INSERT INTO storage_paths (timestamp, server, path, fs, total_bytes, used_bytes, "
                     "available_bytes, accounting) VALUES (?, ?, ?, 'zfs', ?, ?, ?, 1)",
                     (stamp, server, path, total * gb, used[(server, path)] * gb, free * gb))
    for server in sorted({k[0] for k in SIZES_GB}):
        # nas-02 holds copies of the lab's scratch folder on /backup (nomad.toml's copy_of for it).
        copies = json.dumps({STORAGE_COPY[1]: f"{STORAGE_SCRATCH[0]}:{STORAGE_SCRATCH[1]}"}) \
            if server == STORAGE_COPY[0] else None
        conn.execute("INSERT INTO storage_reports (server, mode, started, finished, host, read_at, paths, owners, "
                     "copies) VALUES (?, 'usage', ?, ?, ?, ?, ?, ?, ?)",
                     (server, stamp, stamp, server, stamp, sum(1 for k in SIZES_GB if k[0] == server),
                      len(_HELD), copies))
    _storage_servers_agree(conn, now, used, nas_free)
    n = 0
    for user, home, home_was, old, data, data_was, scratch, scratch_was in _HELD:
        places = ((STORAGE_HOME, home, home_was), (STORAGE_LAB, data, data_was),
                  (STORAGE_SCRATCH, scratch, scratch_was),
                  (STORAGE_COPY, round(scratch * _COPY_EXTRA), round(scratch_was * _COPY_EXTRA)))
        for (server, path), now_gb, was_gb in places:
            if not now_gb:
                continue
            for when, size in ((stamp, now_gb), (before, was_gb), (month, round(was_gb * 0.8))):
                conn.execute("INSERT INTO storage_owners (timestamp, server, path, kind, name, used_bytes) "
                             "VALUES (?, ?, ?, 'user', ?, ?)", (when, server, path, user, size * gb))
            n += 1
        conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, "
                     "older1_bytes, older2_bytes, age1_days, age2_days, complete, newest) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 180, 365, 1, ?)",
                     ((now - timedelta(hours=7)).isoformat(), *STORAGE_HOME, user, user, home * gb,
                      home * 900, min(home, old * 1.2) * gb, old * gb, (now - timedelta(days=2)).isoformat()))
        # The lab's own NAS is scanned too (1.78.0): My lab's "What could be
        # cleaned up" shows its lines apart, and its room.
        if data:
            conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, "
                         "older1_bytes, older2_bytes, age1_days, age2_days, complete, newest) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 180, 365, 1, ?)",
                         ((now - timedelta(hours=6)).isoformat(), *STORAGE_LAB, user, user, data * gb,
                          data * 500, data * gb // 2, data * gb // 4, (now - timedelta(days=9)).isoformat()))
        # And the lab's scratch folder: each person's folder in it.
        if scratch:
            conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, "
                         "older1_bytes, older2_bytes, age1_days, age2_days, complete, newest) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 180, 365, 1, ?)",
                         ((now - timedelta(hours=5)).isoformat(), *STORAGE_SCRATCH, user, user, scratch * gb,
                          scratch * 2200, scratch * gb // 5, scratch * gb // 12,
                          (now - timedelta(hours=3 + 7 * len(user))).isoformat()))
    _storage_copies(conn, now, lab)
    _plan_figures(conn, now, used)
    for user, size in _ARCHIVE_GB:
        for when, k in ((stamp, 1.0), (before, 1.0), (month, 0.97)):
            conn.execute("INSERT INTO storage_owners (timestamp, server, path, kind, name, used_bytes) "
                         "VALUES (?, ?, ?, 'user', ?, ?)", (when, *STORAGE_ARCHIVE, user, round(size * k) * gb))
        conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, "
                     "older1_bytes, older2_bytes, age1_days, age2_days, complete, newest) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 180, 365, 1, ?)",
                     ((now - timedelta(hours=6)).isoformat(), *STORAGE_ARCHIVE, user, user, size * gb,
                      size * 300, size * gb, size * gb * 9 // 10, (now - timedelta(days=500)).isoformat()))
        n += 1
    # Kim has left the Grace Lab (the lab check says so) and left her data in
    # her $HOME, untouched for over a year: the PI's to decide about (1.78.0).
    conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, "
                 "older1_bytes, older2_bytes, age1_days, age2_days, complete, newest) "
                 "VALUES (?, ?, ?, 'kim', 'kim', ?, ?, ?, ?, 180, 365, 1, ?)",
                 ((now - timedelta(hours=7)).isoformat(), *STORAGE_HOME, 700 * gb, 41_000, 700 * gb,
                  690 * gb, (now - timedelta(days=430)).isoformat()))
    return n


# The same folders in more than one place (1.90.0): nas-02's nightly copy of
# the lab's scratch folder, each person's folder there a little bigger than
# on scratch (it keeps what was deleted): maybe the same, and its backup.
# Eve's RNA-seq results on scratch, on nas-02 and in her $HOME, the same
# files (1.91.0: the scans' fingerprints; nas-02's pool compresses, so its
# copy takes less): scratch has no backup, so nas-02's is its backup and the
# $HOME one is a copy more. Alice's imaging folder in her $HOME and, a little
# older, on nas-02. Charlie's and Diana's Python environments, the same files
# in two people's homes: each their own, not counted.
_RNASEQ = "md5:" + "5e9a" * 8
_CONDA = "md5:" + "c0da" * 8
COPIED_FOLDERS = (("eve", "rnaseq-2025", ((STORAGE_SCRATCH, 140, 31_000, 20, _RNASEQ),
                                          (STORAGE_LAB, 118, 31_000, 23, _RNASEQ),
                                          (STORAGE_HOME, 140, 31_000, 24, _RNASEQ))),
                  ("alice", "imaging", ((STORAGE_HOME, 700, 51_200, 40, None), (STORAGE_LAB, 690, 50_600, 200, None))),
                  ("charlie", "miniconda3", ((STORAGE_HOME, 6, 61_000, 90, _CONDA),)),
                  ("diana", "miniconda3", ((STORAGE_HOME, 6, 61_000, 120, _CONDA),)))


def _storage_copies(conn, now: datetime, lab) -> None:
    gb = 10 ** 9
    for user, _h, _hw, _o, _d, _dw, scratch, _sw in lab:
        if scratch:
            conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, "
                         "older1_bytes, older2_bytes, age1_days, age2_days, complete, newest) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 180, 365, 1, ?)",
                         ((now - timedelta(hours=4)).isoformat(), *STORAGE_COPY, user, user,
                          round(scratch * _COPY_EXTRA) * gb, round(scratch * 2200 * 1.04), scratch * gb // 5,
                          scratch * gb // 12, (now - timedelta(hours=3 + 7 * len(user))).isoformat()))
    for user, folder, places in COPIED_FOLDERS:
        for (server, path), size, files, days, fp in places:
            conn.execute("INSERT INTO storage_folders (scanned_at, server, path, top, top_owner, folder, owner, "
                         "bytes, files, newest, older1_bytes, older2_bytes, age1_days, age2_days, complete, "
                         "fingerprint) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 180, 365, 1, ?)",
                         ((now - timedelta(hours=5)).isoformat(), server, path, user, user, folder, user,
                          size * gb, files, (now - timedelta(days=days)).isoformat(), fp))
    # The lab's machines mount both NASes (Check it yourself, 1.93.0): what
    # the workstation collector records of each mount.
    _scratch_own(conn, now)
    conn.execute("CREATE TABLE IF NOT EXISTS workstation_mount_state (id INTEGER PRIMARY KEY AUTOINCREMENT, "
                 "timestamp DATETIME NOT NULL, hostname TEXT NOT NULL, mountpoint TEXT NOT NULL, fstype TEXT, "
                 "source TEXT, is_mounted INTEGER NOT NULL, is_responsive INTEGER NOT NULL, response_ms REAL, "
                 "collected_at INTEGER, probe_version TEXT, collector_version TEXT)")
    for host in LAB_WORKSTATIONS:
        for (server, path) in (STORAGE_HOME, STORAGE_LAB, STORAGE_COPY):
            conn.execute("INSERT INTO workstation_mount_state (timestamp, hostname, mountpoint, fstype, source, "
                         "is_mounted, is_responsive, response_ms) VALUES (?, ?, ?, 'nfs4', ?, 1, 1, 2.0)",
                         ((now - timedelta(minutes=3)).isoformat(), host, path, f"{server}:{path}"))


def _plan_figures(conn, now: datetime, used: dict) -> None:
    """What a lab's storage plan reads (1.97.0): the archive's older copy of
    the lab's scratch folder, its comparison with nas-02's, and ZFS's
    figures for the lab's NAS datasets."""
    gb = 10 ** 9
    stamp = now.isoformat()
    old_gb = sum(g for _u, g in _OLD_COPY_GB)
    archive_free = SIZES_GB[STORAGE_ARCHIVE] - used[STORAGE_ARCHIVE]
    conn.execute("INSERT INTO storage_paths (timestamp, server, path, fs, total_bytes, used_bytes, available_bytes, "
                 "accounting) VALUES (?, ?, ?, 'zfs', ?, ?, ?, 1)",
                 (stamp, *STORAGE_OLD_COPY, SIZES_GB[STORAGE_ARCHIVE] * gb, old_gb * gb, archive_free * gb))
    conn.execute("UPDATE storage_reports SET copies = ? WHERE server = ?",
                 (json.dumps({STORAGE_OLD_COPY[1]: f"{STORAGE_SCRATCH[0]}:{STORAGE_SCRATCH[1]}"}), STORAGE_OLD_COPY[0]))
    # how NØMAÐ's collector logs in to the lab's NAS (1.97.3: the plan's by-hand steps say it)
    for nas in ("nas-02", "nas-03"):
        conn.execute("UPDATE storage_reports SET reached_as = ? WHERE server = ?", (f"root@{nas}", nas))
    for user, size in _OLD_COPY_GB:
        conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, "
                     "older1_bytes, older2_bytes, age1_days, age2_days, complete, newest) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 180, 365, 1, ?)",
                     ((now - timedelta(hours=6)).isoformat(), *STORAGE_OLD_COPY, user, user, size * gb, size * 1100,
                      size * gb, size * gb, (now - timedelta(days=430 + len(user))).isoformat()))
    for (server, path), name, ratio, snap in _DATASETS:
        ref = (old_gb if (server, path) == STORAGE_OLD_COPY else used[(server, path)]) * gb
        conn.execute("INSERT INTO storage_datasets (timestamp, server, path, dataset, mountpoint, used_bytes, "
                     "available_bytes, quota_bytes, refquota_bytes, referenced_bytes, logical_bytes, snapshot_bytes) "
                     "VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?, ?)",
                     (stamp, server, path, name, path, ref + snap * gb, ref, round(ref * ratio), snap * gb))
    when = (now - timedelta(days=3, hours=2)).isoformat(timespec="seconds")
    listed = (now - timedelta(days=3, hours=5)).isoformat(timespec="seconds")
    copy_gb = round(sum(h[6] for h in _HELD if h[4] or h[6]) * _COPY_EXTRA)
    c = _OLD_COPY_CHECK
    rows = []
    for (server, path), other, files, size_gb, k in (
            (STORAGE_OLD_COPY, STORAGE_COPY, c["files"], old_gb, c),
            (STORAGE_COPY, STORAGE_OLD_COPY, 5_610_000, copy_gb,
             {"same_files": c["same_files"] + c["newer_files"], "same_gb": c["same_gb"] + c["newer_gb"],
              "other_size_files": c["other_size_files"], "other_size_gb": 27, "newer_files": 0, "newer_gb": 0,
              "only_files": 5_610_000 - c["same_files"] - c["newer_files"] - c["other_size_files"],
              "only_gb": copy_gb - c["same_gb"] - c["newer_gb"] - 27, "only_tops": 4})):
        tools = _NAS_TOOLS[server]
        rows.append((when, server, path, f"{STORAGE_SCRATCH[0]}:{STORAGE_SCRATCH[1]}", listed,
                     json.dumps([{"server": other[0], "path": other[1], "listed_at": listed}]), files, size_gb * gb,
                     len(_OLD_COPY_GB) if server == STORAGE_OLD_COPY[0] else 4, k["same_files"], k["same_gb"] * gb,
                     k["other_size_files"], k["other_size_gb"] * gb, k["newer_files"], k["newer_gb"] * gb,
                     k["only_files"], k["only_gb"] * gb, k["only_tops"], 0, f"{tools}/nomad-copycheck.py",
                     "/usr/local/bin/python3", f"{tools}/copycheck.key",
                     f"{tools}/out/copies/{'5e1f0a9c33d2b8a4c7e61f20' if server == 'nas-03' else '0b7d2e9f41a6c3d85f2e9a17'}.list"))
    conn.executemany(
        "INSERT INTO storage_copy_checks (checked_at, server, path, copy_of, listed_at, compared_with, files, bytes, "
        "tops, same_files, same_bytes, other_size_files, other_size_bytes, newer_files, newer_bytes, only_files, "
        "only_bytes, only_tops, unreadable, script, python, key_file, list_file) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)


def _scratch_own(conn, now: datetime) -> None:
    """The whole scratch's own folders (1.96.0): each person's, the PI's
    insides, and the repeats nomad-repeats.py counted."""
    gb = 10 ** 9
    stamp, before, month = now.isoformat(), (now - timedelta(days=8)).isoformat(), (now - timedelta(days=35)).isoformat()
    for user, size in _SCRATCH_OWN_GB:
        for when, k in ((stamp, 1.0), (before, 0.99), (month, 0.95)):
            conn.execute("INSERT INTO storage_owners (timestamp, server, path, kind, name, used_bytes) "
                         "VALUES (?, ?, ?, 'user', ?, ?)", (when, *STORAGE_SCRATCH_ALL, user, round(size * k) * gb))
        old1 = sum(g for _f, g, d in _PI_INSIDE_GB if d >= 180) if user == "grace" else size // 3
        old2 = sum(g for _f, g, d in _PI_INSIDE_GB if d >= 365) if user == "grace" else size // 6
        newest = (now - timedelta(days=min(d for _f, _g, d in _PI_INSIDE_GB))) if user == "grace" \
            else (now - timedelta(days=12))
        conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, "
                     "older1_bytes, older2_bytes, age1_days, age2_days, complete, newest) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 180, 365, 1, ?)",
                     ((now - timedelta(hours=5)).isoformat(), *STORAGE_SCRATCH_ALL, user, user, size * gb,
                      size * 1800, old1 * gb, old2 * gb, newest.isoformat()))
    for folder, size, days in _PI_INSIDE_GB:
        conn.execute("INSERT INTO storage_folders (scanned_at, server, path, top, top_owner, folder, owner, "
                     "bytes, files, newest, older1_bytes, older2_bytes, age1_days, age2_days, complete) "
                     "VALUES (?, ?, ?, 'grace', 'grace', ?, 'grace', ?, ?, ?, ?, ?, 180, 365, 1)",
                     ((now - timedelta(hours=5)).isoformat(), *STORAGE_SCRATCH_ALL, folder, size * gb, size * 1800,
                      (now - timedelta(days=days)).isoformat(), size * gb if days >= 180 else 0,
                      size * gb if days >= 365 else 0))
    for (server, path), top, groups, files, extra in _REPEATS:
        conn.execute("INSERT INTO storage_repeats (measured_at, server, path, top, top_owner, groups, extra_files, "
                     "extra_bytes, complete, sharing, min_size, script, out_dir, python) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1, 1, ?, ?, ?, ?)",
                     ((now - timedelta(days=2, hours=3)).isoformat(timespec="seconds"), server, path, top, top,
                      groups, files, extra * gb, 1 << 20, "/opt/nomad-storage/nomad-repeats.py",
                      "/var/lib/nomad-storage", "/usr/bin/python3"))


def _storage_servers_agree(conn, now: datetime, used: dict, nas_free: int) -> None:
    """The storage servers' own readings (storage_state: the NAS monitor)
    as big and as full as the storage collector says nas-01 and nas-02 are,
    growing to it over the readings (1.83.0: a lab's NAS said 29.5 TB free
    on one page and 53.5 TB on another)."""
    if "hostname" not in _columns(conn, "storage_state"):
        return
    gb = 10 ** 9
    for server, total_gb, used_gb in (("nas-01", SIZES_GB[STORAGE_HOME], used[STORAGE_HOME]),
                                      ("nas-02", SIZES_GB[STORAGE_LAB], SIZES_GB[STORAGE_LAB] - nas_free)):
        rows = conn.execute("SELECT id, timestamp FROM storage_state WHERE hostname = ? ORDER BY timestamp",
                            (server,)).fetchall()
        if not rows:
            continue
        first = datetime.fromisoformat(rows[0][1])
        span = max(1.0, (now - first).total_seconds())
        for rid, ts in rows:
            # About 2% less a week before (the lab's data grows), the same at the latest reading.
            u = used_gb * (0.98 + 0.02 * min(1.0, (datetime.fromisoformat(ts) - first).total_seconds() / span))
            conn.execute("UPDATE storage_state SET total_bytes = ?, used_bytes = ?, free_bytes = ?, "
                         "usage_percent = ? WHERE id = ?",
                         (total_gb * gb, int(u * gb), int((total_gb - u) * gb), round(100 * u / total_gb, 1), rid))
        conn.execute("INSERT INTO storage_state (timestamp, hostname, storage_type, status, total_bytes, used_bytes, "
                     "free_bytes, usage_percent) VALUES (?, ?, 'ZFS', 'online', ?, ?, ?, ?)",
                     (now.isoformat(), server, total_gb * gb, used_gb * gb, (total_gb - used_gb) * gb,
                      round(100 * used_gb / total_gb, 1)))


# Backups another tool makes (1.79.0): a nightly copy to S3 of the faculty's
# ~/backedup and ~/shared (on nas-01's /home), read by the backup_results
# collector. Grace's and Henry's copies; three nights ago two of Henry's files
# didn't go, and last night Frank (started, a faculty member too) left no result.
def _backups(conn, now: datetime) -> None:
    from nomad.collectors.backup_results import BackupResultsCollector
    BackupResultsCollector.migrate(conn)
    conn.execute("INSERT INTO backup_systems (system, covers, place, late_hours, host, seen_at) "
                 "VALUES ('S3', ?, 'nas-01:/home', 30, ?, ?)",
                 (json.dumps(["~/backedup", "~/shared"]), SITE,
                  (now - timedelta(days=20)).isoformat(timespec="seconds")))
    today = now.replace(hour=0, minute=1, second=0, microsecond=0)
    if today > now:
        today -= timedelta(days=1)
    for back in range(7):
        start = today - timedelta(days=back)
        people = ["frank", "grace", "henry"]
        conn.execute("INSERT INTO backup_runs (system, run_at, started, people, host) VALUES ('S3', ?, 3, ?, ?)",
                     ((start + timedelta(minutes=1)).isoformat(timespec="seconds"), json.dumps(people), SITE))
        for i, (user, files, mb) in enumerate((("grace", 4 if back % 2 else 0, 380), ("henry", 1, 12),
                                               ("frank", 0, 0))):
            if user == "frank" and back == 0:
                continue                   # started last night, no result
            failed = 2 if (user == "henry" and back == 3) else 0
            done = (start + timedelta(minutes=3 + i * 2)).isoformat(timespec="seconds")
            conn.execute(
                "INSERT INTO backup_results (system, user_name, finished_at, previous_run, uploaded, bytes, unchanged, "
                "skipped, failed, errors, summary, ok, problem, read_at, host) "
                "VALUES ('S3', ?, ?, ?, ?, ?, ?, ?, ?, 0, 1, ?, ?, ?, ?)",
                (user, done, (start - timedelta(days=1)).isoformat(timespec="seconds"), files,
                 mb * 10 ** 6 if files else 0, 120, 2000, failed, int(not failed),
                 f"{failed} files not copied" if failed else None, done, SITE))
    # The Grace Lab's own NAS copies the lab's folder on the cluster's scratch
    # each night (1.80.0, nomad-backup.py through the gate): each member's
    # folders in it, read as their owner; four nights back, two files in
    # Charlie's folder were someone else's, private, and couldn't be read.
    scratch = f"{STORAGE_SCRATCH[0]}:{STORAGE_SCRATCH[1]}"          # the lab's scratch fileset, copied whole
    conn.execute("INSERT INTO backup_systems (system, covers, place, late_hours, host, seen_at, format) "
                 "VALUES ('nas-02', ?, ?, 30, ?, ?, 'nomad')",
                 (json.dumps([STORAGE_SCRATCH[1]]), scratch, SITE,
                  (now - timedelta(days=9)).isoformat(timespec="seconds")))
    # The archive NAS's copy of the same folder (1.95.0): set up two days ago,
    # it copies nothing until the PI picks; its nights so far copied nothing.
    conn.execute("INSERT INTO backup_systems (system, covers, place, late_hours, host, seen_at, format) "
                 "VALUES (?, ?, ?, 30, ?, ?, 'nomad')",
                 (STORAGE_ARCHIVE[0], json.dumps([STORAGE_SCRATCH[1]]), scratch, SITE,
                  (now - timedelta(days=2)).isoformat(timespec="seconds")))
    for back in range(2):
        done = (today - timedelta(days=back) - timedelta(minutes=19)).isoformat(timespec="seconds")
        conn.execute("INSERT INTO backup_runs (system, run_at, started, people, host, problems) "
                     "VALUES (?, ?, 0, '[]', ?, '[]')", (STORAGE_ARCHIVE[0], done, SITE))
    # A nightly copy of the PI's own scratch folder to each NAS (1.96.0): set up
    # yesterday, nothing picked yet (Save to NAS... splits its insides).
    for name in ("nas-02-scratch", "nas-03-scratch"):
        conn.execute("INSERT INTO backup_systems (system, covers, place, late_hours, host, seen_at, format) "
                     "VALUES (?, ?, ?, 30, ?, ?, 'nomad')",
                     (name, json.dumps([STORAGE_SCRATCH_ALL[1] + "/grace"]),
                      f"{STORAGE_SCRATCH_ALL[0]}:{STORAGE_SCRATCH_ALL[1]}", SITE,
                      (now - timedelta(days=1)).isoformat(timespec="seconds")))
        conn.execute("INSERT INTO backup_runs (system, run_at, started, people, host, problems) "
                     "VALUES (?, ?, 0, '[]', ?, '[]')",
                     (name, (today - timedelta(minutes=9)).isoformat(timespec="seconds"), SITE))
    members = [(h[0], h[6]) for h in _HELD if h[6]]
    for back in range(7):
        start = today - timedelta(days=back) - timedelta(minutes=20)
        done = (start + timedelta(minutes=95)).isoformat(timespec="seconds")
        conn.execute("INSERT INTO backup_runs (system, run_at, started, people, host, problems) "
                     "VALUES ('nas-02', ?, ?, ?, ?, '[]')",
                     (done, len(members), json.dumps(sorted(u for u, _gb in members)), SITE))
        for k, (user, gb) in enumerate(members):
            files = (12 + 7 * k) if (back + k + 1) % 3 else 0
            failed = 2 if (user == "charlie" and back == 4) else 0
            conn.execute(
                "INSERT INTO backup_results (system, user_name, finished_at, previous_run, uploaded, bytes, unchanged, "
                "skipped, failed, errors, summary, ok, problem, read_at, host, unread) "
                "VALUES ('nas-02', ?, ?, NULL, ?, ?, ?, 0, ?, 0, 1, ?, ?, ?, ?, 0)",
                (user, done, files, files * 40 * 10 ** 6 if files else 0, gb * 9, failed, int(not failed),
                 "2 files it couldn't read (someone else's)" if failed else None, done, SITE))


def is_demo_db(db_path) -> bool:
    """Whether the database is one `nomad demo --console` made."""
    path = Path(db_path).expanduser()
    if not path.is_file():
        return False
    try:
        # As a file: URI of the resolved path, so '#', '?' or '%' in a folder
        # name are the name's, not the URI's.
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
        try:
            # Only its own two columns: a copy a sync made has more (the
            # Console's demo check asks the same).
            if [r[1] for r in conn.execute(f"PRAGMA table_info({DEMO_INFO})")] != ["key", "value"]:
                return False
            row = conn.execute(f"SELECT value FROM {DEMO_INFO} WHERE key = 'made_by'").fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return False
    return bool(row and row[0] == "nomad demo --console")


__all__ = ["CAST", "CONDO", "COURSE", "DEMO_INFO", "NOW_JOBS", "REPORT_MARK", "TOML_MARK", "LAB_GROUP",
           "LAB_MEMBERS", "Person", "add_cast", "cast_dicts", "demo_toml", "is_demo_db", "report_toml", "term_start"]
