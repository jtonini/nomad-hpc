"""1.76.0: people ask for their own account; their PI approves it on My lab, and
it goes to research computing as the PI's request, with the same number
(nomad.account_requests asks, `nomad lab accounts people-ask`)."""
import json

import pytest
from click.testing import CliRunner

from nomad import account_requests as A
from nomad import lab_check as L

S = A.Settings(enabled=True, sites=("hpc1", "hpc2"), notify=("hpc@example.edu",), people_ask=True,
               welcome="https://hpc.example.edu/start")
CONFIG = {"console": {"labs": {"check": {"mail_domain": "example.edu", "send_from": "RC <rc@example.edu>",
                                         "names": {"pi1": "Robin Ames", "jdoe": "Jane Doe"},
                                         "signature": ["Research Computing"],
                                         "link": "https://nomad.example.edu/lab"}}}}


@pytest.fixture
def rec(tmp_path, monkeypatch):
    monkeypatch.setattr(L.os, "geteuid", lambda: 1000)
    return A.open_records(tmp_path / "lab_check.db", write=True)


class Sent(list):
    def __call__(self, msg, cfg, timeout=15):
        self.append(msg)


@pytest.fixture
def sent(monkeypatch):
    from nomad import mail
    box = Sent()
    monkeypatch.setattr(mail, "send", box)
    return box


def test_settings():
    on = {"directory": {"uri": "ldaps://ldap.example.edu", "base": "dc=x"}}
    s = A.settings(on)
    assert s.enabled and not s.people_ask and s.welcome == ""
    s = A.settings({**on, "console": {"labs": {"accounts": {"people_ask": True, "welcome": "https://x.example.edu/a"}}}})
    assert s.people_ask and s.welcome == "https://x.example.edu/a" and not s.problems
    s = A.settings({**on, "console": {"labs": {"accounts": {"people_ask": "yes", "welcome": "x.example.edu"}}}})
    assert not s.people_ask and not s.welcome and len(s.problems) == 2


def test_an_ask_waits_for_the_pi_with_its_number(rec):
    a = A.ask_own(rec, "jdoe", "Jane Doe", "amesl", ["hpc1"], S, note="REU, summer", allowed_sites=["hpc1", "hpc2"])
    assert a["state"] == "waiting" and a["ref"] == "REQ-0001" and a["sites"] == ["hpc1"] and a["note"] == "REU, summer"
    # nothing for research computing yet
    assert A.requests(rec) == [] and A.asked(rec, ["jdoe"]) == {}
    assert [x["id"] for x in A.asks(rec, lab="amesl", state="waiting")] == [a["id"]]
    assert [x["id"] for x in A.asks(rec, netid="jdoe")] == [a["id"]]
    # numbers are shared with the PIs' requests: the next is 2
    req = A.ask(rec, "amesl", [{"netid": "bkim"}], ["hpc1"], S, by="pi1")
    assert req["ref"] == "REQ-0002"


def test_what_an_ask_refuses(rec):
    off = A.Settings(enabled=True, sites=("hpc1",))
    with pytest.raises(A.RequestError, match="their PI asks"):
        A.ask_own(rec, "jdoe", "", "amesl", ["hpc1"], off)
    with pytest.raises(A.RequestError, match="not a NetID"):
        A.ask_own(rec, "J Doe", "", "amesl", ["hpc1"], S)
    with pytest.raises(A.RequestError, match="pick the clusters"):
        A.ask_own(rec, "jdoe", "", "amesl", [], S)
    with pytest.raises(A.RequestError, match="not a cluster"):
        A.ask_own(rec, "jdoe", "", "amesl", ["hpc9"], S)
    with pytest.raises(A.RequestError, match="account on hpc1 already"):
        A.ask_own(rec, "jdoe", "", "amesl", ["hpc1"], S, have=["hpc1"])
    A.ask_own(rec, "jdoe", "", "amesl", ["hpc1"], S)
    with pytest.raises(A.RequestError, match="waiting for your PI"):
        A.ask_own(rec, "jdoe", "", "amesl", ["hpc1", "hpc2"], S)
    A.ask(rec, "amesl", [{"netid": "bkim"}], ["hpc2"], S, by="pi1")
    with pytest.raises(A.RequestError, match="research computing is making it"):
        A.ask_own(rec, "bkim", "", "amesl", ["hpc2"], S)
    A.ask_own(rec, "jdoe", "", "amesl", ["hpc2"], S)
    A.withdraw_ask(rec, A.asks(rec, netid="jdoe")[0]["id"], "jdoe")
    A.ask_own(rec, "jdoe", "", "amesl", ["hpc2"], S)                  # the third today
    A.withdraw_ask(rec, A.asks(rec, netid="jdoe")[0]["id"], "jdoe")
    with pytest.raises(A.RequestError, match="in a day at most"):
        A.ask_own(rec, "jdoe", "", "amesl", ["hpc2"], S)


def test_withdrawn_by_the_person_only_while_it_waits(rec):
    a = A.ask_own(rec, "jdoe", "", "amesl", ["hpc1"], S)
    with pytest.raises(A.RequestError, match="no such ask of yours"):
        A.withdraw_ask(rec, a["id"], "bkim")
    got = A.withdraw_ask(rec, a["id"], "jdoe")
    assert got["state"] == "withdrawn" and got["said"] == "withdrawn"
    with pytest.raises(A.RequestError, match="already withdrawn"):
        A.withdraw_ask(rec, a["id"], "jdoe")
    with pytest.raises(A.RequestError, match="already withdrawn"):
        A.decide(rec, a["id"], True, "pi1", S)


def test_approved_it_is_the_pis_request_with_the_same_number(rec):
    a = A.ask_own(rec, "jdoe", "Jane Doe", "amesl", ["hpc1", "hpc2"], S, note="REU")
    got = A.decide(rec, a["id"], True, "pi1", S, note="till August", have=["hpc2"])
    req = got["request"]
    assert req["id"] == a["id"] and req["ref"] == a["ref"] and req["by"] == "pi1" and req["lab"] == "amesl"
    assert [(r["netid"], r["site"]) for r in req["rows"]] == [("jdoe", "hpc1")]      # hpc2: has one already
    assert "jdoe asked for it and their PI approved it." in req["note"] and "REU" in req["note"] \
        and "till August" in req["note"]
    assert got["ask"]["state"] == "approved" and got["ask"]["decided_by"] == "pi1"
    assert A.asked(rec, ["jdoe"]) == {"jdoe": ["hpc1"]}
    assert A.person_of(rec, a["id"])["netid"] == "jdoe"
    # in the list research computing reads, found by its number too
    assert [r["id"] for r in A.find(rec, a["ref"], S)] == [a["id"]]
    with pytest.raises(A.RequestError, match="already approved"):
        A.decide(rec, a["id"], False, "pi1", S, note="no")


def test_not_approved_needs_a_note_for_the_person(rec):
    a = A.ask_own(rec, "jdoe", "", "amesl", ["hpc1"], S)
    with pytest.raises(A.RequestError, match="say why"):
        A.decide(rec, a["id"], False, "pi1", S)
    got = A.decide(rec, a["id"], False, "pi1", S, note="not in my lab")
    assert got["request"] is None and got["ask"]["state"] == "declined" and got["ask"]["decided_note"] == "not in my lab"
    assert A.requests(rec) == [] and A.person_of(rec, a["id"]) is None


def test_approved_on_clusters_it_has_already_is_refused(rec):
    a = A.ask_own(rec, "jdoe", "", "amesl", ["hpc1"], S)
    with pytest.raises(A.RequestError, match="has an account on hpc1 already"):
        A.decide(rec, a["id"], True, "pi1", S, have=["hpc1"])
    assert A.ask_of(rec, a["id"])["state"] == "waiting"


def test_lab_choices_say_the_pis_names():
    labs = [L.Lab(group="amesl", name="amesl", leaders=("pi1",)),
            L.Lab(group="bio$", name="Biology Teaching Lab", leaders=("pi2", "pi3")),
            L.Lab(group="cole$", name="cole$", leaders=("pi4", "pi5"))]
    got = A.lab_choices(labs, {"pi1": "Robin Ames", "pi2": "Sam Bell"})
    assert got == [{"lab": "bio$", "label": "Biology Teaching Lab", "pis": ["Sam Bell", "pi3"], "named": False},
                   {"lab": "amesl", "label": "Robin Ames's lab", "pis": ["Robin Ames"], "named": True},
                   {"lab": "cole$", "label": "The lab of pi4 and pi5", "pis": ["pi4", "pi5"], "named": False}]


def test_emails_to_the_pi_and_the_person(rec, sent):
    cs = L.settings(CONFIG)
    a = A.ask_own(rec, "jdoe", "Jane Doe", "amesl", ["hpc1"], S, note="REU")
    assert A.tell_pi_of_ask(CONFIG, cs, S, a, "Robin Ames's lab", ["pi1"]) == "sent"
    m = sent[-1]
    assert m["To"] == "pi1@example.edu" and m["Subject"] == f"[{a['ref']}] Jane Doe asks for an account on hpc1"
    body = m.get_content()
    assert body.startswith("Dear Dr. Ames,") and "Jane Doe (jdoe) asked for an account on hpc1, as a member of " \
        "Robin Ames's lab." in body and "https://nomad.example.edu/lab" in body and "Their note: REU" in body
    assert "Nothing goes to research computing until you approve it." in body

    got = A.decide(rec, a["id"], True, "pi1", S)
    assert A.tell_person(CONFIG, cs, S, got["ask"]) == "sent"
    m = sent[-1]
    assert m["To"] == "jdoe@example.edu" and m["Subject"] == f"[{a['ref']}] Your PI approved your account request"
    assert "you will hear when it is ready" in m.get_content()

    req = got["request"]
    assert A.tell_staff(CONFIG, cs, S, req) == "sent"
    assert "jdoe asked for an account, and pi1, the PI of the lab amesl, approved it" in sent[-1].get_content()

    done = A.close(rec, req["id"], "jdoe", "hpc1", "made", by="arc1")
    assert A.tell_person(CONFIG, cs, S, A.person_of(rec, req["id"]), [done]) == "sent"
    m = sent[-1]
    assert m["Subject"] == f"[{a['ref']}] Your account on hpc1 is ready"
    assert "How to start: https://hpc.example.edu/start" in m.get_content()


def test_the_person_told_it_was_not_approved_or_not_made(rec, sent):
    cs = L.settings(CONFIG)
    a = A.ask_own(rec, "jdoe", "", "amesl", ["hpc1"], S)
    got = A.decide(rec, a["id"], False, "pi1", S, note="ask me first, in person")
    assert A.tell_person(CONFIG, cs, S, got["ask"]) == "sent"
    m = sent[-1]
    assert m["Subject"] == f"[{a['ref']}] Your account request was not approved"
    assert "Their note: ask me first, in person" in m.get_content()
    b = A.ask_own(rec, "jdoe", "", "amesl", ["hpc2"], S)
    req = A.decide(rec, b["id"], True, "pi1", S)["request"]
    done = A.close(rec, req["id"], "jdoe", "hpc2", "not_made", by="arc1", note="no GPU time left this term")
    A.tell_person(CONFIG, cs, S, A.person_of(rec, req["id"]), [done])
    assert sent[-1]["Subject"] == f"[{b['ref']}] Your account on hpc2 was not made"
    assert "no GPU time left this term" in sent[-1].get_content()
    # a withdrawn one says nothing
    c = A.ask_own(rec, "bkim", "", "amesl", ["hpc1"], S)
    assert A.tell_person(CONFIG, cs, S, A.withdraw_ask(rec, c["id"], "bkim")) == "nothing to say"


def test_review_to_holds_the_persons_email(rec, sent):
    cfg = json.loads(json.dumps(CONFIG))
    cfg["console"]["labs"]["check"]["review_to"] = ["rc@example.edu"]
    cs = L.settings(cfg)
    a = A.ask_own(rec, "jdoe", "", "amesl", ["hpc1"], S)
    got = A.decide(rec, a["id"], True, "pi1", S)
    assert A.tell_person(cfg, cs, S, got["ask"]) == "sent"
    assert sent[-1]["To"] == "rc@example.edu" and "would have gone to jdoe@example.edu" in sent[-1].get_content()


def test_cli_list_shows_asks_waiting_and_close_tells_the_person(tmp_path, rec, sent, monkeypatch):
    from nomad import lab_accounts_cli as C
    from nomad.cli import cli
    monkeypatch.setattr(C, "_ctx", lambda ctx: (CONFIG, None, L.settings(CONFIG), None, tmp_path / "lab_check.db"))
    monkeypatch.setattr(C, "_settings", lambda config: S)
    a = A.ask_own(rec, "jdoe", "Jane Doe", "amesl", ["hpc1"], S)
    r = CliRunner().invoke(cli, ["lab", "accounts", "list"])
    assert r.exit_code == 0, r.output
    assert "No requests." in r.output and "waiting for their PI (1)" in r.output and a["ref"] in r.output
    A.decide(rec, a["id"], True, "pi1", S)
    r = CliRunner().invoke(cli, ["lab", "accounts", "close", a["ref"], "jdoe", "hpc1", "made", "--by", "arc1"])
    assert r.exit_code == 0, r.output
    assert "Email to pi1: sent" in r.output and "Email to jdoe, who asked: sent" in r.output


def test_cli_people_ask_on_and_off(tmp_path):
    from nomad.cli import cli
    cfg = tmp_path / "nomad.toml"
    cfg.write_text('[general]\ndata_dir = "/x"\n\n[console.labs.accounts]\nnotify = ["hpc@example.edu"]\n')
    r = CliRunner().invoke(cli, ["-c", str(cfg), "lab", "accounts", "people-ask", "on"])
    assert r.exit_code == 0, r.output
    assert "Would set" in r.output and "people_ask = true" in r.output and "people_ask" not in cfg.read_text()
    r = CliRunner().invoke(cli, ["-c", str(cfg), "lab", "accounts", "people-ask", "on",
                                 "--welcome", "https://hpc.example.edu/start", "--apply"])
    assert r.exit_code == 0, r.output
    from nomad.config.edit import loads
    got = loads(cfg.read_text())["console"]["labs"]["accounts"]
    assert got == {"notify": ["hpc@example.edu"], "people_ask": True, "welcome": "https://hpc.example.edu/start"}
    r = CliRunner().invoke(cli, ["-c", str(cfg), "lab", "accounts", "people-ask", "on", "--apply"])
    assert "Nothing to change" in r.output
    r = CliRunner().invoke(cli, ["-c", str(cfg), "lab", "accounts", "people-ask", "off", "--apply"])
    assert r.exit_code == 0 and loads(cfg.read_text())["console"]["labs"]["accounts"]["people_ask"] is False
    r = CliRunner().invoke(cli, ["-c", str(cfg), "lab", "accounts", "people-ask", "on", "--welcome", "nope"])
    assert r.exit_code != 0 and "welcome" in r.output


def test_an_older_record_without_the_asks_table_reads_as_none(tmp_path):
    import sqlite3
    rec = sqlite3.connect(tmp_path / "old.db")
    rec.row_factory = sqlite3.Row
    assert A.asks(rec) == [] and A.ask_of(rec, 1) is None and A.person_of(rec, 1) is None


def test_the_pis_letter_without_a_link_says_where():
    a = {"ref": "REQ-0009", "netid": "jdoe", "name": "", "sites": ["hpc1", "hpc2", "hpc3"], "note": None}
    subject, text = A.letter_to_pi_of_ask(a, "Robin Ames's lab", L.settings({}), A.Settings(), ["pi1"])
    assert subject == "[REQ-0009] jdoe asks for an account on hpc1, hpc2 and hpc3"
    assert "on My lab, in the Console" in text and "Research Computing" in text


def test_a_directory_listed_in_nomad_toml():
    from nomad import directory as D
    s = D.settings({"directory": {"people": {"jdoe": "Jane  Doe", "bkim": "Bo Kim", "jdoe2": "Janet Doe"}}})
    assert s.on and s.people == (("bkim", "Bo Kim"), ("jdoe", "Jane Doe"), ("jdoe2", "Janet Doe"))
    d = D.Directory(s, run=lambda *a, **k: pytest.fail("no ldapsearch for a list"))
    assert d.by_netids(["JDOE", "nobody"]) == {"jdoe": "Jane Doe", "nobody": None}
    assert d.first_names(["bkim", "zed"]) == {"bkim": "Bo"}
    assert d.by_name("jan", "doe") == ([{"netid": "jdoe", "name": "Jane Doe"}, {"netid": "jdoe2", "name": "Janet Doe"}],
                                       False)
    assert d.by_name("Bo", "") == ([], False)
    assert d.check()["as"] == "3 people listed"
    bad = D.settings({"directory": {"people": {"J Doe": "x"}}})
    assert not bad.on and bad.problems
    both = D.settings({"directory": {"uri": "ldaps://ldap.example.edu", "base": "dc=x", "people": {"a": "A B"}}})
    assert not both.on and "not both" in both.problems[0]
    # account requests are on with a listed directory
    assert A.settings({"directory": {"people": {"jdoe": "Jane Doe"}}}).enabled


def test_the_demo_has_someone_to_ask_and_an_ask_waiting(tmp_path):
    """The demo (1.76.0): Ivy has no account and may ask; Jack's ask waits for Grace."""
    pytest.importorskip("fastapi")
    import sqlite3

    from nomad.demo import make_console_demo
    from nomad.demo_cast import CAST, NAMES
    where = tmp_path / "d"
    made = make_console_demo(where, n_jobs=40, days=2, seed=3)
    assert made["world"]["account_asks"] == 2            # Jack's ask, and (1.77.0) Grace's request for Leo
    assert "ivy" in [p.user for p in CAST] and {p.user for p in CAST} <= set(NAMES)
    rec = sqlite3.connect(where / ".local" / "share" / "nomad" / "lab_check.db")
    assert rec.execute("SELECT netid, lab, state FROM account_asks").fetchall() == [("jack", "grace$", "waiting")]
    toml = (where / ".config" / "nomad" / "nomad.toml").read_text()
    assert "people_ask = true" in toml and 'ivy = "Ivy Novak"' in toml
    db = sqlite3.connect(where / "nomad_demo.db")
    assert not db.execute("SELECT 1 FROM jobs WHERE user_name = 'ivy' LIMIT 1").fetchone()
