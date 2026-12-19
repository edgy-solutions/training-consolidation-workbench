import json
import os
import posixpath
import dspy
from typing import List, Dict, Any
from src.storage.neo4j import Neo4jClient
from src.storage.weaviate import WeaviateClient
from src.dspy_modules.synthesizer import ContentSynthesizer, SynthesisOutputError
from src.dspy_modules.config import shared_lm as lm
from src.publishing.concept_terms import concept_terms
from src.publishing.course import effective_concepts
from src.publishing import deck_template
from src.publishing.deck_export import load_mapping
from src.publishing.image_ids import qualify
from src.publishing.pagination import capacities
from src.workbench.alignment import Neo4jAlignmentStore
from src.workbench.slide_plans import joined_markdown, plans_view, stored_json, validate_plans


# The most slides one synthesis call is sent, and the most slide text; the rest are left out, weakest
# first, and the section says how many. Set from timed calls on the model (scripts/score_outline.py
# --time-synthesis, 9 Dec): 12, 36 and 77 slides each took under 70s, so time does not bound it; the
# output stayed near 2k chars whatever went in (2.4k at 12 slides, 1.7k at 77), so past a dozen or so
# slides each one gets less than a sentence. 16 covers the largest primary section of the test sets.
# WB_SYNTHESIS_SLIDE_CAP overrides the slide cap per deployment; SYNTHESIS_SLIDE_CAP is its default.
SYNTHESIS_SLIDE_CAP = 16
SYNTHESIS_CHAR_CAP = 4000
SYNTHESIS_ERROR_CHARS = 500  # the reason a failed synthesis keeps for the page


def synthesis_slide_cap() -> int:
    """The slide cap in force: WB_SYNTHESIS_SLIDE_CAP when it is a whole number of at least 1, else 16."""
    raw = (os.getenv("WB_SYNTHESIS_SLIDE_CAP") or "").strip()
    try:
        value = int(raw)
    except ValueError:
        return SYNTHESIS_SLIDE_CAP
    return value if value >= 1 else SYNTHESIS_SLIDE_CAP


def ordered_sources(slide_ids, stored_order) -> List[str]:
    """The section's source slides in their stored order (strongest evidence first, or the user's
    order once they map slides); any not in the stored list follow, in id order."""
    have = set(slide_ids)
    first = [x for x in dict.fromkeys(stored_order or []) if x in have]
    seen = set(first)
    return first + sorted(x for x in have if x not in seen)


def capped(slides_content, cap=None, max_chars=SYNTHESIS_CHAR_CAP):
    """(slides sent, count left out): the first `cap` slides (default: the cap in force), stopping
    before the slide that would take the text past max_chars. A slide is sent whole or not at all,
    never cut; the first slide is always sent whole, even past max_chars. Left out is only "not sent":
    the slides stay in the section."""
    cap = synthesis_slide_cap() if cap is None else cap
    kept, chars = [], 0
    for slide in slides_content[:cap]:
        chars += len(slide.get("text") or "")
        if kept and chars > max_chars:
            break
        kept.append(slide)
    return kept, len(slides_content) - len(kept)


# The rule an unset target follows; gov is asked (#45 item 1) whether it is the count sent (capped) or every source slide.
def default_slide_target(slide_target, slides_sent) -> int:
    """The slide target synthesis aims for: the section's own when it is a positive whole number, else the count sent."""
    ok = isinstance(slide_target, int) and not isinstance(slide_target, bool) and slide_target > 0
    return slide_target if ok else slides_sent


def _read_template_mapping():
    """The configured template's mapping, or None when it cannot be read (the defaults then apply)."""
    try:
        return load_mapping(deck_template.configured_mapping())
    except Exception as e:
        print(f"WARN: synthesis: the configured deck template mapping could not be read: {e}")
        return None


NODE_QUERY = """
MATCH (t:TargetNode {id: $id})
OPTIONAL MATCH (t)-[:DERIVED_FROM]->(s:Slide)
RETURN collect(s.id) as slide_ids,
       t.source_slide_ids as source_order,
       t.rationale as rationale,
       t.title as title,
       t.target_layout as target_layout,
       t.key_concepts as key_concepts,
       t.slide_target as slide_target,
       t.slide_plans as slide_plans,
       t.content_markdown as content_markdown
"""

# Synthesis replaces all of a section's plans. The write holds only if the plans and the content are still the
# ones read (a compare-and-set, as main.SAVE_PLANS_QUERY).
SAVE_SYNTHESIS_QUERY = """
MATCH (n:TargetNode {id: $id})
WHERE (($old IS NULL AND n.slide_plans IS NULL) OR n.slide_plans = $old)
  AND coalesce(n.content_markdown, '') = $old_content
SET n.slide_plans = $plans, n.content_markdown = $content, n.status = 'complete', n.synthesis_error = null,
    n.slides_synthesized = $sent, n.slides_left_out = $left_out
RETURN n.id AS id
"""

SAVE_TRIES = 3


def asset_menu(rows) -> Dict[str, List[Dict[str, Any]]]:
    """{slide_id: image assets} from content rows (id, elements JSON, course_id).

    Asset ids are '<deck>--<name>'; a row without a course_id offers none."""
    menu: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        course_id = row.get("course_id")
        if not course_id:
            continue
        elements = row.get("elements")
        if isinstance(elements, str):
            try:
                elements = json.loads(elements)
            except ValueError:
                elements = []
        found: Dict[str, Dict[str, Any]] = {}
        for el in elements or []:
            path = (el.get("metadata") or {}).get("image_path")
            if not path:
                continue
            base = posixpath.basename(path.replace("\\", "/"))
            asset_id = qualify(course_id, base)
            if asset_id not in found:
                found[asset_id] = {"asset_id": asset_id, "slide_id": row["id"], "type": "image",
                                   "description": (el.get("text") or "").strip() or base}
        menu[row["id"]] = list(found.values())
    return menu

SECTION_NOTES_QUERY = """
UNWIND $slide_ids AS sid
MATCH (sec:Section)-[:HAS_SLIDE]->(:Slide {id: sid})
WHERE coalesce(sec.summary, '') <> '' OR size(coalesce(sec.objectives, [])) > 0
RETURN sid AS slide_id, sec.id AS id, sec.title AS title, sec.level AS level, sec.start_page AS start_page, sec.end_page AS end_page, sec.summary AS summary, sec.objectives AS objectives
"""


SLIDE_TEACHES_QUERY = """
UNWIND $slide_ids AS sid
MATCH (s:Slide {id: sid})
OPTIONAL MATCH (s)-[t:TEACHES]->(k:Concept)
OPTIONAL MATCH (k)-[:ALIGNS_TO]->(cc:CanonicalConcept)
RETURN s.id AS id,
       collect(CASE WHEN k IS NULL THEN NULL ELSE {name: k.name, salience: t.salience, canonical: cc.name,
                                                    related_terms: t.related_terms} END) AS teaches
"""


def slides_content_from_rows(rows) -> List[Dict[str, Any]]:
    """The slides as synthesis sees them: each slide's elements as "[Type] text" lines (its text when it has
    no elements) and its asset menu. Slides with no text are left out."""
    menu = asset_menu(rows)
    slides_content = []
    for row in rows:
        s_id = row['id']
        elements_json = row.get('elements')
        text_fallback = row.get('text', '')

        formatted_text = ""

        if elements_json:
            try:
                elements = json.loads(elements_json)
                # Format elements into a rich string
                # e.g. [Title] Introduction
                #      [NarrativeText] The system consists of...
                for el in elements:
                    etype = el.get('type', 'Text')
                    etext = el.get('text', '')
                    if etext.strip():
                        formatted_text += f"[{etype}] {etext}\n"
            except:
                print(f"Warning: Failed to parse elements for slide {s_id}, using fallback.")
                formatted_text = text_fallback
        else:
            # Fallback for legacy slides without elements
            formatted_text = text_fallback

        if formatted_text:
            slides_content.append({"id": s_id, "text": formatted_text, "assets": menu.get(s_id, [])})
        else:
            print(f"Warning: No text found for slide {s_id}")

    return slides_content


def section_notes(rows) -> List[Dict[str, Any]]:
    """The source Section notes (summary, objectives) that speak for the slides.

    A slide has many Section parents, as ranges nest; its most specific one with notes speaks
    for it: deepest level, then narrowest span (an open end_page is widest), then smallest id."""
    best: Dict[Any, Any] = {}
    for row in rows:
        summary = (row.get("summary") or "").strip()
        objectives = [o.strip() for o in (row.get("objectives") or []) if isinstance(o, str) and o.strip()]
        if not summary and not objectives:
            continue
        start = row.get("start_page") or 0
        end = row.get("end_page")
        span = (end - start) if end else float("inf")
        key = (-(row.get("level") or 0), span, str(row.get("id")))
        slide_id = row.get("slide_id")
        if slide_id not in best or key < best[slide_id][0]:
            best[slide_id] = (key, row, summary, objectives)
    notes: Dict[Any, Dict[str, Any]] = {}
    for _, row, summary, objectives in best.values():
        notes.setdefault(row.get("id"), {"id": row.get("id"), "title": row.get("title"), "summary": summary,
                                         "objectives": objectives, "_start": row.get("start_page") or 0})
    ordered = sorted(notes.values(), key=lambda n: (n["_start"], str(n["id"])))
    for n in ordered:
        del n["_start"]
    return ordered

# DSPy configuration is handled in src.dspy_modules.config

class SynthesisService:
    def __init__(self):
        self.neo4j_client = Neo4jClient()
        self.weaviate_client = WeaviateClient()
        self.synthesizer = ContentSynthesizer()

    def synthesize_node(self, target_node_id: str, instruction: str):
        """
        Orchestrate the synthesis of a target node.
        1. Fetch source slide IDs from Neo4j
        2. Fetch slide text from Weaviate
        3. Call DSPy synthesizer
        4. Update Neo4j with result
        """
        print(f"Starting synthesis for node {target_node_id}...")
        
        try:
            # 1. Get source refs and section context (rationale, title, layout)
            result = self.neo4j_client.execute_query(NODE_QUERY, {"id": target_node_id})
            if not result or not result[0]['slide_ids']:
                print(f"No source slides found for node {target_node_id}")
                self._update_status(target_node_id, 'error', "No source slides found")
                return

            row = result[0]
            slide_ids = ordered_sources(result[0]['slide_ids'], result[0].get('source_order'))
            section_rationale = result[0].get('rationale', '')
            section_title = result[0].get('title', '')
            target_layout = result[0].get('target_layout', 'documentary')  # Default to documentary
            key_concepts = result[0].get('key_concepts') or []
            slide_target = result[0].get('slide_target')
            
            # 2. Get slide content (structured) from Neo4j (previously Weaviate)
            # We now prefer the structured 'elements' from Neo4j over flat text
            print(f"DEBUG: Fetching content for slide IDs: {slide_ids}")
            
            # Fetch elements json from Neo4j
            content_query = """
            UNWIND $slide_ids as sid
            MATCH (s:Slide {id: sid})
            OPTIONAL MATCH (c:Course)-[:HAS_SLIDE]->(s)
            RETURN s.id as id, s.elements as elements, s.text as text, c.id as course_id
            """
            content_results = self.neo4j_client.execute_query(content_query, {"slide_ids": slide_ids})
            
            rank = {sid: i for i, sid in enumerate(slide_ids)}
            content_results = sorted(content_results, key=lambda r: rank.get(r["id"], len(rank)))
            slides_content, left_out = capped(slides_content_from_rows(content_results))

            if not slides_content:
                print(f"No content found for any slides for node {target_node_id}")
                self._update_status(target_node_id, 'error', "No content found for source slides")
                return

            teaches = [t for r in self.neo4j_client.execute_query(SLIDE_TEACHES_QUERY, {"slide_ids": slide_ids})
                       for t in r.get("teaches") or [] if t]
            on_slides = [{"teaches": teaches}]
            concepts = effective_concepts({"key_concepts": key_concepts}, on_slides)[0]
            terms = concept_terms(concepts, on_slides, Neo4jAlignmentStore(self.neo4j_client))
            focus = [{"concept": c, "terms": terms[c][1:]} for c in concepts]

            notes = section_notes(self.neo4j_client.execute_query(SECTION_NOTES_QUERY, {"slide_ids": slide_ids}))

            # 3. Call Synthesizer with Retry Logic
            print(f"Synthesizing content from {len(slides_content)} slides...")

            target = default_slide_target(slide_target, len(slides_content))
            caps = capacities(_read_template_mapping())
            max_retries = 3
            result = None
            last_error = None

            for attempt in range(max_retries):
                try:
                    print(f"DEBUG: Synthesis attempt {attempt + 1}/{max_retries}")
                    # Pass section context (rationale, title, layout) along with slides and instruction
                    result = self.synthesizer(
                        slides_content,
                        instruction,
                        section_title=section_title,
                        section_rationale=section_rationale,
                        target_layout=target_layout,
                        section_notes=notes,
                        section_concepts=focus,
                        target_slides=target,
                        caps=caps,
                    )
                    if result:
                        break
                except SynthesisOutputError as e:
                    # One unusable answer is one model call, not three
                    print(f"Synthesis answer unusable: {e}")
                    self._update_status(target_node_id, 'error', str(e))
                    return
                except Exception as e:
                    print(f"DEBUG: Attempt {attempt + 1} failed: {e}")
                    last_error = e
                    import time
                    time.sleep(1) # Brief pause before retry

            if not result:
                raise last_error or Exception("Failed to synthesize content after retries")

            # Inspect DSPy history to see prompt and response in console
            try:
                lm.inspect_history(n=1)
            except Exception as e:
                print(f"Could not inspect DSPy history: {e}")

            print(f"Synthesis dropped: {result.get('dropped')}")
            slides = result.get('slides') or []
            if not slides:
                self._update_status(target_node_id, 'error', "The model returned no usable slides.")
                return

            plans = [{"id": f"{target_node_id}/{i}", "title": sl.get("title") or "",
                      "slide_type": sl.get("slide_type"), "content_markdown": sl.get("content_markdown") or "",
                      "source_slide_ids": list(sl.get("source_slide_ids") or []), "origin": "synthesized"}
                     for i, sl in enumerate(slides, start=1)]
            problems = validate_plans(plans, slide_ids)
            if problems:
                print(f"Synthesis plans invalid: {problems}")
                self._update_status(target_node_id, 'error', problems[0])
                return

            # 4. Update Neo4j: replace all the section's plans, if they are still the ones read
            joined = joined_markdown(section_title, plans)
            for attempt in range(SAVE_TRIES):
                node = {"id": target_node_id, "title": section_title, "content_markdown": row.get("content_markdown"),
                        "target_layout": target_layout, "slide_plans": row.get("slide_plans"),
                        "source_refs": slide_ids}
                rev = plans_view(node)["rev"]
                saved = self.neo4j_client.execute_query(SAVE_SYNTHESIS_QUERY, {
                    "id": target_node_id, "old": row.get("slide_plans") or None,
                    "old_content": row.get("content_markdown") or "",
                    "plans": stored_json(rev + 1, joined, plans), "content": joined,
                    "sent": len(slides_content), "left_out": left_out})
                if saved:
                    break
                print(f"Synthesis save {attempt + 1}/{SAVE_TRIES} found the section changed; reading it again")
                rows = self.neo4j_client.execute_query(NODE_QUERY, {"id": target_node_id})
                if not rows:
                    break
                row = rows[0]
            else:
                saved = None
            if not saved:
                self._update_status(target_node_id, 'error',
                                    "The section changed while it was being synthesized; try again.")
                return
            print(f"Synthesis complete for node {target_node_id}")

        except Exception as e:
            print(f"Synthesis failed: {e}")
            self._update_status(target_node_id, 'error', str(e))

    def _update_status(self, node_id: str, status: str, error_msg: str = None):
        # A failure keeps its reason on the section so the page can say what failed; the next run clears it
        query = """
        MATCH (n:TargetNode {id: $id})
        SET n.status = $status, n.synthesis_error = $error
        """
        error = None
        if status == 'error':
            error = (error_msg or "")[:SYNTHESIS_ERROR_CHARS] or None
        self.neo4j_client.execute_query(query, {"id": node_id, "status": status, "error": error})

    def _update_result(self, node_id: str, content: str, slides_sent: int = None, slides_left_out: int = 0):
        query = """
        MATCH (n:TargetNode {id: $id}) 
        SET n.content_markdown = $content, n.status = 'complete', n.synthesis_error = null,
            n.slides_synthesized = $sent, n.slides_left_out = $left_out
        """
        self.neo4j_client.execute_query(query, {"id": node_id, "content": content,
                                                "sent": slides_sent, "left_out": slides_left_out})

    def close(self):
        self.neo4j_client.close()
