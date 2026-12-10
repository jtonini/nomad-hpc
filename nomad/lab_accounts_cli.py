# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""`nomad lab accounts`: a lab's PI asks research computing for accounts (1.42.0).

On the hub, as the account the Console runs as (the requests are kept in its
lab_check.db, and the directory's password file is its own):
nomad.account_requests says how it works.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

import click

from nomad import account_requests as A
from nomad import directory as D
from nomad import lab_check as L
from nomad.lab_check_cli import _ctx


def _settings(config) -> A.Settings:
    s = A.settings(config)
    for p in s.problems:
        click.echo(f"note: {p}", err=True)
    return s


def _directory(config) -> D.Directory:
    try:
        return D.Directory(D.settings(config))
    except D.DirectoryError as exc:
        raise click.ClickException(str(exc)) from None


def _sites(s: A.Settings, conn) -> list:
    return list(s.sites) or A.sites_with_nodes(conn)


@click.group("accounts")
def accounts_group():
    """A lab's PI asks for accounts for their students, on My lab in the
    Console: nomad says who each one is, from the campus directory, and
    research computing is emailed. It makes the accounts as it does now, and
    closes each one here (the PI is emailed). nomad makes no account itself.

    Each request has a number, as in a ticket system: REQ-0012 ([console.tickets] prefix).

    \b
    nomad lab accounts check             can nomad ask the directory? (as the nomad account)
    nomad lab accounts lookup TEXT...    who each NetID or name is, as a PI would see it [--file F]
    nomad lab accounts list [--open] [--lab LAB] [--find TEXT]   the requests, and what became of each account
    nomad lab accounts show REQ-0012     one request
    nomad lab accounts close REQ-0012 NETID SITE made|not_made [--note "..."]   research computing made it, or not (why)
    nomad lab accounts report [--since DATE] [--until DATE] [--cluster C] [--json | --csv]
    nomad lab accounts people-ask on|off [--welcome URL] [--apply]   people ask for their own account; their PI approves
    nomad lab accounts run [SITE] [--make CMD] [--remove CMD] ... [--apply]   what the Console's buttons run (1.77.0)

    Settings: [directory] and [console.labs.accounts] in the hub's nomad.toml
    (docs/lab-accounts.md). Run as the account the Console runs as
    (sudo -u nomad nomad lab accounts ...).
    """


@accounts_group.command("check")
@click.pass_context
def accounts_check(ctx):
    """Can nomad ask the directory? A search for no one, as the service
    account, with nothing printed of the password."""
    config = (ctx.obj or {}).get("config") or {}
    ds = D.settings(config)
    for p in ds.problems:
        click.echo(f"note: {p}", err=True)
    try:
        got = D.Directory(ds).check()
    except D.DirectoryError as exc:
        raise click.ClickException(str(exc)) from None
    click.echo(f"The directory answers: {got['uri']}, people under {got['base']}, as {got['as']}.")
    s = _settings(config)
    click.echo("Account requests are " + ("on" if s.enabled else "off ([console.labs.accounts] enabled = false)")
               + "; new requests are emailed to " + (", ".join(s.notify) or "no one (set notify)") + ".")


@accounts_group.command("lookup")
@click.argument("text", nargs=-1)
@click.option("--file", "file_", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="A table (CSV, tab-separated, .xlsx) or a list, one per line.")
@click.option("--json", "as_json", is_flag=True, help="As JSON.")
@click.pass_context
def accounts_lookup(ctx, text, file_, as_json):
    """Who each NetID, address or name is, as a PI checking a request
    would see it: found (and their name), several of that name, not found;
    and where nomad sees them with an account already. Each TEXT is a line
    ("Jane Doe", "Doe, Jane", jdoe)."""
    config, report, cs, conn, rec_path = _ctx(ctx)
    s = _settings(config)
    lines = "\n".join(text)
    if file_:
        try:
            lines += "\n" + A.table_text(file_.name, file_.read_bytes())
        except A.RequestError as exc:
            raise click.ClickException(str(exc)) from None
    entries = A.parse_text(lines, cs.mail_domain)
    if not entries:
        raise click.UsageError("give NetIDs or names, or --file")
    try:
        rows = A.resolve(entries, _directory(config), conn, A.open_records(rec_path), _sites(s, conn))
    except D.DirectoryError as exc:
        raise click.ClickException(str(exc)) from None
    if as_json:
        click.echo(json.dumps(rows, indent=2))
        return
    for r in rows:
        if r["status"] == "found":
            extra = (f"; has an account on {', '.join(r['has'])}" if r.get("has") else "") + \
                    (f"; already asked for on {', '.join(r['asked'])}" if r.get("asked") else "")
            click.echo(f"  {r['text'][:30]:<30} {r['netid']:<12} {r['name']}{extra}")
        elif r["status"] == "choose":
            click.echo(f"  {r['text'][:30]:<30} several: "
                       + "; ".join(f"{c['netid']} {c['name']}" for c in r["choices"]))
        else:
            said = {"not_found": "not found", "too_many": "too many of that name", "need_first": "a surname alone",
                    "not_understood": "not understood"}[r["status"]]
            click.echo(f"  {r['text'][:30]:<30} {said}" + (f": {r['why']}" if r.get("why") else ""))


def _print_requests(got: list) -> None:
    for r in got:
        click.echo(f"{r['ref']} {r['at'][:16].replace('T', ' ')} {r['lab']} by {r['by']}: "
                   f"{r['open']} of {len(r['people'])} still to make" + (f"; note: {r['note']}" if r["note"] else ""))
        for p in r["people"]:
            done = "" if p["state"] == "asked" else \
                f" ({p['closed_by']}, {p['closed_at'][:10]}" + (f": {p['closed_note']}" if p["closed_note"] else "") + ")"
            click.echo(f"    {p['netid']:<12} {(p['name'] or '')[:30]:<30} {p['site']:<12} {A.SAID[p['state']]}{done}")


def _number(s: A.Settings, text: str) -> int:
    from nomad import tickets as T
    n = T.number_of(text, s.tickets)
    if n is None:
        raise click.ClickException(f"{text!r} is not a request's number (like {A.ref_of(12, s)}, or 12)")
    return n


@accounts_group.command("list")
@click.option("--open", "open_only", is_flag=True, help="Only requests with accounts still to make.")
@click.option("--lab", help="One lab's (its group).")
@click.option("--days", default=365, show_default=True, help="Requests of the last this many days.")
@click.option("--find", "find", metavar="TEXT",
              help="Those of any age with this number (REQ-0012), NetID, name, lab or PI (any part of one).")
@click.option("--json", "as_json", is_flag=True, help="As JSON.")
@click.pass_context
def accounts_list(ctx, open_only, lab, days, find, as_json):
    """The requests, newest first, and what became of each account."""
    config, _, _, _, rec_path = _ctx(ctx)
    s = _settings(config)
    rec = A.open_records(rec_path)
    if find:
        got = A.find(rec, find, s, lab=lab)
        if open_only:
            got = [r for r in got if r["open"]]
    else:
        got = A.requests(rec, lab=lab, open_only=open_only, days=days, s=s)
    waiting = [] if find else A.asks(rec, lab=lab, state="waiting", s=s)
    if as_json:
        click.echo(json.dumps(got if find else {"requests": got, "waiting_for_pi": waiting}, indent=2))
        return
    if not got:
        click.echo("No requests" + (f" found by {find!r}." if find else
                                    " with accounts still to make." if open_only else "."))
    else:
        _print_requests(got)
        if find and len(got) >= A.FIND_MOST:
            click.echo(f"(the newest {A.FIND_MOST}: say more to find fewer)")
    if waiting:
        click.echo(f"\nAsked by people themselves, waiting for their PI ({len(waiting)}):")
        for a in waiting:
            click.echo(f"    {a['ref']} {a['at'][:16].replace('T', ' ')} {a['netid']:<12} "
                       f"{(a.get('name') or '')[:30]:<30} {a['lab']} on {', '.join(a['sites'])}")


@accounts_group.command("show")
@click.argument("request")
@click.option("--json", "as_json", is_flag=True, help="As JSON.")
@click.pass_context
def accounts_show(ctx, request, as_json):
    """One request, by its number (REQ-0012, or 12), and what became of each account."""
    config, _, _, _, rec_path = _ctx(ctx)
    s = _settings(config)
    got = A.find(A.open_records(rec_path), A.ref_of(_number(s, request), s), s)
    if not got:
        raise click.ClickException(f"no request {A.ref_of(_number(s, request), s)}")
    if as_json:
        click.echo(json.dumps(got[0], indent=2))
    else:
        _print_requests(got)


@accounts_group.command("close")
@click.argument("request")
@click.argument("netid")
@click.argument("site")
@click.argument("state", type=click.Choice(["made", "not_made"]))
@click.option("--note", help="Why it was not made (needed then); or a word for the PI.")
@click.option("--no-email", is_flag=True, help="Don't email the PI.")
@click.option("--by", help="Who made it (default: who runs this).")
@click.pass_context
def accounts_close(ctx, request, netid, site, state, note, no_email, by):
    """Research computing made the account, or not (and why): the request keeps who
    closed it and when, and the PI is emailed (review_to while set).
    REQUEST: its number, REQ-0012 (or 12)."""
    config, report, cs, conn, rec_path = _ctx(ctx)
    s = _settings(config)
    number = _number(s, request)
    try:
        rec = A.open_records(rec_path, write=True)
    except L.CheckError as exc:
        raise click.ClickException(str(exc)) from None
    req = A.request_of(rec, number, s)
    if req is None:
        raise click.ClickException(f"no request {A.ref_of(number, s)}")
    try:
        done = A.close(rec, number, netid, site, state, by=by or "", note=note, s=s)
    except A.RequestError as exc:
        raise click.ClickException(str(exc)) from None
    click.echo(f"{req['ref']} {done['netid']} on {site}: {A.SAID[state]}.")
    if not no_email:
        click.echo(f"Email to {req['by']}: {A.tell_pi(config, cs, s, req, [done])}.")
        person = A.person_of(rec, number, s)
        if person is not None:
            click.echo(f"Email to {person['netid']}, who asked: {A.tell_person(config, cs, s, person, [done])}.")


ACCOUNTS = ("console", "labs", "accounts")


@accounts_group.command("people-ask")
@click.argument("state", type=click.Choice(["on", "off"]))
@click.option("--welcome", metavar="URL", help="How to start, linked in the email saying an account is ready.")
@click.option("--apply", is_flag=True, help="Write it (else only say what would change).")
@click.pass_context
def accounts_people_ask(ctx, state, welcome, apply):
    """Let people ask for their own account in the Console (on), or only
    their PI (off): [console.labs.accounts] people_ask. A person's ask waits
    for their PI, who approves it on My lab; then it goes to research
    computing as the PI's request. The Console reads it at each request: no
    restart."""
    from nomad.cli import _lab_edit
    from nomad.config.edit import loads
    want: dict = {"people_ask": state == "on"}
    if welcome is not None:
        want["welcome"] = welcome
    probe = A.settings({"console": {"labs": {"accounts": dict(want, enabled=False)}}})
    bad = [p for p in probe.problems if "people_ask" in p or "welcome" in p]
    if bad:
        raise click.UsageError("; ".join(bad))
    edit = _lab_edit(ctx)
    if edit.assigned(ACCOUNTS):
        raise click.ClickException("[console.labs.accounts] is set inside another table here: change it by hand")
    now = (((edit.data.get("console") or {}).get("labs") or {}).get("accounts") or {})
    now = now if isinstance(now, dict) else {}
    if all(now.get(k) == v for k, v in want.items()):
        click.echo(f"People asking for their own account is {state} already. Nothing to change.")
        return
    for i in sorted((i for i, table, k in edit.key_lines() if table == ACCOUNTS and k and k[0] in want),
                    reverse=True):
        try:
            edit.remove_line(i)
        except ValueError:
            raise click.ClickException("a [console.labs.accounts] setting goes on over several lines: "
                                       "set it by hand") from None
    for k in reversed(list(want)):
        edit.insert_key(ACCOUNTS, k, want[k])

    def check(d):
        got = (((d.get("console") or {}).get("labs") or {}).get("accounts") or {})
        return isinstance(got, dict) and all(got.get(k) == v for k, v in want.items())

    after = loads(edit.text)
    if not check(after):
        raise click.ClickException("the edit didn't read back as meant: nothing written")
    s = A.settings(after)
    words = ", ".join(f"{k} = {str(v).lower() if isinstance(v, bool) else repr(v)}".replace("'", '"')
                      for k, v in want.items())
    if not apply:
        click.echo(f"Would set, in {edit.path} [console.labs.accounts]: {words}")
        if state == "on" and not s.enabled:
            click.echo("note: account requests are off here ([console.labs.accounts] enabled, or [directory]): "
                       "nobody could ask until they are on")
        click.echo("Run again with --apply to write it.")
        return
    try:
        keep = edit.save(check, tag="people-ask")
    except ValueError as e:
        raise click.ClickException(f"nothing written: {e}") from None
    click.echo(f"Written in {edit.path}" + (f" (the file before: {keep.name})" if keep else "") + ".")
    click.echo("People " + ("may now ask for their own account; their PI approves each."
                            if state == "on" else "no longer ask for their own account: only PIs ask."))
    click.echo("The Console reads it at each request: no restart needed.")


def _day(text: str | None, default: date) -> date:
    if not text:
        return default
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise click.BadParameter(f"{text!r}: a date, like 2026-07-01") from None


def _figures(t: dict) -> str:
    return (f"{t['accounts']} accounts for {t['people']} {'person' if t['people'] == 1 else 'people'}: "
            f"made {t['made']}, not made {t['not_made']}, withdrawn {t['withdrawn']}, still to make {t['open']}")


def _speed(d: dict | None) -> str:
    if not d:
        return "none made yet"
    return f"median {d['median']:g} days, 9 in 10 within {d['p90']:g}, longest {d['longest']:g}"


@accounts_group.command("report")
@click.option("--since", metavar="DATE", help="From this day (default: a year before --until).")
@click.option("--until", metavar="DATE", help="To this day, included (default: today).")
@click.option("--cluster", "site", metavar="SITE", help="One cluster's accounts.")
@click.option("--json", "as_json", is_flag=True, help="The figures, as JSON.")
@click.option("--csv", "as_csv", is_flag=True,
              help="One row per account instead, for a spreadsheet (it names people: Research Computing's own).")
@click.pass_context
def accounts_report(ctx, since, until, site, as_json, as_csv):
    """The requests asked in a period, and what became of each account as
    of now: in all, by cluster, lab and month, and how long making them took
    (from asked to marked made)."""
    if as_json and as_csv:
        raise click.UsageError("--json or --csv, not both")
    config, _, _, _, rec_path = _ctx(ctx)
    s = _settings(config)
    last = _day(until, date.today())
    first = _day(since, last - timedelta(days=365))
    if first > last:
        raise click.BadParameter("--since is after --until")
    t0 = datetime.combine(first, datetime.min.time())
    t1 = datetime.combine(last + timedelta(days=1), datetime.min.time())
    rec = A.open_records(rec_path)
    if as_csv:
        click.echo(A.csv_text(A.records(rec, t0, t1, site, s)), nl=False)
        return
    r = A.report(rec, t0, t1, site, s)
    if as_json:
        click.echo(json.dumps(r, indent=2))
        return
    tot = r["totals"]
    click.echo(f"Account requests asked {first} to {last}" + (f", on {site}" if site else "")
               + f"; what became of each, as of {r['as_of'][:16].replace('T', ' ')}:")
    if not tot["requests"]:
        click.echo("  none.")
    else:
        click.echo(f"  {tot['requests']} requests from {tot['labs']} labs ({tot['pis']} PIs): {_figures(tot)}")
        click.echo(f"  Days from asked to made: {_speed(tot['days_to_make'])}"
                   + (f" ({r['slowest']['ref']}, {r['slowest']['lab']} on {r['slowest']['site']})"
                      if r["slowest"] else ""))
        for title, key, rows in (("By cluster", "site", r["by_cluster"]), ("By lab", "lab", r["by_lab"]),
                                 ("By month", "month", r["by_month"])):
            click.echo(f"\n{title}:")
            click.echo(f"  {'':<16} {'requests':>8} {'accounts':>8} {'made':>5} {'not made':>8} {'withdrawn':>9} "
                       f"{'open':>5} {'median days':>11}")
            for x in rows:
                med = x["days_to_make"]["median"] if x["days_to_make"] else None
                click.echo(f"  {str(x[key])[:16]:<16} {x['requests']:>8} {x['accounts']:>8} {x['made']:>5} "
                           f"{x['not_made']:>8} {x['withdrawn']:>9} {x['open']:>5} "
                           f"{'' if med is None else format(med, 'g'):>11}")
    o = r["open_now"]
    click.echo("\nStill to make now" + (f" on {site}" if site else "") + ": "
               + (f"{o['accounts']} accounts in {o['requests']} requests; the oldest {o['oldest']['ref']}, "
                  f"asked {o['oldest']['days']:g} days ago." if o["accounts"] else "none."))


RUN = ("console", "labs", "accounts", "run")
_RUN_KEYS = ("make", "make_preview", "remove", "remove_preview", "add", "add_preview", "check")


@accounts_group.command("run")
@click.argument("site", required=False)
@click.option("--machine", metavar="NAME", help="The machine in [console.shell] machines (default: SITE).")
@click.option("--folder", metavar="PATH", help="Where the commands run (default: the account's home).")
@click.option("--login/--no-login", default=None, help="Through a login shell, for the account's profile (default).")
@click.option("--make", "make_", metavar="COMMAND", help="Makes the account a request asks for.")
@click.option("--make-preview", metavar="COMMAND", help="Its dry run: shows what it would do.")
@click.option("--remove", metavar="COMMAND", help="Takes someone out of the lab's group.")
@click.option("--remove-preview", metavar="COMMAND")
@click.option("--add", metavar="COMMAND", help="Puts someone in the lab's group.")
@click.option("--add-preview", metavar="COMMAND")
@click.option("--check", metavar="COMMAND", help='Run after each; default "id -nG {netid}"; "" for none.')
@click.option("--off", is_flag=True, help="Take SITE's commands out: no buttons there.")
@click.option("--apply", is_flag=True, help="Write it (else only say what would change).")
@click.pass_context
def accounts_run(ctx, site, machine, folder, login, make_, make_preview, remove, remove_preview, add,
                 add_preview, check, off, apply):
    """The commands the Console's buttons run on SITE (1.77.0): Make it, on
    Account requests; Take out and Put in, on the lab check's to-do.
    [console.labs.accounts.run.SITE] in nomad.toml.

    Write each COMMAND as you would type it, with {netid}, {pi} (the lab's
    PI), {group} (the lab's group) and {site} where those go, all in quotes
    so your shell passes it whole: it is kept as a list of words and each
    run fills in the fields, each quoted on its own; no shell reads the
    line itself. "" takes a command out. Without options: what SITE (or
    every cluster) has now. Each runs as the admin account the Shell opens
    as on that machine, with the administrator's own Shell key: their
    Console password unlocks it for each run."""
    import shlex

    from nomad import staff_runs as R
    from nomad.cli import _lab_edit
    from nomad.config.edit import loads, table_text
    edit = _lab_edit(ctx)
    now = (((edit.data.get("console") or {}).get("labs") or {}).get("accounts") or {}).get("run") or {}
    now = now if isinstance(now, dict) else {}
    given = {"make": make_, "make_preview": make_preview, "remove": remove, "remove_preview": remove_preview,
             "add": add, "add_preview": add_preview, "check": check}
    changes = {k: v for k, v in given.items() if v is not None}
    if machine is not None or folder is not None or login is not None:
        changes.update({k: v for k, v in (("machine", machine), ("folder", folder), ("login", login))
                        if v is not None})
    if site is None or (not changes and not off):
        shown = {site: now.get(site)} if site else now
        if not any(shown.values()):
            click.echo(f"No commands for {site} here." if site else "No cluster has commands here: no buttons run anything.")
            click.echo("Set them with: nomad lab accounts run SITE --make COMMAND [--remove COMMAND] ... --apply")
            return
        for name, t in shown.items():
            click.echo(table_text(RUN + (name,), t if isinstance(t, dict) else {}))
        got = R.settings(edit.data)
        for p in got.problems:
            click.echo(f"problem: {p}")
        return
    if edit.assigned(RUN + (site,)) or edit.assigned(RUN):
        raise click.ClickException("[console.labs.accounts.run] is set inside another table here: change it by hand")
    old = now.get(site) if isinstance(now.get(site), dict) else {}
    if off:
        body: dict = {}
    else:
        body = dict(old)
        for k, v in changes.items():
            if k in _RUN_KEYS:
                if v.strip() == "":
                    if k == "check":
                        body[k] = []
                    else:
                        body.pop(k, None)
                    continue
                try:
                    body[k] = shlex.split(v)
                except ValueError as e:
                    raise click.UsageError(f"--{k.replace('_', '-')}: {e}") from None
            elif k == "folder" and v == "":
                body.pop(k, None)
            else:
                body[k] = v
        order = ("machine", "folder", "login") + _RUN_KEYS
        body = {k: body[k] for k in order if k in body} | {k: v for k, v in body.items() if k not in order}
        probe = R.settings({"console": {"labs": {"accounts": {"run": {site: body}}}}})
        if probe.problems:
            raise click.UsageError("; ".join(probe.problems))
    if body == old:
        click.echo(f"{site}'s commands are so already. Nothing to change.")
        return
    edit.set_table(RUN + (site,), body)

    def check_back(d):
        got = ((((d.get("console") or {}).get("labs") or {}).get("accounts") or {}).get("run") or {}).get(site)
        return (got or {}) == body

    if not check_back(loads(edit.text)):
        raise click.ClickException("the edit didn't read back as meant: nothing written")
    if not apply:
        click.echo(f"Would write, in {edit.path}:" if body else f"Would take [console.labs.accounts.run.{site}] out of {edit.path}.")
        if body:
            click.echo(table_text(RUN + (site,), body))
        click.echo("Run again with --apply to write it.")
        return
    try:
        keep = edit.save(check_back, tag="accounts-run")
    except ValueError as e:
        raise click.ClickException(f"nothing written: {e}") from None
    click.echo(f"Written in {edit.path}" + (f" (the file before: {keep.name})" if keep else "") + ".")
    click.echo("The Console reads it at each request: no restart needed.")
