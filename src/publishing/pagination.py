"""The one place a body is split into slides.

A plan (a title, a slide type, markdown and the source slides it draws on) becomes one or more pages. The preview
route, the deck exporter and `course.deck_slides` all read pages from here, so what the preview shows is what the
export writes.

Two ways to measure a line, chosen by the slide type's `chars_per_line`:
- count mode (`chars_per_line` None; documentary): every non-empty line costs 1 and a heading costs 0. This is the rule
  `split_bullets` has always had.
- wrap mode: a line costs ceil(visible length / chars_per_line), at least 1, a heading included; a page must also stay
  within `words`. A paragraph line too long for a page alone is cut by sentence, then by word.
Tables (consecutive lines starting with `|`) cost one line a row and are cut by rows with the header repeated on every
page; `table_rows` caps the body rows of a page. `table_rows` 0 means the type cannot hold a table, so its rows are
paginated as plain lines.
"""
import copy
import math
import re
from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional

from src.publishing.course import (
    ASSET_REF, CONT_SUFFIX, DEFAULT_MAX_BULLETS, DEFAULT_MAX_SUMMARY_ITEMS, MARKDOWN_IMAGE, Plan, SummaryPart, _indent,
    _is_heading, decks, drop_repeated_title, even_split, format_deck_line, iter_slides, more_in_notes, notes_text,
    sources_body, summary_items, title_body,
)

SLIDE_TYPES = ("documentary", "split", "grid", "hero", "content_caption", "table", "blank")

CAPACITY = {  # lines, chars_per_line (None = count mode), words (None = no limit), figures, table_rows (None = no limit)
    "documentary":     {"lines": 5,  "chars_per_line": None, "words": None, "figures": 1, "table_rows": None},
    "split":           {"lines": 6,  "chars_per_line": 40,   "words": 80,   "figures": 1, "table_rows": 6},
    "grid":            {"lines": 4,  "chars_per_line": 30,   "words": 40,   "figures": 1, "table_rows": 4},
    "hero":            {"lines": 2,  "chars_per_line": 40,   "words": 25,   "figures": 1, "table_rows": 0},
    "content_caption": {"lines": 3,  "chars_per_line": 60,   "words": 40,   "figures": 1, "table_rows": 3},
    "table":           {"lines": 10, "chars_per_line": 80,   "words": 150,  "figures": 1, "table_rows": 8},
    "blank":           {"lines": 8,  "chars_per_line": 70,   "words": 120,  "figures": 1, "table_rows": 8},
}
PURPOSE = {
    "documentary": "a titled run of bullets, optionally with one figure",
    "split": "text on one side and a figure on the other",
    "grid": "several short points laid out as a grid",
    "hero": "one statement or image",
    "content_caption": "a figure or table with a short caption",
    "table": "a table with a little text around it",
    "blank": "free text on an empty layout",
}
OVERRIDABLE = ("lines", "chars_per_line", "words", "table_rows")


def _whole(v, minimum) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= minimum


def capacities(mapping=None) -> Dict[str, dict]:
    """The capacity table: the defaults, then the mapping's `max_bullets_per_slide` (documentary lines), then its
    `capacities` overrides. A value that is not valid is ignored here; validate_mapping reports it."""
    out = copy.deepcopy(CAPACITY)
    if mapping is not None:
        v = getattr(mapping, "max_bullets_per_slide", None)
        if _whole(v, 1):
            out["documentary"]["lines"] = v
        over = getattr(mapping, "capacities", None)
        for t, spec in (over.items() if isinstance(over, dict) else []):
            if t not in out or not isinstance(spec, dict):
                continue
            for k, val in spec.items():
                if k not in OVERRIDABLE:
                    continue
                ok = _whole(val, 0 if k == "table_rows" else 1) or (val is None and k in ("chars_per_line", "words"))
                if ok:
                    out[t][k] = val
    return out


def capacities_json(caps) -> Dict[str, dict]:
    return {t: {**c, "purpose": PURPOSE[t]} for t, c in caps.items()}


def validate_capacities(raw) -> List[str]:
    """Problems with a mapping's `capacities` value."""
    if raw is None or raw == {}:
        return []
    if not isinstance(raw, dict):
        return ["capacities must be a mapping of slide type to limits"]
    problems = []
    for t, spec in raw.items():
        if t not in SLIDE_TYPES:
            problems.append(f"capacities: unknown slide type '{t}'; the types are {', '.join(SLIDE_TYPES)}")
            continue
        if not isinstance(spec, dict):
            problems.append(f"capacities.{t}: must be a mapping of limits")
            continue
        for k, val in spec.items():
            if k not in OVERRIDABLE:
                problems.append(f"capacities.{t}: unknown key '{k}'; the keys are {', '.join(OVERRIDABLE)}")
            elif val is None and k in ("chars_per_line", "words"):
                continue
            elif not _whole(val, 0 if k == "table_rows" else 1):
                least = 0 if k == "table_rows" else 1
                problems.append(f"capacities.{t}: {k} must be a whole number of at least {least}"
                                + (" (or null)" if k in ("chars_per_line", "words") else "") + f", got {val!r}")
    return problems


# ---- measuring

_BULLET = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
_MARKER = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+)")
_HEAD_MARK = re.compile(r"^#+\s+")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")
_SEPARATOR = re.compile(r"^\|?\s*:?-{2,}")


def _is_table_line(ln) -> bool:
    return ln.strip().startswith("|")


def visible(line) -> str:
    """The line as a reader sees it: no indent, bullet marker or leading #s."""
    s = _HEAD_MARK.sub("", line.strip())
    return _BULLET.sub("", s)


def _table_words(line) -> int:
    return len([t for t in re.split(r"[|\s]+", line) if t and not re.fullmatch(r":?-+:?", t)])


class _Meter:
    def __init__(self, cap):
        self.lines = cap["lines"]
        self.cpl = cap.get("chars_per_line")
        self.words_max = cap.get("words") if self.cpl else None  # words limit is a wrap-mode rule
        self.table_rows = cap.get("table_rows")

    @property
    def wrap(self):
        return bool(self.cpl)

    def cost(self, ln) -> int:
        if _is_table_line(ln) and self.tables:
            return 1
        if not self.wrap:
            return 0 if _is_heading(ln) else 1
        return max(1, math.ceil(len(visible(ln)) / self.cpl))

    def words(self, ln) -> int:
        if not self.wrap:
            return 0
        if _is_table_line(ln) and self.tables:
            return _table_words(ln)
        return len(visible(ln).split())

    @property
    def tables(self) -> bool:
        return self.table_rows != 0

    def fits(self, count, words, c, w) -> bool:
        return count + c <= self.lines and (self.words_max is None or words + w <= self.words_max)


def _pieces(text, max_chars, max_words) -> List[str]:
    """text cut by sentence, then by word, into pieces that each fit one page."""
    def fits(s):
        return len(s) <= max_chars and (max_words is None or len(s.split()) <= max_words)

    def pack(units, sep):
        out, cur = [], ""
        for u in units:
            cand = (cur + sep + u) if cur else u
            if cur and not fits(cand):
                out.append(cur)
                cur = u
            else:
                cur = cand
        if cur:
            out.append(cur)
        return out

    out = []
    for chunk in pack(_SENTENCE.split(text), " "):
        out += [chunk] if fits(chunk) else pack(chunk.split(), " ")
    return out or [text]


def _presplit(lines, meter) -> List[str]:
    """Wrap mode: a line too long for a page by itself becomes several lines."""
    if not meter.wrap:
        return lines
    out = []
    for ln in lines:
        if _is_heading(ln) or (meter.tables and _is_table_line(ln)) or (
                meter.cost(ln) <= meter.lines and (meter.words_max is None or meter.words(ln) <= meter.words_max)):
            out.append(ln)
            continue
        m = _MARKER.match(ln)
        first = m.group(1) if m else ln[:len(ln) - len(ln.lstrip())]
        rest = " " * _indent(ln) + ("  " if m else "")  # a bullet's later pieces are its indented continuation
        parts = _pieces(visible(ln), meter.lines * meter.cpl, meter.words_max)
        out.append(first + parts[0])
        out += [rest + p for p in parts[1:]]
    return out


@dataclass
class _Block:
    lines: List[str] = field(default_factory=list)   # text block: its lines, headings included
    pre: List[str] = field(default_factory=list)     # table block: the headings before it
    header: List[str] = field(default_factory=list)  # table block: header (and separator) lines
    rows: List[str] = field(default_factory=list)
    table: bool = False


def _blocks(lines, tables) -> List[_Block]:
    blocks: List[_Block] = []
    pending: List[str] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        i += 1
        if _is_heading(ln):
            pending.append(ln)
        elif tables and _is_table_line(ln):
            run = [ln]
            while i < len(lines) and not _is_heading(lines[i]) and _is_table_line(lines[i]):
                run.append(lines[i])
                i += 1
            n = 2 if len(run) > 1 and _SEPARATOR.match(run[1].strip()) else 1
            blocks.append(_Block(pre=pending, header=run[:n], rows=run[n:], table=True))
            pending = []
        elif _indent(ln) == 0 or not blocks or blocks[-1].table:
            blocks.append(_Block(lines=pending + [ln]))
            pending = []
        else:
            blocks[-1].lines += pending + [ln]
            pending = []
    if pending:
        if blocks and not blocks[-1].table:
            blocks[-1].lines += pending
        else:
            blocks.append(_Block(lines=pending))
    return blocks


def split_text(body, cap) -> List[str]:
    """Chunks of a body that each fit the capacity `cap` ({lines, chars_per_line, words, table_rows})."""
    meter = _Meter(cap)
    lines = _presplit([ln for ln in (body or "").splitlines() if ln.strip()], meter)
    blocks = _blocks(lines, meter.tables)

    def total(ln_list):
        return sum(meter.cost(ln) for ln in ln_list), sum(meter.words(ln) for ln in ln_list)

    def block_size(b):
        return total(b.pre + b.header + b.rows if b.table else b.lines)

    c_all = sum(block_size(b)[0] for b in blocks)
    w_all = sum(block_size(b)[1] for b in blocks)
    rows_ok = all(meter.table_rows is None or len(b.rows) <= meter.table_rows for b in blocks if b.table)
    if c_all <= meter.lines and (meter.words_max is None or w_all <= meter.words_max) and rows_ok:
        return [body]

    chunks: List[List[str]] = []
    st = {"cur": [], "count": 0, "words": 0}

    def flush():
        cur = st["cur"]
        tail = []
        while cur and _is_heading(cur[-1]):
            tail.insert(0, cur.pop())  # a heading never ends a chunk
        if cur:
            chunks.append(cur)
        st["cur"] = tail
        st["count"], st["words"] = total(tail)

    def has_content():
        return any(not _is_heading(ln) for ln in st["cur"])

    def add(ln_list):
        c, w = total(ln_list)
        st["cur"] += ln_list
        st["count"] += c
        st["words"] += w

    for b in blocks:
        if b.table:
            _place_table(b, meter, st, flush, add, has_content)
            continue
        c, w = total(b.lines)
        if meter.fits(st["count"], st["words"], c, w):
            add(b.lines)
            continue
        flush()
        if meter.fits(st["count"], st["words"], c, w):
            add(b.lines)
            continue
        for ln in b.lines:  # an oversized block is cut by line
            lc, lw = meter.cost(ln), meter.words(ln)
            if not meter.fits(st["count"], st["words"], lc, lw) and has_content():
                flush()
            add([ln])
    if st["cur"]:
        chunks.append(st["cur"])
    return ["\n".join(c) for c in chunks]


def _place_table(b, meter, st, flush, add, has_content):
    head = b.pre + b.header
    hc, hw = (sum(meter.cost(x) for x in head), sum(meter.words(x) for x in head))
    rc = [meter.cost(r) for r in b.rows]
    rw = [meter.words(r) for r in b.rows]

    def whole_fits():
        return (len(b.rows) <= (meter.table_rows if meter.table_rows is not None else len(b.rows))
                and meter.fits(st["count"], st["words"], hc + sum(rc), hw + sum(rw)))

    if whole_fits():
        add(head + b.rows)
        return
    flush()
    if whole_fits():
        add(head + b.rows)
        return
    hdr = b.header
    i, first = 0, True
    while i < len(b.rows) or first:
        top = (b.pre if first else []) + hdr
        add(top)
        k = 0
        while i + k < len(b.rows):
            if meter.table_rows is not None and k >= meter.table_rows:
                break
            if k >= 1 and not meter.fits(st["count"], st["words"], rc[i + k], rw[i + k]):
                break
            add([b.rows[i + k]])
            k += 1
        i += k
        first = False
        if i < len(b.rows):
            flush()


# ---- pages

@dataclass
class Page:
    page_id: str
    role: str
    title: str
    body: str
    slide_type: Optional[str] = None
    plan_id: Optional[str] = None
    section_id: Optional[str] = None
    figure: Optional[str] = None
    sources: List[str] = field(default_factory=list)
    notes: str = ""
    continued: bool = False
    # what export needs; not part of the JSON
    _refs: list = field(default_factory=list, repr=False, compare=False)
    _leaf: Any = field(default=None, repr=False, compare=False)
    _item: Any = field(default=None, repr=False, compare=False)
    _fig_idx: int = field(default=0, repr=False, compare=False)


def page_json(page) -> dict:
    return {"page_id": page.page_id, "role": page.role, "title": page.title, "body": page.body,
            "slide_type": page.slide_type, "plan_id": page.plan_id, "section_id": page.section_id,
            "figure": page.figure, "sources": list(page.sources), "notes": page.notes, "continued": page.continued}


def _maps_image(spec) -> bool:
    return isinstance(spec, dict) and "image" in (spec.get("placeholders") or {})


def page_role(slide_type, has_figure, roles=None) -> str:
    """The mapping role for a page: the slide type's own role when the mapping has it (and, for a figure, it maps an
    image); otherwise concept-with-figure or concept."""
    spec = (roles or {}).get(slide_type)
    if isinstance(spec, dict) and (not has_figure or _maps_image(spec)):
        return slide_type
    return "concept-with-figure" if has_figure else "concept"


def _clean(text) -> str:
    return ASSET_REF.sub("", MARKDOWN_IMAGE.sub("", text)).strip()


def figure_segments(markdown):
    """[(body without image markup, figure ref or None)]. The first figure goes with the first segment wherever it
    sits; each later figure starts a new segment at its position. Formulas only: stacked into one figure."""
    from src.publishing.formula import merge_formula_refs
    text = markdown or ""
    found = sorted([(m.start(), m.group(1)) for m in MARKDOWN_IMAGE.finditer(text)]
                   + [(m.start(), m.group(1)) for m in ASSET_REF.finditer(text)])
    refs = [r for _, r in found]
    if not refs:
        return [(_clean(text), None)]
    if len(refs) > 1:
        merged = merge_formula_refs(refs)
        if merged is not None:
            return [(_clean(text), merged)]
    cuts = [p for p, _ in found[1:]]
    edges = [0] + cuts + [len(text)]
    return [(_clean(text[edges[k]:edges[k + 1]]), refs[k]) for k in range(len(refs))]


def _plan_pages(plan_id, title, slide_type, segments, caps, section_id, roles, sources, refs=None,
                leaf=None, leaf_notes=None, item=None) -> List[Page]:
    cap = caps[slide_type if slide_type in caps else "documentary"]
    pages: List[Page] = []
    for si, (body, figure) in enumerate(segments):
        for ci, chunk in enumerate(split_text(body, cap)):
            fig = figure if ci == 0 else None
            first = not pages
            p = Page(f"{plan_id}:{len(pages) + 1}", page_role(slide_type, fig is not None, roles),
                     title if first else title + CONT_SUFFIX, chunk, slide_type, plan_id, section_id, fig,
                     list(sources), "", not first, list(refs or []), leaf, item, si)
            if leaf is not None:
                p.notes = notes_text(replace(leaf, notes=(leaf_notes or "") if first else "", sources=list(refs or [])))
            pages.append(p)
    return pages


def _segments(title, markdown):
    """figure_segments with a heading that repeats the plan's title dropped from each (as the exporter always has)."""
    return [(drop_repeated_title(title, body), fig) for body, fig in figure_segments(markdown)]


def plan_pages(plans, caps, section_id=None, roles=None, section_title=None) -> List[Page]:
    """Pages for plans given as dicts (id, title, slide_type, content_markdown, source_slide_ids), in order."""
    out: List[Page] = []
    for p in plans:
        title = p.get("title") or section_title or ""
        out += _plan_pages(p["id"], title, p.get("slide_type") if p.get("slide_type") in SLIDE_TYPES else "documentary",
                           _segments(title, p.get("content_markdown") or ""), caps, section_id, roles, p.get("source_slide_ids") or [])
    return out


# ---- the whole deck

@dataclass
class Params:
    caps: Dict[str, dict]
    roles: Optional[dict] = None
    max_summary: int = DEFAULT_MAX_SUMMARY_ITEMS
    section_body: bool = True


def params_from_mapping(mapping) -> Params:
    ms = getattr(mapping, "max_summary_items", DEFAULT_MAX_SUMMARY_ITEMS)
    return Params(capacities(mapping), mapping.roles, ms if _whole(ms, 1) else DEFAULT_MAX_SUMMARY_ITEMS,
                  mapping.section_body)


def legacy_params(max_bullets=DEFAULT_MAX_BULLETS, max_summary=DEFAULT_MAX_SUMMARY_ITEMS, section_body=True) -> Params:
    caps = capacities()
    caps["documentary"]["lines"] = max_bullets
    return Params(caps, None, max_summary, section_body)


def _count_cap(caps):
    return {"lines": caps["documentary"]["lines"], "chars_per_line": None, "words": None, "table_rows": None}


def _leaf_pages(leaf, params) -> List[Page]:
    if leaf.plans:
        plans = [(p, _segments(p.title, p.markdown)) for p in leaf.plans]
    else:  # a leaf with no plans of its own is one plan: its body and first figure
        one = Plan(f"{leaf.id}/1", leaf.title, leaf.slide_type, leaf.body, list(leaf.sources))
        plans = [(one, [(drop_repeated_title(leaf.title, leaf.body), leaf.figure.ref if leaf.figure else None)])]
    pages: List[Page] = []
    for p, segs in plans:
        pages += _plan_pages(p.id, p.title, p.slide_type, segs, params.caps, leaf.id, params.roles,
                             [s.slide_id for s in p.sources], p.sources, leaf, leaf.notes if not pages else "", leaf)
    return pages


def deck_pages(course, params=None) -> List[Page]:
    """Every page of the deck in export order. `params` is a Params, a Mapping, or None for the defaults."""
    if params is None:
        params = legacy_params()
    elif not isinstance(params, Params):
        params = params_from_mapping(params)
    pages: List[Page] = []
    for role, item in iter_slides(course):
        if role == "title":
            pages.append(Page("title", "title", course.title, title_body(course), _item=item))
        elif role == "section":
            if not (params.section_body and (item.body or "").strip()):
                continue
            for i, chunk in enumerate(split_text(drop_repeated_title(item.title, item.body), _count_cap(params.caps))):
                pages.append(Page(f"section:{item.id}:{i + 1}", "section", item.title + (CONT_SUFFIX if i else ""),
                                  chunk, section_id=item.id, continued=bool(i), _item=item))
        elif role == "summary":
            shown, rest = summary_items(course, params.max_summary)
            chunks = ["\n".join("- " + c for c in part)
                      for part in even_split(shown, params.caps["documentary"]["lines"])]
            if rest:  # the line is not a bullet and does not count against the limit
                chunks[-1] += "\n" + more_in_notes(rest)
            for i, chunk in enumerate(chunks):
                last = i == len(chunks) - 1
                notes = "\n".join(rest) if last else ""
                pages.append(Page(f"summary:{i + 1}", "summary", "Summary" + (CONT_SUFFIX if i else ""), chunk,
                                  notes=notes, continued=bool(i), _item=SummaryPart("Summary" + (CONT_SUFFIX if i else ""),
                                                                                      chunk, notes)))
        elif role == "sources":
            pages.append(Page("sources", "sources", "Sources", sources_body(course),
                              notes="\n".join(format_deck_line(d) for d in decks(course)), _item=item))
        else:
            pages += _leaf_pages(item, params)
    return pages
