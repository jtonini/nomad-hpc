"""Fix 106: the corridor display names every GPU node's model, and says "GPU card".

    python -m pytest -q tests/console/test_console_fix106.py

Where Slurm's gres names no model ("gpu:8"), the GPUs themselves do: the
name nvidia-smi gave the GPU collector over the last day (gpu_stats.gpu_name),
shortened to its model and memory. Gres names read as a person writes them,
"rtx2080ti" as "RTX 2080 Ti". Hardware only.
"""
import sqlite3

from nomad.console.app.api.routes import display
from test_console_fix99 import KEY, make_db, world  # noqa: F401  (the fixture)


def test_models_as_written():
    m = display._gpu_model
    assert m("gpu:rtx2080ti:4") == "RTX 2080 Ti"
    assert m("gpu:tesla_a100:2") == "Tesla A100"
    assert m("gpu:8(S:0-1)") is None
    s = display.smi_model
    assert s("NVIDIA A100-SXM4-80GB") == "A100 80GB"
    assert s("NVIDIA GeForce RTX 2080 Ti") == "RTX 2080 Ti"
    assert s("Tesla V100-PCIE-32GB") == "V100 32GB"
    assert s("NVIDIA H100 80GB HBM3") == "H100 80GB"
    assert s("NVIDIA RTX A6000") == "RTX A6000"
    assert s("NVIDIA L40S") == "L40S" and s(None) is None


def test_the_model_from_the_gpus_themselves_where_slurm_names_none(world):  # noqa: F811
    make_db(world["db"], world["now"])
    c = sqlite3.connect(world["db"])
    c.execute("UPDATE node_state SET gres = 'gpu:4(S:0-1)' WHERE source_site = 'hpc0'")
    c.execute("CREATE TABLE IF NOT EXISTS gpu_stats (timestamp TEXT, node_name TEXT, gpu_index INTEGER, "
              "gpu_name TEXT, source_site TEXT)")
    nodes = [r[0] for r in c.execute("SELECT DISTINCT node_name FROM node_state WHERE source_site = 'hpc0'")]
    for k in range(4):
        c.execute("INSERT INTO gpu_stats VALUES (?, ?, ?, 'NVIDIA A100-SXM4-80GB', 'hpc0')",
                  (world["now"].isoformat(), nodes[0], k))
    c.execute("INSERT INTO gpu_stats VALUES (?, ?, 0, 'NVIDIA H100 80GB HBM3', 'hpc0')",
              ((world["now"] - display.timedelta(days=3)).isoformat(), nodes[1]))      # too old: not read
    c.commit()
    c.close()
    d = world["get"]({"X-Display-Key": KEY}, token=False).json()
    ar = {s["name"]: s for s in d["now"]["sites"]}["hpc0"]["nodes"]["gpus"]
    assert sorted(ar, key=str) == sorted([["A100 80GB", 4], [None, 4]], key=str)
