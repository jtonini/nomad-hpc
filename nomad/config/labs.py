# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""`nomad lab`: a lab's machines and storage, in nomad.toml.

    add-machine LAB HOST   a workstation the workstation collector reaches,
                           tagged with the lab's group (department = "GROUP")
    add-nas LAB HOST       a NAS the storage collector reaches over ssh (its
                           pools' health and space), listed as the lab's
                           (LAB "shared": everyone's, listed for no lab)
    name LAB "NAME"        how the lab is shown ("Smith Lab")
    add-storage LAB SERVER[:/export]
                           storage the lab's machines mount, listed as the lab's
    lead LAB NETID         NETID leads LAB too (a co-PI, a lab manager); with
                           remove=True, no longer
    assistant LAB NETID    NETID is a research assistant of LAB: sees it as
                           its PI does while one of its members; with
                           remove=True, no longer
    hide LAB               LAB is never a lab ([console.labs] not_labs): a
                           service account's group, a mistyped one; with
                           remove=True, a lab again by nomad's rules (1.17.10)
    remove LAB HOST        out of all of these for that lab

A workstation's lab travels with its data (the tag), so add-machine is done
where it is collected. The listing of storage, and the storage servers'
names and notes, are read by the Console's machine (the hub). On a host
that is both, as when the hub collects a lab with no head node of its own,
one command does all of it.

Each function edits a TomlEdit and returns what it changed, in words; a
LabError says why nothing should be written.
"""
from __future__ import annotations

import re

from nomad.config.edit import TomlEdit

WS_SECTION = ("collectors", "workstation")
ST_SECTION = ("collectors", "storage")
RESOURCES = ("console", "labs", "resources")
NAMES = ("console", "storage")
LABS = ("console", "labs")
LEADS = LABS + ("leads",)
ASSISTANTS = LABS + ("assistants",)
MACHINES = ("console", "machines")


class LabError(Exception):
    pass


# The LAB of storage that is everyone's: collected, listed for no lab.
SHARED = "shared"


# A host as nomad reaches it over ssh: a name or an address, no user@ (the
# user comes from ~/.ssh/config), nothing a shell would read.
_HOST = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._-]*$")


def _host(host: str) -> str:
    host = host.strip()
    if "@" in host:
        raise LabError(f"{host}: give the host alone; to log in as another user (root, "
                       f"say), set it in ~/.ssh/config: Host {host.split('@', 1)[1]} / User "
                       f"{host.split('@', 1)[0]}")
    if not _HOST.match(host):
        raise LabError(f"{host}: not a host name or address nomad can use")
    return host


def _no_inline(edit: TomlEdit, path: tuple, what: str) -> None:
    if edit.defined_inline(path):
        raise LabError(f"{'.'.join(path)} is written inline in {edit.path.name} ({what}); "
                       "write it as tables, or change it by hand")


def lab_group(config: dict, lab: str) -> str:
    """The lab's group: LAB itself when it has a $ or there is no
    group_pattern, else the pattern with LAB as the NetID ("shared" stays
    "shared")."""
    lab = lab.strip()
    if lab.lower() == SHARED:
        return SHARED
    labs = (config.get("console") or {}).get("labs") if isinstance(config.get("console"), dict) else None
    pattern = (labs.get("group_pattern") or "") if isinstance(labs, dict) else ""
    pattern = pattern if isinstance(pattern, str) else ""
    if "$" in lab or "{netid}" not in pattern:
        return lab
    return pattern.strip().replace("{netid}", lab.lower())


def _get(data: dict, path: tuple):
    for k in path:
        if not isinstance(data, dict):
            return None
        data = data.get(k)
    return data


def _list_path(data: dict, section: tuple, key: str) -> tuple:
    """Where the list of hosts lives: [[section.key]]. For storage devices,
    the old top-level [[storage_devices]] when only that is there (the
    storage collector still reads it then, and an entry added elsewhere would
    hide it). The workstation collector never read a top-level list."""
    if (key == "storage_devices" and _get(data, section + (key,)) is None
            and data.get(key)):
        return (key,)
    return section + (key,)


def _entries(data: dict, path: tuple) -> list:
    return [e for e in (_get(data, path) or []) if isinstance(e, dict)]


def _enable(edit: TomlEdit, section: tuple, what: str, changes: list) -> None:
    table = _get(edit.data, section)
    if isinstance(table, dict) and table.get("enabled") is False:
        raise LabError(f"[{'.'.join(section)}] has enabled = false here; set it to true "
                       f"by hand if {what} should run on this host")
    if not isinstance(table, dict) or "enabled" not in table:
        edit.insert_key(section, "enabled", True)
        changes.append(f"[{'.'.join(section)}] enabled = true")


def _resources(data: dict, group: str) -> dict:
    table = _get(data, RESOURCES + (group,)) or {}
    out = {}
    for k in ("workstations", "storage"):
        v = table.get(k) or []
        out[k] = [v] if isinstance(v, str) else [x for x in v if isinstance(x, str)]
    return out


def _set_resources(edit: TomlEdit, group: str, res: dict, name: str | None = None) -> None:
    """The lab's table: its name (kept unless given) and lists."""
    _no_inline(edit, RESOURCES + (group,), f'the "{group}" lab')
    if name is None:
        name = (_get(edit.data, RESOURCES + (group,)) or {}).get("name")
    body = {"name": name} if isinstance(name, str) and name else {}
    body.update({k: v for k, v in res.items() if v})
    edit.set_table(RESOURCES + (group,), body)


def set_name(edit: TomlEdit, group: str, name: str) -> list:
    if group == SHARED:
        raise LabError('"shared" is not a lab; give the PI\'s NetID or the lab\'s group')
    name = " ".join(name.split())
    old = (_get(edit.data, RESOURCES + (group,)) or {}).get("name")
    if old == (name or None):
        return []
    _set_resources(edit, group, _resources(edit.data, group), name)
    return [f'{group}: shown as "{name}"' if name else f"{group}: shown by its group"]


def _listing_groups(data: dict, server: str) -> list:
    """The labs whose storage lists this server, alone or by an export."""
    return sorted(g for g, t in (_get(data, RESOURCES) or {}).items()
                  if isinstance(t, dict) and any(
                      x == server or x.startswith(server + ":")
                      for x in ([t.get("storage")] if isinstance(t.get("storage"), str)
                                else t.get("storage") or [])))


def _set_name(edit: TomlEdit, server: str, name: str | None, note: str | None,
              changes: list) -> None:
    if name is None and note is None:
        return
    old = _get(edit.data, NAMES + (server,)) or {}
    new = {"name": old.get("name", ""), "note": old.get("note", "")}
    if name is not None:
        new["name"] = name.strip()
    if note is not None:
        new["note"] = " ".join(note.split())
    body = {k: v for k, v in new.items() if v}
    if body != {k: v for k, v in old.items() if k in ("name", "note") and v}:
        edit.set_table(NAMES + (server,), body)
        changes.append(f'{server}: ' + ", ".join(f'{k} "{v}"' for k, v in body.items()))


_NOTE_LINE = re.compile(r"""^(\s*note\s*=\s*)("(?:[^"\\]|\\.)*"|'[^']*')(\s*#.*)?\s*$""")


def set_machine_note(edit: TomlEdit, name: str, note: str) -> list:
    """What a machine is, in [console.machines."NAME"] (1.17.7): shown
    beside its name wherever nomad and the Console name it. An empty note
    takes the description away. Only the note line changes: the table's
    other keys and comments stay. An existing table for the machine, in any
    case, is the one changed; a new one goes after the last machine's (or
    the storage servers')."""
    from nomad.config.access import _MACHINE, NOTE_MAX, clean_note
    from nomad.config.edit import lines_of, value
    n = name.strip()
    if not _MACHINE.match(n):
        raise LabError(f"{name!r}: not a machine's name (letters, digits, '.', '-', '_'), "
                       "as nomad shows it")
    note = clean_note(note or "")
    if len(note) > NOTE_MAX:
        raise LabError(f"the note is {len(note)} characters; keep it to {NOTE_MAX} at most: a line "
                       "beside a name")
    tables = _get(edit.data, MACHINES) or {}
    if not isinstance(tables, dict):
        raise LabError("console.machines isn't a table here; change it by hand")
    from nomad.config.access import access_from
    names = access_from(edit.data, log=False).aliases(n)      # a storage server's address and name
    same = [k for k in tables if k.lower() in names]
    if len(same) > 1:
        raise LabError(f"{', '.join(same)}: one machine described {len(same)} times (its names, "
                       "compared without case); keep one by hand first")
    key = same[0] if same else n
    path = MACHINES + (key,)
    if edit.assigned(path):
        raise LabError(f"console.machines.{key} is written inline in {edit.path.name} (a value, not a "
                       f'[console.machines."{key}"] table); change it by hand')
    table = tables.get(key)
    if table is not None and not isinstance(table, dict):
        raise LabError(f"console.machines.{key} isn't a table; change it by hand")
    old = table.get("note") if isinstance(table, dict) and isinstance(table.get("note"), str) else ""
    if clean_note(old) == note:
        return []
    lines = [i for i, t, k in edit.key_lines() if t == path and k == ("note",)]
    if lines:
        text_lines = lines_of(edit.text)
        m = _NOTE_LINE.match(text_lines[lines[0]].rstrip("\r\n"))
        if not m or m.group(2).startswith(('"""', "'''")):
            raise LabError(f'{key}\'s note isn\'t a plain note = "..." line; change it by hand')
        if note:
            end = "\n" if text_lines[lines[0]].endswith("\n") else ""
            text_lines[lines[0]] = f"{m.group(1)}{value(note)}{m.group(3) or ''}{end}"
            edit.text = "".join(text_lines)
        elif not {k for k in table if k != "note"}:
            # Nothing else in it: the table goes, its comments above the note with it.
            head = next(b[0] for b in edit._blocks()[1] if b[2] == path and not b[3])
            before = edit.text
            edit.text = "".join(text_lines[:head] + text_lines[lines[0] + 1:]).lstrip("\n") \
                if head == 0 else "".join(text_lines[:head]).rstrip("\n") + "\n" + (
                    "\n" + "".join(text_lines[lines[0] + 1:]).lstrip("\n")
                    if "".join(text_lines[lines[0] + 1:]).strip() else "")
            try:
                _ = edit.data                # it must still read
            except Exception:
                edit.text = before
                raise LabError(f"{key}'s table couldn't be taken out cleanly; change it by hand")
        else:
            edit.remove_line(lines[0])
    elif note:
        if table is not None:
            edit.insert_key(path, "note", note)
        else:
            blocks = edit._blocks()[1]
            after = next((b[2] for b in reversed(blocks) if not b[3] and b[2][:2] == MACHINES
                          and len(b[2]) >= 3), None) or \
                next((b[2] for b in reversed(blocks) if not b[3] and b[2][:2] == NAMES and len(b[2]) == 3), None)
            edit.set_table(path, {"note": note}, after=after)
    import json
    return [f"{key}: {json.dumps(note, ensure_ascii=False)}" if note else f"{key}: no description"]


def check_machine_note(name: str, note: str):
    """A check for TomlEdit.save after set_machine_note."""
    from nomad.config.access import clean_note
    n = name.strip().lower()
    want = clean_note(note or "")

    def check(data: dict) -> bool:
        from nomad.config.access import access_from
        names = access_from(data, log=False).aliases(n)
        tables = _get(data, MACHINES) or {}
        got = [t.get("note") for k, t in tables.items() if k.lower() in names and isinstance(t, dict)]
        return (got == [want]) if want else all(not g for g in got)
    return check


def add_machine(edit: TomlEdit, group: str, host: str) -> list:
    host = _host(host)
    data = edit.data
    st = _list_path(data, ST_SECTION, "storage_devices")
    if any(e.get("hostname") == host for e in _entries(data, st)):
        raise LabError(f"{host} is collected here as a NAS; `nomad lab remove` it first "
                       "if it is a workstation")
    path = _list_path(data, WS_SECTION, "workstations")
    listed = {e.get("hostname"): e.get("department") for e in _entries(data, path)}
    changes = []
    if listed.get(host) == group:
        return changes
    _no_inline(edit, path, "the workstations")
    _enable(edit, WS_SECTION, "the workstation collector", changes)
    if host in listed:
        edit.remove_entries(path, hostname=host)
        changes.append(f"{host}: tagged {group} (was {listed[host] or 'untagged'})")
    else:
        changes.append(f"{host}: a workstation collected here, tagged {group}")
    edit.add_entry(path, {"hostname": host, "department": group})
    return changes


def add_nas(edit: TomlEdit, group: str, host: str, kind: str = "zfs",
            paths: list | None = None, name: str | None = None,
            note: str | None = None) -> list:
    host = _host(host)
    data = edit.data
    changes = []
    ws = _list_path(data, WS_SECTION, "workstations")
    if any(e.get("hostname") == host for e in _entries(data, ws)):
        edit.remove_entries(ws, hostname=host)
        changes.append(f"{host}: no longer collected as a workstation (a NAS is storage)")
    path = _list_path(edit.data, ST_SECTION, "storage_devices")
    current = [e for e in _entries(edit.data, path) if e.get("hostname") == host]
    entry = {"hostname": host, "type": kind, **({"paths": list(paths)} if paths else {})}
    # Everyone's storage says so, so that taking it off a lab never stops it
    # being collected (the collector ignores the key).
    if group == SHARED or any(e.get("shared") is True for e in current):
        entry["shared"] = True
    if current != [entry]:
        _no_inline(edit, path, "the storage devices")
        _enable(edit, ST_SECTION, "the storage collector", changes)
        edit.remove_entries(path, hostname=host)
        edit.add_entry(path, entry)
        changes.append(f"{host}: a NAS collected here ({kind}"
                       + (f", paths {', '.join(paths)}" if paths else "") + ")")
    if group == SHARED:
        _set_name(edit, host, name, note, changes)
    else:
        changes += add_storage(edit, group, host, name, note)
    return changes


def add_storage(edit: TomlEdit, group: str, target: str, name: str | None = None,
                note: str | None = None) -> list:
    if group == SHARED:
        raise LabError('"shared" storage is listed for no lab: add-storage needs a lab; '
                       "a shared NAS is added with add-nas shared HOST")
    server, _, export = target.strip().partition(":")
    if not server or (":" in target and not export.startswith("/")):
        raise LabError(f"{target}: a storage server, or server:/export as the lab's "
                       "machines mount it")
    _host(server)
    target = target.strip()
    changes = []
    res = _resources(edit.data, group)
    if target not in res["storage"]:
        res["storage"].append(target)
        _set_resources(edit, group, res)
        changes.append(f"{group}: storage {target}")
    _set_name(edit, server, name, note, changes)
    return changes


def remove(edit: TomlEdit, group: str, host: str) -> list:
    data = edit.data
    changes = []
    if group == SHARED:
        st = _list_path(data, ST_SECTION, "storage_devices")
        if any(e.get("hostname") == host for e in _entries(data, st)):
            listing = _listing_groups(data, host)
            if listing:
                raise LabError(f"{host} is listed for {', '.join(listing)}; remove it "
                               "from those labs first")
            edit.remove_entries(st, hostname=host)
            changes.append(f"{host}: no longer collected as a NAS")
        return changes
    ws = _list_path(data, WS_SECTION, "workstations")
    for e in _entries(data, ws):
        if e.get("hostname") == host:
            if e.get("department") not in (group, None, ""):
                raise LabError(f"{host} is tagged {e.get('department')}, not {group}; "
                               "nothing changed")
            edit.remove_entries(ws, hostname=host)
            changes.append(f"{host}: no longer collected as a workstation")
    st = _list_path(edit.data, ST_SECTION, "storage_devices")
    device = [e for e in _entries(edit.data, st) if e.get("hostname") == host]
    if device:
        others = [g for g in _listing_groups(edit.data, host) if g != group]
        if others:
            changes.append(f"{host}: still collected as a NAS (listed for {', '.join(others)} "
                           "too)")
        elif any(e.get("shared") is True for e in device):
            changes.append(f"{host}: still collected as a NAS (shared)")
        else:
            edit.remove_entries(st, hostname=host)
            changes.append(f"{host}: no longer collected as a NAS")
    res = _resources(edit.data, group)
    kept = {k: [x for x in v if x != host and not x.startswith(host + ":")]
            for k, v in res.items()}
    gone = [x for k in res for x in res[k] if x not in kept[k]]
    if gone:
        _set_resources(edit, group, kept)
        changes.append(f"{group}: no longer lists {', '.join(gone)}")
    return changes


# A NetID as the Console signs people in: no domain, nothing a shell would read.
_NETID = re.compile(r"^[a-z0-9_][a-z0-9._-]*$")


def leads_of(data: dict) -> dict:
    """{netid: [groups]} from [console.labs] leads, as access_from() reads it
    (NetIDs lower-cased, a single group string taken as a list of one)."""
    raw = _get(data, LEADS)
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    for who, groups in raw.items():
        if isinstance(groups, str):
            groups = [groups]
        if not isinstance(who, str) or not isinstance(groups, list):
            continue
        n = who.strip().lower()
        for g in groups:
            if isinstance(g, str) and g.strip() and g.strip() not in out.setdefault(n, []):
                out[n].append(g.strip())
    return out


def _write_leads(edit: TomlEdit, new: dict) -> None:
    """[console.labs.leads] holding ``new`` (gone when empty), right after
    [console.labs]. An inline ``leads = {...}`` line there (nomad.toml.example
    has ``leads = {}``) is replaced by the table; any other way of writing it
    is left for a person."""
    for i, table, k in reversed(edit.key_lines()):
        if table == LABS and k == ("leads",):
            try:
                edit.remove_line(i)
            except ValueError as e:
                raise LabError(f"{e}; change leads by hand") from e
    clash = edit.assigned(LEADS)
    if clash:
        raise LabError(f"leads is written as values in {edit.path.name} (line {clash[0] + 1}): "
                       "write it as [console.labs.leads] or change it by hand")
    edit.set_table(LEADS, new, after=LABS)


def set_lead(edit: TomlEdit, group: str, netid: str, remove: bool = False) -> list:
    """NETID leads GROUP too (or, remove=True, no longer) through
    [console.labs] leads. Whom group_pattern already makes the PI is not
    listed again -- unless GROUP is a course this term, a class rather than
    a lab (nomad.config.access, lab_now): then the entry keeps it their lab
    as well."""
    if group == SHARED:
        raise LabError('"shared" is not a lab; give the PI\'s NetID or the lab\'s group')
    n = netid.strip().lower()
    if not _NETID.match(n):
        raise LabError(f"{netid}: not a NetID (no domain, no @)")
    current = leads_of(edit.data)
    groups = list(current.get(n, []))
    if remove:
        if group not in groups:
            return []
        groups.remove(group)
    else:
        import dataclasses
        from nomad.config.access import access_from
        # A lab or a class by the rules, whether or not not_labs hides it:
        # the entry must still be right when it is shown again.
        acc = dataclasses.replace(access_from(edit.data, log=False), not_labs=frozenset())
        if group in groups or (acc.group_pattern and acc.lab_now(group)
                               and acc.group_pattern.replace("{netid}", n) == group):
            return []
        groups.append(group)
    new: dict = {}
    for who, gs in current.items():
        if who != n:
            new[who] = gs
        elif groups:
            new[who] = groups
    if n not in current and groups:
        new[n] = groups
    _write_leads(edit, new)
    return [f"{n} no longer leads {group}" if remove else f"{n} leads {group}"]


NOT_LABS = "not_labs"


def not_labs_of(data: dict) -> list:
    """[console.labs] not_labs as access_from() reads it (a single string
    taken as a list of one), in the file's order."""
    raw = (_get(data, LABS) or {}).get(NOT_LABS) if isinstance(_get(data, LABS), dict) else None
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return list(dict.fromkeys(g.strip() for g in raw if isinstance(g, str) and g.strip()))


_NOT_LABS_LINE = re.compile(r"""^(\s*not_labs\s*=\s*)(\[[^\]\n]*\])(\s*#.*)?\s*$""")


def set_not_lab(edit: TomlEdit, group: str, remove: bool = False) -> list:
    """GROUP is never a lab (1.17.10), whatever nomad's rules say: not on
    the Console's Labs page or in its search, led by nobody, assisted by
    nobody. remove=True: off the list, a lab again by the rules. Only the
    ``not_labs = [...]`` line of [console.labs] changes, where it is, its
    comment kept (a new one goes first in the table); a list spread over
    several lines, entries that aren't group names, or [console.labs]
    written inline are left for a person."""
    from nomad.config.edit import lines_of, loads, value
    g = group.strip()
    if g.lower() == SHARED:
        raise LabError('"shared" is not a lab; give the lab\'s group or the PI\'s NetID')
    if not g:
        raise LabError("give the group")
    if any(c.isspace() for c in g):
        raise LabError(f"{g!r}: a group's name has no spaces (give the group, or the lab's name "
                       "as `nomad lab show` prints it)")
    labs = _get(edit.data, LABS)
    raw = labs.get(NOT_LABS) if isinstance(labs, dict) else None
    if raw is not None and not (isinstance(raw, str) or (
            isinstance(raw, list) and all(isinstance(x, str) and x.strip() for x in raw))):
        raise LabError(f"[console.labs] {NOT_LABS} in {edit.path.name} isn't a list of group names: "
                       "fix it by hand first")
    current = not_labs_of(edit.data)
    if remove:
        if g not in current:
            return []
        new = [x for x in current if x != g]
    else:
        if g in current:
            return []
        new = current + [g]
    own = [i for i, table, k in edit.key_lines() if table == LABS and k == (NOT_LABS,)]
    clash = [i for i in edit.assigned(LABS + (NOT_LABS,)) if i not in own]
    if clash or len(own) > 1:
        raise LabError(f"{NOT_LABS} is written another way in {edit.path.name} "
                       f"(line {(clash or own)[0] + 1}): change it by hand")
    if own:
        lines = lines_of(edit.text)
        i = own[0]
        m = _NOT_LABS_LINE.match(lines[i].rstrip("\n"))
        try:
            same = m is not None and loads(f"x = {m.group(2)}")["x"] == (
                [raw] if isinstance(raw, str) else raw)
        except Exception:
            same = False
        if isinstance(raw, str) and m is None:
            m2 = re.match(r"""^(\s*not_labs\s*=\s*)("[^"\n]*"|'[^'\n]*')(\s*#.*)?\s*$""",
                          lines[i].rstrip("\n"))
            same, m = m2 is not None, m2
        if not same:
            raise LabError(f"the {NOT_LABS} line of {edit.path.name} (line {i + 1}) goes on over "
                           "several lines or isn't plain: change it by hand")
        head, comment = m.group(1), m.group(3) or ""
        if new or comment:
            lines[i] = f"{head}{value(new)}{comment}\n"
        else:
            del lines[i]
        edit.text = "".join(lines)
    elif new:
        edit.insert_key(LABS, NOT_LABS, new)
    return [f"{g}: a lab again by nomad's rules" if remove
            else f"{g}: not a lab (not shown in the Console; nobody leads it)"]


def check_not_lab(before: dict, group: str, remove: bool = False):
    """For TomlEdit.save: the file reads back with GROUP listed (or not),
    the list otherwise as it was, and nothing else changed."""
    import copy
    g = group.strip()
    current = not_labs_of(before)
    want = [x for x in current if x != g] if remove else current + ([g] if g not in current else [])

    def rest(d):
        d = copy.deepcopy(d)
        console = d.get("console")
        labs_t = console.get("labs") if isinstance(console, dict) else None
        if isinstance(labs_t, dict):
            labs_t.pop(NOT_LABS, None)
            if not labs_t:
                console.pop("labs")
        if isinstance(console, dict) and not console:
            d.pop("console")
        return d

    def check(data: dict) -> bool:
        from nomad.config.access import access_from
        return (rest(data) == rest(before) and not_labs_of(data) == want
                and (g in access_from(data, log=False).not_labs) != remove)
    return check


def assistants_of(data: dict) -> dict:
    """{group: [netids]} from [console.labs.assistants], as access_from()
    reads it (NetIDs lower-cased, a single string taken as a list of one)."""
    raw = _get(data, ASSISTANTS)
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    for group, people in raw.items():
        if isinstance(people, str):
            people = [people]
        if not isinstance(group, str) or not isinstance(people, list):
            continue
        g = group.strip()
        for who in people:
            n = who.strip().lower() if isinstance(who, str) else ""
            if n and n not in out.setdefault(g, []):
                out[g].append(n)
    return {g: v for g, v in out.items() if v}


def set_assistant(edit: TomlEdit, group: str, netid: str, remove: bool = False) -> list:
    """NETID is a research assistant of GROUP (or, remove=True, no longer):
    [console.labs.assistants], a table of its own right after
    [console.labs] (gone when empty). Other ways of writing it are left for
    a person."""
    if group == SHARED:
        raise LabError('"shared" is not a lab; give the PI\'s NetID or the lab\'s group')
    n = netid.strip().lower()
    if not _NETID.match(n):
        raise LabError(f"{netid}: not a NetID (no domain, no @)")
    raw = _get(edit.data, ASSISTANTS)
    if raw is not None and not isinstance(raw, dict):
        raise LabError("assistants is not a table of labs: change it by hand")
    for key, people in (raw or {}).items():
        if not (isinstance(people, str) or (isinstance(people, list)
                                            and all(isinstance(x, str) for x in people))):
            # Rewriting the table would lose it: left for a person.
            raise LabError(f"assistants has an entry nomad can't read ({key!r} = {people!r}): "
                           "fix it by hand first")
    current = assistants_of(edit.data)
    people = list(current.get(group, []))
    if remove:
        if n not in people:
            return []
        people.remove(n)
    else:
        if n in people:
            return []
        people.append(n)
    new = {g: v for g, v in current.items() if g != group}
    if people:
        new[group] = people
    for i, table, k in reversed(edit.key_lines()):
        if table == LABS and k == ("assistants",):
            try:
                edit.remove_line(i)
            except ValueError as e:
                raise LabError(f"{e}; change assistants by hand") from e
    clash = edit.assigned(ASSISTANTS)
    if clash or edit.defined_inline(ASSISTANTS):
        raise LabError(f"assistants is written as values in {edit.path.name}"
                       + (f" (line {clash[0] + 1})" if clash else "")
                       + ": write it as [console.labs.assistants] or change it by hand")
    edit.set_table(ASSISTANTS, dict(sorted(new.items())), after=LEADS if _get(edit.data, LEADS) else LABS)
    return [f"{n} is no longer a research assistant of {group}" if remove
            else f"{n} is a research assistant of {group}"]


def check_assistant(before: dict, group: str, netid: str, remove: bool = False):
    """A check for TomlEdit.save after set_assistant: the file as it would be
    has NETID among GROUP's research assistants (``remove``: not), GROUP's
    others and every other lab's as they were, and the rest of the file
    reading as it did (``before``: the file's data when it was read). For
    `nomad lab assistant` and the Console."""
    import copy
    n = netid.strip().lower()

    def without(d):
        d = copy.deepcopy(d)
        console = d.get("console")
        labs_t = console.get("labs") if isinstance(console, dict) else None
        if isinstance(labs_t, dict):
            labs_t.pop("assistants", None)
            if not labs_t:
                console.pop("labs")
        if isinstance(console, dict) and not console:
            d.pop("console")
        return d
    rest = without(before)
    was = assistants_of(before)

    def check(d):
        now = assistants_of(d)
        got = now.get(group, [])
        if (n in got) == remove:
            return False
        if [x for x in got if x != n] != [x for x in was.get(group, []) if x != n]:
            return False
        if {g: v for g, v in now.items() if g != group} != {g: v for g, v in was.items() if g != group}:
            return False
        return without(d) == rest
    return check


def summary(config: dict, group: str | None = None) -> list:
    """What nomad.toml here says about labs, as lines."""
    ws = _entries(config, _list_path(config, WS_SECTION, "workstations"))
    nas = _entries(config, _list_path(config, ST_SECTION, "storage_devices"))
    res = _get(config, RESOURCES) or {}
    names = _get(config, NAMES) or {}
    led = leads_of(config)
    helpers = assistants_of(config)
    from nomad.config.access import access_from
    note_of = access_from(config, log=False).note_of            # what each machine is (1.17.7)
    hidden = not_labs_of(config)
    groups = sorted({e.get("department") for e in ws if e.get("department")} | set(res)
                    | {g for gs in led.values() for g in gs} | set(helpers))
    if group == SHARED:
        groups = []
    elif group:
        groups = [g for g in groups if g == group] or [group]
    lines = []
    for g in groups:
        shown = (_get(config, RESOURCES + (g,)) or {}).get("name")
        lines.append(f"{shown} ({g}):" if shown else f"{g}:")
        machines = sorted(e.get("hostname") for e in ws if e.get("department") == g)
        listed = _resources(config, g)
        if machines:
            lines.append(f"  workstations collected here: {', '.join(machines)}")
        if listed["workstations"]:
            lines.append(f"  workstations listed for the Console: {', '.join(listed['workstations'])}")
        shown_hosts = {}
        for host in sorted(set(machines) | set(listed["workstations"])):
            shown_hosts.setdefault(host.lower(), host)
        for host in shown_hosts.values():
            if note_of(host):
                lines.append(f"    {host}: {note_of(host)}")
        for target in listed["storage"]:
            server = target.partition(":")[0]
            n = names.get(server) or {}
            label = (f"{n.get('name')} ({target})" if n.get("name") not in (None, "", target)
                     else target)
            here = next((e for e in nas if e.get("hostname") == server), None)
            said = note_of(server)
            lines.append(f"  storage: {label}" + (f", {said}" if said else "")
                         + (f"; a NAS collected here ({here.get('type', 'zfs')})" if here else ""))
        also = sorted(who for who, gs in led.items() if g in gs)
        if also:
            lines.append(f"  also led by: {', '.join(also)}")
        if helpers.get(g):
            lines.append(f"  research assistants: {', '.join(helpers[g])}")
        if g in hidden:
            lines.append("  not a lab ([console.labs] not_labs): the Console doesn't show it")
        if lines[-1] in (f"{g}:", f"{shown} ({g}):"):
            lines.append("  nothing here")
    if hidden and not group:
        lines.append(f"not labs ([console.labs] not_labs, not shown): {', '.join(hidden)}")
    untagged = sorted(e.get("hostname") for e in ws if not e.get("department"))
    if untagged and not group:
        lines.append(f"workstations collected here with no lab: {', '.join(untagged)}")
    other_nas = sorted(e.get("hostname") for e in nas
                       if e.get("shared") is True
                       or not any(e.get("hostname") == t.partition(":")[0]
                                  for r in res.values() if isinstance(r, dict)
                                  for t in (r.get("storage") or [])))
    if other_nas and group in (None, SHARED):
        lines.append("shared NAS collected here (no lab): " + ", ".join(
            f"{h}, {names[h]['note']}" if (names.get(h) or {}).get("note") else h
            for h in other_nas))
    return lines
