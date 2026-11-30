"""Who has which role (fix 58): nomad.toml's [console.roles] for the people
it names, the Console's own records (users.json) for everyone else.

The file is the one nomad and the Console read (nomad.config.find_config:
~/.config/nomad/nomad.toml, else /etc/nomad/nomad.toml), read again when it
changes. A role changed in Settings > People is written to it through
nomad's own code (nomad.config.roles, as `nomad console role` does): a
backup first, refused if the file changed meanwhile, and only that person's
name in the lists changes. The record then says viewer, so the file is the
one place a higher role is held: taking a name off a list takes the role
away.

Accounts with a Console password (the break-glass admin, check_scoping's
temporary ones) are never the file's: their role is their record's.

A file that stops reading (a typo, or gone) leaves the roles as the last
version that read; when no version has read since the Console started,
everyone but the password accounts is a viewer until it does, rather than
whatever an old record says. With no file at all from the start, or a nomad
older than 1.17.4, the records decide, as before fix 58.
"""
from __future__ import annotations

import threading
from pathlib import Path

VALID_ROLES = ("viewer", "operator", "admin")

_lock = threading.Lock()
_cache: dict = {"key": None, "access": None, "error": None, "path": None,
                "good": None, "good_at": None, "note": None}


class RoleChangeError(Exception):
    """A change the file won't take; ``status`` is the HTTP answer."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def config_path() -> Path | None:
    """The nomad.toml the Console reads, or None when there is none."""
    from nomad.config import find_config
    return find_config()


def file_access():
    """(path, Access or None, error or None) for the file, read again when
    it changes on disk. On an error, the Access is the last version that
    read (None if none has). (None, None, None) when there is no file and
    never was, or when nomad is too old to say (note() says so)."""
    p = config_path()
    with _lock:
        good = _cache["good"]
        known = _cache["path"]
    if p is None:
        if good is not None:              # it read before: gone now, not "no file"
            return known, good, f"{known} is gone"
        return None, None, None
    try:
        st = p.stat()
    except OSError as exc:
        return p, good, f"{p} can't be read ({exc.strerror or exc})"
    key = (str(p), st.st_ino, st.st_mtime_ns, st.st_size)
    with _lock:
        if _cache["key"] == key:
            return _cache["path"], _cache["access"], _cache["error"]
    from datetime import datetime
    from nomad.config import read_toml
    from nomad.config.access import access_from
    try:
        acc, err = access_from(read_toml(p), log=False), None
    except Exception as exc:              # ConfigError says the file, the line and what is wrong
        said = str(exc)
        acc, err = None, (f"nomad.toml can't be read: {said}" if str(p) in said else f"{p} can't be read: {said}")
    with _lock:
        if acc is not None and not hasattr(acc, "file_role"):
            _cache.update(key=key, access=None, error=None, path=None,
                          note="nomad here is older than 1.17.4: roles come from the Console's "
                               "records only, as before fix 58")
            return None, None, None
        if acc is not None:
            _cache.update(good=acc, good_at=datetime.now().strftime("%Y-%m-%d %H:%M"), note=None)
        else:
            acc = _cache["good"]
            if acc is not None:
                err += f"; the roles are as it last read ({_cache['good_at']})"
        _cache.update(key=key, access=acc, error=err, path=p)
    return p, acc, err


def note() -> str | None:
    """Something an administrator should know about where roles come from."""
    with _lock:
        return _cache["note"]


def forget(everything: bool = False):
    """Read the file again next time (after the Console writes it);
    ``everything``: and forget the last version that read (tests)."""
    with _lock:
        _cache.update(key=None)
        if everything:
            _cache.update(access=None, error=None, path=None, good=None, good_at=None, note=None)


def is_local(record: dict | None) -> bool:
    """An account with a Console password: its role is its record's."""
    return bool((record or {}).get("password_hash"))


def file_role(name: str) -> str | None:
    """The role nomad.toml gives this person ('admin', 'operator', 'viewer'),
    or None when it names none (or there is no file)."""
    _p, acc, _err = file_access()
    if acc is None or not name:
        return None
    return acc.file_role(name)


def record_role(record: dict | None) -> str:
    role = (record or {}).get("role")
    return role if role in VALID_ROLES else "viewer"


def effective(name: str, record: dict | None) -> tuple[str, str]:
    """(role, where it comes from: 'nomad.toml' or 'console')."""
    if is_local(record):
        return record_role(record), "console"
    p, acc, err = file_access()
    if acc is None and err:
        # The file has never read since the Console started: no old record
        # gets to say more than viewer meanwhile.
        return "viewer", "console"
    fr = acc.file_role(name) if acc is not None and name else None
    if fr:
        return fr, "nomad.toml"
    return record_role(record), "console"


def named() -> dict:
    """Everyone the file gives a role: {name (lower case): role}."""
    _p, acc, _err = file_access()
    if acc is None:
        return {}
    out = {n: "viewer" for n in acc.viewers}
    out.update({n: "operator" for n in acc.operators})
    out.update({n: "admin" for n in acc.admins})
    return out


def admins(users: dict) -> set:
    """Everyone who has signed in here and is an administrator now (a name
    on the file's list that has never signed in -- or is mistyped -- is no
    one to fall back on)."""
    return {n for n, rec in users.items() if effective(n, rec)[0] == "admin"}


def write_role(name: str, role: str) -> dict:
    """Put ``role`` for ``name`` in nomad.toml: admin and operator on their
    list, viewer on none. Returns {"path", "backup", "changes"};
    RoleChangeError when it can't be done, nothing changed. Blocking (a
    lock, a file write): call it off the event loop."""
    try:
        from nomad.config.edit import TomlEdit
        from nomad.config.roles import BACKUPS, RoleError, check_for, set_role
    except ImportError as exc:
        raise RoleChangeError(503, "Changing roles in nomad.toml needs nomad 1.17.4 or later here "
                                   f"({exc}); nothing changed.") from exc
    p, _acc, err = file_access()
    if p is None:
        raise RoleChangeError(500, "no nomad.toml to write")      # callers check first
    if err:
        raise RoleChangeError(409, f"{err}. Fix it first (nomad config check); nothing changed.")
    target = role if role in ("admin", "operator") else "none"
    try:
        edit = TomlEdit(p)
        before = edit.data
        changes = set_role(edit, name, target)
        backup = None
        if changes:
            backup = edit.save(check_for(before, name, target), tag="role", keep=BACKUPS)
    except RoleError as exc:
        raise RoleChangeError(409, f"{exc}; nothing changed.") from exc
    except PermissionError as exc:
        raise RoleChangeError(503, f"The Console can't write {p} ({exc.strerror or exc}): its account "
                                   "needs to write the file and its folder; nothing changed.") from exc
    except ValueError as exc:            # changed meanwhile, or wouldn't read back
        raise RoleChangeError(409, f"{exc}; nothing changed.") from exc
    except OSError as exc:
        raise RoleChangeError(503, f"Can't write {p} ({exc.strerror or exc}); nothing changed.") from exc
    finally:
        forget()
    return {"path": str(p), "backup": str(backup) if backup else None, "changes": changes}
