# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Small, careful edits to nomad.toml, for `nomad lab`.

Whole tables and array-of-tables entries are added or removed as text, so
comments and layout elsewhere in the file stay as they are. Nothing is
written unless the result parses and reads back as intended, and the file
is copied to a backup first.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

try:
    import tomllib as _parser                  # Python 3.11+
    DecodeError = _parser.TOMLDecodeError
except ModuleNotFoundError:                    # Python 3.10: the toml package
    import toml as _parser
    DecodeError = _parser.TomlDecodeError


def loads(text: str) -> dict:
    return _parser.loads(text)


def lines_of(text: str) -> list:
    """The lines of ``text``, each with its newline: split at newlines
    only, as TOML is (str.splitlines also splits at U+2028, U+0085 and
    others, which TOML allows inside strings and comments)."""
    return re.findall(r"[^\n]*\n|[^\n]+$", text)

_HEADER = re.compile(r'^\s*(\[\[?)\s*(.+?)\s*\]\]?\s*(#.*)?$')
_KEY = re.compile(r'\s*(?:"((?:[^"\\]|\\.)*)"|\'([^\']*)\'|([A-Za-z0-9_-]+))\s*(?:\.|$)')


def key_path(header: str) -> tuple:
    """('console', 'labs', 'resources', 'chemlab$') from
    console.labs.resources."chemlab$" (bare, "basic" and 'literal' keys)."""
    out, pos = [], 0
    while pos < len(header):
        m = _KEY.match(header, pos)
        if not m or m.end() == pos:
            return ()
        basic, literal, bare = m.groups()
        try:
            out.append(json.loads(f'"{basic}"') if basic is not None
                       else literal if literal is not None else bare)
        except ValueError:                    # an escape JSON doesn't share
            return ()
        pos = m.end()
    return tuple(out)


def quoted_key(key: str) -> str:
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else json.dumps(key)


def header(path: tuple, array: bool = False) -> str:
    inner = ".".join(quoted_key(k) for k in path)
    return f"[[{inner}]]" if array else f"[{inner}]"


def value(v) -> str:
    """A TOML value from a str, bool, int, a list of these, or a table of them."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(value(x) for x in v) + "]"
    if isinstance(v, dict):                      # an inline table of the above (1.36.0)
        return "{ " + ", ".join(f"{quoted_key(k)} = {value(x)}" for k, x in v.items()) + " }" if v else "{}"
    raise TypeError(f"not a TOML value here: {v!r}")


def table_text(path: tuple, body: dict, array: bool = False) -> str:
    return header(path, array) + "\n" + "".join(f"{quoted_key(k)} = {value(v)}\n"
                                                for k, v in body.items())


class TomlEdit:
    """An edit of one TOML file, held as text until save()."""

    def __init__(self, path):
        # A symlinked nomad.toml is edited where it points.
        self.path = Path(path).expanduser().resolve()
        # As it is on disk, to tell at save() whether someone else changed it
        # meanwhile; the text is edited with plain newlines, and written back
        # with the file's own (CRLF stays CRLF).
        self.raw = self.path.read_bytes() if self.path.exists() else None
        self.original = self.raw.decode("utf-8").replace("\r\n", "\n") if self.raw is not None else ""
        self.crlf = self.raw is not None and b"\r\n" in self.raw
        self.text = self.original
        if self.text and not self.text.endswith("\n"):
            self.text += "\n"
        self.changes: list[str] = []

    @classmethod
    def blank(cls, path) -> TomlEdit:
        """An edit of PATH that starts from nothing, without reading the
        disk: for text made whole here (1.87.2: the demo's made-up
        nomad.toml, under a home a visitor's demo can't even look into)."""
        edit = cls.__new__(cls)
        edit.path = Path(path).expanduser()
        edit.raw, edit.original, edit.crlf, edit.text = None, "", False, ""
        edit.changes = []
        return edit

    @property
    def data(self) -> dict:
        return loads(self.text)

    def _blocks(self):
        """(lines, [(start, end, path, is_array)]): each table's line range,
        from its header to the next header. Comment lines just before the
        next header are left to that table."""
        lines = lines_of(self.text)
        heads = []
        for i, line in enumerate(lines):
            m = _HEADER.match(line)
            if m and line.lstrip().startswith("["):
                heads.append((i, key_path(m.group(2)), m.group(1) == "[["))
        blocks = []
        for n, (start, path, array) in enumerate(heads):
            end = heads[n + 1][0] if n + 1 < len(heads) else len(lines)
            while end - 1 > start and (not lines[end - 1].strip()
                                       or lines[end - 1].lstrip().startswith("#")):
                end -= 1
            blocks.append((start, end, path, array))
        return lines, blocks

    def _drop(self, keep) -> int:
        """Remove the blocks keep(path, array, body) says no to; how many."""
        lines, blocks = self._blocks()
        dropped, out, pos = 0, [], 0
        for start, end, path, array in blocks:
            try:
                body = loads("".join(lines[start + 1:end]))
            except DecodeError:
                body = None                      # not ours to judge: kept below
            if body is None or keep(path, array, body):
                continue
            out.extend(lines[pos:start])
            pos = end
            # The blank line that separated it goes too.
            while pos < len(lines) and not lines[pos].strip():
                pos += 1
            dropped += 1
        out.extend(lines[pos:])
        self.text = "".join(out)
        return dropped

    def remove_entries(self, path: tuple, **match) -> int:
        """Remove the [[path]] entries whose keys equal all of ``match``."""
        return self._drop(lambda p, array, body: not (
            array and p == path and all(body.get(k) == v for k, v in match.items())))

    def remove_table(self, path: tuple) -> int:
        return self._drop(lambda p, array, body: array or p != path)

    def append(self, block: str) -> None:
        self.text = self.text.rstrip("\n") + ("\n\n" if self.text.strip() else "") + block

    def defined_inline(self, path: tuple) -> bool:
        """True when ``path`` holds a value that no [path] / [[path]] header
        of its own defines (``workstations = []``, ``"g$" = {...}``): an
        entry added as a table would clash with it."""
        node = self.data
        for k in path:
            if not isinstance(node, dict) or k not in node:
                return False
            node = node[k]
        lines, blocks = self._blocks()
        return not any(b[2] == path for b in blocks)

    def add_entry(self, path: tuple, body: dict) -> None:
        """A [[path]] entry, right after the last one there is (else at the
        end); comments that head the next table stay with it."""
        lines, blocks = self._blocks()
        same = [b for b in blocks if b[2] == path and b[3]]
        block = table_text(path, body, array=True)
        if same and same[-1][1] < len(lines):
            at = same[-1][1]
            self.text = ("".join(lines[:at]).rstrip("\n") + "\n\n" + block + "\n"
                         + "".join(lines[at:]).lstrip("\n"))
        else:
            self.append(block)

    def insert_key(self, path: tuple, key: str, val) -> None:
        """``key = val`` as the first line of the existing [path] table, or a
        new [path] table holding it at the end."""
        lines, blocks = self._blocks()
        old = [b for b in blocks if b[2] == path and not b[3]]
        line = f"{quoted_key(key)} = {value(val)}\n"
        if not old:
            self.append(header(path) + "\n" + line)
            return
        at = old[0][0] + 1
        self.text = "".join(lines[:at]) + line + "".join(lines[at:])

    def set_table(self, path: tuple, body: dict, after: tuple | None = None) -> None:
        """Replace [path] where it is, with the keys given (removed when body
        is empty); a new table goes right after the [after] table when there
        is one, else at the end."""
        lines, blocks = self._blocks()
        old = [b for b in blocks if b[2] == path and not b[3]]
        if not old:
            if not body:
                return
            anchor = [b for b in blocks if after is not None and b[2] == after and not b[3]]
            if not anchor:
                self.append(table_text(path, body))
                return
            at = anchor[0][1]
            # An indented comment right after the table's last line goes on
            # that line ("group_pattern = ''   # e.g. ... / #   is their ...").
            while at < len(lines) and lines[at][:1] in (" ", "\t") \
                    and lines[at].lstrip().startswith("#"):
                at += 1
            head = "".join(lines[:at]).rstrip("\n")
            tail = "".join(lines[at:]).lstrip("\n")
            self.text = head + "\n\n" + table_text(path, body) + ("\n" + tail if tail else "")
            return
        start, end = old[0][0], old[0][1]
        rest = lines[end:]
        while rest and not rest[0].strip():
            rest = rest[1:]
        block = (table_text(path, body) + ("\n" if rest else "")) if body else ""
        self.text = "".join(lines[:start]) + block + "".join(rest)

    def key_lines(self) -> list:
        """[(line index, table path, key path)] for each line that sets a key:
        ``leads = {}`` under [console.labs] is (n, ("console", "labs"),
        ("leads",)). Lines of a value spread over several lines (an array, a
        multi-line string) are not told apart from keys: callers refuse
        rather than guess."""
        from nomad.config.problems import _before_equals
        out, table = [], ()
        for i, line in enumerate(lines_of(self.text)):
            m = _HEADER.match(line)
            if m and line.lstrip().startswith("["):
                table = key_path(m.group(2))
                continue
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            left = _before_equals(line)
            k = key_path(left.strip()) if left and left.strip() else ()
            if k:
                out.append((i, table, k))
        return out

    def assigned(self, path: tuple) -> list:
        """Lines that set ``path``, a table above it, or a key inside it, as
        values rather than under a [path] header of its own (``labs = {...}``
        in [console], ``leads.jdoe = [...]`` in [console.labs]): a [path]
        table would clash with any of them."""
        hits = []
        for i, table, k in self.key_lines():
            if table[:len(path)] == path:          # in [path] or below it: its own
                continue
            full = table + k
            n = min(len(full), len(path))
            if full[:n] == path[:n]:
                hits.append(i)
        return hits

    def remove_line(self, index: int) -> None:
        """Remove one line; ValueError (nothing removed) if the file then
        doesn't parse -- a value spread over several lines."""
        lines = lines_of(self.text)
        before = self.text
        self.text = "".join(lines[:index] + lines[index + 1:])
        try:
            loads(self.text)
        except DecodeError as e:
            self.text = before
            raise ValueError(f"line {index + 1} of {self.path.name} goes on over several "
                             "lines") from e

    def _lock(self):
        """The file, open and locked (None when it doesn't exist yet): the
        one at the path once the lock is held -- if another save replaced
        it meanwhile, its replacement is locked instead."""
        try:
            import fcntl
        except ImportError:
            return None
        for _ in range(20):
            try:
                held = open(self.path, "rb")
            except FileNotFoundError:
                return None
            fcntl.flock(held, fcntl.LOCK_EX)
            try:
                st, now = os.fstat(held.fileno()), os.stat(self.path)
                if (st.st_ino, st.st_dev) == (now.st_ino, now.st_dev):
                    return held
            except FileNotFoundError:
                pass
            held.close()
        raise ValueError(f"{self.path} keeps being replaced; try again")

    def save(self, check, stamp: str | None = None, tag: str = "lab",
             keep: int | None = None) -> Path | None:
        """Write the edit if it parses and check(data) holds; the backup's path
        (None for a new file). Raises ValueError, writing nothing, otherwise,
        and when the file changed on disk since it was read (someone else's
        edit is never overwritten). Backups are FILE.bak-TAG-STAMP; with
        ``keep``, only the newest that many of this tag's stay."""
        try:
            data = loads(self.text)
        except DecodeError as e:
            raise ValueError(f"{self.path} would not be valid TOML ({e})") from e
        if not check(data):
            raise ValueError(f"{self.path} would not read back as intended")
        # One save at a time on this file (a lock on it, held to the
        # replace), and only if nobody changed it since it was read.
        held = self._lock()
        try:
            now = self.path.read_bytes() if self.path.exists() else None
            if now != self.raw:
                raise ValueError(f"{self.path} changed since it was read (someone else's edit); "
                                 "read it again and redo the change")
            backup = None
            mode = 0o600
            owner = None
            if self.path.exists():
                st = self.path.stat()
                mode = st.st_mode & 0o777
                owner = (st.st_uid, st.st_gid)
                stamp = stamp or datetime.now().strftime("%Y%m%d-%H%M%S")
                backup = self.path.with_name(f"{self.path.name}.bak-{tag}-{stamp}")
                n = 1
                while backup.exists():               # two edits in one second
                    n += 1
                    backup = self.path.with_name(f"{self.path.name}.bak-{tag}-{stamp}-{n}")
                shutil.copy2(self.path, backup)
            # The new file keeps the old one's permissions (it may hold
            # passwords), and is made afresh under a name of its own: never
            # written through something already there, nor shared with
            # another save.
            import tempfile
            fd, tmp_name = tempfile.mkstemp(prefix=f".{self.path.name}.", suffix=".new",
                                            dir=self.path.parent)
            tmp = Path(tmp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
                    f.write(self.text.replace("\n", "\r\n") if self.crlf else self.text)
                    f.flush()
                    os.fsync(f.fileno())         # on disk before it takes the file's place
                os.chmod(tmp, mode)
                # And its owner: written as root, it must stay readable by the
                # account that runs nomad and the Console. (Not root: chown
                # fails, as before.)
                if owner is not None and hasattr(os, "chown"):
                    try:
                        os.chown(tmp, *owner)
                    except OSError:
                        try:                     # not root: at least the group, if ours
                            os.chown(tmp, -1, owner[1])
                        except OSError:
                            pass
                # Last look, still under the lock: the file is the one locked
                # and as it was read (a writer that doesn't lock, an editor
                # saving, can swap it meanwhile).
                if held is not None:
                    st, now_st = os.fstat(held.fileno()), os.stat(self.path)
                    if ((st.st_ino, st.st_dev) != (now_st.st_ino, now_st.st_dev)
                            or self.path.read_bytes() != self.raw):
                        raise ValueError(f"{self.path} changed while this was saving (someone "
                                         "else's edit); read it again and redo the change")
                os.replace(tmp, self.path)
            except BaseException:
                tmp.unlink(missing_ok=True)
                if backup is not None:
                    backup.unlink(missing_ok=True)   # nothing was saved: no backup of it
                raise
            try:                                 # and the swap itself
                dfd = os.open(self.path.parent, os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            except OSError:
                pass
        finally:
            if held is not None:
                held.close()
        if keep is not None and backup is not None:
            # Only the ones this made (FILE.bak-TAG-STAMP[-N]), by stamp then
            # -N: a backup someone named by hand stays.
            ours = re.compile(rf"{re.escape(self.path.name)}\.bak-{re.escape(tag)}-(\d{{8}}-\d{{6}})(?:-(\d+))?")

            def order(p):
                m = ours.fullmatch(p.name)
                return (m.group(1), int(m.group(2) or 1))
            old = sorted((p for p in self.path.parent.glob(f"{self.path.name}.bak-{tag}-*")
                          if p != backup and ours.fullmatch(p.name)), key=order)
            for stale in old[:max(0, len(old) - (keep - 1))] if keep > 0 else old:
                try:
                    stale.unlink()
                except OSError:
                    pass
        self.raw = self.path.read_bytes()
        self.original = self.raw.decode("utf-8").replace("\r\n", "\n")
        return backup
