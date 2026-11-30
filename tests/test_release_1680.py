"""1.68.0: the Console in the nomad-hpc package (pip install "nomad-hpc[console]"),
run with `nomad console serve`, kept running with `nomad console service`;
NOMAD_CONFIG names the nomad.toml everything reads."""
import json
import os
from pathlib import Path

import pytest
from click.testing import CliRunner

from nomad.config import config_paths, find_config, load_config
from nomad.console import serve as S


def test_nomad_config_names_the_file(tmp_path, monkeypatch):
    f = tmp_path / "site.toml"
    f.write_text('[general]\ncluster_name = "labws"\n')
    monkeypatch.setenv("NOMAD_CONFIG", str(f))
    assert config_paths()[0] == f and find_config() == f
    assert load_config()["general"]["cluster_name"] == "labws"
    monkeypatch.delenv("NOMAD_CONFIG")
    assert f not in config_paths()


def test_what_the_console_reads(tmp_path):
    own = {"database": {"path": str(tmp_path / "lab.db")}}
    combined, active, why = S.databases(own)
    assert combined == active == tmp_path / "lab.db" and "own" in why
    hub = {"database": {"path": str(tmp_path / "lab.db")},
           "hub": {"output_db": str(tmp_path / "all.db"), "sites": [{"name": "hpc1"}]}}
    combined, active, why = S.databases(hub)
    assert combined == tmp_path / "all.db" and active == tmp_path / "lab.db" and "hub" in why


def test_the_environment_keeps_what_is_set(tmp_path):
    cfg = {"database": {"path": str(tmp_path / "lab.db")}}
    env, said = S.environment(str(tmp_path / "nomad.toml"), cfg, "127.0.0.1", 8123,
                              env={"NOMAD_CONSOLE_COMBINED_DB": "/srv/x.db"})
    assert env["NOMAD_CONSOLE_COMBINED_DB"] == "/srv/x.db"              # an environment file's, kept
    assert env["NOMAD_CONSOLE_ACTIVE_DB"] == str(tmp_path / "lab.db")
    assert env["NOMAD_CONFIG"] == str((tmp_path / "nomad.toml").resolve())
    assert env["NOMAD_CONSOLE_PORT"] == "8123" and any("data:" in s for s in said)


def test_the_unit_and_the_crontab_line(tmp_path):
    unit = S.user_unit(str(tmp_path / "nomad.toml"), "127.0.0.1", 8000)
    assert "console serve --host 127.0.0.1 --port 8000" in unit and "-c " in unit
    assert "Restart=on-failure" in unit and "WantedBy=default.target" in unit
    line = S.cron_line(None, "127.0.0.1", 8001)
    assert line.startswith("@reboot ") and " -c " not in line and "--port 8001" in line and "console.log" in line


def test_the_commands(monkeypatch, tmp_path):
    from nomad.cli import cli
    monkeypatch.setenv("HOME", str(tmp_path))
    r = CliRunner().invoke(cli, ["console", "service", "--port", "8002"])
    assert r.exit_code == 0, r.output
    assert "nomad-console.service" in r.output and "--port 8002" in r.output
    assert "default.toml" not in r.output                              # the packaged defaults are no site's file
    monkeypatch.setattr(S, "missing_packages", lambda: ["fastapi"])
    r = CliRunner().invoke(cli, ["console", "serve"])
    assert r.exit_code != 0 and 'pip install "nomad-hpc[console]"' in r.output


def test_the_app_and_its_pages_are_in_the_package():
    root = Path(S.__file__).resolve().parent
    assert (root / "app" / "main.py").is_file()
    pytest.importorskip("fastapi")
    from nomad.console.app import main
    assert main._DIST == Path(os.environ.get("NOMAD_CONSOLE_WEB") or root / "web")


def test_staff_has_no_one_sites_name(tmp_path, monkeypatch):
    """Research computing's side of a help request is "staff" (its name before
    1.68.0 was one site's): older records and older Consoles still work."""
    from nomad import account_requests as A
    from nomad import help_requests as H
    from nomad import lab_check as L
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    rec = H.open_records(tmp_path / "lab_check.db", write=True)
    try:
        req = H.ask(rec, "amy", "Out of memory", "It stopped.", about="job", s=H.settings({}))
        n = req["number"]
        H.say(rec, n, "rcadmin", "staff", "Ask for more memory.")
        H.say(rec, n, "rcadmin", "arc", "As an older Console says it.")           # still taken
        with rec:                                                                # as an older nomad kept it
            rec.execute("INSERT INTO help_messages (number, at, by, side, text) VALUES (?, ?, ?, 'arc', ?)",
                        (n, "2099-01-01T00:00:00", "rcadmin", "kept before 1.68.0"))
        sides = [m["side"] for m in H.request_of(rec, n)["messages"]]
        assert sides == ["person", "staff", "staff", "staff"]
        assert H.requests(rec)[0]["last_side"] == "staff"
        assert "staff" in H.SIDES and "arc" not in H.SIDES
    finally:
        rec.close()
    assert H.tell_arc is H.tell_staff and H.letter_to_arc is H.letter_to_staff
    assert A.tell_arc is A.tell_staff and A.letter_to_arc is A.letter_to_staff


_STUBS = {
    # made-up people: two in the lab's account, one guest; "pat" runs the check
    "squeue": 'case "$*" in *"-A smithlab"*) printf "kim\\nkim\\nlee\\n";; *) printf "pat\\nkim\\nkim\\nlee\\nzed\\n";; esac',
    "sacct": 'case "$*" in *"-A smithlab"*) printf "kim\\nlee\\nlee\\n";; *) printf "pat\\nkim\\nzed\\n";; esac',
    "scontrol": 'printf "PrivateData             = usage\\n"',
    "sacctmgr": 'case "$*" in *withcoord*) printf "pat,ann\\n";; *) printf "smithlab\\nother\\n";; esac',
    "sinfo": 'printf "idle\\nmix\\nmix\\n"',
    "crontab": 'echo "no crontab for $(id -un)"; exit 1',
    "scrontab": 'echo "scrontab: error: scrontab is disabled on this cluster"; exit 1',
    "id": 'echo pat',
}


def _stub_cluster(tmp_path, monkeypatch):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    for name, body in _STUBS.items():
        f = bin_ / name
        f.write_text("#!/bin/bash\n" + body + "\n")
        f.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")


def test_the_condo_check_says_counts_never_names(tmp_path, monkeypatch):
    from nomad.condo import access_check as C
    _stub_cluster(tmp_path, monkeypatch)
    r = C.run_check(None, "smithlab", "smith", here=True)
    g = r.got
    assert (g["jobs_mine"], g["jobs_others"], g["people_others"]) == ("1", "4", "3")
    assert (g["acc_jobs"], g["acc_people"], g["acc_past_jobs"], g["acc_past_people"]) == ("3", "2", "3", "2")
    assert g["in_acc"] == "1" and g["coordinator"] == "1" and g["private"] == "usage"
    assert g["part_nodes"] == "3" and g["cron"] == "yes" and g["scrontab"] == "no"
    words = "\n".join(C.report(r) + C.advice(r))
    for name in ("kim", "lee", "zed", "ann"):
        assert name not in words                        # counts only
    assert "you coordinate it" in words and "everyone's jobs" in words
    assert "every 5 minutes from cron" in words
    assert "now 3 jobs of 2 people" in words and "idle 1, mix 2" in words


def test_the_condo_check_from_the_lab(monkeypatch):
    from nomad.condo import access_check as C
    calls = []

    class Done:
        def __init__(self, code, out=""):
            self.returncode, self.stdout, self.stderr = code, out, ""

    def run(cmd, **kw):
        calls.append(cmd)
        if cmd[-1] == "true":
            return Done(255)                            # a second factor is asked
        return Done(0, "host=login1\nslurm=yes\ncron=no\nscrontab=yes\ndone=yes\n")
    # no one to ask: the way to run it there instead
    r = C.run_check("pat@login1.example.edu", "smithlab", run=run)
    assert r.key_login is False and not r.got
    assert any("--here --account smithlab" in line for line in C.advice(r))
    # asked, and signed in once by typing
    r = C.run_check("pat@login1.example.edu", "smithlab", ask=lambda q: True, run=run)
    assert "BatchMode=yes" not in calls[-1] and "NOMAD_ACC=smithlab bash -s" in calls[-1]
    words = " ".join(C.advice(r))
    assert "scrontab" in words and "can't copy them" in words and "stands alone" in words
    with pytest.raises(C.CheckError):
        C.run_check("pat@login1; rm -rf ~", None, run=run)
    with pytest.raises(C.CheckError):
        C.run_check("login1", "lab$(x)", run=run)


class _Lab:
    """A lab machine's answers, made up."""
    def whoami(self): return "pat"
    def hostname(self): return "labws1"
    def groups_of(self, user): return []
    def ssh_ok(self, user, host): return host == "labws2"
    def mounts(self): return ["/data"]
    def has_gpu(self): return False


def _scripted(answers):
    def prompt(text, default=None, type=None, show_default=True):
        for key, value in list(answers.items()):
            if key in text:
                got = answers.pop(key) if not isinstance(value, list) else value.pop(0)
                return type(got) if type else got
        return default
    return prompt


def test_my_own_lab_from_start_to_end(tmp_path, monkeypatch):
    from nomad import pi_lab as P
    from nomad.config.access import access_from
    from nomad.config.edit import loads
    from nomad.console import serve as S
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(S, "missing_packages", lambda: [])
    crontab = {"text": ""}

    class Done:
        def __init__(self, code, out=""):
            self.returncode, self.stdout, self.stderr = code, out, ""

    def run(cmd, input=None, **kw):
        if cmd == ["crontab", "-l"]:
            return Done(0, crontab["text"]) if crontab["text"] else Done(1)
        crontab["text"] = input
        return Done(0)
    prompt = _scripted({"lab's name": "Smith  Lab", "Your username": "pat", "Usernames": "kim, lee pat",
                        "Machines": "labws2 labws1.example.edu", "signs in to them": "pat",
                        "storage server": "nas1", "Its folders": "/data /scratch",
                        "login node": "pat@login1.example.edu", "Slurm account": "smithlab",
                        "partition": "smith", "email": "pat@example.edu", "mail server": "",
                        "Its port": "8010"})
    said = []
    confirm = lambda text, default=None: "condo" in text         # noqa: E731  (no Console started here)
    cfg = tmp_path / ".config" / "nomad" / "nomad.toml"
    assert P.wizard(cfg, tmp_path / "data", False, prompt, confirm, said.append, look=_Lab(), run=run)
    data = loads(cfg.read_text())
    acc = access_from(data, log=False)
    assert acc.lab_groups("pat", lambda g: True) == ["smith-lab"] and "pat" in acc.admins
    ws = {w["hostname"]: w["department"] for w in data["collectors"]["workstation"]["workstations"]}
    assert ws == {"labws1": "smith-lab", "labws2": "smith-lab"}        # this machine, and the other
    assert [d["hostname"] for d in data["collectors"]["storage"]["storage_devices"]] == ["nas1"]
    assert data["collectors"]["groups"]["lists"] == {"smith-lab": ["pat", "kim", "lee"]}
    assert data["collectors"]["disk"]["filesystems"] == ["/", "/home", "/data", "/scratch"]
    assert data["console"]["labs"]["resources"]["smith-lab"]["name"] == "Smith Lab"
    assert data["console"]["branding"]["staff"] == "the lab's administrators"
    assert data["support"]["team"] == "Smith Lab" and "mail" not in data      # no mail server: the Console
    assert data["collectors"]["slurm"]["enabled"] is False
    assert crontab["text"].count("collect --once") == 1
    invited = json.loads((tmp_path / ".nomad" / "invites.json").read_text())
    assert {k: v["role"] for k, v in invited.items()} == {"pat": "admin", "kim": "viewer", "lee": "viewer"}
    out = "\n".join(said)
    assert "ssh -N -L 8010:localhost:8010 pat@labws1" in out
    assert "nomad lab condo-check pat@login1.example.edu --account smithlab --partition smith" in out
    assert "ssh-copy-id pat@nas1" in out and "labws2: ✓" in out
    assert out.count("/welcome#") == 3
    # again: the crontab line isn't added twice, and the old file is kept
    prompt = _scripted({"lab's name": "Smith Lab", "Your username": "pat", "Usernames": "kim"})
    assert P.wizard(cfg, tmp_path / "data", False, prompt, lambda t, default=None: False, said.append,
                    look=_Lab(), run=run)
    assert crontab["text"].count("collect --once") == 1
    assert list(cfg.parent.glob("nomad.toml.bak-init-*"))


def test_a_group_here_is_the_lab(tmp_path, monkeypatch):
    from nomad import pi_lab as P
    from nomad.config.edit import loads

    class Here(_Lab):
        def groups_of(self, user): return [("smithlab", ["pat", "kim", "lee"]), ("staff", ["pat"])]
    prompt = _scripted({"lab's name": "Smith Lab", "Your username": "pat", "lab's group": "1"})
    lab = P.ask(prompt, lambda t, default=None: False, lambda s: None, Here())
    assert (lab.group, lab.members, lab.people) == ("smithlab", [], ["kim", "lee"])
    text, _ = P.config_text(lab, tmp_path, tmp_path / "nomad.toml", "labws1")
    data = loads(text)
    assert "lists" not in data["collectors"]["groups"]
    assert data["console"]["labs"]["leads"] == {"pat": ["smithlab"]}


def test_listed_people_are_the_labs_members(tmp_path):
    import sqlite3

    from nomad.collectors.groups import GroupCollector, listed_groups
    from nomad.config.access import members_lookup
    assert listed_groups({"smith-lab": ["kim", "kim", "-rf", 3], "bad name": ["x"]}) == {"smith-lab": ["kim"]}
    db = tmp_path / "lab.db"
    c = GroupCollector({"lists": {"smith-lab": ["pat", "kim"]}, "clusters": {}, "local_name": "labws1"}, db)
    c._collect_groups = lambda **kw: [{"username": "kim", "group_name": "smith-lab", "gid": 2000,
                                       "cluster": "labws1", "has_account": True}]
    got = c.collect()
    assert sorted((g["username"], g["gid"]) for g in got[0]["groups"]) == [("kim", 2000), ("pat", None)]
    c.store(got)
    conn = sqlite3.connect(db)
    exists, members_of = members_lookup(conn)
    assert exists("smith-lab") and members_of("smith-lab") == {"kim", "pat"}
    conn.close()


def test_an_invitation_from_the_shell_works_in_the_console(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from nomad.console import invites as I
    from nomad.console.app.api.routes import auth, invites
    monkeypatch.setattr(auth, "USERS_FILE", tmp_path / "users.json")
    got = I.make("kim", "viewer", by="pat", home=tmp_path)
    assert oct((tmp_path / "invites.json").stat().st_mode & 0o777) == "0o600"
    assert got["token"] not in (tmp_path / "invites.json").read_text()
    app = FastAPI()
    app.include_router(invites.router, prefix="/api/auth")
    c = TestClient(app)
    assert c.post("/api/auth/invite/check", json={"token": got["token"]}).json()["username"] == "kim"
    r = c.post("/api/auth/invite/accept", json={"token": got["token"], "password": "a long password 1"})
    assert r.json() == {"status": "created", "username": "kim"}
    with pytest.raises(I.InviteError):
        I.make("kim", home=tmp_path)                    # she has a password now
    assert I.link("http://localhost:8000/", "abc") == "http://localhost:8000/welcome#abc"


def test_nomad_init_asks_what_is_being_set_up(tmp_path, monkeypatch):
    from nomad import pi_lab
    from nomad.cli import cli
    monkeypatch.setenv("HOME", str(tmp_path))
    called = {}
    monkeypatch.setattr(pi_lab, "wizard", lambda *a, **kw: called.setdefault("yes", a))
    r = CliRunner().invoke(cli, ["init", "--dry-run"], input="2\n")
    assert r.exit_code == 0, r.output
    assert "My own lab" in r.output and called["yes"][2] is True          # dry_run passed on
