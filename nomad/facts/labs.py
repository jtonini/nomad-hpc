"""The labs a person leads: who is in them, what their members ran, and the
lab's own machines and storage.

Lab-wide figures by default: how many members there are and how many ran
jobs, and the members' jobs taken together. ``names=True`` adds a row for each
member by NetID (``each``): how much a PI sees of each student is a decision
for the institution, and whoever calls with names has made it (the Console:
staff, and a lab's own PI, for that lab). Nor is a total one member's in
disguise: with ``min_others``, a total that rests on fewer than that many
members besides the one asking is left out, with how many ran jobs (a lab of
a PI and one student: the lab's total less the PI's own would be the
student's).

That protects against reading one member off one answer, not against
someone combining several: the difference between two windows, two labs, or
a site's total and a lab's can still come down to one person. The Console
narrows it (fixed windows for anyone but staff) but cannot close it; these
figures are not anonymised, and whoever decides what a PI may see should
know that. Labs, members and machines are nomad's
rules, the same as `nomad console roles` and the Console's My Lab:
[console.labs] and [console.storage] in nomad.toml, and the groups collector.

A member's jobs count wholly toward the lab, whatever they ran them for, and
someone in two labs counts in both: group membership is all nomad has to go
on (Slurm accounts, where a site keeps them per lab, would say more). Since
1.30.0, from the day the groups collector first saw them in the group (its
first_seen; a membership seen before nomad 1.11: always): a new student's
earlier jobs are not the lab's, as in nomad.facts.share.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime

from nomad.facts import jobs as jobfacts
from nomad.facts._common import MACHINE_STALE_MINUTES, age_minutes, envelope, fetch, columns, window


def _workstation(conn, host: str, now: datetime) -> dict:
    cols = columns(conn, "workstation_state")
    if not {"hostname", "timestamp"} <= cols:
        return {"name": host, "online": None, "last_seen": None}
    status = "status" if "status" in cols else "NULL AS status"
    row = fetch(conn, f"SELECT timestamp, {status} FROM workstation_state WHERE hostname = ? "
                      "ORDER BY timestamp DESC LIMIT 1", [host])
    if not row:
        return {"name": host, "online": None, "last_seen": None}
    when, state = row[0]["timestamp"], row[0]["status"]
    age = age_minutes(when, now)
    online = (age is not None and age <= MACHINE_STALE_MINUTES
              and (state is None or state in ("online", "degraded")))
    # When it last answered: the collector stores a record when it doesn't
    # too ("offline"), so the latest record isn't that (1.17.6).
    last_online = str(when) if state is None else None
    if state is not None:
        r = fetch(conn, "SELECT MAX(timestamp) AS t FROM workstation_state WHERE hostname = ? "
                        "AND status IN ('online', 'degraded')", [host])
        last_online = str(r[0]["t"]) if r and r[0]["t"] else None
    return {"name": host, "online": online, "status": state, "last_seen": str(when),
            "last_online": last_online}


def _storage(conn, acc, entry: str, now: datetime, sizes: dict) -> dict:
    """A lab's storage entry: a whole server (the storage collector's
    reading) or one export (as the lab's machines mount it; ``sizes`` from
    export_sizes() over all the lab's exports, so exports sharing a pool's
    free space say so)."""
    from nomad.config.access import server_state
    host, _, export = entry.partition(":")
    named = acc.servers.get(host)
    out = {"entry": entry, "server": host, "name": (named[0] if named and named[0] else host)}
    if not export:
        s = server_state(conn, host)
        if s is None:
            return {**out, "measured": False}
        age = age_minutes(s.when, now)
        return {**out, "measured": True, "status": s.status, "as_of": s.when,
                "stale": age is None or age > MACHINE_STALE_MINUTES,
                "total_bytes": s.total, "used_bytes": s.used, "free_bytes": s.free,
                "used_pct": s.used_pct}
    size = sizes.get(entry)
    if size is None:
        return {**out, "export": export, "measured": False}
    age = age_minutes(size.when, now)
    return {**out, "export": export, "measured": True, "as_of": size.when,
            "stale": age is None or age > MACHINE_STALE_MINUTES,
            "total_bytes": size.total, "used_bytes": size.used, "free_bytes": size.avail,
            "used_pct": size.used_pct,
            # free space counted once across these: datasets of one pool
            "shares_free_with": list(size.shares_free_with)}


def _now_by_member(conn: sqlite3.Connection, people: list, stale: set) -> dict:
    """{member: {"running": n, "pending": n}} now, leaving out sites that
    stopped reporting (their jobs may have ended long ago)."""
    from nomad.facts._common import chunks, site_label
    jcols = columns(conn, "jobs")
    if not {"state", "user_name"} <= jcols or not people:
        return {}
    site_col = ("source_site" if "source_site" in jcols else "cluster" if "cluster" in jcols
                else "NULL")
    states = sorted(jobfacts.ACTIVE)
    out: dict = {}
    for part in chunks(sorted(people)):
        for r in fetch(conn, f"SELECT user_name AS u, {site_col} AS s, state, COUNT(*) AS n FROM jobs "
                             f"WHERE state IN ({','.join('?' * len(states))}) "
                             f"AND user_name IN ({','.join('?' * len(part))}) GROUP BY 1, 2, 3",
                       states + part):
            if site_label(r["s"]) in stale:
                continue
            e = out.setdefault(r["u"], {"running": 0, "pending": 0})
            e[jobfacts.ACTIVE[r["state"]]] += r["n"]
    return out


def _each_member(conn, people: set, rows: list | None, ceilings: dict, stale: set) -> list:
    """A row per member: their finished jobs in the window and what they
    held and used, and their jobs now. Busiest (core-hours held) first."""
    by_user: dict = {}
    for r in rows or ():
        by_user.setdefault(r.get("user_name"), []).append(r)
    now = _now_by_member(conn, sorted(people), stale)
    out = []
    for user in sorted(people):
        st = jobfacts.summarize(by_user.get(user, []), ceilings) or {}
        cores, mem, gpus, waits = (st.get("core_hours") or {}, st.get("memory") or {},
                                   st.get("gpus") or {}, st.get("wait_minutes") or {})
        out.append({"user": user, "finished": st.get("finished", 0), "failed_pct": st.get("failed_pct"),
                    "core_hours": cores.get("requested"), "cpu_used_pct": cores.get("used_pct"),
                    "memory_used_pct": mem.get("used_pct"),
                    "gpu_hours": gpus.get("gpu_hours_requested"),
                    "wait_median_min": waits.get("median"),
                    **now.get(user, {"running": 0, "pending": 0})})
    out.sort(key=lambda e: (-(e["core_hours"] or 0), -(e["finished"] or 0), e["user"]))
    return out


def labs(conn: sqlite3.Connection | None, config: dict | None, netid: str | None = None,
         days: int = 30, now: datetime | None = None, groups: list | None = None,
         min_others: int = 0, names: bool = False, condos=None) -> dict:
    """The labs ``netid`` leads or is a research assistant of (or, for staff,
    the ``groups`` named), each
    with its members, their jobs over ``days`` taken together, its
    workstations and its storage. ``min_others``: leave out a total resting
    on fewer members than this besides ``netid`` (see the top of the file).
    ``names``: each member's own row too (``each``), and what needs the
    PI's attention now (``attention``, nomad.facts.attention); then no total
    is left out, since the rows show each member anyway. ``condos``:
    report.toml's condo settings (nomad.condo.config.load); each lab's own
    condos and their nodes now too (``condos``, nomad.facts.condos, 1.17.9)."""
    if names:
        min_others = 0
    from nomad.config.access import (access_from, export_sizes, members_lookup, membership_counts,
                                     workstation_tags)
    from nomad.facts.person import now_counts
    from nomad.edu.progress import memory_ceilings
    now = now or datetime.now()
    since, until, win = window(days, now)
    acc = access_from(config or {}, log=False)
    # No database: no group can be shown to exist, so only labs nomad.toml
    # lists count (as the Console's My Lab).
    exists = (lambda group: False)
    tagged = members_of = None
    if conn is not None:
        exists, members_of = members_lookup(conn)
        tagged = workstation_tags(conn, now)
    led = list(groups) if groups is not None else (
        acc.lab_groups(netid, exists, tagged) if netid else [])
    # [console.labs] not_labs (1.17.10): never a lab, whoever asks.
    led = [g for g in led if g not in acc.not_labs]
    # And those ``netid`` is a research assistant of now: seen as their PI
    # sees them (each says which: "as").
    assisted = [g for g in acc.assisted_groups(netid, members_of) if g not in led] \
        if groups is None and netid else []
    ceilings = memory_ceilings(conn) if conn is not None else {}
    if names and conn is not None:
        from nomad.config.attention import from_config
        from nomad.facts.attention import lab_attention
        attention = from_config(config)
        shared: dict = {}                       # what is waiting, who holds what: read once
        # Where data is: storage servers as [console.storage] names them, and
        # what each is -- of the machines the caller sees named (staff: all;
        # anyone else: sites, storage servers, nodes, and their labs' own).
        from nomad.facts.machines import visible
        mine = None
        if groups is None:
            mine = set()
            for g in led + assisted:
                listed = acc.resources.get(g, {})
                mine |= {str(x).partition(":")[0] for x in listed.get("storage", ())}
                mine |= set(listed.get("workstations", ())) | (tagged(g) if tagged else set())
        places = {}
        for server, (name, _note) in acc.servers.items():
            places[str(server).lower()] = (name or server, "")
            if name:
                places[str(name).lower()] = (name, "")
        for key, note in visible(conn, acc, mine, config).items():
            places[key] = (places.get(key, (None, ""))[0], note)
    out = envelope("lab", now, win)
    out["labs"] = []
    found_nodes: dict = {}                      # each cluster's nodes, read once for every lab
    for g in led + assisted:
        lab = {"group": g, "name": acc.lab_names.get(g) or g}
        if groups is None:
            lab["as"] = "assistant" if g in assisted else "pi"
        people = set(members_of(g)) if members_of is not None else set()
        if g in assisted:
            # A research assistant: the lab's members, less whoever leads it
            # (NetIDs compared in lower case: the groups data keeps the
            # directory's spelling).
            leaders = acc.leaders(g)
            people = {u for u in people if (u or "").strip().lower() not in leaders}
        if conn is not None:
            counts = membership_counts(conn, g)
            rows = jobfacts.finished_rows(conn, since, until, users=sorted(people))
            # A member's jobs from the day they joined (1.30.0): what they ran before was someone
            # else's business, and is counted as such in the lab's share of the clusters.
            from nomad.facts._common import parse_time
            from nomad.facts.share import _member_at, _member_spans
            spans = _member_spans(conn, g, people, acc.leaders(g) if g in assisted else ())
            if rows:
                rows = [r for r in rows if _member_at(spans, r.get("user_name"),
                                                      parse_time(r.get("start_time") or r.get("submit_time")))]
            stats = jobfacts.summarize(rows, ceilings)
            ran = {r.get("user_name") for r in rows or () if r.get("user_name")}
            me = {(netid or "").strip().lower()}
            few = 0 < len(ran - me) < min_others
            lab["members"] = {"current": len(people) if g in assisted else counts["members"],
                              # how many ran jobs is itself one member's news in a small lab
                              "ran_jobs": None if few else len(ran),
                              "no_longer_listed": counts["former"],
                              "listed_without_account": counts["no_account"]}
            if few:
                stats = {"finished": None, "suppressed": True,
                         "why": f"fewer than {min_others} members besides you ran jobs in the window"}
            lab["jobs"] = stats
            now_all = now_counts(conn, jobfacts.active(conn, users=sorted(people)), now)
            if names:
                lab["each"] = _each_member(conn, people, rows, ceilings, set(now_all["stale_sites"]))
            # Who is busy, at the sites the totals count (not ones gone quiet).
            busy = jobfacts.active_people(conn, sorted(people), exclude_sites=now_all["stale_sites"])
            if 0 < len(busy - me) < min_others:
                lab["now"] = {"running": None, "pending": None, "suppressed": True,
                              "why": f"fewer than {min_others} members besides you have jobs now"}
            else:
                lab["now"] = {"running": now_all["running"], "pending": now_all["pending"],
                              "stale_sites": now_all["stale_sites"]}
        listed = acc.resources.get(g, {})
        storage = sorted(listed.get("storage", ()))
        hosts = set(listed.get("workstations", ())) | (tagged(g) if tagged else set())
        hosts -= {s.partition(":")[0] for s in storage}
        if conn is not None:
            lab["workstations"] = [_workstation(conn, h, now) for h in sorted(hosts)]
            sizes = export_sizes(conn, [s for s in storage if ":" in s])
            lab["storage"] = [_storage(conn, acc, s, now, sizes) for s in storage]
        else:
            lab["workstations"] = [{"name": h, "online": None, "last_seen": None} for h in sorted(hosts)]
            lab["storage"] = [{"entry": s, "measured": False} for s in storage]
        # What each machine is, as nomad.toml says (1.17.7).
        for w in lab["workstations"]:
            if acc.note_of(w["name"]):
                w["note"] = acc.note_of(w["name"])
        for st in lab["storage"]:
            note = acc.note_of(st.get("server") or st["entry"].partition(":")[0]) or acc.note_of(st.get("name"))
            if note:
                st["note"] = note
        if condos is not None and conn is not None:
            # The lab's own condo nodes, as report.toml names them (1.17.9).
            import dataclasses
            from nomad.facts.condos import lab_condos
            # Whose a condo is counts every lab its owner leads, hidden ones
            # too (not_labs): hiding one never moves the condo onto another.
            every = dataclasses.replace(acc, not_labs=frozenset())
            lab["condos"] = lab_condos(conn, g, acc.leaders(g), condos, now, found=found_nodes,
                                       pattern=acc.group_pattern,
                                       labs_of=lambda n, every=every: every.lab_groups(n, exists, tagged))
        if names and conn is not None:
            # What needs the PI's attention now (nomad.facts.attention): with
            # each member by name only. Whom to help: not the one asking
            # (their own jobs and data are on their Home and My storage).
            others = {u for u in people if (u or "").strip().lower() != (netid or "").strip().lower()}
            lab["attention"] = lab_attention(
                conn, lab, others, ceilings, now, set((lab.get("now") or {}).get("stale_sites") or ()),
                settings=attention, rows=rows if days >= attention["days"] else None,
                shared=shared, places=places)
            lab["attention_days"] = attention["days"]
            if shared.get("unchecked"):
                # a check that couldn't be made (the storage readings, a busy database)
                lab["attention_unchecked"] = sorted(shared["unchecked"])
        out["labs"].append(lab)
    out["notes"] = [
        ("Each member by NetID (each), as well as the lab's totals." if names else
         "Lab-wide figures only; nothing here is about one member."),
        "Running and waiting leave out sites that stopped reporting.",
        "A member's jobs count wholly toward the lab, and someone in two labs counts in both.",
        "CPU and memory use are over the jobs nomad measured.",
    ]
    return out
