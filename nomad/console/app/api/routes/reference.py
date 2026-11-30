"""Reference endpoints — NØMAÐ Reference System API.

Provides the reference knowledge base to the Console frontend.
Endpoints serve entry lookups, topic browsing, and search.
"""

import re
from fastapi import APIRouter, Query
from typing import Optional

router = APIRouter()


def _get_kb():
    """Get a KnowledgeBase instance."""
    from nomad.reference import KnowledgeBase
    return KnowledgeBase()


def _strip_ansi(text: str) -> str:
    """Remove ANSI escape codes."""
    return re.sub(r'\033\[[0-9;]*m', '', text)


def _entry_to_dict(entry) -> dict:
    """Convert a ReferenceEntry to a JSON-serializable dict."""
    return {
        "key": entry.key,
        "title": entry.title,
        "summary": entry.summary,
        "description": entry.description,
        "source_files": entry.source_files,
        "config_section": entry.config_section,
        "config_keys": entry.config_keys,
        "related": entry.related,
        "examples": entry.examples,
        "math": entry.math,
        "see_also": entry.see_also,
        "tags": entry.tags,
        "category": entry.category,
    }


@router.get("/topics")
async def list_topics(category: Optional[str] = Query(None)):
    """List all reference topics, optionally filtered by category."""
    try:
        kb = _get_kb()
        entries = kb.list_topics(category=category)
        return {
            "topics": [_entry_to_dict(e) for e in entries],
            "total": len(entries),
        }
    except Exception as e:
        return {"topics": [], "total": 0, "error": str(e)}


@router.get("/categories")
async def list_categories():
    """List all available categories."""
    try:
        kb = _get_kb()
        categories = kb.categories()
        # Include counts
        result = []
        for cat in categories:
            entries = kb.list_topics(category=cat)
            result.append({"name": cat, "count": len(entries)})
        return {"categories": result}
    except Exception as e:
        return {"categories": [], "error": str(e)}


@router.get("/entry/{topic_path:path}")
async def get_entry(topic_path: str):
    """Look up a specific reference entry by topic path.

    Examples:
        /api/reference/entry/dyn.diversity
        /api/reference/entry/alerts
        /api/reference/entry/concepts.tessera
    """
    try:
        kb = _get_kb()
        entry = kb.get(topic_path)
        if entry is None:
            return {"entry": None, "error": f"No entry found for '{topic_path}'"}

        # Also get children
        children = kb.get_children(topic_path)

        return {
            "entry": _entry_to_dict(entry),
            "children": [_entry_to_dict(c) for c in children],
        }
    except Exception as e:
        return {"entry": None, "error": str(e)}


@router.get("/search")
async def search_reference(
    q: str = Query(..., min_length=1),
    max_results: int = Query(10, ge=1, le=50),
):
    """Search across all reference documentation."""
    try:
        kb = _get_kb()
        results = kb.search(q, max_results=max_results)
        return {
            "query": q,
            "results": [_entry_to_dict(e) for e in results],
            "total": len(results),
        }
    except Exception as e:
        return {"query": q, "results": [], "total": 0, "error": str(e)}
