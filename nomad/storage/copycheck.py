#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""nomad-copycheck: what each backup copy on a NAS holds, file by file, so
that copies of the same server can be compared (NØMAÐ 1.97.0): which files
are only in one of them, and so can't go with it.

It writes no file names. Each file is a 24-byte record: a fingerprint of its
path inside the copy (BLAKE2b keyed with a secret every compared NAS shares,
8 bytes), one of its top folder (4 bytes), its size and its last change
(seconds). It reads only names, sizes and dates: no file is opened. Run it
as root where the copies are (it lowers its own priority to nice 19).

    nomad storage script --copycheck > nomad-copycheck.py
    python3 nomad-copycheck.py key > copycheck.key        (once; the same key on every NAS)
    python3 nomad-copycheck.py manifest --place /mnt/pool/home-copy --out DIR --key-file copycheck.key [--group G]

manifest writes, in --out:
  copies.json        each place's list: its file, how many files and bytes,
                     when it was made, the key's id: what nomad's storage_use
                     collector takes, beside scan.txt
  copies/KEY.list    the records, sorted by path fingerprint

    python3 nomad-copycheck.py keep --place OLD --against OTHER.list [--against ...] --to DEST --key-file K [--do]

keep says which files under OLD no other list has with the same path and
size, or are newer under OLD (their count and size, and the room they need);
with --do it copies just those into DEST (rsync -aH: owners, permissions,
times and hard links kept), then checks that each one is there with its
size. It never changes or removes anything under OLD. Standard library
only, Python 3.6 or later (a NAS's own Python).
"""
import argparse
import datetime
try:
    import grp
except ImportError:                  # not on Windows; the collector imports the record format
    grp = None
import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time

VERSION = 1
REC = struct.Struct(">QIQI")         # path fingerprint, top folder's, size, last change
SIZE = REC.size                      # 24 bytes
SKIP = (b".zfs",)                    # ZFS snapshots: not the copy's own files


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def read_key(path):
    with open(path, "rb") as f:
        raw = f.read().strip()
    try:
        key = bytes.fromhex(raw.decode("ascii"))
    except ValueError:
        sys.exit("nomad-copycheck: the key file isn't the hex key `key` printed")
    if len(key) < 16:
        sys.exit("nomad-copycheck: the key is too short (make one with `key`)")
    return key[:64]


def key_id(key):
    return hashlib.sha256(key).hexdigest()[:12]


def fp(key, data, n):
    return int.from_bytes(hashlib.blake2b(data, digest_size=n, key=key).digest(), "big")


def files(root, bad):
    """(path inside root as bytes, size, last change) of each regular file
    under root. Links aren't followed; .zfs is skipped."""
    stack = [b""]
    while stack:
        rel = stack.pop()
        try:
            with os.scandir(root + b"/" + rel if rel else root) as it:
                entries = list(it)
        except OSError:
            bad[0] += 1
            continue
        for e in entries:
            if e.name in SKIP:
                continue
            sub = rel + b"/" + e.name if rel else e.name
            try:
                if e.is_dir(follow_symlinks=False):
                    stack.append(sub)
                elif e.is_file(follow_symlinks=False):
                    st = e.stat(follow_symlinks=False)
                    yield sub, st.st_size, int(st.st_mtime)
            except OSError:
                bad[0] += 1


def record(key, rel, size, mtime):
    top = rel.split(b"/", 1)[0] if b"/" in rel else b""
    return REC.pack(fp(key, rel, 8), fp(key, top, 4), size, max(0, min(mtime, 0xFFFFFFFF)))


def _bucketed(work, items):
    """Records into 256 files by their first byte, then each sorted: the
    whole list sorted by path fingerprint, a bucket at a time in memory."""
    outs = [open(os.path.join(work, f"{b:02x}"), "wb", buffering=1 << 16) for b in range(256)]
    try:
        for rec in items:
            outs[rec[0]].write(rec)
    finally:
        for f in outs:
            f.close()
    for b in range(256):
        p = os.path.join(work, f"{b:02x}")
        with open(p, "rb") as f:
            data = f.read()
        os.unlink(p)
        recs = [data[i:i + SIZE] for i in range(0, len(data), SIZE)]
        recs.sort()
        yield b"".join(recs)


def _write_private(path, data, mode=0o640, group=None):
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
    os.chmod(tmp, mode)
    if group is not None:
        os.chown(tmp, -1, group)
    os.replace(tmp, path)


def tb(x):
    return f"{x / 1e12:.1f} TB" if x >= 1e12 else f"{x / 1e9:.1f} GB"


def _records_of(key, root, bad, deadline, seen):
    """manifest's records of one place; seen: files, bytes, top folders,
    and whether the time ran out."""
    for i, (rel, size, mtime) in enumerate(files(root, bad)):
        if i % 10000 == 0 and time.time() > deadline:
            seen["late"] = True
            return
        seen["files"] += 1
        seen["bytes"] += size
        seen["tops"].add(rel.split(b"/", 1)[0] if b"/" in rel else b"")
        yield record(key, rel, size, mtime)


def place_key(place):
    return hashlib.sha256(os.fsencode(place)).hexdigest()[:24]


def manifest(args):
    key = read_key(args.key_file)
    gid = grp.getgrnam(args.group).gr_gid if args.group else None
    out = os.path.abspath(args.out)
    store = os.path.join(out, "copies")
    os.makedirs(store, exist_ok=True)
    os.chmod(store, 0o750)
    if gid is not None:
        os.chown(store, -1, gid)
    index_path = os.path.join(out, "copies.json")
    try:
        with open(index_path) as f:
            index = json.load(f)
        if not isinstance(index, dict) or not isinstance(index.get("places"), list):
            index = {}
    except (OSError, ValueError):
        index = {}
    have = {p.get("place"): p for p in index.get("places", []) if isinstance(p, dict)}
    deadline = time.time() + args.max_hours * 3600
    for place in args.place:
        place = os.path.abspath(place).rstrip("/") or "/"
        root = os.fsencode(place)
        if not os.path.isdir(root):
            print(f"nomad-copycheck: {place} isn't a folder here: skipped", file=sys.stderr)
            continue
        started, bad = now_iso(), [0]
        seen = {"files": 0, "bytes": 0, "tops": set(), "late": False}
        name = place_key(place) + ".list"
        final = os.path.join(store, name)
        work = tempfile.mkdtemp(prefix=".work-", dir=store)
        digest = hashlib.sha256()
        tmp = f"{final}.tmp.{os.getpid()}"
        try:
            with open(tmp, "wb") as f:
                for chunk in _bucketed(work, _records_of(key, root, bad, deadline, seen)):
                    digest.update(chunk)
                    f.write(chunk)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if seen["late"]:
            os.unlink(tmp)
            print(f"nomad-copycheck: {place} not read in {args.max_hours} hours: its list is not replaced",
                  file=sys.stderr)
            continue
        os.chmod(tmp, 0o640)
        if gid is not None:
            os.chown(tmp, -1, gid)
        os.replace(tmp, final)
        n, total = seen["files"], seen["bytes"]
        have[place] = {"place": place, "file": "copies/" + name, "files": n, "bytes": total,
                       "tops": len(seen["tops"]), "unreadable": bad[0], "started": started, "finished": now_iso(),
                       "sha256": digest.hexdigest()}
        print(f"nomad-copycheck: {place}: {n} files, {total / 1e9:.1f} GB", file=sys.stderr)
    index = {"nomad_copycheck": VERSION, "host": socket.gethostname(), "key_id": key_id(key),
             "script": os.path.abspath(sys.argv[0]) if sys.argv and sys.argv[0] else None,
             "python": sys.executable, "key_file": os.path.abspath(args.key_file), "out": out,
             "places": [p for _k, p in sorted(have.items()) if os.path.exists(os.path.join(out, p.get("file", "")))]}
    _write_private(index_path, json.dumps(index, indent=1, sort_keys=True) + "\n", 0o640, gid)


def _list_records(path):
    """The records of a list, in order, as (path fp, size, last change)."""
    with open(path, "rb") as f:
        while True:
            chunk = f.read(SIZE * 65536)
            if not chunk:
                return
            for i in range(0, len(chunk) - SIZE + 1, SIZE):
                p, _t, s, m = REC.unpack_from(chunk, i)
                yield p, s, m


def _by_bucket(recs):
    """(first byte, {path fp: [(size, last change), ...]}) in order."""
    cur, got = None, {}
    for p, s, m in recs:
        b = p >> 56
        if b != cur:
            if cur is not None:
                yield cur, got
            cur, got = b, {}
        got.setdefault(p, []).append((s, m))
    if cur is not None:
        yield cur, got


def keep(args):
    key = read_key(args.key_file)
    old = os.path.abspath(args.place).rstrip("/") or "/"
    root = os.fsencode(old)
    if not os.path.isdir(root):
        sys.exit(f"nomad-copycheck: {old} isn't a folder here")
    dest = os.path.abspath(args.to).rstrip("/")
    if dest == old or dest.startswith(old + "/") or old.startswith(dest + "/"):
        sys.exit("nomad-copycheck: --to must be outside --place, and --place outside --to")
    for a in args.against:
        if os.path.getsize(a) % SIZE:
            sys.exit(f"nomad-copycheck: {a} isn't a list this script made")
    if args.against_key_id and args.against_key_id != key_id(key):
        sys.exit("nomad-copycheck: those lists were made with another key")
    os.nice(19)
    # Its own temporary files (this copy's names among them) on the pool, not
    # in a small /tmp: inside DEST when it exists, else beside it.
    work = tempfile.mkdtemp(prefix=".nomad-keep-", dir=args.work or (dest if os.path.isdir(dest) else os.path.dirname(dest)))
    os.chmod(work, 0o700)
    bad = [0]
    # This copy's files, by the first byte of their fingerprint (names kept
    # here only, in a folder of root's, gone at the end).
    outs = [open(os.path.join(work, f"{b:02x}"), "wb", buffering=1 << 16) for b in range(256)]
    total = n = 0
    try:
        for rel, size, mtime in files(root, bad):
            p = fp(key, rel, 8)
            outs[p >> 56].write(REC.pack(p, 0, size, max(0, min(mtime, 0xFFFFFFFF))) + rel + b"\0")
            n += 1
            total += size
    finally:
        for f in outs:
            f.close()
    others = [_by_bucket(_list_records(a)) for a in args.against]
    heads = [next(g, None) for g in others]
    why = {"only here": [0, 0], "another size there": [0, 0], "newer here": [0, 0]}
    listed = os.path.join(work, "keep.list")
    with open(listed, "wb") as lst:
        for b in range(256):
            mine = os.path.join(work, f"{b:02x}")
            with open(mine, "rb") as f:
                data = f.read()
            os.unlink(mine)
            there = {}
            for i, h in enumerate(heads):
                while h is not None and h[0] < b:
                    h = heads[i] = next(others[i], None)
                if h is not None and h[0] == b:
                    for p, v in h[1].items():
                        there.setdefault(p, []).extend(v)
            j = 0
            while j < len(data):
                p, _t, size, mtime = REC.unpack_from(data, j)
                end = data.index(b"\0", j + SIZE)
                rel = data[j + SIZE:end]
                j = end + 1
                got = there.get(p)
                if not got:
                    reason = "only here"
                elif all(s != size for s, _m in got):
                    reason = "another size there"
                elif all(mtime > m for s, m in got if s == size):
                    reason = "newer here"
                else:
                    continue
                why[reason][0] += 1
                why[reason][1] += size
                lst.write(rel + b"\0")
    kept_n = sum(v[0] for v in why.values())
    kept_b = sum(v[1] for v in why.values())
    print(f"{old}: {n:,} files, {tb(total)}")
    for k, (c, s) in why.items():
        print(f"  {k}: {c:,} files, {tb(s)}")
    print(f"  to keep: {kept_n:,} files, {tb(kept_b)}; the rest ({n - kept_n:,} files, {tb(total - kept_b)}) "
          "are in the other copies too")
    if bad[0]:
        print(f"  {bad[0]:,} folder(s) or file(s) it couldn't read: look before going on")
    st = os.statvfs(dest if os.path.isdir(dest) else old)
    room = st.f_bavail * st.f_frsize
    print(f"  room where they go: {tb(room)}{'' if room > kept_b else '  -- NOT ENOUGH'}")
    if not args.do:
        print(f"A dry run: nothing copied. Run again with --do to copy them into {dest}.")
        shutil.rmtree(work, ignore_errors=True)
        return 0
    if not os.path.isdir(dest):
        shutil.rmtree(work, ignore_errors=True)
        sys.exit(f"nomad-copycheck: {dest} doesn't exist: make it first (its own dataset, compression on)")
    if room <= kept_b:
        shutil.rmtree(work, ignore_errors=True)
        sys.exit(f"nomad-copycheck: not enough room in {dest}")
    rsync = shutil.which("rsync")
    if not rsync:
        shutil.rmtree(work, ignore_errors=True)
        sys.exit("nomad-copycheck: no rsync here")
    started = time.time()
    rc = subprocess.call([rsync, "-aH", "--numeric-ids", "--from0", "--files-from=" + listed, old + "/", dest + "/"])
    print(f"rsync finished ({'ok' if rc == 0 else f'exit {rc}'}) in {(time.time() - started) / 3600:.1f} h")
    missing = wrong = 0
    with open(listed, "rb") as f:
        names = f.read().split(b"\0")
    for rel in names:
        if not rel:
            continue
        try:
            a = os.lstat(root + b"/" + rel)
            c = os.lstat(os.fsencode(dest) + b"/" + rel)
        except FileNotFoundError:
            missing += 1
            continue
        if a.st_size != c.st_size:
            wrong += 1
    shutil.rmtree(work, ignore_errors=True)
    if missing or wrong or rc:
        print(f"CHECK FAILED: {missing:,} of the {kept_n:,} files missing in {dest}, {wrong:,} with another size. "
              "Keep the older copy.")
        return 1
    print(f"CHECK OK: all {kept_n:,} files ({tb(kept_b)}) are in {dest} with their sizes.")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="nomad-copycheck", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("key", help="print a new key (once; copy the same file to every NAS compared)")
    m = sub.add_parser("manifest", help="each --place's list of files (no names)")
    m.add_argument("--place", action="append", required=True)
    m.add_argument("--out", required=True)
    m.add_argument("--key-file", required=True)
    m.add_argument("--group", help="the group that may read the lists (the collector's)")
    m.add_argument("--max-hours", type=float, default=20)
    k = sub.add_parser("keep", help="what only --place holds; with --do, copy it into --to")
    k.add_argument("--place", required=True)
    k.add_argument("--against", action="append", required=True, help="another copy's list (copies/KEY.list)")
    k.add_argument("--against-key-id", help="the key id the other NAS's copies.json gives (checked)")
    k.add_argument("--to", required=True)
    k.add_argument("--key-file", required=True)
    k.add_argument("--work", help="where its own temporary files go (default: the system's)")
    k.add_argument("--do", action="store_true", help="copy them (without it: a dry run)")
    args = ap.parse_args(argv)
    if args.cmd == "key":
        print(os.urandom(32).hex())
        return 0
    if args.cmd == "manifest":
        os.nice(19)
        manifest(args)
        return 0
    if args.cmd == "keep":
        return keep(args)
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
