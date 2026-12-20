"""Every route of the Console has a rule in the access check (1.82.1).

    python -m pytest -q tests/console/test_console_access_policy.py

console/scripts/check_scoping.py, run against the live Console at each
release, fails on a route with no stated rule. Its rules live here, in the
repository, and are checked here too, so a new route without one is caught
by the tests rather than on the day of a release (1.82.0's kit carried the
repository's copy, which had lost the rules of ten routes added in 1.76.0 to
1.79.0: the kits' own copies had them).
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _check():
    spec = importlib.util.spec_from_file_location("check_scoping", ROOT / "console" / "scripts" / "check_scoping.py")
    cs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cs)
    return cs


def test_every_route_has_a_stated_rule():
    cs = _check()
    routes, _spec, hidden, _flat = cs.load_routes(ROOT)
    assert len(routes) > 200
    unstated = [f"{m} {p}" for m, p in routes if cs.policy_for(m, p) is None]
    assert unstated == []
    assert hidden == []


def test_every_websocket_has_a_stated_rule():
    cs = _check()
    assert [p for p in cs.load_ws_routes() if p not in cs.WS_POLICY] == []


def test_the_rules_the_kits_had():
    cs = _check()
    assert cs.policy_for("GET", "/api/v1/lab/accounts/mine") == cs.LOGIN
    assert cs.policy_for("POST", "/api/v1/lab/accounts/ask/decide") == cs.LOGIN
    assert cs.policy_for("GET", "/api/storage/lab/cleanup") == cs.LOGIN
    assert cs.policy_for("GET", "/api/storage/lab/nas-copies") == cs.LOGIN          # 1.88.0
    assert cs.policy_for("POST", "/api/storage/lab/nas-copies/choose") == cs.LOGIN
    assert cs.policy_for("POST", "/api/admin/runs/request") == cs.ADMIN
    assert cs.policy_for("GET", "/api/diagnostics/storage-use/backups") == cs.OPERATOR
