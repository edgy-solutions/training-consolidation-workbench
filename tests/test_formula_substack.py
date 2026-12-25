"""\\substack{a \\\\ b}: rows stacked under or over an operator."""
import io
import re

import pytest
from PIL import Image

from src.publishing.formula import (
    DPI,
    MAX_ROWS,
    ONE_LINE,
    SUBSTACK_EMPTY,
    SUBSTACK_ROWS,
    SUBSTACK_TEXT,
    STRUT,
    TEXT_BREAK,
    FormulaError,
    _measure,
    _rewrite,
    _substack_rows,
    _tighten,
    formula_link,
    render_formula,
    tex_from_ref,
)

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


@pytest.mark.parametrize("content, rows", [
    (r"a\\b\\", ("a", "b")),
    (r"a\\[2pt]b", ("a", "b")),
    (r"i \le n\\j", (r"i \leq n", "j")),
    (r"{a\\b}\\c", (r"{a\\b}", "c")),
    (r"a\\\\b", ("a", "", "b")),
])
def test_rows(content, rows):
    want = r"\\".join(STRUT + row for row in rows)
    assert _rewrite(r"\substack{%s}" % content) == r"\substack{%s}" % want


def test_rows_are_evenly_pitched():
    found, _ = bands(r"\sum_{\substack{x\\x\\x\\x}}")
    tops = [top for top, _ in found[1:]]
    assert len(tops) == 4
    pitches = [b - a for a, b in zip(tops, tops[1:])]
    assert max(pitches) - min(pitches) <= 2


def under(tex):
    """Pixel rows with no ink between the operator and the first row under it."""
    found, _ = bands(tex)
    return found[1][0] - found[0][1]


def over(tex):
    """Pixel rows with no ink between the last row over the operator and the operator."""
    found, _ = bands(tex)
    return found[-1][0] - found[-2][1]


# The strut sets every row as if it held a parenthesis, which is what keeps the rows even. So a stack sits where a
# one-row limit holding a parenthesis would: a row of short letters a little lower than it does alone, a row of
# capitals or descenders about where it does alone.
def test_stack_sits_under_the_operator_where_one_strutted_row_does():
    assert abs(under(r"\sum_{\substack{x\\x}}") - under(r"\sum_{%sx}" % STRUT)) <= 2
    assert under(r"\sum_{\substack{T\\x}}") - under(r"\sum_{T}") <= round(0.03 * DPI)


def test_stack_sits_over_the_operator_where_one_strutted_row_does():
    assert abs(over(r"\prod^{\substack{x\\x}}") - over(r"\prod^{%sx}" % STRUT)) <= 2
    assert over(r"\prod^{\substack{x\\y}}") - over(r"\prod^{y}") <= round(0.03 * DPI)


def largest_gap(tex):
    """The tallest run of pixel rows with no ink: between an environment's rows, here."""
    found, _ = bands(tex)
    return max(b[0] - a[1] for a, b in zip(found, found[1:]))


@pytest.mark.parametrize("stacked, plain", [
    (r"\begin{aligned} \sum_{\substack{i\\j}} x &= 1 \\ b &= 2 \end{aligned}",
     r"\begin{aligned} \sum_{i} x &= 1 \\ b &= 2 \end{aligned}"),
    (r"\begin{aligned} b &= 2 \\ \prod^{\substack{i\\j}} x &= 1 \end{aligned}",
     r"\begin{aligned} b &= 2 \\ \prod^{i} x &= 1 \end{aligned}"),
])
def test_the_blank_does_not_push_an_environments_rows_apart(stacked, plain):
    # The strut's parenthesis stands a few px above the letters, which is what makes the rows even; no blank is left.
    assert largest_gap(stacked) <= largest_gap(plain) + round(0.04 * DPI)


def test_a_cases_block_grows_by_the_second_row_only():
    """The brace reaches the whole block, so there is no gap to measure: the block may grow by what the second
    row of the stack inks, and no more."""
    height = lambda tex: bands(tex)[1]  # noqa: E731
    grown = height(r"\sum_{\substack{i\\j}} x") - height(r"\sum_{i} x")
    stacked = height(r"\begin{cases} \sum_{\substack{i\\j}} x & a \\ b & c \end{cases}")
    plain = height(r"\begin{cases} \sum_{i} x & a \\ b & c \end{cases}")
    assert grown > 0
    assert stacked - plain <= grown + round(0.04 * DPI)


@pytest.mark.parametrize("tex", [
    r"\sum_{\substack{i\\j}} x",
    r"\substack{a\\\\b}",
    r"\substack{a\\b\\c} + d",
    r"\begin{aligned} \sum_{\substack{i\\j}} x &= 1 \\ b &= 2 \end{aligned}",
    r"\begin{aligned} b &= 2 \\ \sum_{\substack{i\\j}} x &= 1 \end{aligned}",
    r"\sum_{\substack{i\\j}} x = \begin{aligned} a &= b \end{aligned}",
    r"\begin{aligned} a &= b \end{aligned} = \sum_{\substack{i\\j}} x",
])
def test_draws(tex):
    assert render_formula(tex).startswith(b"\x89PNG")


@pytest.mark.parametrize("tex, message", [
    (r"a \\ b", ONE_LINE),
    (r"\substack{a} \\ b", ONE_LINE),
    (r"a \\substack{b}", ONE_LINE),  # a row break, then the word substack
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


def test_the_most_rows_draw_and_one_more_is_refused():
    assert MAX_ROWS == 8
    assert render_formula(r"\sum_{\substack{%s}}" % r"\\".join("x" * MAX_ROWS)).startswith(b"\x89PNG")
    with pytest.raises(FormulaError, match=f"^{re.escape(SUBSTACK_ROWS)}$"):
        render_formula(r"\sum_{\substack{%s}}" % r"\\".join("x" * (MAX_ROWS + 1)))


def test_an_escaped_brace_does_not_hide_a_row_break():
    assert _substack_rows(r"\{a\\b") == [r"\{a", "b"]
    assert render_formula(r"\substack{\{a\\b}").startswith(b"\x89PNG")


@pytest.mark.parametrize("tex", [
    r"\text{if \substack{a\\b} then}",
    r"\begin{aligned} a &= \text{if \substack{a\\b} then} \end{aligned}",
    r"\text {x \substack{a}}",
])
def test_a_stack_inside_text_is_refused(tex):
    with pytest.raises(FormulaError, match=f"^{re.escape(SUBSTACK_TEXT)}$"):
        render_formula(tex)


def test_rows_are_as_tall_whatever_their_letters():
    assert bands(r"\sum_{\substack{x\\x}} y")[1] == bands(r"\sum_{\substack{T\\g}} y")[1]


def test_an_empty_row_keeps_its_place():
    assert bands(r"\sum_{\substack{a\\\\c}} y")[1] > bands(r"\sum_{\substack{a\\c}} y")[1]


@pytest.mark.parametrize("tex", [
    r"\substack{ab\\c}",
    r"\sum_{\substack{ab\\c}} y",
    r"x^{y^{\substack{ab\\c}}}",
])
def test_the_strut_adds_no_width(tex):
    assert _measure(_tighten(_rewrite(tex)))[0] == pytest.approx(_measure(tex)[0], abs=0.5)


def test_little_blank_between_a_stack_and_the_arrow_under_it():
    found, _ = bands(r"\overset{\substack{heat\\Pt}}{\rightarrow}")
    assert len(found) == 3  # heat, Pt, the arrow
    assert found[2][0] - found[1][1] <= 40


def test_little_blank_between_a_stack_and_the_fraction_bar_under_it():
    found, _ = bands(r"\frac{\sum_{\substack{a\\b}} x}{y}")
    assert len(found) == 5  # the sum, a, b, the bar, y
    assert found[3][0] - found[2][1] <= 25


@pytest.mark.parametrize("tex", [
    r"\substack{\text{a\\b}\\c}",  # mathtext drew the \\ in the text as a quote mark
    r"\sum_{\substack{\text{a\\b} \\ c}} x",
    r"\substack{\text {a\\b}}",
    r"\begin{aligned} a &= \text{x\\y} \end{aligned}",  # refused before too, with the parser's message
    r"\begin{cases} \text{a\\b} & x \end{cases}",
])
def test_a_row_break_inside_text_is_refused(tex):
    with pytest.raises(FormulaError, match=f"^{re.escape(TEXT_BREAK)}$"):
        render_formula(tex)


@pytest.mark.parametrize("tex", [r"\substack{\text{a}\\b}", r"\begin{aligned} a &= \text{x} \\ b &= y \end{aligned}"])
def test_a_row_break_beside_text_still_draws(tex):
    assert render_formula(tex).startswith(b"\x89PNG")


@pytest.mark.parametrize("tex", [
    r"\mathop{X}\limits_{\substack{a\\b}}",
    r"\int\limits_{\substack{a\\b}}^{1}",
    r"\operatorname*{argmax}_{\substack{i<n\\j<m}} f",
    r"\sum\limits_{\substack{i\\j}} x",
])
def test_a_stack_under_a_limits_operator_keeps_its_struts(tex):
    assert _rewrite(tex).count(r"\substack{" + STRUT) == 1
    assert _rewrite(tex).count(STRUT) == 2
    assert render_formula(tex).startswith(b"\x89PNG")
