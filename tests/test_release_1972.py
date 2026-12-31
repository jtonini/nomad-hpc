"""1.97.2: a lab's storage plan looks at every shared place where its
people have big folders (a cluster's /scratch and /home, a shared home), one
step a place; and the repeats scan says, place by place, whether its
filesystem can share blocks."""
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "nomad" / "storage" / "repeats_scan.py"


def _scan(tmp_path, *sharing):
    for place in ("scratch", "home"):
        top = tmp_path / place / "ann"
        top.mkdir(parents=True)
        data = os.urandom(2 << 20)
        for n in ("a.dat", "b.dat"):
            (top / n).write_bytes(data)
    out = tmp_path / "out"
    subprocess.run([sys.executable, "-I", str(SCRIPT), "scan", "--place", str(tmp_path / "scratch"),
                    "--place", str(tmp_path / "home"), "--out", str(out), "--min-uid", "0", *sharing],
                   check=True, capture_output=True)
    return out


def test_each_place_says_whether_its_filesystem_shares_blocks(tmp_path):
    out = _scan(tmp_path, "--sharing", str(tmp_path / "scratch"))
    doc = json.loads((out / "repeats.json").read_text())
    by = {Path(p["path"]).name: p["sharing"] for p in doc["places"]}
    assert by == {"scratch": True, "home": False} and doc["sharing"] is True
    from nomad.collectors import storage_use as su
    c = su.StorageUseCollector({"sources": [{"server": "fs1", "dir": str(out)}], "every_minutes": 0.001},
                               tmp_path / "site.db")
    c.store(c.collect())
    rows = dict(sqlite3.connect(tmp_path / "site.db").execute(
        "SELECT path, sharing FROM storage_repeats"))
    assert rows == {str(tmp_path / "scratch"): 1, str(tmp_path / "home"): 0}


def test_sharing_alone_still_means_every_place(tmp_path):
    out = _scan(tmp_path, "--sharing")
    assert all(p["sharing"] for p in json.loads((out / "repeats.json").read_text())["places"])
    out2 = _scan(tmp_path / "none")
    assert not any(p["sharing"] for p in json.loads((out2 / "repeats.json").read_text())["places"])


def test_an_older_repeats_file_without_places_sharing_takes_the_files():
    from nomad.collectors.storage_use import parse_repeats
    doc = parse_repeats(json.dumps({"nomad_repeats": 1, "started": "2026-12-31T09:43:08", "sharing": True,
                                    "places": [{"path": "/scratch", "tops": []}]}))
    assert doc["places"][0]["sharing"] is None and doc["sharing"] is True
