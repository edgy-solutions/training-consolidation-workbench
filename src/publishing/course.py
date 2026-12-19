"""The consolidated course the deck exporter takes as input (docs/contracts/deck-template.md section 3)."""
import re
from dataclasses import dataclass, field, replace
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

from src.publishing.image_ids import ImageRefError, deck_prefix, image_objects, list_generated_objects, split


class DeckExportError(Exception):
    """Every export failure: one exception listing all the problems found."""

    def __init__(self, problems: List[str]):
        self.problems = list(problems)
        super().__init__("deck export failed:\n- " + "\n- ".join(self.problems))


@dataclass
class SourceRef:
    course_id: str
    filename: str
    number: int
    slide_id: str


@dataclass
class Figure:
    ref: str


@dataclass
class Plan:
    """One planned slide of a leaf: markdown holds its image markup; sources are what it draws on."""
    id: str
    title: str
    slide_type: str
    markdown: str
    sources: List[SourceRef] = field(default_factory=list)


@dataclass
class Leaf:
    id: str
    title: str
    concepts: List[str]
    body: str
    notes: str
    figure: Optional[Figure]
    sources: List[SourceRef]
    role: str = "technical"
    # A leaf with no plans of its own is one plan made of its title, body, first figure and sources, of this type.
    plans: List[Plan] = field(default_factory=list)
    slide_type: str = "documentary"


@dataclass
class Section:
    id: str
    title: str
    children: list = field(default_factory=list)
    body: str = ""


@dataclass
class Course:
    title: str
    children: list = field(default_factory=list)
    slides_sha256: Optional[str] = None


REVISITING_ROLES = {"introduction", "mandatory_safety", "mandatory_assessment"}

# alt text may hold escaped brackets (a formula's LaTeX, e.g. \sqrt\[3\]{x})
MARKDOWN_IMAGE = re.compile(r"!\[(?:\\.|[^\]\\])*\]\(\s*([^)\s]+)[^)]*\)")
ASSET_REF = re.compile(r"\{\{\s*([^{}\s]+)\s*\}\}")


def iter_leaves(course):
    def walk(children):
        for c in children:
            if isinstance(c, Section):
                yield from walk(c.children)
            else:
                yield c
    yield from walk(course.children)


def iter_slides(course):
    """(role, item) in export order, including the generated title, summary and sources slides."""
    def walk(children):
        for c in children:
            if isinstance(c, Section):
                yield "section", c
                yield from walk(c.children)
            else:
                yield ("concept-with-figure" if c.figure else "concept"), c

    yield "title", course
    yield from walk(course.children)
    yield "summary", course
    yield "sources", course


def course_concepts(course) -> List[str]:
    """Each concept once, in order of first appearance."""
    return list(dict.fromkeys(c for leaf in iter_leaves(course) for c in leaf.concepts))


def concept_overlaps(course) -> List[Dict]:
    """Concepts named by two or more concept-role leaves (leaves of a revisiting role are not counted)."""
    where: Dict[str, List[dict]] = {}
    for leaf in iter_leaves(course):
        if leaf.role in REVISITING_ROLES:
            continue
        for c in leaf.concepts:
            where.setdefault(c, []).append({"id": leaf.id, "title": leaf.title})
    return [{"concept": c, "sections": secs} for c, secs in where.items() if len(secs) > 1]


def _decks_of(sources):
    out: Dict[str, Dict] = {}
    for s in sources:
        e = out.setdefault(s.course_id, {"course_id": s.course_id, "filename": s.filename, "numbers": set()})
        e["numbers"].add(s.number)
    return [{**e, "numbers": sorted(e["numbers"])} for e in out.values()]


def decks(course) -> List[Dict]:
    """Source decks in order of first citation, each with its cited slide numbers ascending."""
    out: Dict[str, Dict] = {}
    for leaf in iter_leaves(course):
        for d in _decks_of(leaf.sources):
            e = out.setdefault(d["course_id"], {"course_id": d["course_id"], "filename": d["filename"], "numbers": set()})
            e["numbers"].update(d["numbers"])
    return [{**e, "numbers": sorted(e["numbers"])} for e in out.values()]


def _slides_text(numbers):
    return ("slide " if len(numbers) == 1 else "slides ") + ", ".join(str(n) for n in numbers)


def format_citation(sources) -> str:
    """Contract section 4."""
    ds = _decks_of(sources)
    if len(ds) == 1 and len(ds[0]["numbers"]) == 1:
        return f"Source: {ds[0]['filename']}, {_slides_text(ds[0]['numbers'])}"
    return "Sources: " + "; ".join(f"{d['filename']}, {_slides_text(d['numbers'])}" for d in ds)


def format_deck_line(deck) -> str:
    return f"{deck['filename']}: {_slides_text(deck['numbers'])}"


def title_body(course) -> str:
    n = len(decks(course))
    return f"Consolidated from {n} source deck" + ("" if n == 1 else "s")


def notes_text(leaf) -> str:
    """Leaf notes, then the citation line, then the Concepts line, which is always last."""
    lines = [leaf.notes] if leaf.notes else []
    if leaf.sources:
        lines.append(format_citation(leaf.sources))
    lines.append("Concepts: " + "; ".join(leaf.concepts))
    return "\n".join(lines)


def sources_body(course) -> str:
    """The sources slide's face: counts only, never a filename (the filename lines go in its notes)."""
    ds = decks(course)
    n, m = len(ds), sum(len(d["numbers"]) for d in ds)
    return f"{n} source deck{'' if n == 1 else 's'}, {m} cited slide{'' if m == 1 else 's'}"


DEFAULT_MAX_BULLETS = 5
DEFAULT_MAX_SUMMARY_ITEMS = 12
CONT_SUFFIX = " (cont.)"
_HEADING = re.compile(r"^#+\s+")


def _is_heading(line) -> bool:
    return bool(_HEADING.match(line.strip()))


def _indent(line) -> int:
    expanded = line.replace("\t", "    ")
    return len(expanded) - len(expanded.lstrip())


def _norm_title(text) -> str:
    return " ".join(text.casefold().split())


def drop_repeated_title(title, body) -> str:
    """The body without any heading line (any level) that repeats the slide title (case and spacing ignored),
    when other lines remain; otherwise the body unchanged. A heading that differs from the title stays: it is reviewed text."""
    lines = (body or "").splitlines()
    rest = [ln for ln in lines
            if not (_is_heading(ln) and _norm_title(_HEADING.sub("", ln.strip())) == _norm_title(title))]
    if len(rest) == len(lines) or not any(ln.strip() for ln in rest):
        return body
    return "\n".join(rest)


def split_bullets(body, max_bullets) -> List[str]:
    """Chunks of a body holding at most max_bullets lines each. A heading counts 0 and stays with what follows it;
    a bullet and its indented lines stay together unless that block alone is over the limit, which is cut by line.
    This is the pagination module's count mode."""
    from src.publishing.pagination import split_text
    return split_text(body, {"lines": max_bullets, "chars_per_line": None, "words": None, "table_rows": None})


@dataclass
class SummaryPart:
    title: str
    body: str
    notes: str = ""


def summary_items(course, max_items) -> Tuple[List[str], List[str]]:
    """(shown, rest): the course's concepts in order, the first max_items for the summary face and the remainder."""
    concepts = course_concepts(course)
    return concepts[:max_items], concepts[max_items:]


def even_split(items, max_per) -> List[List[str]]:
    """items over the fewest chunks of at most max_per, the earlier chunks taking one more when they don't divide."""
    k = max(1, -(-len(items) // max_per))
    size, extra = divmod(len(items), k)
    out, at = [], 0
    for i in range(k):
        n = size + (i < extra)
        out.append(items[at:at + n])
        at += n
    return out


def more_in_notes(rest) -> str:
    """The line that ends the summary face when concepts remain, or "" when none do."""
    return f"+{len(rest)} more in notes" if rest else ""


def _section_has_slide(item, section_body) -> bool:
    return bool(section_body and (item.body or "").strip())


def skipped_sections(course, section_body=True) -> List[Dict]:
    """{"id", "title"} for each section that gets no slide, in order: it has no body, or the mapping maps no section body."""
    return [{"id": item.id, "title": item.title} for role, item in iter_slides(course)
            if role == "section" and not _section_has_slide(item, section_body)]


def deck_slides(course, max_bullets=DEFAULT_MAX_BULLETS, max_summary=DEFAULT_MAX_SUMMARY_ITEMS, section_body=True):
    """(role, item) in export order: the legacy view of pagination.deck_pages (one splitter, there).
    A leaf page yields a copy of the leaf with that page's title, body, figure and notes; a section page a copy of the
    section; the summary a SummaryPart; the title and sources pages the course."""
    from src.publishing.pagination import deck_pages, legacy_params
    for page in deck_pages(course, legacy_params(max_bullets, max_summary, section_body)):
        if page.plan_id is not None:
            leaf = page._leaf
            first = page.plan_id == _first_plan_id(leaf) and not page.continued
            yield page.role, replace(leaf, title=page.title, body=page.body, sources=list(page._refs),
                                     figure=Figure(page.figure) if page.figure else None,
                                     notes=leaf.notes if first else "")
        elif page.role == "section":
            yield "section", replace(page._item, title=page.title, body=page.body)
        else:
            yield page.role, page._item


def _first_plan_id(leaf) -> str:
    return leaf.plans[0].id if leaf.plans else f"{leaf.id}/1"


def split_body_and_figure(markdown):
    """(body without image markup, image refs in the order they appear)."""
    text = markdown or ""
    found = sorted(
        [(m.start(), m.group(1)) for m in MARKDOWN_IMAGE.finditer(text)]
        + [(m.start(), m.group(1)) for m in ASSET_REF.finditer(text)]
    )
    body = ASSET_REF.sub("", MARKDOWN_IMAGE.sub("", text)).strip()
    return body, [r for _, r in found]


def _order_key(n):
    o = n.get("order")
    return (o is None, o if o is not None else 0, n["id"])


def outline(project, nodes):
    """children_of(parent_id) for the outline: ordered, unassigned nodes dropped. None is the top level."""
    by_parent: Dict[Optional[str], List[dict]] = {}
    ids = {n["id"] for n in nodes}
    for n in nodes:
        p = n.get("parent_id")
        if p == project["id"] or p not in ids:
            p = None
        by_parent.setdefault(p, []).append(n)

    def children_of(pid):
        return [n for n in sorted(by_parent.get(pid, []), key=_order_key) if not n.get("is_unassigned")]

    return children_of


def iter_leaf_nodes(project, nodes):
    """(node, role) for each leaf in outline order. The role is the top-level ancestor's section_type."""
    children_of = outline(project, nodes)

    def walk(pid, role):
        for n in children_of(pid):
            r = role or n.get("section_type") or "technical"
            if children_of(n["id"]):
                yield from walk(n["id"], r)
            else:
                yield n, r

    yield from walk(None, None)


def unfinished_sections(project, nodes):
    """([{id, title}] of leaves with no source slides or an empty body, number of leaves)."""
    leaves = list(iter_leaf_nodes(project, nodes))
    out = [{"id": n["id"], "title": n.get("title") or ""} for n, _ in leaves
           if not n.get("source_refs") or not split_body_and_figure(n.get("content_markdown"))[0]]
    return out, len(leaves)


def effective_concepts(node, slides):
    """(concepts, inherited): key_concepts, else the slides' teaches by descending salience."""
    concepts = list(dict.fromkeys(c for c in (node.get("key_concepts") or []) if c))
    if concepts:
        return concepts, False
    teaches = [t for s in slides for t in (s.get("teaches") or [])]
    ranked = sorted(teaches, key=lambda t: -(t["salience"] if t.get("salience") is not None else float("-inf")))
    return list(dict.fromkeys(t["name"] for t in ranked if t.get("name"))), True


def build_course(project, nodes, lookup) -> Course:
    problems: List[str] = []
    children_of = outline(project, nodes)

    deck_ids = list(project.get("deck_ids") or [])
    slide_index: Dict[str, dict] = {}
    if not deck_ids:
        problems.append("the course records no source decks")
    for deck_id in deck_ids:
        found = lookup.deck_slides(deck_id)
        if found is None:
            problems.append(f"source deck '{deck_id}' was not found")
            continue
        for sl in found:
            slide_index.setdefault(sl["id"], sl)

    def convert(n, role):
        kids = children_of(n["id"])
        if kids:
            return Section(n["id"], n.get("title") or "", [convert(k, role) for k in kids],
                           split_body_and_figure(n.get("content_markdown"))[0])
        return make_leaf(n, role)

    def make_leaf(n, role):
        title = n.get("title") or ""
        where = f"'{title}'"
        sources, slides = [], []
        for sid in n.get("source_refs") or []:
            s = slide_index.get(sid)
            if s is None:
                problems.append(f"leaf {where}: source slide '{sid}' is not in any deck this course was built from")
                continue
            sources.append(SourceRef(s["course_id"], s["filename"], s["number"], sid))
            slides.append(s)
        if not n.get("source_refs"):
            problems.append(f"leaf {where}: has no source slides")
        concepts, _ = effective_concepts(n, slides)
        if not concepts:
            problems.append(f"leaf {where}: has no concepts")
        body, refs = split_body_and_figure(n.get("content_markdown"))
        if not body:
            problems.append(f"leaf {where}: the body is empty")
        if len(refs) > 1:
            from src.publishing.formula import merge_formula_refs
            merged = merge_formula_refs(refs)
            if merged is not None:
                refs = [merged]  # formulas only: stacked into one figure
        from src.workbench.slide_plans import plans_view
        view = plans_view(dict(n, id=n["id"]))
        plans: List[Plan] = []
        if view["stored"]:
            by_id = {s.slide_id: s for s in sources}
            for p in view["plans"]:
                plans.append(Plan(p["id"], p.get("title") or "", p["slide_type"], p.get("content_markdown") or "",
                                  [by_id[i] for i in p.get("source_slide_ids") or [] if i in by_id]))
        elif len(refs) > 1:  # several figures: the plan carries the markup so each can start its page
            plans.append(Plan(view["plans"][0]["id"], title, view["plans"][0]["slide_type"],
                              n.get("content_markdown") or "", list(sources)))
        slide_type = view["plans"][0]["slide_type"] if not view["stored"] else "documentary"
        return Leaf(n["id"], title, concepts, body, n.get("notes") or "", Figure(refs[0]) if refs else None, sources, role,
                    plans, slide_type)

    course = Course(project.get("title") or "",
                    [convert(n, n.get("section_type") or "technical") for n in children_of(None)])
    if problems:
        raise DeckExportError(problems)
    return course


class ReaderLookup:
    """Deck lookup over a SourceReader (fixture or multi-fixture)."""

    def __init__(self, reader):
        self.reader = reader
        self._filenames = None

    def _filename(self, course_id):
        if self._filenames is None:
            self._filenames = {c["id"]: c.get("filename") for c in self.reader.list_courses(None)}
        return self._filenames.get(course_id)

    def deck_slides(self, deck_id):
        """The deck's slides, or None when the reader does not know the deck."""
        if deck_id not in {c["id"] for c in self.reader.list_courses(None)}:
            return None
        filename = self._filename(deck_id) or deck_id
        out = []
        for row in self.reader.course_slides(deck_id):
            s = self.reader.slide(row["id"]) or {}
            out.append({
                "id": row["id"],
                "course_id": deck_id,
                "filename": filename,
                "number": row["number"],
                "teaches": [{"name": t["concept"], "salience": t.get("salience"), "related_terms": t.get("related_terms") or []}
                            for t in s.get("teaches") or []],
            })
        return out


class GraphLookup:
    """Deck lookup over Neo4j, read-only. `client.execute_query(query, params)` returns row dicts."""

    DECK = """
    MATCH (c:Course {id: $deck})-[:HAS_SLIDE]->(s:Slide)
    OPTIONAL MATCH (s)-[t:TEACHES]->(k:Concept)
    OPTIONAL MATCH (k)-[:ALIGNS_TO]->(cc:CanonicalConcept)
    RETURN c.id AS course_id, c.filename AS filename, s.id AS id, s.number AS number,
           collect(CASE WHEN k IS NULL THEN NULL ELSE {name: k.name, salience: t.salience, canonical: cc.name,
                                                    related_terms: t.related_terms} END) AS teaches
    """

    def __init__(self, client):
        self.client = client

    def deck_slides(self, deck_id):
        rows = self.client.execute_query(self.DECK, {"deck": deck_id})
        if not rows:
            return None
        return [{"id": r["id"], "course_id": r["course_id"], "filename": r["filename"] or r["course_id"],
                 "number": r["number"], "teaches": [t for t in r["teaches"] or [] if t]} for r in rows]


def _read_all(obj) -> bytes:
    try:
        return obj.read()
    finally:
        for name in ("close", "release_conn"):
            fn = getattr(obj, name, None)
            if fn:
                fn()


def _checked_name(name, prefixes):
    """The prefixed image name if it is '<deck>--<name>' of a recorded deck; otherwise ImageRefError."""
    parts = split(name)
    if parts is None:
        raise ImageRefError(f"image '{name}' carries no deck prefix; image ids are '<deck>--<name>'")
    if parts[0] not in prefixes:
        raise ImageRefError(
            f"image '{name}' names deck prefix '{parts[0]}', which is not a deck this course was built from")
    return parts


class FixtureImageResolver:
    """Resolves fixture image references through reader.asset(name); None when unknown.
    Image ids are '<deck>--<name>' of a deck the course records; anything else is refused."""

    EXTENSIONS = ("", ".png", ".jpg", ".jpeg")

    def __init__(self, reader, deck_ids):
        self.reader = reader
        self.prefixes = {deck_prefix(d) for d in deck_ids or []}

    def __call__(self, ref):
        ref = unquote((ref or "").strip())
        name = ref.rsplit("images/", 1)[-1] if "images/" in ref else ref.rsplit("/", 1)[-1]
        _checked_name(name, self.prefixes)
        # an asset_id has no extension: try the usual image ones
        for ext in self.EXTENSIONS if re.fullmatch(r"[\w\-]+", name) else ("",):
            got = self.reader.asset(name + ext)
            if got:
                return got[0]
        return None


class MinioImageResolver:
    """Resolves a source-contract image key, a presigned URL (key read from the path) or a /.../images/... key;
    a deck-prefixed image id resolves to the object of that deck whose key ends with /images/<name>."""

    def __init__(self, minio_client, bucket, deck_ids):
        self.client = minio_client
        self.bucket = bucket
        self.deck_ids = list(deck_ids or [])
        self.prefixes = {deck_prefix(d) for d in self.deck_ids}

    def _key(self, ref):
        ref = (ref or "").strip()
        if re.match(r"^https?://", ref):
            ref = unquote(urlparse(ref).path)
        ref = ref.lstrip("/")
        if ref.startswith(self.bucket + "/"):
            ref = ref[len(self.bucket) + 1:]
        return ref if "images/" in ref else None

    def _by_id(self, name):
        prefix, bare = _checked_name(name, self.prefixes)
        for deck in self.deck_ids:
            if deck_prefix(deck) != prefix:
                continue
            for obj in image_objects(list_generated_objects(self.client, self.bucket, deck)):
                if obj.object_name.endswith("/images/" + bare):
                    return obj.object_name
        return None

    def __call__(self, ref):
        ref = unquote((ref or "").strip())
        key = self._key(ref)
        if key is None:
            # a bare id: {{name}} or a markdown target without a path
            key = self._by_id(ref.rsplit("/", 1)[-1])
        if not key:
            return None
        try:
            return _read_all(self.client.get_object(self.bucket, key))
        except Exception:
            return None
