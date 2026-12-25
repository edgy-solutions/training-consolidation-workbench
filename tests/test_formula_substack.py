"""\\substack{a \\\\ b}: rows stacked under or over an operator."""
import io
import re

import pytest
from PIL import Image

from src.publishing.formula import (
    DPI,
    ONE_LINE,
    SUBSTACK_EMPTY,
    SUBSTACK_ROWS,
    FormulaError,
    _rewrite,
    formula_link,
    render_formula,
    tex_from_ref,
)

PAD = round(0.04 * DPI)


def G(a, b):
    return r"\genfrac{}{}{0}{0}{%s}{%s}" % (a, b)


def bands(tex):
    """([first, last + 1] of every run of pixel rows holding ink, image height)."""
    image = Image.open(io.BytesIO(render_formula(tex))).convert("RGBA")
    alpha = image.getchannel("A")
    out = []
    for y in range(image.height):
        if alpha.crop((0, y, image.width, y + 1)).getbbox():
            if out and out[-1][1] == y:
                out[-1][1] = y + 1
            else:
                out.append([y, y + 1])
    return out, image.height


def test_one_row_is_just_grouped():
    assert _rewrite(r"\sum_{\substack{i}}") == r"\sum_{{i}}"


def test_two_and_three_rows_nest_rightwards():
    assert _rewrite(r"\sum_{\substack{i<n\\j<m}}") == r"\sum_{{%s}}" % G("i<n", G("j<m", "{}"))
    assert _rewrite(r"\sum_{\substack{a\\b\\c}}") == r"\sum_{{%s}}" % G("a", G("b", G("c", "{}")))


@pytest.mark.parametrize("tex, want", [
    (r"\prod^{\substack{a\\b}}", r"\prod^{{%s}}" % G(G("{}", "a"), "b")),
    (r"\prod^\substack{a\\b}", r"\prod^{%s}" % G(G("{}", "a"), "b")),
])
def test_superscript_nests_leftwards(tex, want):
    assert _rewrite(tex) == want


@pytest.mark.parametrize("content, rows", [
    (r"a\\b\\", ("a", "b")),
    (r"a\\[2pt]b", ("a", "b")),
    (r"i \le n\\j", (r"i \leq n", "j")),
    (r"{a\\b}\\c", (r"{a\\b}", "c")),
    (r"a\\\\b", ("a", "{}", "b")),
])
def test_rows(content, rows):
    want = "{}"
    for row in reversed(rows):
        want = G(row, want)
    assert _rewrite(r"\substack{%s}" % content) == "{%s}" % want


def test_rows_are_evenly_pitched():
    found, _ = bands(r"\sum_{\substack{x\\x\\x\\x}}")
    tops = [top for top, _ in found[1:]]
    assert len(tops) == 4
    pitches = [b - a for a, b in zip(tops, tops[1:])]
    assert max(pitches) - min(pitches) <= 2


def test_blank_below_a_subscript_stack_is_trimmed():
    found, height = bands(r"\sum_{\substack{x\\x}}")
    assert height - found[-1][1] <= PAD + 1


def test_blank_above_a_superscript_stack_is_trimmed():
    found, _ = bands(r"\prod^{\substack{x\\x}}")
    assert found[0][0] <= PAD + 1


def test_stack_sits_as_close_under_the_operator_as_one_row():
    stacked, _ = bands(r"\sum_{\substack{x\\x}}")
    plain, _ = bands(r"\sum_{x}")
    assert (len(stacked), len(plain)) == (3, 2)
    assert abs((stacked[1][0] - stacked[0][1]) - (plain[1][0] - plain[0][1])) <= 2


def test_stack_sits_as_close_over_the_operator_as_one_row():
    stacked, _ = bands(r"\prod^{\substack{x\\x}}")
    plain, _ = bands(r"\prod^{x}")
    assert (len(stacked), len(plain)) == (3, 2)
    assert abs((stacked[2][0] - stacked[1][1]) - (plain[1][0] - plain[0][1])) <= 2


def test_trimmed_png_keeps_its_dpi():
    image = Image.open(io.BytesIO(render_formula(r"\sum_{\substack{x\\x}}")))
    assert image.info["dpi"] == pytest.approx((DPI, DPI), abs=0.1)


def test_one_row_is_not_trimmed():
    assert render_formula(r"\sum_{\substack{i<n}}") == render_formula(r"\sum_{{i<n}}")


@pytest.mark.parametrize("tex", [
    r"\sum_{\substack{i\\j}} x",
    r"\substack{a\\\\b}",
    r"\begin{aligned} \sum_{\substack{i\\j}} x &= 1 \\ b &= 2 \end{aligned}",
    r"\begin{aligned} b &= 2 \\ \sum_{\substack{i\\j}} x &= 1 \end{aligned}",
])
def test_draws(tex):
    assert render_formula(tex).startswith(b"\x89PNG")


@pytest.mark.parametrize("tex, message", [
    (r"a \\ b", ONE_LINE),
    (r"\substack{a} \\ b", ONE_LINE),
    (r"x \\ \begin{aligned}a&=b\end{aligned}", ONE_LINE),
    (r"\substack{}", SUBSTACK_EMPTY),
    (r"\substack{ \\ }", SUBSTACK_EMPTY),
    (r"\sum_\substack", SUBSTACK_EMPTY),
    (r"\sum_{\substack{%s}}" % r"\\".join("x" * 9), SUBSTACK_ROWS),
])
def test_refusals(tex, message):
    with pytest.raises(FormulaError, match=f"^{re.escape(message)}$"):
        render_formula(tex)


def test_stored_link_keeps_substack():
    tex = r"\sum_{\substack{0<i<m\\0<j<n}} P(i,j)"
    assert tex_from_ref(formula_link(tex)) == tex
