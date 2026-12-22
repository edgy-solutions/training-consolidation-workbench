from pptx import Presentation

from src.publishing.deck_export import DEFAULT_MAPPING, check_round_trip, export_deck, load_mapping
from tests.deck_fixtures import golden_course, resolver


def _ph(slide, idx):
    return next(p for p in slide.placeholders if p.placeholder_format.idx == idx)


def _export(tmp_path):
    course = golden_course()
    out = export_deck(course, DEFAULT_MAPPING, tmp_path / "out.pptx", resolver())
    return course, Presentation(str(out)), out


def test_golden_export_has_the_eight_slides(tmp_path):
    course, prs, out = _export(tmp_path)
    slides = list(prs.slides)
    assert [s.slide_layout.name for s in slides] == [
        "title", "section", "concept", "concept", "section", "concept-with-figure", "summary", "sources"]
    assert _ph(slides[0], 0).text_frame.text == "Hydraulic Systems (consolidated)"
    assert _ph(slides[0], 1).text_frame.text == "Consolidated from 1 source deck"
    assert _ph(slides[1], 0).text_frame.text == "Hydraulic Principles"
    assert _ph(slides[2], 0).text_frame.text == "Pascal's Law"
    assert _ph(slides[4], 0).text_frame.text == "System Components"
    assert _ph(slides[5], 0).text_frame.text == "Reservoir Schematic"
    assert _ph(slides[5], 1).text_frame.text == "Figure 1: reservoir, filter and pump in series"
    assert [p.text for p in _ph(slides[6], 1).text_frame.paragraphs] == [
        "Pascal's law", "Hydraulic pressure", "Hydraulic pump", "Gear pump", "Hydraulic reservoir"]
    assert _ph(slides[7], 1).text_frame.text == "1 source deck, 4 cited slides"
    assert [ph.placeholder_format.idx for ph in slides[2].placeholders] == [0, 1]  # the citation placeholder is gone
    assert "Stray" not in "".join(p.text_frame.text for s in slides for p in s.placeholders if p.has_text_frame)


def test_golden_pictures_notes_and_round_trip(tmp_path):
    course, prs, out = _export(tmp_path)
    slides = list(prs.slides)
    has_pic = [any(sp.tag.endswith("}pic") for sp in s.shapes._spTree) for s in slides]
    assert has_pic == [False] * 5 + [True] + [False] * 2
    assert slides[2].notes_slide.notes_text_frame.text.splitlines()[-2:] == [
        "Sources: hydraulics_fixture.pptx, slides 1, 2", "Concepts: Pascal's law; Hydraulic pressure"]
    assert slides[3].notes_slide.notes_text_frame.text.splitlines()[-2] == "Source: hydraulics_fixture.pptx, slide 3"
    assert slides[5].notes_slide.notes_text_frame.text.splitlines()[-2] == "Source: hydraulics_fixture.pptx, slide 4"
    assert slides[7].notes_slide.notes_text_frame.text == "hydraulics_fixture.pptx: slides 1, 2, 3, 4"
    assert slides[3].notes_slide.notes_text_frame.text.splitlines()[-1] == "Concepts: Hydraulic pump; Gear pump"
    assert slides[5].notes_slide.notes_text_frame.text.splitlines()[-1] == "Concepts: Hydraulic reservoir"
    assert check_round_trip(course, load_mapping(DEFAULT_MAPPING), out) == []


def test_no_part_file_left_behind(tmp_path):
    _export(tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["out.pptx"]


# ---- repeated concepts, the digest and the deck's recorded properties

import pytest  # noqa: E402

from src.publishing.course import course_concepts, iter_leaves  # noqa: E402
from src.publishing.deck_export import deck_digest  # noqa: E402


def _out(tmp_path, name, course, **kw):
    return export_deck(course, DEFAULT_MAPPING, tmp_path / name, resolver(), **kw)


def _repeating():
    course = golden_course()
    a, b = list(iter_leaves(course))[:2]
    b.concepts = list(b.concepts) + [a.concepts[0]]
    return course


def test_a_repeated_concept_exports_and_round_trips(tmp_path):
    course = _repeating()
    out = _out(tmp_path, "r.pptx", course)
    assert check_round_trip(course, load_mapping(DEFAULT_MAPPING), out) == []
    summary = list(Presentation(str(out)).slides)[-2]
    body = [p.text for ph in summary.placeholders if ph.has_text_frame for p in ph.text_frame.paragraphs if p.text.strip()]
    assert [t for t in body if t in course_concepts(course)] == course_concepts(course)


def test_a_slide_missing_a_concept_still_fails(tmp_path):
    course = _repeating()
    out = _out(tmp_path, "m.pptx", course)
    list(iter_leaves(course))[1].concepts[0] = "Never written"
    assert any("'Never written'" in p for p in check_round_trip(course, load_mapping(DEFAULT_MAPPING), out))


def test_digest_is_stable_changes_with_a_body_and_sits_on_the_deck(tmp_path):
    c1, c2 = golden_course(), golden_course()
    o1, o2 = _out(tmp_path, "1.pptx", c1), _out(tmp_path, "2.pptx", c2)
    assert c1.slides_sha256 == c2.slides_sha256 and len(c1.slides_sha256) == 64
    assert Presentation(str(o1)).core_properties.comments == f"deck_export/1 slides_sha256={c1.slides_sha256}"
    c3 = golden_course()
    list(iter_leaves(c3))[0].body += " changed"
    _out(tmp_path, "3.pptx", c3)
    assert c3.slides_sha256 != c1.slides_sha256


def test_digest_covers_the_picture_bytes():
    course = golden_course()
    fig = next(l for l in iter_leaves(course) if l.figure)
    assert deck_digest(course, {fig.id: b"a"}) != deck_digest(course, {fig.id: b"b"})


def test_render_anyway_is_marked_only_when_set(tmp_path):
    c = golden_course()
    plain = Presentation(str(_out(tmp_path, "p.pptx", c))).core_properties.comments
    marked = Presentation(str(_out(tmp_path, "q.pptx", golden_course(), render_anyway=True))).core_properties.comments
    assert "render_anyway" not in plain
    assert marked == plain + " render_anyway=yes" and len(marked) < 255


# ---- reporting, role validation and the digest follow the template

import yaml  # noqa: E402

from src.publishing.deck_export import DeckExportError, validate  # noqa: E402
from src.publishing.pagination import deck_pages  # noqa: E402
from tests.deck_fixtures import copy_standin, plans_course  # noqa: E402


def _template(tmp_path, edit):
    path = copy_standin(tmp_path / "tpl")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    edit(raw)
    path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return path


def test_one_failed_image_used_in_two_sections_is_reported_once_per_section(tmp_path):
    course = golden_course()
    leaves = list(iter_leaves(course))
    fig = next(l.figure for l in leaves if l.figure)
    for l in leaves[:2]:
        l.figure = fig
    titles = {l.title for l in leaves if l.figure}
    assert len(titles) >= 2

    def missing(ref):
        return None

    with pytest.raises(DeckExportError) as e:
        export_deck(course, DEFAULT_MAPPING, tmp_path / "x.pptx", missing)
    reported = [p for p in e.value.problems if fig.ref in p]
    assert len(reported) == len(titles)
    assert all(any(f"'{t}'" in p for p in reported) for t in titles)


def test_the_roles_a_deck_needs_are_those_of_the_templates_pages(tmp_path):
    """With a split role that maps an image, the plans course never needs 'concept-with-figure'."""
    course = plans_course()
    split = {"layout": "concept-with-figure", "placeholders": {"title": 0, "body": 1, "image": 3, "notes": "notes-page"}}
    hero = {"layout": "section", "placeholders": {"title": 0, "body": 1, "notes": "notes-page"}}

    def typed(raw):
        raw["roles"]["split"], raw["roles"]["hero"] = split, hero

    mapping = load_mapping(_template(tmp_path / "a", typed))
    needed = {p.role for p in deck_pages(course, mapping)}
    assert "concept-with-figure" not in needed and {"split", "hero"} <= needed

    def typed_without_figure_role(raw):
        typed(raw)
        del raw["roles"]["concept-with-figure"]

    trimmed = load_mapping(_template(tmp_path / "b", typed_without_figure_role))
    assert validate(trimmed, course) == []
    export_deck(course, trimmed.path, tmp_path / "ok.pptx", resolver())


def test_a_role_the_deck_needs_and_the_template_leaves_out_is_refused(tmp_path):
    course = plans_course()

    def drop(raw):
        del raw["roles"]["concept"]

    mapping = load_mapping(_template(tmp_path, drop))
    assert "role 'concept' is not mapped" in validate(mapping, course)
    with pytest.raises(DeckExportError):
        export_deck(course, mapping.path, tmp_path / "x.pptx", resolver())


def test_the_digest_follows_the_templates_capacities(tmp_path):
    course = plans_course()
    plain = load_mapping(_template(tmp_path / "a", lambda raw: None))
    sized = load_mapping(_template(tmp_path / "b", lambda raw: raw.update(
        capacities={"documentary": {"lines": 4}, "split": {"lines": 3, "words": 20}})))
    assert len(deck_pages(course, sized)) != len(deck_pages(course, plain))
    assert deck_digest(course, {}, mapping=sized) != deck_digest(course, {}, mapping=plain)
    assert deck_digest(course, {}, mapping=plain) == deck_digest(course, {}, mapping=plain)
    out = export_deck(course, sized.path, tmp_path / "s.pptx", resolver())
    assert Presentation(str(out)).core_properties.comments == f"deck_export/1 slides_sha256={course.slides_sha256}"


def test_a_leaf_that_embeds_one_broken_image_twice_is_reported_once(tmp_path):
    from src.publishing.course import Plan
    course = plans_course()
    leaf = next(iter_leaves(course))
    ref = "broken-figure-ref"
    leaf.plans = [Plan(f"{leaf.id}/1", leaf.title, "documentary",
                       f"first part\n\n![a]({ref})\n\nsecond part\n\n![b]({ref})\n\nthird part", list(leaf.sources))]
    pages = [p for p in deck_pages(course, load_mapping(DEFAULT_MAPPING)) if p.figure == ref]
    assert len(pages) == 2 and len({p._leaf.title for p in pages}) == 1

    with pytest.raises(DeckExportError) as e:
        export_deck(course, DEFAULT_MAPPING, tmp_path / "x.pptx", lambda r: None)
    assert len([p for p in e.value.problems if ref in p]) == 1


def test_the_export_writes_the_digest_of_the_template_it_used(tmp_path):
    course = plans_course()
    plain_path = _template(tmp_path / "a", lambda raw: None)
    sized_path = _template(tmp_path / "b", lambda raw: raw.update(
        capacities={"documentary": {"lines": 4}, "split": {"lines": 3, "words": 20}}))
    sized = load_mapping(sized_path)

    def written(path, name):
        out = export_deck(course, path, tmp_path / name, resolver())
        return Presentation(str(out)).core_properties.comments

    plain_written, sized_written = written(plain_path, "p.pptx"), written(sized_path, "s.pptx")
    assert plain_written != sized_written
    # computed on its own, not read back from course.slides_sha256 (which the export sets from the same value)
    expected = deck_digest(course, {r: resolver()(r) for r in {p.figure for p in deck_pages(course, sized) if p.figure}},
                           mapping=sized)
    assert sized_written == f"deck_export/1 slides_sha256={expected}"
