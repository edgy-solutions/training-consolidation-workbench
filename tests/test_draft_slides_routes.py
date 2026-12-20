"""The slide plan routes: save, slide target, paginate, pages. A fake graph; no store is touched."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.workbench.slide_plans import stored_json
from tests.deck_fixtures import course_data

OWNER_MARK = "-[:HAS_CHILD*0..]->(n)"
NODE = {"title": "Pumps", "content_markdown": "- gear\n- vane", "slide_plans": None, "target_layout": "documentary",
        "source_order": None, "source_refs": ["s1", "s2"]}


def plan(i, **kw):
    return {"id": f"p{i}", "title": f"Part {i}", "slide_type": "split", "content_markdown": f"- point {i}",
            "source_slide_ids": ["s1"], **kw}


@pytest.fixture
def harness(monkeypatch):
    monkeypatch.setenv("SOURCE_READER", "fixture")
    monkeypatch.setenv("WB_STORE_WRITES", "on")
    from src.auth.security import User, get_current_user
    from src.workbench import main
    from src.publishing import render

    state = {"calls": [], "node": dict(NODE), "save_rows": [{"id": "n1"}], "target_rows": [{"id": "n1"}],
             "mapping": None, "structure": [], "course": course_data()}

    def execute_query(query, params=None):
        state["calls"].append((query, params))
        if "OPTIONAL MATCH (parent)" in query:
            return state["structure"]
        if OWNER_MARK in query:
            return [{"n.id": "n1"}]
        if query == main.NODE_PLANS_QUERY:
            return [state["node"]] if state["node"] is not None else []
        if query == main.SAVE_PLANS_QUERY:
            return state["save_rows"]
        if query == main.SET_SLIDE_TARGET_QUERY:
            return state["target_rows"]
        if query == render.PROJECT_QUERY:
            p = state["course"]["project"]
            return [{"title": p["title"], "deck_ids": p["deck_ids"]}]
        if query == render.COURSE_NODES_QUERY:
            return state["course"]["nodes"]
        if "RETURN p.id as id" in query:
            return [{"id": "n1", "title": "Course", "status": "draft"}]
        if "OPTIONAL MATCH (parent)" in query:
            return state["structure"]
        return []

    monkeypatch.setattr(main.neo4j_client, "execute_query", execute_query, raising=False)
    monkeypatch.setattr(main, "_read_template_mapping", lambda: state["mapping"])
    main.app.dependency_overrides[get_current_user] = lambda: User(id="u1", email="u1@example.com")
    yield TestClient(main.app, raise_server_exceptions=False), state
    main.app.dependency_overrides.pop(get_current_user, None)


def writes(state, query_name):
    from src.workbench import main
    return [c for c in state["calls"] if c[0] == getattr(main, query_name)]


# ---- PUT /draft/node/slides

def test_save_writes_the_plans_and_the_joined_content_and_bumps_the_rev(harness):
    client, state = harness
    r = client.put("/draft/node/slides", json={"node_id": "n1", "rev": 0, "plans": [plan(1), plan(2)]})
    assert r.status_code == 200
    body = r.json()
    joined = "## Part 1\n\n- point 1\n\n## Part 2\n\n- point 2"
    assert body == {"status": "success", "node_id": "n1", "rev": 1, "content_markdown": joined}
    (_, params), = writes(state, "SAVE_PLANS_QUERY")
    assert params["content"] == joined and params["old"] is None and params["old_content"] == NODE["content_markdown"]
    saved = json.loads(params["plans"])
    assert saved["rev"] == 1 and [p["id"] for p in saved["plans"]] == ["p1", "p2"]
    assert all(p["origin"] == "edited" for p in saved["plans"])
    assert params["plans"] == stored_json(1, joined, saved["plans"])


def test_save_with_a_stored_rev_compares_against_the_stored_string(harness):
    client, state = harness
    old = stored_json(3, NODE["content_markdown"], [plan(1, origin="synthesized")])
    state["node"] = {**NODE, "slide_plans": old}
    r = client.put("/draft/node/slides", json={"node_id": "n1", "rev": 3, "plans": [plan(1)]})
    assert r.status_code == 200 and r.json()["rev"] == 4
    assert writes(state, "SAVE_PLANS_QUERY")[0][1]["old"] == old


def test_a_stale_rev_is_409_with_the_current_rev_and_nothing_is_written(harness):
    client, state = harness
    state["node"] = {**NODE, "slide_plans": stored_json(5, NODE["content_markdown"], [plan(1)])}
    r = client.put("/draft/node/slides", json={"node_id": "n1", "rev": 4, "plans": [plan(1)]})
    assert r.status_code == 409 and r.json()["detail"] == {"reason": "stale", "rev": 5}
    assert writes(state, "SAVE_PLANS_QUERY") == []


def test_a_write_that_matches_no_row_is_409(harness):
    client, state = harness
    state["save_rows"] = []
    r = client.put("/draft/node/slides", json={"node_id": "n1", "rev": 0, "plans": [plan(1)]})
    assert r.status_code == 409 and r.json()["detail"]["reason"] == "stale"


def test_a_foreign_slide_id_is_422(harness):
    client, state = harness
    r = client.put("/draft/node/slides", json={"node_id": "n1", "rev": 0, "plans": [plan(1, source_slide_ids=["other"])]})
    assert r.status_code == 422
    assert any("other" in p for p in r.json()["detail"]["problems"])
    assert writes(state, "SAVE_PLANS_QUERY") == []


def test_a_missing_node_is_404(harness):
    client, state = harness
    state["node"] = None
    assert client.put("/draft/node/slides", json={"node_id": "n1", "rev": 0, "plans": []}).status_code == 404


def test_writes_held_is_403_and_nothing_runs(harness, monkeypatch):
    client, state = harness
    monkeypatch.delenv("WB_STORE_WRITES")
    for method, url, body in (
        ("PUT", "/draft/node/slides", {"node_id": "n1", "rev": 0, "plans": []}),
        ("PUT", "/draft/node/slide-target", {"node_id": "n1", "slide_target": 3}),
    ):
        assert client.request(method, url, json=body).status_code == 403
    assert state["calls"] == []


# ---- PUT /draft/node/slide-target

def test_slide_target_sets_an_int_or_null(harness):
    client, state = harness
    r = client.put("/draft/node/slide-target", json={"node_id": "n1", "slide_target": 7})
    assert r.status_code == 200 and r.json()["slide_target"] == 7
    assert writes(state, "SET_SLIDE_TARGET_QUERY")[-1][1] == {"id": "n1", "target": 7}
    assert client.put("/draft/node/slide-target", json={"node_id": "n1", "slide_target": None}).status_code == 200
    assert writes(state, "SET_SLIDE_TARGET_QUERY")[-1][1]["target"] is None


@pytest.mark.parametrize("value", [0, 65, -1, 2.5, "3", True])
def test_slide_target_outside_1_to_64_is_422(harness, value):
    client, state = harness
    r = client.put("/draft/node/slide-target", json={"node_id": "n1", "slide_target": value})
    assert r.status_code == 422 and writes(state, "SET_SLIDE_TARGET_QUERY") == []


# ---- POST /draft/paginate

def test_paginate_answers_pages_and_capacities_and_stores_nothing(harness):
    client, state = harness
    body = "\n".join(f"- point {i}" for i in range(8))
    r = client.post("/draft/paginate", json={"plans": [{"id": "a", "title": "T", "content_markdown": body,
                                                         "source_slide_ids": []}], "default_type": "documentary"})
    assert r.status_code == 200
    out = r.json()
    assert [p["page_id"] for p in out["pages"]] == ["a:1", "a:2"] and out["pages"][1]["title"] == "T (cont.)"
    assert set(out["capacities"]) >= {"documentary", "split", "hero"} and out["capacities"]["hero"]["purpose"]
    assert state["calls"] == []  # no store call at all


def test_paginate_uses_the_mapping_roles(harness):
    client, state = harness
    from src.publishing.deck_export import Mapping
    state["mapping"] = Mapping(path=Path("."), version=1, template="t", max_bullets_per_slide=2,
                               roles={"split": {"layout": "x", "placeholders": {"title": 0, "body": 1}}})
    r = client.post("/draft/paginate", json={"plans": [plan(1)]})
    assert r.json()["pages"][0]["role"] == "split"
    assert r.json()["capacities"]["documentary"]["lines"] == 2


def test_paginate_rejects_bad_plans_and_needs_a_user(harness):
    client, state = harness
    assert client.post("/draft/paginate", json={"plans": [{"id": "a"}]}).status_code == 422
    assert client.post("/draft/paginate", json={"plans": [], "default_type": "nope"}).status_code == 422
    from src.auth.security import get_current_user
    from src.workbench import main
    main.app.dependency_overrides.pop(get_current_user)  # no token, no user: refused before anything runs
    assert client.post("/draft/paginate", json={"plans": []}).status_code == 401


# ---- GET /draft/pages and the structure route

def test_pages_for_a_project_serve_every_leaf_and_the_deck(harness):
    client, state = harness
    r = client.get("/draft/pages/n1")
    assert r.status_code == 200
    out = r.json()
    assert set(out["sections"]) == {"n-pascal", "n-pumps", "n-reservoir"} and out["problems"] == []
    assert out["sections"]["n-pascal"][0]["title"] == "Pascal's Law"
    assert out["sections"]["n-reservoir"][0]["figure"]
    deck = out["deck"]
    assert deck[0]["role"] == "title" and deck[-1]["role"] == "sources"
    mine = [p for p in deck if p["section_id"] == "n-pascal"]
    assert [(p["title"], p["body"]) for p in mine] == [(p["title"], p["body"]) for p in out["sections"]["n-pascal"]]
    assert "capacities" in out
    assert not any(q.split()[0] in ("SET", "CREATE", "MERGE") for q, _ in state["calls"])


def test_pages_with_a_course_that_does_not_build_say_why(harness):
    client, state = harness
    state["course"]["nodes"][1]["source_refs"] = ["not-a-slide"]
    out = client.get("/draft/pages/n1").json()
    assert out["deck"] is None and any("not-a-slide" in p for p in out["problems"])
    assert "n-pascal" in out["sections"]


def test_the_structure_route_returns_slide_plans_and_writes_nothing(harness):
    client, state = harness
    row = {"id": "t1", "title": "Pumps", "status": "draft", "content": "- gear", "rationale": None, "order": 0,
           "is_unassigned": False, "is_placeholder": False, "section_type": "technical", "target_layout": "hero",
           "slide_plans": None, "slide_target": 4, "level": 1, "also_relevant_ids": [], "source_order": None,
           "suggested_order": None, "slides_synthesized": None, "slides_left_out": 0, "unplaced_json": None,
           "resolved_json": None, "parent_id": "n1", "source_refs": ["s1"], "suggested_source_ids": []}
    state["structure"] = [row]
    r = client.get("/draft/structure/n1")
    assert r.status_code == 200
    root, node = r.json()
    assert root["slide_plans"] is None and root["slide_target"] is None
    assert node["slide_target"] == 4
    view = node["slide_plans"]
    assert (view["rev"], view["stored"]) == (0, False)
    assert view["plans"][0]["id"] == "t1/1" and view["plans"][0]["slide_type"] == "hero"
    assert view["plans"][0]["content_markdown"] == "- gear" and view["plans"][0]["source_slide_ids"] == ["s1"]
    assert not any(q.lstrip().startswith(("SET", "MERGE", "CREATE")) for q, _ in state["calls"])


# ---- who may call: owner for the writes, reader for the pages

def test_the_slide_writes_refuse_a_caller_who_does_not_own_the_node(harness, monkeypatch):
    from src.workbench import main
    client, state = harness
    inner = main.neo4j_client.execute_query

    def execute_query(query, params=None):
        if OWNER_MARK in query:
            state["calls"].append((query, params))
            return []
        return inner(query, params)

    monkeypatch.setattr(main.neo4j_client, "execute_query", execute_query, raising=False)
    for url, body in (("/draft/node/slides", {"node_id": "n1", "rev": 0, "plans": [plan(1)]}),
                      ("/draft/node/slide-target", {"node_id": "n1", "slide_target": 3})):
        r = client.put(url, json=body)
        assert r.status_code == 404 and r.json()["detail"] == "Draft not found", url
    assert writes(state, "SAVE_PLANS_QUERY") == [] and writes(state, "SET_SLIDE_TARGET_QUERY") == []
    assert [c for c in state["calls"] if c[0] == main.NODE_PLANS_QUERY] == []


def test_the_pages_route_refuses_a_caller_who_cannot_read_the_project(harness, monkeypatch):
    from src.workbench import main
    client, state = harness
    inner = main.neo4j_client.execute_query

    def execute_query(query, params=None):
        if "reviewer_ids" in query:
            state["calls"].append((query, params))
            return []
        return inner(query, params)

    monkeypatch.setattr(main.neo4j_client, "execute_query", execute_query, raising=False)
    r = client.get("/draft/pages/n1")
    assert r.status_code == 404 and r.json()["detail"] == "Draft not found"
    assert len(state["calls"]) == 1  # nothing of the course was read


# ---- the compare-and-set on content, and the default type

def test_content_changed_between_the_read_and_the_write_is_409_stale(harness, monkeypatch):
    """The store applies the query's compare; a fake that honours the compare answers no row when the content moved."""
    from src.workbench import main
    client, state = harness
    stored = {"content": "- gear\n- vane changed since the read"}
    inner = main.neo4j_client.execute_query

    def execute_query(query, params=None):
        if query == main.SAVE_PLANS_QUERY:
            state["calls"].append((query, params))
            held = "coalesce(t.content_markdown, '') = $old_content" in query
            return [] if held and params["old_content"] != stored["content"] else [{"id": "n1"}]
        return inner(query, params)

    monkeypatch.setattr(main.neo4j_client, "execute_query", execute_query, raising=False)
    r = client.put("/draft/node/slides", json={"node_id": "n1", "rev": 0, "plans": [plan(1)]})
    assert r.status_code == 409 and r.json()["detail"]["reason"] == "stale"
    assert writes(state, "SAVE_PLANS_QUERY")[0][1]["old_content"] == NODE["content_markdown"]


def test_paginate_default_type_fills_only_a_plan_with_no_type(harness):
    client, state = harness
    body = "\n".join(f"- point {i}" for i in range(8))
    plans = [{"id": "a", "title": "T", "content_markdown": body, "source_slide_ids": [], "slide_type": "hero"},
             {"id": "b", "title": "U", "content_markdown": "- x", "source_slide_ids": []}]
    r = client.post("/draft/paginate", json={"plans": plans, "default_type": "split"})
    assert r.status_code == 200
    types = {p["plan_id"]: p["slide_type"] for p in r.json()["pages"]}
    assert types == {"a": "hero", "b": "split"}
