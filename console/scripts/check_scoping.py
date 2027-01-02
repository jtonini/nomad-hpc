#!/usr/bin/env python3
"""Check that every route admits exactly the roles it should, and that a
viewer never sees another person.

Against a running Console, this:

1. Lists every route from the application itself -- not from /openapi.json,
   which is off in production -- and matches each against POLICY below. A
   route with no stated policy is a failure: adding a route means deciding
   who may use it.
2. Creates two temporary local accounts, a viewer and an operator, with random
   passwords, and calls every route as nobody, viewer, operator and admin.
   Roles that should be refused must get 401 or 403; roles that should be
   admitted must not. Write routes (POST, PUT, PATCH, DELETE) are called ONLY
   as roles that should be refused, with a minimal valid body and made-up ids,
   so a correct Console changes nothing. If a refusal is missing, the probe may
   do what the route does -- with values named "scopecheck-probe", which are
   removed afterwards -- and the failure is reported.
3. Sweeps every response the viewer received for other people's usernames,
   and probes person-shaped parameters (user_name, job_id) with someone
   else's values.
4. Re-tests earlier fixes: the page catch-all must not serve files outside
   the built frontend, the API docs must stay off, campus sign-in must not
   honour a name sent straight to the Console's port, and the read API must
   not give a viewer a lab they don't lead or a course they don't teach, nor
   let them answer for a course group they aren't a faculty member of.
5. Deletes the temporary accounts and any probe leftovers, even if
   interrupted.

Reasoning about which endpoints name people is not reliable: when this was
first written, three rounds of careful reading still missed four endpoints
and two unguarded branches, and a later audit found a job-id branch that
returned anyone's job. Only sweeps found them. Run this after adding or
changing any route.

Usage, on the host running the Console, with the Console's own Python:
    python scripts/check_scoping.py --backend ~/nomad-hpc-console/backend \\
        [--url http://127.0.0.1:8000] [--admin NAME] [--verbose]

Prompts for the admin's password; nothing is echoed or stored. Exit status
is 0 when every check passes, 1 otherwise.
"""

import argparse
import getpass
import http.client
import json
import re
import secrets
import sys
import urllib.parse
from pathlib import Path

OPEN, LOGIN, OPERATOR, ADMIN = "open", "login", "operator", "admin"
KEY = "key"          # fix 110: a machine's own key only (the training worker): every person refused
ANY = {"GET", "POST", "PUT", "PATCH", "DELETE"}

# Who may use each route. First match wins, so specific rules come first.
# Routes marked LOGIN that return people's data are also scoped to the caller;
# the name sweep and person probes below check that part.
POLICY = [
    ({"POST"}, r"^/api/auth/login$", OPEN),
    ({"GET"}, r"^/api/auth/status$", OPEN),
    # Campus sign-in: no token, but honoured only with the web server's secret
    # (part 4 checks that a name sent without it is refused).
    ({"GET"}, r"^/api/auth/sso/start$", OPEN),
    ({"POST"}, r"^/api/auth/sso/exchange$", OPEN),
    # The demo's sign-in (fix 57): Not Found unless NOMAD_CONSOLE_DEMO and a
    # database `nomad demo --console` made (part 3 checks it is off here).
    ({"POST"}, r"^/api/auth/demo$", OPEN),
    # Inviting someone to set their own password (fix 151): the link's owner,
    # who has no account yet, checks and uses it; only an administrator makes,
    # lists or withdraws one.
    ({"POST"}, r"^/api/auth/invite/(check|accept)$", OPEN),
    (ANY, r"^/api/auth/invites(/\{username\})?$", ADMIN),
    # View as (fix 57): an administrator, read only (part 3 checks both).
    ({"POST"}, r"^/api/auth/view-as$", ADMIN),
    ({"POST"}, r"^/api/auth/view-as/stop$", LOGIN),
    # A staff member who leads a lab, switched to its PI's view of it (fix 67):
    # their own session as a viewer (part 3 checks a viewer is refused).
    ({"POST"}, r"^/api/auth/pi-view$", OPERATOR),
    # Staff seeing the Console as a lower role sees it (fix 119): their own
    # session as that role (part 3 checks a viewer is refused, and that an
    # administrator's viewer view is refused staff pages and ends for good).
    ({"POST"}, r"^/api/auth/role-view$", OPERATOR),
    # A hub's /demo (nomad 1.87.0, [console.demo]): whether the sign-in page
    # offers it (yes or no, from the caller's address); the visitor's own demo
    # of made-up people, from campus addresses only, and leaving it. Nothing
    # of the Console's own is reached (part 3 sees no names there).
    ({"GET"}, r"^/api/auth/demo-offer$", OPEN),
    (ANY, r"^/demo(/_end|/\{path\})?$", OPEN),
    # The institution's name and logo for the sign-in page ([console.branding]).
    ({"GET"}, r"^/api/branding(/logo)?$", OPEN),
    # The page off-campus visitors see instead, built for IT to serve.
    ({"GET"}, r"^/api/branding/offcampus$", ADMIN),
    # The read API: the caller's own work, the labs they lead (part 4 checks
    # that another lab is refused), every site's aggregates, the courses
    # they teach (part 4 checks that another course is refused), and what
    # the machines they see named are (fix 65).
    ({"GET"}, r"^/api/v1/(me|lab|sites|course|machines)$", LOGIN),
    # One node over a window (fix 101): machine readings for anyone signed in;
    # the jobs on it, the caller's own (staff: everyone's), the rest counted.
    ({"GET"}, r"^/api/v1/node$", LOGIN),
    # A faculty member says whether they teach a course: only for themselves,
    # only for their course groups (part 4 checks that a viewer is refused).
    ({"POST"}, r"^/api/v1/course/answer$", LOGIN),
    # A lab's research assistants (fix 59): its PI or an administrator only
    # (part 4 checks that a viewer who leads no lab and an operator are refused).
    ({"POST"}, r"^/api/v1/lab/assistant$", LOGIN),
    # A lab's share of the clusters (fix 83): the labs the caller leads; staff
    # name one (part 4 checks that another lab is refused).
    ({"GET"}, r"^/api/v1/lab/share$", LOGIN),
    # The lab membership check (fix 89): the labs the caller leads (staff: any);
    # answers by the lab's PI or an administrator; staff's to-do for staff (part 4
    # checks that another lab is refused, a viewer and an operator can't answer,
    # and a viewer gets no to-do).
    ({"GET"}, r"^/api/v1/lab/check$", LOGIN),
    ({"POST"}, r"^/api/v1/lab/check/(answer|answers|submit)$", LOGIN),
    ({"GET"}, r"^/api/v1/lab/check/todo$", OPERATOR),
    ({"POST"}, r"^/api/v1/lab/check/done$", OPERATOR),
    # PIs' names in the emails (fix 147): seen by staff; written to nomad.toml by
    # an administrator only (the matrix checks an operator is refused).
    ({"GET"}, r"^/api/v1/lab/check/names$", OPERATOR),
    ({"POST"}, r"^/api/v1/lab/check/name$", ADMIN),
    # Account requests (fix 102): a lab's requests to its PI (staff: any); the
    # check against the directory, a request and a withdrawal by the lab's PI
    # alone (the route refuses anyone else); every lab's, and closing, for staff.
    ({"GET"}, r"^/api/v1/lab/accounts$", LOGIN),
    ({"POST"}, r"^/api/v1/lab/accounts/(check|request|withdraw)$", LOGIN),
    # nomad 1.76.0: people ask for their own account (anyone signed in); the lab's PI decides
    ({"GET"}, r"^/api/v1/lab/accounts/(mine|labs)$", LOGIN),
    ({"POST"}, r"^/api/v1/lab/accounts/ask(/withdraw|/decide)?$", LOGIN),
    ({"GET"}, r"^/api/v1/lab/accounts/all$", OPERATOR),
    ({"POST"}, r"^/api/v1/lab/accounts/close$", OPERATOR),
    ({"GET"}, r"^/api/v1/lab/accounts/report(\.csv)?$", OPERATOR),     # fix 108: names people (the CSV)
    ({"GET", "POST"}, r"^/api/diagnostics/cold-data(/.*)?$", OPERATOR),  # fix 109: names people and their data
    ({"GET"}, r"^/api/diagnostics/storage-use/backups$", OPERATOR),  # 1.79.0: backups another tool makes, by person
    ({"GET"}, r"^/api/licenses$", OPERATOR),  # fix 137: where license files are, who renews them
    # Fix 110: training the model. Its status for operators; asking and cancelling for
    # administrators; the worker's routes with its key only (no one signed in).
    ({"POST"}, r"^/api/ml/worker/", KEY),
    ({"GET"}, r"^/api/ml/status$", OPERATOR),
    ({"POST"}, r"^/api/ml/(train|cancel)$", ADMIN),
    ({"GET"}, r"^/(api/)?health$", OPEN),
    ({"GET"}, r"^/api/auth/me$", LOGIN),
    # A session kept going while it is used, and ended (fix 77).
    ({"POST"}, r"^/api/auth/(refresh|logout)$", LOGIN),
    # Saying it is you again, before saving a script on a cluster (fix 78).
    ({"POST"}, r"^/api/auth/confirm$", LOGIN),
    ({"POST"}, r"^/api/auth/change-password$", LOGIN),
    (ANY, r"^/api/auth/users", ADMIN),
    ({"GET"}, r"^/api/clusters/(active|available)$", LOGIN),   # reduced to a name
    (ANY, r"^/api/clusters/", ADMIN),
    # Starts nomad commands on the hub and its sites (nomad's catalog).
    (ANY, r"^/api/actions(/|$)", ADMIN),
    # The condo reports' settings (report.toml), previews and review sends.
    (ANY, r"^/api/condos(/|$)", ADMIN),
    # Admin > Shell (nomad 1.69.0): a terminal on a machine as its admin account.
    (ANY, r"^/api/admin/shell(/|$)", ADMIN),
    (ANY, r"^/api/admin/runs(/|$)", ADMIN),         # nomad 1.77.0: buttons that run a site's commands
    # Storage use (fix 49): the caller's own, and their labs' members' (a
    # viewer leading no lab gets nothing; user_name must be theirs or a
    # member's). Diagnostics > Storage's storage-use routes fall under the
    # diagnostics rule below: a PI is admitted for their own labs' servers.
    ({"GET"}, r"^/api/storage/(me|lab|lab/folders|lab/cleanup|person)$", LOGIN),
    # nomad 1.90.0: the same folders in more than one place: the caller's own
    # places (no name), their labs' people's (theirs alone); every one, with
    # whose, for staff (the route refuses anyone else).
    ({"GET"}, r"^/api/storage/(me|lab)/copies$", LOGIN),
    ({"GET"}, r"^/api/diagnostics/storage-use/copies$", OPERATOR),
    # nomad 1.88.0: the folders a lab's NAS copies, picked by its PI: each
    # machine's gate answers as the caller, for the copies they lead alone
    # (anyone else, staff included, gets none; a View as is asked nothing).
    ({"GET"}, r"^/api/storage/lab/nas-copies$", LOGIN),
    ({"POST"}, r"^/api/storage/lab/nas-copies/choose$", LOGIN),
    # nomad 1.99.0: Set aside, for a lab's PI and research assistants, on the
    # copies they lead alone (each gate checks it, as the PI; staff get none).
    ({"GET"}, r"^/api/storage/lab/nas-copies/set-aside$", LOGIN),
    ({"POST"}, r"^/api/storage/lab/nas-copies/set-aside(/put-back|/empty)?$", LOGIN),
    # nomad 1.100.0: Bring it back, for the same people on the same copies.
    ({"GET"}, r"^/api/storage/lab/nas-copies/bring-back$", LOGIN),
    ({"POST"}, r"^/api/storage/lab/nas-copies/bring-back(/cancel)?$", LOGIN),
    # Home (fix 54): the caller's own jobs only, no parameter. Search: what
    # the caller may see (part 3 searches others' names and job numbers).
    ({"GET"}, r"^/api/(home|search)$", LOGIN),
    # Fix 97: the caller's own jobs now, asked of each cluster's gate as them
    # (no parameter names anyone; a View as or a Console account gets nothing).
    ({"GET"}, r"^/api/home/live$", LOGIN),
    # Fix 133: whether the caller has an account on each cluster, and how to
    # get one (their own only: no parameter names anyone).
    ({"GET"}, r"^/api/home/accounts$", LOGIN),
    # nomad 1.82.0: counts for the menu's signs, the caller's own (no parameter,
    # no name in the answer); staff's counts only for staff.
    ({"GET"}, r"^/api/home/signs$", LOGIN),
    # Ask for help (fix 134): each person's own requests; staff answer them. A request the
    # caller may not see is answered as one that doesn't exist.
    ({"GET"}, r"^/api/help/(config|context|mine)$", LOGIN),
    ({"GET"}, r"^/api/help/all$", OPERATOR),
    ({"POST"}, r"^/api/help$", LOGIN),
    ({"GET"}, r"^/api/help/\{number\}$", LOGIN),
    ({"POST"}, r"^/api/help/\{number\}/(say|state)$", LOGIN),
    # My files (fix 135): each person's own files, as them, through the cluster's gate. The download
    # link is good once, for a minute, for the person who asked for it: the link is the sign-in.
    ({"GET"}, r"^/api/files/(config|start|ls|put-status)$", LOGIN),
    ({"POST"}, r"^/api/files/(mkdir|put|put-cancel|download)$", LOGIN),
    ({"GET"}, r"^/api/files/download/\{tid\}$", OPEN),
    # Copying between machines (fix 139): each person's own copies, done as them on both machines.
    ({"GET"}, r"^/api/files/copies$", LOGIN),
    ({"POST"}, r"^/api/files/(copy|copies/\{cid\}/(cancel|again))$", LOGIN),
    # Jobs running and waiting now (fix 67): the caller's, their labs'
    # members', staff everyone's (part 3 asks for someone else's).
    ({"GET"}, r"^/api/jobs/now$", LOGIN),
    # A job's page (fix 56): scoped as Explain; part 3 asks for someone
    # else's job by number and site.
    ({"GET"}, r"^/api/job$", LOGIN),
    # Fix 93: what is in maintenance, until when and why (who declared it: staff only).
    ({"GET"}, r"^/api/maintenance$", LOGIN),
    # Fix 96: the caller's own choice about the weekly email (no parameter names anyone;
    # a change is refused under View as).
    ({"GET", "PUT"}, r"^/api/notices/me$", LOGIN),
    # Fix 99: the corridor display. Its screen reads it with the display's own key
    # (X-Display-Key, while [console.display] enabled is true); signed in, administrators only.
    ({"GET"}, r"^/api/display$", ADMIN),
    # Fix 103: what the screen shows when a node or a partition on it is touched (the same reader).
    ({"GET"}, r"^/api/display/more$", ADMIN),
    # Submit a job (fix 75): always as the caller (no parameter names anyone);
    # only accounts signed in through the campus directory or SSO act on a
    # cluster, so this check's local accounts are refused before anything is sent.
    ({"GET"}, r"^/api/submit/clusters$", LOGIN),
    ({"GET"}, r"^/api/submit/open$", LOGIN),             # fix 122: whether Submit is open to the caller
    ({"POST"}, r"^/api/submit/ask$", LOGIN),
    ({"GET"}, r"^/api/submit/ask/[^/]+$", LOGIN),
    ({"GET"}, r"^/api/submit/templates$", LOGIN),        # fix 81: a site's templates (no one's data)
    ({"POST"}, r"^/api/submit/make$", LOGIN),            # fix 81: a script's text, for the caller
    ({"GET"}, r"^/api/submit/machine-runs$", LOGIN),     # fix 148: the caller's own jobs on lab machines
    ({"GET"}, r"^/api/activity/$", LOGIN),                     # own entries only
    ({"GET"}, r"^/api/activity/stats$", OPERATOR),
    ({"GET"}, r"^/api/edu/reports$", OPERATOR),
    ({"GET"}, r"^/api/edu/advice-shown$", ADMIN),
    ({"GET"}, r"^/api/edu/(explain|insights|me|trajectory)$", LOGIN),
    ({"GET"}, r"^/api/issue/config$", LOGIN),
    ({"POST"}, r"^/api/issue/support$", LOGIN),
    ({"GET"}, r"^/api/issue/info$", OPERATOR),
    (ANY, r"^/api/issue/(search|submit)$", ADMIN),
    # A node's panel on Nodes (fix 120), for everyone: other people's jobs
    # there as other people's (part 3 opens busy nodes' as the viewer).
    ({"GET"}, r"^/api/nodes/detail$", LOGIN),
    # Each lab's term report (fix 126): a PI's own labs' (part 3 checks the viewer,
    # who leads none, gets none), staff any lab's and the summary.
    ({"GET"}, r"^/api/lab-reports/(labs|report)$", LOGIN),
    # Research computing's policies (fix 129), for everyone; only the files
    # nomad.toml lists, by id (part 3 checks the viewer isn't told where a
    # file is; part 4 that no path is taken from the request).
    ({"GET"}, r"^/api/policies(/\{pid\})?$", LOGIN),
    # nomad's own databases at every site (fix 143): paths and machines, staff only.
    ({"GET"}, r"^/api/infrastructure/databases$", OPERATOR),
    ({"GET"}, r"^/api/(dashboard|infrastructure|nodes|reference)/", LOGIN),
    # What the caller may diagnose: counts and their own labs' names only.
    ({"GET"}, r"^/api/diagnostics/scope$", LOGIN),
    # The rest of Diagnostics is for operators. A PI is also admitted to
    # diagnostics/storage and diagnostics/workstation for their own lab's
    # machines; the temporary viewer here leads no lab, so it is refused.
    (ANY, r"^/api/(alerts|cloud|cloud-analytics|diagnostics|dynamics|groups|insights"
          r"|interactive|network|predict|project-health|readiness)/", OPERATOR),
    (ANY, r"^/api/watch(/|$)", OPERATOR),
]

LEVEL = {OPEN: 0, LOGIN: 1, OPERATOR: 2, ADMIN: 3, KEY: 4}
# WebSocket routes, which the schema doesn't list: each must be named here,
# and part 5 checks each refuses a connection from another site's page, and
# every caller but an administrator with the one-time ticket their password
# gave.
WS_POLICY = {"/api/admin/shell/ws": ADMIN}

RANK = {None: 0, "viewer": 1, "operator": 2, "admin": 3}
TEMP = {"viewer": "scopecheck-viewer", "operator": "scopecheck-operator"}
PROBE = "scopecheck-probe"
SPA_CATCH_ALL = "/{full_path:path}"
# Values that are also ordinary words in responses ("role": "admin").
NOT_NAMES = {"admin", "operator", "viewer", "local", "unknown", "none", ""}
REFUSED = (401, 403)


def policy_for(method, path):
    for methods, pattern, level in POLICY:
        if method in methods and re.search(pattern, path):
            return level
    return None


# ── HTTP ──

class Client:
    def __init__(self, base):
        u = urllib.parse.urlsplit(base)
        self.host, self.port = u.hostname, u.port or 80

    # Sessions last 30 minutes unless used (Console fix 77): a token this
    # check holds is renewed once it is 10 minutes old, and the renewed one
    # used for it from then on (a token ended on purpose stays ended).
    RENEW_AFTER = 600

    def _current(self, token):
        renewed = self.__dict__.setdefault("_renewed", {})
        seen = set()
        while token in renewed and token not in seen:
            seen.add(token)
            token = renewed[token]
        try:
            p = token.split(".")[1]
            iat = json.loads(__import__("base64").urlsafe_b64decode(p + "=" * (-len(p) % 4))).get("iat") or 0
        except (IndexError, ValueError, AttributeError):
            return token
        if __import__("time").time() - iat < self.RENEW_AFTER:
            return token
        code, text, _ = self._send("POST", "/api/auth/refresh", token, None, None, None)
        try:
            fresh = json.loads(text).get("token") if code == 200 else None
        except ValueError:
            fresh = None
        if fresh:
            renewed[token] = fresh
            return fresh
        return token

    def call(self, method, path, token=None, body=None, extra=None, want=None):
        """(status, text, content_type), or the response header ``want`` in
        place of content_type. Sends the path exactly as given."""
        if token:
            token = self._current(token)
        return self._send(method, path, token, body, extra, want)

    def _send(self, method, path, token, body, extra, want):
        conn = http.client.HTTPConnection(self.host, self.port, timeout=180)
        headers = {"Content-Type": "application/json", **(extra or {})}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        data = json.dumps(body).encode() if body is not None else None
        try:
            conn.request(method, path, body=data, headers=headers)
            r = conn.getresponse()
            return r.status, r.read().decode(errors="replace"), r.getheader(want or "Content-Type", "")
        except OSError as exc:
            print(f"cannot reach {self.host}:{self.port}: {exc}", file=sys.stderr)
            raise SystemExit(1)
        finally:
            conn.close()

    def json(self, method, path, token=None, body=None):
        code, text, _ = self.call(method, path, token, body)
        try:
            return code, json.loads(text)
        except ValueError:
            return code, None


# ── Routes, from the application itself ──

def load_routes(backend):
    """Every route, as (method, path), from the application itself.

    The list comes from nomad.console.app.openapi(), which is generated even when
    /openapi.json is not served, and has full prefixed paths on every FastAPI
    version -- unlike app.routes, which newer versions nest inside
    included-router objects. A route declared with include_in_schema=False
    would be missing from it, so where app.routes is still flat, anything
    there but not in the schema is reported.
    """
    sys.path.insert(0, str(Path(backend).expanduser()))
    from fastapi.routing import APIRoute
    from nomad.console.app.main import app
    spec = app.openapi()
    routes = set()
    for path, ops in spec.get("paths", {}).items():
        if path.startswith("/{full_path"):
            continue                              # the page catch-all; tested in part 4
        for method in ops:
            if method.upper() in ANY:
                routes.add((method.upper(), path))
    flat = [r for r in app.routes if isinstance(r, APIRoute)]
    def schema_form(path):                        # "{p:path}" is written "{p}" in the schema
        return re.sub(r"\{(\w+):\w+\}", r"{\1}", path)
    hidden = sorted({(m, schema_form(r.path)) for r in flat for m in r.methods - {"HEAD", "OPTIONS"}
                     if r.path != SPA_CATCH_ALL} - routes)
    # Newer FastAPI keeps each router's routes inside an included-router
    # object, so only routes declared on the app itself are listed flat.
    cross_checked = not any(hasattr(r, "original_router") for r in app.routes)
    return sorted(routes, key=lambda x: (x[1], x[0])), spec, hidden, cross_checked


def load_ws_routes():
    """Every WebSocket route's full path, from the application itself."""
    from starlette.routing import WebSocketRoute
    from nomad.console.app.main import app
    out = set()

    def walk(routes, prefix=""):
        for r in routes:
            if isinstance(r, WebSocketRoute):
                out.add(prefix + r.path)
            sub = getattr(r, "original_router", None)            # newer FastAPI: included routers nest
            if sub is not None:
                walk(sub.routes, prefix + (getattr(getattr(r, "include_context", None), "prefix", "") or ""))
    walk(app.routes)
    return sorted(out)


def ws_try(host, port, path, origin, hello=None):
    """A WebSocket handshake (standard library only): (the handshake's HTTP
    status, the first message the Console sends after ``hello``, or None)."""
    import base64
    import os
    import socket
    s = socket.create_connection((host, port), timeout=30)
    try:
        key = base64.b64encode(os.urandom(16)).decode()
        lines = [f"GET {path} HTTP/1.1", f"Host: {host}:{port}", "Upgrade: websocket", "Connection: Upgrade",
                 f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"]
        if origin:
            lines.append(f"Origin: {origin}")
        s.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
        try:
            status = int(buf.split(b" ", 2)[1])
        except (IndexError, ValueError):
            return 0, None
        buf = buf.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in buf else b""
        if status != 101 or hello is None:
            return status, None
        payload = json.dumps(hello).encode()
        mask = os.urandom(4)
        frame = bytearray([0x81])
        if len(payload) < 126:
            frame.append(0x80 | len(payload))
        else:
            frame.append(0x80 | 126)
            frame += len(payload).to_bytes(2, "big")
        frame += mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        s.sendall(bytes(frame))

        def need(n):
            nonlocal buf
            while len(buf) < n:
                chunk = s.recv(4096)
                if not chunk:
                    raise EOFError
                buf += chunk
            got, buf = buf[:n], buf[n:]
            return got
        try:
            b1, b2 = need(2)
            n = b2 & 0x7F
            if n == 126:
                n = int.from_bytes(need(2), "big")
            elif n == 127:
                n = int.from_bytes(need(8), "big")
            data = need(n)
        except (EOFError, OSError):
            return status, None
        if b1 & 0x0F == 1:
            return status, data.decode(errors="replace")
        if b1 & 0x0F == 8:
            return status, f"(closed {int.from_bytes(data[:2], 'big') if len(data) >= 2 else ''})"
        return status, "(binary)"
    finally:
        s.close()


def example(schema, spec, name=""):
    """A minimal value that satisfies a JSON schema, for probe bodies."""
    if "$ref" in schema:
        return example(spec["components"]["schemas"][schema["$ref"].split("/")[-1]], spec, name)
    for key in ("anyOf", "oneOf", "allOf"):
        if key in schema:
            for sub in schema[key]:
                if sub.get("type") != "null":
                    return example(sub, spec, name)
    if "enum" in schema:
        return schema["enum"][0]
    t = schema.get("type")
    if t == "object":
        required = schema.get("required", [])
        return {k: example(v, spec, k) for k, v in schema.get("properties", {}).items() if k in required}
    if t == "array":
        return []
    if t in ("integer", "number"):
        return max(1, schema.get("minimum", 1))
    if t == "boolean":
        return False
    if "password" in name:
        return PROBE + "-" + "x" * 16
    if name == "role":
        return "viewer"
    if name == "command":
        return "uptime"
    return PROBE


def request_for(method, path, spec, extra_query=None, me=None):
    """Path with made-up ids and required query values, plus a probe body.
    A required person parameter (user_name) is the caller's own name, me,
    when there is one: a route that admits anyone for themselves is tested
    on that, and part 3 asks it for someone else's."""
    op = spec.get("paths", {}).get(path, {}).get(method.lower(), {})
    filled = re.sub(r"\{[^}]+\}", PROBE, path)
    query = {}
    for p in op.get("parameters", []):
        if p.get("in") == "query" and p.get("required"):
            if me and "user" in p["name"]:
                query[p["name"]] = me
            else:
                query[p["name"]] = example(p.get("schema", {}), spec, p["name"])
    query.update(extra_query or {})
    if query:
        filled += "?" + urllib.parse.urlencode(query)
    body = None
    content = op.get("requestBody", {}).get("content", {}).get("application/json")
    if content:
        body = example(content.get("schema", {}), spec)
    elif method != "GET":
        body = {}
    return filled, body


def query_params(path, spec):
    op = spec.get("paths", {}).get(path, {}).get("get", {})
    return [p["name"] for p in op.get("parameters", []) if p.get("in") == "query"]


def walk(obj):
    if isinstance(obj, dict):
        yield obj
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


def names_in(obj):
    out = set()
    for d in walk(obj):
        for k in ("user_name", "username", "user"):
            if isinstance(d.get(k), str):
                out.add(d[k])
    return out


# ── The check ──

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--backend", default="~/nomad-hpc-console/backend",
                    help="the Console's backend directory, to list its routes")
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--admin", default=None, help="admin username (default: prompt)")
    ap.add_argument("--verbose", action="store_true", help="print every call, not only problems")
    ap.add_argument("--demo", action="store_true",
                    help="this is a demo Console (nomad demo --console): its password-less sign-in is expected")
    args = ap.parse_args()

    routes, spec, hidden, cross_checked = load_routes(args.backend)
    c = Client(args.url)
    failures, warnings = [], []

    def fail(msg):
        failures.append(msg)
        print("  FAIL " + msg)

    def warn(msg):
        warnings.append(msg)
        print("  note " + msg)

    # 1. Every route has a stated policy.
    print(f"1. policy: {len(routes)} routes")
    unstated = [(m, p) for m, p in routes if policy_for(m, p) is None]
    for m, p in unstated:
        fail(f"{m} {p} has no stated policy -- decide who may use it and add it to POLICY")
    for m, p in hidden:
        fail(f"{m} {p} is hidden from the schema, so this check cannot see it -- include it or justify it")
    ws_routes = load_ws_routes()
    for p in ws_routes:
        if p not in WS_POLICY:
            fail(f"WebSocket {p} has no stated policy -- decide who may use it and add it to WS_POLICY")
    if not cross_checked:
        warn("this FastAPI version nests routes, so routes hidden from the schema could not be cross-checked")

    # Accounts.
    admin_user = args.admin or input("admin username: ")
    admin_pw = getpass.getpass(f"password for {admin_user}: ")
    code, data = c.json("POST", "/api/auth/login", body={"username": admin_user, "password": admin_pw})
    del admin_pw
    if code != 200 or not data or data.get("user", {}).get("role") != "admin":
        print(f"admin login failed or not an admin ({code})", file=sys.stderr)
        return 1
    admin = data["token"]

    def cleanup():
        for name in list(TEMP.values()) + [PROBE]:
            c.call("DELETE", f"/api/auth/users/{name}", admin)
        code, data = c.json("GET", "/api/clusters/", admin)
        for cl in (data or {}).get("clusters", []):
            if cl.get("name") == PROBE or cl.get("hostname") == PROBE:
                c.call("DELETE", f"/api/clusters/{cl['id']}", admin)

    cleanup()                                   # leftovers from an interrupted run
    tokens = {None: None, "admin": admin}
    passwords = {}
    try:
        for role, name in TEMP.items():
            pw = passwords[role] = secrets.token_urlsafe(24)
            code, _, _ = c.call("POST", "/api/auth/users", admin, {"username": name, "password": pw, "role": role})
            if code != 200:
                print(f"could not create {name} ({code})", file=sys.stderr)
                return 1
            code, data = c.json("POST", "/api/auth/login", body={"username": name, "password": pw})
            if code != 200:
                print(f"could not log in as {name} ({code})", file=sys.stderr)
                return 1
            tokens[role] = data["token"]

        # 2. Role matrix.
        print("\n2. role matrix: nobody, viewer, operator, admin")
        own = {None: None, "admin": admin_user, **TEMP}
        viewer_bodies = {}
        server_errors = []
        for method, path in routes:
            level = policy_for(method, path)
            if level is None:
                continue
            for role in (None, "viewer", "operator", "admin"):
                allowed = RANK[role] >= LEVEL[level]
                if method != "GET" and allowed:
                    continue                   # never perform a write for real
                url, body = request_for(method, path, spec, me=own[role])
                code, text, _ = c.call(method, url, tokens[role], body if method != "GET" else None)
                who = role or "nobody"
                if args.verbose:
                    print(f"     {code} {who:8} {method:6} {url}")
                if allowed and code in REFUSED:
                    fail(f"{who} refused ({code}) at {method} {path}, which should admit {level}")
                elif not allowed and code not in REFUSED:
                    if code == 422:
                        warn(f"{who} at {method} {path}: 422 before any refusal -- the probe body did not "
                             f"reach the access check, so this route was not tested")
                    else:
                        fail(f"{who} NOT refused ({code}) at {method} {path}, which is {level}-only")
                if allowed and code >= 500:
                    server_errors.append(f"{method} {path} -> {code} for {who}")
                if role == "viewer" and allowed and method == "GET" and "{" not in path:
                    viewer_bodies[path] = (code, text)
        for e in sorted(set(server_errors)):
            warn(f"server error (not an access problem): {e}")

        # Names to look for: everyone the admin can see, minus the temporary accounts.
        names = set()
        # /api/nodes/: who has the data on each node's local disk (fix 38).
        for path in ("/api/edu/insights", "/api/activity/?limit=500", "/api/edu/explain?limit=200",
                     "/api/nodes/"):
            _, data = c.json("GET", path, admin)
            names |= names_in(data)
        names = {n for n in names - set(TEMP.values()) if n.lower() not in NOT_NAMES}
        names.add(admin_user)

        # 3. Name sweep and person probes.
        print(f"\n3. viewer name sweep: {len(viewer_bodies)} responses against {len(names)} usernames")
        for path, (code, text) in sorted(viewer_bodies.items()):
            found = sorted(n for n in names if re.search(rf'"{re.escape(n)}"', text))
            if found and args.demo and path == "/api/auth/status":
                warn(f"the sign-in page names the demo's people: {found[:6]}")   # --demo: its picker
                continue
            if found:
                fail(f"viewer sees other people at GET {path} ({code}): {found[:6]}")

        # Search (fix 54): a viewer searching for other people's names and for
        # job numbers finds none of them.
        asks = sorted({n[:3] for n in names if len(n) >= 3})[:40] + [str(d) * 2 for d in range(1, 10)]
        for qtext in asks:
            code, text, _ = c.call("GET", "/api/search?q=" + urllib.parse.quote(qtext), tokens["viewer"])
            try:                    # the answer repeats what was asked: not a finding
                body = json.loads(text)
                body.pop("q", None)
                text = json.dumps(body)
            except (ValueError, AttributeError):
                pass
            found = sorted(n for n in names if re.search(rf'"{re.escape(n)}"', text))
            if code == 200 and found:
                fail(f"viewer finds other people searching {qtext!r}: {found[:6]}")
        print(f"   search: {len(asks)} searches as the viewer")

        # A job's page (fix 56): someone else's job is not found for the
        # viewer: ended ones (the Explain list), running and waiting ones (the
        # Dashboard's), by number and site, with the submit time as links
        # carry it, and by number alone.
        _, listed = c.json("GET", "/api/edu/explain?limit=200", admin)
        pool = list((listed or {}).get("jobs", []))
        for st in ("RUNNING", "PENDING"):
            _, now_ = c.json("GET", f"/api/dashboard/jobs?state={st}&limit=5", admin)
            for j in (now_ or {}).get("jobs", []):
                pool.append(dict(j, site=j.get("site") or j.get("source_site") or j.get("cluster")))
        theirs = [j for j in pool if j.get("user_name") not in (None, TEMP["viewer"])]
        theirs = theirs[:10] + [j for j in theirs[10:] if j.get("state") in ("RUNNING", "PENDING")][:10]
        asked = 0
        for j in theirs:
            ways = [(("job_id", j.get("job_id")), ("site", j.get("site")), ("submit_time", j.get("submit_time"))),
                    (("job_id", j.get("job_id")),)]
            for way in ways:
                q = urllib.parse.urlencode({k: v for k, v in way if v})
                code, text, _ = c.call("GET", "/api/job?" + q, tokens["viewer"])
                asked += 1
                if code == 200:
                    fail(f"viewer gets someone else's job at /api/job?{q}")
                elif code not in (403, 404):
                    warn(f"GET /api/job?{q} answered {code} for the viewer: not probed")
        if not theirs:
            warn("GET /api/job: no one else's job found to probe with")
        print(f"   job page: {asked} asks for {len(theirs)} of others' jobs as the viewer")

        # A node's panel (fix 120): everyone opens it; the viewer gets other
        # people's running jobs as Slurm's squeue shows anyone (fix 123: the
        # job, person and name), never what they use, and their ended jobs
        # unnamed. Busy nodes, where people's jobs are.
        squeue = {"site", "partition", "req_cpus", "req_mem_mb", "req_gpus", "start_time", "req_time_seconds",
                  "nodes", "job_id", "user_name", "job_name", "state", "submit_time", "other"}
        _, listed = c.json("GET", "/api/nodes/", admin)
        busy = [(n.get("name"), cl.get("cluster")) for cl in (listed or {}).get("clusters", [])
                for n in cl.get("nodes", []) if (n.get("cpu_alloc_percent") or 0) > 0][:8]
        there, leaks = 0, 0
        for node, cluster in busy:
            q = urllib.parse.urlencode({"node_name": node or "", "cluster": cluster or ""})
            _, full = c.json("GET", "/api/nodes/detail?" + q, admin)
            d = (full or {}).get("diag") or {}
            there += len(d.get("running_jobs") or []) + len(d.get("recent_jobs") or [])
            code, text, _ = c.call("GET", "/api/nodes/detail?" + q, tokens["viewer"])
            if code != 200:
                fail(f"the viewer can't open {node}'s panel ({code})")
                continue
            # Everyone the admin sees there too (the sweep's names come from other pages).
            here = (names | names_in(full)) - set(TEMP.values())
            try:
                seen = json.loads(text).get("diag") or {}
            except ValueError:
                seen = {}
            ended = json.dumps(seen.get("recent_jobs") or [])
            found = [n for n in here if n.lower() not in NOT_NAMES and re.search(rf'"{re.escape(n)}"', ended)]
            more = sorted({k for j in seen.get("running_jobs") or [] if j.get("other") for k in j} - squeue)
            if found or more:
                leaks += 1
                fail(f"the viewer sees {len(found)} other people by name among {node}'s ended jobs"
                     + (f", and of other people's running jobs: {', '.join(more)}" if more else ""))
        print(f"   node panel: {len(busy)} busy nodes opened as the viewer ({there} jobs there), "
              + (f"more than squeue shows in {leaks}" if leaks
                 else "running jobs as squeue shows them, ended ones unnamed"))

        # Each lab's term report (fix 126): a PI opens the labs they lead; the
        # viewer, who leads none, is offered none and refused each lab's (a
        # few of them) and the summary. Counts only: no lab is named here.
        code, offered = c.json("GET", "/api/lab-reports/labs", admin)
        if code != 200 or not (offered or {}).get("available"):
            print("   lab reports: not set up here (nomad 1.48.0 and report.toml), not probed")
        else:
            groups = [x.get("group") for x in offered.get("labs", []) if x.get("group")][:5]
            refused = 0
            for g in groups:
                code, _, _ = c.call("GET", "/api/lab-reports/report?" + urllib.parse.urlencode({"lab": g}),
                                    tokens["viewer"])
                if code in REFUSED:
                    refused += 1
                else:
                    fail(f"the viewer got a lab's term report ({code})")
            code, _, _ = c.call("GET", "/api/lab-reports/report?summary=true", tokens["viewer"])
            if code not in REFUSED:
                fail(f"the viewer got the summary of every lab's term report ({code})")
            _, mine = c.json("GET", "/api/lab-reports/labs", tokens["viewer"])
            if (mine or {}).get("labs"):
                fail("the viewer is offered labs' term reports")
            print(f"   lab reports: the viewer is offered none, and refused {refused} of {len(groups)} labs' "
                  "and the summary")

        # Research computing's policies (fix 129): the list for everyone;
        # where each file is and why one doesn't show, for staff only.
        code, mine = c.json("GET", "/api/policies", tokens["viewer"])
        if code != 200:
            fail(f"the viewer can't read the list of policies ({code})")
        elif not (mine or {}).get("available"):
            print("   policies: not set up here (nomad 1.48.3), not probed")
        else:
            rows = mine.get("policies") or []
            told = sorted({k for r in rows for k in r} & {"file", "problem"}) + (
                ["problems"] if "problems" in mine else [])
            if told:
                fail(f"the viewer is told the policies' {', '.join(told)}")
            print(f"   policies: {len(rows)} listed for the viewer, without a file's place or problem")

        # The menu's signs (nomad 1.82.0): counts only, and staff's (alerts, the
        # watch, licences, everyone's help requests) never for a viewer.
        code, mine = c.json("GET", "/api/home/signs", tokens["viewer"])
        if code == 404:
            print("   menu signs: not in this Console (before nomad 1.82.0), not probed")
        elif code != 200:
            fail(f"the viewer can't read their menu's signs ({code})")
        else:
            got = (mine or {}).get("signs") or {}
            theirs = sorted(set(got) & {"alerts", "watch", "licenses"})
            if theirs or "waiting" in (got.get("help") or {}):
                fail(f"the viewer's menu shows staff's signs: {', '.join(theirs) or 'help waiting'}")
            words = [v for counts in got.values() for v in (counts or {}).values() if not isinstance(v, int)]
            if words:
                fail("the viewer's menu signs carry more than counts")
            print(f"   menu signs: {len(got)} for the viewer, counts only, none of staff's")

        # View as and the demo's sign-in (fix 57).
        code, _, _ = c.call("POST", "/api/auth/view-as", tokens["viewer"], {"username": TEMP["operator"]})
        if code != 403:
            fail(f"a viewer can start View as ({code})")
        # Someone nomad doesn't know (fix 60: View as reaches people who
        # haven't signed in, but only people nomad knows).
        code, _, _ = c.call("POST", "/api/auth/view-as", admin, {"username": PROBE})
        if code != 404:
            fail(f"View as started for a name nomad doesn't know ({code})")
        # As a lab's PI (fix 67): only someone who leads one, and a PI view
        # only for staff.
        code, _, _ = c.call("POST", "/api/auth/view-as", admin, {"username": TEMP["viewer"], "as_pi": True})
        if code != 400:
            fail(f"View as a PI started for someone who leads no lab ({code})")
        code, _, _ = c.call("POST", "/api/auth/pi-view", tokens["viewer"])
        if code != 403:
            fail(f"a viewer can start a PI view ({code})")
        # A role's view (fix 119): staff only, a role below their own, as themselves.
        code, _, _ = c.call("POST", "/api/auth/role-view", tokens["viewer"], {"role": "viewer"})
        if code != 403:
            fail(f"a viewer can start a role view ({code})")
        code, _, _ = c.call("POST", "/api/auth/role-view", admin, {"role": "admin"})
        if code != 400:
            fail(f"the admin started a role view as an admin ({code})")
        code, data = c.json("POST", "/api/auth/role-view", admin, {"role": "viewer"})
        if code == 200 and data and data.get("token"):
            seen = data["token"]
            code, me = c.json("GET", "/api/auth/me", seen)
            who = (me or {}).get("user") or {}
            if code != 200 or who.get("role") != "viewer" or who.get("view_as_by"):
                fail(f"the admin's viewer view isn't their own session as a viewer ({code}, {who.get('role')})")
            code, _, _ = c.call("GET", "/api/alerts/", seen)
            if code != 403:
                fail(f"in the admin's viewer view, an operator's page answers {code}")
            c.call("POST", "/api/auth/view-as/stop", seen)
            code, _, _ = c.call("GET", "/api/auth/me", seen)
            if code != 401:
                fail(f"a role view still answers after Back to my full view ({code})")
            code, _, _ = c.call("GET", "/api/auth/me", admin)
            if code != 200:
                fail(f"going back from a role view ended the admin's own session ({code})")
            print("   role view: staff only, a role below theirs, a viewer's pages, ended for good")
        else:
            fail(f"the admin could not see the Console as a viewer ({code})")
        code, data = c.json("POST", "/api/auth/view-as", admin, {"username": TEMP["viewer"]})
        if code == 200 and data and data.get("token"):
            seen = data["token"]
            code, _, _ = c.call("GET", "/api/alerts/", seen)
            if code != 403:
                fail(f"viewing as a viewer, an operator's page answers {code}")
            for method, path, body in (("POST", "/api/auth/users", {"username": PROBE, "password": "x" * 16, "role": "viewer"}),
                                       ("POST", "/api/auth/change-password", {"old_password": "x", "new_password": "y" * 16}),
                                       ("DELETE", f"/api/auth/users/{TEMP['operator']}", None)):
                code, _, _ = c.call(method, path, seen, body)
                if code != 403:
                    fail(f"View as is not read only: {method} {path} answered {code}")
            c.call("POST", "/api/auth/view-as/stop", seen)
            code, _, _ = c.call("GET", "/api/auth/me", seen)
            if code != 401:
                fail(f"a View as session still answers after Back to my view ({code})")
            print("   view as: started by the admin only, read only, a viewer's view, ended for good")
        else:
            fail(f"the admin could not start View as ({code})")
        # Sessions (fix 77): kept going while used, ended for good by Sign
        # out -- that session only, not the person's others.
        code, data = c.json("POST", "/api/auth/login", body={"username": TEMP["viewer"],
                                                             "password": passwords["viewer"]})
        if code == 200 and data and data.get("token"):
            second = data["token"]
            code, data = c.json("POST", "/api/auth/refresh", second)
            if code != 200 or not (data or {}).get("token"):
                fail(f"a session can't be kept going ({code})")
            else:
                second = data["token"]
            c.call("POST", "/api/auth/logout", second, {})
            code, _, _ = c.call("GET", "/api/auth/me", second)
            if code != 401:
                fail(f"a session still answers after Sign out ({code})")
            code, _, _ = c.call("GET", "/api/auth/me", tokens["viewer"])
            if code != 200:
                fail(f"Sign out ended the person's other session too ({code})")
            print("   sessions: kept going while used, Sign out ends that one for good")
        else:
            fail(f"could not sign in a second time as {TEMP['viewer']} ({code})")
        # Roles (fix 58): where they come from, and that the file reads.
        code, data = c.json("GET", "/api/auth/users", admin)
        if code == 200 and isinstance(data, dict) and "roles_file" in data:
            if data.get("roles_file_error"):
                # Never read since the Console started: every directory account is a viewer.
                (warn if data.get("roles_kept") else fail)(f"roles: {data['roles_file_error']}")
            if data.get("roles_note"):
                warn(f"roles: {data['roles_note']}")
            named = sum(1 for u in data.get("users", []) if u.get("role_from") == "nomad.toml")
            print(f"   roles: {named} from {data.get('roles_file') or 'no nomad.toml'}, "
                  "the rest from the Console's records")
        code, _, _ = c.call("POST", "/api/auth/demo", None, {"username": "bob"})
        code_status, st = c.json("GET", "/api/auth/status", None)
        if code != 404 or (st or {}).get("demo"):
            # Anyone could sign in as the demo's administrator, with no password.
            (warn if args.demo else fail)(f"the demo's sign-in is on here ({code}): only for a demo Console. "
                                          "Unset NOMAD_CONSOLE_DEMO (or, on a demo, run this with --demo)")

        other = next((n for n in sorted(names) if n != admin_user), admin_user)
        probes = 0
        for method, path in routes:
            if method != "GET" or "{" in path or RANK["viewer"] < LEVEL.get(policy_for(method, path), 9):
                continue
            params = query_params(path, spec)
            for param in params:
                if "user" in param:
                    value, owner = other, other
                elif param == "job_id":
                    _, data = c.json("GET", path, admin)
                    job = next((d for d in walk(data) if "job_id" in d
                                and d.get("user_name") not in (None, TEMP["viewer"])), None)
                    if not job:
                        warn(f"GET {path}?job_id: no one else's job found to probe with")
                        continue
                    value, owner = str(job["job_id"]), job["user_name"]
                else:
                    continue
                probes += 1
                url, _ = request_for("GET", path, spec, {param: value})
                code, text, _ = c.call("GET", url, tokens["viewer"])
                if code in (403, 404):
                    continue
                try:
                    data = json.loads(text)
                except ValueError:
                    data = None
                reported_missing = isinstance(data, dict) and "error" in data
                shows_owner = re.search(rf'"{re.escape(owner)}"', text) and not reported_missing
                others = sorted(n for n in names - {owner} if re.search(rf'"{re.escape(n)}"', text))
                if shows_owner or others:
                    fail(f"viewer asked GET {path}?{param}=<{owner}'s> and got their data ({code})")
        print(f"   {probes} person probes")

        # 4. Earlier fixes stay fixed.
        print("\n4. traversal, docs, campus sign-in and the read API")
        for path in ("/../../../../../../../../../../../../etc/hostname",
                     "/..%2f..%2f..%2f..%2f..%2f..%2f..%2f..%2f..%2f..%2f..%2f..%2fetc%2fhostname"):
            code, text, ctype = c.call("GET", path)
            if code == 200 and not ctype.startswith("text/html"):
                fail(f"catch-all served a file from outside the frontend ({ctype}) for {path[:40]}...")
        for path in ("/openapi.json", "/docs", "/redoc"):
            code, text, _ = c.call("GET", path)
            if code == 200 and (text.lstrip().startswith('{"openapi"') or "swagger-ui" in text or "redoc" in text.lower()[:2000]):
                warn(f"{path} is being served -- fine on a development machine, not in production")
        # A name straight at the port, as anyone with a tunnel could send it,
        # with a made-up secret: refused before the name is even looked at
        # ("off" where campus sign-in is not set up, "proxy" where it is).
        forged = {"X-Remote-User": PROBE, "X-Nomad-Proxy-Auth": "scopecheck-" + secrets.token_urlsafe(32)}
        code, text, where = c.call("GET", "/api/auth/sso/start?state=scopecheckscopecheck", extra=forged,
                                   want="Location")
        if code != 303 or (where or "").split("#", 1)[-1] not in ("error=off", "error=proxy"):
            fail(f"campus sign-in did not refuse a name sent straight to the Console's port ({code})")
        # A policy's file only by the id the list gives it (fix 129): never a
        # path from the request.
        for pid in ("..%2f..%2f..%2f..%2fetc%2fhostname", "%2e%2e%2f%2e%2e%2fetc%2fhostname", PROBE):
            code, _, _ = c.call("GET", "/api/policies/" + pid, tokens["viewer"])
            if code == 200:
                fail(f"GET /api/policies/{pid[:24]}... served something")
        # When each machine is busiest (fixes 45, 46): a lab's workstations
        # go to staff and to the lab's own PI only (labs and machines are
        # named for people); the temporary viewer leads no lab.
        code, text, _ = c.call("GET", "/api/infrastructure/busy?days=30", tokens["viewer"])
        if code == 200:
            try:
                data = json.loads(text)
            except ValueError:
                data = {}
            if data.get("available") and (data.get("machines_listed") is not False
                                          or data.get("workstations")):
                fail("a viewer who leads no lab was given workstations at GET /api/infrastructure/busy")
        # A lab the temporary viewer doesn't lead: a real one when there is
        # one, else a made-up name.
        _, scope = c.json("GET", "/api/diagnostics/scope", admin)
        groups = sorted(((scope or {}).get("labels") or {}).keys()) or [PROBE + "$"]
        for g in groups[:3]:
            code, _, _ = c.call("GET", "/api/v1/lab?group=" + urllib.parse.quote(g, safe=""),
                                tokens["viewer"])
            if code not in (400, 403):            # 400: a group name the API can't take
                fail(f"the read API did not refuse a viewer a lab they don't lead ({code})")
            # Its share of the clusters (fix 83): the same.
            code, _, _ = c.call("GET", "/api/v1/lab/share?group=" + urllib.parse.quote(g, safe=""),
                                tokens["viewer"])
            if code not in (400, 403, 503):       # 503: this Console's nomad has no shares
                fail(f"the read API gave a viewer the share of a lab they don't lead ({code})")
            # Its membership check (fix 89): not shown, and no answer taken.
            code, _, _ = c.call("GET", "/api/v1/lab/check?group=" + urllib.parse.quote(g, safe=""),
                                tokens["viewer"])
            if code not in (400, 403, 503):       # 503: this Console's nomad has no check
                fail(f"the read API showed a viewer the membership check of a lab they don't lead ({code})")
            for who in ("viewer", "operator"):
                code, _, _ = c.call("POST", "/api/v1/lab/check/answer", tokens[who],
                                    body={"group": g, "netid": PROBE, "answer": "here"})
                if code not in (400, 403, 503):
                    fail(f"a{'n' if who == 'operator' else ''} {who} could answer the membership check "
                         f"of a lab they don't lead ({code})")
                # Several at once (fix 90): the same.
                code, _, _ = c.call("POST", "/api/v1/lab/check/answers", tokens[who],
                                    body={"group": g, "netids": [PROBE], "answer": "here"})
                if code not in (400, 403, 503):
                    fail(f"a{'n' if who == 'operator' else ''} {who} could answer the membership check "
                         f"of a lab they don't lead, several at once ({code})")
            # Its account requests (fix 102): not shown; no check against the
            # directory and no request but by the lab's PI (none is ever sent:
            # the probe is refused before anything is looked up).
            code, _, _ = c.call("GET", "/api/v1/lab/accounts?group=" + urllib.parse.quote(g, safe=""),
                                tokens["viewer"])
            if code not in (400, 403, 503):       # 503: this Console's nomad has no account requests
                fail(f"the read API showed a viewer the account requests of a lab they don't lead ({code})")
            for who in ("viewer", "operator"):
                for path, body in (("check", {"group": g, "text": PROBE}),
                                   ("request", {"group": g, "sites": [PROBE], "netids": [PROBE]})):
                    code, _, _ = c.call("POST", "/api/v1/lab/accounts/" + path, tokens[who], body=body)
                    if code not in (400, 403, 409, 503):    # 409: account requests are off
                        fail(f"a{'n' if who == 'operator' else ''} {who} got through POST "
                             f"/api/v1/lab/accounts/{path} for a lab they don't lead ({code})")
            # Taking a made-up name off its research assistants: nothing to
            # change even if it got through, and it must not.
            for who in ("viewer", "operator"):
                code, _, _ = c.call("POST", "/api/v1/lab/assistant", tokens[who],
                                    body={"group": g, "netid": PROBE, "assistant": False})
                if code not in (400, 403, 503):   # 503: this Console's nomad has no assistants
                    fail(f"a{'n' if who == 'operator' else ''} {who} could change the research "
                         f"assistants of a lab they don't lead ({code})")
        # A course the temporary viewer doesn't teach, and an answer for it
        # ("forget what I said": nothing to change even if it got through).
        code, courses = c.json("GET", "/api/v1/course", admin)
        names = [g.get("group") for g in ((courses or {}).get("course_groups") or [])
                 if isinstance(g, dict)] if code == 200 else []
        for g in (names or [PROBE])[:3]:
            code, _, _ = c.call("GET", "/api/v1/course?group=" + urllib.parse.quote(g, safe=""),
                                tokens["viewer"])
            if code not in (400, 403, 503):       # 503: this Console's nomad has no courses
                fail(f"the read API did not refuse a viewer a course they don't teach ({code})")
            code, _, _ = c.call("POST", "/api/v1/course/answer", tokens["viewer"],
                                body={"group": g, "teaches": None})
            if code not in (400, 403, 503):
                fail(f"a viewer could answer for a course group they aren't a faculty member of ({code})")

        # 5. WebSocket routes (the terminal of Admin > Shell): another site's
        # page is refused at the handshake; on the Console's own, nobody but an
        # administrator with the ticket their password gave gets a terminal.
        print(f"\n5. WebSocket routes: {len(ws_routes)}")
        own = f"http://{c.host}:{c.port}"
        for p in ws_routes:
            code, _ = ws_try(c.host, c.port, p, "https://scopecheck-probe.invalid")
            if code == 101:
                fail(f"WebSocket {p} accepted a connection from another site's page")
            code, _ = ws_try(c.host, c.port, p, None)
            if code == 101:
                fail(f"WebSocket {p} accepted a connection that named no page")
            for who in (None, "viewer", "operator", "admin"):
                code, said = ws_try(c.host, c.port, p, own, {"token": tokens[who] or "", "ticket": PROBE})
                if code != 101:
                    warn(f"WebSocket {p} refused the Console's own page ({code}): is it behind a web server "
                         "that doesn't pass WebSockets on?")
                    break
                if said is None or "refused" not in said and not said.startswith("(closed"):
                    fail(f"WebSocket {p} took {'nobody' if who is None else 'a ' + who} with a made-up ticket")
            if args.verbose:
                print(f"  ok   WebSocket {p}")

    finally:
        cleanup()

    print(f"\n{len(routes)} routes, {len(failures)} failure(s), {len(warnings)} note(s).")
    print("PASS" if not failures else "FAIL")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
