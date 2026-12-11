"""Score outline generation on a fixed set of fixture decks: what was placed, what was not, and why.

Runs the real GeneratorService.generate_skeleton. Only the graph is swapped for the fixture goldens:
FixtureGraph answers the two read queries the generator sends (recognised by a hash of their text,
so a changed query stops the scorer instead of being answered from a stale copy), and nothing is
persisted. Search is a local BM25 over slide text, standing in for the live BM25 over chunks
(`--search fixture` uses the fixture reader's word-overlap search instead).

The outline itself comes from the model, from a recording of an earlier model run, or from the
generator's own no-model fallback. The committed baseline (tests/fixtures/outline_score/
baseline-2026-12-08: one model run of gpt-oss-128k:120b) is what every change is compared against:

    B=tests/fixtures/outline_score/baseline-2026-12-08
    uv run python scripts/score_outline.py --replay $B --out tmp/outline-score/after   # placement change
    uv run python scripts/score_outline.py --record tmp/outline-score/new              # outline change (model)
    uv run python scripts/score_outline.py --harmonizer fallback                       # no model
    uv run python scripts/score_outline.py --compare $B/scores.json tmp/outline-score/after/scores.json

A placement change replays the baseline's outline, so both sides see the same one; a change to the
outline itself needs a fresh --record. The realistic sets (pair, four: slices of the long decks, see
SCENARIOS) came after that baseline and have their own, tests/fixtures/outline_score/
baseline-2026-12-09-realistic (one model run, the same model), which step 1 is scored against first;
a replay runs only the sets its recording holds, and --compare leads with pair when both sides have it. Model runs need the LLM env pointed at wb's assigned
endpoint. Each run writes <out>/scores.json and prints a summary. Reports list fixture deck folder
names and slide numbers, never slide text.

Each set also records its model calls next to the placement numbers: every attempt, its time, its
retries and the client's time limit (src/dspy_modules/llm_calls.py). A replay or fallback run did not
call the model, so its retries are unmeasured (None), never zero. A change that places more slides
but pushes a call past the limit is not an improvement.

`--time-synthesis 12,24,48 --scenario four --replay DIR` times one real synthesis call per slide
count, on the first N slides (strongest first) of the replayed outline's largest section, and writes
<out>/synthesis_times.json; it sets the cap on slides sent to synthesis.
"""
import argparse
import contextlib
import copy
import hashlib
import json
import math
import re
import statistics
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

FIXTURES = REPO / "tests" / "fixtures" / "training"

# The fixed deck sets. Folder names under tests/fixtures/training ("." is the root deck); "name:N"
# keeps the deck's first N slides (see sliced). dup-same-bytes-b is left out: it is the same bytes
# as -a, so the same course id.
# pair and four are the realistic sets, scored first: real use is two related decks of 30-60 slides
# that overlap. No mid-size fixture decks overlap (two share at most 2 concepts), so they are the
# first 40 slides of the long decks, which share about half their concepts (60-66 per pair).
# four adds the third long deck and one unrelated deck, the next size up.
SCENARIOS = {
    "pair": ["long-160-slides:40", "long-with-hidden-slides:40"],
    "four": ["long-160-slides:40", "long-with-hidden-slides:40", "long-with-blank-gaps:40",
             "nested-four-levels"],
    "nested": ["nested-three-levels", "nested-four-levels", "nested-sibling-same-title",
               "nested-empty-section"],
    "long": ["long-160-slides"],
    "edge": ["empty-blank-slide", "empty-no-metadata", "empty-title", "empty-whitespace-and-notes",
             "image-full-bleed", "image-multi-per-slide", "image-only-deck", "image-only-slide",
             "dup-concept-case", "dup-same-bytes-a", "dup-title-a", "dup-title-b"],
    "all": [".", "dup-concept-case", "dup-same-bytes-a", "dup-title-a", "dup-title-b",
            "empty-blank-slide", "empty-no-metadata", "empty-title", "empty-whitespace-and-notes",
            "image-full-bleed", "image-multi-per-slide", "image-only-deck", "image-only-slide",
            "long-160-slides", "long-with-blank-gaps", "long-with-hidden-slides",
            "nested-empty-section", "nested-four-levels", "nested-sibling-same-title",
            "nested-three-levels"],
}

# The generator's placement limits, mirrored here (a test keeps them equal). None means no limit.
SECTION_CAP = None       # slides kept per section
CONCEPTS_SEARCHED = None  # key concepts searched per section
HITS_PER_CONCEPT = 10    # hits kept per concept
EVIDENCE_FLOOR = 0.33    # raw evidence (sum of 1/(1+rank)) a section needs to claim a slide
SYNTHESIS_SLIDE_CAP = 16  # the default of WB_SYNTHESIS_SLIDE_CAP; a section with more is a split candidate
CONCEPTS_SHOWN = 15    # _fetch_source_outlines shows the model the top 15 per section

CAUSES = [
    ("not_even_parked", "its deck gave the model nothing, so the slide is not in the review list either"),
    ("no_text", "the slide has no text, so no search can find it"),
    ("cut_by_section_cap", f"a section's search found it, but past the {SECTION_CAP or 'no'}-slide cap"),
    ("below_evidence_floor", f"a section's search found it, but its evidence there was under {EVIDENCE_FLOOR}"),
    ("no_concept", "the slide teaches no concept, and no section's search found it"),
    ("not_shown_to_model", "none of its concepts reached the model (section dropped, or past the top 15)"),
    ("model_left_out", "its concepts were shown to the model, but no outline section kept them"),
    ("only_in_placeholder", "its concepts are only in a section marked as having no source data"),
    ("concept_past_first_5", f"its concepts are in a section, but past the first {CONCEPTS_SEARCHED or 'all'} searched"),
    ("past_hit_limit", f"searched for its concept, it matched, but ranked past the first {HITS_PER_CONCEPT} hits"),
    ("search_no_match", "searched for its concept, but the concept's words are not in its text"),
    ("other", "none of the above"),
]

_WORD = re.compile(r"\w+")
# Weaviate's "en" stopword preset, which its BM25 drops from queries.
_STOP = set("""a an and are as at be but by for if in into is it no not of on or such that the their then
there these they this to was will with""".split())


def _norm_query(q):
    return " ".join(q.split())


def _qhash(q):
    return hashlib.sha256(_norm_query(q).encode()).hexdigest()[:12]


def _key(name):
    """The clean_concepts identity of a concept name."""
    from src.services.generator_service import clean_concepts
    c = clean_concepts([name])
    if not c:
        return ""
    return " ".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in c[0].casefold().split())


# ---------------------------------------------------------------- graph ---

class FixtureGraph:
    """The generator's Neo4j reads, answered from fixture goldens the way the Cypher would."""

    # sha256[:12] of each query's whitespace-normalised text, as generator_service sends it today.
    OUTLINE_QUERY = "e66a9ffd4261"
    ALL_SLIDES_QUERY = "2d777b6f3b22"

    def __init__(self, readers):
        self.readers = {r.course_id: r for r in readers}
        self.unknown = []

    def execute_query(self, query, params=None):
        h = _qhash(query)
        params = params or {}
        if h == self.OUTLINE_QUERY:
            return self.outline_rows(params["source_ids"])
        if h == self.ALL_SLIDES_QUERY:
            return self.all_slides(params["course_ids"])
        self.unknown.append(h)
        raise RuntimeError(f"score_outline: the generator sent a query FixtureGraph does not mirror "
                           f"(sha {h}). Mirror it, then record its hash.\n{_norm_query(query)[:300]}")

    def close(self):
        pass

    @staticmethod
    def depth(r, sid):
        d, cur = 0, sid
        while cur in r._sections:
            d += 1
            cur = r._parent.get(cur)
        return d

    def targets(self, r):
        """(id, title, level, parent_section_id, slide ids) per row the Cypher's expansion gives."""
        if not r._sections:  # no HAS_SECTION path: the course itself, through Course-HAS_SLIDE
            return [(r.course_id, r.course.get("title"), 0, None, list(r._slides))]
        out = []
        for sid, n in r._sections.items():
            parent = r._parent.get(sid)
            out.append((sid, n.get("title"), self.depth(r, sid) - 1,
                        parent if parent in r._sections else None,
                        [x for x in r._section_slides.get(sid, []) if x in r._slides]))
        return out

    def outline_rows(self, source_ids):
        rows = []
        for sid in source_ids:
            r = self.readers.get(sid)
            if r is None:
                raise RuntimeError(f"score_outline: source id {sid} is not a fixture course id")
            bu = r.course.get("business_unit") or "Unknown"
            for tid, title, level, parent, slide_ids in self.targets(r):
                best = {}
                for s in slide_ids:
                    for t in r._teaches.get(s, []):
                        best[t["concept"]] = max(best.get(t["concept"], 0), t.get("salience") or 0)
                if not best:  # WHERE c_name IS NOT NULL
                    continue
                rows.append({"section_id": tid, "section_title": title, "level": level,
                             "parent_section_id": parent, "bu": bu, "course_id": r.course_id,
                             "concepts": [{"name": k, "score": v} for k, v in best.items()]})
        rows.sort(key=lambda x: (x["bu"], x["course_id"], x["level"], x["section_id"]))
        return rows

    def all_slides(self, course_ids):
        return [{"id": s["id"], "text": s.get("text")}
                for cid in course_ids for s in self.readers[cid]._slides.values()]


# --------------------------------------------------------------- search ---

class Bm25Search:
    """BM25 (k1 1.2, b 0.75, Weaviate's defaults) over slide text, stopwords dropped from queries."""

    def __init__(self, readers, k1=1.2, b=0.75):
        self.k1, self.b = k1, b
        self.docs = {}
        for r in readers:
            for s in r._slides.values():
                self.docs[s["id"]] = (r.course_id, Counter(_WORD.findall((s.get("text") or "").lower())))
        n = len(self.docs)
        self.avg = (sum(sum(c.values()) for _, c in self.docs.values()) / n) if n else 0
        df = Counter(t for _, c in self.docs.values() for t in c)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def ranked(self, query, course_ids):
        terms = [t for t in _WORD.findall((query or "").lower()) if t not in _STOP]
        out = []
        for sid, (cid, tf) in self.docs.items():
            if course_ids is not None and cid not in course_ids:
                continue
            length = sum(tf.values())
            score = 0.0
            for t in terms:
                f = tf.get(t, 0)
                if f:
                    score += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * length / (self.avg or 1)))
            if score > 0:
                out.append((-score, sid))
        return [sid for _, sid in sorted(out)]

    def search(self, query, course_ids, limit):
        return self.ranked(query, course_ids)[:limit]


class OverlapSearch:
    """The fixture reader's own search, with a full ranking for cause-finding."""

    def __init__(self, multi):
        self.multi = multi

    def ranked(self, query, course_ids):
        return self.multi.search(query, course_ids, 10 ** 9)

    def search(self, query, course_ids, limit):
        return self.multi.search(query, course_ids, limit)


class TracingSearch:
    """Records every search the generator makes, with the full ranking behind each."""

    def __init__(self, inner, teaching=None):
        self.inner = inner
        self.calls = []
        if teaching is not None:  # the generator asks the reader which slides teach the outline's concepts
            self.slides_teaching = teaching

    def search(self, query, course_ids, limit):
        hits = self.inner.search(query, course_ids, limit)
        self.calls.append({"query": query, "hits": list(hits),
                           "ranked": self.inner.ranked(query, course_ids)})
        return hits


# ------------------------------------------------------------- pipeline ---

def sliced(reader, n):
    """The reader cut to its first n slides, in place: the sections that start by slide n (end page
    clipped), and only the edges and concepts of what is kept. A section's COVERS and stored concept
    summary keep only concepts its kept slides teach, so the model is never shown a concept from a
    slide that is not in the deck."""
    keep = {i for i, s in reader._slides.items() if s["number"] <= n}
    taught = {i: {t["concept"] for t in reader._teaches.get(i, [])} for i in keep}
    reader._slides = {i: s for i, s in reader._slides.items() if i in keep}
    reader._teaches = {i: v for i, v in reader._teaches.items() if i in keep}
    sections = {}
    for sid, node in reader._sections.items():
        slides = [x for x in reader._section_slides.get(sid, []) if x in keep]
        start = node.get("start_page")
        if (start is not None and start <= n) or (start is None and slides):
            node = dict(node)
            if node.get("end_page") is not None:
                node["end_page"] = min(node["end_page"], n)
            sections[sid] = (node, slides)
    for sid, (node, slides) in sections.items():
        pool = slides if sid in reader._section_slides else keep
        allowed = set().union(*(taught[x] for x in pool)) if pool else set()
        if node.get("concept_summary") is not None:
            node["concept_summary"] = [c for c in node["concept_summary"] if c in allowed]
        reader._covers[sid] = [c for c in reader._covers.get(sid, []) if c["concept"] in allowed]
    reader._sections = {sid: node for sid, (node, _) in sections.items()}
    reader._section_slides = {sid: s for sid, (_, s) in sections.items() if sid in reader._section_slides}
    reader._covers = {sid: v for sid, v in reader._covers.items() if sid in sections}
    reader._parent = {c: p for c, p in reader._parent.items() if c in sections}
    used = {t["concept"] for v in reader._teaches.values() for t in v} |            {c["concept"] for v in reader._covers.values() for c in v}
    reader._concepts = [c for c in reader._concepts if c in used]
    return reader


def load_deck(spec):
    """A fixture deck by folder name, or its first N slides as "name:N"."""
    from src.workbench.fixture_reader import FixtureReader
    folder, _, n = spec.partition(":")
    reader = FixtureReader(FIXTURES / folder)
    return sliced(reader, int(n)) if n else reader


def run_scenario(name, decks, harmonizer_mode, recording, search_mode, log):
    import src.services.generator_service as gs
    from src.workbench.fixture_reader import MultiFixtureReader

    readers = [load_deck(d) for d in decks]
    deck_of = {s: d for d, r in zip(decks, readers) for s in r._slides}
    multi = MultiFixtureReader(readers)
    search = TracingSearch(Bm25Search(readers) if search_mode == "bm25" else OverlapSearch(multi),
                           teaching=multi.slides_teaching)
    graph = FixtureGraph(readers)
    seen = {}

    class Harmonizer:
        def __init__(self, template_name="standard"):
            self.template_name = template_name

        def __call__(self, source_outlines):
            seen["input"] = copy.deepcopy(source_outlines)
            seen["mode"] = harmonizer_mode
            if harmonizer_mode == "replay":
                out = copy.deepcopy(recording[name])
            elif harmonizer_mode == "fallback":
                out = real.__new__(real)._fallback_merge(source_outlines)
            else:
                from src.dspy_modules import llm_calls
                mark = llm_calls.mark()
                try:
                    out = real(template_name=self.template_name)(source_outlines)
                finally:  # every attempt, the failed ones included
                    seen["attempts"] = llm_calls.calls_since(mark)
            seen["output"] = copy.deepcopy(out)
            return out

    class ScoredService(gs.GeneratorService):
        def __init__(self):  # no store clients: the graph is the fixtures, search is traced
            self.reader = search
            self.neo4j_client = graph
            self.weaviate_client = None
            self.harmonizer = None
            self.calls = []

        def _find_matching_slides_iterative(self, key_concepts, allowed_course_ids=None, below_floor=None):
            before = len(search.calls)
            found = super()._find_matching_slides_iterative(key_concepts, allowed_course_ids, below_floor)
            self.calls.append({"searches": search.calls[before:], "kept": [s["slide_id"] for s in found]})
            return found

        def _persist_project(self, *a, **k):
            return None

    real = gs.OutlineHarmonizer
    gs.OutlineHarmonizer = Harmonizer
    svc = ScoredService()
    t0 = time.time()
    try:
        with contextlib.redirect_stdout(log):
            result = svc.generate_skeleton([r.course_id for r in readers], title=f"score:{name}")
    finally:
        gs.OutlineHarmonizer = real
    seconds = round(time.time() - t0, 1)
    return score(name, decks, readers, deck_of, result, svc.calls, seen, seconds)


# ---------------------------------------------------------------- score ---

def shown_sections(outlines):
    ids = set()

    def walk(items):
        for s in items:
            ids.add(s["id"])
            walk(s.get("subsections") or [])
    walk(outlines)
    return ids


def score(name, decks, readers, deck_of, result, calls, seen, seconds):
    from src.services.generator_service import clean_concepts

    sections = [s for s in result["sections"] if not s.get("is_unassigned")]
    unassigned = next((s for s in result["sections"] if s.get("is_unassigned")), None)
    all_slides = {s: r for r in readers for s in r._slides}

    placed = Counter(sl["slide_id"] for s in sections for sl in s.get("suggested_slides", []))
    unplaced = sorted(set(all_slides) - set(placed), key=lambda s: (deck_of[s], all_slides[s]._slides[s]["number"]))
    parked = {x["slide_id"] for x in (unassigned or {}).get("suggested_slides", [])}
    assert parked <= set(unplaced), "a parked slide was also placed"

    # what the model was shown
    outlines = seen.get("input") or []
    shown_ids = shown_sections(outlines)
    shown_keys = set()

    def collect(items):
        for s in items:
            shown_keys.update(_key(c) for c in s.get("concepts", []))
            collect(s.get("subsections") or [])
    collect(outlines)

    graph = FixtureGraph(readers)
    rows = {(r.course_id, x["section_id"]) for r in readers for x in graph.outline_rows([r.course_id])}
    src_sections = {"total": 0, "shown": 0, "no_title": 0, "no_concepts": 0, "parent_not_shown": 0}
    section_fate = {}
    for r in readers:
        for tid, title, level, parent, sids in graph.targets(r):
            src_sections["total"] += 1
            if tid in shown_ids:
                fate = "shown"
            elif (r.course_id, tid) not in rows:
                fate = "no_concepts"
            elif not title:
                fate = "no_title"
            else:
                fate = "parent_not_shown"
            src_sections[fate] += 1
            for s in sids:
                section_fate.setdefault(s, set()).add(fate)

    # what the outline kept and what was searched
    real_sections = [s for s in sections if not s.get("is_placeholder")]
    out_keys = {_key(c) for s in real_sections for c in s.get("key_concepts", [])}
    ph_keys = {_key(c) for s in sections if s.get("is_placeholder") for c in s.get("key_concepts", [])}
    searched_keys = {_key(c) for s in real_sections for c in clean_concepts(s.get("key_concepts"))[:CONCEPTS_SEARCHED]}
    hit_somewhere, cut = set(), set()
    for c in calls:
        uniq = list(dict.fromkeys(h for q in c["searches"] for h in q["hits"]))
        hit_somewhere.update(uniq)
        cut.update(uniq[SECTION_CAP:] if SECTION_CAP else [])
    queries = defaultdict(list)
    for c in calls:
        for q in c["searches"]:
            queries[_key(q["query"])].append(q)

    suggestion_of = {u["slide_id"]: u for u in (unassigned or {}).get("unplaced_suggestions", [])}
    detail = []
    for s in unplaced:
        r = all_slides[s]
        slide = r._slides[s]
        keys = {_key(t["concept"]) for t in r._teaches.get(s, [])}
        why = ""
        if s not in parked:
            cause = "not_even_parked"
        elif not (slide.get("text") or "").strip():
            cause = "no_text"
        elif s in cut:
            cause = "cut_by_section_cap"
        elif s in hit_somewhere:
            cause = "below_evidence_floor"
        elif not keys:
            cause = "no_concept"
        elif not keys & shown_keys:
            cause = "not_shown_to_model"
            fates = section_fate.get(s, set()) - {"shown"}
            why = ",".join(sorted(fates)) if fates and "shown" not in section_fate.get(s, set()) else "past_top_15"
        elif not keys & (out_keys | ph_keys):
            cause = "model_left_out"
        elif not keys & out_keys:
            cause = "only_in_placeholder"
        elif not keys & searched_keys:
            cause = "concept_past_first_5"
        else:
            ranks = [q["ranked"].index(s) for k in keys & searched_keys for q in queries.get(k, [])
                     if s in q["ranked"]]
            cause = "past_hit_limit" if ranks else "search_no_match"
            why = f"best rank {min(ranks) + 1}" if ranks else ""
        detail.append({"deck": deck_of[s], "slide": slide["number"], "cause": cause, "why": why,
                       "suggested_kind": (suggestion_of.get(s) or {}).get("kind")})

    # fit: does a placed slide teach one of the key concepts of the section it was placed in?
    teaches = {s: {_key(t["concept"]) for t in r._teaches.get(s, [])} for s, r in all_slides.items()}
    placements = fit_placements = 0
    fit_slides = set()
    for sec in real_sections:
        keys = {_key(c) for c in sec.get("key_concepts", [])}
        for sl in sec.get("suggested_slides", []):
            placements += 1
            if teaches[sl["slide_id"]] & keys:
                fit_placements += 1
                fit_slides.add(sl["slide_id"])
    also = sum(len(sec.get("also_relevant", [])) for sec in real_sections)

    # suggested homes for the unplaced: does the slide teach a key concept of the section suggested for it?
    suggested = suggested_fit = 0
    by_kind = {}
    for u in suggestion_of.values():
        row = by_kind.setdefault(u["kind"], {"n": 0, "fit": 0})
        row["n"] += 1  # every unplaced slide, by kind; no_text and none carry no section, so no fit
        idx = u.get("section_index")
        if idx is None:
            continue
        suggested += 1
        sec_keys = {_key(c) for c in result["sections"][idx].get("key_concepts", [])}
        if teaches.get(u["slide_id"], set()) & sec_keys:
            suggested_fit += 1
            row["fit"] += 1

    per_section = [len(s.get("suggested_slides", [])) for s in real_sections]
    levels = Counter(s.get("level", 0) or 0 for s in sections)
    return {
        "scenario": name, "decks": decks, "seconds": seconds,
        "slides": {"ingested": len(all_slides), "placed": len(placed), "unplaced": len(unplaced),
                   "in_review_list": len(parked),
                   "placed_more_than_once": sum(1 for v in placed.values() if v > 1),
                   "placed_fit": len(fit_slides), "placements": placements,
                   "placements_fit": fit_placements, "also_relevant": also,
                   "unplaced_suggested": suggested, "unplaced_suggested_fit": suggested_fit},
        "unplaced_suggestions_by_kind": by_kind,
        "unplaced_by_cause": dict(Counter(d["cause"] for d in detail).most_common()),
        "outline": {"sections": len(sections), "by_level": {str(k): v for k, v in sorted(levels.items())},
                    "placeholders": sum(1 for s in sections if s.get("is_placeholder")),
                    "with_no_slides": sum(1 for n in per_section if n == 0),
                    "at_cap": sum(1 for n in per_section if SECTION_CAP and n >= SECTION_CAP),
                    "split_candidates": sum(1 for n in per_section if n > SYNTHESIS_SLIDE_CAP)},
        "slides_per_section": ({"min": min(per_section), "median": statistics.median(per_section),
                                "max": max(per_section), "mean": round(statistics.mean(per_section), 2)}
                               if per_section else {}),
        "source_sections": src_sections,
        "model": model_calls(seen),
        "unplaced": detail,
        "_outline": seen.get("output"),
    }


def model_calls(seen):
    """Time and retries of the model calls behind this outline, next to the placement numbers.
    `retries` is None when the model was not called (replay, fallback): unmeasured, not zero."""
    out = {"mode": seen.get("mode"),
           "input_chars": len(json.dumps(seen.get("input") or [], ensure_ascii=False))}
    attempts = seen.get("attempts")
    if attempts is None:
        return {**out, "attempts": None, "retries": None, "seconds": None}
    failed = [a for a in attempts if a["outcome"] != "ok"]
    limit = max((a["timeout_s"] for a in attempts), default=None)
    return {**out, "attempts": len(attempts),
            "retries": sum(1 for a in attempts if a["attempt"] > 1),
            "failed": [f"{a['outcome']} after {a['seconds']}s" for a in failed],
            "seconds": round(sum(a["seconds"] for a in attempts), 1),
            "longest_attempt_s": max((a["seconds"] for a in attempts), default=None),
            "timeout_s": limit,
            "over_limit": any(a["seconds"] >= limit for a in attempts) if limit else False,
            "calls": attempts}


def model_line(m):
    if not m or m.get("attempts") is None:
        return f"model: not called ({(m or {}).get('mode') or 'not recorded'}); input {(m or {}).get('input_chars', '?')} chars"
    flag = " OVER THE TIME LIMIT" if m["over_limit"] else ""
    failed = f" [failed: {'; '.join(m['failed'])}]" if m["failed"] else ""
    return (f"model: {m['attempts']} attempts, {m['retries']} retries, {m['seconds']}s in all,"
            f" longest {m['longest_attempt_s']}s of a {m['timeout_s']:g}s limit{flag}{failed};"
            f" input {m['input_chars']} chars")


def model_brief(m):
    if not m or m.get("attempts") is None:
        return "not run" if m else "not recorded"
    return f"{m['seconds']}s/{m['retries']} retries" + (" OVER LIMIT" if m["over_limit"] else "")


# --------------------------------------------------------------- report ---

def summary(res):
    s, o, p = res["slides"], res["outline"], res["slides_per_section"]
    lines = [f"## {res['scenario']}  ({len(res['decks'])} decks, {res['seconds']}s)",
             f"slides: {s['ingested']} ingested, {s['placed']} placed, {s['unplaced']} unplaced"
             f" ({s['in_review_list']} in the review list, {s['placed_more_than_once']} placed more than once)",
             f"fit: {s['placed_fit']} placed slides teach a key concept of a section they are in;"
             f" {s['placements_fit']} of {s['placements']} placements; {s['also_relevant']} also-relevant listings",
             f"outline: {o['sections']} sections, by level {o['by_level']}, {o['placeholders']} placeholders,"
             f" {o['with_no_slides']} with no slides, {o['at_cap']} at the {SECTION_CAP or 'no'}-slide cap,"
             f" {o.get('split_candidates', '?')} split candidates (over {SYNTHESIS_SLIDE_CAP} slides)",
             f"slides per section: {p}",
             f"source sections: {res['source_sections']}",
             f"unplaced with a suggestion: {s.get('unplaced_suggested', '?')} of {s['unplaced']}"
             f" (fit {s.get('unplaced_suggested_fit', '?')}); by kind: "
             + (", ".join(f"{k} {v['n']}/{v['fit']}" for k, v in res.get("unplaced_suggestions_by_kind", {}).items())
                or "none"),
             model_line(res.get("model")),
             "unplaced by cause:"]
    for k, v in res["unplaced_by_cause"].items():
        lines.append(f"  {v:4d}  {k}")
    return "\n".join(lines)


def _fit(slides):
    """Placed slides that teach a key concept of their section; '?' for a run scored before fit was."""
    return slides.get("placed_fit", "?")


def compare(before, after):
    b = {r["scenario"]: r for r in json.loads(Path(before).read_text())["results"]}
    a = {r["scenario"]: r for r in json.loads(Path(after).read_text())["results"]}
    """Three lines. The first two are the lead set: `pair`, the realistic one, when both sides have it,
    else `all` (sets overlap, so they are never summed); the third is placed slides per set."""
    keys = [k for k in SCENARIOS if k in a and k in b]
    head = next((k for k in ("pair", "all") if k in keys), keys[0])
    x, y = b[head]["slides"], a[head]["slides"]
    print(f"{head}: placed {x['placed']} -> {y['placed']} of {y['ingested']} slides"
          f" (teach a key concept of their section {_fit(x)} -> {_fit(y)});"
          f" unplaced {x['unplaced']} -> {y['unplaced']}"
          f" (not in the review list {x['unplaced'] - x['in_review_list']} -> {y['unplaced'] - y['in_review_list']})"
          f"; unplaced suggested {x.get('unplaced_suggested', '?')} -> {y.get('unplaced_suggested', '?')}"
          f" (fit {x.get('unplaced_suggested_fit', '?')} -> {y.get('unplaced_suggested_fit', '?')})")
    o, p = b[head]["outline"], a[head]["outline"]
    m, n = b[head]["slides_per_section"], a[head]["slides_per_section"]
    print(f"{head}: sections {o['sections']} -> {p['sections']}, below top level"
          f" {o['sections'] - o['by_level'].get('0', 0)} -> {p['sections'] - p['by_level'].get('0', 0)};"
          f" slides per section median {m.get('median')} -> {n.get('median')}, max {m.get('max')} -> {n.get('max')}")
    print("placed by set (model time/retries): " + ", ".join(
        f"{k} {b[k]['slides']['placed']} -> {a[k]['slides']['placed']} of {a[k]['slides']['ingested']}"
        f" (fit {_fit(b[k]['slides'])} -> {_fit(a[k]['slides'])})"
        f" ({model_brief(b[k].get('model'))} -> {model_brief(a[k].get('model'))})" for k in keys))


# ------------------------------------------------------- synthesis time ---

def synthesis_pool(name, recording):
    """The largest section of a replayed outline, as synthesis would see it with no cap: every slide
    with evidence for it (before primary homes), strongest first, as content rows."""
    import src.services.generator_service as gs
    readers = [load_deck(d) for d in SCENARIOS[name]]
    rows = {i: {"id": i, "elements": s.get("elements"), "text": s.get("text"), "course_id": r.course_id}
            for r in readers for i, s in r._slides.items()}
    seen = {}
    real = gs.assign_primary_homes

    def spy(sections):
        seen["sections"] = copy.deepcopy(sections)
        real(sections)

    gs.assign_primary_homes = spy
    try:
        with open(REPO / "tmp" / "outline-score" / "pool.log", "w", encoding="utf-8") as log:
            run_scenario(name, SCENARIOS[name], "replay", recording, "bm25", log)
    finally:
        gs.assign_primary_homes = real
    section = max((s for s in seen["sections"] if not s.get("is_unassigned")),
                  key=lambda s: len(s["suggested_slides"]))
    return section, [rows[x["slide_id"]] for x in section["suggested_slides"]]


def time_synthesis(name, sizes, recording, out):
    """One real ContentSynthesizer call per size (the first N slides of the largest section's pool),
    timed from the LLM call log. dspy's cache is off, so every call reaches the model."""
    import dspy
    from src.dspy_modules import llm_calls
    from src.dspy_modules.config import shared_lm  # noqa: F401  (configures the LM)
    from src.dspy_modules.synthesizer import ContentSynthesizer
    from src.services.synthesis_service import slides_content_from_rows
    dspy.configure_cache(enable_disk_cache=False, enable_memory_cache=False)
    section, rows = synthesis_pool(name, recording)
    focus = [{"concept": c, "terms": []} for c in section.get("key_concepts") or []]
    runs, outputs = [], {}
    for n in sizes:
        slides = slides_content_from_rows(rows[:n])
        chars = sum(len(x["text"]) for x in slides)
        mark = llm_calls.mark()
        t0 = time.time()
        error, output = "", ""
        try:
            res = ContentSynthesizer()(slides, "Professional standard", section_title=section["title"],
                                       section_rationale=section.get("rationale", ""),
                                       section_notes=[], section_concepts=focus)
            output = json.dumps(res) if not isinstance(res, str) else res
        except Exception as e:  # a failed call is a measurement too
            error = f"{type(e).__name__}: {str(e)[:200]}"
        attempts = llm_calls.calls_since(mark)
        outputs[n] = output
        runs.append({"slides_asked": n, "slides_sent": len(slides), "input_chars": chars,
                     "seconds": round(time.time() - t0, 1), "output_chars": len(output), "error": error,
                     "attempts": [{k: a[k] for k in ("started_utc", "seconds", "outcome", "cache_hit")}
                                  for a in attempts]})
        print(f"{n} slides ({len(slides)} sent, {chars} chars): {runs[-1]['seconds']}s, "
              f"{len(attempts)} attempt(s), output {len(output)} chars{' ERROR ' + error if error else ''}",
              flush=True)
    from src.llm_settings import llm_settings
    (out / "synthesis_times.json").write_text(json.dumps(
        {"scenario": name, "section_slides": len(rows), "model": llm_settings().model,
         "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "runs": runs},
        indent=1), encoding="utf-8")
    # the synthesized text stays in tmp: reports give sizes and times, never slide-derived text
    (out / "synthesis_outputs.json").write_text(json.dumps(outputs, indent=1), encoding="utf-8")
    print(f"wrote {out / 'synthesis_times.json'}")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", action="append", choices=sorted(SCENARIOS), help="default: all scenarios")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--record", metavar="DIR", help="run the model and save its outlines to DIR")
    g.add_argument("--replay", metavar="DIR", help="reuse the outlines saved in DIR")
    g.add_argument("--harmonizer", choices=["model", "fallback"], default=None,
                   help="model (default) or the generator's no-model fallback")
    g.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"), help="three-line before/after")
    ap.add_argument("--search", choices=["bm25", "fixture"], default="bm25")
    ap.add_argument("--time-synthesis", metavar="N,N,...",
                    help="with --replay and one --scenario: time one synthesis call per slide count")
    ap.add_argument("--out", default=str(REPO / "tmp" / "outline-score" / "latest"))
    args = ap.parse_args(argv)

    if args.compare:
        compare(*args.compare)
        return 0
    if args.time_synthesis:
        if not (args.replay and args.scenario and len(args.scenario) == 1):
            ap.error("--time-synthesis needs --replay DIR and one --scenario")
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        return time_synthesis(args.scenario[0], [int(x) for x in args.time_synthesis.split(",")],
                              json.loads((Path(args.replay) / "outlines.json").read_text()), out)
    mode = "replay" if args.replay else (args.harmonizer or "model")
    out = Path(args.record or args.out)
    out.mkdir(parents=True, exist_ok=True)
    recording = json.loads((Path(args.replay) / "outlines.json").read_text()) if args.replay else None
    # A replay runs the sets its recording holds; a set it lacks needs a --record first.
    names = args.scenario or [n for n in SCENARIOS if recording is None or n in recording]
    missing = [n for n in names if recording is not None and n not in recording]
    if missing:
        ap.error(f"{args.replay} has no outline for {', '.join(missing)}; record it first (--record)")
    results = []
    with open(out / "pipeline.log", "w", encoding="utf-8") as log:
        for n in names:
            results.append(run_scenario(n, SCENARIOS[n], mode, recording, args.search, log))
            print(summary(results[-1]) + "\n", flush=True)
    meta = {"harmonizer": mode, "search": args.search, "replayed_from": args.replay,
            "generated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if mode == "model":
        from src.llm_settings import llm_settings
        meta["model"] = llm_settings().model
    (out / "scores.json").write_text(json.dumps(
        {"meta": meta, "results": [{k: v for k, v in r.items() if k != "_outline"} for r in results]},
        indent=1), encoding="utf-8")
    if mode != "replay":
        (out / "outlines.json").write_text(json.dumps({r["scenario"]: r["_outline"] for r in results},
                                                      indent=1), encoding="utf-8")
    print(f"wrote {out / 'scores.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
