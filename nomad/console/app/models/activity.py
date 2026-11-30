"""Activity log database model and operations."""

import aiosqlite
from pathlib import Path

DB_PATH = Path.home() / ".nomad-console" / "activity.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY,
    timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
    user TEXT,
    action TEXT,
    target TEXT,
    details TEXT
);
"""


async def init_db():
    """Initialize the activity log database."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(DB_PATH) as db:
        await db.executescript(SCHEMA)
        await db.commit()


async def log_action(user: str, action: str, target: str = "", details: str = "{}"):
    """Insert an activity log entry."""
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO activity_log (user, action, target, details) VALUES (?, ?, ?, ?)",
            (user, action, target, details),
        )
        await db.commit()


async def get_recent(limit: int = 50, offset: int = 0, user: str = None, action: str = None):
    """Recent entries, newest first, optionally for one user and/or one action.

    Filtering happens in the query, not after it: filtering a page of fifty
    afterwards returns fewer than fifty and silently drops older matches.
    """
    where, params = [], []
    if user is not None:
        where.append("user = ?")
        params.append(user)
    if action:
        where.append("action = ?")
        params.append(action)
    clause = ("WHERE " + " AND ".join(where) + " ") if where else ""
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cursor = await db.execute(
            f"SELECT * FROM activity_log {clause}ORDER BY timestamp DESC, id DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )
        rows = await cursor.fetchall()
        return [dict(row) for row in rows]
