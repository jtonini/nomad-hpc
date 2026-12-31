# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""Copies of one server compared file by file (1.97.0), from the lists
nomad-copycheck.py makes on each NAS (copies.json and copies/KEY.list): no
file names, only a fingerprint of each path, its top folder's, its size and
its last change. For each copy: how many of its files the others have too
(the same path and size), have with another size, have older, or don't have
at all -- what would be lost with it.
"""
from __future__ import annotations

import hashlib
import heapq
import json
import os
from pathlib import Path

from nomad.storage.copycheck import REC, SIZE

KINDS = ("same", "other_size", "newer", "only")


def records(path: str | Path, tag: int):
    """(path fp, tag, size, last change, top fp) of each record, in order."""
    with open(path, "rb") as f:
        while True:
            chunk = f.read(SIZE * 65536)
            if not chunk:
                return
            cut = len(chunk) - len(chunk) % SIZE
            for p, t, s, m in REC.iter_unpack(chunk[:cut]):
                yield p, tag, s, m, t


def compare(lists: list[str | Path]) -> list[dict]:
    """For each list (a copy), what the others say of its files."""
    out = [{k + "_files": 0 for k in KINDS} | {k + "_bytes": 0 for k in KINDS}
           | {"files": 0, "bytes": 0, "tops": set(), "only_tops": set()} for _ in lists]
    group: list[tuple] = []
    cur = None

    def settle(g):
        if len(g) == 1:
            _p, i, s, _m, t = g[0]
            o = out[i]
            o["only_files"] += 1
            o["only_bytes"] += s
            o["only_tops"].add(t)
            return
        for _p, i, s, m, _t in g:
            same = [x for x in g if x[1] != i and x[2] == s]
            if not same:
                kind = "other_size"
            elif all(m > x[3] for x in same):
                kind = "newer"
            else:
                kind = "same"
            out[i][kind + "_files"] += 1
            out[i][kind + "_bytes"] += s

    for rec in heapq.merge(*(records(p, i) for i, p in enumerate(lists))):
        o = out[rec[1]]
        o["files"] += 1
        o["bytes"] += rec[2]
        o["tops"].add(rec[4])
        if rec[0] != cur:
            if group:
                settle(group)
            group, cur = [rec], rec[0]
        else:
            group.append(rec)
    if group:
        settle(group)
    for o in out:
        o["tops"], o["only_tops"] = len(o["tops"]), len(o["only_tops"])
    return out


def sha256_of(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_index(text: str) -> dict:
    """copies.json, checked: {key_id, places: [{place, file, files, bytes,
    tops, unreadable, started, finished, sha256}], script, python, key_file,
    out}. ValueError when it isn't one."""
    doc = json.loads(text)
    if not isinstance(doc, dict) or doc.get("nomad_copycheck") != 1 or not isinstance(doc.get("places"), list):
        raise ValueError("not a nomad-copycheck index")
    places = []
    for p in doc["places"]:
        if not isinstance(p, dict) or not isinstance(p.get("place"), str) or not isinstance(p.get("file"), str):
            continue
        f = p["file"]
        if os.path.isabs(f) or ".." in f.split("/") or not f.startswith("copies/") or not f.endswith(".list"):
            continue                     # only its own lists, by their own names
        if not isinstance(p.get("sha256"), str) or len(p["sha256"]) != 64:
            continue
        places.append({k: p.get(k) for k in ("place", "file", "files", "bytes", "tops", "unreadable",
                                              "started", "finished", "sha256")})
    return {"key_id": str(doc.get("key_id") or ""), "places": places,
            **{k: doc.get(k) if isinstance(doc.get(k), str) else None
               for k in ("script", "python", "key_file", "out", "host")}}
