"""Unplaced slides get a suggested section and a reason; the user accepts, moves or dismisses each."""
import importlib.util
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import src.services.generator_service as gs
from src.services.generator_service import GeneratorService, _add_evidence, _by_evidence, suggest_homes
from src.workbench.unplaced import unplaced_for_tree

ROOT = Path(__file__).resolve().parents[1]


# ------------------------------------------------------------ near misses ---

def test_below_floor_slides_are_recorded_and_the_kept_list_is_unchanged():
    found = {}
    _add_evidence(found, "weak", "valves", 5, "")        # 1/6 = 0.1667, under the floor
    _add_evidence(found, "weak", "pumps", 3, "")         # + 0.25 = 0.4167: kept
    _add_evidence(found, "near", "pumps", 9, "")         # 0.1, under
    _add_evidence(found, "near", "valves", 4, "")        # + 0.2 = 0.3, still under
    _add_evidence(found, "strong", "valves", 0, "")
    below = {}
    kept = _by_evidence(found, 2, below)
    assert [k["slide_id"] for k in kept] == ["strong", "weak"]
    assert below == {"near": {"evidence": 0.3, "concept": "pumps", "rank": 4}}
    assert [k["slide_id"] for k in kept] == [k["slide_id"] for k in sorted(kept, key=lambda s: -s["evidence"])]


# ----------------------------------------------------------- suggest_homes ---

def secs(*concept_lists, placeholder=(), unassigned=True):
    out = [{"title": f"S{i}", "key_concepts": c, "is_placeholder": i in placeholder}
           for i, c in enumerate(concept_lists)]
    if unassigned:
        out.append({"title": "U", "key_concepts": [], "is_unassigned": True})
    return out


def row(slide, concept, salience=0.5):
    return {"slide_id": slide, "concept": concept, "salience": salience, "course_id": "c"}


def homes(unplaced, sections, below=None, rows=(), text=None):
    text = text if text is not None else {u: "text" for u in unplaced}
    return suggest_homes([{"slide_id": u} for u in unplaced], sections, below or {}, list(rows), text)


def test_teaches_beats_weak_search_and_gives_the_reason():
    sections = secs(["Valves"], ["Pumps"])
    out = homes(["a"], sections, below={0: {"a": {"evidence": 0.3, "concept": "Valves", "rank": 4}}},
                rows=[row("a", "pumps")])
    assert out == [{"slide_id": "a", "section_index": 1, "kind": "teaches",
                    "reason": "Teaches “Pumps”, a key concept of this section"}]


def test_the_section_sharing_most_concepts_wins_then_salience_then_order():
    sections = secs(["a1", "b1"], ["a1"], ["a1", "b1"], ["a1"])
    assert homes(["s"], sections, rows=[row("s", "a1"), row("s", "b1")])[0]["section_index"] == 0  # most, then order
    assert homes(["s"], sections, rows=[row("s", "a1")])[0]["section_index"] == 0  # tie everywhere: earlier
    sections = secs(["a1"], ["b1"])
    out = homes(["s"], sections, rows=[row("s", "a1", 0.2), row("s", "b1", 0.9)])[0]
    assert out["section_index"] == 1 and "“b1”" in out["reason"]
    sections = secs(["a1"], ["a1", "b1"])
    assert homes(["s"], sections, rows=[row("s", "a1", 0.1), row("s", "b1", 0.1)])[0]["section_index"] == 1


def test_concept_names_compare_case_insensitively_and_the_reason_uses_the_sections_spelling():
    out = homes(["s"], secs(["  Heat Exchangers "]), rows=[row("s", "heat EXCHANGERS")])[0]
    assert out["kind"] == "teaches" and out["reason"] == \
        "Teaches “Heat Exchangers”, a key concept of this section"


def test_a_placeholder_is_eligible_and_the_unassigned_section_never_is():
    sections = secs(["Pumps"], placeholder={0})
    sections[-1]["key_concepts"] = ["Valves"]  # even with concepts, the parking lot is no home
    assert homes(["s"], sections, rows=[row("s", "valves")])[0]["section_index"] is None
    assert homes(["s"], sections, rows=[row("s", "pumps")])[0]["section_index"] == 0


def test_weak_search_takes_the_highest_evidence_then_the_earlier_section():
    sections = secs(["x"], ["y"], ["z"])
    below = {0: {"s": {"evidence": 0.2, "concept": "x", "rank": 4}},
             1: {"s": {"evidence": 0.3, "concept": "y", "rank": 2}},
             2: {"s": {"evidence": 0.3, "concept": "z", "rank": 2}}}
    out = homes(["s"], sections, below=below)[0]
    assert out == {"slide_id": "s", "section_index": 1, "kind": "weak_search",
                   "reason": "This section's search for “y” found it at rank 3, below the bar for placing it"}


def test_no_suggestion_when_nothing_found_it():
    sections = secs(["x"])
    out = homes(["empty", "other"], sections, text={"empty": "  \n", "other": "words"})
    assert out[0] == {"slide_id": "empty", "section_index": None, "kind": "no_text",
                      "reason": "The slide has no text"}
    assert out[1] == {"slide_id": "other", "section_index": None, "kind": "none",
                      "reason": "No section's search found it, and it teaches none of the outline's key concepts"}


def test_one_entry_per_unplaced_slide_in_order():
    assert [h["slide_id"] for h in homes(["c", "a", "b"], secs(["x"]))] == ["c", "a", "b"]


# ------------------------------------------------- generator, fixture reader ---

class FakeReader:
    def __init__(self):
        self.teaching_calls = []

    def search(self, concept, course_ids, limit):
        return {"valves": ["s1"], "pumps": ["s1", "s2", "s3", "s4", "s5"]}.get(concept, [])

    def slides_teaching(self, names):
        self.teaching_calls.append(list(names))
        return [row("s6", "Pumps"), row("placed", "Pumps")]


def test_generate_skeleton_puts_one_suggestion_on_the_unassigned_section_per_unplaced_slide():
    class Svc(GeneratorService):
        def __init__(self):
            self.reader = FakeReader()
            self.persisted = None

        def _fetch_source_outlines(self, ids):
            return [{"id": "o"}], ["c"], set()

        def _use_master_outline(self, master):
            return [{"title": "Fluids", "key_concepts": ["valves", "pumps"]},
                    {"title": "Empty", "key_concepts": [], "rationale": "NO_SOURCE_DATA"}]

        def _fetch_all_slides_for_courses(self, ids):
            texts = {"s1": "a", "s2": "b", "s6": "c", "s7": "d", "s8": " "}
            return [{"id": k, "text": v} for k, v in texts.items()]

        def _persist_project(self, sections, **kw):
            self.persisted = sections
            return "p"

    svc = Svc()
    out = svc.generate_skeleton(["c"], master_course_id="m")
    parking = out["sections"][-1]
    assert parking["is_unassigned"]
    sugg = parking["unplaced_suggestions"]
    assert [u["slide_id"] for u in sugg] == [s["slide_id"] for s in parking["suggested_slides"]]
    assert {u["slide_id"] for u in sugg} == {"s6", "s7", "s8"}
    by_id = {u["slide_id"]: u for u in sugg}
    assert by_id["s6"]["kind"] == "teaches" and by_id["s6"]["section_index"] == 0
    assert by_id["s7"]["kind"] == "none" and by_id["s8"]["kind"] == "no_text"
    assert len(svc.reader.teaching_calls) == 1 and sorted(svc.reader.teaching_calls[0]) == ["pumps", "valves"]


def test_a_legacy_run_without_a_reader_skips_the_teaches_step():
    svc = GeneratorService.__new__(GeneratorService)
    svc.reader = None
    assert svc._teaching_rows([{"key_concepts": ["a"]}], {"x"}) == []


# ----------------------------------------------------------------- persist ---

class Graph:
    def __init__(self):
        self.calls = []

    def execute_query(self, query, params=None):
        self.calls.append((query, params or {}))
        return []


def test_persist_stores_section_ids_for_the_suggestions_on_the_unassigned_node_only():
    svc = GeneratorService.__new__(GeneratorService)
    svc.neo4j_client = Graph()
    sections = [{"title": "A"}, {"title": "B"},
                {"title": "U", "is_unassigned": True, "suggested_slides": [],
                 "unplaced_suggestions": [
                     {"slide_id": "s1", "section_index": 1, "kind": "teaches", "reason": "r"},
                     {"slide_id": "s2", "section_index": None, "kind": "none", "reason": "q"}]}]
    pid = svc._persist_project(sections, title="T")
    sets = [(q, p) for q, p in svc.neo4j_client.calls if "unplaced_suggestions" in q]
    assert len(sets) == 1 and sets[0][1]["target_id"] == f"{pid}_target_2"
    assert json.loads(sets[0][1]["unplaced"]) == [
        {"slide_id": "s1", "section_id": f"{pid}_target_1", "kind": "teaches", "reason": "r"},
        {"slide_id": "s2", "section_id": None, "kind": "none", "reason": "q"}]


# -------------------------------------------------------------- tree helper ---

STORED = json.dumps([
    {"slide_id": "s1", "section_id": "n1", "kind": "teaches", "reason": "r1"},
    {"slide_id": "s2", "section_id": "gone", "kind": "weak_search", "reason": "r2"},
    {"slide_id": "s3", "section_id": None, "kind": "none", "reason": "r3"},
    {"slide_id": "s4", "section_id": "n1", "kind": "teaches", "reason": "r4"}])


def test_tree_helper_resolves_titles_and_marks_removed_sections():
    out = unplaced_for_tree(STORED, ["s1", "s2", "s3"], {"n1": "Current title"})
    assert [u.slide_id for u in out] == ["s1", "s2", "s3"]  # s4 is no longer on the node
    assert (out[0].section_id, out[0].section_title, out[0].reason) == ("n1", "Current title", "r1")
    assert (out[1].section_id, out[1].section_title) == (None, None)
    assert out[1].reason == "r2 (the suggested section was removed)"
    assert out[2].section_id is None and out[2].reason == "r3"


@pytest.mark.parametrize("raw", [None, "", "{not json", "{}", "[1, 2]", 5])
def test_tree_helper_never_fails_on_bad_json(raw):
    out = unplaced_for_tree(raw, ["s1"], {})
    assert [(u.slide_id, u.section_id, u.reason) for u in out] == [("s1", None, "No suggestion was recorded for this slide")]


def test_tree_helper_lists_slides_without_a_stored_suggestion_after_the_stored_ones():
    # a project generated before suggestions, or a slide dragged onto the unassigned section
    out = unplaced_for_tree(STORED, ["s9", "s3", "s1", "s9"], {"n1": "T"})
    assert [u.slide_id for u in out] == ["s1", "s3", "s9"]
    assert (out[2].section_id, out[2].kind, out[2].reason) == (None, "none", "No suggestion was recorded for this slide")


# ------------------------------------------------------------------- route ---

PROJECT = "p1"


@pytest.fixture
def harness(monkeypatch):
    monkeypatch.setenv("SOURCE_READER", "fixture")
    monkeypatch.setenv("WB_STORE_WRITES", "on")
    from src.auth.security import User, get_current_user
    from src.workbench import main

    state = {"calls": [], "owned": {"u", "t1", "t2", "other"}, "slides_on_u": ["s1", "s2"],
             "suggestions": json.dumps([{"slide_id": "s1", "section_id": "t1", "kind": "teaches", "reason": "r"},
                                        {"slide_id": "s2", "section_id": None, "kind": "none", "reason": "q"}]),
             "nodes": {"u": ("suggestion", True, PROJECT), "t1": ("suggestion", False, PROJECT),
                       "t2": ("draft", False, PROJECT), "other": ("suggestion", False, "p2")}}

    def execute_query(query, params=None):
        params = params or {}
        state["calls"].append((query, params))
        if "-[:HAS_CHILD*0..]->(n)" in query:
            return [{"n.id": params["id"]}] if params["id"] in state["owned"] else []
        if "AS on_node" in query:
            return [{"is_unassigned": True, "project_id": PROJECT, "suggestions": state["suggestions"],
                     "resolved": state.get("resolved"), "edges": state.get("edges", []),
                     "on_node": 1 if params["sid"] in state["slides_on_u"] else 0}]
        if "t.status AS status" in query:
            node = state["nodes"].get(params["tid"])
            return [{"status": node[0], "is_unassigned": node[1], "project_id": node[2]}] if node else []
        return []

    monkeypatch.setattr(main.neo4j_client, "execute_query", execute_query, raising=False)
    monkeypatch.setattr(main, "slide_decks", lambda ids: {i: "deck9" for i in ids})
    main.app.dependency_overrides[get_current_user] = lambda: User(id="u1", email="u1@example.com")
    yield TestClient(main.app, raise_server_exceptions=False), state
    main.app.dependency_overrides.pop(get_current_user, None)


def resolve(client, **body):
    return client.post("/draft/unplaced/resolve", json={"node_id": "u", **body})


def writes(state):
    return [q for q, _ in state["calls"] if "SET " in q or "DELETE" in q or "MERGE" in q]


def test_a_slide_not_on_the_node_is_404(harness):
    client, state = harness
    r = resolve(client, slide_id="zzz", action="dismiss")
    assert r.status_code == 404 and not writes(state)


def test_accept_without_a_suggestion_is_409(harness):
    client, state = harness
    r = resolve(client, slide_id="s2", action="accept")
    assert r.status_code == 409 and r.json()["detail"] == "no suggested section" and not writes(state)


def test_accept_with_a_removed_section_is_409(harness):
    client, state = harness
    state["nodes"].pop("t1")
    assert resolve(client, slide_id="s1", action="accept").status_code == 409


@pytest.mark.parametrize("target", [None, "u", "other"])
def test_a_bad_move_target_is_400(harness, target):
    client, state = harness
    body = {"slide_id": "s1", "action": "move"}
    if target:
        body["target_node_id"] = target
    r = resolve(client, **body)
    assert r.status_code == 400 and not writes(state)


def test_a_move_to_an_unassigned_node_is_400(harness):
    client, state = harness
    state["nodes"]["t1"] = ("suggestion", True, PROJECT)
    assert resolve(client, slide_id="s1", action="move", target_node_id="t1").status_code == 400


def test_a_move_into_a_suggestion_target_adds_a_suggested_source(harness):
    client, state = harness
    r = resolve(client, slide_id="s2", action="move", target_node_id="t1")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "action": "move", "slide_id": "s2", "target_node_id": "t1"}
    ws = "\n".join(writes(state))
    assert "MERGE (t)-[:SUGGESTED_SOURCE]->(s)" in ws and "MERGE (t)-[:DERIVED_FROM]->(s)" not in ws
    assert "source_deck_ids" not in ws


def test_a_move_into_a_draft_target_adds_a_derived_from_and_the_deck(harness):
    client, state = harness
    r = resolve(client, slide_id="s2", action="move", target_node_id="t2")
    assert r.status_code == 200
    ws = "\n".join(writes(state))
    assert "MERGE (t)-[:DERIVED_FROM]->(s)" in ws and "MERGE (t)-[:SUGGESTED_SOURCE]->(s)" not in ws
    deck_call = next(p for q, p in state["calls"] if "source_deck_ids" in q)
    assert deck_call == {"tid": "t2", "deck_ids": ["deck9"]}


def test_accept_uses_the_stored_section_and_records_it(harness):
    client, state = harness
    r = resolve(client, slide_id="s1", action="accept")
    assert r.status_code == 200 and r.json()["target_node_id"] == "t1"
    final_q, final_p = state["calls"][-1]
    assert "DELETE r" in final_q and final_p["sid"] == "s1"
    logged = json.loads(final_p["resolved"])
    assert logged[-1]["slide_id"] == "s1" and logged[-1]["action"] == "accept"
    assert logged[-1]["target_node_id"] == "t1" and logged[-1]["user"] == "u1" and logged[-1]["at"]


def test_dismiss_only_clears_the_slide_and_is_recorded(harness):
    client, state = harness
    r = resolve(client, slide_id="s2", action="dismiss")
    assert r.status_code == 200 and r.json()["target_node_id"] is None
    ws = writes(state)
    assert len(ws) == 1 and "MERGE" not in ws[0]
    assert json.loads(state["calls"][-1][1]["resolved"])[-1]["action"] == "dismiss"


def test_a_node_the_user_does_not_own_is_404(harness):
    client, state = harness
    state["owned"].discard("u")
    assert resolve(client, slide_id="s1", action="dismiss").status_code == 404


# ------------------------------------------------------------------ scorer ---

def test_the_scorer_reports_the_suggestions(tmp_path, capsys):
    spec = importlib.util.spec_from_file_location("score_outline_unplaced", ROOT / "scripts" / "score_outline.py")
    so = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(so)
    assert so.main(["--harmonizer", "fallback", "--scenario", "edge", "--out", str(tmp_path)]) == 0
    res = json.loads((tmp_path / "scores.json").read_text(encoding="utf-8"))["results"][0]
    s = res["slides"]
    assert 0 <= s["unplaced_suggested_fit"] <= s["unplaced_suggested"] <= s["unplaced"]
    by_kind = res["unplaced_suggestions_by_kind"]
    assert sum(v["n"] for k, v in by_kind.items() if k not in ("none", "no_text")) == s["unplaced_suggested"]
    assert all("suggested_kind" in d for d in res["unplaced"])
    assert "unplaced with a suggestion:" in so.summary(res)
    # an older run lacks the fields: compare prints ? and stays three lines
    old = json.loads(json.dumps(res))
    for k in ("unplaced_suggested", "unplaced_suggested_fit"):
        old["slides"].pop(k)
    (tmp_path / "old.json").write_text(json.dumps({"results": [old]}), encoding="utf-8")
    capsys.readouterr()
    so.compare(tmp_path / "old.json", tmp_path / "scores.json")
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 3 and "unplaced suggested ? ->" in lines[0] and "(fit ? ->" in lines[0]


# ------------------------------------------------ step 2 additions: tests ---

from src.services.generator_service import suggest_for_existing_project  # noqa: E402
from src.workbench.unplaced import (NOT_RECORDED, REMOVED_SUFFIX, dismissed_for_tree,  # noqa: E402
                                    merge_suggestions, restore_edge)


def test_a_placeholder_target_says_the_section_had_no_sources():
    out = homes(["a"], secs(["X"], placeholder={0}), rows=[row("a", "x")])
    assert out[0]["kind"] == "teaches"
    assert out[0]["reason"] == "Teaches “X”, a key concept of this section, a section that had no sources"
    plain = homes(["a"], secs(["X"]), rows=[row("a", "x")])
    assert plain[0]["reason"] == "Teaches “X”, a key concept of this section"


def found(sid, evidence, concept="V", rank=0):
    return {sid: {"evidence": evidence, "concept": concept, "rank": rank}}


def test_search_sits_between_teaches_and_weak_search_and_picks_the_best_section():
    sections = secs(["V"], ["P"], ["Q"])
    below = {2: {"a": {"evidence": 0.3, "concept": "Q", "rank": 4}}}
    fbs = {0: found("a", 0.5), 1: found("a", 0.9, "P", 1)}
    unplaced = [{"slide_id": "a"}]
    assert suggest_homes(unplaced, sections, below, [], {"a": "t"})[0]["kind"] == "weak_search"
    out = suggest_homes(unplaced, sections, below, [], {"a": "t"}, found_by_section=fbs)
    assert (out[0]["kind"], out[0]["section_index"]) == ("search", 1)
    assert out[0]["reason"] == "This section's search for “P” found it at rank 2"
    out = suggest_homes(unplaced, sections, below, [row("a", "q")], {"a": "t"}, found_by_section=fbs)
    assert (out[0]["kind"], out[0]["section_index"]) == ("teaches", 2)
    tie = suggest_homes(unplaced, sections, {}, [], {"a": "t"},
                        found_by_section={0: found("a", 0.5), 1: found("a", 0.5)})
    assert tie[0]["section_index"] == 0


class ExistingReader:
    def __init__(self):
        self.calls = []

    def search(self, concept, course_ids, limit):
        self.calls.append(("search", concept, course_ids))
        return {"valves": ["s2", "s1"], "pumps": ["x1", "x2", "x3", "x4", "s3"], "gauges": ["s4"]}.get(concept, [])

    def slides_teaching(self, names):
        self.calls.append(("slides_teaching", list(names)))
        return [row("s4", "Gauges")]

    def __getattr__(self, name):
        raise AssertionError(f"the reader was asked for {name}")


def test_suggest_for_existing_uses_search_and_teaches_only_and_keeps_order_and_ids():
    reader = ExistingReader()
    sections = [{"id": "t1", "title": "A", "key_concepts": ["valves"], "is_placeholder": False},
                {"id": "t2", "title": "B", "key_concepts": ["pumps"], "is_placeholder": False},
                {"id": "t3", "title": "C", "key_concepts": ["gauges"], "is_placeholder": False},
                {"id": "t4", "title": "D", "key_concepts": ["ghost"], "is_placeholder": True}]
    ids = ["s3", "s1", "s4", "s9"]
    text = {"s3": "t", "s1": "t", "s4": "t", "s9": ""}
    out = suggest_for_existing_project(reader, sections, ids, ["c1"], text)
    assert [o["slide_id"] for o in out] == ids
    by = {o["slide_id"]: o for o in out}
    assert (by["s1"]["kind"], by["s1"]["section_id"]) == ("search", "t1")      # rank 1 in A
    assert (by["s3"]["kind"], by["s3"]["section_id"]) == ("weak_search", "t2")  # rank 5 alone
    assert (by["s4"]["kind"], by["s4"]["section_id"]) == ("teaches", "t3")      # teaches beats its search hit
    assert (by["s9"]["kind"], by["s9"]["section_id"]) == ("no_text", None)
    assert not any(c[0] == "search" and c[1] == "ghost" for c in reader.calls)  # a placeholder is not searched
    assert {c[0] for c in reader.calls} <= {"search", "slides_teaching"}


def test_suggest_for_existing_needs_the_reader():
    svc = GeneratorService.__new__(GeneratorService)
    svc.reader = None
    with pytest.raises(RuntimeError, match="needs the source reader"):
        svc.suggest_for_existing([], ["a"], [], {})


def log(*entries):
    return json.dumps(list(entries))


def test_restore_edge_round_trips_and_defaults_old_entries():
    d = {"slide_id": "a", "action": "dismiss"}
    assert restore_edge(log({**d, "edge": "DERIVED_FROM"}), "a") == "DERIVED_FROM"
    assert restore_edge(log({**d, "edge": "SUGGESTED_SOURCE"}), "a") == "SUGGESTED_SOURCE"
    assert restore_edge(log(d), "a") == "SUGGESTED_SOURCE"
    assert restore_edge(log({"slide_id": None, "action": "suggest"}, d), "a") == "SUGGESTED_SOURCE"


@pytest.mark.parametrize("last", ["accept", "move", "restore"])
def test_restore_edge_is_none_unless_the_last_entry_is_a_dismissal(last):
    entries = [{"slide_id": "a", "action": "dismiss"}, {"slide_id": "a", "action": last}]
    assert restore_edge(log(*entries), "a") is None
    assert restore_edge(None, "a") is None
    assert restore_edge(log({"slide_id": "b", "action": "dismiss"}), "a") is None


def test_dismissed_for_tree():
    sugg = json.dumps([{"slide_id": "a", "section_id": "t1", "kind": "teaches", "reason": "ra"},
                       {"slide_id": "b", "section_id": "gone", "kind": "teaches", "reason": "rb"}])
    entries = log(
        {"slide_id": "a", "action": "dismiss", "user": "u", "at": "2026-01-01T00:00:00"},
        {"slide_id": "b", "action": "dismiss", "user": "u", "at": "2026-01-03T00:00:00"},
        {"slide_id": "c", "action": "dismiss", "user": "u", "at": "2026-01-02T00:00:00"},
        {"slide_id": "d", "action": "dismiss", "at": "2026-01-04T00:00:00"},
        {"slide_id": "d", "action": "restore", "at": "2026-01-05T00:00:00"},
        {"slide_id": "e", "action": "dismiss", "at": "2026-01-06T00:00:00"},
        {"slide_id": None, "action": "suggest", "at": "2026-01-07T00:00:00"})
    out = dismissed_for_tree(entries, sugg, ["e"], {"t1": "Valves"})
    assert [d.slide_id for d in out] == ["b", "c", "a"]          # newest first; restored and on-node absent
    by = {d.slide_id: d for d in out}
    assert (by["a"].section_title, by["a"].reason) == ("Valves", "ra")
    assert by["b"].section_title is None and by["b"].reason == "rb" + REMOVED_SUFFIX
    assert by["c"].reason == NOT_RECORDED and by["c"].section_title is None
    assert dismissed_for_tree("bad json", sugg, [], {}) == []


def test_merge_suggestions_keeps_old_entries_only_for_slides_off_the_node():
    old = json.dumps([{"slide_id": "on", "kind": "none", "reason": "o"},
                      {"slide_id": "dismissed", "kind": "teaches", "reason": "d", "section_id": "t1"},
                      {"slide_id": "again", "kind": "none", "reason": "old"}])
    new = [{"slide_id": "on", "section_id": None, "kind": "none", "reason": "n"},
           {"slide_id": "again", "section_id": "t2", "kind": "search", "reason": "new"}]
    out = merge_suggestions(old, new, ["on", "again"])
    assert [d["slide_id"] for d in out] == ["on", "again", "dismissed"]
    assert out[0]["reason"] == "n" and out[1]["reason"] == "new"
    assert merge_suggestions("junk", new, ["on"]) == new


# --- routes: restore, dismiss edge, suggest ---

@pytest.mark.parametrize("edge,marker", [("DERIVED_FROM", "MERGE (n)-[:DERIVED_FROM]->(s)"),
                                         ("SUGGESTED_SOURCE", "MERGE (n)-[:SUGGESTED_SOURCE]->(s)")])
def test_restore_relinks_a_dismissed_slide_by_its_recorded_edge(harness, edge, marker):
    client, state = harness
    state["slides_on_u"] = []
    state["resolved"] = log({"slide_id": "s2", "action": "dismiss", "edge": edge})
    r = resolve(client, slide_id="s2", action="restore")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "action": "restore", "slide_id": "s2", "target_node_id": None}
    q, p = state["calls"][-1]
    assert marker in q and "DELETE" not in q
    last = json.loads(p["resolved"])[-1]
    assert last["action"] == "restore" and last["slide_id"] == "s2" and last["target_node_id"] is None
    assert len(json.loads(p["resolved"])) == 2  # nothing deleted from the log


def test_restore_conflicts(harness):
    client, state = harness
    state["slides_on_u"] = []
    state["resolved"] = log({"slide_id": "s2", "action": "accept"})
    r = resolve(client, slide_id="s2", action="restore")
    assert r.status_code == 409 and r.json()["detail"] == "Only a dismissed slide can be restored"
    state["slides_on_u"] = ["s2"]
    state["resolved"] = log({"slide_id": "s2", "action": "dismiss"})
    r = resolve(client, slide_id="s2", action="restore")
    assert r.status_code == 409 and r.json()["detail"] == "That slide is already on this unassigned section"
    assert not writes(state)


def test_dismiss_records_which_edge_the_slide_was_on(harness):
    client, state = harness
    for edges, want in [(["DERIVED_FROM"], "DERIVED_FROM"), (["SUGGESTED_SOURCE"], "SUGGESTED_SOURCE")]:
        state["edges"] = edges
        assert resolve(client, slide_id="s1", action="dismiss").status_code == 200
        assert json.loads(state["calls"][-1][1]["resolved"])[-1]["edge"] == want
    assert resolve(client, slide_id="s1", action="move", target_node_id="t1").status_code == 200
    assert "edge" not in json.loads(state["calls"][-1][1]["resolved"])[-1]


def test_suggest_route_stores_merged_suggestions_and_logs_the_run(harness, monkeypatch):
    client, state = harness
    from src.workbench import main as m
    base = m.neo4j_client.execute_query
    sections = [{"id": "t1", "title": "A", "key_concepts": ["valves"], "is_placeholder": False, "order": 1}]

    def eq(query, params=None):
        params = params or {}
        if "AS suggested_ids" in query:
            state["calls"].append((query, params))
            return [{"is_unassigned": True, "project_id": PROJECT, "deck_ids": ["deckA"],
                     "suggestions": json.dumps([{"slide_id": "gone", "section_id": "t1", "kind": "none",
                                                 "reason": "old"}]),
                     "resolved": None, "suggested_order": ["s1"], "source_ids": [], "source_order": None,
                     "suggested_ids": ["s1"]}]
        if "RETURN DISTINCT n.id AS id" in query:
            return sections
        if "RETURN s.id AS id, s.text" in query:
            return [{"id": "s1", "text": "valves"}]
        return base(query, params)

    monkeypatch.setattr(m.neo4j_client, "execute_query", eq, raising=False)
    monkeypatch.setattr(m, "get_source_reader", lambda: ExistingReader())
    r = client.post("/draft/unplaced/suggest", json={"node_id": "u"})
    assert r.status_code == 200, r.text
    assert r.json() == {"status": "ok", "count": 1, "by_kind": {"search": 1}}
    q, p = next((q, p) for q, p in reversed(state["calls"]) if "unplaced_suggestions = $stored" in q)
    stored = json.loads(p["stored"])
    assert [d["slide_id"] for d in stored] == ["s1", "gone"] and stored[0]["section_id"] == "t1"
    logged = json.loads(p["resolved"])[-1]
    assert logged["action"] == "suggest" and logged["slide_id"] is None and logged["count"] == 1


def test_suggest_route_needs_the_reader(harness, monkeypatch):
    client, state = harness
    from src.workbench import main as m
    base = m.neo4j_client.execute_query
    monkeypatch.setattr(m, "get_source_reader", lambda: None)
    monkeypatch.setattr(m.neo4j_client, "execute_query",
                        lambda q, p=None: [{"is_unassigned": True, "project_id": PROJECT}] if "AS suggested_ids" in q
                        else base(q, p), raising=False)
    assert client.post("/draft/unplaced/suggest", json={"node_id": "u"}).status_code == 503
