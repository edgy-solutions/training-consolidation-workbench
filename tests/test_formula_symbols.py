"""Symbols PowerPoint's converter writes that mathtext knows by another name: ⋠ and ⋡ as \\npreceq and \\nsucceq,
and sans-serif runs as \\textsf{...}."""
import io

import pytest
from PIL import Image

from src.publishing import formula as F
from src.publishing.formula import FormulaError, render_formula


def _width(tex):
    return Image.open(io.BytesIO(render_formula(tex))).size[0]


@pytest.mark.parametrize("tex, same", [
    (r"\npreceq", r"\npreccurlyeq"),
    (r"\nsucceq", r"\nsucccurlyeq"),
    (r"a \npreceq b", r"a \npreccurlyeq b"),
    (r"x_{\nsucceq}", r"x_{\nsucccurlyeq}"),
])
def test_the_negated_curly_relations_draw_as_mathtexts_glyphs(tex, same):
    assert render_formula(tex) == render_formula(same)


def test_the_negated_relations_keep_their_pair():
    # mathtext's \preceq is U+227C, the glyph these negate; the negation is a glyph of its own, not a slash over it
    assert render_formula(r"\npreceq") != render_formula(r"\preceq")
    assert render_formula(r"\npreceq") != render_formula(r"\nsucceq")


@pytest.mark.parametrize("tex, same", [
    (r"\textsf{abc}", r"\mathsf{abc}"),
    (r"\textsf{a b}", r"\mathsf{a\ b}"),
    (r"\textsf {x}", r"\mathsf{x}"),
    (r"y = \textsf{F}(x)", r"y = \mathsf{F}(x)"),
    (r"x^\textsf{ab}", r"x^{\mathsf{ab}}"),
    (r"\textsf{\alpha b}", r"\mathsf{\alpha b}"),
])
def test_textsf_draws_as_mathsf(tex, same):
    assert render_formula(tex) == render_formula(same)


def test_textsf_keeps_its_spaces():
    assert _width(r"\textsf{a b}") > _width(r"\textsf{ab}")
    assert _width(r"\textsf{a   b}") == _width(r"\textsf{a b}")  # a run of spaces is one, as in text


@pytest.mark.parametrize("body, sans", [
    ("a b", r"a\ b"),
    ("a  b", r"a\ b"),
    (" a ", r"\ a\ "),
    (r"\alpha b", r"\alpha b"),  # the space ends the command's name: TeX drops it
    (r"\alpha", r"\alpha"),
    (r"a\ b", r"a\ b"),  # an escaped space stays one, not \\ (a line break)
    (r"a\,b", r"a\,b"),
    ("x_1 y", r"x_1\ y"),
])
def test_sans_turns_spaces_into_drawn_spaces(body, sans):
    assert F._sans(body) == sans


def test_textsf_without_braces_is_left_to_mathtext():
    assert F._rewrite(r"\textsf") == r"\textsf"
    with pytest.raises(FormulaError):
        render_formula(r"\textsf x")


def test_the_rewrite_happens_at_draw_time_only():
    assert F.formula_link(r"\textsf{a} \npreceq b").endswith("%5Ctextsf%7Ba%7D%20%5Cnpreceq%20b")
