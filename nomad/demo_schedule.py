# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""The Console demo's jobs as a cluster would have run them (1.83.0).

The plain demo's generator (nomad.demo.DemoGenerator) puts each job on a
node at the time it was sent, whatever else ran there: a node could hold ten
times its cores, and a lab "held on average 383 of the 173 cores there".
Here each person sends their kind of work, in sittings, more in working
hours than at night and at weekends, and each job waits until a node of its
partition has its cores, memory and GPUs free for as long as it runs (a job
can start before an earlier one that waits for a bigger gap, as Slurm's
backfill lets it). The nodes are read every ten minutes from what the jobs
hold, so the pages that read the nodes (when the cluster is busiest, what
the nodes could have run) see the same cluster the jobs ran on.

The demo cast's jobs running now (nomad.demo_cast.NOW_JOBS) hold their nodes
from their start on; a job planned past now runs now, or waits. One node is
drained a day ago (nomad.demo_cast.DRAINED): nothing starts on it after.

    jobs, readings = plan(n_jobs, days, now, seed)

Nothing here is a real person or a real cluster.
"""
from __future__ import annotations

import bisect
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta

READ_EVERY = timedelta(minutes=10)
FIRST_ID = 418_201                 # the demo's job numbers start here, as a cluster's a few years in


@dataclass(frozen=True)
class Kind:
    """One kind of work a person sends: where, what it is called, how big."""
    partition: str
    names: tuple            # a sitting's jobs are called after one of these ("{n}": its number in it)
    cores: tuple
    mem_gb_per_core: tuple  # (low, high)
    limits_h: tuple
    weight: float = 1.0
    gpus: tuple = (0,)
    per_sitting: tuple = (1, 3)
    use: tuple = (0.3, 0.9)     # of its limit, a job that ends well runs this share
    mem_used: tuple = (0.3, 0.8)  # of what it asked, its peak
    cpu_used: tuple = (0.6, 0.95)
    mem_gb: tuple | None = None   # (low, high) instead of per core


@dataclass(frozen=True)
class Person:
    user: str
    sittings_per_week: float
    kinds: tuple
    # (timeout, out of memory, failed, cancelled, node failure): each a share of their jobs
    trouble: tuple = (0.03, 0.02, 0.03, 0.03, 0.003)


def people() -> tuple:
    """Who sends what: the Grace Lab (alice, charlie, eve, grace), CS 101
    (bob, henry), the physics lab (diana, frank), a biochemistry lab (rosa,
    tara) and a data science group (sam, umar)."""
    from nomad.demo_cast import CONDO
    lab = CONDO[0]
    return (
        Person("alice", 12, (
            Kind("highmem", ("align_S{n:02d}", "variant_call_S{n:02d}"), (16, 32), (0, 0), (12, 24, 48),
                 weight=0.9, per_sitting=(1, 3), mem_gb=(120, 300), mem_used=(0.3, 0.45), use=(0.3, 0.8)),
            Kind(f"{lab},compute", ("fastqc_batch{n}", "trim_reads_{n}"), (4, 8), (2, 4), (1, 2), weight=1.2,
                 per_sitting=(2, 6)),
            Kind("compute", ("qc_report", "merge_vcf"), (4, 8), (2, 4), (1, 2), weight=0.6, per_sitting=(1, 2))),
            trouble=(0.02, 0.04, 0.02, 0.03, 0.003)),
        Person("charlie", 11, (
            Kind(f"{lab},compute", ("relax_Fe2O3", "relax_TiO2", "scf_NiO", "bands_NiO", "phonons_ZnO"), (16, 24), (2, 3),
                 (8, 12, 24), weight=1.4, per_sitting=(1, 3), use=(0.4, 0.97)),
            Kind("compute", ("relax_Fe2O3", "scf_CoO", "dos_TiO2"), (8, 16), (2, 3), (8, 12), weight=0.8,
                 per_sitting=(1, 3), use=(0.4, 0.97))),
            trouble=(0.09, 0.01, 0.03, 0.03, 0.003)),
        Person("eve", 20, (
            Kind("gpu", ("train_unet", "train_resnet50", "eval_unet", "finetune_vit"), (8,), (6, 8), (8, 12, 24),
                 weight=2.5, gpus=(1, 1, 2), per_sitting=(1, 2), use=(0.5, 0.95)),
            Kind(f"{lab},compute", ("tile_slides_{n}", "preprocess_{n}"), (4, 8), (3, 6), (2, 4), weight=1.0,
                 per_sitting=(1, 4))),
            trouble=(0.08, 0.02, 0.03, 0.02, 0.003)),
        Person("grace", 7, (
            Kind(f"{lab},compute", ("md_equil", "md_prod_rep{n}", "free_energy_{n}"), (16, 32), (1, 2), (12, 24),
                 weight=1.5, per_sitting=(1, 4)),
            Kind("compute", ("md_analysis",), (4, 8), (2, 4), (2, 4), weight=0.5, per_sitting=(1, 2))),
            trouble=(0.02, 0.01, 0.02, 0.02, 0.003)),
        Person("bob", 20, (
            Kind("compute", ("assignment3", "assignment3", "hello_mpi", "assignment2"), (1, 2, 4), (1, 4),
                 (0.25, 0.5, 1), weight=1.0, per_sitting=(1, 3), use=(0.1, 0.6), mem_used=(0.5, 0.95)),),
            trouble=(0.03, 0.12, 0.10, 0.08, 0.002)),
        Person("henry", 8, (
            Kind("compute", ("grade_a3", "test_a3", "check_submissions"), (1, 2, 4), (1, 2), (0.5, 1),
                 weight=1.0, per_sitting=(1, 2), use=(0.1, 0.5)),),
            trouble=(0.01, 0.01, 0.03, 0.02, 0.002)),
        Person("diana", 19, (
            Kind("compute", ("md_sim_{n}", "analysis"), (8, 16), (2, 4), (8, 12, 24), weight=1.3,
                 per_sitting=(1, 3)),
            Kind("highmem", ("genome_align",), (16, 32), (0, 0), (24, 48), weight=0.8, per_sitting=(1, 2),
                 mem_gb=(100, 250)),
            Kind("condo", ("md_sim_{n}",), (8, 16), (2, 3), (4, 8), weight=0.5, per_sitting=(1, 3))),
            trouble=(0.04, 0.02, 0.03, 0.03, 0.003)),
        Person("frank", 19, (
            Kind("compute", ("md_sim_{n}", "lattice_run{n}"), (8, 16), (2, 3), (8, 12, 24), weight=1.0,
                 per_sitting=(1, 3)),
            Kind("gpu", ("inference", "inference_batch{n}"), (8,), (4, 6), (4, 8, 12), weight=1.2,
                 gpus=(1, 2), per_sitting=(1, 3)),
            Kind("highmem", ("md_sim_big",), (32, 40), (0, 0), (24, 48), weight=0.6, per_sitting=(1, 1),
                 mem_gb=(150, 300)),
            Kind("condo", ("lattice_run{n}",), (8, 16), (2, 3), (4, 8), weight=0.6, per_sitting=(1, 3))),
            trouble=(0.05, 0.02, 0.04, 0.03, 0.003)),
        # Two more groups (1.83.0): a biochemistry lab (rosa, tara) and a data science group (sam,
        # umar): the cluster is shared by more than two labs and a course.
        Person("rosa", 9, (
            Kind("compute", ("blast_batch{n}", "phylo_tree"), (4, 8, 16), (2, 4), (4, 8, 12), per_sitting=(1, 4)),
            Kind("condo", ("blast_batch{n}",), (4, 8), (2, 4), (2, 4), weight=0.4, per_sitting=(1, 3)))),
        Person("sam", 8, (
            Kind("compute", ("bootstrap_{n}", "panel_model"), (1, 2, 4), (2, 6), (2, 4, 8), per_sitting=(1, 6)),)),
        Person("tara", 7, (
            Kind("compute", ("gaussian_opt", "gaussian_freq"), (8, 16), (2, 4), (8, 24)),
            Kind("highmem", ("ccsd_t",), (32,), (0, 0), (24, 48), weight=0.15, mem_gb=(120, 250)))),
        Person("umar", 6, (
            Kind("gpu", ("pde_solver", "train_pinn"), (8,), (4, 6), (4, 8), gpus=(1,)),
            Kind("compute", ("sweep_{n}",), (2, 4), (1, 2), (1, 2), per_sitting=(2, 8)))),
    )


def layout() -> list[dict]:
    """The demo cluster's nodes as the Console's demo has them: the Grace
    Lab's condo (its own partition, lent to everyone through the guest
    partition) on two of the compute nodes."""
    from nomad.demo import DEMO_CLUSTER
    from nomad.demo_cast import CONDO, GUEST_PARTITION
    lab, condo_nodes = CONDO
    out = []
    for n in DEMO_CLUSTER["nodes"]:
        n = dict(n)
        if n["name"] in condo_nodes:
            n["partition"] = f"{lab},{GUEST_PARTITION}"
        out.append(n)
    return out


@dataclass
class Planned:
    job_id: str
    user: str
    name: str
    partition: str
    cpus: int
    mem_mb: int
    gpus: int
    limit_s: int
    run_s: int
    state: str              # as it ends (RUNNING / PENDING are decided against now)
    exit_code: int | None
    exit_signal: int | None
    failure_reason: int
    submit: datetime
    start: datetime | None = None
    node: str | None = None
    mem_used: float = 0.5
    cpu_used: float = 0.8
    io: tuple = field(default_factory=tuple)


# --- when people send work -----------------------------------------------------------------------

def _busy_weight(t: datetime) -> float:
    """How likely a sitting is at t, against a weekday afternoon (1.0)."""
    h = t.hour + t.minute / 60
    day = 1.0 if t.weekday() < 5 else 0.3
    if 9 <= h < 17:
        hour = 1.0
    elif 7 <= h < 9 or 17 <= h < 21:
        hour = 0.55
    elif 21 <= h < 24:
        hour = 0.3
    else:
        hour = 0.08
    return day * hour


def _sitting_times(rnd, per_week: float, lo: datetime, hi: datetime) -> list[datetime]:
    span = (hi - lo).total_seconds()
    # Sittings by weight: a thinned Poisson process, its rate set so a week
    # holds per_week of them on average (the weights average about 0.38).
    rate = per_week / (7 * 86400) / 0.38
    t, out = 0.0, []
    while True:
        t += rnd.expovariate(rate)
        if t >= span:
            return out
        at = lo + timedelta(seconds=t)
        if rnd.random() < _busy_weight(at):
            out.append(at)


def _ends(rnd, kind: Kind, person: Person, limit_s: int):
    """(runtime, state, exit code, signal, failure reason) for one job."""
    timeout, oom, failed, cancelled, node_fail = person.trouble
    r = rnd.random()
    if r < timeout:
        return limit_s, "TIMEOUT", None, 9, 1
    r -= timeout
    if r < oom:
        return int(limit_s * rnd.uniform(0.02, 0.4)), "OUT_OF_MEMORY", None, 9, 4
    r -= oom
    if r < failed:
        return int(limit_s * rnd.uniform(0.005, 0.2)), "FAILED", rnd.choice([1, 1, 2, 127, 139]), None, 3
    r -= failed
    if r < cancelled:
        return int(limit_s * rnd.uniform(0.02, 0.5)), "CANCELLED", None, 15, 2
    r -= cancelled
    if r < node_fail:
        return int(limit_s * rnd.uniform(0.1, 0.7)), "NODE_FAIL", None, None, 6
    return max(60, int(limit_s * rnd.uniform(*kind.use))), "COMPLETED", 0, None, 0


def _jobs_of(rnd, person: Person, lo: datetime, hi: datetime, scale: float) -> list[Planned]:
    out = []
    weights = [k.weight for k in person.kinds]
    times = _sitting_times(rnd, person.sittings_per_week * scale, lo, hi)
    # Everyone in the demo has sent some work, however short the window.
    while len(times) < 2:
        day = lo + timedelta(days=rnd.uniform(0, max(0.0, (hi - lo).total_seconds() / 86400 - 0.5)))
        at = day.replace(hour=rnd.randint(9, 16), minute=rnd.randint(0, 59))
        if lo <= at < hi:
            times.append(at)
        elif hi - lo < timedelta(hours=1):
            break
    for at in sorted(times):
        kind = rnd.choices(person.kinds, weights)[0]
        name = rnd.choice(kind.names)
        k = rnd.randint(*kind.per_sitting)
        cores = rnd.choice(kind.cores)
        limit_h = rnd.choice(kind.limits_h)
        # One sitting's jobs ask alike (one script, several inputs), in round numbers.
        mem_gb = rnd.uniform(*kind.mem_gb) if kind.mem_gb else cores * rnd.uniform(*kind.mem_gb_per_core)
        mem_gb = max(1, int(round(mem_gb / (10 if mem_gb >= 100 else 2 if mem_gb >= 8 else 1))
                            * (10 if mem_gb >= 100 else 2 if mem_gb >= 8 else 1)))
        for i in range(k):
            submit = at + timedelta(seconds=i * rnd.randint(1, 20))
            if submit >= hi:
                break
            limit_s = int(limit_h * 3600)
            run_s, state, code, sig, why = _ends(rnd, kind, person, limit_s)
            out.append(Planned(
                job_id="", user=person.user, name=name.format(n=i + 1), partition=kind.partition, cpus=cores,
                mem_mb=int(round(mem_gb)) * 1024, gpus=rnd.choice(kind.gpus), limit_s=limit_s, run_s=run_s,
                state=state, exit_code=code, exit_signal=sig, failure_reason=why, submit=submit,
                mem_used=1.0 if state == "OUT_OF_MEMORY" else rnd.uniform(*kind.mem_used),
                cpu_used=rnd.uniform(*kind.cpu_used)))
    return out


# --- placing them ---------------------------------------------------------------------------------

class _Node:
    """A node's cores, memory and GPUs over time: what is held from each
    moment on (events after the last job sent; those before are summed)."""

    def __init__(self, n: dict):
        self.name = n["name"]
        self.cap = (n["cores"], n["memory_gb"] * 1024, n["gpus"])
        self.parts = set(n["partition"].split(","))
        self.base = [0, 0, 0]
        self.events: list = []          # (time, cpus, mem, gpus), sorted
        self.no_start_after: datetime | None = None

    def forget_before(self, t: datetime) -> None:
        i = 0
        while i < len(self.events) and self.events[i][0] <= t:
            _when, c, m, g = self.events[i]
            self.base[0] += c
            self.base[1] += m
            self.base[2] += g
            i += 1
        del self.events[:i]

    def _fits(self, used, need) -> bool:
        return all(u + n <= cap for u, n, cap in zip(used, need, self.cap))

    def earliest(self, t0: datetime, need: tuple, run: timedelta) -> datetime | None:
        """The first moment from t0 when the job fits for its whole run."""
        if not all(n <= cap for n, cap in zip(need, self.cap)):
            return None
        used = list(self.base)
        i, ev = 0, self.events
        # What holds the node at t0 (1.87.0: a moment before t0 was taken
        # too, where room came and went before it, so a start delay could
        # be lost).
        while i < len(ev) and ev[i][0] <= t0:
            used[0] += ev[i][1]
            used[1] += ev[i][2]
            used[2] += ev[i][3]
            i += 1
        at = t0 if self._fits(used, need) else None
        while i < len(ev):
            when = ev[i][0]
            if at is not None and when >= at + run:
                break
            while i < len(ev) and ev[i][0] == when:
                used[0] += ev[i][1]
                used[1] += ev[i][2]
                used[2] += ev[i][3]
                i += 1
            if self._fits(used, need):
                if at is None:
                    at = when
            else:
                at = None
        if at is not None and self.no_start_after is not None and at >= self.no_start_after:
            return None
        return at

    def hold(self, start: datetime, end: datetime | None, need: tuple) -> None:
        bisect.insort(self.events, (start, *need))
        if end is not None:
            bisect.insort(self.events, (end, *(-x for x in need)))


def plan(n_jobs: int | None, days: int, now: datetime, seed: int | None = None) -> tuple[list[Planned], dict]:
    """About n_jobs jobs (None: as many as the people send) over the days before now, placed on the demo
    cluster's nodes (see the top of the file), numbered by when they were
    sent; and the nodes' allocations: {node: [(start, end or None, cpus,
    mem_mb, gpus)]} (the cast's running jobs among them)."""
    from nomad.demo_cast import DRAINED, NOW_JOBS
    rnd = random.Random(seed)
    # From two days before the window: its first day starts with the nodes as busy as any.
    lo, hi = now - timedelta(days=days + 2), now - timedelta(minutes=3)
    crowd = people()
    # How many sittings: scaled so the jobs come to about n_jobs.
    scale = 1.0
    if n_jobs:
        trial = [len(_jobs_of(random.Random((seed or 0) + 1), p, lo, hi, 1.0)) for p in crowd]
        scale = n_jobs / max(1, sum(trial))
    jobs = [j for p in crowd for j in _jobs_of(rnd, p, lo, hi, scale)]
    jobs.sort(key=lambda j: (j.submit, j.user))
    nodes = {n["name"]: _Node(n) for n in layout()}
    held: dict = {name: [] for name in nodes}
    # The cast's jobs running now hold their nodes from their start on.
    for user, part, node, state, _name, cpus, mem, gpus, _h, _sub, started, _why in NOW_JOBS:
        if state == "RUNNING" and node in nodes:
            start = (now - started).replace(microsecond=0)
            need = (cpus, mem * 1024, gpus)
            nodes[node].hold(start, None, need)
            held[node].append((start, None, *need))
    drain_node, _reason = DRAINED
    if drain_node in nodes:
        nodes[drain_node].no_start_after = now - timedelta(hours=26)
    starts: set = set()
    for j in jobs:
        for nd in nodes.values():
            nd.forget_before(j.submit)
        need = (j.cpus, j.mem_mb, j.gpus)
        run = timedelta(seconds=j.run_s)
        # A job may ask for several partitions ("grace,compute"): it runs where it
        # fits first, the first one asked for when both have room.
        asked = j.partition.split(",")
        best = None
        for nd in nodes.values():
            mine = [k for k, p in enumerate(asked) if p in nd.parts]
            if not mine:
                continue
            t = nd.earliest(j.submit, need, run)
            if t is not None and (best is None or (t, mine[0]) < best[:2]):
                best = (t, mine[0], nd)
        if best is None:
            continue                       # nowhere it could ever run: never sent
        t, k, nd = best
        j.partition = asked[k]
        # Slurm starts a job a few seconds after the scheduler finds it room:
        # room for its whole run from then, which may be a little later still
        # when the next job held the node right after (1.86.0: it ran over).
        asked_at = t + timedelta(seconds=rnd.randint(2, 40))
        t = nd.earliest(asked_at, need, run)
        # Room it waited for (the node was full then): started a few seconds
        # after that room came too, each job its own few (1.87.0: two jobs
        # waiting for the same room started, and hit their limits, together).
        # From the job's own submit time, so that the rest of the demo stays
        # as its seed makes it.
        for _ in range(4):
            if t is None or t == asked_at:
                break
            sent = j.submit.hour * 3600 + j.submit.minute * 60 + j.submit.second
            asked_at = t + timedelta(seconds=2 + (sent * 7 + j.run_s) % 39)
            t = nd.earliest(asked_at, need, run)
        # No two jobs start at the same second, as the database keeps it (two
        # that did would also hit the same time limit together): one a
        # second later, where it fits.
        while t is not None and t.replace(microsecond=0) in starts:
            t = nd.earliest(t + timedelta(seconds=1), need, run)
        if t is None:
            continue                       # the node took no more jobs from then (drained)
        starts.add(t.replace(microsecond=0))
        end = t + run
        nd.hold(t, end, need)
        j.start, j.node = t, nd.name
        if t < now:
            held[nd.name].append((t, end if end <= now else None, *need))
    # Numbers in the order sent, a few apart (array tasks and other clusters' share Slurm's counter).
    n = FIRST_ID
    for j in jobs:
        j.job_id = str(n)
        n += rnd.choice((1, 1, 1, 2, 3))
    return jobs, held


def at_now(j: Planned, now: datetime) -> tuple[str, datetime | None, int | None]:
    """(state, end, runtime) as of now: ended as planned, running, or waiting."""
    if j.start is None or j.start >= now:
        return "PENDING", None, None
    end = j.start + timedelta(seconds=j.run_s)
    if end > now:
        return "RUNNING", None, None
    return j.state, end, j.run_s


def readings(held: dict, days: int, now: datetime, seed: int | None = None) -> list[tuple]:
    """The node collector's readings every READ_EVERY over the window, from
    what the jobs held: (timestamp, node, state, cores, cores held, load,
    memory, memory held, memory free, % cores, % memory, partitions, reason,
    gres, healthy)."""
    from nomad.demo_cast import DRAINED
    rnd = random.Random((seed or 0) + 7)
    drain_node, reason = DRAINED
    drain_at = now - timedelta(hours=26)
    # From the midnight before the window's first: pages count whole days.
    lo = (now - timedelta(days=days + 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    out = []
    for n in layout():
        cap_c, cap_m = n["cores"], n["memory_gb"] * 1024
        # What the jobs hold, as it changes: (time, cores, memory).
        ev = sorted([(s, c, m) for s, _e, c, m, _g in held.get(n["name"], [])]
                    + [(e, -c, -m) for _s, e, c, m, _g in held.get(n["name"], []) if e is not None])
        i, c, m = 0, 0, 0
        t = lo
        while t < now:
            while i < len(ev) and ev[i][0] <= t:
                c += ev[i][1]
                m += ev[i][2]
                i += 1
            state = "allocated" if c >= cap_c else "mixed" if c else "idle"
            why = None
            if n["name"] == drain_node and t >= drain_at:
                state, why = ("draining" if c else "drained"), reason
            # Load follows the cores held (a job seldom keeps every core busy).
            load = round(c * rnd.uniform(0.7, 0.98) + rnd.uniform(0, 0.4), 2)
            in_use = m * rnd.uniform(0.35, 0.8) + cap_m * rnd.uniform(0.03, 0.08)
            out.append((t.isoformat(timespec="seconds"), n["name"], state, cap_c, c, load, cap_m, m,
                        int(cap_m - in_use), round(100 * c / cap_c, 1), round(100 * m / cap_m, 1),
                        n["partition"], why, f"gpu:{n['gpus']}" if n["gpus"] else "", 0 if why else 1))
            t += READ_EVERY
    return out


def gpu_busy(held: dict):
    """busy(node, t): how many of a node's GPUs jobs held at t."""
    # by start (a job still running, with no end, beside another starting then: 1.86.0)
    spans = {node: sorted(((s, e, g) for s, e, _c, _m, g in v if g), key=lambda x: x[0])
             for node, v in held.items()}

    def busy(node: str, t: datetime) -> int:
        return sum(g for s, e, g in spans.get(node, ()) if s <= t and (e is None or e > t))
    return busy


def io_of(rnd, j: Planned) -> tuple:
    """(nfs write GB, local write GB, io wait %, health, nfs share) for a job."""
    hours = (j.run_s or 0) / 3600
    total = hours * rnd.uniform(0.1, 3.0)
    share = rnd.uniform(0.05, 0.4) if j.partition != "gpu" else rnd.uniform(0.2, 0.7)
    health = rnd.uniform(0.75, 1.0) - share * 0.2 if j.failure_reason == 0 else rnd.uniform(0.1, 0.5)
    return (total * share, total * (1 - share), share * rnd.uniform(3, 20), health, share)


__all__ = ["FIRST_ID", "Planned", "at_now", "gpu_busy", "layout", "people", "plan", "readings"]
