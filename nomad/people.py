# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""One person, several usernames (1.70.0): ``[usernames]`` in nomad.toml.

A person can have one username on some machines and another elsewhere: a
student is ``jdoe`` on the lab's machines and ``jd123`` on another school's
cluster where the lab has a condo. The hub files that site's rows under the
person's name as it merges them (nomad.db.delta_hub), so everything that reads
the hub's data (the Console's pages for them and for their PI, the lab's
members, the reports) sees one person; and when the Console acts at that site
as them (a job, a file), it does so as their username there
(nomad.submit.remote.call).

    [usernames]
    # their name here (the Console's) = { site = "their username there", ... }
    jdoe = { condo = "jd123" }

A site is a name of [[hub.sites]]. Only that site's rows are renamed, and only
in the columns that hold usernames (USER_COLUMNS); a value that isn't exactly
one of the usernames listed for that site is never touched.
"""

from __future__ import annotations

import re

# The columns, in any table, whose values are usernames.
USER_COLUMNS = frozenset({"user", "user_name", "username", "owner", "top_owner", "netid"})
_NAME = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,63}$")
_SITE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")


def _section(config) -> dict:
    raw = config.get("usernames") if isinstance(config, dict) else None
    return raw if isinstance(raw, dict) else {}


def parse(config) -> tuple[dict, list]:
    """({person: {site: username there}}, problems). An entry with a problem
    is left out whole: two people can't claim one username at one site, and a
    username that is someone's own name here isn't another's elsewhere."""
    raw = _section(config)
    problems = []
    if isinstance(config, dict) and "usernames" in config and not isinstance(config.get("usernames"), dict):
        problems.append("[usernames] should be a table: name = { site = \"username\" }")
    people = {}
    for person, sites in raw.items():
        if not isinstance(person, str) or not _NAME.match(person):
            problems.append(f"[usernames]: {str(person)[:40]!r} isn't a username")
            continue
        if not isinstance(sites, dict) or not sites:
            problems.append(f'[usernames] {person}: should be {{ site = "their username there" }}')
            continue
        mine, bad = {}, False
        for site, there in sites.items():
            if not isinstance(site, str) or not _SITE.match(site):
                problems.append(f"[usernames] {person}: {str(site)[:40]!r} isn't a site's name")
                bad = True
            elif not isinstance(there, str) or not _NAME.match(there):
                problems.append(f"[usernames] {person}: at {site}, {str(there)[:40]!r} isn't a username")
                bad = True
            elif there != person:
                mine[site] = there
        if not bad and mine:
            people[person] = mine

    # One username at one site belongs to one person; and a username that is
    # one of these people's own names isn't someone else's anywhere.
    claims = {}
    for person, sites in people.items():
        for site, there in sites.items():
            claims.setdefault((site, there), []).append(person)
    dropped = set()
    for (site, there), who in sorted(claims.items()):
        if len(who) > 1:
            problems.append(f"[usernames]: {there} at {site} is given to {', '.join(sorted(who))}: "
                            "left out for all of them")
            dropped.update((p, site) for p in who)
        elif there in people:
            problems.append(f"[usernames] {who[0]}: {there} at {site} is a person of its own in "
                            "[usernames]: left out")
            dropped.add((who[0], site))
    for person, site in dropped:
        people.get(person, {}).pop(site, None)
    return {p: s for p, s in people.items() if s}, problems


def by_site(config) -> dict:
    """{site: {username there: person}}: what the hub renames, site by site."""
    people, _problems = parse(config)
    out = {}
    for person, sites in people.items():
        for site, there in sites.items():
            out.setdefault(site, {})[there] = person
    return out


def at_site(person, site, config) -> str:
    """The person's username at ``site`` (their own name where none is set)."""
    if not isinstance(person, str) or not person:
        return person
    people, _problems = parse(config)
    return people.get(person, {}).get(site, person)


def unknown_sites(config) -> list:
    """Sites [usernames] names that aren't in [[hub.sites]] (a typo, or a site
    since taken out): nothing is renamed for them."""
    hub = config.get("hub") if isinstance(config, dict) and isinstance(config.get("hub"), dict) else {}
    known = {s.get("name") for s in hub.get("sites") or [] if isinstance(s, dict)}
    return sorted({site for sites in parse(config)[0].values() for site in sites} - known)
