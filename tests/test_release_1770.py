"""1.77.0: what staff run from the Console with a button (nomad.staff_runs):
each cluster's own commands in nomad.toml, filled in and quoted word by word;
the check after; the runs kept; `nomad lab accounts run`."""
import shlex

import pytest
from click.testing import CliRunner

from nomad import staff_runs as R

ADDUSERS = {"machine": "hpc1-login", "folder": "/usr/local/sw/addusers",
            "make": ["python3", "addusers.py", "-f", "{pi}", "-i", "{netid}", "--do-it"],
            "make_preview": ["python3", "addusers.py", "-f", "{pi}", "-i", "{netid}"],
            "remove": ["sudo", "/usr/sbin/gpasswd", "-d", "{netid}", "{group}"]}


def _cfg(**sites):
    return {"console": {"labs": {"accounts": {"run": sites}}}}


def test_off_unless_a_cluster_has_commands():
    assert not R.settings({}).on and R.settings({}).problems == ()
    s = R.settings(_cfg(hpc1=ADDUSERS))
    assert s.on and not s.problems
    r = s.sites["hpc1"]
    assert r.machine == "hpc1-login" and r.folder == "/usr/local/sw/addusers" and r.login
    assert r.kinds() == ["make", "remove"] and list(r.previews) == ["make"]
    assert r.check == ("id", "-nG", "{netid}")
    pub = r.public()
    assert pub["commands"]["remove"] == "sudo /usr/sbin/gpasswd -d {netid} {group}"
    assert R.settings(_cfg(hpc2={"make": ["mk", "{netid}"]})).sites["hpc2"].machine == "hpc2"


@pytest.mark.parametrize("table, said", [
    ({"make": "addusers.py {netid}"}, "a list of words"),
    ({"make": ["addusers.py", "{home}"]}, "only {netid}"),
    ({"make": ["addusers.py", "{netid"]}, "only {netid}"),
    ({"make": ["addusers.py", "}{netid}"]}, "only {netid}"),
    ({"make": ["a\nb"]}, "a list of words"),
    ({"remove_preview": ["id", "{netid}"], "make": ["mk"]}, "without remove"),
    ({"folder": "relative/path", "make": ["mk"]}, "a full path"),
    ({"folder": "/a/../b", "make": ["mk"]}, "a full path"),
    ({"machine": "two words", "make": ["mk"]}, "machine"),
    ({"make": ["mk"], "maek": ["x"]}, "not settings here: maek"),
    ({"login": "yes", "make": ["mk"]}, "login: true or false"),
    ({}, "nothing to run"),
])
def test_what_is_refused(table, said):
    s = R.settings(_cfg(hpc1=table))
    assert any(said in p for p in s.problems), s.problems


def test_no_check_when_set_empty():
    assert R.settings(_cfg(hpc1={"make": ["mk"], "check": []})).sites["hpc1"].check == ()


def test_the_fields_are_checked_never_quoted_around():
    v = R.values("JDoe", "pmorgan$", "hpc1", "pmorgan")
    assert v == {"netid": "jdoe", "group": "pmorgan$", "site": "hpc1", "pi": "pmorgan"}
    for args in (("j doe", "g$", "hpc1"), ("jdoe;rm", "g$", "hpc1"), ("jdoe", "g$;x", "hpc1"),
                 ("jdoe", "g$", "hpc 1"), ("jdoe", "$(id)", "hpc1")):
        with pytest.raises(R.RunError):
            R.values(*args)
    with pytest.raises(R.RunError, match="PI"):
        R.values("jdoe", "g$", "hpc1", "x y")


def test_each_word_quoted_in_its_folder_through_a_login_shell():
    r = R.settings(_cfg(hpc1=ADDUSERS)).sites["hpc1"]
    run, shown = R.plan(r, "remove", "do", R.values("jdoe", "pmorgan$", "hpc1", "pmorgan"))
    assert shown == "cd /usr/local/sw/addusers && sudo /usr/sbin/gpasswd -d jdoe 'pmorgan$'"
    assert run == "exec bash -lc " + shlex.quote("cd /usr/local/sw/addusers && exec sudo /usr/sbin/gpasswd -d jdoe 'pmorgan$'")
    # what the machine's shell reads back is the words as given, nothing more
    inner = shlex.split(run)[-1]
    assert shlex.split(inner) == ["cd", "/usr/local/sw/addusers", "&&", "exec", "sudo", "/usr/sbin/gpasswd", "-d",
                                  "jdoe", "pmorgan$"]
    _run, shown = R.plan(r, "make", "preview", R.values("jdoe", "pmorgan$", "hpc1", "pmorgan"))
    assert shown.endswith("addusers.py -f pmorgan -i jdoe")
    plain = R.Recipe(site="hpc1", machine="m", login=False, commands={"make": ("mk", "{netid}")})
    assert R.plan(plain, "make", "do", R.values("jdoe", "g$", "hpc1")) == ("exec mk jdoe", "mk jdoe")


def test_what_a_plan_refuses():
    r = R.settings(_cfg(hpc1=ADDUSERS)).sites["hpc1"]
    with pytest.raises(R.RunError, match="no command to put them in"):
        R.plan(r, "add", "do", R.values("jdoe", "g$", "hpc1"))
    with pytest.raises(R.RunError, match="no preview to take them out"):
        R.plan(r, "remove", "preview", R.values("jdoe", "g$", "hpc1"))
    with pytest.raises(R.RunError, match="no pi known"):
        R.plan(r, "make", "do", R.values("jdoe", "g$", "hpc1"))


def test_the_check_after():
    assert R.checked("make", "pmorgan$", 0, "jdoe student managed pmorgan$\n") is True
    assert R.checked("add", "pmorgan$", 0, "jdoe : jdoe student\n") is False
    assert R.checked("remove", "pmorgan$", 0, "jdoe student\n") is True
    assert R.checked("remove", "pmorgan$", 0, "jdoe pmorgan$\n") is False
    assert R.checked("make", "pmorgan$", 1, "id: 'jdoe': no such user\n") is None
    assert R.checked("make", "pmorgan$", 0, "") is None


def test_output_kept_within_bounds():
    assert R.clip("short") == "short"
    long = "a" * (R.MOST_OUTPUT * 2)
    got = R.clip(long)
    assert len(got) < R.MOST_OUTPUT + 100 and "cut: too long" in got


def test_runs_are_kept(tmp_path, monkeypatch):
    from nomad import lab_check as L
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    rec = R.open_records(tmp_path / "lab_check.db", write=True)
    one = R.keep(rec, {"kind": "make", "step": "do", "site": "hpc1", "machine": "m", "netid": "jdoe", "lab": "g$",
                       "request": 12, "by": "ada", "command": "mk jdoe", "rc": 0, "output": "x" * 10,
                       "check_ok": True, "said": "done"})
    R.keep(rec, {"kind": "remove", "step": "preview", "site": "hpc1", "machine": "m", "netid": "bkim",
                 "lab": "g$", "round": "2026-11-02", "by": "ada", "command": "id -nG bkim", "rc": 0})
    assert [r["netid"] for r in R.runs(rec)] == ["bkim", "jdoe"]
    got = R.runs(rec, request=12)
    assert len(got) == 1 and got[0]["id"] == one["id"] and got[0]["check_ok"] == 1 and got[0]["by"] == "ada"
    assert R.runs(rec, netid="bkim")[0]["round"] == "2026-11-02"


def test_cli_sets_shows_and_takes_out(tmp_path):
    from nomad.cli import cli
    from nomad.config.edit import loads
    cfg = tmp_path / "nomad.toml"
    cfg.write_text('[general]\ndata_dir = "/x"\n')

    def run(*args):
        return CliRunner().invoke(cli, ["-c", str(cfg), "lab", "accounts", "run", *args])
    r = run()
    assert r.exit_code == 0 and "No cluster has commands here" in r.output
    r = run("hpc1", "--machine", "hpc1-login", "--folder", "/usr/local/sw/addusers",
            "--make", "python3 addusers.py -f {pi} -i {netid} --do-it",
            "--remove", "sudo /usr/sbin/gpasswd -d {netid} {group}")
    assert r.exit_code == 0, r.output
    assert "Would write" in r.output and 'make = ["python3", "addusers.py"' in r.output and "run" not in cfg.read_text()
    r = run("hpc1", "--machine", "hpc1-login", "--folder", "/usr/local/sw/addusers",
            "--make", "python3 addusers.py -f {pi} -i {netid} --do-it",
            "--remove", "sudo /usr/sbin/gpasswd -d {netid} {group}", "--apply")
    assert r.exit_code == 0, r.output
    got = loads(cfg.read_text())["console"]["labs"]["accounts"]["run"]["hpc1"]
    assert got == {"machine": "hpc1-login", "folder": "/usr/local/sw/addusers",
                   "make": ["python3", "addusers.py", "-f", "{pi}", "-i", "{netid}", "--do-it"],
                   "remove": ["sudo", "/usr/sbin/gpasswd", "-d", "{netid}", "{group}"]}
    assert "Nothing to change" in run("hpc1", "--machine", "hpc1-login", "--apply").output
    r = run("hpc1")
    assert "[console.labs.accounts.run.hpc1]" in r.output and "gpasswd" in r.output
    r = run("hpc1", "--make", "rm -rf {home}")
    assert r.exit_code != 0 and "only {netid}" in r.output
    r = run("hpc1", "--remove", "", "--check", "", "--apply")
    assert r.exit_code == 0
    got = loads(cfg.read_text())["console"]["labs"]["accounts"]["run"]["hpc1"]
    assert "remove" not in got and got["check"] == []
    r = run("hpc1", "--off", "--apply")
    assert r.exit_code == 0 and "run" not in (loads(cfg.read_text()).get("console") or {}).get("labs", {}).get(
        "accounts", {})
