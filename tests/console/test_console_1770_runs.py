"""nomad 1.77.0: buttons that run a site's own commands, through the Shell's keys.

    python -m pytest -q tests/console/test_console_1770_runs.py

POST /api/admin/runs/request makes the account a request asks for; POST
/api/admin/runs/lab takes someone out of a lab's group as the lab check's
to-do says. Administrators only, never while viewing as someone; each run
takes the administrator's Console password (it unlocks their Shell key);
wrong ones are counted and told as the Shell's are; the audit log has each
run before it starts; "do", once the check shows it took, closes the request
(and emails the PI) or marks the to-do item done; an error closes nothing.
ssh is stood in for by a script that runs the command here.
"""
import json
import sqlite3
import time
from datetime import datetime, timedelta

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("cryptography")
from fastapi import Depends, FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from nomad.console.app.api.routes import auth, lab_accounts, staff_runs  # noqa: E402
from nomad.console.app.api.routes import shell as shell_routes  # noqa: E402
from nomad.console.app.services import shell as S  # noqa: E402
from nomad.console.app.services.access import require_admin  # noqa: E402

PASSWORD = "correct horse battery staple"
NOW = datetime.now().replace(microsecond=0)
FAKE_SSH = """#!/bin/sh
# stands in for ssh: runs the command (its last word) here
for a; do last="$a"; done
exec /bin/sh -c "$last"
"""


def _config(tmp_path):
    return {
        "console": {
            "shell": {"enabled": True, "machines": {"hpc1": "hpcadmin@hpc1"}},
            "labs": {"group_pattern": "{netid}$",
                     "check": {"mail_domain": "example.edu", "send_from": "RC <rc@example.edu>"},
                     "accounts": {"notify": ["hpc@example.edu"], "run": {"hpc1": {
                         "login": False,
                         "make": ["sh", "-c", 'echo "made $1 for $2 in $3"; echo "$1" > made.txt', "x",
                                  "{netid}", "{pi}", "{group}"],
                         "make_preview": ["echo", "would make", "{netid}"],
                         "remove": ["sh", "-c", 'echo "took $1 out of $2"; echo "$1" > out.txt', "x", "{netid}",
                                    "{group}"],
                         "check": ["sh", "-c", 'cat made.txt >/dev/null 2>&1 && echo "student $1"', "x",
                                   "{group}"],
                         "folder": str(tmp_path / "there")}}}}},
        "directory": {"people": {"ann": "Ann Lee", "bo": "Bo Kim", "pmorgan": "Pat Morgan"}},
        "support": {"email": "hpc@example.edu"}, "notices": {"link": "https://console.example.edu"}}


def _hub(path):
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE group_membership (username TEXT, group_name TEXT, gid INTEGER, cluster TEXT,
            collected_at TEXT, has_account INTEGER, source_site TEXT);
        CREATE TABLE jobs (job_id TEXT, user_name TEXT, partition TEXT, submit_time TEXT, source_site TEXT);
        CREATE TABLE node_state (timestamp TEXT, node_name TEXT, source_site TEXT);""")
    t = (NOW - timedelta(hours=1)).isoformat()
    for u in ("pmorgan", "ann"):
        c.execute("INSERT INTO group_membership VALUES (?, 'pmorgan$', 1, 'hpc1', ?, 1, 'hpc1')", (u, t))
    c.execute("INSERT INTO node_state VALUES (?, 'n1', 'hpc1')", (t,))
    c.commit()
    c.close()


@pytest.fixture
def world(tmp_path, monkeypatch):
    from nomad import account_requests as A
    from nomad import directory as D
    from nomad import lab_check as L
    from nomad import mail
    monkeypatch.setattr(S, "KEY_DIR", tmp_path / "home" / ".nomad" / "shell_keys")
    monkeypatch.setattr(S, "KNOWN_HOSTS", tmp_path / "home" / ".nomad" / "shell_known_hosts")
    S._TRIES.clear()
    monkeypatch.setattr(auth, "USERS_FILE", tmp_path / "users.json")
    monkeypatch.setattr(auth, "SECRET_FILE", tmp_path / "secret.key")
    monkeypatch.setattr(auth, "SECRET_KEY", None)
    monkeypatch.setattr(auth, "_view_as_ended_file", lambda: tmp_path / "ended.json")
    auth._ENDED_HERE.clear()
    auth._SESSIONS_READ.update(at=0.0, mtime=None, ended={})
    users = {}
    for name, role in (("ada", "admin"), ("oz", "operator"), ("vic", "viewer")):
        hashed, salt = auth._hash_password(PASSWORD)
        users[name] = {"role": role, "password_hash": hashed, "salt": salt}
    auth._save_users(users)
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    (tmp_path / "there").mkdir()
    config = _config(tmp_path)
    _hub(tmp_path / "combined.db")
    rec_path = tmp_path / "lab_check.db"

    def context():
        from nomad.facts import open_readonly
        return A, D, config, L.settings(config, None), A.settings(config), \
            open_readonly(tmp_path / "combined.db"), rec_path
    monkeypatch.setattr(lab_accounts, "_context", context)
    monkeypatch.setattr(lab_accounts, "_report", lambda: None)
    lab_accounts._labs_kept.clear()
    monkeypatch.setattr(shell_routes, "_config", lambda: config)
    alerts, sent, audit = [], [], []
    monkeypatch.setattr(S, "send_alert", lambda cfg_all, cfg, subject, text: alerts.append(subject) or "sent")
    monkeypatch.setattr(mail, "send", lambda msg, cfg, timeout=15: sent.append(msg))

    async def log_action(**kw):
        audit.append(kw)
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    fake = tmp_path / "fake-ssh"
    fake.write_text(FAKE_SSH)
    fake.chmod(0o755)
    monkeypatch.setattr(S, "_ssh_binary", lambda: str(fake))
    shell_routes._ONE_AT_A_TIME.clear()
    # a PI's request: bo on hpc1, in pmorgan$
    rec = A.open_records(rec_path, write=True)
    req = A.ask(rec, "pmorgan$", [{"netid": "bo", "name": "Bo Kim"}], ["hpc1"], A.settings(config), by="pmorgan")
    rec.close()
    app = FastAPI()
    app.include_router(staff_runs.router, prefix="/api/admin/runs", dependencies=[Depends(require_admin)])
    app.include_router(shell_routes.router, prefix="/api/admin/shell", dependencies=[Depends(require_admin)])
    with TestClient(app) as client:
        yield type("W", (), {"c": client, "config": config, "alerts": alerts, "sent": sent, "audit": audit,
                             "dir": tmp_path, "req": req, "rec_path": rec_path})
    S._TRIES.clear()


def _h(name="ada", role="admin", sid="s-ada", **more):
    claims = {"sub": name, "role": role, "via": "local", "sid": sid, "start": int(time.time()), **more}
    return {"Authorization": f"Bearer {auth._session_token(claims)}"}


def _key(world):
    assert world.c.post("/api/admin/shell/key", json={"password": PASSWORD}, headers=_h()).status_code == 200
    world.audit.clear()


def _make(world, step="do", password=PASSWORD, headers=None, **more):
    body = {"request": world.req["id"], "netid": "bo", "site": "hpc1", "step": step, "password": password, **more}
    return world.c.post("/api/admin/runs/request", json=body, headers=headers or _h())


def test_the_clusters_and_their_commands(world):
    got = world.c.get("/api/admin/runs", headers=_h()).json()
    assert got["on"] and not got["key"] and got["password"] and got["problems"] == []
    hpc1 = got["sites"]["hpc1"]
    assert hpc1["kinds"] == ["make", "remove"] and hpc1["at"] == "hpcadmin@hpc1" and hpc1["ready"]
    assert hpc1["previews"] == {"make": "echo 'would make' {netid}"}
    for name, role in (("oz", "operator"),):
        assert world.c.get("/api/admin/runs", headers=_h(name, role, sid=f"s-{name}")).status_code == 403


def test_a_key_first_then_the_password(world):
    r = _make(world)
    assert r.status_code == 409 and "Set up your Shell key" in r.json()["detail"]
    _key(world)
    r = _make(world, password="")
    assert r.status_code == 400 and not world.audit and not world.alerts          # nothing typed: not a wrong one
    r = _make(world, password="guess")
    assert r.status_code == 403 and "isn't your password" in r.json()["detail"]
    assert [a["action"] for a in world.audit] == ["shell_wrong_password"] and len(world.alerts) == 1
    assert not (world.dir / "there" / "made.txt").exists()


def test_a_preview_does_nothing(world):
    _key(world)
    r = _make(world, step="preview")
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["rc"] == 0 and got["output"] == "would make bo\n" and got["closed"] is None and got["check"] is None
    assert got["said"] == "preview: nothing was done" and got["command"].endswith("echo 'would make' bo")
    assert not (world.dir / "there" / "made.txt").exists()
    assert [a["action"] for a in world.audit] == ["staff_run", "staff_run_done"]
    assert PASSWORD not in json.dumps(world.audit)


def test_made_checked_closed_and_the_pi_told(world):
    from nomad import account_requests as A
    _key(world)
    r = _make(world)
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["rc"] == 0 and got["output"] == "made bo for pmorgan in pmorgan$\n"
    assert got["check"]["ok"] is True and got["said"] == "done, and the check shows it"
    assert got["closed"]["state"] == "made" and got["closed"]["email"] == "sent"
    assert (world.dir / "there" / "made.txt").read_text() == "bo\n"
    assert world.sent[-1]["To"] == "pmorgan@example.edu"
    rec = A.open_records(world.rec_path)
    state = rec.execute("SELECT state, closed_by, closed_note FROM account_request_people WHERE request = ?",
                        (world.req["id"],)).fetchone()
    assert tuple(state) == ("made", "ada", "made from the Console")
    assert [a["action"] for a in world.audit] == ["staff_run", "staff_run_done"]
    first = json.loads(world.audit[0]["details"])
    assert first["step"] == "do" and first["as"] == "hpcadmin@hpc1" and "pmorgan" in first["command"]
    hist = world.c.get(f"/api/admin/runs/history?request={world.req['id']}", headers=_h()).json()["runs"]
    assert len(hist) == 1 and hist[0]["check_ok"] == 1 and hist[0]["by"] == "ada"
    r = _make(world)
    assert r.status_code == 409 and r.json()["detail"] == "Already made."


def test_an_error_closes_nothing(world):
    world.config["console"]["labs"]["accounts"]["run"]["hpc1"]["make"] = ["sh", "-c", "echo no such faculty >&2; exit 2"]
    _key(world)
    got = _make(world).json()
    assert got["rc"] == 2 and got["output"] == "no such faculty\n" and got["closed"] is None
    assert got["said"] == "it ended with an error (exit 2): nothing closed" and got["check"] is None
    world.config["console"]["labs"]["accounts"]["run"]["hpc1"]["make"] = ["true"]
    world.config["console"]["labs"]["accounts"]["run"]["hpc1"]["check"] = ["echo", "student"]
    got = _make(world).json()
    assert got["rc"] == 0 and got["check"]["ok"] is False and got["closed"] is None
    assert "the check doesn't show it" in got["said"]


def test_administrators_only_never_viewing_as(world):
    _key(world)
    assert _make(world, headers=_h("oz", "operator", sid="s-oz")).status_code == 403
    view = auth._session_token({"sub": "vic", "role": "viewer", "via": "local", "sid": "s-v", "jti": "j1",
                                "start": int(time.time()), "act": {"sub": "ada"}})
    assert _make(world, headers={"Authorization": f"Bearer {view}"}).status_code == 403
    assert not (world.dir / "there" / "made.txt").exists()


def test_what_a_run_refuses(world):
    _key(world)
    assert _make(world, site="hpc9").status_code == 404
    assert _make(world, netid="ann").status_code == 404
    assert _make(world, netid="bo;rm").status_code == 400
    assert world.c.post("/api/admin/runs/request", json={"request": 999, "netid": "bo", "site": "hpc1",
                                                         "step": "do", "password": PASSWORD},
                        headers=_h()).status_code == 404
    world.config["console"]["shell"]["enabled"] = False
    r = _make(world)
    assert r.status_code == 409 and "Shell is off" in r.json()["detail"]
    world.config["console"]["shell"]["enabled"] = True
    del world.config["console"]["labs"]["accounts"]["run"]["hpc1"]["make"]
    del world.config["console"]["labs"]["accounts"]["run"]["hpc1"]["make_preview"]
    assert _make(world).status_code == 404


def test_taken_out_of_the_lab_as_the_to_do_says(world, monkeypatch):
    from nomad import lab_check as L
    from nomad.console.app.api.routes import lab_check as lab_check_routes
    item = {"round": "2026-11-02", "lab": "pmorgan$", "netid": "ann", "kind": "remove", "site": "hpc1",
            "answer": "left", "at": NOW.isoformat()}
    monkeypatch.setattr(L, "todo", lambda *a, **k: {"items": [item], "done": [], "round": "2026-11-02"})
    monkeypatch.setattr(lab_check_routes, "_context",
                        lambda: (L, world.config, None, None, None, world.rec_path, None))
    _key(world)
    body = {"round": "2026-11-02", "lab": "pmorgan$", "netid": "ann", "site": "hpc1", "kind": "remove",
            "step": "do", "password": PASSWORD}
    world.config["console"]["labs"]["accounts"]["run"]["hpc1"]["check"] = ["echo", "ann", "student"]
    r = world.c.post("/api/admin/runs/lab", json=body, headers=_h())
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["output"] == "took ann out of pmorgan$\n" and got["check"]["ok"] is True
    assert got["closed"]["state"] == "done" and got["closed"]["done"]["note"] == "taken out of the lab's group from the Console"
    rec = L.open_records(world.rec_path)
    assert [tuple(r) for r in rec.execute("SELECT netid, kind, site, by FROM lab_check_done")] == \
        [("ann", "remove", "hpc1", "ada")]
    # not an open item, or a kind with no command: refused
    assert world.c.post("/api/admin/runs/lab", json={**body, "netid": "bo"}, headers=_h()).status_code == 404
    item["kind"] = "add"
    assert world.c.post("/api/admin/runs/lab", json={**body, "kind": "add"}, headers=_h()).status_code == 404


def test_the_demo_runs_nothing(world, monkeypatch):
    monkeypatch.setattr("nomad.console.app.api.routes.lab_accounts._demo", lambda: True)
    world.config["console"]["shell"]["enabled"] = False                  # the demo's Shell is off
    got = world.c.get("/api/admin/runs", headers=_h()).json()
    assert got["demo"] and got["key"] and got["sites"]["hpc1"]["ready"]
    r = _make(world, password="")
    assert r.status_code == 200, r.text
    got = r.json()
    assert got["demo"] and got["closed"]["state"] == "made" and got["closed"]["email"] == "demo"
    assert "The demo runs nothing" in got["output"] and "pmorgan" in got["command"]
    assert not (world.dir / "there" / "made.txt").exists() and not world.sent
