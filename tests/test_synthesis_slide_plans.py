"""Synthesis writes slide plans: the post-checks, the module around the model call, and the service's write.

No model is called: the module's `generate` is a stub, or dspy.LM.forward is replaced by a fixed answer.
"""
import json

import dspy
import pytest

from src.dspy_modules.synthesizer import ContentSynthesizer, SynthesisOutputError, check_slides
from src.publishing.pagination import PURPOSE, SLIDE_TYPES, capacities
from src.services.synthesis_service import (NODE_QUERY, SAVE_SYNTHESIS_QUERY, SynthesisService,
                                            default_slide_target, SAVED_MEANWHILE)
from src.workbench.slide_plans import MAX_PLANS, joined_markdown, plans_view, stored_json, validate_plans

DECK = "0123456789ab"
ASSET = f"{DECK}--pump.png"


def slide(**kw):
    base = {"title": "Pump", "slide_type": "split", "markdown_content": "- a bicycle pump has a barrel",
            "source_slide_ids": ["s1"], "asset_id": None}
    base.update(kw)
    return base


def check(raw, **kw):
    args = {"slide_ids": ["s1", "s2"], "offered_asset_ids": [ASSET], "default_type": "documentary",
            "section_title": "Pumps"}
    args.update(kw)
    return check_slides(raw, args["slide_ids"], args["offered_asset_ids"], args["default_type"], args["section_title"])


# ------------------------------------------------------------ check_slides ---

def test_unknown_source_ids_are_dropped_and_counted():
    slides, dropped = check([slide(source_slide_ids=["s1", "zz", "s2", "s1"])])
    assert slides[0]["source_slide_ids"] == ["s1", "s2"]
    assert dropped["unknown_source_ids"] == 1


def test_an_asset_that_was_not_offered_is_dropped_and_counted():
    slides, dropped = check([slide(asset_id=f"{DECK}--other.png")])
    assert slides[0]["asset_id"] is None and "{{" not in slides[0]["content_markdown"]
    assert dropped["unknown_assets"] == 1


def test_a_bare_asset_id_is_qualified_in_the_field_and_the_markdown():
    slides, dropped = check([slide(asset_id="pump.png", markdown_content="Pump:\n{{pump.png}}")])
    assert slides[0]["asset_id"] == ASSET
    assert slides[0]["content_markdown"] == "Pump:\n{{" + ASSET + "}}"
    assert dropped["unknown_assets"] == 0


def test_a_valid_asset_with_no_placeholder_gets_one_appended():
    slides, _ = check([slide(asset_id=ASSET, markdown_content="- barrel")])
    assert slides[0]["content_markdown"] == "- barrel\n\n{{" + ASSET + "}}"


def test_a_placeholder_already_there_is_not_appended_twice():
    slides, _ = check([slide(asset_id=ASSET, markdown_content="{{ " + ASSET + " }}\n- barrel")])
    assert slides[0]["content_markdown"].count("pump.png") == 1


def test_an_unknown_slide_type_becomes_the_default_and_is_counted():
    slides, dropped = check([slide(slide_type="poster"), slide(slide_type="grid")], default_type="blank")
    assert [s["slide_type"] for s in slides] == ["blank", "grid"]
    assert dropped["unknown_types"] == 1


def test_an_empty_slide_is_dropped_unless_it_has_an_asset():
    slides, dropped = check([slide(markdown_content="  \n"), slide(markdown_content="", asset_id=ASSET)])
    assert len(slides) == 1 and slides[0]["content_markdown"] == "{{" + ASSET + "}}"
    assert dropped["empty_slides"] == 1


def test_at_most_max_plans_are_kept():
    slides, _ = check([slide(title=str(i)) for i in range(MAX_PLANS + 5)])
    assert len(slides) == MAX_PLANS and slides[0]["title"] == "0"


def test_a_title_longer_than_validation_allows_is_cut_not_fatal():
    slides, _ = check([slide(title="  " + "x" * 600 + " ")])
    assert slides[0]["title"] == "x" * 500
    plans = [{"id": "n/1", "title": slides[0]["title"], "slide_type": slides[0]["slide_type"],
              "content_markdown": slides[0]["content_markdown"], "source_slide_ids": slides[0]["source_slide_ids"],
              "origin": "synthesized"}]
    assert validate_plans(plans, ["s1", "s2"]) == []


def test_artifact_phrases_go_and_literal_newlines_become_newlines():
    slides, _ = check([slide(markdown_content="- one\\n- two *(End of slide content)*")])
    assert slides[0]["content_markdown"] == "- one\n- two"


def test_a_missing_or_non_string_title_is_empty():
    slides, _ = check([slide(title=None), slide(title=7), {"markdown_content": "x"}])
    assert [s["title"] for s in slides] == ["", "", ""]


def test_the_counts_add_up_over_a_mixed_answer():
    raw = [slide(source_slide_ids=["q"], asset_id="nope", slide_type="x"), slide(markdown_content=""), "junk"]
    slides, dropped = check(raw)
    assert len(slides) == 1
    assert dropped == {"unknown_source_ids": 1, "unknown_assets": 1, "unknown_types": 1, "empty_slides": 2}


# ----------------------------------------------------------------- forward ---

SOURCES = [{"id": "s1", "text": "A pump has a barrel.", "assets": [
               {"asset_id": ASSET, "slide_id": "s1", "type": "image", "description": "pump"}]},
           {"id": "s2", "text": "The valve holds air.", "assets": []}]
ANSWER = {"slides": [slide(source_slide_ids=["s1", "s2"], asset_id=ASSET)], "callouts": [{"type": "danger", "text": "x"}]}


class Stub:
    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, **kwargs):
        self.calls.append(kwargs)
        return type("P", (), {"slide_plans": self.answer if isinstance(self.answer, str) else json.dumps(self.answer)})()


def run(answer, **kw):
    synth = ContentSynthesizer()
    synth.generate = Stub(answer)
    return synth, synth(SOURCES, "go", section_title="Pumps", **kw)


def test_forward_sends_prefixed_slide_text_the_target_and_the_type_table():
    synth, out = run(ANSWER, target_slides=4)
    call = synth.generate.calls[0]
    assert call["slide_text"] == "[slide s1]\nA pump has a barrel.\n\n[slide s2]\nThe valve holds air."
    assert call["target_slides"] == 4
    types = json.loads(call["slide_types"])
    assert set(types) == set(SLIDE_TYPES) and len(types) == 7
    assert all(types[t]["purpose"] == PURPOSE[t] and "lines" in types[t] for t in types)
    assert out["slides"][0]["content_markdown"].endswith("{{" + ASSET + "}}")
    assert out["callouts"] == ANSWER["callouts"] and out["dropped"]["unknown_assets"] == 0


def test_forward_sends_the_given_capacities():
    caps = capacities()
    caps["split"]["words"] = 17
    synth, _ = run(ANSWER, target_slides=2, caps=caps)
    assert json.loads(synth.generate.calls[0]["slide_types"])["split"]["words"] == 17


def test_a_json_fence_is_stripped():
    _, out = run("```json\n" + json.dumps(ANSWER) + "\n```", target_slides=1)
    assert len(out["slides"]) == 1


@pytest.mark.parametrize("answer, reason", [("this is not json", "not valid JSON"), ('{"slides": "x"}', "no list of slides"),
                                            ("[1]", "no list of slides")])
def test_an_unusable_answer_raises_with_a_reason(answer, reason):
    with pytest.raises(SynthesisOutputError, match=reason):
        run(answer, target_slides=1)


# --------------------------------------------------------- the fake LM, end to end ---

def test_the_signature_works_with_the_adapter_under_a_fake_lm(monkeypatch):
    from litellm import ModelResponse
    seen = []
    reply = ("[[ ## reasoning ## ]]\nTwo slides cover it.\n\n[[ ## slide_plans ## ]]\n" + json.dumps(ANSWER)
             + "\n\n[[ ## completed ## ]]")

    def forward(self, prompt=None, messages=None, **kw):
        seen.append(messages)
        return ModelResponse(choices=[{"message": {"role": "assistant", "content": reply}, "finish_reason": "stop"}],
                             model="fake")

    monkeypatch.setattr(dspy.LM, "forward", forward)
    lm = dspy.LM("openai/fake", api_key="none", cache=False)
    with dspy.context(lm=lm):
        out = ContentSynthesizer()(SOURCES, "go", section_title="Pumps", target_slides=3)
    assert len(seen) == 1
    sent = json.dumps(seen[0])
    assert "[slide s1]" in sent and "target_slides" in sent and "slide_types" in sent
    assert [s["title"] for s in out["slides"]] == ["Pump"] and out["slides"][0]["asset_id"] == ASSET


# ------------------------------------------------------ the service's write ---

PLANS_QUERY_ROW = {"slide_ids": ["s1", "s2"], "source_order": ["s1", "s2"], "rationale": "Why", "title": "Pumps",
                   "target_layout": "split", "key_concepts": [], "slide_target": None, "slide_plans": None,
                   "content_markdown": "old text"}


class Graph:
    """A recording Neo4j client. `save_answers` is what the successive plan writes return."""

    def __init__(self, row=None, save_answers=None):
        self.row = dict(PLANS_QUERY_ROW, **(row or {}))
        self.save_answers = list(save_answers if save_answers is not None else [[{"id": "n1"}]])
        self.saves, self.statuses, self.reads = [], [], 0

    def execute_query(self, query, params=None):
        if query == NODE_QUERY:
            self.reads += 1
            return [self.row]
        if query == SAVE_SYNTHESIS_QUERY:
            self.saves.append(params)
            return self.save_answers.pop(0) if self.save_answers else []
        if "SET n.status = $status" in query:
            self.statuses.append(params)
            return []
        if "RETURN s.id as id" in query:
            return [{"id": i, "elements": None, "text": f"text {i}", "course_id": None} for i in params["slide_ids"]]
        if "SECTION" in query.upper() and "HAS_SLIDE" in query or "TEACHES" in query or "ALIGNS_TO" in query:
            return []
        raise AssertionError(f"unexpected query: {query}")


class StubSynth:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def __call__(self, slides, instruction, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.result


def good(n=2):
    return {"slides": [{"title": f"T{i}", "slide_type": "split", "content_markdown": f"- point {i}",
                        "source_slide_ids": ["s1"], "asset_id": None} for i in range(1, n + 1)],
            "callouts": [], "dropped": {}}


def service(graph, synth):
    svc = SynthesisService.__new__(SynthesisService)
    svc.neo4j_client, svc.synthesizer = graph, synth
    return svc


def test_the_plans_are_written_with_the_next_rev_and_their_joined_content():
    g = Graph()
    service(g, StubSynth(good())).synthesize_node("n1", "go")
    (w,) = g.saves
    stored = json.loads(w["plans"])
    plans = stored["plans"]
    assert stored["rev"] == 1 and [p["id"] for p in plans] == ["n1/1", "n1/2"]
    assert all(p["origin"] == "synthesized" and "asset_id" not in p for p in plans)
    assert w["content"] == joined_markdown("Pumps", plans) == "## T1\n\n- point 1\n\n## T2\n\n- point 2"
    assert w["old"] is None and w["old_content"] == "old text" and (w["sent"], w["left_out"]) == (2, 0)
    assert g.statuses == []


def test_the_rev_is_the_stored_one_plus_one():
    old = stored_json(4, "old text", [{"id": "n1/1", "title": "Pumps", "slide_type": "split",
                                       "content_markdown": "old text", "source_slide_ids": [], "origin": "edited"}])
    g = Graph({"slide_plans": old})
    service(g, StubSynth(good(1))).synthesize_node("n1", "go")
    assert json.loads(g.saves[0]["plans"])["rev"] == 5 and g.saves[0]["old"] == old


def test_an_unset_target_is_the_source_slide_count_and_a_set_one_is_passed_on():
    for target, want in ((None, 2), (5, 5), (0, 2)):
        synth = StubSynth(good())
        service(Graph({"slide_target": target}), synth).synthesize_node("n1", "go")
        assert synth.calls[0]["target_slides"] == want
        assert set(synth.calls[0]["caps"]) == set(SLIDE_TYPES)


def test_an_unset_target_is_capped_at_the_synthesis_slide_cap(monkeypatch):
    monkeypatch.setenv("WB_SYNTHESIS_SLIDE_CAP", "1")
    synth = StubSynth(good())
    service(Graph({"slide_target": None}), synth).synthesize_node("n1", "go")
    assert synth.calls[0]["target_slides"] == 1


def test_default_slide_target():
    assert default_slide_target(3, 9, 16) == 3
    assert default_slide_target(None, 9, 16) == 9
    assert default_slide_target(None, 20, 16) == 16
    assert default_slide_target(True, 9, 16) == 9 and default_slide_target(-1, 9, 16) == 9


def test_an_unusable_answer_is_one_call_and_an_error_with_the_reason():
    g, synth = Graph(), StubSynth(error=SynthesisOutputError("The model's answer was not valid JSON."))
    service(g, synth).synthesize_node("n1", "go")
    assert len(synth.calls) == 1
    assert g.statuses == [{"id": "n1", "status": "error", "error": "The model's answer was not valid JSON."}]
    assert g.saves == []


def test_no_usable_slides_is_an_error():
    g = Graph()
    service(g, StubSynth({"slides": [], "callouts": [], "dropped": {}})).synthesize_node("n1", "go")
    assert g.statuses == [{"id": "n1", "status": "error", "error": "The model returned no usable slides."}]
    assert g.saves == []


def test_a_cited_slide_outside_the_section_fails_with_the_first_problem():
    bad = good(1)
    bad["slides"][0]["source_slide_ids"] = ["elsewhere"]
    g = Graph()
    service(g, StubSynth(bad)).synthesize_node("n1", "go")
    assert g.saves == [] and "not in this section" in g.statuses[0]["error"]


def test_a_save_made_while_synthesis_ran_is_kept_and_the_conflict_reported():
    g = Graph(save_answers=[[]])  # the compare-and-set finds the section changed since it was read
    synth = StubSynth(good())
    service(g, synth).synthesize_node("n1", "go")
    assert len(g.saves) == 1 and g.reads == 1 and len(synth.calls) == 1  # no re-read, no second write
    assert g.statuses == [{"id": "n1", "status": "error", "error": SAVED_MEANWHILE}]
    assert "saved while it was being synthesized" in SAVED_MEANWHILE and "kept" in SAVED_MEANWHILE
