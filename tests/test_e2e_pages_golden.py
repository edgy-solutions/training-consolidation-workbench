"""frontend/e2e/pages-golden.json is what the api's pagination answers now for the end-to-end plan lists."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _script():
    spec = importlib.util.spec_from_file_location("e2e_pages_golden", ROOT / "scripts" / "e2e_pages_golden.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_checked_in_golden_file_is_current():
    mod = _script()
    assert mod.GOLDEN.read_text(encoding="utf-8") == mod.text(mod.build()), \
        "run: uv run --frozen python scripts/e2e_pages_golden.py"


def test_the_long_wheel_case_makes_two_pages():
    mod = _script()
    cases = json.loads(mod.GOLDEN.read_text(encoding="utf-8"))["cases"]
    pages = next(c["pages"] for c in cases.values() if c["name"] == "long-wheel")
    assert len(pages) == 2 and all(p["plan_id"] == "sec-wheels/1" for p in pages)


def test_the_world_has_a_case_for_every_leaf_and_a_project_answer():
    mod = _script()
    golden = json.loads(mod.GOLDEN.read_text(encoding="utf-8"))
    answer = golden["projects"]["proj-home"]
    leaves = [k for k in answer["sections"]]
    assert leaves, "the project answer has no sections"
    names = {c["name"] for c in golden["cases"].values()}
    for sid in leaves:
        assert f"world:{sid}" in names
        assert all(p["section_id"] == sid for p in answer["sections"][sid])


def test_the_project_deck_holds_every_section_page():
    mod = _script()
    answer = json.loads(mod.GOLDEN.read_text(encoding="utf-8"))["projects"]["proj-home"]
    assert answer["deck"] is not None
    deck_ids = sorted(p["page_id"] for p in answer["deck"])
    section_ids = sorted(p["page_id"] for pages in answer["sections"].values() for p in pages)
    assert set(section_ids) <= set(deck_ids)
