"""Preview and export parity for every slide type, over the synthetic per-type course (tests/slide_type_fixtures.py).

For each type and template: the per-section preview pages, the preview's deck pages, `deck_pages` and the exported
pptx agree page for page: count, order, title, body, layout, figure, table shape, continued flag and notes. And the
golden deck files (scripts/golden_decks.py) are current.
"""
import hashlib
import importlib.util
import re

import pytest
from pptx import Presentation

from src.publishing.course import CONT_SUFFIX, deck_slides
from src.publishing.deck_export import export_deck, load_mapping
from src.publishing.pagination import SLIDE_TYPES, deck_pages, page_json
from tests.deck_fixtures import resolver
from tests.slide_type_fixtures import PLANS, course, course_data, leaf_id
from tests.test_preview_export_parity import _course_of, _key, _mapping, _preview, _title

# (template, type, page has a figure) -> the layout the page uses; only these two templates differ for the types
_PLAIN = {False: "concept", True: "concept-with-figure"}
EXPECTED_LAYOUT = {("type-roles", "split", True): "concept-with-figure", ("type-roles", "split", False): "concept-with-figure",
                   ("type-roles", "hero", False): "section", ("type-roles", "hero", True): "concept-with-figure"}


def _layout(template, slide_type, has_figure):
    return EXPECTED_LAYOUT.get((template, slide_type, has_figure), _PLAIN[has_figure])


def _expected_lines(body):
    """The paragraphs a body becomes on a slide: no heading marks, bullet markers or bold marks, no empty lines."""
    out = []
    for ln in body.splitlines():
        s = re.sub(r"^(#+\s+|[-*+]\s+)", "", ln.strip())
        if s:
            out.append(re.sub(r"\*\*(.+?)\*\*", r"\1", s))
    return out


def _table_shape(lines):
    """(body rows, columns) of the markdown table among `lines`, or None."""
    rows = [ln for ln in lines if ln.strip().startswith("|") and not re.match(r"^\|?\s*:?-{2,}", ln.strip())]
    if not rows:
        return None
    return len(rows) - 1, len([c for c in rows[0].strip().strip("|").split("|")])


def _ph(slide, idx):
    return next(p for p in slide.placeholders if p.placeholder_format.idx == idx)


def _picture(slide):
    return next((sh for sh in slide.shapes if sh._element.tag.endswith("}pic")), None)


@pytest.fixture(scope="module", params=["standin", "type-roles", "capacities"])
def built(request, tmp_path_factory):
    tmp = tmp_path_factory.mktemp(request.param)
    data = course_data()
    mapping = load_mapping(_mapping(tmp, request.param))
    c = _course_of(data)
    out = export_deck(c, mapping.path, tmp / "out.pptx", resolver())
    return {"template": request.param, "data": data, "mapping": mapping, "course": c,
            "pages": deck_pages(c, mapping), "preview": _preview(data, mapping),
            "slides": list(Presentation(str(out)).slides)}


def test_the_fixture_covers_what_it_claims():
    c = course()
    pages = [p for p in deck_pages(c) if p.plan_id]
    by_type = {t: [p for p in pages if p.slide_type == t] for t in SLIDE_TYPES}
    for t in SLIDE_TYPES:
        assert len(by_type[t]) >= 2, t
        assert any(p.continued for p in by_type[t]), t
        assert any(p.figure for p in by_type[t]), t
    for t in ("split", "grid", "content_caption", "table", "blank", "documentary"):
        assert any(p.body.startswith("|") or "\n|" in p.body for p in by_type[t]) == (t in ("content_caption", "table")), t
    assert any(p.continued and p.body.startswith("|") for p in by_type["table"])  # the header repeats on the continuation
    hero = by_type["hero"]
    assert any(p.figure and not p.body.strip() for p in hero), "a hero image plan"
    assert any(not p.figure and p.body.strip() for p in hero), "a hero statement plan"
    assert any(not p.title and p.plan_id.endswith("-b") for p in by_type["documentary"])  # the untitled plan
    assert not any(p.title for p in pages if p.plan_id == "documentary-b")


@pytest.mark.parametrize("slide_type", SLIDE_TYPES)
def test_the_preview_the_deck_pages_and_the_pptx_agree_page_for_page(built, slide_type):
    template, mapping, preview, slides = built["template"], built["mapping"], built["preview"], built["slides"]
    pages = built["pages"]
    assert preview["problems"] == []
    idx = [i for i, p in enumerate(pages) if p.plan_id and p.slide_type == slide_type]
    mine = [pages[i] for i in idx]
    assert mine and idx == list(range(idx[0], idx[0] + len(idx))), "the type's pages are contiguous in the deck"
    # the preview: the section's pages, and the deck it builds, are the deck pages
    section = preview["sections"][leaf_id(slide_type)]
    assert [_key(p) for p in section] == [_key(page_json(p)) for p in mine]
    assert [preview["deck"][i] for i in idx] == [page_json(p) for p in mine]
    assert len(preview["deck"]) == len(pages) == len(slides)
    # order and count within the section
    assert [p.page_id for p in mine] == [p["page_id"] for p in section]
    plan_ids = [f"{slide_type}-{sfx}" for sfx, _, _ in PLANS[slide_type]]
    assert list(dict.fromkeys(p.plan_id for p in mine)) == plan_ids

    for i, page in zip(idx, mine):
        slide = slides[i]
        role = mapping.roles[page.role]
        where = f"{template}/{page.page_id}"
        # layout / role
        assert slide.slide_layout.name == role["layout"] == _layout(template, slide_type, bool(page.figure)), where
        # title and the continued flag
        base = next(t for sfx, t, _ in PLANS[slide_type] if f"{slide_type}-{sfx}" == page.plan_id)
        first = page.page_id == f"{page.plan_id}:1"
        assert page.continued == (not first), where
        want_title = "" if not base else base + ("" if first else CONT_SUFFIX)
        assert page.title == want_title and _title(slide) == want_title, where
        # body text
        body_idx = role["placeholders"]["body"]
        assert [p.text for p in _ph(slide, body_idx).text_frame.paragraphs if p.text.strip()] == _expected_lines(page.body), where
        # the table: rows x columns on the page and on the slide
        slide_lines = [p.text for p in _ph(slide, body_idx).text_frame.paragraphs]
        assert _table_shape(slide_lines) == _table_shape(page.body.splitlines()), where
        # the figure: present exactly when the page has one, and the picture is that figure's image
        pic = _picture(slide)
        assert (pic is not None) == bool(page.figure), where
        if page.figure:
            assert hashlib.sha256(pic.image.blob).hexdigest() == hashlib.sha256(resolver()(page.figure)).hexdigest(), where
        # the notes
        notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
        assert notes == page.notes, where


@pytest.mark.parametrize("slide_type", SLIDE_TYPES)
def test_a_continuation_continues_its_plan_and_carries_no_leaf_notes(built, slide_type):
    mine = [p for p in built["pages"] if p.plan_id and p.slide_type == slide_type]
    assert mine[0].continued is False
    assert f"Presenter note for the {slide_type} section." in mine[0].notes
    assert all(f"Presenter note for the {slide_type} section." not in p.notes for p in mine[1:])
    for p in mine:
        assert p.continued == (not p.page_id.endswith(":1")), p.page_id
    assert any(p.continued for p in mine)


def test_untitled_plan_slides_from_deck_slides_have_no_title_on_any_page():
    """rev-a's W4 ask (#44): course.deck_slides has no test for an untitled plan."""
    slides = [s for _, s in deck_slides(course()) if getattr(s, "id", None) == "n-documentary"]
    untitled = [s for s in slides if s.body.startswith("- Untitled step")]
    assert len(untitled) >= 2, "the untitled plan paginates, so there is a continuation"
    assert [s.title for s in untitled] == [""] * len(untitled)
    assert any(s.title for s in slides), "the section's titled plan keeps its title"


def _script():
    spec = importlib.util.spec_from_file_location("golden_decks", __import__("pathlib").Path(__file__).resolve().parent.parent / "scripts" / "golden_decks.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def golden():
    mod = _script()
    return mod, mod.current()


@pytest.mark.parametrize("template", ["standin", "type-roles"])
@pytest.mark.parametrize("slide_type", SLIDE_TYPES)
def test_the_golden_deck_is_current(golden, template, slide_type):
    mod, want = golden
    p = mod.path_of(template, slide_type)
    assert p.is_file(), "run: uv run --frozen python scripts/golden_decks.py --write"
    assert p.read_text(encoding="utf-8") == want[(template, slide_type)], \
        f"{p}: run: uv run --frozen python scripts/golden_decks.py (a diff), --write if the change is intended"


def test_the_script_exits_zero_when_current_and_nonzero_with_a_diff_when_not(golden, capsys, monkeypatch):
    mod, want = golden
    assert mod.diffs(want) == []
    first = next(iter(want))
    changed = {**want, first: want[first].replace('"layout"', '"layout_"', 1)}
    assert len(mod.diffs(changed)) == 1
