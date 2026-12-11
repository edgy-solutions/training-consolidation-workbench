"""The unassigned section's suggested homes: reading the stored JSON for the tree and the resolve route."""
import json
from typing import Any, Dict, Iterable, List, Optional

from src.workbench.models import DismissedSlide, UnplacedSlide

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


def _last_entries(resolved_raw: Any) -> Dict[str, Dict]:
    """The last log entry per slide; entries without a slide (a "suggest" run) are skipped."""
    last: Dict[str, Dict] = {}
    for e in parse_resolved(resolved_raw) if not isinstance(resolved_raw, list) else resolved_raw:
        if isinstance(e, dict) and isinstance(e.get("slide_id"), str):
            last[e["slide_id"]] = e
    return last


def restore_edge(resolved: Any, slide_id: str) -> Optional[str]:
    """The edge type to put a dismissed slide back with, or None when the slide's last log entry is not a
    dismissal. An entry that did not record its edge (written before restore existed) gets SUGGESTED_SOURCE."""
    entry = _last_entries(resolved).get(slide_id)
    if not entry or entry.get("action") != "dismiss":
        return None
    return "DERIVED_FROM" if entry.get("edge") == "DERIVED_FROM" else "SUGGESTED_SOURCE"


def dismissed_for_tree(resolved_raw: Any, suggestions_raw: Any, slide_ids_on_node: Iterable[str],
                       titles_by_id: Dict[str, str]) -> List[DismissedSlide]:
    """Slides whose last log entry is a dismissal and that are not on the node now, newest dismissal first.
    The reason and section come from the stored suggestion, as for `unplaced_for_tree`."""
    on_node = set(slide_ids_on_node or [])
    stored = {d["slide_id"]: d for d in parse_suggestions(suggestions_raw)}
    out = []
    for sid, e in _last_entries(resolved_raw).items():
        if e.get("action") != "dismiss" or sid in on_node:
            continue
        d = stored.get(sid)
        title, reason = None, NOT_RECORDED
        if d is not None:
            reason = str(d.get("reason") or "")
            section_id = d.get("section_id")
            if section_id is not None:
                if section_id in titles_by_id:
                    title = titles_by_id[section_id]
                else:
                    reason += REMOVED_SUFFIX
        out.append(DismissedSlide(slide_id=sid, user=e.get("user"), at=e.get("at"), section_title=title,
                                  reason=reason))
    out.sort(key=lambda x: x.at or "", reverse=True)
    return out


def merge_suggestions(old_raw: Any, new_entries: List[Dict], slide_ids_on_node: Iterable[str]) -> List[Dict]:
    """The stored suggestions after a "Suggest homes" run: the new entries, plus the old ones for slides that
    are not on the node now (a dismissed slide keeps its old suggestion for Undo)."""
    on_node = set(slide_ids_on_node or [])
    new_ids = {e["slide_id"] for e in new_entries}
    kept = [d for d in parse_suggestions(old_raw) if d["slide_id"] not in on_node and d["slide_id"] not in new_ids]
    return list(new_entries) + kept
