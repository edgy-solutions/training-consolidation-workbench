"""Synthesis is sent a section's strongest slides, up to a cap, and the section says how many it left out.

Order: the generator stores each section's suggested slides strongest-evidence first (suggested_order);
accept copies that order into source_slide_ids; a user's mapping replaces it with their own order.
"""
from src.services.synthesis_service import (SYNTHESIS_CHAR_CAP, SYNTHESIS_SLIDE_CAP, capped,
                                            ordered_sources)
from src.workbench.main import split_candidate


def slides(n, chars=10):
    return [{"id": f"s{i}", "text": "x" * chars, "assets": []} for i in range(n)]


def test_sources_follow_the_stored_order_then_the_rest_by_id():
    assert ordered_sources(["c", "a", "b", "d"], ["b", "x", "a"]) == ["b", "a", "c", "d"]


def test_sources_without_a_stored_order_are_in_id_order():
    assert ordered_sources(["c", "a", "b"], None) == ["a", "b", "c"]


def test_the_cap_keeps_the_first_slides_and_counts_the_rest():
    kept, left_out = capped(slides(SYNTHESIS_SLIDE_CAP + 5))
    assert [s["id"] for s in kept] == [f"s{i}" for i in range(SYNTHESIS_SLIDE_CAP)]
    assert left_out == 5


def test_a_small_section_is_sent_whole():
    kept, left_out = capped(slides(3))
    assert len(kept) == 3 and left_out == 0


def test_the_character_guard_stops_before_the_text_passes_it():
    per = SYNTHESIS_CHAR_CAP // 4 + 1
    kept, left_out = capped(slides(10, chars=per))
    assert len(kept) == 3 and left_out == 7


def test_one_huge_slide_is_still_sent():
    kept, left_out = capped(slides(2, chars=SYNTHESIS_CHAR_CAP * 2))
    assert len(kept) == 1 and left_out == 1


def test_a_section_with_more_slides_than_the_cap_is_a_split_candidate():
    ids = [f"s{i}" for i in range(SYNTHESIS_SLIDE_CAP + 1)]
    assert split_candidate({"source_refs": ids})
    assert split_candidate({"source_refs": [], "suggested_source_ids": ids})
    assert not split_candidate({"source_refs": ids[:SYNTHESIS_SLIDE_CAP]})
    assert not split_candidate({"source_refs": ids, "is_unassigned": True})


def test_accept_copies_the_suggested_order_into_the_sources():
    import inspect

    import src.workbench.main as m
    src = inspect.getsource(m.accept_suggested_node)
    assert "coalesce(t.suggested_order, [])" in src


def test_the_scorer_counts_split_candidates_at_the_synthesis_cap():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "scripts" / "score_outline.py"
    spec = importlib.util.spec_from_file_location("score_outline_for_cap", path)
    so = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(so)
    assert so.SYNTHESIS_SLIDE_CAP == SYNTHESIS_SLIDE_CAP
