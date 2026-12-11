"""The unassigned section's suggested homes: reading the stored JSON for the tree and the resolve route."""
import json
from typing import Any, Dict, Iterable, List, Optional

from src.workbench.models import UnplacedSlide

REMOVED_SUFFIX = " (the suggested section was removed)"
NOT_RECORDED = "No suggestion was recorded for this slide"


def parse_suggestions(raw: Any) -> List[Dict]:
    """The stored `unplaced_suggestions` JSON as a list of dicts; anything bad is an empty list."""
    if not raw:
        return []
    try:
        data = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    return [d for d in data if isinstance(d, dict) and isinstance(d.get("slide_id"), str)]


def unplaced_for_tree(raw: Any, slide_ids_on_node: Iterable[str], titles_by_id: Dict[str, str]) -> List[UnplacedSlide]:
    """One entry per slide still on the unassigned node: the stored suggestions first, in their order, then the
    slides with none stored (a project generated before suggestions, or a slide dragged here) in the node's order.
    Titles are the project's current ones; a suggested section that no longer exists is dropped and said so."""
    on_node = list(dict.fromkeys(slide_ids_on_node or []))
    present = set(on_node)
    out, seen = [], set()
    for d in parse_suggestions(raw):
        if d["slide_id"] not in present or d["slide_id"] in seen:
            continue
        seen.add(d["slide_id"])
        section_id: Optional[str] = d.get("section_id")
        reason = str(d.get("reason") or "")
        title = None
        if section_id is not None:
            if section_id in titles_by_id:
                title = titles_by_id[section_id]
            else:
                section_id = None
                reason += REMOVED_SUFFIX
        out.append(UnplacedSlide(slide_id=d["slide_id"], section_id=section_id, section_title=title,
                                 kind=str(d.get("kind") or "none"), reason=reason))
    for sid in on_node:
        if sid not in seen:
            out.append(UnplacedSlide(slide_id=sid, section_id=None, section_title=None, kind="none",
                                     reason=NOT_RECORDED))
    return out


def parse_resolved(raw: Any) -> List[Dict]:
    """The stored `unplaced_resolved` JSON string list; bad or missing is empty."""
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return data if isinstance(data, list) else []
