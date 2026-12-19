"""The ruling: the preview and the exported deck paginate identically.

For every fixture course under every template variant: export the pptx, read it back, and the pages `deck_pages`
gives are the slides, in order, with the same titles. And the pages the preview route builds for a leaf (`plan_pages`
over `plans_view`) are that leaf's pages inside `deck_pages`.
"""
import pytest
import yaml
from pptx import Presentation

from src.publishing.deck_export import check_round_trip, export_deck, load_mapping
from src.publishing.pagination import capacities, deck_pages, plan_pages
from src.publishing.course import iter_leaves
from src.workbench.slide_plans import plans_view
from tests.deck_fixtures import PARITY_COURSES, copy_standin, resolver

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
        preview = plan_pages(plans_view(node)["plans"], caps, section_id=leaf.id, roles=mapping.roles,
                             section_title=node["title"])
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
