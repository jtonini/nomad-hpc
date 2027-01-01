"""Who is asking, and what may they see.

Until now the login screen gated the interface, not the data: no data route
asked for a token, so anything reachable on the port was readable by anyone.
These dependencies are how a route says "an authenticated caller" or "and this
is the slice of people they may see".

Scope, deliberately:
  admin    — everything
  operator — everything (they run the systems; the distinction from admin is
             about changing settings, not about seeing data)
  viewer   — themselves, plus the members of the labs they lead: by nomad's
             rules ([console.labs] in nomad.toml on this machine), the same
             labs as their "My Lab" page. GROUPS_PATTERN, where a site set
             it, still adds the members of a group named for them.

Aggregate figures — capacity, queue waits, utilization — are NOT scoped. They
identify nobody, and making them widely visible is the point: it turns the
resource conversation into a shared one rather than an assertion.

A viewer who leads a lab (a PI) also sees that lab's machines: its
workstations and storage, by nomad's own rules ([console.labs] and
[console.storage] in nomad.toml on this machine -- the same answer as
`nomad console roles NETID`). lab_scope() says which; the diagnostics routes
use it for the "My Lab" page.

A research assistant of a lab (fix 59: [console.labs.assistants], nomad
1.17.5) sees it as its PI does -- its people, machines and storage -- while
they are one of its members; each lab in the scope says which the caller is
("as": "pi" or "assistant"). Only the PI and administrators make someone an
assistant (POST /api/v1/lab/assistant).
"""

import logging

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from nomad.console.app.api.routes.auth import _verify_token, current_identity
from nomad.console.app.core.config import settings
from nomad.console.app.services.database import query

_security = HTTPBearer(auto_error=False)


async def require_user(
    credentials: HTTPAuthorizationCredentials = Depends(_security),
) -> dict:
    """The authenticated caller, or 401. Use on every route serving data."""
    if not credentials:
        raise HTTPException(status_code=401, detail="Authentication required")
    payload = _verify_token(credentials.credentials)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired session")
    # The role comes from nomad.toml and users.json as they are now, not
    # from the token: a deleted account stops working, and a changed role
    # applies, at once (app.services.roles).
    who = current_identity(payload)
    if not who:
        raise HTTPException(status_code=401, detail="This account no longer exists")
    # An administrator viewing as someone (fix 57): noted for the request.
    from nomad.console.app.services.viewing import viewing_as
    viewing_as.set(who.get("view_as_by"))
    return who


async def require_admin(caller: dict = Depends(require_user)) -> dict:
    """The authenticated caller if they are an administrator, or 403.

    For anything that changes configuration or runs commands with the
    Console's own credentials. Operators see everything but change nothing.
    """
    if caller.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Administrator access required")
    return caller


async def require_operator(caller: dict = Depends(require_user)) -> dict:
    """The caller if they run the systems (operator or admin), or 403.

    For pages that show the whole installation rather than one person's
    work. The sidebar hides them from viewers; this makes the API agree.
    """
    if caller.get("role") not in ("admin", "operator"):
        raise HTTPException(status_code=403,
                            detail="Available to operators and administrators only")
    return caller


async def visible_users(caller: dict) -> list | None:
    """Usernames this caller may see individually; None means no limit.

    None rather than a list of everyone: the caller can then omit the filter
    entirely instead of building an IN clause with thousands of names.
    """
    if caller.get("role") in ("admin", "operator"):
        return None

    me = caller.get("username")
    allowed = {me}

    # The labs they lead, by nomad's rules: the same labs as their My Lab
    # page, so a PI sees the same lab on Trajectory, Recommendations and the
    # job pages as on My Lab, decided in one place (nomad.toml).
    scope = await lab_scope(caller)
    if scope:
        allowed.update(scope.get("people", ()))

    # The older rule, for sites that set it: a group named for the caller is
    # their own. The naming convention is site-specific, so it is a setting.
    pattern = settings.GROUPS_PATTERN
    if pattern:
        rows = await query(
            "SELECT DISTINCT group_name FROM group_membership WHERE username = ?",
            (me,),
        )
        import re
        hidden = _not_labs()
        for row in rows:
            name = row["group_name"] or ""
            if not re.search(pattern, name) or name in hidden:
                continue
            # "tyoung$" is Yang's group; only Yang sees the whole of it.
            if re.sub(pattern, "", name) != me:
                continue
            members = await query(
                "SELECT DISTINCT username FROM group_membership "
                "WHERE group_name = ?", (name,),
            )
            allowed.update(m["username"] for m in members)

    return sorted(name for name in allowed if name)


def _not_labs() -> set:
    """The groups nomad.toml says are never labs ([console.labs] not_labs,
    nomad 1.17.10): the older GROUPS_PATTERN rule gives no one theirs."""
    try:
        from nomad.config.access import access_from
        return set(getattr(access_from(_nomad_config(), log=False), "not_labs", ()) or ())
    except Exception:
        return set()


# -- a PI's lab: its machines -------------------------------------------------

log = logging.getLogger(__name__)

NO_LAB = {"labs": [], "workstations": [], "storage": [], "storage_whole": [], "storage_devices": [], "people": []}


def _nomad_config() -> dict:
    """nomad.toml on this machine, read on every call: an edit to the labs
    needs no restart."""
    from nomad.config import load_config
    return load_config() or {}


def _lab_scope_sync(netid: str, db_path) -> dict:
    """The labs ``netid`` leads or is a research assistant of, their machines
    and their people, by nomad's rules.

    Storage comes back under every name the data may use for a server: its
    address as the workstations mount it, and its name from [console.storage]
    (the storage collector reads a NAS by its ssh name). People are the labs'
    members as the groups collector found them.
    """
    import os
    import sqlite3

    from nomad.config.access import access_from, members_lookup, workstation_tags

    acc = access_from(_nomad_config(), log=False)
    # No database: no group can be shown to exist, so only labs nomad.toml
    # lists count (nomad's own default, "assume it exists", would give anyone
    # an empty lab of their own).
    exists = (lambda group: False)
    tagged = members_of = None
    people = set()
    conn = None
    try:
        if db_path and os.path.exists(str(db_path)):
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            exists, members_of = members_lookup(conn)
            tagged = workstation_tags(conn)
        groups = acc.lab_groups(netid, exists, tagged)
        resources = acc.lab_resources(netid, exists, tagged)
        # Research assistants (nomad 1.17.5): while one of the lab's members.
        assisted = []
        # Research assistants need nomad's leaders() too (1.17.5): without
        # it a PI's own work can't be left out, so none.
        if hasattr(acc, "assisted_groups") and hasattr(acc, "leaders") and members_of is not None:
            assisted = [g for g in acc.assisted_groups(netid, members_of) if g not in groups]
        whole_from = list(resources.get("storage", ()))     # a PI's own: who holds the space
        if assisted:
            more = acc.group_resources(assisted, tagged)
            for kind, names in more.items():
                resources.setdefault(kind, set()).update(names)
        if members_of is not None:
            for g in groups:
                people |= {u for u in members_of(g) if u}
            for g in assisted:
                # The lab's members but for whoever leads it: a PI's own
                # work stays theirs.
                leaders = acc.leaders(g)
                people |= {u for u in members_of(g) if u and u.strip().lower() not in leaders}
    finally:
        if conn is not None:
            conn.close()
    if not groups and not assisted:
        return dict(NO_LAB)
    storage = set()
    for entry in resources.get("storage", ()):
        server = entry.partition(":")[0]
        storage.add(server)
        named = acc.servers.get(server)
        if named and named[0]:
            storage.add(named[0])
    return {
        "labs": ([{"group": g, "name": acc.lab_names.get(g) or g, "as": "pi"} for g in groups]
                 + [{"group": g, "name": acc.lab_names.get(g) or g, "as": "assistant"}
                    for g in assisted]),
        "workstations": sorted(resources.get("workstations", ())),
        "storage": sorted(storage),
        # Whole servers only for the labs the caller leads: on an assisted
        # lab's, a research assistant sees its members' folders, not every
        # holder's.
        "storage_whole": sorted(_whole_servers(acc, whole_from)),
        # The servers that are any of the caller's labs' own, whole (1.94.0),
        # assisted labs' too: their lines marked the lab's own storage (a card
        # of "Your lab's storage", never something to clean up). Who holds
        # the space there still follows storage_whole.
        "storage_own": sorted(_whole_servers(acc, list(resources.get("storage", ())))),
        # 1.97.3: the same servers, each once by its own name: what the lab's
        # card counts (a cluster's storage, shared with other labs, isn't the
        # lab's; a NAS named by its address and its name is one NAS).
        "storage_devices": sorted(_whole_servers(acc, list(resources.get("storage", ())), canonical=True)),
        "people": sorted(people),
    }


def _whole_servers(acc, entries, canonical: bool = False) -> set:
    """The servers that are a lab's own, whole (fix 49): listed by the
    caller's labs as a server, not one export of it ("server:/export"), and
    by no other lab. Who holds the space on such a server is the PI's to
    see; on any other server (shared, or only one export the lab's) a PI
    sees their own members only. Under every name the server goes by."""
    def canon(server):
        named = acc.servers.get(server)
        return named[0] if named and named[0] else server
    labs_of: dict = {}
    for group, kinds in (acc.resources or {}).items():
        for entry in (kinds or {}).get("storage", ()):
            labs_of.setdefault(canon(entry.partition(":")[0]), set()).add(group)
    out = set()
    for entry in entries:
        server, colon, _ = entry.partition(":")
        if colon or len(labs_of.get(canon(server), ())) > 1:
            continue
        if not canonical:
            out.add(server)
        out.add(canon(server))
    return out


def config_problem():
    """What is wrong with nomad.toml here, or None: nomad's check_config(),
    a ConfigError (file, line, reason). None too when nomad is older than
    1.7.39 and can't say. An unreadable file is not used at all, so no PI,
    lab or storage name applies until it is fixed: the pages say so."""
    try:
        from nomad.config import check_config
    except ImportError:
        return None
    try:
        return check_config()
    except Exception as exc:                       # never take a page down
        log.warning("nomad.toml not checked: %s", exc)
        return None


def lab_labels() -> dict:
    """{group: name} for every lab nomad.toml names ("jsmith$": "Smith Lab")."""
    try:
        from nomad.config.access import access_from
        return dict(access_from(_nomad_config(), log=False).lab_names)
    except Exception as exc:                       # names are a nicety, never an error
        log.warning("lab names not read from nomad.toml: %s", exc)
        return {}


def _labs_led_sync(netids: list, db_path) -> dict:
    """{netid: {"leads": [names of the labs they lead], "assists": [names of
    those they are a research assistant of now]}}, by nomad's rules, for many
    people at once: nomad.toml and the groups are read once, not per person."""
    import os
    import sqlite3

    from nomad.config.access import access_from, members_lookup, workstation_tags

    acc = access_from(_nomad_config(), log=False)
    exists = (lambda group: False)       # as _lab_scope_sync: no database, no lab
    tagged = members_of = None
    conn = None
    out = {}
    try:
        if db_path and os.path.exists(str(db_path)):
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            exists, members_of = members_lookup(conn)
            tagged = workstation_tags(conn)
        for netid in netids:
            try:
                groups = acc.lab_groups(netid, exists, tagged)
            except Exception:
                groups = []
            try:
                helps = (acc.assisted_groups(netid, members_of)
                         if hasattr(acc, "assisted_groups") and members_of is not None else [])
            except Exception:
                helps = []
            out[netid] = {"leads": [acc.lab_names.get(g) or g for g in groups],
                          "assists": [acc.lab_names.get(g) or g for g in helps if g not in groups]}
    finally:
        if conn is not None:
            conn.close()
    return out


async def labs_led(netids) -> dict:
    """The labs each of `netids` leads and is a research assistant of
    ({"leads": [...], "assists": [...]}; {} for everyone when nomad's rules
    can't be read). For the admin's list of people and roles."""
    from starlette.concurrency import run_in_threadpool

    from nomad.console.app.services.database import get_combined_db_path
    try:
        return await run_in_threadpool(_labs_led_sync, list(netids), get_combined_db_path())
    except Exception as exc:
        log.warning("labs led not worked out: %s", exc)
        return {}


async def lab_scope(caller: dict) -> dict | None:
    """None for an operator or admin: every machine. For anyone else, the labs
    they lead or are a research assistant of, and those labs' workstations,
    storage and people; empty lists when there are none (or when nomad's
    rules can't be read: no lab is safer than a wrong one)."""
    if caller.get("role") in ("admin", "operator"):
        return None
    from starlette.concurrency import run_in_threadpool

    # Every site's groups and machines: the people pages read the combined
    # database whichever site an admin has picked in the dropdown.
    from nomad.console.app.services.database import get_combined_db_path
    try:
        return await run_in_threadpool(_lab_scope_sync, caller.get("username") or "",
                                       get_combined_db_path())
    except Exception as exc:
        log.warning("lab scope for a viewer not worked out: %s", exc)
        return dict(NO_LAB)
