"""Fix 82: a template's options on Make one (nomad 1.29.0).

    python -m pytest -q tests/console/test_console_fix82.py

A template may offer a few choices (how it runs in parallel, what step of a
workflow); the page shows them, the first chosen, and asks for the script
with the ones picked.
"""
import pytest

from nomad.console.app.api.routes import submit
from test_console_fix75 import world  # noqa: F401  (fixture)
from test_console_fix81 import CONFIG, hub  # noqa: F401  (fixture)

CP2K = {"program": "CP2K", "modules": ["cp2k/*"], "inputs": [".inp"], "cpus": 8, "parallel": "mpi",
        "run": "srun cp2k.psmp -i {input} -o {stem}.out",
        "options": [{"name": "parallel", "label": "Runs as", "choices": [
            {"label": "MPI processes, one a core"},
            {"label": "MPI processes of 2 threads each", "parallel": "hybrid", "threads_per_task": 2, "omp": True,
             "time": "2-00:00:00"}]}]}


@pytest.fixture
def cp2k(hub, monkeypatch):  # noqa: F811
    import sqlite3
    conn = sqlite3.connect(hub)
    conn.execute("INSERT INTO modules_available VALUES ('cp2k/2024.1', 0, '', 'hpc1')")
    conn.commit()
    conn.close()
    import nomad.actions.remote as nr
    cfg = {"submit": dict(CONFIG["submit"], templates=CONFIG["submit"]["templates"] + [CP2K])}
    monkeypatch.setattr(nr, "_config", lambda path=None: cfg)
    return hub


def test_the_page_is_given_each_options_choices(world, cp2k):  # noqa: F811
    client, who, calls, audit, _ = world
    d = client.get("/api/submit/templates", params={"site": "hpc1"}).json()
    p = next(x for x in d["programs"] if x["program"] == "CP2K")
    assert p["options"] == [{"name": "parallel", "label": "Runs as", "choices": [
        {"label": "MPI processes, one a core"},
        {"label": "MPI processes of 2 threads each", "time": "2-00:00:00", "parallel": "hybrid"}]}]
    g = next(x for x in d["programs"] if x["program"] == "Gaussian")
    assert g["options"] == []


def test_make_writes_the_chosen_ones(world, cp2k):  # noqa: F811
    client, who, calls, audit, _ = world
    base = {"site": "hpc1", "program": "CP2K", "module": "cp2k/2024.1", "input": "/home/amy/h2o.inp"}
    r = client.post("/api/submit/make", json=base)
    assert r.status_code == 200, r.text
    assert "#SBATCH --ntasks=8" in r.json()["text"] and r.json()["chosen"] == {"parallel": "MPI processes, one a core"}
    r = client.post("/api/submit/make", json=dict(base, choose={"parallel": 2}))
    t = r.json()["text"]
    assert "#SBATCH --ntasks=4" in t and "#SBATCH --cpus-per-task=2" in t and "#SBATCH --time=2-00:00:00" in t
    assert "# Runs as: MPI processes of 2 threads each" in t and "export SRUN_CPUS_PER_TASK=${SLURM_CPUS_PER_TASK:-2}" in t
    for bad, code in (({"parallel": 3}, 422), ({"nope": 1}, 422), ({"parallel": 0}, 422), ({"a b": 1}, 422),
                      ({"parallel": "2"}, 200)):
        r = client.post("/api/submit/make", json=dict(base, choose=bad))
        assert r.status_code == code, (bad, r.text)
    r = client.post("/api/submit/make", json=dict(base, choose={f"o{i}": 1 for i in range(5)}))
    assert r.status_code == 422
    assert calls == [] and audit == []


def test_an_older_nomad_makes_scripts_without_options(world, cp2k, monkeypatch):  # noqa: F811
    client, who, calls, audit, _ = world
    T = submit._templates_mod()

    class Old:
        TemplateError = T.TemplateError

        @staticmethod
        def make(config, site, program, *, module, input_path, available, cpus=None, mem=None, time=None, gpus=None,
                 partition=None):
            return {"text": "#!/bin/bash\n", "path": "/home/amy/h2o.sh", "outputs": [], "program": program,
                    "module": module}

        offer = staticmethod(T.offer)
    monkeypatch.setattr(submit, "_templates_mod", lambda: Old)
    base = {"site": "hpc1", "program": "CP2K", "module": "cp2k/2024.1", "input": "/home/amy/h2o.inp"}
    assert client.post("/api/submit/make", json=base).status_code == 200
    r = client.post("/api/submit/make", json=dict(base, choose={"parallel": 2}))
    assert r.status_code == 503 and "nomad 1.29.0" in r.json()["detail"]
