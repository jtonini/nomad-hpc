"""Fix 76: what is sent is the script text the person was shown (its sha256
goes with it; nomad 1.25.1 checks it and sends its own copy), and a job's
details through the gate.

    python -m pytest -q tests/console/test_console_fix76.py
"""
from test_console_fix75 import _wait, world  # noqa: F401  (fixture)

H = "c" * 64


def test_a_send_carries_the_text_shown(world):  # noqa: F811
    client, who, calls, audit, _ = world
    for op, extra in (("submit", {"script": "/scratch/amy/r/job.sh"}), ("again", {"job": "86307"})):
        r = client.post("/api/submit/ask", json={"site": "hpc1", "op": op, **extra})
        assert r.status_code == 400 and "sha256" in r.json()["detail"]          # not pinned: never sent
        r = client.post("/api/submit/ask", json={"site": "hpc1", "op": op, "sha256": "C" * 64, **extra})
        assert r.status_code == 400                                              # not a sha256
        r = client.post("/api/submit/ask", json={"site": "hpc1", "op": op, "sha256": H, **extra})
        assert r.status_code == 200, r.text
        _wait(client, r.json()["id"])
        assert calls[-1][1:] == (op, "amy", {**extra, "sha256": H})
    assert [a["action"] for a in audit] == ["gate_submit", "gate_submit_end", "gate_again", "gate_again_end"]


def test_a_jobs_details_are_a_read_of_ones_own(world):  # noqa: F811
    client, who, calls, audit, _ = world
    r = client.post("/api/submit/ask", json={"site": "hpc1", "op": "job", "job": "86307", "user": "bob"})
    assert r.status_code == 200, r.text
    _wait(client, r.json()["id"])
    assert calls[-1] == ("hpc1", "job", "amy", {"job": "86307"}) and audit == []
    assert client.post("/api/submit/ask", json={"site": "hpc1", "op": "job", "job": "1;id"}).status_code == 400
