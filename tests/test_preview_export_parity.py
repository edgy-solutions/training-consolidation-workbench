"""The ruling: the preview and the exported deck paginate identically.

For every fixture course under every template variant: export the pptx, read it back, and the pages `deck_pages`
gives are the slides, in order, with the same titles. And the pages the preview route builds for a leaf (`plan_pages`
over `plans_view`) are that leaf's pages inside `deck_pages`.
"""
import pytest
import yaml
from pptx import Presentation

from src.publishing.deck_export import check_round_trip, export_deck, load_mapping
from src.publishing.pagination import capacities, capacities_json, deck_pages, plan_pages
from src.publishing.course import iter_leaves
from src.workbench.slide_plans import plans_view
from tests.deck_fixtures import PARITY_COURSES, copy_standin, course_data, resolver

SPLIT_ROLE = {"layout": "concept-with-figure", "placeholders": {"title": 0, "body": 1, "image": 3, "notes": "notes-page"}}
HERO_ROLE = {"layout": "section", "placeholders": {"title": 0, "body": 1, "notes": "notes-page"}}


def _variant(raw, name):
    if name == "bullets3":
        raw["max_bullets_per_slide"] = 3
    elif name == "type-roles":
        raw["roles"]["split"] = SPLIT_ROLE
        raw["roles"]["hero"] = HERO_ROLE
    elif name == "no-section-body":
        raw["roles"]["section"]["placeholders"] = {"title": 0}
    elif name == "capacities":
        raw["capacities"] = {"documentary": {"lines": 4}, "split": {"lines": 3, "words": 20}}


TEMPLATES = ["standin", "bullets3", "type-roles", "no-section-body", "capacities"]


def _mapping(tmp_path, name):
    path = copy_standin(tmp_path / "tpl")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    _variant(raw, name)
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path


def _title(slide):
    return next(p for p in slide.placeholders if p.placeholder_format.idx == 0).text_frame.text


@pytest.mark.parametrize("template", TEMPLATES)
@pytest.mark.parametrize("name,build,data", PARITY_COURSES, ids=[c[0] for c in PARITY_COURSES])
def test_the_deck_pages_are_the_slides_in_order(tmp_path, name, build, data, template):
    course = build()
    mapping_path = _mapping(tmp_path, template)
    out = export_deck(course, mapping_path, tmp_path / "out.pptx", resolver())
    mapping = load_mapping(mapping_path)
    pages = deck_pages(course, mapping)
    slides = list(Presentation(str(out)).slides)
    assert len(pages) == len(slides)
    assert [_title(s) for s in slides] == [p.title for p in pages]
    assert [s.slide_layout.name for s in slides] == [mapping.roles[p.role]["layout"] for p in pages]
    assert check_round_trip(course, mapping, out) == []


@pytest.mark.parametrize("template", TEMPLATES)
@pytest.mark.parametrize("name,build,data", PARITY_COURSES, ids=[c[0] for c in PARITY_COURSES])
def test_the_preview_pages_of_a_leaf_are_its_pages_in_the_deck(tmp_path, name, build, data, template):
    course = build()
    mapping = load_mapping(_mapping(tmp_path, template))
    caps = capacities(mapping)
    pages = deck_pages(course, mapping)
    nodes = {n["id"]: n for n in data()["nodes"]}
    for leaf in iter_leaves(course):
        node = nodes[leaf.id]
        if name == "long" and leaf.figure is None:  # the builder edits the leaf after building; read the node the same way
            node = {**node, "content_markdown": leaf.body}
        preview = plan_pages(plans_view(node)["plans"], caps, section_id=leaf.id, roles=mapping.roles)
        deck = [p for p in pages if p.section_id == leaf.id]
        assert deck, leaf.id
        key = lambda p: (p.page_id, p.title, p.body, p.figure, p.role, p.slide_type, p.sources, p.continued)
        assert [key(p) for p in preview] == [key(p) for p in deck]


def test_the_plans_fixture_covers_what_it_claims(tmp_path):
    course = [c for c in PARITY_COURSES if c[0] == "plans"][0][1]()
    mapping = load_mapping(_mapping(tmp_path, "type-roles"))
    pages = [p for p in deck_pages(course, mapping) if p.plan_id]
    assert {p.slide_type for p in pages} == {"documentary", "split", "grid", "hero", "content_caption", "table", "blank"}
    assert any(p.continued for p in pages if p.slide_type == "documentary")
    assert any(p.continued and p.body.startswith("| ") for p in pages if p.slide_type == "table")
    assert sum(1 for p in pages if p.figure) >= 2
    assert {p.role for p in pages} >= {"split", "hero", "concept"}
    assert any(p.sources and len(p.sources) == 1 and p.plan_id.startswith("pascal") for p in pages)


# ---- the preview that ships: render.preview_pages, the code behind GET /draft/pages

import json  # noqa: E402

from src.publishing import render  # noqa: E402
from src.workbench.slide_plans import stored_json  # noqa: E402
from tests.deck_fixtures import plans_course_data, reader  # noqa: E402


class _Graph:
    """The two reads preview_pages makes, answered from a fixture course."""

    def __init__(self, data):
        self.data = data

    def execute_query(self, query, params=None):
        if query == render.PROJECT_QUERY:
            return [{"title": self.data["project"]["title"], "deck_ids": self.data["project"]["deck_ids"]}]
        if query == render.COURSE_NODES_QUERY:
            return [dict(n) for n in self.data["nodes"]]
        raise AssertionError(f"unexpected query {query!r}")


def _untitled_first_plan(data):
    """The plans course with the first plan of 'Hydraulic Pumps' saved without a title (the section title stands in)."""
    node = next(n for n in data["nodes"] if n["id"] == "n-pumps")
    stored = json.loads(node["slide_plans"])
    stored["plans"][0]["title"] = ""
    node["slide_plans"] = stored_json(stored["rev"], node["content_markdown"], stored["plans"])
    return data


def _preview(data, mapping):
    return render.preview_pages("proj-hydraulics", neo4j_client=_Graph(data), reader=reader(), mapping=mapping)


def _course_of(data):
    from src.publishing.course import ReaderLookup, build_course
    return build_course(data["project"], data["nodes"], ReaderLookup(reader()))


def _key(p):
    return (p["page_id"], p["role"], p["title"], p["body"], p["slide_type"], p["plan_id"], p["section_id"],
            p["figure"], p["sources"], p["continued"])


@pytest.mark.parametrize("template", TEMPLATES)
@pytest.mark.parametrize("name,data", [("golden", course_data),
                                       ("plans", plans_course_data)], ids=["golden", "plans"])
def test_the_preview_route_code_builds_the_pages_the_export_writes(tmp_path, name, data, template):
    data = data()
    mapping = load_mapping(_mapping(tmp_path, template))
    out = export_deck(_course_of(data), mapping.path, tmp_path / "out.pptx", resolver())
    preview = _preview(data, mapping)
    assert preview["problems"] == []
    slides = list(Presentation(str(out)).slides)
    assert [_title(s) for s in slides] == [p["title"] for p in preview["deck"]]
    assert [s.slide_layout.name for s in slides] == [mapping.roles[p["role"]]["layout"] for p in preview["deck"]]
    assert preview["capacities"] == capacities_json(capacities(mapping))
    deck = preview["deck"]
    for section_id, pages in preview["sections"].items():
        assert pages and [_key(p) for p in pages] == [_key(p) for p in deck if p["section_id"] == section_id]


def test_a_template_with_capacities_changes_the_page_count_in_the_preview_and_the_export(tmp_path):
    data = plans_course_data()
    plain = load_mapping(_mapping(tmp_path / "a", "standin"))
    sized = load_mapping(_mapping(tmp_path / "b", "capacities"))
    assert sized.capacities and not plain.capacities  # load_mapping reads the template's capacities
    by_default, by_template = _preview(data, plain), _preview(data, sized)
    assert len(by_template["deck"]) > len(by_default["deck"])
    assert sum(map(len, by_template["sections"].values())) > sum(map(len, by_default["sections"].values()))
    assert by_template["capacities"]["documentary"]["lines"] == 4 and by_template["capacities"]["split"]["words"] == 20
    course = _course_of(data)
    out = export_deck(course, sized.path, tmp_path / "sized.pptx", resolver())
    assert len(list(Presentation(str(out)).slides)) == len(by_template["deck"])
    assert len(deck_pages(course, sized)) == len(by_template["deck"]) != len(deck_pages(course, plain))
    assert [_key(p) for p in by_template["deck"]] != [_key(p) for p in by_default["deck"]]


def test_an_untitled_plan_has_no_title_on_any_page_in_the_preview_the_deck_or_the_pptx(tmp_path):
    data = _untitled_first_plan(plans_course_data())
    mapping = load_mapping(_mapping(tmp_path, "capacities"))
    preview = _preview(data, mapping)
    plan_id = json.loads(next(n for n in data["nodes"] if n["id"] == "n-pumps")["slide_plans"])["plans"][0]["id"]
    in_section = [p for p in preview["sections"]["n-pumps"] if p["plan_id"] == plan_id]
    in_deck = [(i, p) for i, p in enumerate(preview["deck"]) if p["plan_id"] == plan_id]
    assert len(in_section) >= 2 and len(in_deck) >= 2
    assert [p["title"] for p in in_section] == [""] * len(in_section)
    assert [p["title"] for _, p in in_deck] == [""] * len(in_deck)
    out = export_deck(_course_of(data), mapping.path, tmp_path / "untitled.pptx", resolver())
    slides = list(Presentation(str(out)).slides)
    assert [_title(slides[i]) for i, _ in in_deck] == [""] * len(in_deck)


def test_an_untitled_plan_has_the_same_title_in_the_preview_and_the_deck():
    data = _untitled_first_plan(plans_course_data())
    preview = _preview(data, None)
    deck = [p for p in preview["deck"] if p["section_id"] == "n-pumps"]
    assert [p["title"] for p in preview["sections"]["n-pumps"]] == [p["title"] for p in deck]
