"""Writes frontend/e2e/pages-golden.json: the pages and capacities the api's real pagination answers for the plan
lists in frontend/e2e/pages-cases.json, and for the initial plans of every leaf section of the e2e world
(frontend/e2e/world.json). It also holds `projects`: the exact GET /draft/pages answer for the untouched world,
made the way src/publishing/render.py preview_pages makes it (plans_view, plan_pages per leaf, deck_pages), with
no template mapping. The end-to-end fake api (e2e/fake-api.ts) answers POST /draft/paginate and GET /draft/pages
from it, so a test sees the page do what it does with a real answer. tests/test_e2e_pages_golden.py checks it is current.

    uv run --frozen python scripts/e2e_pages_golden.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.publishing import pagination  # noqa: E402
from src.publishing.course import build_course, iter_leaf_nodes  # noqa: E402
from src.workbench.slide_plans import plans_view  # noqa: E402
from tests.deck_fixtures import WorldLookup, world_data  # noqa: E402

E2E = Path(__file__).resolve().parent.parent / "frontend" / "e2e"
CASES = E2E / "pages-cases.json"
GOLDEN = E2E / "pages-golden.json"


def canonical(plans) -> str:
    """The key of a plan list: JSON with sorted keys and no spaces (the fake builds the same string)."""
    return json.dumps(plans, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def world_answer(caps) -> dict:
    """What GET /draft/pages answers for the world as it starts, built the way preview_pages builds it."""
    d = world_data()
    project, nodes = d["project"], d["nodes"]
    sections = {}
    for node, _ in iter_leaf_nodes(project, nodes):
        sections[node["id"]] = [pagination.page_json(p) for p in pagination.plan_pages(
            plans_view(node)["plans"], caps, section_id=node["id"], section_title=node.get("title"))]
    course = build_course(project, nodes, WorldLookup())
    deck = [pagination.page_json(p) for p in pagination.deck_pages(course, None)]
    return {"sections": sections, "deck": deck, "problems": [], "capacities": pagination.capacities_json(caps)}


def build() -> dict:
    caps = pagination.capacities(None)  # the defaults: no template mapping
    cases = {}

    def add(name, plans):
        pages = pagination.plan_pages([dict(p) for p in plans], caps)
        cases[canonical(plans)] = {"name": name, "pages": [pagination.page_json(p) for p in pages]}

    for name, case in json.loads(CASES.read_text(encoding="utf-8")).items():
        add(name, case["plans"])
    d = world_data()
    for node, _ in iter_leaf_nodes(d["project"], d["nodes"]):  # a POST for an untouched section hits the golden
        add(f"world:{node['id']}", plans_view(node)["plans"])
    return {"capacities": pagination.capacities_json(caps), "cases": cases,
            "projects": {d["project"]["id"]: world_answer(caps)}}


def text(data: dict) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    GOLDEN.write_text(text(build()), encoding="utf-8")
    print(f"wrote {GOLDEN}")
