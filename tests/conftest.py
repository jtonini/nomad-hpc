import importlib.util

import pytest

# The Console's tests (tests/console, 1.68.0) need its packages:
# pip install -e ".[console,dev]". Without them, they aren't collected.
collect_ignore_glob = [] if importlib.util.find_spec("fastapi") else ["console/*"]


@pytest.fixture(autouse=True)
def _registry_config_restored():
    """`nomad collect` sets the collector registry's config (for the alert
    check); a test that runs it must not leave it for the next."""
    from nomad.collectors.base import registry
    had = hasattr(registry, "_config")
    saved = getattr(registry, "_config", None)
    yield
    if had:
        registry._config = saved
    elif hasattr(registry, "_config"):
        del registry._config


@pytest.fixture(autouse=True)
def _staged_copies_kept_aside(tmp_path, monkeypatch):
    """nomad submit keeps its local-scratch copies of job scripts in
    ~/.local/share/nomad/staged: never the real home's in a test."""
    from nomad.submit import programs, stage
    monkeypatch.setattr(stage, "STORE", str(tmp_path / "home-staged"))
    programs.unpin()                       # Slurm's programs by name, unless a test pins them (1.25.2)
    yield
    programs.unpin()


# --- Idea 18 Component 1 fixtures ------------------------------------------

def _bootstrap_db_with_migrations(db_path: str) -> None:
    """Apply all NØMAÐ migrations to a fresh DB. Used by per_user tests."""
    import sqlite3
    from nomad.db.migrations import MIGRATIONS
    with sqlite3.connect(db_path) as conn:
        for _version, _description, sql in MIGRATIONS:
            try:
                sql(conn) if callable(sql) else conn.executescript(sql)
            except sqlite3.OperationalError as e:
                msg = str(e).lower()
                if "duplicate column" in msg or "already exists" in msg:
                    continue
                raise


@pytest.fixture
def db_path(tmp_path) -> str:
    """Fresh SQLite DB with the full NØMAÐ schema applied."""
    p = str(tmp_path / "test.db")
    _bootstrap_db_with_migrations(p)
    return p


@pytest.fixture
def db_with_alerts(tmp_path) -> str:
    """DB with per_user_alert rows mirroring the validation findings."""
    import sqlite3
    from datetime import datetime
    p = str(tmp_path / "test_alerts.db")
    _bootstrap_db_with_migrations(p)

    now = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    rows = [
        (now, "hpc1", "headnode", "ia3nk", 10001, 5001,
         "sid_ia3nk", "cpu_10pct_5min", "cpu", "actionable", 10.0, "percent",
         9660, "gmx_mpi", "gmx_mpi -f production.tpr",
         '["sshd","bash","singularity","bash","gmx"]',
         95.2, 2_500_000_000, "hpc1|sid_ia3nk|cpu_10pct_5min", 1, now,
         "head_node_cpu_sustained"),
        (now, "hpc1", "headnode", "perickso", 10002, 5002,
         "sid_peri", "memory_16gb_2min", "memory", "actionable", 16.0, "gb",
         6540, "R", "R --no-save",
         '["sshd","bash"]',
         670.0, 75 * 1024**3, "hpc1|sid_peri|memory_16gb_2min", 1, now,
         "head_node_memory_high"),
        (now, "hpc2", "headnode", "abezerra", 10003, 5003,
         "sid_abe", "memory_4gb_10min", "memory", "informational", 4.0, "gb",
         23040, "language_server", "node language_server_linux_x64",
         '["sshd","bash","sh","node","node"]',
         34.0, 2_400_000_000, "hpc2|sid_abe|memory_4gb_10min", 4, now,
         "head_node_memory_moderate"),
    ]
    with sqlite3.connect(p) as conn:
        conn.executemany(
            """
            INSERT INTO per_user_alert (
                fired_at, hostname, role, username, uid, pid,
                process_session_id, rule_id, rule_type, severity,
                threshold_value, threshold_unit, sustained_for_seconds,
                command, cmdline, ancestry_chain, peak_cpu_percent,
                peak_memory_bytes, dedup_key, occurrences, last_seen,
                edu_template_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            rows,
        )
    return p


# --- node_state fixtures (shared across signal-reader tests) ---------------

@pytest.fixture
def db_with_node_states(db_path) -> str:
    """
    DB with a representative mix of node states for signal/alert tests.

    Node names and cluster come from DEMO_CLUSTER (nomad.demo) so test
    data is consistent with what `nomad demo` generates. State values
    are uppercase, matching what scontrol produces on real Slurm
    clusters (see hpc2 production DB).

    Mix:
      node01-node02: healthy (IDLE, MIXED)
      gpu01:        DOWN+NOT_RESPONDING (critical)
      gpu02:        DOWN                (critical)
      node07:       MIXED+DRAIN         (warning)
    """
    import sqlite3
    from datetime import datetime

    now = datetime.utcnow().isoformat()
    rows = [
        (now, 'node01', 'IDLE',                '',                  'demo-cluster', 'compute', 1),
        (now, 'node02', 'MIXED',               '',                  'demo-cluster', 'compute', 1),
        (now, 'gpu01',  'DOWN+NOT_RESPONDING', 'Not responding',    'demo-cluster', 'gpu',     0),
        (now, 'gpu02',  'DOWN',                'Unexpected reboot', 'demo-cluster', 'gpu',     0),
        (now, 'node07', 'MIXED+DRAIN',         'Duplicate jobid',   'demo-cluster', 'highmem', 0),
    ]
    with sqlite3.connect(db_path) as conn:
        conn.executemany(
            """INSERT INTO node_state
               (timestamp, node_name, state, reason, cluster, partitions, is_healthy)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            rows,
        )
    return db_path
