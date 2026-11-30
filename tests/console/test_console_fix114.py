"""Fix 114: which jobs a recommendation was found in; the time limit counting least (nomad 1.47.0).

    python -m pytest -q tests/console/test_console_fix114.py

Each card's jobs, newest first, with what each asked and used; how much its
dimension counts in the overall (weight), and [edu.weights] on the pages that
explain the overall score.
"""
import pytest

from test_console_fix111 import _insights_db, recs  # noqa: F401 -- the fixture


@pytest.fixture(autouse=True)
def _needs_1470():
    scoring = pytest.importorskip("nomad.edu.scoring")
    if not hasattr(scoring, "dimension_weights"):
        pytest.skip("needs nomad 1.47.0")
    scoring.set_dimension_weights(None)


def test_each_card_carries_its_jobs_and_weight(recs):
    client = recs(["COMPLETED"] * 3 + ["FAILED"] * 3)
    body = client.get("/api/edu/insights?user_name=pat").json()
    assert body["weights"] == {"cpu": 1.0, "memory": 1.0, "gpu": 1.0, "io": 0.5, "time": 0.25}
    by = {i["dimension_key"]: i for i in body["issues"]}
    cpu = by["cpu"]
    assert [j["job_id"] for j in cpu["jobs"]] == ["9000", "9001", "9002"]      # the completed ones, newest first
    assert cpu["jobs"][0]["site"] == "hpc1" and cpu["jobs"][0]["unit"] == "cores" and cpu["jobs"][0]["asked"] == 52
    assert cpu["weight"] == 1.0 and by["time"]["weight"] == 0.25
    assert by["time"]["direction"] == "lower" and by["time"]["other_direction_jobs"] == 0   # asked far more time
    assert [j["job_id"] for j in by["failed"]["jobs"]] == ["9003", "9004", "9005"]
    keys = [i["dimension_key"] for i in body["issues"]]
    assert keys.index("time") > keys.index("cpu") and keys.index("time") > keys.index("memory")


def test_the_list_says_the_weights(recs):
    client = recs(["COMPLETED"] * 3)
    assert client.get("/api/edu/insights").json()["weights"]["time"] == 0.25
