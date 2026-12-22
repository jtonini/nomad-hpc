"""1.90.0: the same folders in more than one place (nomad.storage.copies),
from the storage scans: matched to the byte, or maybe (same name, close in
size); a declared backup apart; who sees which; the totals counted once."""
import json
import sqlite3

import pytest

from nomad.collectors.storage_use import SCHEMA
from nomad.storage import copies as C

GB = 10**9
WHEN = "2026-12-20T02:00:00"


def _db(path):
    conn = sqlite3.connect(path)
    conn.executescript(SCHEMA)
    return conn


def _top(conn, server, path, top, owner, size, files, newest="2026-11-01T10:00:00", when=WHEN):
    conn.execute("INSERT INTO storage_tops (scanned_at, server, path, top, top_uid, top_owner, bytes, files, newest, "
                 "complete, stands) VALUES (?, ?, ?, ?, 1001, ?, ?, ?, ?, 1, 1)",
                 (when, server, path, top, owner, size, files, newest))


def _folder(conn, server, path, top, folder, owner, size, files, newest="2026-11-01T10:00:00", top_owner=None):
    conn.execute("INSERT INTO storage_folders (scanned_at, server, path, top, top_uid, top_owner, folder, owner_uid, "
                 "owner, bytes, files, newest, complete) VALUES (?, ?, ?, ?, 1001, ?, ?, 1001, ?, ?, ?, ?, 1)",
                 (WHEN, server, path, top, top_owner or owner, folder, owner, size, files, newest))


def _report(conn, server, copy_of=None, copies=None):
    conn.execute("INSERT INTO storage_reports (server, mode, started, copy_of, copies) VALUES (?, 'scan', ?, ?, ?)",
                 (server, WHEN, copy_of, json.dumps(copies) if copies else None))


@pytest.fixture
def lab(tmp_path):
    conn = _db(tmp_path / "s.db")
    for s in ("old-nas", "new-nas"):
        _report(conn, s)
    _report(conn, "backup-nas", copy_of="new-nas")
    # ann's folder, whole, on the old NAS and the new one, and on the new one's backup
    _top(conn, "old-nas", "/mnt/old", "ann", "ann", 5 * GB, 1000, newest="2025-03-01T00:00:00")
    _folder(conn, "old-nas", "/mnt/old", "ann", "proj", "ann", 4 * GB, 800)
    _top(conn, "new-nas", "/mnt/new", "ann", "ann", 5 * GB, 1000, newest="2026-12-01T00:00:00")
    _folder(conn, "new-nas", "/mnt/new", "ann", "proj", "ann", 4 * GB, 800)
    _top(conn, "backup-nas", "/mnt/bk", "ann", "ann", 5 * GB, 1000, newest="2026-12-01T00:00:00")
    # bob's folder on the old NAS, and a slightly older copy inside the PI's lab folder on the new one
    _top(conn, "old-nas", "/mnt/old", "bob", "bob", 10 * GB, 2000)
    _top(conn, "new-nas", "/mnt/new", "lab", "pi", 20 * GB, 4000)
    _folder(conn, "new-nas", "/mnt/new", "lab", "bob", "bob", int(9.6 * GB), 1960, top_owner="pi")
    # small folders that agree by chance: not matched
    _top(conn, "old-nas", "/mnt/old", "tiny1", "zed", 10_000, 3)
    _top(conn, "new-nas", "/mnt/new", "tiny2", "yan", 10_000, 3)
    # a top folder that holds one folder, and a copy of it elsewhere under another name
    _top(conn, "old-nas", "/mnt/old", "carl", "carl", 2 * GB, 10)
    _folder(conn, "old-nas", "/mnt/old", "carl", "data", "carl", 2 * GB, 10)
    _folder(conn, "old-nas", "/mnt/old", "carl", ".", "carl", 0, 0)
    _top(conn, "new-nas", "/mnt/new", "carl-moved", "carl", 2 * GB, 10)
    conn.commit()
    yield conn
    conn.close()


def _places(g):
    return [(p["server"], C.where(p), p["role"]) for p in g["places"]]


def test_the_same_to_the_byte_whatever_the_name_and_a_backup_apart(lab):
    groups = C.find(lab)
    ann = next(g for g in groups if g["name"] == "ann")
    assert ann["kind"] == "size"            # 1.91.0: no fingerprint, the same size
    assert _places(ann) == [("new-nas", "/mnt/new/ann", "kept"), ("backup-nas", "/mnt/bk/ann", "backup"),
                            ("old-nas", "/mnt/old/ann", "also")]
    assert [(p["why"], p["backup_of"]) for p in ann["places"]] == [("newest", None), ("set", "new-nas"), (None, None)]
    assert ann["extra_bytes"] == 5 * GB and ann["backups"] == 1
    # the folders inside two whole matches are not a match of their own
    assert not [g for g in groups if g["name"] == "proj"]
    carl = next(g for g in groups if "carl" in g["owners"])
    # a top folder and the one folder it holds are one place
    assert sorted(C.where(p) for p in carl["places"]) == ["/mnt/new/carl-moved", "/mnt/old/carl"]
    assert carl["name"] is None and carl["kind"] == "size"


def test_maybe_the_same_name_close_in_size_and_nothing_small(lab):
    groups = C.find(lab)
    bob = next(g for g in groups if g["name"] == "bob")
    assert bob["kind"] == "maybe"
    assert {C.where(p) for p in bob["places"]} == {"/mnt/old/bob", "/mnt/new/lab/bob"}
    assert not [g for g in groups if {"zed", "yan"} & set(g["owners"])]
    # close = 0: only the same to the byte
    assert not [g for g in C.find(lab, C.Settings(min_bytes=GB, close=0.0)) if g["kind"] == "maybe"]
    # a larger floor leaves the 2 GB match out
    assert not [g for g in C.find(lab, C.Settings(min_bytes=3 * GB)) if "carl" in g["owners"]]


def test_a_path_holding_copies_of_another_servers_path(tmp_path):
    conn = _db(tmp_path / "p.db")
    _report(conn, "src")
    _report(conn, "nas", copies={"/mnt/pool/home-copy": "src:/home"})
    _top(conn, "src", "/home", "dee", "dee", 3 * GB, 50)
    _top(conn, "nas", "/mnt/pool/home-copy", "dee", "dee", 3 * GB, 50)
    _top(conn, "nas", "/mnt/pool/other", "dee", "dee", 3 * GB, 50)
    conn.commit()
    (g,) = C.find(conn)
    roles = {C.where(p): p["role"] for p in g["places"]}
    assert roles["/mnt/pool/home-copy/dee"] == "backup"
    assert sorted(roles[k] for k in ("/home/dee", "/mnt/pool/other/dee")) == ["also", "kept"]
    assert g["extra_bytes"] == 3 * GB
    # a place and its backup alone: counted, not listed
    conn.execute("DELETE FROM storage_tops WHERE path = '/mnt/pool/other'")
    conn.commit()
    a = C.answer(C.find(conn), C.Settings(), None)
    assert a["groups"] == [] and a["only_backups"] == 1 and a["totals"]["backups"] == 1
    assert a["totals"]["backup_bytes"] == 3 * GB and a["totals"]["extra_bytes"] == 0


def test_who_sees_which_places(lab):
    groups = C.find(lab)
    # a person: their own places only, no names
    mine = C.answer(groups, C.Settings(), {"bob"}, names=False)
    (g,) = mine["groups"]
    assert {p["where"] for p in g["places"]} == {"/mnt/old/bob", "/mnt/new/lab/bob"}
    assert "owners" not in g and all("owner" not in p for p in g["places"])
    # someone with one place in a match sees no match
    assert C.answer(groups, C.Settings(), {"pi"}, names=False)["groups"] == []
    # a lab's people: theirs, with names; someone else's place in the match left out
    lab_view = C.answer(groups, C.Settings(), {"ann", "pi"})
    (g,) = lab_view["groups"]
    assert g["owners"] == ["ann"] and len(g["places"]) == 3
    # staff: every match
    assert len(C.answer(groups, C.Settings(), None)["groups"]) == 3


def test_the_space_beyond_one_place_is_counted_once(tmp_path):
    conn = _db(tmp_path / "t.db")
    for s in ("a", "b", "c"):
        _report(conn, s)
    _top(conn, "a", "/p", "eve", "eve", 6 * GB, 100, newest="2026-12-01T00:00:00")
    _folder(conn, "a", "/p", "eve", "x", "eve", 4 * GB, 60)
    _top(conn, "b", "/p", "eve", "eve", 6 * GB, 100)
    _folder(conn, "b", "/p", "eve", "x", "eve", 4 * GB, 60)
    # eve's x also on c: its own match, whose copy on b is inside b's eve, counted with it
    _top(conn, "c", "/q", "x", "eve", 4 * GB, 60)
    conn.commit()
    groups = C.find(conn)
    assert {g["name"] for g in groups} == {"eve", "x"}
    t = C.totals(groups)
    x = next(g for g in groups if g["name"] == "x")
    assert [p["role"] for p in x["places"]].count("also") == 2
    # 6 GB (b's eve) + 4 GB (one more x) beyond one place: b's x is inside b's eve
    assert t["extra_bytes"] == 10 * GB
    assert t["groups"] == 2 and t["size"] == 2 and t["with_more"] == 2


def test_a_server_with_no_backup_keeps_its_folder_and_one_copy_elsewhere_is_its_backup(tmp_path):
    conn = _db(tmp_path / "n.db")
    for srv in ("hpc", "nas1", "nas2"):
        _report(conn, srv)
    _top(conn, "hpc", "/scratch", "fay", "fay", 8 * GB, 400, newest="2026-10-01T00:00:00")
    _top(conn, "nas1", "/mnt/a", "fay", "fay", 8 * GB, 400, newest="2026-11-01T00:00:00")
    _top(conn, "nas2", "/mnt/b", "fay", "fay", 8 * GB, 400, newest="2026-12-01T00:00:00")
    conn.commit()
    s = C.Settings(no_backup=frozenset({"hpc"}))
    (g,) = C.find(conn, s)
    assert [(p["server"], p["role"], p["why"], p["backup_of"]) for p in g["places"]] == [
        ("hpc", "kept", "no_backup", None), ("nas2", "backup", "no_backup", "hpc"), ("nas1", "also", None, None)]
    assert g["extra_bytes"] == 8 * GB
    # without the setting: the one changed last is kept, both others are more copies
    (g,) = C.find(conn)
    assert [(p["server"], p["role"]) for p in g["places"]] == [("nas2", "kept"), ("hpc", "also"), ("nas1", "also")]
    # a declared backup of the cluster: that one is its backup, and the other NAS is a copy more
    conn.execute("UPDATE storage_reports SET copy_of = 'hpc' WHERE server = 'nas1'")
    conn.commit()
    (g,) = C.find(conn, s)
    assert [(p["server"], p["role"], p["why"]) for p in g["places"]] == [
        ("hpc", "kept", "no_backup"), ("nas1", "backup", "set"), ("nas2", "also", None)]
    a = C.answer([g], s, None)
    assert a["no_backup"] == ["hpc"] and a["groups"][0]["places"][1]["backup_of"] == "hpc"


def test_settings_from_nomad_toml():
    assert C.settings({}) == C.Settings(min_bytes=10**9, close=0.1, problems=(), no_backup=frozenset())
    assert C.settings({"console": {"storage_copies": {"no_backup": ["hpc1"]}}}).no_backup == {"hpc1"}
    assert C.settings({"console": {"storage_copies": {"no_backup": "hpc1"}}}).problems
    s = C.settings({"console": {"storage_copies": {"min_gb": 5, "close": 0}}})
    assert s.min_bytes == 5 * GB and s.close == 0.0
    s = C.settings({"console": {"storage_copies": {"min_gb": "big", "close": 0.9}}})
    assert s.min_bytes == GB and s.close == 0.1 and len(s.problems) == 2
