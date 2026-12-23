"""Slide plans: the slides a section is paginated into, stored on the TargetNode as a JSON string.

Pure functions only. A section saved before plans existed has none; `plans_view` opens it as one plan.
"""
import hashlib
import json
from typing import Any, Dict, List, Optional

from src.publishing.pagination import SLIDE_TYPES

ORIGINS = ("synthesized", "edited")
MAX_PLANS = 200
STALE_NOTICE = "This section was edited by an older version; it opens as one slide."


def content_sha(content) -> str:
    return hashlib.sha256((content or "").encode("utf-8")).hexdigest()


def _parse(raw):
    """The stored object, or None for empty or unparseable (logged)."""
    if not raw:
        return None
    try:
        obj = raw if isinstance(raw, dict) else json.loads(raw)
    except (TypeError, ValueError):
        print("WARN: slide_plans is not valid JSON; the section is read as having no plans")
        return None
    if not isinstance(obj, dict) or not isinstance(obj.get("plans"), list):
        print("WARN: slide_plans has an unexpected shape; the section is read as having no plans")
        return None
    return obj


def _one_plan(node) -> dict:
    layout = node.get("target_layout")
    return {
        "id": f"{node.get('id')}/1",
        "title": node.get("title") or "",
        "slide_type": layout if layout in SLIDE_TYPES else "documentary",
        "content_markdown": node.get("content_markdown") or "",
        "source_slide_ids": list(node.get("source_refs") or []),
        "origin": "synthesized",
    }


def plans_view(node: dict) -> Dict[str, Any]:
    """{"rev", "plans", "notice", "stored"}: the read migration (see the module docstring)."""
    stored = _parse(node.get("slide_plans"))
    if stored is None:
        return {"rev": 0, "plans": [_one_plan(node)], "notice": None, "stored": False}
    rev = stored.get("rev")
    rev = rev if isinstance(rev, int) and not isinstance(rev, bool) else 0
    if stored.get("content_sha") != content_sha(node.get("content_markdown")):
        return {"rev": rev, "plans": [_one_plan(node)], "notice": STALE_NOTICE, "stored": False}
    current = set(node.get("source_refs") or [])
    plans = []
    for p in stored["plans"]:
        if not isinstance(p, dict):
            continue
        q = dict(p)
        q["source_slide_ids"] = [s for s in p.get("source_slide_ids") or [] if s in current]
        plans.append(q)
    return {"rev": rev, "plans": plans, "notice": None, "stored": True}


def joined_markdown(section_title, plans) -> str:
    """The section's content_markdown for these plans. One plan titled like the section is its content unchanged."""
    if len(plans) == 1 and (plans[0].get("title") or "") == (section_title or ""):
        return plans[0].get("content_markdown") or ""
    parts = []
    for p in plans:
        content = (p.get("content_markdown") or "").rstrip()
        title = p.get("title") or ""
        parts.append(f"## {title}\n\n{content}" if title else content)
    return "\n\n".join(parts)


def validate_plans(plans, section_slide_ids: Optional[List[str]]) -> List[str]:
    """Problems with a plan list; empty means fine. section_slide_ids None skips the membership check.
    Fills in origin "edited" where it is absent (mutates the dicts)."""
    if not isinstance(plans, list):
        return ["plans must be a list"]
    problems: List[str] = []
    if len(plans) > MAX_PLANS:
        problems.append(f"at most {MAX_PLANS} plans, got {len(plans)}")
    allowed = None if section_slide_ids is None else set(section_slide_ids)
    seen = set()
    for i, p in enumerate(plans, start=1):
        where = f"plan {i}"
        if not isinstance(p, dict):
            problems.append(f"{where}: must be an object")
            continue
        pid = p.get("id")
        if not isinstance(pid, str) or not pid:
            problems.append(f"{where}: id must be a non-empty string")
        elif len(pid) > 200:
            problems.append(f"{where}: id is longer than 200 characters")
        elif pid in seen:
            problems.append(f"{where}: id '{pid}' is used twice")
        else:
            seen.add(pid)
        if not isinstance(p.get("title"), str) or len(p["title"]) > 500:
            problems.append(f"{where}: title must be a string of at most 500 characters")
        if p.get("slide_type") not in SLIDE_TYPES:
            problems.append(f"{where}: slide_type must be one of {', '.join(SLIDE_TYPES)}, got {p.get('slide_type')!r}")
        c = p.get("content_markdown")
        if not isinstance(c, str) or len(c) > 200_000:
            problems.append(f"{where}: content_markdown must be a string of at most 200000 characters")
        ids = p.get("source_slide_ids")
        if not isinstance(ids, list) or not all(isinstance(s, str) for s in ids):
            problems.append(f"{where}: source_slide_ids must be a list of strings")
        else:
            if len(set(ids)) != len(ids):
                problems.append(f"{where}: source_slide_ids has duplicates")
            if allowed is not None:
                bad = [s for s in dict.fromkeys(ids) if s not in allowed]
                if bad:
                    problems.append(f"{where}: source slides not in this section: {', '.join(bad)}")
        origin = p.get("origin", "edited")
        if origin not in ORIGINS:
            problems.append(f"{where}: origin must be one of {', '.join(ORIGINS)}, got {origin!r}")
        else:
            p["origin"] = origin
    return problems


def stored_json(rev, content, plans) -> str:
    return json.dumps({"v": 1, "rev": rev, "content_sha": content_sha(content), "plans": plans},
                      sort_keys=True, separators=(",", ":"), ensure_ascii=False)
