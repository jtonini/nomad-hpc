# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 João Tonini
"""What a Windows laptop does with nomad (1.86.0), in GitHub's Windows check:
the demo made and served, its pages and people; the app's start page, which
starts the demo and stops it again; the icon, made and taken away. Run from
the repository's root after `pip install ".[console]"`."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

NOMAD = [sys.executable, "-m", "nomad.cli"]
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"}
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
failed: list = []


def call(url, body=None, headers=None, timeout=30):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", **(headers or {})},
                                 method="POST" if body is not None else "GET")
    with opener.open(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace")
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def check(what, ok, detail=""):
    print(f"  {'ok' if ok else 'NO'}  {what}{f': {detail}' if detail else ''}", flush=True)
    if not ok:
        failed.append(what)


def wait_for(url, seconds=180, headers=None):
    end = time.time() + seconds
    while time.time() < end:
        try:
            return call(url, headers=headers, timeout=5)
        except Exception:
            time.sleep(2)
    return None


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=20)
        except subprocess.TimeoutExpired:
            p.kill()


print("1. the demo, made and served", flush=True)
where = Path(tempfile.mkdtemp()) / "demo"
r = subprocess.run(NOMAD + ["demo", "--console", str(where), "--days", "3"], env=ENV, capture_output=True,
                   text=True, encoding="utf-8", timeout=600)
check("nomad demo --console", r.returncode == 0 and (where / "nomad_demo.db").is_file(),
      (r.stdout + r.stderr)[-1500:])
said = where.parent / "serve.log"
with open(said, "w", encoding="utf-8") as out:
    serve = subprocess.Popen(NOMAD + ["demo", "--dir", str(where), "--as-is", "--port", "8850"], env=ENV,
                             stdout=out, stderr=subprocess.STDOUT)
try:
    health = wait_for("http://127.0.0.1:8850/api/health")
    up = isinstance(health, dict) and health.get("service") == "nomad-console"
    check("the demo's Console answers", up, "" if up else said.read_text(encoding="utf-8", errors="replace")[-2500:])
    if not up:
        raise SystemExit(1)
    page = call("http://127.0.0.1:8850/")
    check("its pages", isinstance(page, str) and 'id="root"' in page)
    tok = call("http://127.0.0.1:8850/api/auth/demo", {"username": "grace"})["token"]
    for path in ("/api/home", "/api/v1/lab/check", "/api/storage/me", "/api/diagnostics/workstation"):
        try:
            call("http://127.0.0.1:8850" + path, headers={"Authorization": f"Bearer {tok}"})
            check(f"grace's {path}", True)
        except Exception as e:
            check(f"grace's {path}", False, str(e))
finally:
    stop(serve)

print("2. the app's start page", flush=True)
app = subprocess.Popen(NOMAD + ["app", "--no-browser"], env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       text=True, encoding="utf-8")
try:
    link = None
    end = time.time() + 120
    while time.time() < end and link is None:
        line = app.stdout.readline()
        if not line:
            break
        m = re.search(r"http://localhost:(\d+)/app#([A-Za-z0-9_-]+)", line)
        link = m if m else None
    check("nomad app prints its page", link is not None)
    if link:
        base, key = f"http://127.0.0.1:{link.group(1)}", {"X-Nomad-App": link.group(2)}
        hello = wait_for(base + "/api/app/hello", 60, headers=key) or {}
        check("it knows Windows", hello.get("platform") == "windows" and not hello.get("setup", {}).get("possible"),
              str(hello.get("platform")))
        call(base + "/api/app/demo", {}, headers=key)
        end, state = time.time() + 600, {}
        while time.time() < end:
            state = call(base + "/api/app/demo", headers=key)
            if state.get("state") in ("ready", "stopped"):
                break
            time.sleep(3)
        check("it starts the demo", state.get("state") == "ready", json.dumps(state)[-400:])
        if state.get("state") == "ready":
            check("the demo it started answers", (wait_for(state["url"].replace("localhost", "127.0.0.1")
                                                           + "api/health", 30) or {}).get("service") == "nomad-console")
        call(base + "/api/app/stop", {}, headers=key)
        app.wait(timeout=60)
        check("it stops, and the demo with it", app.poll() is not None)
finally:
    stop(app)

print("3. the icon", flush=True)
scripts = Path(sys.executable).parent
check("nomad-app.exe is installed", any((d / "nomad-app.exe").is_file() for d in (scripts, scripts / "Scripts")))
r = subprocess.run(NOMAD + ["shortcut"], env=ENV, capture_output=True, text=True, encoding="utf-8", timeout=120)
made = [line.split("made: ", 1)[1].strip() for line in r.stdout.splitlines() if "made: " in line]
check("nomad shortcut", r.returncode == 0 and len(made) == 2 and all(Path(p).is_file() for p in made),
      (r.stdout + r.stderr)[-400:])
r = subprocess.run(NOMAD + ["shortcut", "--remove"], env=ENV, capture_output=True, text=True, encoding="utf-8",
                   timeout=120)
check("nomad shortcut --remove", r.returncode == 0 and not any(Path(p).exists() for p in made))

print("\nAll of it worked on Windows." if not failed else f"\nNot on Windows: {', '.join(failed)}")
sys.exit(1 if failed else 0)
