"""Activity log endpoints — tracks user actions across the Console.

Entries are written by the server itself (logins, failed logins, role
changes, cluster actions, issue and support submissions), never posted by a
client: an audit log that accepts an author's name from the request records
what someone claimed, not what happened.
"""

from fastapi import APIRouter, Depends, Query
from nomad.console.app.services.access import require_operator, require_user
from nomad.console.app.models.activity import init_db, get_recent

router = APIRouter()

# Initialize DB on import
import asyncio
try:
    loop = asyncio.get_event_loop()
    if loop.is_running():
        loop.create_task(init_db())
    else:
        loop.run_until_complete(init_db())
except RuntimeError:
    asyncio.run(init_db())


@router.get("/")
async def get_activity(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                       action: str = None, caller: dict = Depends(require_user)):
    """Recent activity: everyone's for operators and admins, your own otherwise."""
    own = caller.get("role") not in ("admin", "operator")
    entries = await get_recent(limit, offset, action=action,
                               user=caller.get("username") if own else None)
    return {"entries": entries, "total": len(entries), "scoped": own}


@router.get("/stats", dependencies=[Depends(require_operator)])
async def activity_stats():
    """Activity statistics. Names who is doing what, so operators and admins only."""
    entries = await get_recent(limit=500)
    if not entries:
        return {"total": 0, "actions": {}, "recent_users": []}

    actions = {}
    users = set()
    for e in entries:
        act = e.get("action", "unknown")
        actions[act] = actions.get(act, 0) + 1
        if e.get("user"):
            users.add(e["user"])

    return {
        "total": len(entries),
        "actions": actions,
        "recent_users": list(users)[:10],
    }
