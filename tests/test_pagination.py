"""The one pagination (src/publishing/pagination.py)."""
from pathlib import Path

import pytest

from src.publishing.course import CONT_SUFFIX, split_bullets
from src.publishing.deck_export import Mapping, validate_mapping
from src.publishing.formula import formula_link
from src.publishing.pagination import (
    CAPACITY, SLIDE_TYPES, capacities, figure_segments, page_json, page_role, plan_pages, split_text,
)

CAPS = capacities()


def count_cap(n):
    return {"lines": n, "chars_per_line": None, "words": None, "table_rows": None}


def plan(body, type_="documentary", title="T", pid="p", sources=("s1",)):
    return {"id": pid, "title": title, "slide_type": type_, "content_markdown": body, "source_slide_ids": list(sources)}


# ---- count mode is split_bullets

@pytest.mark.parametrize("body,n", [
    ("- a\n- b", 3), ("", 3), ("# One\n- a\n- b\n# Two\n- c\n- d", 2), ("- a\n- b\n- c\n# Tail", 2),
    ("- a\n  - a1\n- b\n  - b1\n- c", 3), ("- a\n  - a1\n  - a2\n  - a3\n  - a4", 2), ("- a\n- b\n- c", 1),
])
def test_count_mode_equals_split_bullets(body, n):
    assert split_text(body, count_cap(n)) == split_bullets(body, n)


def test_a_heading_never_ends_a_page():
    for cap in (count_cap(2), CAPS["split"], CAPS["grid"]):
        body = "\n".join(["# Head"] + [f"- point {i} " + "x" * 20 for i in range(8)] + ["# Last", "- end"])
        for chunk in split_text(body, cap)[:-1]:
            assert not chunk.splitlines()[-1].startswith("#")


# ---- wrap mode

def test_a_long_line_costs_several_lines():
    cap = {"lines": 3, "chars_per_line": 10, "words": None, "table_rows": None}
    assert split_text("- " + "a" * 10, cap) == ["- " + "a" * 10]  # visible 10 chars: one line
    two = ["- " + "a" * 25, "- bb"]  # 3 lines, then one more
    assert split_text("\n".join(two), cap) == [two[0], two[1]]


def test_the_words_limit_splits_a_page_that_has_lines_to_spare():
    cap = {"lines": 10, "chars_per_line": 80, "words": 6, "table_rows": None}
    body = "- one two three\n- four five six\n- seven"
    assert split_text(body, cap) == ["- one two three\n- four five six", "- seven"]


def test_a_paragraph_too_long_for_a_page_is_cut_by_sentence_then_by_word():
    cap = {"lines": 1, "chars_per_line": 20, "words": None, "table_rows": None}
    pages = split_text("First one here. Second one here. Third.", cap)
    assert pages == ["First one here.", "Second one here.", "Third."]
    words = split_text("alpha beta gamma delta epsilon zeta eta theta", cap)
    assert len(words) > 1 and " ".join(" ".join(w.split()) for w in words) == "alpha beta gamma delta epsilon zeta eta theta"
    assert all(len(w) <= 20 for w in words)


def test_a_long_bullet_keeps_its_marker_and_continues_indented():
    cap = {"lines": 1, "chars_per_line": 12, "words": None, "table_rows": None}
    pages = split_text("- aaaa bbbb. cccc dddd.", cap)
    assert pages[0] == "- aaaa bbbb." and pages[1].startswith("  cccc")


def test_a_body_that_fits_is_returned_unchanged():
    body = "- a\n\n- b  \n"
    assert split_text(body, CAPS["split"]) == [body]


# ---- tables

TABLE = "| A | B |\n|---|---|\n" + "\n".join(f"| r{i} | x |" for i in range(9))


def test_a_table_is_cut_by_rows_with_its_header_repeated():
    pages = split_text(TABLE, {"lines": 5, "chars_per_line": None, "words": None, "table_rows": None})
    assert [p.count("| r") for p in pages] == [3, 3, 3]
    assert all(p.startswith("| A | B |\n|---|---|") for p in pages)


def test_table_rows_caps_the_body_rows_of_a_page():
    pages = split_text(TABLE, {"lines": 10, "chars_per_line": 80, "words": None, "table_rows": 4})
    assert [p.count("| r") for p in pages] == [4, 4, 1]
    assert all(p.startswith("| A | B |\n|---|---|") for p in pages)


def test_table_rows_zero_paginates_rows_as_plain_lines():
    pages = split_text(TABLE, {"lines": 4, "chars_per_line": 80, "words": None, "table_rows": 0})
    assert "\n".join(pages).count("| A | B |") == 1  # no header repeated
    assert len(pages) >= 3


def test_a_table_after_text_starts_on_a_fresh_page_when_it_does_not_fit():
    pages = split_text("- intro\n- more\n" + TABLE, {"lines": 5, "chars_per_line": None, "words": None, "table_rows": None})
    assert pages[0].startswith("- intro")
    assert pages[1].startswith("| A | B |")


# ---- figures

def test_the_first_figure_is_on_the_first_page_wherever_it_sits_and_each_later_one_starts_a_page():
    md = "intro\n\n![a](one.png)\n\ntext\n\n![b](two.png) after two\n\n{{three}}\nlast"
    segs = figure_segments(md)
    assert [f for _, f in segs] == ["one.png", "two.png", "three"]
    pages = plan_pages([plan(md, "split")], CAPS)
    assert [p.figure for p in pages] == ["one.png", "two.png", "three"]
    assert pages[0].body == "intro\n\n\n\ntext" or "intro" in pages[0].body
    assert "![" not in "".join(p.body for p in pages) and "{{" not in "".join(p.body for p in pages)
    assert [p.continued for p in pages] == [False, True, True]


def test_formulas_merge_to_one_figure():
    a, b = formula_link("x^2"), formula_link("y^2")
    md = f"Two formulas ![f]({a}) and ![g]({b})"
    segs = figure_segments(md)
    assert len(segs) == 1 and segs[0][1] is not None and "x" in segs[0][1]
    assert len(plan_pages([plan(md)], CAPS)) == 1


def test_a_formula_with_another_image_is_not_merged():
    md = f"![f]({formula_link('x^2')}) ![g](two.png)"
    assert len(figure_segments(md)) == 2


# ---- pages

def test_continuations_keep_type_sources_and_plan_and_are_titled():
    body = "\n".join(f"- point {i}" for i in range(12))
    pages = plan_pages([plan(body, "documentary", title="Pumps", pid="n/1", sources=("s1", "s2"))], CAPS,
                       section_id="n")
    assert [p.page_id for p in pages] == ["n/1:1", "n/1:2", "n/1:3"]
    assert [p.title for p in pages] == ["Pumps", "Pumps" + CONT_SUFFIX, "Pumps" + CONT_SUFFIX]
    assert [p.continued for p in pages] == [False, True, True]
    assert {(p.slide_type, p.plan_id, p.section_id, tuple(p.sources)) for p in pages} == {
        ("documentary", "n/1", "n", ("s1", "s2"))}
    assert set(page_json(pages[0])) == {"page_id", "role", "title", "body", "slide_type", "plan_id", "section_id",
                                        "figure", "sources", "notes", "continued"}


def test_a_repeated_title_heading_is_dropped_and_an_empty_plan_is_one_page():
    pages = plan_pages([plan("# T\n- a", title="T"), plan("", pid="q")], CAPS)
    assert pages[0].body == "- a" and pages[1].body == "" and len(pages) == 2


def test_each_plan_uses_its_own_types_capacity():
    body = "- " + "word " * 30  # 150 chars: fits documentary's count mode, over hero's 25 words
    assert len(plan_pages([plan(body, "documentary")], CAPS)) == 1
    assert len(plan_pages([plan(body, "hero")], CAPS)) > 1


def test_an_untitled_plan_has_no_title_on_its_first_page_or_its_continuations():
    body = "\n".join(f"- point {i}" for i in range(12))
    pages = plan_pages([plan(body, title="")], CAPS)
    assert len(pages) >= 2
    assert [p.title for p in pages] == [""] * len(pages)


def test_a_titled_plans_continuation_is_still_titled_with_the_suffix():
    body = "\n".join(f"- point {i}" for i in range(12))
    pages = plan_pages([plan(body, title="Pumps")], CAPS)
    assert len(pages) >= 2 and pages[0].title == "Pumps"
    assert [p.title for p in pages[1:]] == ["Pumps" + CONT_SUFFIX] * (len(pages) - 1)


def spec(**fields):
    return {"layout": "x", "placeholders": {"title": 0, "body": 1, **fields}}


def test_page_role_falls_back_without_the_type_role():
    for roles in (None, {}, {"concept": spec()}):
        assert page_role("split", False, roles) == "concept"
        assert page_role("split", True, roles) == "concept-with-figure"


def test_page_role_uses_the_type_role_and_needs_its_image_for_a_figure():
    roles = {"split": spec(), "hero": spec(image=3)}
    assert page_role("split", False, roles) == "split"
    assert page_role("split", True, roles) == "concept-with-figure"  # roles.split maps no image
    assert page_role("hero", True, roles) == "hero" and page_role("hero", False, roles) == "hero"
    assert page_role("grid", False, roles) == "concept"


# ---- capacities

def test_every_type_has_a_capacity_and_a_purpose():
    assert tuple(CAPACITY) == SLIDE_TYPES
    caps = capacities()
    assert caps["documentary"] == {"lines": 5, "chars_per_line": None, "words": None, "figures": 1, "table_rows": None}


def test_the_whole_default_capacity_table_is_pinned():
    # Every type's defaults, so a changed capacity fails here and not only in an old export golden.
    assert capacities() == {
        "documentary":     {"lines": 5,  "chars_per_line": None, "words": None, "figures": 1, "table_rows": None},
        "split":           {"lines": 6,  "chars_per_line": 40,   "words": 80,   "figures": 1, "table_rows": 6},
        "grid":            {"lines": 4,  "chars_per_line": 30,   "words": 40,   "figures": 1, "table_rows": 4},
        "hero":            {"lines": 2,  "chars_per_line": 40,   "words": 25,   "figures": 1, "table_rows": 0},
        "content_caption": {"lines": 3,  "chars_per_line": 60,   "words": 40,   "figures": 1, "table_rows": 3},
        "table":           {"lines": 10, "chars_per_line": 80,   "words": 150,  "figures": 1, "table_rows": 8},
        "blank":           {"lines": 8,  "chars_per_line": 70,   "words": 120,  "figures": 1, "table_rows": 8},
    }


def mapping(**kw):
    return Mapping(path=Path("."), version=1, template="t.pptx", roles={}, **kw)


def test_capacities_follow_max_bullets_and_the_mapping_overrides():
    assert capacities(mapping(max_bullets_per_slide=3))["documentary"]["lines"] == 3
    caps = capacities(mapping(max_bullets_per_slide=3, capacities={
        "documentary": {"lines": 7}, "split": {"words": None, "lines": 9}, "hero": {"table_rows": 2}}))
    assert caps["documentary"]["lines"] == 7 and caps["split"]["words"] is None and caps["split"]["lines"] == 9
    assert caps["hero"]["table_rows"] == 2 and caps["grid"] == CAPACITY["grid"]
    bad = capacities(mapping(max_bullets_per_slide="x", capacities={"split": {"lines": 0, "nope": 1}, "zzz": {}}))
    assert bad == capacities()
    assert CAPACITY["documentary"]["lines"] == 5  # the defaults are never mutated


def test_validate_mapping_reports_bad_capacities():
    def problems(caps):
        return [p for p in validate_mapping(mapping(capacities=caps), []) if "capacities" in p]

    assert problems({"split": {"lines": 6, "words": None, "table_rows": 0}}) == []
    assert any("unknown slide type 'zzz'" in p for p in problems({"zzz": {"lines": 1}}))
    assert any("unknown key 'rows'" in p for p in problems({"split": {"rows": 1}}))
    assert any("lines must be a whole number" in p for p in problems({"split": {"lines": 0}}))
    assert any("lines must be a whole number" in p for p in problems({"split": {"lines": True}}))
    assert any("table_rows" in p for p in problems({"split": {"table_rows": -1}}))
    assert any("words" in p for p in problems({"split": {"words": 1.5}}))
    assert any("lines" in p for p in problems({"documentary": {"lines": None}}))
    assert any("mapping" in p for p in problems(["x"]))


# ---- rules the fast path and the cut must keep

def test_a_table_over_the_row_cap_does_not_take_the_one_page_fast_path_when_its_lines_fit():
    table = "| A | B |\n|---|---|\n" + "\n".join(f"| r{i} | x |" for i in range(5))  # 7 lines: fits lines 10
    pages = split_text(table, {"lines": 10, "chars_per_line": None, "words": None, "table_rows": 3})
    assert [p.count("| r") for p in pages] == [3, 2]
    assert all(p.startswith("| A | B |\n|---|---|") for p in pages)


def test_a_heading_in_a_block_cut_by_line_never_ends_a_page_in_wrap_mode():
    cap = {"lines": 3, "chars_per_line": 80, "words": None, "table_rows": None}
    pages = split_text("- four\n  - a\n## Mid\n  - b\n  - c", cap)  # the heading would be the third line of page one
    assert pages == ["- four\n  - a", "## Mid\n  - b\n  - c"]
    assert not any(p.splitlines()[-1].startswith("#") for p in pages[:-1])


def test_an_over_long_line_is_cut_at_sentence_ends_before_word_ends():
    cap = {"lines": 1, "chars_per_line": 20, "words": None, "table_rows": None}
    assert split_text("Alpha beta. Gamma delta epsilon.", cap) == ["Alpha beta.", "Gamma delta epsilon."]  # not "Alpha beta. Gamma"
    two = split_text("- Alpha beta. Gamma delta epsilon.", cap)
    assert [" ".join(p.split()) for p in two] == ["- Alpha beta.", "Gamma delta epsilon."]


def test_a_sections_notes_go_on_its_first_plans_first_page_only():
    from src.publishing.course import iter_leaves
    from src.publishing.pagination import deck_pages
    from tests.deck_fixtures import plans_course
    course = plans_course()
    leaf = next(l for l in iter_leaves(course) if len(l.plans) >= 2)
    leaf.notes = "Speaker note for the whole section"
    mine = [p for p in deck_pages(course) if p.section_id == leaf.id]
    assert len({p.plan_id for p in mine}) >= 2
    assert [p.page_id for p in mine if "Speaker note for the whole section" in p.notes] == [mine[0].page_id]
