#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""nomad-repeats: the repeated files in people's folders on a storage server
(NØMAÐ 1.96.0). Two files are repeats when every byte is the same; a file
with several names (hard links) is one file. Repeats are counted within
one person's folder only, never between two people's.

It only reads. It runs where the files are (the storage server), as root or
as an account that may act as each folder's owner through sudo (-u), at the
lowest priority (nice 19, ionice idle), and keeps every file's access time
(O_NOATIME). Files are grouped by size; a size held by two or more files has
the first MiB of each read, and those still alike are read whole (SHA-256).
What it has read is kept (a file's inode, size and times, and its SHA-256,
never its name), so a later run reads only the files that changed.

It writes, in --out:
  repeats.json   counts for each top folder (its owner, the extra copies and
                 the bytes they take): what nomad's storage_use collector
                 takes, beside scan.txt
  .repeats/      (this account's alone, mode 700) what it has read, and for
                 each folder the groups of repeats by path: for a NAS copy
                 that sends each repeated file once (1.97.0)

    nomad storage repeats-script > nomad-repeats.py
    python3 nomad-repeats.py scan --place /scratch --out /var/lib/nomad-storage \\
        [--people 'lab1$,ann'] [--people-file labs.txt] [--min-size 1M] [--sharing [PLACE]] [--max-hours 20]

--people (and --people-file, one name or group a line) limits it to those
people's folders: names, or groups (a lab's, lab1$: every member's, past
members' too while they are in it);
--sharing says the filesystem can share the blocks of identical files
(XFS made with reflink=1, Btrfs): the page then says what sharing them
would free. Alone it says it of every --place; --sharing PLACE (1.97.2),
given once for each, of those places only.

    python3 nomad-repeats.py share --place /scratch --top FOLDER --out DIR [--do]

share (1.97.0) makes the repeats a scan found in FOLDER share their blocks:
each extra copy is handed to the kernel with the one kept (FIDEDUPERANGE),
which compares them byte for byte and shares only what is the same. Nothing
is deleted, moved or renamed; names, owners, permissions and times stay; a
copy changed later gets its own blocks again. Without --do it only counts
what it would share. It runs as the folder's owner, at the lowest priority.
Standard library only, Python 3.6 or later (a storage server's own Python).
"""
import argparse
import fcntl
import grp
import hashlib
import json
import os
import pwd
import stat
import subprocess
import sys
import tempfile
import time

VERSION = 1
try:
    with open(os.path.abspath(__file__)) as _f:
        _SOURCE = _f.read()
except (NameError, OSError):              # run with -c: the parent gave it
    _SOURCE = ""
HEAD = 1 << 20              # the first MiB, read first
CHUNK = 4 << 20
NOATIME = getattr(os, "O_NOATIME", 0)


def size_of(text):
    """1M, 512K, 2G, or bytes."""
    t = str(text).strip().upper()
    for unit, n in (("K", 1 << 10), ("M", 1 << 20), ("G", 1 << 30), ("T", 1 << 40)):
        if t.endswith(unit) or t.endswith(unit + "B") or t.endswith(unit + "IB"):
            return int(float(t.rstrip("IB").rstrip(unit)) * n)
    return int(t)


# -- one folder, as its owner ---------------------------------------------------------------

def _read(path, limit=None):
    """SHA-256 of the file's first LIMIT bytes (all of it with none), and
    whether its access time was kept."""
    kept = True
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | NOATIME)
    except PermissionError:
        if not NOATIME:
            raise
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        kept = False
    h = hashlib.sha256()
    try:
        left = limit
        while left is None or left > 0:
            b = os.read(fd, CHUNK if left is None else min(CHUNK, left))
            if not b:
                break
            h.update(b)
            if left is not None:
                left -= len(b)
    finally:
        os.close(fd)
    return h.hexdigest(), kept


def one(top, min_size, known, out):
    """Walk TOP (one filesystem, no links followed), and write a line for
    every file that has a same-sized other: its names from TOP, inode, size,
    times, the SHA-256 of its first MiB (hh) and, where another file's
    first MiB is the same, of all of it (h); then a line of totals. KNOWN:
    (inode, size, mtime, ctime) -> (hh, h) from an earlier run."""
    sums = {"files": 0, "bytes": 0, "read_bytes": 0, "unreadable": 0, "atime_not_kept": 0}
    try:
        dev = os.lstat(top).st_dev
    except OSError as e:
        out.write(json.dumps(dict(sums, t="sum", error=e.strerror or str(e))) + "\n")
        return

    def bad(_e=None):
        sums["unreadable"] += 1

    by_size = {}
    for root, dirs, files in os.walk(top, onerror=bad):
        keep = []
        for d in dirs:
            try:
                st = os.lstat(os.path.join(root, d))
            except OSError:
                bad()
                continue
            if stat.S_ISDIR(st.st_mode) and st.st_dev == dev:
                keep.append(d)
        dirs[:] = keep
        for f in files:
            path = os.path.join(root, f)
            try:
                st = os.lstat(path)
            except OSError:
                bad()
                continue
            if not stat.S_ISREG(st.st_mode) or st.st_size < min_size:
                continue
            inodes = by_size.setdefault(st.st_size, {})
            if st.st_ino in inodes:
                inodes[st.st_ino][0].append(os.path.relpath(path, top))    # another name, the same file
                continue
            sums["files"] += 1
            sums["bytes"] += st.st_size
            inodes[st.st_ino] = ([os.path.relpath(path, top)], st.st_mtime_ns, st.st_ctime_ns)

    def read(names, limit=None):
        try:
            got, kept = _read(os.path.join(top, names[0]), limit)
        except OSError:
            bad()
            return None
        sums["read_bytes"] += size if limit is None else min(size, limit)
        sums["atime_not_kept"] += 0 if kept else 1
        return got

    for size, inodes in by_size.items():
        if len(inodes) < 2:
            continue                               # one file here of this size
        found = {}
        for ino, (names, m, c) in inodes.items():
            hh, h = known.get((ino, size, m, c), (None, None))
            if hh is None:
                hh = read(names, HEAD)
                if hh is None:
                    continue
                h = hh if size <= HEAD else None
            found[ino] = [hh, h]
        alike = {}
        for ino, (hh, _h) in found.items():
            alike.setdefault(hh, []).append(ino)
        for hh, same in alike.items():
            if len(same) < 2:
                continue                           # its first MiB is its own: not a repeat
            for ino in same:
                if found[ino][1] is None:
                    found[ino][1] = read(inodes[ino][0])
        for ino, (hh, h) in found.items():
            names, m, c = inodes[ino]
            out.write(json.dumps({"t": "f", "p": sorted(names), "i": ino, "s": size, "m": m, "c": c,
                                  "hh": hh, "h": h}) + "\n")
    out.write(json.dumps(dict(sums, t="sum")) + "\n")


# -- the whole run ----------------------------------------------------------------------------

def people_uids(spec):
    """uids of the names and groups (with a $, or any group name) in SPEC."""
    uids = set()
    for word in [w.strip() for w in (spec or "").split(",") if w.strip()]:
        try:
            uids.add(pwd.getpwnam(word).pw_uid)
            continue
        except KeyError:
            pass
        try:
            g = grp.getgrnam(word)
        except KeyError:
            continue
        for name in g.gr_mem:
            try:
                uids.add(pwd.getpwnam(name).pw_uid)
            except KeyError:
                pass
        uids.update(p.pw_uid for p in pwd.getpwall() if p.pw_gid == g.gr_gid)
    return uids


def _people_file(path):
    if not path:
        return ""
    with open(path) as f:
        return ",".join(w.split("#", 1)[0].strip() for w in f if w.split("#", 1)[0].strip())


def owner_name(uid):
    try:
        return pwd.getpwuid(uid).pw_name
    except KeyError:
        return None


def tops_of(place, uids, min_uid=1000):
    out = []
    try:
        names = sorted(os.listdir(place))
    except OSError:
        return out
    for n in names:
        p = os.path.join(place, n)
        try:
            s = os.lstat(p)
        except OSError:
            continue
        if stat.S_ISDIR(s.st_mode) and s.st_uid >= min_uid and (not uids or s.st_uid in uids):
            out.append((n, s.st_uid))
    return out


def _private(path):
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def _write(path, text, mode=0o600):
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def _key(place, top):
    return hashlib.sha256((place + "\0" + top).encode()).hexdigest()[:24]


def run_top(place, top, uid, min_size, store, as_owner):
    """One folder: the child walks it as its owner; the groups of repeats."""
    key = _key(place, top)
    cache = os.path.join(store, key + ".read")
    known_lines = ""
    try:
        with open(cache) as f:
            known_lines = f.read()
    except OSError:
        pass
    # The program goes on the command line, not as a path: the owner needn't
    # be able to read this account's files.
    me = [sys.executable, "-I", "-c", _SOURCE, "one", os.path.join(place, top), "--min-size", str(min_size)]
    if as_owner and uid != os.geteuid():
        me = ["sudo", "-n", "-u", f"#{uid}"] + me
    nice = ["nice", "-n", "19"] + (["ionice", "-c", "3"] if _have("ionice") else [])
    p = subprocess.Popen(nice + me, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         universal_newlines=True, cwd="/")
    try:
        p.stdin.write(known_lines)
        p.stdin.close()
    except BrokenPipeError:
        pass
    by_hash, read, sums = {}, [], None
    for line in p.stdout:
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("t") == "f":
            if d.get("h"):
                by_hash.setdefault((d["s"], d["h"]), []).append((d["p"], d["i"]))
            read.append(json.dumps({"i": d["i"], "s": d["s"], "m": d["m"], "c": d["c"], "hh": d["hh"], "h": d.get("h")}))
        elif d.get("t") == "sum":
            sums = d
    err = p.stderr.read()
    rc = p.wait()
    groups, extra_files, extra_bytes, lists = 0, 0, 0, []
    for (size, h), items in by_hash.items():
        if len(items) < 2:
            continue
        groups += 1
        extra_files += len(items) - 1
        extra_bytes += (len(items) - 1) * size
        lists.append(json.dumps({"s": size, "h": h, "files": sorted(names for names, _ino in items)}))
    if sums is not None and rc == 0:
        _write(cache, "\n".join(read) + ("\n" if read else ""))
        _write(os.path.join(store, key + ".groups"), "\n".join(lists) + ("\n" if lists else ""))
    complete = sums is not None and rc == 0 and not sums.get("error") and not sums.get("unreadable")
    why = None
    if sums is None or rc != 0:
        why = (err.strip().splitlines() or ["the folder couldn't be read"])[-1][:200]
    elif sums.get("error"):
        why = str(sums["error"])[:200]
    elif sums.get("unreadable"):
        why = f"{sums['unreadable']} file(s) or folder(s) couldn't be read"
    return {"top": top, "uid": uid, "owner": owner_name(uid), "groups": groups, "extra_files": extra_files,
            "extra_bytes": extra_bytes, "files": (sums or {}).get("files"), "bytes": (sums or {}).get("bytes"),
            "read_bytes": (sums or {}).get("read_bytes"), "atime_not_kept": (sums or {}).get("atime_not_kept"),
            "complete": bool(complete), "why": why}


FIDEDUPERANGE = 0xC0189436          # _IOWR(0x94, 54, struct file_dedupe_range), 24 bytes
DEDUPE_CHUNK = 128 << 20            # one request at a time (the kernel caps one at 1 GiB)


def _share_pair(keep, copy, size):
    """(bytes shared, how it went) for one extra copy and the one kept."""
    import errno
    import fcntl
    import struct
    head, info = struct.Struct("=QQHHI"), struct.Struct("=qQQiI")
    fa = os.open(keep, os.O_RDONLY | os.O_NOFOLLOW | NOATIME)
    try:
        try:
            fb = os.open(copy, os.O_RDWR | os.O_NOFOLLOW | NOATIME)
        except OSError as e:
            if e.errno not in (errno.EACCES, errno.EPERM, errno.EROFS):
                raise
            fb = os.open(copy, os.O_RDONLY | os.O_NOFOLLOW | NOATIME)
        try:
            off = done = 0
            while off < size:
                n = min(DEDUPE_CHUNK, size - off)
                buf = bytearray(head.pack(off, n, 1, 0, 0) + info.pack(fb, off, 0, 0, 0))
                fcntl.ioctl(fa, FIDEDUPERANGE, buf, True)
                _fd, _off, got, status, _r = info.unpack_from(buf, head.size)
                if status == 1:
                    return done, "changed since the scan"
                if status < 0:
                    return done, "refused: " + os.strerror(-status)
                if got <= 0:
                    return done, "nothing shared"
                done += got
                off += got
            return done, "shared"
        finally:
            os.close(fb)
    finally:
        os.close(fa)


def share_one(top, do, lines, out):
    """As the folder's owner: each group (JSON lines {s, files}) handed to
    the kernel, or (without do) only checked to still be there; a line of
    counts at the end, no names."""
    tally = {}

    def count(what, n, size):
        c = tally.setdefault(what, [0, 0])
        c[0] += n
        c[1] += size

    for line in lines:
        try:
            g = json.loads(line)
            size, inodes = int(g["s"]), [x[0] for x in g["files"] if x]
        except (ValueError, KeyError, TypeError, IndexError):
            continue
        keep, copies = os.path.join(top, inodes[0]), [os.path.join(top, x) for x in inodes[1:]]
        try:
            st = os.lstat(keep)
        except OSError:
            count("the one kept is gone or unreadable", len(copies), size * len(copies))
            continue
        if not stat.S_ISREG(st.st_mode) or st.st_size != size:
            count("the one kept changed since the scan", len(copies), size * len(copies))
            continue
        for c in copies:
            try:
                cs = os.lstat(c)
            except OSError:
                count("gone since the scan", 1, size)
                continue
            if not stat.S_ISREG(cs.st_mode) or cs.st_size != size:
                count("changed since the scan", 1, size)
                continue
            if cs.st_dev != st.st_dev:
                count("on another filesystem", 1, size)
                continue
            if not do:
                count("would be shared", 1, size)
                continue
            try:
                got, how = _share_pair(keep, c, size)
            except OSError as e:
                got, how = 0, "refused: " + (e.strerror or str(e))
            count(how, 1, got if how == "shared" else size)
    out.write(json.dumps({"t": "share", "tally": tally}) + "\n")


def share(args):
    place, store = os.path.abspath(args.place), os.path.join(args.out, ".repeats")
    total = {}
    for top in args.top:
        if "/" in top or top in (".", ".."):
            print(f"nomad-repeats: {top!r} isn't a top folder's name")
            return 2
        path = os.path.join(place, top)
        try:
            uid = os.lstat(path).st_uid
            with open(os.path.join(store, _key(place, top) + ".groups")) as f:
                lines = f.read()
        except OSError as e:
            print(f"nomad-repeats: {top}: {e.strerror or e} (has a scan read it?)")
            return 1
        me = [sys.executable, "-I", "-c", _SOURCE, "share-one", path] + (["--do"] if args.do else [])
        if uid != os.geteuid():
            me = ["sudo", "-n", "-u", f"#{uid}"] + me
        nice = ["nice", "-n", "19"] + (["ionice", "-c", "3"] if _have("ionice") else [])
        # (spelled out: Python 3.6 has no shortcut for these)
        r = subprocess.run(nice + me, input=lines, stdout=subprocess.PIPE, stderr=subprocess.PIPE,  # noqa: UP022
                           universal_newlines=True, cwd="/")  # noqa: UP021
        got = None
        for line in r.stdout.splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("t") == "share":
                got = d["tally"]
        if got is None:
            print(f"nomad-repeats: {top}: " + ((r.stderr.strip().splitlines() or ["no answer"])[-1][:200]))
            return 1
        for k, (n, b) in got.items():
            c = total.setdefault(k, [0, 0])
            c[0] += n
            c[1] += b
    for k, (n, b) in sorted(total.items()):
        print(f"  {k}: {n:,} files, {b / 1e9:,.1f} GB")
    if not args.do:
        print("A dry run: nothing shared. Run again with --do to share them.")
    return 0


def _have(tool):
    return any(os.access(os.path.join(d, tool), os.X_OK) for d in os.environ.get("PATH", "/usr/bin:/bin").split(":"))


def _shares(sharing, place):
    """Whether --sharing says PLACE's filesystem can share blocks: --sharing
    alone, every place's; --sharing PLACE, that place's (1.97.2)."""
    given = sharing or []
    return "*" in given or os.path.abspath(place) in {os.path.abspath(x) for x in given if x != "*"}


def scan(args):
    started = time.strftime("%Y-%m-%dT%H:%M:%S")
    store = _private(os.path.join(args.out, ".repeats"))
    # One scan at a time writes to an --out (1.98.1): a weekly run that comes
    # while the last one still reads stops, and that one goes on.
    lock = open(os.path.join(store, "scan.lock"), "a")
    try:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        print(f"nomad-repeats: another scan is writing to {args.out}: this one stops (that one goes on)")
        return 0
    try:
        return _scan(args, started, store)
    finally:
        lock.close()


def _scan(args, started, store):
    spec = ",".join(x for x in [args.people or "", _people_file(args.people_file)] if x)
    uids = people_uids(spec) if spec else set()
    if (spec or args.people is not None or args.people_file) and not uids:    # an empty list is no one, not everyone
        print("nomad-repeats: none of --people / --people-file is a user or group here: nothing read")
        return 1
    deadline = time.time() + args.max_hours * 3600 if args.max_hours else None
    places = []
    todo = [(os.path.abspath(pl), tops_of(os.path.abspath(pl), uids, args.min_uid)) for pl in args.place]
    total, done = sum(len(t) for _p, t in todo), 0
    for place, found in todo:
        tops = []
        for top, uid in found:
            # how far it has gone, without names (for a look while it runs)
            _write(os.path.join(store, "progress"), f"{started} {done} {total}\n")
            done += 1
            if deadline and time.time() > deadline:
                tops.append({"top": top, "uid": uid, "owner": owner_name(uid), "complete": False,
                             "why": "not reached in --max-hours: the next run goes on"})
                continue
            tops.append(run_top(place, top, uid, args.min_size, store, os.geteuid() != 0))
        places.append({"path": place, "tops": tops, "sharing": _shares(args.sharing, place)})
    _write(os.path.join(store, "progress"), f"{started} {done} {total} done\n")
    doc = {"nomad_repeats": VERSION, "server": args.server or os.uname()[1].split(".")[0], "started": started,
           "finished": time.strftime("%Y-%m-%dT%H:%M:%S"), "min_size": args.min_size,
           "sharing": any(p["sharing"] for p in places),
           "people": bool(spec), "places": places,
           # 1.97.0: where it ran from, for the steps a lab's storage plan gives
           "script": os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else None,
           "python": sys.executable, "out": os.path.abspath(args.out)}
    _write(os.path.join(args.out, "repeats.json"), json.dumps(doc, indent=1, sort_keys=True) + "\n", 0o640)
    n = sum(1 for p in places for t in p["tops"])
    extra = sum(t.get("extra_bytes") or 0 for p in places for t in p["tops"])
    print(f"nomad-repeats: {n} folder(s), {extra / 1e9:.1f} GB of extra copies; {os.path.join(args.out, 'repeats.json')}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nomad-repeats", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("scan", help="every top folder of each --place")
    s.add_argument("--place", action="append", required=True, help="a folder of people's folders (/scratch)")
    s.add_argument("--out", required=True, help="where repeats.json goes (beside scan.txt)")
    s.add_argument("--people", help="only these people's folders: names and groups, comma-separated")
    s.add_argument("--people-file", help="and/or a file of names and groups, one per line (# notes): "
                                         "the labs with storage of their own, say")
    s.add_argument("--min-size", type=size_of, default=1 << 20, help="files this big or bigger (default 1M)")
    s.add_argument("--sharing", action="append", nargs="?", const="*", metavar="PLACE",
                   help="the filesystem can share identical files' blocks: alone, every --place's; "
                        "with a place (once for each), that place's")
    s.add_argument("--max-hours", type=float, default=0, help="start no new folder after this long")
    s.add_argument("--server", help="the server's name as nomad's scans give it (default: this host's)")
    s.add_argument("--min-uid", type=int, default=1000, help="people's accounts start here (default 1000)")
    h = sub.add_parser("share", help="make one folder's repeats share their blocks (a dry run without --do)")
    h.add_argument("--place", required=True, help="the folder of people's folders the scan read (/scratch)")
    h.add_argument("--top", action="append", required=True, help="a top folder (its name), the scan's")
    h.add_argument("--out", required=True, help="the scan's --out (its .repeats folder)")
    h.add_argument("--do", action="store_true", help="share them (without it: count only)")
    so = sub.add_parser("share-one", help=argparse.SUPPRESS)
    so.add_argument("top")
    so.add_argument("--do", action="store_true")
    o = sub.add_parser("one", help=argparse.SUPPRESS)
    o.add_argument("top")
    o.add_argument("--min-size", type=int, default=1 << 20)
    args = ap.parse_args(argv)
    if args.cmd == "one":
        known = {}
        for line in sys.stdin:
            try:
                d = json.loads(line)
                known[(d["i"], d["s"], d["m"], d["c"])] = (d["hh"], d.get("h"))
            except (ValueError, KeyError, TypeError):
                continue
        one(args.top, args.min_size, known, sys.stdout)
        return 0
    if args.cmd == "scan":
        return scan(args)
    if args.cmd == "share":
        return share(args)
    if args.cmd == "share-one":
        share_one(args.top, args.do, sys.stdin, sys.stdout)
        return 0
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
