"""NØMAÐ Console — FastAPI Backend."""

import os
from pathlib import Path
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse

from nomad.console.app.api.routes import clusters, activity, health, dashboard, readiness, diagnostics, edu, predict, alerts
from nomad.console.app.api.routes import interactive
from nomad.console.app.api.routes import infrastructure
from nomad.console.app.api.routes import groups
from nomad.console.app.api.routes import nodes
from nomad.console.app.api.routes import network
from nomad.console.app.api.routes import cloud
from fastapi import Depends
from nomad.console.app.services.access import require_admin, require_operator, require_user
from nomad.console.app.core.config import settings
from nomad.console.app.api.routes import cloud_analytics
from nomad.console.app.api.routes import auth
from nomad.console.app.api.routes import insights
from nomad.console.app.api.routes import reference
from nomad.console.app.api.routes import dynamics
from nomad.console.app.api.routes import issue
from nomad.console.app.api.routes import project_health
from nomad.console.app.api.routes import actions
from nomad.console.app.api.routes import branding
from nomad.console.app.api.routes import v1
from nomad.console.app.api.routes import lab_check
from nomad.console.app.api.routes import lab_accounts
from nomad.console.app.api.routes import lab_reports
from nomad.console.app.api.routes import policies
from nomad.console.app.api.routes import condos
from nomad.console.app.api.routes import nas_copies, storage_use
from nomad.console.app.api.routes import storage_cold
from nomad.console.app.api.routes import home, search, job
from nomad.console.app.api.routes import watch
from nomad.console.app.api.routes import submit
from nomad.console.app.api.routes import help as help_routes

# The interactive API explorer (/docs, /redoc) and the machine-readable map of
# every route behind it (/openapi.json) answer without a login, so they are
# off unless NOMAD_CONSOLE_API_DOCS=true -- on a development machine, say.
_docs = settings.API_DOCS
app = FastAPI(
    title="NØMAÐ Console API",
    version="0.1.0",
    description="Backend API for NØMAÐ Console — HPC cluster management GUI.",
    docs_url="/docs" if _docs else None,
    redoc_url="/redoc" if _docs else None,
    openapi_url="/openapi.json" if _docs else None,
)

# Slow answers worked out again after each sync, before anyone asks (fix 44).
def _on_startup(handler):
    for register in (lambda: app.router.on_startup.append(handler),
                     lambda: app.add_event_handler("startup", handler)):
        try:
            register()
            return
        except Exception:
            continue                   # neither: answers worked out on demand only


from nomad.console.app.services import answers as _answers   # noqa: E402
_on_startup(_answers.start_warming)

# View as (fix 57) is read only: a request that could change anything,
# made with a View as token, is refused before any route sees it. Ending
# the session is the exception (it only writes the audit line), and so,
# since fix 77, are keeping it going while it is used and signing out.
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
_SESSION_ONLY = {"/api/auth/view-as/stop", "/api/auth/refresh", "/api/auth/logout"}


@app.middleware("http")
async def _view_as_read_only(request: Request, call_next):
    if request.method not in _SAFE_METHODS and request.url.path not in _SESSION_ONLY:
        header = request.headers.get("authorization") or ""
        if header[:7].lower() == "bearer ":
            from nomad.console.app.api.routes.auth import _verify_token
            payload = _verify_token(header[7:].strip())
            if payload and payload.get("act") is not None:
                from fastapi.responses import JSONResponse
                return JSONResponse(status_code=403, content={
                    "detail": "Viewing as someone is read only: go back to your own view to change anything."})
    return await call_next(request)


# A demo (1.87.0) never reaches past its made-up world, whatever its settings
# say: anyone may sign in to it (core/demo_guard.py).
@app.middleware("http")
async def _demo_stays_a_demo(request: Request, call_next):
    if settings.DEMO:
        from nomad.console.app.core.demo_guard import NOT_IN_DEMO, refused
        if refused(request.method, request.url.path):
            from fastapi.responses import JSONResponse
            return JSONResponse(status_code=403, content={"detail": NOT_IN_DEMO})
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router, tags=["health"])
app.include_router(health.router, prefix="/api", tags=["health"])
app.include_router(dashboard.router, prefix="/api/dashboard", tags=["dashboard"], dependencies=[Depends(require_user)])
app.include_router(readiness.router, prefix="/api/readiness", tags=["readiness"], dependencies=[Depends(require_operator)])
# Signed-in callers; each diagnostics route says who may use it (operators,
# or a PI for their own lab's workstations and storage).
app.include_router(diagnostics.router, prefix="/api/diagnostics", tags=["diagnostics"], dependencies=[Depends(require_user)])
app.include_router(edu.router, prefix="/api/edu", tags=["edu"], dependencies=[Depends(require_user)])
app.include_router(predict.router, prefix="/api/predict", tags=["predict"], dependencies=[Depends(require_operator)])
app.include_router(alerts.router, prefix="/api/alerts", tags=["alerts"], dependencies=[Depends(require_operator)])
app.include_router(watch.router, prefix="/api/watch", tags=["watch"], dependencies=[Depends(require_operator)])
app.include_router(interactive.router, prefix="/api/interactive", tags=["interactive"], dependencies=[Depends(require_operator)])
app.include_router(infrastructure.router, prefix="/api/infrastructure", tags=["infrastructure"], dependencies=[Depends(require_user)])
app.include_router(groups.router, prefix="/api/groups", tags=["groups"], dependencies=[Depends(require_operator)])
app.include_router(nodes.router, prefix="/api/nodes", tags=["nodes"], dependencies=[Depends(require_user)])
app.include_router(clusters.router, prefix="/api/clusters", tags=["clusters"], dependencies=[Depends(require_user)])
app.include_router(activity.router, prefix="/api/activity", tags=["activity"], dependencies=[Depends(require_user)])
app.include_router(network.router, prefix="/api/network", tags=["network"], dependencies=[Depends(require_operator)])
app.include_router(cloud_analytics.router, prefix="/api/cloud-analytics", tags=["cloud-analytics"], dependencies=[Depends(require_operator)])
app.include_router(cloud.router, prefix="/api/cloud", tags=["cloud"], dependencies=[Depends(require_operator)])
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
# Inviting someone to set their own password (fix 151): a one-time link.
from nomad.console.app.api.routes import invites  # noqa: E402
app.include_router(invites.router, prefix="/api/auth", tags=["auth"])
# The institution's name and logo for the sign-in page: no token needed.
app.include_router(branding.router, prefix="/api/branding", tags=["branding"])
app.include_router(insights.router, prefix="/api/insights", tags=["insights"], dependencies=[Depends(require_operator)])
app.include_router(reference.router, prefix="/api/reference", tags=["reference"], dependencies=[Depends(require_user)])
app.include_router(dynamics.router, prefix="/api/dynamics", tags=["dynamics"], dependencies=[Depends(require_operator)])
app.include_router(issue.router, prefix="/api/issue", tags=["issue"], dependencies=[Depends(require_user)])
app.include_router(project_health.router, prefix="/api/project-health", tags=["project-health"], dependencies=[Depends(require_operator)])
# The read API: nomad's facts about sites, the caller and their labs.
app.include_router(v1.router, prefix="/api/v1", tags=["v1"], dependencies=[Depends(require_user)])
# Each term, a lab's PI says who is still in it; staff's to-do from the answers (fix 89).
app.include_router(lab_check.router, prefix="/api/v1/lab/check", tags=["v1"], dependencies=[Depends(require_user)])
# A lab's PI asks staff for accounts (fix 102; nomad 1.42.0).
app.include_router(lab_accounts.router, prefix="/api/v1/lab/accounts", tags=["v1"], dependencies=[Depends(require_user)])
# Each lab's term report (fix 126): a PI's own labs', staff any lab's and the summary.
app.include_router(lab_reports.router, prefix="/api/lab-reports", tags=["lab-reports"], dependencies=[Depends(require_user)])
app.include_router(policies.router, prefix="/api/policies", tags=["policies"], dependencies=[Depends(require_user)])
# nomad commands on the hub and its sites, from nomad's fixed catalog.
app.include_router(actions.router, prefix="/api/actions", tags=["actions"], dependencies=[Depends(require_admin)])
# Settings → Condo reports (fix 47): report.toml, for admins.
app.include_router(condos.router, prefix="/api/condos", tags=["condos"], dependencies=[Depends(require_admin)])
# Who holds each storage server's space (fix 49): Diagnostics > Storage for
# staff and a PI's own labs' servers; people's own pages under /api/storage.
app.include_router(storage_use.diag_router, prefix="/api/diagnostics/storage-use", tags=["storage"],
                   dependencies=[Depends(require_user)])
app.include_router(storage_use.mine_router, prefix="/api/storage", tags=["storage"],
                   dependencies=[Depends(require_user)])
# A lab's NAS copy, picked by its PI (1.88.0): My lab > Storage.
app.include_router(nas_copies.router, prefix="/api/storage/lab/nas-copies", tags=["storage"],
                   dependencies=[Depends(require_user)])
# Data unchanged for a year, and the cases about it (fix 109): staff only.
app.include_router(storage_cold.router, prefix="/api/diagnostics/cold-data", tags=["storage"],
                   dependencies=[Depends(require_user)])
# When each license of the center's software ends (fix 137, nomad 1.56.0): staff only.
from nomad.console.app.api.routes import licenses as licenses_routes  # noqa: E402
app.include_router(licenses_routes.router, prefix="/api/licenses", tags=["licenses"],
                   dependencies=[Depends(require_operator)])
# Training the model from Data readiness (fix 110): signed in (operators see, administrators ask);
# the worker's routes take its key (X-ML-Worker-Key), never a person's session.
from nomad.console.app.api.routes import ml as ml_routes  # noqa: E402
app.include_router(ml_routes.router, prefix="/api/ml", tags=["ml"], dependencies=[Depends(require_user)])
app.include_router(ml_routes.worker_router, prefix="/api/ml/worker", tags=["ml"])
# Home and search (fix 54): the caller's own jobs; what the search box finds,
# scoped like everything else.
app.include_router(home.router, prefix="/api/home", tags=["home"], dependencies=[Depends(require_user)])
# Jobs running and waiting now (fix 67): one's own, a PI's labs' members', staff everyone's.
app.include_router(home.jobs_router, prefix="/api/jobs", tags=["jobs"], dependencies=[Depends(require_user)])
app.include_router(search.router, prefix="/api/search", tags=["search"], dependencies=[Depends(require_user)])
# A job's page (fix 56): one job, whatever its state, scoped as Explain is.
app.include_router(job.router, prefix="/api/job", tags=["job"], dependencies=[Depends(require_user)])
# Ask for help (fix 134, nomad 1.54.0): a request with a number, the person's own context, the conversation kept.
app.include_router(help_routes.router, prefix="/api/help", tags=["help"], dependencies=[Depends(require_user)])
# Submit a job and Run it again, as the signed-in person, through a cluster's
# nomad-gate (fix 75; nomad 1.25): the routes allow campus-signed-in accounts only.
app.include_router(submit.router, prefix="/api/submit", tags=["submit"], dependencies=[Depends(require_user)])
# My files (fix 135; nomad 1.55.0): a person's files put on a cluster and taken back, as them, through
# its nomad-gate. Each route asks for the sign-in itself, but the download link's (good once, for a
# minute: a download can't carry the page's sign-in).
from nomad.console.app.api.routes import files as files_routes  # noqa: E402
app.include_router(files_routes.router, prefix="/api/files", tags=["files"])
# What is in maintenance (fix 93; nomad 1.37): for anyone signed in, on every page.
from nomad.console.app.api.routes import maintenance  # noqa: E402
app.include_router(maintenance.router, prefix="/api/maintenance", tags=["maintenance"], dependencies=[Depends(require_user)])
# A person's own choice: emailed about their own use, or not (fix 96; nomad 1.39).
from nomad.console.app.api.routes import notices  # noqa: E402
app.include_router(notices.router, prefix="/api/notices", tags=["notices"], dependencies=[Depends(require_user)])
# The corridor display (fix 99): the screen with its key, or an administrator's preview
# (the route decides which; there is no one else).
from nomad.console.app.api.routes import display  # noqa: E402
app.include_router(display.router, prefix="/api/display", tags=["display"])

# Admin > Shell (nomad 1.69.0): a terminal on a machine as its admin account, for
# administrators, off unless [console.shell] enabled. The terminal's connection
# (a WebSocket) can't carry the sign-in header: it checks the session itself.
from nomad.console.app.api.routes import shell as shell_routes  # noqa: E402
app.include_router(shell_routes.router, prefix="/api/admin/shell", tags=["shell"],
                   dependencies=[Depends(require_admin)])
app.include_router(shell_routes.ws_router, prefix="/api/admin/shell", tags=["shell"])

# Buttons that run a site's own commands (nomad 1.77.0): make an account a request
# asks for, take someone out of a lab's group, through the Shell's keys; for
# administrators, nothing unless [console.labs.accounts.run] names commands.
from nomad.console.app.api.routes import staff_runs as staff_runs_routes  # noqa: E402
app.include_router(staff_runs_routes.router, prefix="/api/admin/runs", tags=["runs"],
                   dependencies=[Depends(require_admin)])


def _on_shutdown(handler):
    for register in (lambda: app.router.on_shutdown.append(handler),
                     lambda: app.add_event_handler("shutdown", handler)):
        try:
            register()
            return
        except Exception:
            continue


_on_shutdown(shell_routes.shutdown)

# The demo's walk-through of the setup (1.74.0): `nomad init --web`'s pages on
# the demo's made-up machines, writing nothing (nomad.setup.tryout). Only in
# demo mode, and only with the key the demo's sign-in page gives.
if settings.DEMO:
    from nomad.setup import tryout as _tryout
    _tryout.add_to(app)

# ── Serve the built frontend (production single-process) ─────────────────────
# In production the backend serves the built React app from the package's
# web folder (nomad/console/web: `npm run build` in console/frontend writes it,
# and the release workflow builds it into the wheel), falling back to
# index.html for client-side routes (SPA). NOMAD_CONSOLE_WEB names another
# folder. Guarded by existence so local dev — where Vite serves the frontend
# separately — is unaffected.
_DIST = Path(os.environ.get("NOMAD_CONSOLE_WEB") or Path(__file__).resolve().parent.parent / "web")

# The build names each file in assets/ after its content, so a browser may keep
# one for good: it never changes under that name. index.html names the current
# ones, so browsers check it every time; an upgrade then reaches them at once.
_FOREVER = "public, max-age=31536000, immutable"
_ALWAYS_CHECK = "no-cache"


class _BuiltAssets(StaticFiles):
    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = _FOREVER
        return response


def _index():
    return FileResponse(str(_DIST / "index.html"), headers={"Cache-Control": _ALWAYS_CHECK})


# A hub's /demo (1.87.0): each visitor from campus, a demo of their own, when
# [console.demo] says so; and whether the sign-in page offers it. Before the
# pages' catch-all. Not in a demo itself.
if not settings.DEMO:
    from nomad.console import demo_visits as _demo_visits
    app.include_router(_demo_visits.router())


if _DIST.exists():
    app.mount("/assets", _BuiltAssets(directory=str(_DIST / "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def serve_spa(full_path: str, request: Request):
        # An API path no route answers is a 404, as without the frontend: the
        # app's page in its place is a 200 that a script or a check would take
        # for an answer.
        if full_path == "api" or full_path.startswith("api/"):
            # "/api/groups" for "/api/groups/": the redirect FastAPI would
            # give without this catch-all in the way.
            from starlette.routing import Match
            slashed = "/" + full_path.rstrip("/") + "/"
            scope = dict(request.scope, path=slashed, raw_path=slashed.encode())
            for route in app.router.routes:
                if getattr(route, "endpoint", None) is serve_spa:
                    continue
                if route.matches(scope)[0] == Match.FULL:
                    from fastapi.responses import RedirectResponse
                    query = request.url.query
                    return RedirectResponse(slashed + (f"?{query}" if query else ""), status_code=307)
            from fastapi import HTTPException
            raise HTTPException(status_code=404, detail="Not Found")
        # Serve a real static file if it exists (favicon, images, logos),
        # otherwise the SPA entry point so React Router handles the route.
        candidate = (_DIST / full_path).resolve()
        if full_path and candidate.is_relative_to(_DIST.resolve()) and candidate.is_file():
            if candidate.name == "index.html":
                return _index()
            return FileResponse(str(candidate))
        return _index()
