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


# ------------------------------------------------ the cap is a setting ---

def test_the_slide_cap_is_a_setting_with_16_as_its_default(monkeypatch):
    from src.services.synthesis_service import synthesis_slide_cap
    monkeypatch.delenv("WB_SYNTHESIS_SLIDE_CAP", raising=False)
    assert synthesis_slide_cap() == SYNTHESIS_SLIDE_CAP == 16
    monkeypatch.setenv("WB_SYNTHESIS_SLIDE_CAP", "24")
    assert synthesis_slide_cap() == 24
    kept, left_out = capped(slides(30))
    assert len(kept) == 24 and left_out == 6
    for bad in ("", "x", "0", "-3"):
        monkeypatch.setenv("WB_SYNTHESIS_SLIDE_CAP", bad)
        assert synthesis_slide_cap() == 16


def test_the_split_flag_follows_the_setting(monkeypatch):
    monkeypatch.setenv("WB_SYNTHESIS_SLIDE_CAP", "3")
    assert split_candidate({"source_refs": ["a", "b", "c", "d"]})
    assert not split_candidate({"source_refs": ["a", "b", "c"]})


def test_a_slide_is_sent_whole_or_not_at_all():
    texts = ["a" * 1500, "b" * 1500, "c" * 1500, "d" * 10]
    kept, left_out = capped([{"id": str(i), "text": t, "assets": []} for i, t in enumerate(texts)])
    assert [s["text"] for s in kept] == texts[:2]  # whole slides, none cut
    assert left_out == 2  # the third would pass 4,000 chars; it and the rest are left out and counted


# ------------------------------- the person's order decides what is sent ---

class Graph:
    """DERIVED_FROM comes back in no particular order; source_slide_ids is the person's order."""

    def __init__(self, derived, order):
        self.derived, self.order, self.results = derived, order, []

    def execute_query(self, query, params=None):
        if "DERIVED_FROM" in query:
            return [{"slide_ids": self.derived, "source_order": self.order, "rationale": "", "title": "T",
                     "target_layout": "documentary", "key_concepts": []}]
        if "content_markdown" in query:
            self.results.append(params)
            return [{"id": "n1"}]
        if "RETURN s.id as id" in query:  # rows come back in yet another order
            return [{"id": i, "elements": None, "text": f"text {i}", "course_id": None}
                    for i in sorted(params["slide_ids"], reverse=True)]
        return []


class Synth:
    def __init__(self):
        self.sent = None

    def __call__(self, slides, instruction, **kwargs):
        self.sent = [s["id"] for s in slides]
        return {"slides": [{"title": "T", "slide_type": "documentary", "content_markdown": "out",
                            "source_slide_ids": [], "asset_id": None}], "callouts": [], "dropped": {}}


def test_synthesis_is_sent_the_first_slides_in_the_persons_order(monkeypatch):
    from src.services.synthesis_service import SynthesisService
    monkeypatch.setenv("WB_SYNTHESIS_SLIDE_CAP", "3")
    svc = SynthesisService.__new__(SynthesisService)
    svc.neo4j_client = Graph(derived=["a", "b", "c", "d", "e"], order=["e", "c", "a", "d", "b"])
    svc.synthesizer = Synth()
    svc.synthesize_node("n1", "go")
    assert svc.synthesizer.sent == ["e", "c", "a"]
    assert [(r["content"], r["sent"], r["left_out"]) for r in svc.neo4j_client.results] == [("out", 3, 2)]


def test_the_tree_lists_sources_in_the_order_synthesis_is_sent_them(monkeypatch):
    from fastapi.testclient import TestClient

    from src.auth.security import User, get_current_user
    from src.workbench import main
    row = {"id": "n1", "title": "S", "status": "draft", "content": None, "rationale": "", "order": 0,
           "is_unassigned": False, "is_placeholder": False, "section_type": "technical",
           "target_layout": "documentary", "level": 0, "also_relevant_ids": [], "parent_id": "p",
           "source_refs": ["a", "b", "c"], "source_order": ["c", "a", "b"],
           "suggested_source_ids": [], "suggested_order": None,
           "slides_synthesized": 2, "slides_left_out": 1}

    def execute_query(query, params=None):
        if "RETURN p.id as id, p.title" in query:
            return []
        return [row]

    monkeypatch.setattr(main.neo4j_client, "execute_query", execute_query, raising=False)
    monkeypatch.setattr(main, "_require_readable", lambda *a, **k: None)
    main.app.dependency_overrides[get_current_user] = lambda: User(id="u1", email="u1@example.com")
    try:
        nodes = TestClient(main.app).get("/draft/structure/p").json()
    finally:
        main.app.dependency_overrides.pop(get_current_user, None)
    assert nodes[0]["source_refs"] == ["c", "a", "b"]
    assert (nodes[0]["slides_synthesized"], nodes[0]["slides_left_out"]) == (2, 1)


def test_the_tree_gives_each_section_the_synthesis_cap_in_force(monkeypatch):
    from fastapi.testclient import TestClient

    from src.auth.security import User, get_current_user
    from src.workbench import main
    row = {"id": "n1", "title": "S", "status": "draft", "content": None, "rationale": "", "order": 0,
           "is_unassigned": False, "is_placeholder": False, "section_type": "technical",
           "target_layout": "documentary", "level": 0, "also_relevant_ids": [], "parent_id": "p",
           "source_refs": ["a"], "source_order": None, "suggested_source_ids": [], "suggested_order": None}

    def execute_query(query, params=None):
        if "RETURN p.id as id, p.title" in query:
            return []
        return [row]

    monkeypatch.setattr(main.neo4j_client, "execute_query", execute_query, raising=False)
    monkeypatch.setattr(main, "_require_readable", lambda *a, **k: None)
    main.app.dependency_overrides[get_current_user] = lambda: User(id="u1", email="u1@example.com")
    try:
        assert TestClient(main.app).get("/draft/structure/p").json()[0]["synthesis_slide_cap"] == SYNTHESIS_SLIDE_CAP
        monkeypatch.setenv("WB_SYNTHESIS_SLIDE_CAP", "5")
        assert TestClient(main.app).get("/draft/structure/p").json()[0]["synthesis_slide_cap"] == 5
    finally:
        main.app.dependency_overrides.pop(get_current_user, None)
