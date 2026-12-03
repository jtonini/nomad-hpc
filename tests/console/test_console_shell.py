"""nomad 1.69.0: Admin > Shell, a terminal on a machine as its admin account.

    python -m pytest -q tests/console/test_console_shell.py

[console.shell] settings; each administrator's key, locked with their
Console password (never written unlocked); the one-key agent (only ssh's own
processes, only as many signatures as the hops); ssh's own settings (strict
host keys, nothing forwarded); wrong passwords counted, emailed without
names, three in a row and the page rests; the routes for administrators only
and never while viewing as someone; the terminal's connection from the
Console's own page, with a ticket good once; what is typed never in the audit
log; idle, time limit, sign-out, a lost admin role and a deleted account end a
shell; a password change relocks the key. ssh itself is stood in for by a
small script that runs a shell here (an end-to-end try against a real sshd
was made by hand, with the key lines the install kit writes).
"""
import asyncio
import base64
import json
import os
import socket
import stat
import struct
import time

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("cryptography")
from fastapi import Depends, FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from nomad.console.app.api.routes import auth  # noqa: E402
from nomad.console.app.api.routes import shell as routes  # noqa: E402
from nomad.console.app.services import shell as S  # noqa: E402
from nomad.console.app.services.access import require_admin  # noqa: E402

PASSWORD = "correct horse battery staple"
MACHINES = {"hub": "admin@hub", "hpc1": "hpcadmin@hpc1:2200", "hpc3": "root@hpc3 via admin@labhead1"}


# ── Settings ──

def test_off_unless_turned_on():
    cfg = S.settings({})
    assert cfg.enabled is False and cfg.machines == {} and cfg.problems == ()
    assert (cfg.idle_minutes, cfg.max_hours) == (15, 4.0)


def test_machines_as_written():
    cfg = S.settings({"console": {"shell": {"enabled": True, "machines": MACHINES}}})
    assert list(cfg.machines) == ["hub", "hpc1", "hpc3"] and cfg.problems == ()
    hub, hpc1, hpc3 = cfg.machines.values()
    assert hub.hop == S.Hop("admin", "hub", 22) and hub.via is None and hub.hops == 1
    assert hpc1.hop == S.Hop("hpcadmin", "hpc1", 2200) and hpc1.hop.text() == "hpcadmin@hpc1:2200"
    assert hpc3.hop == S.Hop("root", "hpc3") and hpc3.via == S.Hop("admin", "labhead1") and hpc3.hops == 2
    assert hpc3.public() == {"name": "hpc3", "account": "root", "host": "hpc3", "at": "root@hpc3",
                             "via": "admin@labhead1"}


@pytest.mark.parametrize("value", [
    "hub", "admin@", "@hub", "admin@-oProxyCommand=x", "admin@hub extra", "root@hpc3 through admin@labhead1",
    "admin@hub:0", "admin@hub:70000", "admin@hub\nHost *", "ad min@hub", "admin@hub..edu", "admin@hub.",
    "root@hpc3 via -J@x", 7, ["admin@hub"],
])
def test_machines_that_are_refused(value):
    cfg = S.settings({"console": {"shell": {"enabled": True, "machines": {"m": value}}}})
    assert cfg.machines == {} and len(cfg.problems) == 1 and "m should be" in cfg.problems[0]


def test_other_settings_and_who_is_told():
    cfg = S.settings({"console": {"shell": {"enabled": "yes", "machines": {"-x": "a@b"}, "idle_minutes": 0,
                                            "max_hours": 99, "alert_to": "not an address"}}})
    assert cfg.enabled is False and cfg.machines == {} and len(cfg.problems) == 5
    assert (cfg.idle_minutes, cfg.max_hours, cfg.alert_to) == (15, 4.0, ())
    base = {"support": {"email": "help@example.edu"}, "notices": {"link": "https://console.example.edu/"}}
    assert S.settings(base).alert_to == ("help@example.edu",)
    assert S.settings(base).link == "https://console.example.edu"
    both = {**base, "alerts": {"link": "https://hub.example.edu", "email": {"recipients": ["hpc@example.edu"]}}}
    assert S.settings(both).alert_to == ("hpc@example.edu",) and S.settings(both).link == "https://hub.example.edu"
    mine = {**both, "console": {"shell": {"alert_to": ["a@example.edu", "b@example.edu"], "idle_minutes": 30,
                                          "max_hours": 1}}}
    assert S.settings(mine).alert_to == ("a@example.edu", "b@example.edu")
    assert (S.settings(mine).idle_minutes, S.settings(mine).max_hours) == (30, 1.0)


# ── The key ──

@pytest.fixture
def keys(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "KEY_DIR", tmp_path / "home" / ".nomad" / "shell_keys")
    monkeypatch.setattr(S, "KNOWN_HOSTS", tmp_path / "home" / ".nomad" / "shell_known_hosts")
    S._TRIES.clear()
    S._PROBED.clear()
    return tmp_path


def test_the_key_is_never_written_unlocked(keys):
    info = S.make_key("ada", PASSWORD)
    path, pub = S.key_paths("ada")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert info["public"].startswith("ssh-ed25519 AAAA") and info["public"].endswith(" nomad-console-shell ada")
    assert info["fingerprint"].startswith("SHA256:") and "box" not in info and "BEGIN" not in json.dumps(info)
    assert pub.read_text().strip() == info["public"]
    key = S.unlock("ada", PASSWORD)
    from cryptography.hazmat.primitives import serialization as ser
    seed = key.private_bytes(ser.Encoding.Raw, ser.PrivateFormat.Raw, ser.NoEncryption())
    raw = path.read_bytes()
    assert seed not in raw and base64.b64encode(seed) not in raw and b"PRIVATE" not in raw
    doc = json.loads(raw)
    assert doc["kdf"]["name"] == "scrypt" and doc["kdf"]["n"] >= 2 ** 15 and doc["cipher"] == "aes-256-gcm"
    with pytest.raises(S.WrongKeyPassword):
        S.unlock("ada", PASSWORD + " ")
    # the files are the files of this name only
    with pytest.raises(ValueError):
        S.key_paths("../ada")


def test_a_key_moved_between_names_or_altered_does_not_open(keys):
    S.make_key("ada", PASSWORD)
    path, _pub = S.key_paths("ada")
    other, _ = S.key_paths("bob")
    other.write_text(path.read_text())
    with pytest.raises(S.WrongKeyPassword):            # bound to its owner's name
        S.unlock("bob", PASSWORD)
    doc = json.loads(path.read_text())
    S.make_key("cy", PASSWORD)
    doc["public"] = json.loads(S.key_paths("cy")[0].read_text())["public"]
    path.write_text(json.dumps(doc))
    with pytest.raises(S.WrongKeyPassword):            # and to its public half
        S.unlock("ada", PASSWORD)
    doc["kdf"]["n"] = 2 ** 30
    path.write_text(json.dumps(doc))
    with pytest.raises(S.ShellKeyError):               # no unbounded work from a doctored file
        S.unlock("ada", PASSWORD)
    with pytest.raises(S.NoKey):
        S.unlock("dee", PASSWORD)
    assert S.key_info("dee") is None


def test_relock_and_remove(keys):
    first = S.make_key("ada", PASSWORD)
    again = S.relock("ada", PASSWORD, "a new long password")
    assert again["fingerprint"] == first["fingerprint"] and again["created"] == first["created"]
    S.unlock("ada", "a new long password")
    with pytest.raises(S.WrongKeyPassword):
        S.unlock("ada", PASSWORD)
    with pytest.raises(S.WrongKeyPassword):
        S.relock("ada", PASSWORD, "x")
    assert S.remove_key("ada") is True and S.key_info("ada") is None and S.remove_key("ada") is False


# ── The one-key agent ──

def _agent_call(path, body: bytes) -> bytes:
    with socket.socket(socket.AF_UNIX) as c:
        c.settimeout(5)
        c.connect(str(path))
        try:
            c.sendall(struct.pack(">I", len(body)) + body)
            head = c.recv(4)
        except ConnectionError:                 # refused: closed without an answer
            return b""
        if len(head) < 4:
            return b""
        n = struct.unpack(">I", head)[0]
        data = b""
        while len(data) < n:
            data += c.recv(n - len(data))
        return data


def test_the_agent_answers_only_ssh_and_only_so_often(keys, tmp_path):
    S.make_key("ada", PASSWORD)
    key = S.unlock("ada", PASSWORD)

    async def go():
        folder = tmp_path / "private"
        folder.mkdir(mode=0o700)
        agent = S.OneKeyAgent(key, folder, signs=1, seconds=10)
        await agent.start()
        assert stat.S_IMODE(agent.path.stat().st_mode) == 0o600
        agent.for_ssh(os.getpid() + 999999)               # some other process: this one is refused
        refused = await asyncio.to_thread(_agent_call, agent.path, bytes([11]))
        agent.for_ssh(os.getpid())                        # as if this process were the ssh it started
        ids = await asyncio.to_thread(_agent_call, agent.path, bytes([11]))
        blob, _rest = S._take(ids[5:])
        data = b"session data to sign"
        sig = await asyncio.to_thread(_agent_call, agent.path,
                                      bytes([13]) + S._s(blob) + S._s(data) + struct.pack(">I", 0))
        still_open = agent.open
        return refused, ids, blob, data, sig, still_open, agent

    refused, ids, blob, data, sig, still_open, agent = asyncio.run(go())
    assert refused == b""
    assert ids[0] == 12 and struct.unpack(">I", ids[1:5])[0] == 1 and blob == agent.blob
    assert sig[0] == 14
    inner, _ = S._take(sig[1:])
    kind, rest = S._take(inner)
    raw, _ = S._take(rest)
    assert kind == b"ssh-ed25519"
    S.unlock("ada", PASSWORD).public_key().verify(raw, data)      # a good signature, by this key
    assert still_open is False and not agent.path.exists()        # one signature, then gone
    assert agent.signed == 1 and agent._key is None


# ── ssh's settings ──

def test_ssh_reads_only_its_own_strict_settings(keys, tmp_path):
    cfg = S.settings({"console": {"shell": {"machines": MACHINES}}})
    text = S.ssh_config(cfg.machines["hpc3"], tmp_path / "k.pub", "/tmp/x/agent", tmp_path / "known")
    assert "Host nomad-shell-target\n  HostName hpc3\n  Port 22\n  User root\n  ProxyJump nomad-shell-jump" in text
    assert "Host nomad-shell-jump\n  HostName labhead1\n  Port 22\n  User admin" in text
    for line in ("StrictHostKeyChecking yes", f"UserKnownHostsFile {tmp_path / 'known'}",
                 "GlobalKnownHostsFile /dev/null", "ForwardAgent no", "ForwardX11 no", "ClearAllForwardings yes",
                 "PasswordAuthentication no", "KbdInteractiveAuthentication no", "BatchMode yes",
                 "IdentitiesOnly yes", "IdentityAgent /tmp/x/agent", "EscapeChar none", "ControlPath none",
                 "PermitLocalCommand no", "UpdateHostKeys no"):
        assert f"\n  {line}\n" in text
    probe = S.ssh_config(cfg.machines["hpc3"], tmp_path / "k.pub", None, tmp_path / "known", probe=True)
    assert "HostName labhead1" in probe and "hpc3" not in probe and "IdentityAgent none" in probe
    with pytest.raises(S.ShellKeyError):
        S.ssh_config(cfg.machines["hub"], tmp_path / "a b.pub", None, tmp_path / "known")


@pytest.mark.parametrize("said, state", [
    ("debug1: Server accepts key: ED25519 SHA256:x explicit\nPermission denied (publickey).", "ready"),
    ("debug1: Authentications that can continue: publickey\nuser@h: Permission denied (publickey).", "not_set_up"),
    ("No ED25519 host key is known for h and you have requested strict checking.\nHost key verification failed.",
     "host_key_unknown"),
    ("@ WARNING: REMOTE HOST IDENTIFICATION HAS CHANGED! @\nHost key verification failed.", "host_key_changed"),
    ("ssh: connect to host h port 22: Connection timed out", "unreachable"),
])
def test_what_a_machine_says_of_the_key(said, state):
    assert S._probe_state(said) == state


# ── Wrong passwords ──

def test_three_wrong_passwords_and_the_page_rests(keys):
    assert S.note_wrong("ada", now=1000) == (1, False)
    assert S.note_wrong("ada", now=1001) == (2, False)
    assert S.rest_left("ada", now=1002) == 0
    assert S.note_wrong("ada", now=1003) == (3, True)
    assert S.rest_left("ada", now=1004) == 15 * 60 - 1
    assert S.rest_left("ada", now=1003 + 15 * 60) == 0         # rested: a new count begins
    assert S.note_wrong("ada", now=2000) == (1, False)
    S.note_right("ada")
    assert S.note_wrong("ada", now=2001) == (1, False)


def test_the_email_names_nobody():
    subject, text = S.alert_letter("open a shell on hpc1", "hpc1", 3, True, "https://console.example.edu")
    assert subject == "Console shell: a wrong password (hpc1)"
    assert "password to open a shell on hpc1, at " in text and "third wrong password in a row" in text
    assert "rests for 15 minutes" in text and "https://console.example.edu/activity" in text
    assert "ada" not in subject + text
    subject, text = S.alert_letter("set up a shell key", "shell key", 1, False, "")
    assert subject == "Console shell: a wrong password (shell key)"
    assert "rests" not in text and "Activity, in the Console" in text


# ── The routes ──

FAKE_SSH = """#!/bin/sh
# stands in for ssh: a shell here, in the terminal the Console made
exec /bin/sh -i
"""


@pytest.fixture
def world(keys, tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "USERS_FILE", tmp_path / "users.json")
    monkeypatch.setattr(auth, "SECRET_FILE", tmp_path / "secret.key")
    monkeypatch.setattr(auth, "SECRET_KEY", None)
    monkeypatch.setattr(auth, "_view_as_ended_file", lambda: tmp_path / "ended.json")
    auth._ENDED_HERE.clear()
    auth._SESSIONS_READ.update(at=0.0, mtime=None, ended={})
    users = {}
    for name, role in (("ada", "admin"), ("vic", "viewer"), ("oz", "operator")):
        hashed, salt = auth._hash_password(PASSWORD)
        users[name] = {"role": role, "password_hash": hashed, "salt": salt}
    auth._save_users(users)
    config = {"console": {"shell": {"enabled": True, "machines": MACHINES}},
              "support": {"email": "hpc@example.edu"}, "notices": {"link": "https://console.example.edu"}}
    monkeypatch.setattr(routes, "_config", lambda: config)
    mails, audit = [], []
    monkeypatch.setattr(S, "send_alert", lambda cfg_all, cfg, subject, text: mails.append((subject, text)) or "sent")

    async def log_action(**kw):
        audit.append(kw)
    monkeypatch.setattr("nomad.console.app.models.activity.log_action", log_action)
    fake = tmp_path / "fake-ssh"
    fake.write_text(FAKE_SSH)
    fake.chmod(0o755)
    monkeypatch.setattr(S, "_ssh_binary", lambda: str(fake))
    routes._ONE_AT_A_TIME.clear()
    fresh = S.Shells()
    fresh.on_end, fresh.check = routes._ended, routes._must_end
    monkeypatch.setattr(S, "SHELLS", fresh)
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/admin/shell", dependencies=[Depends(require_admin)])
    app.include_router(routes.ws_router, prefix="/api/admin/shell")
    app.include_router(auth.router, prefix="/api/auth")
    with TestClient(app) as client:
        yield type("W", (), {"c": client, "config": config, "mails": mails, "audit": audit, "dir": tmp_path,
                             "shells": fresh})
        client.portal.call(fresh.end_all)              # nothing left running, no private folder left
    S._TRIES.clear()


def _token(name="ada", role="admin", sid="s-ada", **more):
    claims = {"sub": name, "role": role, "via": "local", "sid": sid, "start": int(time.time()), **more}
    return auth._session_token(claims)


def _h(token=None):
    return {"Authorization": f"Bearer {token or _token()}"}


def _actions(world):
    return [a["action"] for a in world.audit]


def test_administrators_only(world):
    for name, role in (("vic", "viewer"), ("oz", "operator")):
        h = _h(_token(name, role, sid=f"s-{name}"))
        assert world.c.get("/api/admin/shell", headers=h).status_code == 403
        assert world.c.post("/api/admin/shell/key", json={"password": PASSWORD}, headers=h).status_code == 403
        r = world.c.post("/api/admin/shell/open", json={"password": PASSWORD, "machine": "hub"}, headers=h)
        assert r.status_code == 403
    assert world.c.get("/api/admin/shell").status_code == 401
    got = world.c.get("/api/admin/shell", headers=_h()).json()
    assert got["enabled"] is True and got["key"] is None and got["can_have_key"] is True
    assert [m["name"] for m in got["machines"]] == ["hub", "hpc1", "hpc3"] and got["session"] is None
    assert got["key_comment"] == "nomad-console-shell ada"


def test_never_while_viewing_as_someone(world):
    view = auth._session_token({"sub": "vic", "role": "viewer", "via": "local", "sid": "s-v", "jti": "j1",
                                "start": int(time.time()), "act": {"sub": "ada"}})
    assert world.c.get("/api/admin/shell", headers=_h(view)).status_code == 403
    r = world.c.post("/api/admin/shell/open", json={"password": PASSWORD, "machine": "hub"}, headers=_h(view))
    assert r.status_code == 403


def test_setting_up_the_key(world):
    r = world.c.post("/api/admin/shell/key", json={"password": "wrong"}, headers=_h())
    assert r.status_code == 403 and S.key_info("ada") is None
    assert len(world.mails) == 1 and "ada" not in world.mails[0][0] + world.mails[0][1]
    r = world.c.post("/api/admin/shell/key", json={"password": PASSWORD}, headers=_h())
    assert r.status_code == 200 and r.json()["key"]["fingerprint"] == S.key_info("ada")["fingerprint"]
    r = world.c.post("/api/admin/shell/key", json={"password": PASSWORD}, headers=_h())
    assert r.status_code == 409 and "installed again" in r.json()["detail"]
    first = S.key_info("ada")["fingerprint"]
    r = world.c.post("/api/admin/shell/key", json={"password": PASSWORD, "replace": True}, headers=_h())
    assert r.status_code == 200 and r.json()["key"]["fingerprint"] != first
    assert _actions(world) == ["shell_wrong_password", "shell_key_made", "shell_key_made"]
    assert world.audit[0]["target"] == "key" and "(shell key)" in world.mails[0][0]
    assert PASSWORD not in json.dumps(world.audit)


def test_opening_takes_the_password_and_wrong_ones_are_told(world):
    def open_(password=PASSWORD, machine="hub"):
        return world.c.post("/api/admin/shell/open", json={"password": password, "machine": machine},
                            headers=_h())
    assert open_(machine="nowhere").status_code == 404
    assert open_().status_code == 409                                     # no key yet
    world.c.post("/api/admin/shell/key", json={"password": PASSWORD}, headers=_h())
    world.audit.clear()
    r = open_("guess 1")
    assert r.status_code == 403 and "Staff are told" in r.json()["detail"]
    assert open_("guess 2").status_code == 403
    r = open_("guess 3")
    assert r.status_code == 429 and "rests for 15 minutes" in r.json()["detail"]
    r = open_()                                                           # even the right one, now
    assert r.status_code == 429 and "rests for 15 more minutes" in r.json()["detail"]
    assert _actions(world) == ["shell_wrong_password"] * 3
    assert [json.loads(a["details"])["in_a_row"] for a in world.audit] == [1, 2, 3]
    assert all(a["target"] == "hub" and a["user"] == "ada" for a in world.audit)
    assert len(world.mails) == 3 and all(s == "Console shell: a wrong password (hub)" for s, _t in world.mails)
    assert "rests for 15 minutes" in world.mails[-1][1] and "ada" not in json.dumps(world.mails)
    assert world.c.get("/api/admin/shell", headers=_h()).json()["rest_seconds"] > 14 * 60
    assert not any("guess" in json.dumps(a) for a in world.audit)        # passwords never written


def test_a_burst_of_guesses_is_counted_one_by_one(world):
    world.c.post("/api/admin/shell/key", json={"password": PASSWORD}, headers=_h())
    world.audit.clear()
    from concurrent.futures import ThreadPoolExecutor

    def guess(i):
        return world.c.post("/api/admin/shell/open", json={"password": f"guess {i}", "machine": "hub"},
                            headers=_h()).status_code
    with ThreadPoolExecutor(8) as pool:
        codes = sorted(pool.map(guess, range(8)))
    assert codes == [403, 403] + [429] * 6
    assert _actions(world) == ["shell_wrong_password"] * 3 and len(world.mails) == 3


def test_a_password_changed_elsewhere(world, monkeypatch):
    world.c.post("/api/admin/shell/key", json={"password": PASSWORD}, headers=_h())
    users = auth._load_users()                       # changed where the Console couldn't relock the key
    users["ada"]["password_hash"], users["ada"]["salt"] = auth._hash_password("the new long password")
    auth._save_users(users)
    r = world.c.post("/api/admin/shell/open", json={"password": "the new long password", "machine": "hub"},
                     headers=_h())
    assert r.status_code == 409 and r.json()["detail"]["code"] == "key_locked_with_previous"
    r = world.c.post("/api/admin/shell/key/relock", json={"password": "the new long password",
                                                          "previous": "not it"}, headers=_h())
    assert r.status_code == 403 and _actions(world)[-1] == "shell_wrong_password"
    r = world.c.post("/api/admin/shell/key/relock", json={"password": "the new long password",
                                                          "previous": PASSWORD}, headers=_h())
    assert r.status_code == 200
    S.unlock("ada", "the new long password")


def test_changing_the_password_here_relocks_the_key(world):
    world.c.post("/api/admin/shell/key", json={"password": PASSWORD}, headers=_h())
    r = world.c.post("/api/auth/change-password", json={"old_password": PASSWORD,
                                                       "new_password": "the new long password"}, headers=_h())
    assert r.status_code == 200, r.text
    S.unlock("ada", "the new long password")
    with pytest.raises(S.WrongKeyPassword):
        S.unlock("ada", PASSWORD)


def test_a_deleted_account_takes_its_key(world):
    hashed, salt = auth._hash_password(PASSWORD)
    users = auth._load_users()
    users["bea"] = {"role": "admin", "password_hash": hashed, "salt": salt}
    auth._save_users(users)
    S.make_key("bea", PASSWORD)
    assert world.c.delete("/api/auth/users/bea", headers=_h()).status_code == 200
    assert S.key_info("bea") is None and "shell_key_removed" in _actions(world)


def _open(world, machine="hub", cols=90, rows=30):
    world.c.post("/api/admin/shell/key", json={"password": PASSWORD}, headers=_h())
    r = world.c.post("/api/admin/shell/open", json={"password": PASSWORD, "machine": machine,
                                                    "cols": cols, "rows": rows}, headers=_h())
    assert r.status_code == 200, r.text
    return r.json()


def _read_until(ws, want: bytes, limit=60):
    seen = b""
    for _ in range(limit):
        msg = ws.receive()
        if msg.get("bytes"):
            seen += msg["bytes"]
            if want in seen:
                return seen
        elif msg.get("text"):
            seen += b"\n[control] " + msg["text"].encode()
            if want in seen:
                return seen
            if b'"end"' in msg["text"].encode():
                break
    raise AssertionError(f"not seen: {want!r} in {seen[-500:]!r}")


ORIGIN = {"origin": "http://testserver"}


def test_the_terminal(world):
    got = _open(world)
    assert set(got) == {"ticket", "session"} and got["session"]["machine"] == "hub"
    r = world.c.post("/api/admin/shell/open", json={"password": PASSWORD, "machine": "hub"}, headers=_h())
    assert r.status_code == 409 and "open already" in r.json()["detail"]          # one each
    with world.c.websocket_connect("/api/admin/shell/ws", headers=ORIGIN) as ws:
        ws.send_text(json.dumps({"token": _token(), "ticket": got["ticket"]}))
        assert json.loads(ws.receive_text())["ready"] is True
        ws.send_bytes(b"stty size; echo SECRET-TYPED-$((40+2))\n")
        seen = _read_until(ws, b"SECRET-TYPED-42")
        assert b"30 90" in seen                                                    # the page's size
        ws.send_text(json.dumps({"resize": [120, 40]}))
        ws.send_bytes(b"stty size\n")
        _read_until(ws, b"40 120")
        ws.send_bytes(b"exit\n")
        end = _read_until(ws, b'"end"')
        assert b'"exited"' in end
    assert world.c.get("/api/admin/shell", headers=_h()).json()["session"] is None
    assert _actions(world)[-2:] == ["shell_open", "shell_end"]
    assert json.loads(world.audit[-1]["details"])["how"] == "exited"
    assert "SECRET" not in json.dumps(world.audit)                                # what is typed: never


def test_the_terminal_refuses_others(world):
    got = _open(world)
    from starlette.websockets import WebSocketDisconnect
    with pytest.raises(WebSocketDisconnect):                                      # another site's page
        with world.c.websocket_connect("/api/admin/shell/ws", headers={"origin": "https://evil.example"}):
            pass
    with pytest.raises(WebSocketDisconnect):                                      # no page at all
        with world.c.websocket_connect("/api/admin/shell/ws"):
            pass
    for hello in ({"token": _token(), "ticket": "made-up"},
                  {"token": _token("vic", "viewer", sid="s-vic"), "ticket": got["ticket"]},
                  {"token": "not a token", "ticket": got["ticket"]}):
        with world.c.websocket_connect("/api/admin/shell/ws", headers=ORIGIN) as ws:
            ws.send_text(json.dumps(hello))
            assert json.loads(ws.receive_text())["end"] == "refused"
    with world.c.websocket_connect("/api/admin/shell/ws", headers=ORIGIN) as ws:  # still good for its owner
        ws.send_text(json.dumps({"token": _token(), "ticket": got["ticket"]}))
        assert json.loads(ws.receive_text())["ready"] is True
    with world.c.websocket_connect("/api/admin/shell/ws", headers=ORIGIN) as ws:  # but once only
        ws.send_text(json.dumps({"token": _token(), "ticket": got["ticket"]}))
        assert json.loads(ws.receive_text())["end"] == "refused"


def test_what_ends_a_shell(world, monkeypatch):
    _open(world)
    s = world.shells.current("ada")
    shells = world.shells
    assert shells.why_end(s) is None
    s.ticket_until = time.monotonic() - 1
    assert shells.why_end(s) == "never_connected"
    s.attached = True
    s.last_input = time.time() - 16 * 60
    assert shells.why_end(s) == "idle"
    s.last_input = time.time()
    s.ends_at = time.time() - 1
    assert shells.why_end(s) == "time"
    s.ends_at = time.time() + 3600
    auth._ENDED_HERE["s-ada"] = int(time.time()) + 3600                         # signed out
    assert shells.why_end(s) == "signed_out"
    auth._ENDED_HERE.clear()
    users = auth._load_users()
    users["ada"]["role"] = "operator"                                            # no longer an administrator
    auth._save_users(users)
    assert shells.why_end(s) == "not_admin"
    r = world.c.post("/api/admin/shell/end", headers=_h(_token("oz", "operator", sid="s-oz")))
    assert r.status_code == 403
    users["ada"]["role"] = "admin"
    auth._save_users(users)
    assert world.c.post("/api/admin/shell/end", headers=_h()).json() == {"ended": True}
    assert world.shells.current("ada") is None and s.folder is None and s.master is None
    assert json.loads(world.audit[-1]["details"])["how"] == "ended"


def test_the_shell_is_off_unless_turned_on(world):
    world.config["console"]["shell"]["enabled"] = False
    got = world.c.get("/api/admin/shell", headers=_h()).json()
    assert got["enabled"] is False
    assert world.c.get("/api/admin/shell/status", headers=_h()).status_code == 404
    r = world.c.post("/api/admin/shell/open", json={"password": PASSWORD, "machine": "hub"}, headers=_h())
    assert r.status_code == 404


def test_no_shell_when_the_password_cant_be_asked(world, monkeypatch):
    monkeypatch.setattr(auth, "confirm_how", lambda request, record: "signin")
    assert world.c.get("/api/admin/shell", headers=_h()).json()["can_have_key"] is False
    r = world.c.post("/api/admin/shell/key", json={"password": PASSWORD}, headers=_h())
    assert r.status_code == 409 and "campus sign-in" in r.json()["detail"]
