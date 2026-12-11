"""
Service for generating consolidated curricula from source materials.
"""
import json
import re
import uuid
import os
import yaml
from typing import List, Dict, Any, Optional
from dotenv import load_dotenv
from src.storage.neo4j import Neo4jClient
from src.storage.weaviate import WeaviateClient
from src.dspy_modules.outline_harmonizer import OutlineHarmonizer
from src.dspy_modules.config import shared_lm as lm
import dspy

# Configure DSPy using shared configuration
# load_dotenv() and dspy.configure() are handled in src.dspy_modules.config

# Load curriculum template from YAML
def load_curriculum_template() -> List[Dict]:
    """Load the curriculum template from YAML config."""
    config_path = os.path.join(
        os.path.dirname(__file__), 
        '..', '..', 'config', 'curriculum_template.yaml'
    )
    try:
        with open(config_path, 'r') as f:
            config = yaml.safe_load(f)
            return config.get('modules', [])
    except FileNotFoundError:
        print(f"[WARN] Template config not found at {config_path}, using defaults")
        return []

TEMPLATE_MODULES = load_curriculum_template()

# The harmonizer's input tags each concept with its weight, "Voltage (Primary)", and the LLM
# copies the tag into its key_concepts; dash variants (U+2011 and kin) come back as well.
_WEIGHT_LABEL = re.compile(r"\s*\((?:primary|secondary|mention)\)\s*$", re.IGNORECASE)
_DASHES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2212"})


def clean_concepts(concepts) -> List[str]:
    """Concept names without the weight label, one per term: case, spacing, dashes and a plural
    s do not make a new term. Keeps the first spelling and the order."""
    out, seen = [], set()
    for c in concepts or []:
        name = " ".join(_WEIGHT_LABEL.sub("", str(c)).translate(_DASHES).split())
        key = " ".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in name.casefold().split())
        if name and key not in seen:
            seen.add(key)
            out.append(name)
    return out

# Configure DSPy using shared configuration
# load_dotenv() and dspy.configure() are handled in src.dspy_modules.config


# Placement. Every key concept of a section is searched, HITS_PER_CONCEPT hits each, with no cap on
# slides per section. A hit at rank r adds 1/(1+r) to the slide's evidence for that section. A slide
# found by several sections gets one primary home, the section with the most evidence (ties go to the
# earlier section), and is listed as "also relevant" in the others. Evidence is divided by the number
# of concepts searched, so a broad section (an introduction, an assessment, a parent that lists all its
# children's concepts) does not win every slide by having more concepts to match.
HITS_PER_CONCEPT = 10
CONCEPTS_SEARCHED = None  # all of a section's key concepts
SECTION_CAP = None        # no cap on slides per section
EVIDENCE_FLOOR = 0.33    # raw evidence a section needs to claim a slide: one hit in the top 3, or two weaker


def _add_evidence(found: Dict, slide_id: str, concept: str, rank: int, preview: str) -> None:
    sl = found.setdefault(slide_id, {'slide_id': slide_id, 'text_preview': preview, 'match_reason': concept,
                                     'evidence': 0.0, 'matched_concepts': [], 'best_rank': rank})
    sl['evidence'] = round(sl['evidence'] + 1 / (1 + rank), 4)
    sl['best_rank'] = min(sl.get('best_rank', rank), rank)
    sl['matched_concepts'].append(concept)


def _by_evidence(found: Dict, concepts_searched: int, below_floor: Optional[Dict] = None) -> List[Dict]:
    """Evidence per concept searched, strongest first; equal evidence keeps the order found. A slide whose
    raw evidence is under EVIDENCE_FLOOR (a single hit past the top 3) is not claimed by this section; when
    `below_floor` is a dict those near misses are recorded in it: slide_id -> {evidence, concept, rank}."""
    kept = [sl for sl in found.values() if sl['evidence'] >= EVIDENCE_FLOOR]
    if below_floor is not None:
        for sl in found.values():
            if sl['evidence'] < EVIDENCE_FLOOR:
                below_floor[sl['slide_id']] = {'evidence': sl['evidence'], 'concept': sl['match_reason'],
                                               'rank': sl.get('best_rank', 0)}
    for sl in kept:
        sl['evidence'] = round(sl['evidence'] / max(concepts_searched, 1), 4)
    return sorted(kept, key=lambda sl: -sl['evidence'])


def _norm_concept(name) -> str:
    return str(name or '').strip().lower()


def suggest_homes(unplaced: List[Dict], sections: List[Dict], below_floor_by_section: Dict,
                  teaching_rows: List[Dict], slide_text: Dict,
                  found_by_section: Optional[Dict] = None) -> List[Dict]:
    """A suggested home and a reason for each unplaced slide, in the unplaced list's order. Rules, first wins:
    teaches (the slide teaches key concepts of an eligible section), search (a section's search found it now;
    only when `found_by_section` is given, i.e. for an existing project), weak_search (a section's search found
    it below the floor), then no suggestion (no_text, none). Eligible sections are all but the unassigned one.
    A section with no sources (a placeholder) says so at the end of the reason."""
    eligible = [i for i, sec in enumerate(sections) if not sec.get('is_unassigned')]
    sec_concepts = {}  # section index -> {normalised concept: concept as the section lists it}
    for i in eligible:
        named = {}
        for c in sections[i].get('key_concepts') or []:
            named.setdefault(_norm_concept(c), str(c).strip())
        sec_concepts[i] = named
    taught = {}  # slide_id -> {normalised concept: salience}
    for row in teaching_rows or []:
        key = _norm_concept(row.get('concept'))
        sal = float(row.get('salience') or 0)
        d = taught.setdefault(row.get('slide_id'), {})
        d[key] = max(d.get(key, 0.0), sal)

    def no_sources(i: int) -> str:
        return ", a section that had no sources" if sections[i].get('is_placeholder') else ""

    out = []
    for sl in unplaced:
        sid = sl['slide_id']
        entry = {'slide_id': sid, 'section_index': None, 'kind': 'none', 'reason': ''}
        best = None  # ((shared count, salience sum, -index), index, concept)
        for i in eligible:
            shared = [k for k in taught.get(sid, {}) if k and k in sec_concepts[i]]
            if not shared:
                continue
            score = (len(shared), sum(taught[sid][k] for k in shared), -i)
            if best is None or score > best[0]:
                top = max(shared, key=lambda k: taught[sid][k])
                best = (score, i, sec_concepts[i][top])
        if best is not None:
            entry.update(section_index=best[1], kind='teaches',
                         reason=f"Teaches \u201c{best[2]}\u201d, a key concept of this section"
                                f"{no_sources(best[1])}")
            out.append(entry)
            continue
        if found_by_section:
            hit = None  # ((evidence, -index), index, info)
            for i in eligible:
                info = (found_by_section.get(i) or {}).get(sid)
                if info and (hit is None or (info['evidence'], -i) > hit[0]):
                    hit = ((info['evidence'], -i), i, info)
            if hit is not None:
                info = hit[2]
                entry.update(section_index=hit[1], kind='search',
                             reason=f"This section's search for \u201c{info['concept']}\u201d found it at rank "
                                    f"{int(info['rank']) + 1}{no_sources(hit[1])}")
                out.append(entry)
                continue
        weak = None  # ((evidence, -index), index, info)
        for i in eligible:
            info = (below_floor_by_section.get(i) or {}).get(sid)
            if info and (weak is None or (info['evidence'], -i) > weak[0]):
                weak = ((info['evidence'], -i), i, info)
        if weak is not None:
            info = weak[2]
            entry.update(section_index=weak[1], kind='weak_search',
                         reason=f"This section's search for \u201c{info['concept']}\u201d found it at rank "
                                f"{int(info['rank']) + 1}, below the bar for placing it{no_sources(weak[1])}")
        elif not (slide_text.get(sid) or '').strip():
            entry.update(kind='no_text', reason="The slide has no text")
        else:
            entry.update(kind='none', reason="No section's search found it, and it teaches none of the "
                                             "outline's key concepts")
        out.append(entry)
    return out


def assign_primary_homes(sections: List[Dict]) -> None:
    """One primary home per slide. Each section's `suggested_slides` keeps the slides whose best evidence is
    there, strongest first; the slides it also found go to `also_relevant`, with their primary section."""
    best = {}
    for i, sec in enumerate(sections):
        for sl in sec.get('suggested_slides', []):
            cur = best.get(sl['slide_id'])
            if cur is None or sl.get('evidence', 0) > cur[1]:
                best[sl['slide_id']] = (i, sl.get('evidence', 0))
    for i, sec in enumerate(sections):
        if sec.get('is_placeholder') or sec.get('is_unassigned'):
            continue
        found = sec.get('suggested_slides', [])
        sec['suggested_slides'] = [sl for sl in found if best[sl['slide_id']][0] == i]
        sec['also_relevant'] = [{**sl, 'primary_section': sections[best[sl['slide_id']][0]]['title']}
                                for sl in found if best[sl['slide_id']][0] != i]


class GeneratorService:
    """Service for generating consolidated curricula"""
    
    def __init__(self, reader=None):
        self.reader = reader  # the api's SourceReader; None keeps the legacy SlideText search
        self.neo4j_client = Neo4jClient()
        self.weaviate_client = WeaviateClient()
        self.harmonizer = OutlineHarmonizer()
    
    def _normalize_concepts(self, concepts: List[str]) -> List[str]:
        """
        Normalize a list of concept names via CanonicalConcept lookup.
        Returns deduplicated list of canonical names (or original if no canonical exists).
        """
        if not concepts:
            return []
        
        query = """
        UNWIND $concepts as concept_name
        MATCH (c:Concept {name: concept_name})
        OPTIONAL MATCH (c)-[:ALIGNS_TO]->(cc:CanonicalConcept)
        RETURN concept_name, coalesce(cc.name, c.name) as display_name
        """
        results = self.neo4j_client.execute_query(query, {"concepts": concepts})
        
        # Build lookup map
        name_map = {r['concept_name']: r['display_name'] for r in results}
        
        # Normalize and deduplicate while preserving order
        seen = set()
        normalized = []
        for concept in concepts:
            display = name_map.get(concept, concept)  # Fallback to original if not in graph
            if display not in seen:
                seen.add(display)
                normalized.append(display)
        
        return normalized
    
    def generate_skeleton(self, selected_source_ids: List[str], title: str = "New Curriculum", master_course_id: Optional[str] = None, template_name: str = "standard", user_id: Optional[str] = None, progress=None) -> Dict[str, Any]:
        """
        Generate a curriculum skeleton from selected source sections/courses.
        
        Args:
            selected_source_ids: List of Section IDs or Course IDs
            title: Title for the new curriculum project
            master_course_id: If provided, use this course's outline as the master structure
            
        Returns:
            Dictionary with project_id and generated structure
        """
        progress = progress or (lambda step: None)
        # Step 1: Fetch source outlines from Neo4j
        progress("sources")
        source_outlines, source_course_ids, known_source_concepts = self._fetch_source_outlines(selected_source_ids)
        
        if not source_outlines:
            raise ValueError("No source outlines found for the given IDs")
        
        print(f"DEBUG: Found {len(source_course_ids)} source course IDs: {source_course_ids}")
        
        # Step 2: Generate consolidated plan
        progress("llm")
        if master_course_id:
            # Use the master course's outline as the structure
            print(f"DEBUG: Using master outline from course: {master_course_id}")
            consolidated_sections = self._use_master_outline(master_course_id)
        else:
            print("DEBUG: Cal Harmonizer with Weighted Concepts...")
            # Create harmonizer with selected template
            harmonizer = OutlineHarmonizer(template_name=template_name)
            # The Harmonizer now sees "Voltage (Primary)" vs "Safety (Mention)"
            consolidated_sections = harmonizer(source_outlines)
            
            # Inspect DSPy history to see prompt and response in console
            try:
                lm.inspect_history(n=1)
            except Exception as e:
                print(f"Could not inspect DSPy history: {e}")
                
            print(f"DEBUG: Harmonizer returned {len(consolidated_sections)} sections")
            for s in consolidated_sections:
                section_type = s.get('type', 'technical')
                print(f"DEBUG: Section '{s['title']}' (type: {section_type}) has concepts: {s.get('key_concepts')}")
        
        for section in consolidated_sections:
            section['key_concepts'] = clean_concepts(section.get('key_concepts'))

        # Step 3: For each target section, find matching slides (FILTERED by source courses)
        progress("slides")
        enriched_sections = []
        below_floor_by_section = {}
        for section in consolidated_sections:
            
            # New Logic: Trust the explicit signal from the LLM
            if section.get('rationale') == "NO_SOURCE_DATA" or not section.get('key_concepts'):
                print(f"DEBUG: Section '{section['title']}' is explicitly empty. Creating placeholder.")
                
                enriched_sections.append({
                    **section,
                    'suggested_slides': [],
                    'is_placeholder': True # Frontend renders this with a "Missing Content" warning
                })
                continue

            # Normal logic for populated sections
            below_floor = {}
            below_floor_by_section[len(enriched_sections)] = below_floor
            suggested_slides = self._find_matching_slides_iterative(
                section.get('key_concepts', []),
                allowed_course_ids=source_course_ids,
                below_floor=below_floor
            )

            enriched_sections.append({
                **section,
                'suggested_slides': suggested_slides
            })
        assign_primary_homes(enriched_sections)
        
        # Step 4: Calculate Unassigned Slides (Parking Lot)
        all_source_slides = self._fetch_all_slides_for_courses(source_course_ids)
        all_slide_ids = set(s['id'] for s in all_source_slides)
        
        assigned_slide_ids = set()
        for section in enriched_sections:
            for slide in section.get('suggested_slides', []):
                assigned_slide_ids.add(slide['slide_id'])
                
        unassigned_ids = all_slide_ids - assigned_slide_ids
        
        if unassigned_ids:
            print(f"DEBUG: Found {len(unassigned_ids)} unassigned slides")
            unassigned_slides_data = [
                {'slide_id': s['id'], 'text_preview': s['text'][:100] + "..."}
                for s in all_source_slides if s['id'] in unassigned_ids
            ]
            
            slide_text = {s['id']: s.get('text') or '' for s in all_source_slides}
            teaching_rows = self._teaching_rows(enriched_sections, set(slide_text) & unassigned_ids)
            suggestions = suggest_homes(unassigned_slides_data, enriched_sections, below_floor_by_section,
                                        teaching_rows, slide_text)

            enriched_sections.append({
                'title': "⚠️ Unassigned / For Review",
                'rationale': "Slides available in source material but not used by the AI strategy.",
                'key_concepts': [],
                'suggested_slides': unassigned_slides_data,
                'is_unassigned': True,
                'unplaced_suggestions': suggestions
            })

        # Step 5: Persist
        progress("save")
        project_id = self._persist_project(enriched_sections, title=title, user_id=user_id,
                                           source_deck_ids=list(dict.fromkeys(source_course_ids)))
        
        return {
            'project_id': project_id,
            'sections': enriched_sections,
            'unassigned_count': len(unassigned_ids)
        }

    def _teaching_rows(self, sections: List[Dict], unplaced_ids: set) -> List[Dict]:
        """The reader's teaches rows for the key concepts of every eligible section, kept for unplaced slides."""
        reader = getattr(self, 'reader', None)
        if reader is None or not hasattr(reader, 'slides_teaching'):
            return []
        names = []
        for sec in sections:
            if not sec.get('is_unassigned'):
                names.extend(sec.get('key_concepts') or [])
        names = list(dict.fromkeys(names))
        if not names:
            return []
        try:
            rows = reader.slides_teaching(names)
        except Exception as e:
            print(f"Teaches lookup failed: {e}")
            return []
        return [r for r in rows if r.get('slide_id') in unplaced_ids]

    def suggest_for_existing(self, sections: List[Dict], unplaced_ids: List[str], course_ids: List[str],
                             slide_text: Dict[str, str]) -> List[Dict]:
        """Suggested homes for slides parked on an existing project's unassigned section, from the outline as it
        is now: the reader's BM25 search and graph teaches lookup, no model. `sections` are the project's other
        sections, `{id, title, key_concepts, is_placeholder}` in tree order. Returns the stored shape."""
        if getattr(self, 'reader', None) is None:
            raise RuntimeError("needs the source reader")
        wanted = set(unplaced_ids)
        below_floor_by_section, found_by_section = {}, {}
        for i, sec in enumerate(sections):
            concepts = clean_concepts(sec.get('key_concepts'))
            if sec.get('is_placeholder') or not concepts:
                continue
            below_floor = {}
            kept = self._find_matching_slides_via_reader(concepts, course_ids, below_floor=below_floor)
            below_floor_by_section[i] = below_floor
            found_by_section[i] = {sl['slide_id']: {'evidence': sl['evidence'], 'concept': sl['match_reason'],
                                                    'rank': sl.get('best_rank', 0)}
                                   for sl in kept if sl['slide_id'] in wanted}
        teaching_rows = self._teaching_rows(sections, wanted)
        suggestions = suggest_homes([{'slide_id': sid} for sid in unplaced_ids], sections, below_floor_by_section,
                                    teaching_rows, slide_text, found_by_section=found_by_section)
        return [{'slide_id': u['slide_id'],
                 'section_id': (sections[u['section_index']].get('id')
                                if u.get('section_index') is not None else None),
                 'kind': u['kind'], 'reason': u['reason']} for u in suggestions]

    def _fetch_all_slides_for_courses(self, course_ids: List[str]) -> List[Dict]:
        """Fetch all slides for the given list of course IDs"""
        if not course_ids:
            return []
            
        query = """
        MATCH (c:Course)-[:HAS_SLIDE]->(s:Slide)
        WHERE c.id IN $course_ids
        RETURN s.id as id, s.text as text
        """
        results = self.neo4j_client.execute_query(query, {"course_ids": course_ids})
        return results
    
    
    def _use_master_outline(self, master_course_id: str) -> List[Dict]:
        """
        Use a master course's outline as the structure for the new curriculum.
        Wraps sections into the template defined in config/curriculum_template.yaml
        Returns a list of sections with titles, rationale, key_concepts, and type.
        """
        query = """
        MATCH (c:Course {id: $course_id})-[:HAS_SECTION*]->(s:Section)
        OPTIONAL MATCH (s)-[:COVERS]->(con:Concept)
        WITH s, collect(distinct con.name) as concepts
        RETURN s.id as id,
               s.title as title,
               s.level as level,
               coalesce(s.concept_summary, concepts, []) as concepts
        ORDER BY s.id
        """
        results = self.neo4j_client.execute_query(query, {"course_id": master_course_id})
        
        if not results:
            print("[WARN] No sections found in master course")
            return []
        
        # Build sections from YAML config
        standard_sections = []
        remaining_results = list(results)  # Copy for technical modules
        
        for module_config in TEMPLATE_MODULES:
            key = module_config['key']
            default_title = module_config.get('title', key.replace('_', ' ').title())
            module_type = module_config.get('type', 'technical')
            is_list = module_config.get('is_list', False)
            is_mandatory = module_config.get('mandatory', False)
            default_concepts = module_config.get('default_concepts', [])
            
            if is_list:
                # Technical modules: use remaining source sections
                # Skip first (intro) and last (assessment) if they exist
                if len(remaining_results) > 2:
                    tech_results = remaining_results[1:-1]
                elif len(remaining_results) > 1:
                    tech_results = remaining_results[1:]
                else:
                    tech_results = []
                
                for section in tech_results:
                    standard_sections.append({
                        'title': section['title'],
                        'rationale': f"Technical content from master course: {section['title']}",
                        'key_concepts': section.get('concepts', [])[:10],
                        'type': module_type
                    })
            else:
                # Single module
                if key == 'overview' and remaining_results:
                    # Use first section for intro
                    intro = remaining_results[0]
                    standard_sections.append({
                        'title': intro['title'],
                        'rationale': f"Introduction from master course: {intro['title']}",
                        'key_concepts': intro.get('concepts', [])[:10],
                        'type': module_type
                    })
                elif key == 'assessment' and len(remaining_results) > 1:
                    # Use last section for assessment
                    last = remaining_results[-1]
                    standard_sections.append({
                        'title': last['title'],
                        'rationale': f"Assessment from master course: {last['title']}",
                        'key_concepts': last.get('concepts', [])[:10],
                        'type': module_type
                    })
                elif is_mandatory:
                    # Create placeholder for mandatory modules
                    standard_sections.append({
                        'title': default_title,
                        'rationale': f"Mandatory {key} module - review and populate with relevant information",
                        'key_concepts': default_concepts,
                        'type': module_type
                    })
        
        print(f"[DEBUG] Master outline wrapped into {len(standard_sections)} standard sections")
        return standard_sections

    
    def _fetch_source_outlines(self, source_ids: List[str]) -> tuple:
        """
        Fetch outlines with HIERARCHY preserved (section levels).
        Returns: (outlines, course_ids, all_known_concepts_set)
        
        The outlines are structured hierarchically for the LLM to understand parent-child relationships.
        """
        query = """
        UNWIND $source_ids as sid
        MATCH (n) WHERE n.id = sid
        
        // Expand Course into Sections (with variable length path to get levels)
        OPTIONAL MATCH path = (n)-[:HAS_SECTION*]->(child:Section)
        WITH n, child, 
             CASE WHEN child IS NOT NULL THEN length(path) - 1 ELSE 0 END as level
        WITH n, CASE WHEN child IS NOT NULL THEN child ELSE n END as target, level
        
        // Determine Context
        OPTIONAL MATCH (target)<-[:HAS_SECTION*]-(c:Course)
        WITH n, target, level,
             coalesce(c.business_unit, target.business_unit, n.business_unit, 'Unknown') as bu, 
             coalesce(c.id, n.id) as course_id
        
        // Get parent section ID for hierarchy
        OPTIONAL MATCH (parent:Section)-[:HAS_SECTION]->(target)
        WITH n, target, level, bu, course_id, parent.id as parent_section_id
        
        // Get Concepts WITH MAX SCORE (Aggregation)
        // HAS_CHILD is the generic Section -> Slide edge (contract §4); the sandbox graph has no
        // Section HAS_SLIDE overlay, so either one counts (as in store_reader).
        OPTIONAL MATCH (target)-[:HAS_SLIDE|HAS_CHILD]->(slide:Slide)-[t:TEACHES]->(con:Concept)
        WITH target, level, bu, course_id, parent_section_id, 
             con.name as c_name, max(coalesce(t.salience, 0)) as max_score
        WHERE c_name IS NOT NULL
        
        RETURN target.id as section_id,
               target.title as section_title,
               level,
               parent_section_id,
               bu,
               course_id,
               collect({name: c_name, score: max_score}) as concepts
        ORDER BY bu, course_id, level, section_id
        """
        results = self.neo4j_client.execute_query(query, {"source_ids": source_ids})
        
        # Build hierarchical structure
        sections_by_id = {}
        outlines = []
        all_known_concepts = set()
        course_ids = set()

        for r in results:
            if not r['section_title']: continue
            
            course_ids.add(r['course_id'])
            
            # Format Concepts: "Name (Primary)"
            formatted_concepts = []
            sorted_concepts = sorted(r['concepts'], key=lambda x: x['score'], reverse=True)
            
            for c in sorted_concepts[:15]:
                all_known_concepts.add(c['name'])
                
                if c['score'] >= 0.8:
                    tag = "(Primary)"
                elif c['score'] >= 0.5:
                    tag = "(Secondary)"
                else:
                    tag = "(Mention)"
                
                formatted_concepts.append(f"{c['name']} {tag}")

            section_data = {
                'id': r['section_id'],
                'bu': r['bu'],
                'section_title': r['section_title'],
                'level': r['level'],
                'parent_id': r['parent_section_id'],
                'concepts': formatted_concepts,
                'subsections': []  # Will be populated below
            }
            
            sections_by_id[r['section_id']] = section_data
        
        # Build hierarchy: attach subsections to their parents
        for section_id, section in sections_by_id.items():
            parent_id = section.get('parent_id')
            if parent_id and parent_id in sections_by_id:
                sections_by_id[parent_id]['subsections'].append(section)
            elif section['level'] == 0:
                # Top-level section
                outlines.append(section)
        
        # If no hierarchy was detected (level always 0), just use flat list
        if not outlines:
            outlines = list(sections_by_id.values())
        
        return outlines, list(course_ids), all_known_concepts
    
    def _find_matching_slides_iterative(self, key_concepts: List[str], allowed_course_ids: List[str] = None,
                                        below_floor: Optional[Dict] = None) -> List[Dict]:
        """
        Iterative Search: Queries each concept individually to ensure specific coverage.
        Deduplicates results.
        """
        key_concepts = clean_concepts(key_concepts)
        if not key_concepts:
            return []
        if self.reader is not None:
            return self._find_matching_slides_via_reader(key_concepts[:CONCEPTS_SEARCHED], allowed_course_ids, below_floor)
        
        unique_slides = {} # Map slide_id -> slide_data
        
        priority_concepts = key_concepts[:CONCEPTS_SEARCHED]
        
        print(f"DEBUG: Searching for concepts: {priority_concepts} in courses: {allowed_course_ids}")

        for concept in priority_concepts:
            try:
                # Build Filter
                where_filter = None
                if allowed_course_ids:
                    where_filter = {
                        "operator": "Or",
                        "operands": [{
                            "path": ["course_id"],
                            "operator": "Equal",
                            "valueString": cid
                        } for cid in allowed_course_ids]
                    }

                # Targeted Query: Just ONE concept at a time
                query = self.weaviate_client.client.query.get(
                    "SlideText", ["slide_id", "text", "course_id"]
                ).with_near_text({
                    "concepts": [concept],
                    "certainty": 0.5  # Lowered from 0.65 for debugging
                }).with_limit(HITS_PER_CONCEPT)
                
                if where_filter:
                    query = query.with_where(where_filter)
                
                response = query.do()
                
                if "data" in response and "Get" in response["data"]:
                    hits = response["data"]["Get"]["SlideText"]
                    print(f"DEBUG: Concept '{concept}' found {len(hits)} hits")
                    if hits:
                        for rank, hit in enumerate(hits):
                            sid = hit['slide_id']
                            print(f"DEBUG: Hit: {sid} (Course: {hit.get('course_id')})")
                            _add_evidence(unique_slides, sid, concept, rank, hit['text'][:100] + "...")
                else:
                    print(f"DEBUG: Unexpected Weaviate response: {response}")

            except Exception as e:
                print(f"Search failed for concept '{concept}': {e}")

        return _by_evidence(unique_slides, len(priority_concepts), below_floor)
    
    def _find_matching_slides_via_reader(self, concepts: List[str], allowed_course_ids: List[str] = None,
                                         below_floor: Optional[Dict] = None) -> List[Dict]:
        """The reader's search (live: BM25 on DocumentChunk, contract §6), one concept at a time, deduplicated."""
        unique_slides = {}
        for concept in concepts:
            try:
                ids = self.reader.search(concept, allowed_course_ids or None, HITS_PER_CONCEPT)
            except Exception as e:
                print(f"Search failed for concept '{concept}': {e}")
                continue
            print(f"DEBUG: Concept '{concept}' found {len(ids)} hits")
            for rank, sid in enumerate(ids):
                _add_evidence(unique_slides, sid, concept, rank, '')
        return _by_evidence(unique_slides, len(concepts), below_floor)

    def _persist_project(self, sections: List[Dict], title: str = "New Curriculum", user_id: Optional[str] = None,
                         source_deck_ids: Optional[List[str]] = None) -> str:
        """Create Project and TargetNode entries in Neo4j with hierarchy support"""
        project_id = str(uuid.uuid4())
        
        # Create Project node with title
        self.neo4j_client.execute_query(
            """
            CREATE (p:Project {
                id: $project_id,
                title: $title,
                created_at: datetime(),
                status: 'draft',
                source_deck_ids: $source_deck_ids
            })
            """,
            {"project_id": project_id, "title": title, "source_deck_ids": list(source_deck_ids or [])}
        )

        # Link to User if provided
        if user_id:
            self.neo4j_client.execute_query(
                """
                MATCH (u:User {id: $user_id})
                MATCH (p:Project {id: $project_id})
                MERGE (u)-[:OWNS]->(p)
                """,
                {"user_id": user_id, "project_id": project_id}
            )
        
        # Create TargetNode entries
        # First pass: create all nodes and build ID mapping
        target_ids = []
        for i, section in enumerate(sections):
            target_id = f"{project_id}_target_{i}"
            target_ids.append(target_id)
            
            level = section.get('level', 0)
            parent_idx = section.get('parent_idx')
            
            # Determine parent node ID
            parent_node_id = project_id if parent_idx is None else target_ids[parent_idx]
            
            # Create TargetNode linked to parent (Project or another TargetNode)
            self.neo4j_client.execute_query(
                """
                MATCH (parent:Project|TargetNode {id: $parent_id})
                CREATE (t:TargetNode {
                    id: $target_id,
                    title: $title,
                    rationale: $rationale,
                    key_concepts: $key_concepts,
                    status: 'suggestion',
                    order: $order,
                    level: $level,
                    is_unassigned: $is_unassigned,
                    is_placeholder: $is_placeholder,
                    section_type: $section_type,
                    also_relevant_ids: $also_relevant_ids,
                    suggested_order: $suggested_order
                })
                CREATE (parent)-[:HAS_CHILD]->(t)
                """,
                {
                    "parent_id": parent_node_id,
                    "target_id": target_id,
                    "title": section['title'],
                    "rationale": section.get('rationale', ''),
                    "key_concepts": self._normalize_concepts(section.get('key_concepts', [])),
                    "order": i,
                    "level": level,
                    "is_unassigned": section.get('is_unassigned', False),
                    "is_placeholder": section.get('is_placeholder', False),
                    "section_type": section.get('type', 'technical'),
                    "also_relevant_ids": [sl['slide_id'] for sl in section.get('also_relevant', [])],
                    # strongest evidence first: synthesis sends the top of this list
                    "suggested_order": [sl["slide_id"] for sl in section.get("suggested_slides", [])]
                }
            )
            
            if section.get('is_unassigned') and section.get('unplaced_suggestions') is not None:
                stored = [{'slide_id': u['slide_id'],
                           'section_id': (target_ids[u['section_index']]
                                          if u.get('section_index') is not None else None),
                           'kind': u['kind'], 'reason': u['reason']}
                          for u in section['unplaced_suggestions']]
                self.neo4j_client.execute_query(
                    "MATCH (t:TargetNode {id: $target_id}) SET t.unplaced_suggestions = $unplaced",
                    {"target_id": target_id, "unplaced": json.dumps(stored)}
                )

            # Link to suggested slides
            suggested_layouts = []
            for slide_info in section.get('suggested_slides', []):
                # Query slide layout
                sl_layout_res = self.neo4j_client.execute_query(
                    "MATCH (s:Slide {id: $id}) RETURN s.layout_style as layout",
                    {"id": slide_info['slide_id']}
                )
                if sl_layout_res and sl_layout_res[0]['layout']:
                    suggested_layouts.append(sl_layout_res[0]['layout'])

                self.neo4j_client.execute_query(
                    """
                    MATCH (t:TargetNode {id: $target_id})
                    MATCH (s:Slide {id: $slide_id})
                    CREATE (t)-[:SUGGESTED_SOURCE]->(s)
                    """,
                    {
                        "target_id": target_id,
                        "slide_id": slide_info['slide_id']
                    }
                )
            
            # Smart Default: Set target_layout based on majority of suggested slides
            if suggested_layouts:
                from collections import Counter
                most_common = Counter(suggested_layouts).most_common(1)
                majority_layout = most_common[0][0]
                
                # Update the node with the calculated layout
                self.neo4j_client.execute_query(
                    """
                    MATCH (t:TargetNode {id: $target_id})
                    SET t.target_layout = $layout,
                        t.suggested_layout = $layout
                    """,
                    {"target_id": target_id, "layout": majority_layout}
                )
        
        return project_id
    
    def close(self):
        """Close database connections"""
        self.neo4j_client.close()


def suggest_for_existing_project(reader, sections: List[Dict], unplaced_ids: List[str], course_ids: List[str],
                                 slide_text: Dict[str, str]) -> List[Dict]:
    """GeneratorService.suggest_for_existing without constructing the service, which opens the graph, vector
    and model clients; only the reader is used."""
    svc = GeneratorService.__new__(GeneratorService)
    svc.reader = reader
    return svc.suggest_for_existing(sections, unplaced_ids, course_ids, slide_text)
