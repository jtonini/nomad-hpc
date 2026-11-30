"""Edu endpoints — calls real nomad edu functions for CLI/GUI parity."""

import json
import re
from datetime import datetime, timedelta

from nomad.console.app.core.config import settings
from nomad.console.app.services.database import get_combined_db_path, query_db, site_column
from fastapi import APIRouter, Depends, HTTPException, Query
from starlette.concurrency import run_in_threadpool
from nomad.console.app.services.access import require_admin, require_user, visible_users
from nomad.console.app.services import answers
from nomad.console.app.services.answers import kept
from nomad.console.app.models import advice as advice_log
from nomad.console.app.api.routes.home import _columns
from nomad.console.app.services import practice

router = APIRouter()


def _population_module():
    """nomad's scoring of everyone at once, or a plain error if nomad is too old."""
    try:
        from nomad.edu import population
        return population
    except ImportError:
        raise HTTPException(status_code=503,
                            detail="This page needs nomad 1.7.5 or later where the Console runs.")


async def _population(days: int):
    """Everyone with finished jobs in the window, scored once per sync.

    Kept until combined.db changes, and worked out again after each sync
    before anyone asks (fix 44); off the event loop.
    """
    pop = _population_module()
    return await answers.population(pop, get_combined_db_path(), days)


def _person(p) -> dict:
    return {
        "user_name": p.username, "jobs": p.jobs, "scored_jobs": p.scored_jobs,
        "sites": p.sites, "overall": p.overall, "dimensions": p.dimensions,
        "change": p.change, "weakest": p.weakest, "needs_work": p.needs_work,
        "first_job": p.first_job, "last_job": p.last_job,
    }


def _spread(s) -> dict | None:
    return None if s is None else {"median": s.median, "p25": s.p25, "p75": s.p75, "n": s.n}


def _nomad_config():
    """nomad's own config, resolved the way nomad resolves it.

    user_insights() reads efficiency thresholds from this. Without it the
    Console silently uses defaults while the CLI uses the site's settings,
    so the same person gets two different answers and nothing says why.
    """
    try:
        from nomad.config import load_config
        return load_config()
    except Exception:
        return {}

def _weights():
    """How much each dimension counts in an overall score ([edu.weights],
    nomad 1.47.0; fix 114), for the pages that explain it. None from an
    older nomad, which weighed them all the same."""
    try:
        from nomad.edu.scoring import dimension_weights
        return dimension_weights()
    except Exception:  # noqa: BLE001 -- an older nomad
        return None

# Slurm states of a job that hasn't ended.
NOT_ENDED = ("RUNNING", "PENDING", "REQUEUED", "SUSPENDED", "CONFIGURING", "COMPLETING")


_STATE_RE = re.compile(r"^[A-Z_]{2,20}$")


def _states(state: str | None) -> list[str]:
    """?state=FAILED,TIMEOUT: Slurm states, as the Dashboard names them."""
    if not state:
        return []
    out = [s for s in state.split(",") if s]
    if len(out) > 12 or not all(_STATE_RE.match(s) for s in out):
        raise HTTPException(status_code=422, detail="state is one or more Slurm job states: FAILED,TIMEOUT")
    return out


def _explain_takes(fn) -> set:
    """The parameters this nomad's explain_job takes."""
    import inspect
    try:
        return set(inspect.signature(fn).parameters)
    except (TypeError, ValueError):
        return set()


async def _practice_job(job_id: str, cluster: str | None, submit_time: str | None) -> bool:
    """Whether the job (as named) was a practice run (fix 92; nomad 1.35.1's rule)."""
    known = await run_in_threadpool(practice.names)
    if not known:
        return False
    db = get_combined_db_path()
    cols = await _columns(db, "jobs")
    if not {"job_name", "work_tail"} <= cols:
        return False
    sc = "source_site" if "source_site" in cols else "cluster" if "cluster" in cols else None
    where, args = ["job_id = ?"], [job_id]
    if cluster and sc:
        where.append(f"{sc} = ?")
        args.append(cluster)
    if submit_time and "submit_time" in cols:
        where.append("submit_time = ?")
        args.append(submit_time)
    try:
        rows = await query_db(db, f"SELECT job_name, work_tail FROM jobs WHERE {' AND '.join(where)} LIMIT 1",
                              tuple(args))
    except Exception:              # noqa: BLE001 -- not told: noted as before
        return False
    return bool(rows) and bool(practice.label(dict(rows[0]), known))


@router.get("/explain")
async def edu_explain(job_id: str = None, cluster: str = None, limit: int = 20,
                      user_name: str = None, state: str = None,
                      days: int = Query(None, ge=1, le=365),
                      submit_time: str = Query(None, max_length=32),
                      caller: dict = Depends(require_user)):
    """Explain a job using the real nomad edu explain module. Without a job:
    the jobs that ended, newest first; state and days narrow them to the
    outcomes and the period the Dashboard counts (fix 51)."""
    states = _states(state)
    db_path = str(get_combined_db_path())

    if job_id:
        from nomad.edu.explain import explain_job
        kwargs = dict(job_id=job_id, db_path=db_path, cluster=cluster,
                      show_progress=True, output_format="json")
        takes = _explain_takes(explain_job)
        # combined.db is the hub's; reading it must not write to it.
        if "record" in takes:
            kwargs["record"] = False
        # Which of the jobs that had this number (fix 56): nomad 1.17.3 takes
        # the submit time; an older nomad picks one of them itself.
        if submit_time and "submit_time" in takes:
            kwargs["submit_time"] = submit_time
        # Off the event loop: it reads the hub's database.
        result = await run_in_threadpool(lambda: explain_job(**kwargs))
        # The list below is scoped, so this branch must be too: job ids are
        # sequential, and without the check any of them reads someone else's
        # work. A job the caller may not see is reported exactly like one
        # that does not exist, so the answer does not reveal that it does.
        not_found = {"error": f"Job {job_id} not found"}
        if result is None:
            return not_found
        try:
            data = json.loads(result)
        except ValueError:
            # nomad answers in words when it cannot pick one job, e.g. the same
            # id at two sites and no site given. Those words name the sites
            # that have the number: staff only (fix 56), not to say where
            # someone else's job of that number is.
            if await visible_users(caller) is not None:
                return not_found
            return {"error": result.strip()}
        allowed = await visible_users(caller)
        if allowed is not None and data.get("user") not in allowed:
            return not_found
        if data.get("user") == caller.get("username") and not await _practice_job(job_id, cluster, submit_time):
            # Their own job: what it advised them is noted (app.models.advice) -- not a practice
            # run's (fix 92), whose page gives no advice.
            await advice_log.record(caller["username"], "explain",
                                    advice_log.from_explain(data, cluster))
        data["weights"] = _weights()
        return data

    # List recent jobs with health scores (available for all jobs)
    # Jobs and job_summary are joined on the site as well as the id, since
    # two clusters can both have a job 511492. Which column names the site
    # differs between the demo DB (cluster) and a synced one (source_site).
    _sc = await site_column("jobs")
    # Everyone sees their own work. Admins and operators see everyone's;
    # visible_users returns None for them, meaning no restriction.
    allowed = await visible_users(caller)
    conditions, params = [], []
    if allowed is not None:
        conditions.append(f"j.user_name IN ({','.join('?' * len(allowed))})")
        params += list(allowed)
    if user_name:
        conditions.append("j.user_name = ?")
        params.append(user_name)
    # One cluster's (fix 115: Systems and busy times' counts open it).
    if cluster:
        conditions.append(f"j.{_sc} = ?")
        params.append(cluster)
    # Jobs that have ended, newest first: a job running or waiting has
    # nothing to explain yet (the list was the newest submitted, so a big
    # array of running jobs filled it).
    conditions.append("j.end_time IS NOT NULL")
    conditions.append(f"j.state NOT IN ({','.join('?' * len(NOT_ENDED))})")
    params += list(NOT_ENDED)
    if states:
        # "CANCELLED by 1234" is CANCELLED, as the Dashboard counts it.
        conditions.append("(CASE WHEN instr(j.state, ' by ') > 0 THEN substr(j.state, 1, instr(j.state, ' by ') - 1) "
                          f"ELSE j.state END) IN ({','.join('?' * len(states))})")
        params += states
    if days:
        conditions.append("j.end_time >= ?")
        params.append((datetime.now() - timedelta(days=days)).isoformat(timespec="seconds"))
    where = "WHERE " + " AND ".join(conditions) + " "
    # The submit time names one job of a number used again (fix 56); with
    # the start, when each ran (fix 77).
    cols = await _columns(get_combined_db_path(), "jobs")
    submit = "j.submit_time" if "submit_time" in cols else "NULL"
    start = "j.start_time" if "start_time" in cols else "NULL"
    # Used against asked (fix 86): the most memory held at once, and the nodes asked for.
    nodes = "j.req_nodes" if "req_nodes" in cols else "NULL"
    scols = await _columns(get_combined_db_path(), "job_summary")
    peak = "js.peak_memory_gb" if "peak_memory_gb" in scols else "NULL"
    # A job of several tasks has its largest task's peak, not its own (fix 88).
    tasks = "js.max_tasks" if "max_tasks" in scols else "NULL"
    # A practice run (fix 92, nomad 1.35.1): told by its name and its folder's last parts, never sent on.
    known = await run_in_threadpool(practice.names)
    tail = "j.work_tail" if known and "work_tail" in cols else "NULL"
    jobs = await query_db(
        get_combined_db_path(),
        f"SELECT j.job_id, j.{_sc} AS site, j.user_name, j.job_name, j.state, j.partition, "
        f"{submit} AS submit_time, {start} AS start_time, j.end_time, j.runtime_seconds, j.req_cpus, j.req_mem_mb, "
        f"{nodes} AS req_nodes, {peak} AS peak_memory_gb, {tasks} AS max_tasks, "
        f"js.health_score, js.avg_cpu_percent, js.avg_memory_gb, {tail} AS work_tail "
        f"FROM jobs j LEFT JOIN job_summary js ON j.job_id = js.job_id AND j.{_sc} = js.{_sc} "
        + where +
        "ORDER BY j.end_time DESC LIMIT ?",
        tuple(params + [max(1, min(limit, 200))]),
    )
    for j in jobs:
        j["practice"] = practice.label(j, known)
    return {"jobs": jobs, "scoped": allowed is not None}


@router.get("/trajectory")
async def edu_trajectory(user_name: str = None, days: int = 90,
                         caller: dict = Depends(require_user)):
    """Get user trajectory using real nomad edu progress module."""
    db_path = str(get_combined_db_path())

    if user_name:
        # A name in the query string is a request for that person's data.
        # Checking only the listing would leave the back door open.
        allowed = await visible_users(caller)
        if allowed is not None and user_name not in allowed:
            raise HTTPException(status_code=403,
                                detail="You can only view your own trajectory")
        from nomad.edu.progress import user_trajectory
        pop = await _population(days)
        person = pop.people.get(user_name)
        traj = await run_in_threadpool(user_trajectory, db_path, user_name, days)
        # The person's line (same numbers as the list) always; the week-by-week
        # trajectory only once there are enough measured jobs to draw one.
        out = {
            "user": user_name,
            "days": days,
            "weights": _weights(),
            "person": _person(person) if person else None,
            "trajectory": None if traj is None else {
                "total_jobs": traj.total_jobs,
                "total_all_jobs": traj.total_all_jobs,
                "date_range": list(traj.date_range),
                "overall_improvement": traj.overall_improvement,
                "is_improving": traj.is_improving,
                "summary": traj.summary,
                "current_scores": traj.current_scores,
                "improvement": traj.improvement,
                "windows": [
                    {"start": w.start, "end": w.end, "job_count": w.job_count,
                     "overall": w.overall, "scores": w.scores}
                    for w in traj.windows
                ],
            },
        }
        # For an administrator's View as button (none for an administrator,
        # who sees everything already). Who is one is for administrators only.
        if caller.get("role") == "admin":
            out["admin"] = _is_admin(user_name)
        return out

    # Everyone with finished jobs in the window -- scored from their jobs, the
    # same way their own page is (this list used to read proficiency_scores,
    # which only `nomad edu explain` ever wrote to).
    pop = await _population(days)
    # Every branch that returns names needs the filter, not just the one
    # that takes a username: omitting the parameter must not be a way round it.
    allowed = await visible_users(caller)
    people = [p for name, p in sorted(pop.people.items())
              if allowed is None or name in allowed]
    return {"users": [_person(p) for p in people], "scoped": allowed is not None,
            "days": days, "since": pop.since, "until": pop.until, "weights": _weights()}


def _takes(fn) -> set:
    import inspect
    try:
        return set(inspect.signature(fn).parameters)
    except (TypeError, ValueError):
        return set()


def _is_admin(name: str) -> bool | None:
    try:
        from nomad.console.app.api.routes.auth import _load_users
        from nomad.console.app.services import roles
        admins = {n.lower() for n, rec in _load_users().items() if roles.effective(n, rec)[0] == "admin"}
        admins |= {n.lower() for n, r in roles.named().items() if r == "admin"}
        return name.lower() in admins
    except Exception:
        return None


def _members_now(db_path: str, group: str) -> list | None:
    """The group's members now, as Groups and Labs count them; None with a
    nomad too old to say (its group report then counts them its own way)."""
    import sqlite3
    from nomad.console.app.api.routes.groups import current_roster
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return current_roster(conn)(group)[0]
    except ImportError:
        return None
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


@router.get("/reports")
async def edu_reports(group_name: str = None, days: int = 90,
                      caller: dict = Depends(require_user)):
    """Get group report using real nomad edu progress module."""
    # A group report contains every member's individual scores, so it is not
    # something that can be narrowed for one person — it is restricted whole.
    if caller.get("role") not in ("admin", "operator"):
        raise HTTPException(
            status_code=403,
            detail="Group reports are available to administrators only")
    db_path = str(get_combined_db_path())
    popmod = _population_module()

    if group_name is not None and not group_name.strip():
        raise HTTPException(status_code=422, detail="group_name is empty")
    if group_name:
        # The group's members now, as Groups and Labs count them (fix 66);
        # then everyone scored once per sync, shared with every page that
        # scores, and handed to nomad's report where it takes it (1.17.8),
        # so opening a report never scores everyone again.
        members = await run_in_threadpool(_members_now, db_path, group_name)
        if members is not None and not members:
            return {"error": f"{group_name} has no members now (listed in the groups data, with an account)"}
        pop = await _population(days)
        kw = {"pop": pop} if "pop" in _takes(popmod.group_report) else {}
        gr = await run_in_threadpool(lambda: popmod.group_report(
            db_path, group_name, days, set(members) if members is not None else None, **kw))
        if gr is None:
            return {"error": f"Group {group_name} not found"}
        return {
            "group": gr.group,
            "days": days,
            "weights": _weights(),
            "since": gr.since,
            "until": gr.until,
            "members": gr.members,
            "members_with_jobs": gr.members_with_jobs,
            "members_scored": gr.members_scored,
            "jobs": gr.jobs,
            "scored_jobs": gr.scored_jobs,
            "sites": gr.sites,
            "overall": _spread(gr.overall),
            "dimensions": {d: _spread(s) for d, s in gr.dimensions.items()},
            "issues": [{"dimension": d, "members": n} for d, n in gr.issues],
            "trend": gr.trend,
            "people": [_person(p) for p in gr.people],
            "without_jobs": gr.without_jobs,
        }

    # Research groups only -- the same filter as the Groups page -- busiest
    # first. Averages come from members' measured jobs, never from role
    # groups everyone belongs to.
    pattern = settings.GROUPS_PATTERN or None
    cards = await run_in_threadpool(popmod.group_cards, db_path, days, pattern,
                                    settings.GROUPS_EXCLUDE)
    pop = await _population(days)
    return {
        "groups": [
            {"group": c.group, "members": c.members,
             "members_with_jobs": c.members_with_jobs, "members_scored": c.members_scored,
             "jobs": c.jobs, "scored_jobs": c.scored_jobs, "median_overall": c.median_overall}
            for c in cards
        ],
        "days": days, "since": pop.since, "until": pop.until,
        "people": len(pop.people), "jobs": pop.jobs, "scored_jobs": pop.scored_jobs,
        "pattern": settings.GROUPS_PATTERN, "weights": _weights(),
    }


@router.get("/me")
async def edu_me(days: int = 90, caller: dict = Depends(require_user)):
    """Everything about the person asking, and nobody else.

    The same view `nomad edu me` gives on the command line — both call
    user_insights(), so the two surfaces cannot drift apart. There is no
    username parameter: the caller comes from their session token, so there
    is nothing here to guard and no way to ask about someone else.
    """
    from dataclasses import asdict
    from nomad.edu.insights import user_insights

    from nomad.console.app.services import interactive_me

    username = caller.get("username")
    db = get_combined_db_path()

    def compute():
        cfg = _nomad_config()
        # Scoring a busy person's jobs takes a moment: off the event loop.
        insights = user_insights(db_path=str(db), username=username, days=days, config=cfg)
        # Their RStudio and Jupyter sessions (fix 41): the last week, and tips.
        interactive = interactive_me.summary(db, username,
                                             idle_close_hours=_idle_close_hours(cfg))
        # Their own heavy use of a login node, and the better way (fix 95, nomad 1.38).
        login = _login_node(db, username, cfg)
        return (None if insights is None else asdict(insights)), interactive, login

    # Kept until the next sync (fix 43): the page took seconds on every visit.
    out, interactive, login = await kept(("me", username, days), compute, paths=[db])
    shown = interactive_me.advice(interactive) + _login_advice(login)
    if out is None:
        await advice_log.record(username, "my_activity", shown)
        return {"user": username, "insights": None, "interactive": interactive, "login_node": login,
                "message": "No job history found for this account yet."}
    await advice_log.record(username, "my_activity",
                            advice_log.from_insights(out.get("issues")) + shown)
    return {"user": username, "insights": out, "interactive": interactive, "login_node": login}


def _login_node(db, username: str, cfg: dict) -> dict | None:
    """What a login node's monitoring caught of this person's own work lately
    (nomad.edu.login_node, nomad 1.38): {days, findings, more}; None with an
    older nomad, or when it can't be read (the page goes on without it)."""
    try:
        from nomad.edu import login_node
    except ImportError:
        return None
    try:
        found = login_node.findings(db, username, cfg)
        return login_node.summary(found, login_node.settings(cfg).days)
    except Exception:                    # noqa: BLE001 -- never stops the page
        return None


def _login_advice(login: dict | None) -> list[dict]:
    """The login-node advice shown, for the advice log: one entry per
    finding (its site, its kind, its program)."""
    return [{"site": f.get("site") or "", "dimension": f"login_node:{f.get('kind') or ''}",
             "directive": f.get("program") or ""}
            for f in (login or {}).get("findings") or []]


def _idle_close_hours(cfg: dict) -> float | None:
    """[console.interactive] idle_close_hours: after how long the site's
    interactive servers close an idle notebook, said on My Activity when set."""
    console = cfg.get("console") if isinstance(cfg.get("console"), dict) else {}
    section = console.get("interactive") if isinstance(console.get("interactive"), dict) else {}
    try:
        value = float(section.get("idle_close_hours"))
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


@router.get("/advice-shown", dependencies=[Depends(require_admin)])
async def edu_advice_shown(days: int = Query(90, ge=1, le=3650)):
    """How many people opened their own pages and were shown advice, by week
    and dimension (app.models.advice). Counts only: no names."""
    return await advice_log.summary(days)


@router.get("/insights")
async def edu_insights(user_name: str = None, days: int = 90, session_days: int = 7,
                       caller: dict = Depends(require_user)):
    """Per-user systemic insights (job efficiency + workstation verdict).

    Calls the real nomad.edu.insights.user_insights() for CLI/GUI parity.
    Returns issues ordered with any cluster-promotion verdict first,
    followed by per-dimension job-efficiency issues.
    """
    db_path = str(get_combined_db_path())

    if user_name:
        allowed = await visible_users(caller)
        if allowed is not None and user_name not in allowed:
            raise HTTPException(status_code=403,
                                detail="You can only view your own insights")
        from nomad.edu.insights import user_insights
        # Asked only once allowed; kept until the next sync (fix 43).
        ui = await kept(
            ("insights", user_name, days, session_days),
            lambda: user_insights(db_path=db_path, username=user_name, days=days,
                                  session_days=session_days, config=_nomad_config()),
            paths=[db_path])

        def _issue_to_dict(issue):
            d = {
                "kind": issue.kind,
                "dimension": issue.dimension,
                "dimension_key": issue.dimension_key,
                "severity": issue.severity,
                "trajectory": issue.trajectory,
                "affected_jobs": issue.affected_jobs,
                "total_applicable": issue.total_applicable,
                "affected_ratio": issue.affected_ratio,
                "avg_score": issue.avg_score,
                "rationale": issue.rationale,
                "cluster": issue.cluster,
                "partition": issue.partition,
                # nomad 1.45.0 (fix 111): how the place's measured jobs ended. Advice about
                # size comes from those that completed; a "failed" card where most failed.
                "completed_jobs": getattr(issue, "completed_jobs", None),
                "failed_jobs": getattr(issue, "failed_jobs", None),
                # nomad 1.47.0 (fix 114): the jobs it was found in, newest first (the
                # person's own, whom this caller may see: checked above), and how much
                # the dimension counts in the overall.
                "jobs": getattr(issue, "jobs", None) or [],
                "weight": getattr(issue, "weight", None),
                # Which way the flagged jobs point ("lower": asked for more than they used;
                # "raise": ran short), so the count says what they did (fix 114).
                "direction": getattr(issue, "direction", None) or None,
                "other_direction_jobs": getattr(issue, "other_direction_jobs", None),
            }
            # Dimension issues carry a recommendation; verdicts carry context.
            if issue.kind == "dimension":
                d["directive"] = issue.directive
                d["suggested_display"] = issue.suggested_display
                d["current_display"] = issue.current_display
                d["suggested_value"] = issue.suggested_value
                d["current_value_typical"] = issue.current_value_typical
                d["directive_label"] = issue.directive_label
                d["strategy"] = issue.strategy
                d["suggestion_rationale"] = issue.suggestion_rationale
            if issue.context:
                d["context"] = issue.context
            return d

        issues = [_issue_to_dict(i) for i in ui.issues]
        if user_name == caller.get("username"):
            await advice_log.record(user_name, "recommendations",
                                    advice_log.from_insights(issues))
        return {
            "user": ui.username,
            "job_count": ui.job_count,
            "total_job_count": ui.total_job_count,
            "window_days": ui.window_days,
            "session_count": ui.session_count,
            "session_window_days": ui.session_window_days,
            "overall_score": ui.overall_score,
            "overall_trajectory": ui.overall_trajectory,
            # nomad 1.7.6: measured jobs only, scored as on Trajectory
            "finished_job_count": getattr(ui, "finished_job_count", None),
            "overall_change": getattr(ui, "overall_change", None),
            "dimensions": getattr(ui, "dimensions", None),
            "weights": getattr(ui, "weights", None) or _weights(),
            "has_issues": ui.has_issues,
            "issues": issues,
        }

    # No user specified: list both cluster-job users and workstation-only
    # users (workstation_user_snapshot). A user may appear in either or both.
    # Scores are the same ones Trajectory and Group Reports show.
    # A cluster with no workstations (or a demo) has no such table: asked of
    # the combined database, which the list reads. DISTINCT either way: one
    # row per person, not per job.
    combined = get_combined_db_path()
    has_ws = await query_db(combined, "SELECT 1 FROM sqlite_master WHERE type = 'table' "
                                      "AND name = 'workstation_user_snapshot'")
    workstations = ("    UNION "
                    "    SELECT DISTINCT username as user_name "
                    "    FROM workstation_user_snapshot WHERE uid >= 1000 " if has_ws else "")
    users = await query_db(
        combined,
        "SELECT u.user_name, "
        "       COALESCE(j.job_count, 0) as job_count "
        "FROM ( "
        "    SELECT DISTINCT user_name FROM jobs "
        + workstations +
        ") u "
        "LEFT JOIN ( "
        "    SELECT user_name, COUNT(*) as job_count "
        "    FROM jobs "
        "    WHERE end_time >= strftime('%Y-%m-%dT%H:%M:%S', 'now', '-90 days') "
        "    GROUP BY user_name "
        ") j ON j.user_name = u.user_name"
    )
    pop = await _population(days)
    for u in users:
        person = pop.people.get(u.get("user_name"))
        u["avg_score"] = person.overall if person else None
        # What the person's measured jobs fall short on (below 65, worst
        # first) and where they ran: the page lists those with something to
        # work on first, and filters by site.
        u["needs_work"] = list(person.needs_work) if person else []
        u["sites"] = list(person.sites) if person else []
    # Lowest scores first: the list is for finding who could use help.
    users.sort(key=lambda u: (u["avg_score"] is None,
                              u["avg_score"] if u["avg_score"] is not None else 0,
                              u["user_name"] or ""))
    # Every branch that returns names needs the filter, not just the one
    # that takes a username: omitting the parameter must not be a way round it.
    allowed = await visible_users(caller)
    if allowed is not None:
        users = [u for u in users if u.get("user_name") in allowed]
    return {"users": users, "scoped": allowed is not None, "weights": _weights()}
