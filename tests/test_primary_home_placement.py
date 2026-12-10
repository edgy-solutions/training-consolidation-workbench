"""Step 1 placement: every key concept searched, no cap per section, one primary home per slide."""
import importlib.util
from pathlib import Path

import src.services.generator_service as gs

ROOT = Path(__file__).resolve().parents[1]


class RankedSearch:
    """reader.search stand-in: a fixed ranking per concept."""

    def __init__(self, ranking):
        self.ranking = ranking
        self.limits = []

    def search(self, concept, course_ids, limit):
        self.limits.append(limit)
        return self.ranking.get(concept, [])[:limit]


def _svc(ranking):
    svc = gs.GeneratorService.__new__(gs.GeneratorService)
    svc.reader = RankedSearch(ranking)
    return svc


def test_every_concept_is_searched_and_no_section_cap_applies():
    concepts = [f"c{i}" for i in range(8)]
    svc = _svc({c: [f"s{i}"] for i, c in enumerate(concepts)})
    found = svc._find_matching_slides_iterative(concepts, ["deck"])
    assert {sl["slide_id"] for sl in found} == {f"s{i}" for i in range(8)}  # past the old 5 concepts, 6 slides
    assert set(svc.reader.limits) == {gs.HITS_PER_CONCEPT}


def test_evidence_adds_up_per_concept_and_is_divided_by_concepts_searched():
    svc = _svc({"a": ["s1", "s2"], "b": ["s2"]})
    found = {sl["slide_id"]: sl for sl in svc._find_matching_slides_iterative(["a", "b"], None)}
    assert found["s2"]["evidence"] == round((1 / 2 + 1) / 2, 4)
    assert found["s1"]["evidence"] == 0.5
    assert found["s2"]["matched_concepts"] == ["a", "b"]
    assert [sl["slide_id"] for sl in svc._find_matching_slides_iterative(["a", "b"], None)] == ["s2", "s1"]


def test_a_single_hit_past_the_top_three_is_not_claimed():
    svc = _svc({"a": ["s0", "s1", "s2", "s3"], "b": ["x", "y", "z", "s3"]})
    ids = [sl["slide_id"] for sl in svc._find_matching_slides_iterative(["a"], None)]
    assert ids == ["s0", "s1", "s2"]
    # two hits at rank 4 add up past the floor
    both = {sl["slide_id"] for sl in svc._find_matching_slides_iterative(["a", "b"], None)}
    assert "s3" in both


def test_each_slide_gets_one_primary_home_and_is_also_relevant_elsewhere():
    sections = [
        {"title": "Broad", "suggested_slides": [{"slide_id": "s1", "evidence": 0.2}, {"slide_id": "s2", "evidence": 0.3}]},
        {"title": "Focused", "suggested_slides": [{"slide_id": "s1", "evidence": 0.5}]},
        {"title": "Tie", "suggested_slides": [{"slide_id": "s2", "evidence": 0.3}]},
        {"title": "Empty", "suggested_slides": [], "is_placeholder": True},
    ]
    gs.assign_primary_homes(sections)
    assert [sl["slide_id"] for sl in sections[0]["suggested_slides"]] == ["s2"]  # a tie stays with the earlier
    assert [sl["slide_id"] for sl in sections[1]["suggested_slides"]] == ["s1"]
    assert sections[2]["suggested_slides"] == []
    assert sections[0]["also_relevant"] == [{"slide_id": "s1", "evidence": 0.2, "primary_section": "Focused"}]
    assert sections[2]["also_relevant"][0]["primary_section"] == "Broad"
    assert "also_relevant" not in sections[3]


def test_the_scorer_mirrors_the_generator_limits():
    spec = importlib.util.spec_from_file_location("score_outline", ROOT / "scripts" / "score_outline.py")
    so = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(so)
    assert (so.SECTION_CAP, so.CONCEPTS_SEARCHED, so.HITS_PER_CONCEPT, so.EVIDENCE_FLOOR) == \
        (gs.SECTION_CAP, gs.CONCEPTS_SEARCHED, gs.HITS_PER_CONCEPT, gs.EVIDENCE_FLOOR)
