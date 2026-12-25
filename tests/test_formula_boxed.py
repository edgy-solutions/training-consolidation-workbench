r"""\boxed: the frame's geometry by numbers, the picture by its pixels, then the real path."""
import io
import re

import numpy as np
import pytest
from fastapi.testclient import TestClient
from matplotlib import rc_context
from PIL import Image

from src.publishing import formula as F
from src.publishing.formula import FormulaError, formula_link, render_formula
from src.workbench import main

EM = F.EM
PX = F.DPI / 72  # pixels per point
PAD = (0.3 + 0.04) * EM  # from the frame's outside to the body's box
RULE_PX = 0.04 * EM * PX

PLACE = (r"A \boxed is drawn only at the top level of a formula: not inside braces, \frac, \sqrt, "
         r"\left…\right or a brace, and not as a script.")
ENVIRONMENT = r"A \boxed isn't drawn in a formula with an environment."
PART = r"A \boxed needs its part in braces, such as \boxed{x = 1}."
EMPTY = r"A \boxed needs something in its braces."
SCRIPT = r"A \boxed takes no _ or ^ after it."


def composed(tex):
    with rc_context({"mathtext.fontset": "cm"}):
        return F._compose_braces(F._clean(tex))


# ---- the block's geometry ------------------------------------------------------------------------------------

@pytest.mark.parametrize("body", ["x", r"\frac{a}{b}", "gy"])
def test_the_block_is_the_body_inside_its_space_and_rule(body):
    w, h, d = F._measure(body)
    texts, (frame,) = composed(r"\boxed{%s}" % body)
    assert [t.role for t in texts] == ["line", "body"]
    assert frame.width == pytest.approx(w + 2 * PAD, abs=0.01)
    assert (texts[1].x - frame.x, texts[1].y, texts[1].fontsize) == (pytest.approx(PAD, abs=0.01), 0.0, F.FONT_SIZE)
    assert (frame.bottom, frame.top) == (pytest.approx(-d - PAD, abs=0.01), pytest.approx(h + PAD, abs=0.01))


def test_the_path_is_an_outer_rectangle_and_an_inner_one_wound_the_other_way():
    outer, inner = F._box_path(100.0, -7.0, 30.0).to_polygons()
    rule = 0.04 * EM

    def extents(p):
        return p[:, 0].min(), p[:, 0].max(), p[:, 1].min(), p[:, 1].max()

    def area(p):  # signed: its sign is the way the polygon is wound
        return (p[:-1, 0] * p[1:, 1] - p[1:, 0] * p[:-1, 1]).sum() / 2

    assert extents(outer) == pytest.approx((0, 100, -7, 30), abs=0.01)
    assert extents(inner) == pytest.approx((rule, 100 - rule, -7 + rule, 30 - rule), abs=0.01)
    assert area(outer) * area(inner) < 0


def test_the_frame_is_one_filled_patch_without_an_edge():
    with rc_context({"mathtext.fontset": "cm"}):
        texts, blocks = F._compose_braces(r"\boxed{x}")
        (patch,) = F._brace_figure(texts, blocks).artists
    assert patch.get_linewidth() == 0 and patch.get_fill() and patch.get_edgecolor()[3] == 0


# ---- the picture ---------------------------------------------------------------------------------------------

def rgba(png):
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))


def ink(png):
    return rgba(png)[:, :, 3] > 127


def bounds(mask):
    """(left, top, right, bottom) in pixels of the True pixels."""
    ys, xs = np.nonzero(mask)
    assert len(xs), "no ink"
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def runs(line):
    """[(first, past last)] of each run of True in a 1-d mask."""
    xs = np.nonzero(line)[0]
    cuts = np.nonzero(np.diff(xs) > 1)[0]
    return [(int(a), int(b)) for a, b in zip(np.r_[xs[:1], xs[cuts + 1]], np.r_[xs[cuts], xs[-1:]] + 1)]


@pytest.mark.parametrize("body", [r"\mathrm{H}", r"\mathrm{HHHH}", r"\frac{\mathrm{H}}{\mathrm{H}}"])
def test_the_frame_is_a_closed_ring_around_blank_space(body):
    m = ink(render_formula(r"\boxed{%s}" % body))
    left, top, right, bottom = bounds(m)
    # the four sides are solid from end to end
    for side in (m[top, left:right], m[bottom - 1, left:right], m[top:bottom, left], m[top:bottom, right - 1]):
        assert side.all()
    # what is inside the ring is the body
    t = int(np.ceil(RULE_PX)) + 1
    inside = m[top + t:bottom - t, left + t:right - t]
    l, u, r, d = bounds(inside)
    blank = 0.3 * EM * PX - 3
    for space in (l, u, inside.shape[1] - r, inside.shape[0] - d):
        assert space >= blank


def test_each_side_of_the_ring_is_one_rule_thick():
    m = ink(render_formula(r"\boxed{\mathrm{H}}"))
    left, top, right, bottom = bounds(m)
    row = m[(top + bottom) // 2 + 3, left:right]  # off the H's bar
    across = runs(row)
    column = runs(m[top:bottom, left + int(np.ceil(RULE_PX)) + 2])  # in the blank left of the body
    assert len(column) == 2
    # the H puts its two stems between the frame's two sides
    assert len(across) == 4
    for a, b in (across[0], across[-1], column[0], column[-1]):
        assert b - a == pytest.approx(RULE_PX, abs=1)
    assert (across[0][0], across[-1][1], column[0][0], column[-1][1]) == (0, right - left, 0, bottom - top)


def test_the_inside_of_the_frame_is_not_filled():
    m = ink(render_formula(r"\boxed{a \quad b}"))
    left, top, right, bottom = bounds(m)
    assert not m[(top + bottom) // 2, (left + right) // 2]


def columns(mask):
    return runs(mask.any(axis=0))


def test_the_box_is_spaced_as_an_ordinary_atom():
    boxed = columns(ink(render_formula(r"a + \boxed{b} + c")))
    plain = columns(ink(render_formula("a + b + c")))
    assert len(boxed) == len(plain) == 5
    before, after = boxed[2][0] - boxed[1][1], boxed[3][0] - boxed[2][1]
    assert before == pytest.approx(after, abs=1)
    # against b's right side: a letter's ink stands a few pixels inside its advance, by a different amount on each
    # side of each letter, and the frame's ink reaches the end of its block
    for gap in (before, after):
        assert gap == pytest.approx(plain[3][0] - plain[2][1], abs=2)


def solid_colours(png):
    a = rgba(png)
    return {tuple(c) for c in a[a[:, :, 3] == 255][:, :3]}


def test_every_part_is_the_colour_of_a_one_line_formula():
    one = solid_colours(F._render("MMMM"))
    assert one and solid_colours(render_formula(r"\mathrm{M} \boxed{\mathrm{MMMM}}")) == one


@pytest.mark.parametrize("tex", [
    r"\boxed{x}", r"\boxed{f}", r"\boxed{\frac{a}{b}}", r"\boxed{\sum_{i} x_i}", r"y = \boxed{g} + 1",
    r"\boxed{a} + \underbrace{b}_{n}", r"\underbrace{b}_{n} + \boxed{a}", r"\boxed{\quad}",
])
def test_no_ink_touches_the_edge(tex):
    a = rgba(render_formula(tex))[:, :, 3]
    assert a.any()
    for edge in (a[0], a[-1], a[:, 0], a[:, -1]):
        assert not edge.any()


# ---- end to end ----------------------------------------------------------------------------------------------

FORMS = [
    r"\boxed{x}", r"\boxed {x}", r"\boxed{\frac{a}{b}}", r"\boxed{x^2}", r"E = \boxed{mc^2}",
    r"\boxed{a} + \boxed{b}", r"\boxed{a} + \underbrace{b}_{n}",
]


@pytest.mark.parametrize("tex", FORMS)
def test_each_form_draws_and_draws_the_same_twice(tex):
    png = render_formula(tex)
    assert ink(png).any()
    F._render_braces.cache_clear()
    assert render_formula(tex) == png


def test_two_boxes_are_two_frames_side_by_side():
    _, (first, second) = composed(r"\boxed{a} + \boxed{b}")
    assert first.x + first.width < second.x


@pytest.mark.parametrize("typed,meant", [
    (r"\boxed{a \le b}", r"\boxed{a \leq b}"),
    (r"\boxed{x^ {10}}", r"\boxed{x^{10}}"),
    (r"a \le \boxed{b}", r"a \leq \boxed{b}"),
    (r"\boxed{b} \ge a", r"\boxed{b} \geq a"),
])
def test_the_text_and_the_body_are_rewritten(typed, meant):
    assert render_formula(typed) == render_formula(meant)


def test_a_limit_operator_draws_in_a_box():
    assert ink(render_formula(r"\boxed{\mathop{sinc} x}")).any()


def refused(tex, message):
    with pytest.raises(FormulaError, match="^%s$" % re.escape(message)):
        render_formula(tex)


@pytest.mark.parametrize("tex", [
    r"{\boxed{a}}", r"\frac{\boxed{a}}{b}", r"\sqrt{\boxed{a}}", r"\left( \boxed{a} \right)", r"x^\boxed{a}",
    r"x_ \boxed{a}", r"x^{\boxed{a}}", r"\text{\boxed{a}}", r"\mathop{\boxed{x}}\limits_{n}",
    r"\underbrace{\boxed{a}}", r"\underbrace{a}_{\boxed{b}}", r"\overbrace{a}^\boxed{b}",
    r"\mathop{\underbrace{\boxed{a}}}\limits_{n}", r"\boxed{\underbrace{a}}", r"\boxed{\boxed{a}}",
    r"\boxed{a + \boxed{b}}", r"\boxed{\mathop{\overbrace{a}}}", r"a} \boxed{b}",
])
def test_a_box_below_the_top_level_is_refused(tex):
    refused(tex, PLACE)


@pytest.mark.parametrize("tex", [
    r"\hat\boxed{x}", r"\hat \boxed{x}", r"\sqrt\boxed{x}", r"\sqrt[3]\boxed{x}", r"\frac\boxed{a}{b}",
    r"\mathbb \boxed{R}", r"\operatorname\boxed{f}",
])
def test_a_box_as_the_argument_of_a_command_is_refused(tex):
    refused(tex, PLACE)


@pytest.mark.parametrize("tex", [r"x\_\boxed{y}", r"a \cdot \boxed{b}", r"\alpha\boxed{b}", r"x\^ \boxed{y}"])
def test_a_box_after_an_escaped_mark_or_a_symbol_is_drawn(tex):
    assert render_formula(tex).startswith(b"\x89PNG")


@pytest.mark.parametrize("tex", [
    r"\overset{a}\boxed{b}", r"\underset{a}\boxed{b}", r"\overset{a} \boxed{b}", r"\frac{a}\boxed{b}",
])
def test_a_box_as_the_second_argument_of_a_command_is_refused(tex):
    refused(tex, PLACE)


@pytest.mark.parametrize("tex", [r"\overset{a}{b}\boxed{c}", r"{a}\boxed{b}", r"\hat{a}\boxed{b}"])
def test_a_box_after_a_finished_argument_is_drawn(tex):
    assert render_formula(tex).startswith(b"\x89PNG")


@pytest.mark.parametrize("tex", [r"\tag{1}\boxed{b}+c", r"\boxed{b} \tag{1} +c", r"\boxed{b}+c\tag{1}"])
def test_a_tag_beside_a_box_is_drawn_at_the_end_of_the_line(tex):
    assert render_formula(tex) == render_formula(r"\boxed{b}+c \quad(1)")


@pytest.mark.parametrize("tex", [
    r"\boxed{a} \begin{aligned} b \end{aligned}",
    r"\begin{cases} \boxed{a} & b \end{cases}",
    r"\begin{aligned} a &= \boxed{b} \\ c &= d \end{aligned}",
])
def test_a_box_with_an_environment_is_refused(tex):
    refused(tex, ENVIRONMENT)


@pytest.mark.parametrize("tex", [r"\boxed x", r"\boxed", r"\boxed{x", r"a + \boxed \alpha"])
def test_a_box_without_its_group_is_refused(tex):
    refused(tex, PART)


@pytest.mark.parametrize("tex", [r"\boxed{}", r"\boxed{  }", r"\boxed{{}}", r"\boxed{\displaystyle}"])
def test_an_empty_box_is_refused(tex):
    refused(tex, EMPTY)


@pytest.mark.parametrize("tex", [
    r"\boxed{x}^2", r"\boxed{x}_{n}", r"\boxed{x} ^ 2", r"\boxed{x}  _ {n}", r"a + \boxed{x}^{2} + b",
])
def test_a_script_after_a_box_is_refused(tex):
    refused(tex, SCRIPT)


@pytest.mark.parametrize("name", [r"\boxedx", r"\boxeds"])
def test_a_longer_command_name_is_not_a_box(name):
    assert not F._BOX_COMMAND.search(name + "{a}")
    with pytest.raises(FormulaError) as e:
        render_formula(name + "{a}")
    assert str(e.value).startswith("Can't draw this formula: ") and name in str(e.value)


def test_what_mathtext_cannot_draw_in_a_box_is_refused_with_its_message():
    with pytest.raises(FormulaError) as e:
        render_formula(r"\boxed{\nope}")
    assert str(e.value).startswith("Can't draw this formula: ") and r"\nope" in str(e.value)


def test_the_route_draws_a_box_and_names_what_it_refuses():
    client = TestClient(main.app)
    ok = client.get(formula_link(r"\boxed{x}"))
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert ok.content == render_formula(r"\boxed{x}")
    bad = client.get(formula_link(r"\boxed{x}^2"))
    assert bad.status_code == 422 and bad.json()["detail"] == SCRIPT


def test_a_formula_without_a_brace_command_or_a_box_is_not_a_block_formula(monkeypatch):
    def no(tex):
        raise AssertionError("sent to the block renderer")

    monkeypatch.setattr(F, "_render_braces", no)
    assert render_formula(r"x + y") == F._render("x + y")
