"""1.91.0: each folder's file-list fingerprint, from the nightly scan (its
files' names below it and their sizes, sorted and hashed), stored, and the
same folders in more than one place matched by it: the same files, whatever
the folders are called and whatever space each takes; different files when
the fingerprints differ, whatever the totals say."""
import json
import os
import sqlite3
import stat
import time
from pathlib import Path

import pytest

from nomad import storage
from nomad.collectors import storage_use as su
from nomad.storage import copies as C
from test_storage import _bsd_env, _run

GB = 10**9


def _files(root: Path, files: dict) -> Path:
    for name, data in files.items():
        f = root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(data)
    return root


PROJECT = {"data/a.txt": b"hello\n", "data/sub/b.bin": os.urandom(5000), "notes.txt": b"x"}


def _scan(tmp_path, out, *paths, env=None, more=()):
    _run(tmp_path, "-d", str(out), *more, "scan", *map(str, paths), env=env)
    return storage.parse((out / "scan.txt").read_text())


def _prints(rep):
    """(path, top) -> the top folder's fingerprint and its folders'."""
    return {(t.path, t.name): (t.fingerprint, {f.name: f.fingerprint for f in t.folders}) for t in rep.tops}


@pytest.mark.parametrize("flavour", ["gnu", "bsd"])
def test_a_folder_copied_elsewhere_has_the_same_fingerprint(tmp_path, flavour):
    env = _bsd_env(tmp_path) if flavour == "bsd" else None
    p1, p2 = tmp_path / "p1", tmp_path / "p2"
    _files(p1 / "ann", PROJECT)
    _files(p2 / "bob" / "ann-copy", PROJECT)                  # the same files, a folder inside another
    _files(p2 / "bob" / "other", {"z.txt": b"zz"})
    old = p2 / "bob" / "ann-copy" / "notes.txt"
    os.utime(old, (time.time() - 99 * 86400,) * 2)             # copied without its dates: the same files
    r1 = _scan(tmp_path, tmp_path / "o1", p1, env=env)
    r2 = _scan(tmp_path, tmp_path / "o2", p2, env=env)
    assert r1.fingerprints == r2.fingerprints == "md5"
    ann, ann_folders = _prints(r1)[(str(p1), "ann")]
    bob, bob_folders = _prints(r2)[(str(p2), "bob")]
    assert ann and ann.startswith("md5:") and bob and ann != bob
    assert bob_folders["ann-copy"] == ann                      # a top folder there, a folder in one here
    assert ann_folders["data"] and ann_folders.get(".") is None
    # one file more: another fingerprint
    (p2 / "bob" / "ann-copy" / "data" / "c.txt").write_text("new\n")
    time.sleep(1.1)
    r3 = _scan(tmp_path, tmp_path / "o2", p2, env=env)
    assert _prints(r3)[(str(p2), "bob")][1]["ann-copy"] != ann
    # the file names were the runner's alone, and are gone
    assert not list((tmp_path / "o2").glob("scan.fp*"))


def test_the_file_names_are_kept_from_the_group_while_it_runs(tmp_path):
    p1 = _files(tmp_path / "p1" / "ann", PROJECT).parent
    out = tmp_path / "o"
    shim = tmp_path / "shimfp"
    shim.mkdir()
    # md5sum, looking at the list's file while it is being hashed
    (shim / "md5sum").write_text(f"#!/bin/sh\nfor f in {out}/scan.fp.*; do stat -c %a \"$f\" >> {tmp_path}/modes; done\n"
                                 "exec /usr/bin/env -u PATH md5sum 2>/dev/null || exec /usr/bin/md5sum\n")
    (shim / "md5sum").chmod(0o755)
    _run(tmp_path, "-d", str(out), "scan", str(p1), env={"PATH": f"{shim}:{os.environ['PATH']}"})
    modes = set((tmp_path / "modes").read_text().split())
    assert modes == {"600"}


def test_no_fingerprint_when_not_every_file_is_listed(tmp_path):
    p = tmp_path / "p"
    _files(p / "ann", PROJECT)
    _files(p / "cyd", {"ok.txt": b"1", "odd\nname.txt": b"2"})   # a name with a line break
    rep = _scan(tmp_path, tmp_path / "o", p)
    prints = _prints(rep)
    assert prints[(str(p), "ann")][0]
    assert prints[(str(p), "cyd")] == (None, {".": None, "/": None})
    # -N: none taken, and said
    rep = _scan(tmp_path, tmp_path / "o2", p, more=("-N",))
    assert rep.fingerprints == "none: -N" and not any(t.fingerprint for t in rep.tops)


def test_measured_as_each_owner_the_same_fingerprints(tmp_path):
    p1 = tmp_path / "p1"
    _files(p1 / "ann", PROJECT)
    plain = _prints(_scan(tmp_path, tmp_path / "o1", p1))
    owner = _prints(_scan(tmp_path, tmp_path / "o2", p1, more=("-O",)))
    assert owner[(str(p1), "ann")] == plain[(str(p1), "ann")] and plain[(str(p1), "ann")][0]


def test_an_older_wrapper_gives_no_size_and_no_fingerprint():
    # Its L lines have no size: the figures as before, no fingerprint.
    text = "\n".join(["#nomad-storage\t1\tscan", "#fingerprints\tmd5", "#top\t/p\tann\t1001\t1700000000",
                      "F\tdata\t1001\t4096\t1\t1700000000\t0\t0", "#rc\t0", "H\tdata\tnot-a-hash", "#denied\t0",
                      "#endtop\t1", "#finished\t1700000001", ""])
    rep = storage.parse(text)
    assert rep.tops[0].folders[0].fingerprint is None
    # a file from before 1.91.0: no line, no fingerprint, parsed as before
    old = text.replace("#fingerprints\tmd5\n", "").replace("H\tdata\tnot-a-hash\n", "")
    assert storage.parse(old).fingerprints is None


def test_the_collector_keeps_them_and_copies_match_on_them(tmp_path):
    p1, p2 = tmp_path / "p1", tmp_path / "p2"
    big = os.urandom(3000)
    _files(p1 / "ann", {"run/x.bin": big, "run/y.txt": b"y"})
    _files(p2 / "ann-old", {"x.bin": big, "y.txt": b"y"})      # ann's "run", as a top folder elsewhere
    _files(p2 / "zed", {"x.bin": os.urandom(3000), "y.txt": b"zz"})  # the same space and files, other sizes
    out1, out2 = tmp_path / "o1", tmp_path / "o2"
    _run(tmp_path, "-d", str(out1), "scan", str(p1))
    _run(tmp_path, "-d", str(out2), "scan", str(p2))
    db = tmp_path / "site.db"
    c = su.StorageUseCollector({"sources": [{"server": "nas1", "dir": str(out1)}, {"server": "nas2", "dir": str(out2)}],
                                "every_minutes": 0.001}, db)
    c.store(c.collect())
    conn = sqlite3.connect(db)
    run_fp = conn.execute("SELECT fingerprint FROM storage_folders WHERE top = 'ann' AND folder = 'run'").fetchone()[0]
    old_fp = conn.execute("SELECT fingerprint FROM storage_tops WHERE top = 'ann-old'").fetchone()[0]
    assert run_fp and run_fp == old_fp
    assert conn.execute("SELECT fingerprints FROM storage_reports WHERE mode = 'scan' LIMIT 1").fetchone()[0] == "md5"
    groups = C.find(conn, C.Settings(min_bytes=1))
    (g,) = [g for g in groups if g["kind"] == "files"]
    assert sorted(C.where(p) for p in g["places"]) == [f"{p1}/ann/run", f"{p2}/ann-old"]
    # zed's folder: the same size and number of files as ann-old, other files: no match
    assert not [g for g in groups if any(C.where(p).endswith("/zed") for p in g["places"])]


def _db(tmp_path):
    conn = sqlite3.connect(tmp_path / "m.db")
    conn.executescript(su.SCHEMA)
    for s in ("a", "b", "c"):
        conn.execute("INSERT INTO storage_reports (server, mode, started) VALUES (?, 'scan', '2026-12-20T01:30')", (s,))
    return conn


def _top(conn, server, top, owner, size, files, fp=None, path="/p", newest="2026-12-01T00:00:00"):
    conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_owner, bytes, files, newest, complete, "
                 "stands, fingerprint) VALUES ('2026-12-20T01:30', ?, ?, ?, ?, ?, ?, ?, 1, 1, ?)",
                 (server, path, top, owner, size, files, newest, fp))


def test_the_same_files_take_less_space_on_a_compressed_pool(tmp_path):
    conn = _db(tmp_path)
    _top(conn, "a", "ann", "ann", 5 * GB, 900, fp="md5:" + "1" * 32)
    _top(conn, "b", "ann", "ann", 3 * GB, 900, fp="md5:" + "1" * 32)   # compressed: less space
    _top(conn, "c", "cy", "cy", 5 * GB, 900, fp="md5:" + "2" * 32)    # ann's size and files, other files
    conn.commit()
    groups = C.find(conn)
    assert [(g["kind"], sorted(p["server"] for p in g["places"])) for g in groups] == [("files", ["a", "b"])]
    assert all(p["checked"] for p in C.answer(groups, C.Settings(), None)["groups"][0]["places"])


def test_the_same_size_where_one_has_no_fingerprint_and_maybe_only_ones_own(tmp_path):
    conn = _db(tmp_path)
    _top(conn, "a", "ann", "ann", 5 * GB, 900, fp="md5:" + "1" * 32)
    _top(conn, "b", "ann-bk", "ann", 5 * GB, 900)                 # a server not yet on 1.91.0
    # two people's conda installs: the same name, close in size: no match
    _top(conn, "a", "miniconda3", "dee", 4 * GB, 40_000)
    _top(conn, "b", "miniconda3", "eli", int(4.1 * GB), 40_500)
    # hidden folders: never "maybe"
    _top(conn, "a", ".cache", "fay", 2 * GB, 100)
    _top(conn, "b", ".cache", "fay", int(2.05 * GB), 101)
    # one person's older copy: maybe
    _top(conn, "a", "thesis", "gus", 9 * GB, 800, newest="2026-12-10T00:00:00")
    _top(conn, "c", "thesis", "gus", int(8.7 * GB), 780, newest="2025-06-01T00:00:00")
    conn.commit()
    got = {(g["kind"], g["name"]) for g in C.find(conn)}
    assert got == {("size", None), ("maybe", "thesis")}
    t = C.totals(C.find(conn))
    assert (t["files"], t["size"], t["maybe"]) == (0, 1, 1)


def test_the_cli_and_the_look_count_the_kinds(tmp_path):
    from click.testing import CliRunner

    from nomad.cli import cli
    conn = _db(tmp_path)
    _top(conn, "a", "ann", "ann", 5 * GB, 900, fp="md5:" + "1" * 32)
    _top(conn, "b", "ann", "ann", 3 * GB, 900, fp="md5:" + "1" * 32)
    conn.commit()
    conn.close()
    r = CliRunner().invoke(cli, ["storage", "copies", "--db", str(tmp_path / "m.db"), "--counts"])
    assert r.exit_code == 0, r.output
    assert "1 match(es) of 1 GB or more (1 the same files, 0 the same size, 0 maybe)" in r.output
    r = CliRunner().invoke(cli, ["storage", "copies", "--db", str(tmp_path / "m.db"), "--json"])
    d = json.loads(r.output)
    assert d["groups"][0]["kind"] == "files" and d["totals"]["files"] == 1


def test_the_script_says_how_it_hashes():
    text = storage.script_text()
    assert "FPHASH=md5sum" in text and "FPHASH='md5 -q'" in text and "(umask 077 && : > \"$FPF\")" in text
    assert stat.S_IMODE(0o600) == 0o600
