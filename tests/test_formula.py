"""Insert formula: LaTeX drawn as a PNG by matplotlib's math renderer, for the editor and the deck export."""
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from src.publishing.course import split_body_and_figure
from src.publishing.formula import (MAX_TEX, FormulaError, formula_link, merge_formula_refs, render_formula,
                                    render_stack, tex_from_ref, texs_from_ref,
                                    with_formulas)
from src.workbench import main

# The formulas on the demo's vibration slides, plus the usual neighbours.
DEMO = [
    r"F(t) = M\ddot{x} + C\dot{x} + Kx(t)",
    r"F(t) = M\frac{d^2x}{dt^2} + C\frac{dx}{dt} + Kx(t)",
    r"F_n = \sqrt{K/M}",
    r"F_n = \frac{1}{2\pi}\sqrt{\frac{K}{M}}",
    r"\omega_n = \sqrt{\frac{K}{M}}",
    r"\zeta = \frac{C}{2\sqrt{KM}}",
    r"X(t) = A\sin(\omega t + \phi)",
    r"G_{pk} = \sqrt{2}\,G_{rms}",
    r"G_{rms} = \sqrt{\int_{f_1}^{f_2} \mathrm{PSD}(f)\,df}",
    r"\sqrt[3]{x}",
]


@pytest.mark.parametrize("tex", DEMO)
def test_demo_formulas_draw_as_transparent_png_with_dark_text(tex):
    im = Image.open(io.BytesIO(render_formula(tex)))
    assert im.format == "PNG" and im.mode == "RGBA"
    assert im.height >= 80  # high resolution: a one-line formula is drawn at 200 dpi
    alpha = im.getchannel("A")
    assert alpha.getextrema() == (0, 255)  # a transparent background and solid ink
    ink = [px for px in im.getdata() if px[3] == 255]
    assert max(max(px[:3]) for px in ink) < 64  # dark text


@pytest.mark.parametrize("wrapped", [r"$F_n = \sqrt{K/M}$", r"$$F_n = \sqrt{K/M}$$", r"\(F_n = \sqrt{K/M}\)"])
def test_pasted_math_delimiters_are_dropped(wrapped):
    assert render_formula(wrapped) == render_formula(r"F_n = \sqrt{K/M}")


@pytest.mark.parametrize("tex,says", [
    (r"\begin{smallmatrix} a & b \end{smallmatrix}", "environments"),
    (r"\cancel{x}", r"\cancel"),
    (r"\frac{1}{2", "Expected"),
    (r"\foo{x}", r"Unknown symbol: \foo"),
    ("", "Type a formula"),
    ("a \\\\ b", "One line only"),
    ("x" * (MAX_TEX + 1), "limit"),
])
def test_what_it_cannot_draw_gets_a_clear_message(tex, says):
    with pytest.raises(FormulaError) as e:
        render_formula(tex)
    assert says in str(e.value)
    assert "Exception" not in str(e.value) and "line:" not in str(e.value)


def test_the_link_carries_the_latex_and_keeps_a_markdown_link_intact():
    tex = r"F(t) = M\ddot{x} + K\sqrt[3]{x}"
    link = formula_link(tex)
    assert "(" not in link and ")" not in link and " " not in link
    assert tex_from_ref(link) == tex
    # as the editor displays it (absolute, behind an /api prefix) and as the frontend encodes it
    assert tex_from_ref("https://host.example/api" + link) == tex
    assert tex_from_ref("/source/formula.png?tex=F%28t%29%20%3D%20M%5Cddot%7Bx%7D") == r"F(t) = M\ddot{x}"
    assert tex_from_ref("/source/fixture-asset/abcdef012345--a.png") is None
    assert tex_from_ref("{{abcdef012345--a.png}}") is None


def test_the_export_finds_a_formula_whose_alt_holds_escaped_latex():
    # the stored form the editor writes: alt = the LaTeX with \ [ ] escaped
    stored = r"Natural frequency: ![F\_n = \\sqrt\[3\]{K/M}](" + formula_link(r"F_n = \sqrt[3]{K/M}") + ") end"
    body, refs = split_body_and_figure(stored)
    assert refs == [formula_link(r"F_n = \sqrt[3]{K/M}")]
    assert body == "Natural frequency:  end"


def test_the_export_resolver_draws_formulas_and_passes_everything_else_on():
    seen = []
    resolve = with_formulas(lambda ref: seen.append(ref) or b"asset")
    assert resolve(formula_link(r"F_n = \sqrt{K/M}")).startswith(b"\x89PNG")
    assert resolve("abcdef012345--fig.png") == b"asset"
    assert resolve(formula_link(r"\cancel{x}")) is None  # reported like any image it couldn't resolve
    assert seen == ["abcdef012345--fig.png"]


def test_the_route_answers_a_png_or_a_message_without_a_token():
    client = TestClient(main.app)
    ok = client.get(formula_link(r"F_n = \sqrt{K/M}"))
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert ok.content.startswith(b"\x89PNG")
    bad = client.get(formula_link(r"\begin{smallmatrix} a \end{smallmatrix}"))
    assert bad.status_code == 422
    assert bad.json()["detail"].startswith("Can't draw this formula")
    assert client.get("/source/formula.png", params={"tex": "x" * 1001}).status_code == 422


def test_a_formula_lands_on_its_slide_in_the_exported_deck(tmp_path):
    from pptx import Presentation

    from src.publishing.course import ReaderLookup, build_course
    from src.publishing.deck_export import export_deck
    from tests import deck_fixtures as fx

    d = fx.course_data()
    tex = r"F_n = \frac{1}{2\pi}\sqrt{\frac{K}{M}}"
    node = next(n for n in d["nodes"] if n["id"] == "n-pascal")
    node["content_markdown"] += "\n\n![" + tex.replace("\\", "\\\\") + "](" + formula_link(tex) + ")\n"
    course = build_course(d["project"], d["nodes"], ReaderLookup(fx.reader()))
    out = export_deck(course, fx.copy_standin(tmp_path / "t"), tmp_path / "deck.pptx", with_formulas(fx.resolver()))

    png = render_formula(tex)
    pictures = [shape for slide in Presentation(out).slides for shape in slide.shapes if hasattr(shape, "image")]
    assert any(p.image.blob == png for p in pictures)


def test_formulas_merge_into_one_stacked_link_but_not_with_another_image():
    a, b = r"F(t) = M\ddot{x} + C\dot{x} + Kx(t)", r"F_n = \sqrt{K/M}"
    merged = merge_formula_refs([formula_link(a), formula_link(b)])
    assert texs_from_ref(merged) == [a, b]
    assert tex_from_ref(merged) == a
    assert merge_formula_refs([formula_link(a), "{{abcdef012345--a.png}}"]) is None

    one, two = (Image.open(io.BytesIO(render_formula(t))) for t in (a, b))
    stacked = Image.open(io.BytesIO(render_stack([a, b])))
    assert stacked.mode == "RGBA"
    assert stacked.width == max(one.width, two.width)
    assert stacked.height > one.height + two.height
    assert with_formulas(lambda ref: None)(merged) == render_stack([a, b])
    with pytest.raises(FormulaError):
        render_stack([a, r"\cancel{x}"])


def _deck_with(tmp_path, extra_markdown):
    from src.publishing.course import ReaderLookup, build_course
    from src.publishing.deck_export import export_deck
    from tests import deck_fixtures as fx

    d = fx.course_data()
    node = next(n for n in d["nodes"] if n["id"] == "n-pascal")
    node["content_markdown"] += extra_markdown
    course = build_course(d["project"], d["nodes"], ReaderLookup(fx.reader()))
    return export_deck(course, fx.copy_standin(tmp_path / "t"), tmp_path / "deck.pptx", with_formulas(fx.resolver()))


def _image_md(tex):
    return "\n\n![" + tex.replace("\\", "\\\\") + "](" + formula_link(tex) + ")\n"


def test_two_formulas_in_a_section_export_as_one_uncropped_figure(tmp_path):
    from pptx import Presentation

    a, b = r"F(t) = M\frac{d^2x}{dt^2} + C\frac{dx}{dt} + Kx(t)", r"\omega_n = \sqrt{\frac{k}{m}}"
    out = _deck_with(tmp_path, _image_md(a) + _image_md(b))

    prs = Presentation(out)
    pictures = [shape for slide in prs.slides for shape in slide.shapes if hasattr(shape, "image")]
    [pic] = [p for p in pictures if p.image.blob == render_stack([a, b])]
    assert (pic.crop_left, pic.crop_right, pic.crop_top, pic.crop_bottom) == (0, 0, 0, 0)
    px_w, px_h = pic.image.size
    assert abs(pic.width / pic.height - px_w / px_h) < 0.01  # aspect kept, nothing cut off
    assert 0 <= pic.left and pic.left + pic.width <= prs.slide_width
    assert 0 <= pic.top and pic.top + pic.height <= prs.slide_height


def test_a_formula_beside_another_image_goes_on_its_own_slide():
    # 0.1.18 (approved design section 2): no longer refused; the image after the formula starts a continuation slide.
    from src.publishing.course import ReaderLookup, build_course, deck_slides
    from tests import deck_fixtures as fx

    d = fx.course_data()
    node = next(n for n in d["nodes"] if n["id"] == "n-pascal")
    node["content_markdown"] += _image_md(r"F_n = \sqrt{K/M}") + "\n\n{{abcdef012345--a.png}}\n"
    course = build_course(d["project"], d["nodes"], ReaderLookup(fx.reader()))
    figures = [i.figure.ref for r, i in deck_slides(course) if getattr(i, "id", None) == "n-pascal" and i.figure]
    assert figures[-1] == "abcdef012345--a.png"
    assert texs_from_ref(figures[-2])
