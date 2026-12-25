r"""\underbrace and \overbrace: the block's geometry by numbers, the picture by its pixels, then the real path."""
import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from PIL import Image

from src.publishing import formula as F
from src.publishing.formula import FormulaError, formula_link, render_formula
from src.workbench import main

EM = F.EM
PX = F.DPI / 72  # pixels per point
ADV, BOTTOM, TOP, RULE_HEIGHT = F._tips()

PLACE = (r"An \underbrace or \overbrace is drawn only at the top level of a formula: not inside braces, "
         "\\frac, \\sqrt, \\left…\\right or another brace, and not as a script.")
ENVIRONMENT = r"An \underbrace or \overbrace isn't drawn in a formula with an environment."
SIDE = r"An \underbrace takes its label below it, with _, and an \overbrace above it, with ^."
PART = {"under": r"An \underbrace needs its part in braces, such as \underbrace{a+b}_{n}.",
        "over": r"An \overbrace needs its part in braces, such as \overbrace{a+b}^{n}."}
EMPTY = {"under": r"An \underbrace needs something in its braces.",
         "over": r"An \overbrace needs something in its braces."}
LABEL = {"under": r"An \underbrace needs its label after _, such as \underbrace{a+b}_{n}.",
         "over": r"An \overbrace needs its label after ^, such as \overbrace{a+b}^{n}."}


# ---- what mathtext gives -------------------------------------------------------------------------------------

def test_hspace_counts_in_em():
    assert F._measure(r"{\hspace{100}}")[0] / 100 == pytest.approx(EM, abs=0.05)
    # a measured width is rounded up to a whole pixel
    assert 0 <= F._measure(r"{\hspace{2}}")[0] - 2 * EM <= 72 / F.DPI


def test_a_label_is_drawn_at_mathtexts_script_size():
    shrink = getattr(pytest.importorskip("matplotlib._mathtext"), "SHRINK_FACTOR", None)
    if shrink is None:
        pytest.skip("this matplotlib has no SHRINK_FACTOR")
    assert F.SCRIPT == shrink
    label = F._compose_braces(r"\underbrace{a}_{n}")[0][2]
    assert label.fontsize == F.FONT_SIZE * shrink
    assert label.size == F._measure("n", size=F.FONT_SIZE * shrink) != F._measure("n")


def test_the_tips_are_texs():
    assert ADV == pytest.approx(12.61, abs=0.01) and RULE_HEIGHT == pytest.approx(0.12 * EM, abs=0.05)
    assert (BOTTOM, TOP) == (pytest.approx(-5.99, abs=0.01), pytest.approx(9.35, abs=0.01))


# ---- the block's geometry ------------------------------------------------------------------------------------

BODY, SMALL, WIDE = (120.0, 20.0, 6.0), (30.0, 14.0, 2.0), (200.0, 11.0, 3.0)


@pytest.mark.parametrize("over", [False, True])
def test_the_brace_is_as_wide_as_the_body_and_the_label_is_centred(over):
    b = F._block(BODY, SMALL, over)
    assert (b.width, b.brace_width, b.body_x, b.brace_x, b.label_x) == (120.0, 120.0, 0.0, 0.0, 45.0)
    assert b.rule == pytest.approx((120 - 4 * ADV) / 2)


@pytest.mark.parametrize("over", [False, True])
def test_a_wide_label_widens_the_block_and_not_the_brace(over):
    b = F._block(BODY, WIDE, over)
    assert (b.width, b.brace_width, b.body_x, b.brace_x, b.label_x) == (200.0, 120.0, 40.0, 40.0, 0.0)


@pytest.mark.parametrize("over", [False, True])
def test_a_narrow_body_gets_a_brace_of_four_tips(over):
    b = F._block((10.0, 12.0, 0.0), None, over)
    assert b.width == b.brace_width == pytest.approx(4 * ADV) and b.rule == pytest.approx(0)
    assert b.body_x == pytest.approx((4 * ADV - 10) / 2) and b.brace_x == 0


def test_under_the_gaps_are_below_the_body_and_below_the_brace():
    b = F._block(BODY, SMALL, False)
    assert -BODY[2] - (b.brace_y + TOP) == pytest.approx(0.3 * EM)
    assert (b.brace_y + BOTTOM) - (b.label_y + SMALL[1]) == pytest.approx(0.17 * EM)


def test_over_the_gaps_are_above_the_body_and_above_the_brace():
    b = F._block(BODY, SMALL, True)
    assert (b.brace_y + BOTTOM) - BODY[1] == pytest.approx(0.3 * EM)
    assert (b.label_y - SMALL[2]) - (b.brace_y + TOP) == pytest.approx(0.17 * EM)


@pytest.mark.parametrize("over", [False, True])
def test_the_path_is_four_tips_and_two_equal_rules(over):
    polys = F._brace_path(150.0, over).to_polygons()
    boxes = [(p[:, 0].min(), p[:, 0].max(), p[:, 1].min(), p[:, 1].max()) for p in polys]
    rules = sorted(b for p, b in zip(polys, boxes) if len(p) == 5)
    share = (150 - 4 * ADV) / 2
    assert rules == [pytest.approx((ADV, ADV + share, 0, RULE_HEIGHT)),
                     pytest.approx((150 - ADV - share, 150 - ADV, 0, RULE_HEIGHT))]
    tips = sorted(b for p, b in zip(polys, boxes) if len(p) != 5)
    # which tips curl up, left to right: the ends of an under-brace, the middle of an over-brace
    assert [t[3] > RULE_HEIGHT + 1 for t in tips] == ([False, True, True, False] if over else [True, False, False, True])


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


def layers(tex):
    """For each thing drawn, its ink alone, all cropped alike: {"line", "body", "label", "brace"} -> mask (the last
    body, label and brace win), and the pixel column of x = 0 points."""
    with rc_context({"mathtext.fontset": "cm"}):
        texts, braces = F._compose_braces(F._clean(tex))
        fig = F._brace_figure(texts, braces)
        fig.dpi = F.DPI
        crop = fig.get_tightbbox(FigureCanvasAgg(fig).get_renderer()).padded(0.04)
        artists = list(zip([t.role for t in texts], fig.texts)) + [("brace", a) for a in fig.artists]
        out = {}
        for role, artist in artists:
            for _, other in artists:
                other.set_visible(other is artist)
            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=F.DPI, transparent=True, bbox_inches=crop)
            out[role] = ink(buf.getvalue())
    whole = ink(render_formula(tex))
    assert abs(whole.shape[0] - out["line"].shape[0]) <= 1 and abs(whole.shape[1] - out["line"].shape[1]) <= 1
    return out, -crop.x0 * F.DPI


SHAPES = {
    "under": r"\underbrace{\mathrm{HHHHHHH}}_{\mathrm{H}}",
    "over": r"\overbrace{\mathrm{HHHHHHH}}^{\mathrm{H}}",
}


@pytest.mark.parametrize("tex", [
    r"\underbrace{a+b+c+d}", r"\overbrace{a+b+c+d}", r"\underbrace{a+b+c+d}_{n}", r"\overbrace{a+b+c+d}^{n}",
    r"\underbrace{x}", r"\overbrace{x}", r"\underbrace{x}_{n}", r"\overbrace{x}^{n}",
    r"\underbrace{a+b+c+d+e+f+g+h+i+j+k}_{n}", r"\overbrace{x}^{\mathrm{a\ very\ wide\ label\ indeed}}",
    r"\underbrace{f}_{f}", r"\overbrace{f}^{f}", r"y = \underbrace{\frac{a}{b}}_{\sum_{i}} + 1",
])
def test_no_ink_touches_the_edge(tex):
    a = rgba(render_formula(tex))[:, :, 3]
    assert a.any()
    for edge in (a[0], a[-1], a[:, 0], a[:, -1]):
        assert not edge.any()


def test_under_the_brace_is_below_the_body_and_the_label_below_the_brace():
    m, _ = layers(SHAPES["under"])
    body, brace, label = bounds(m["body"]), bounds(m["brace"]), bounds(m["label"])
    assert body[3] < brace[1] and brace[3] < label[1]
    assert brace[1] - body[3] == pytest.approx(0.3 * EM * PX, abs=3)


def test_over_the_brace_is_above_the_body_and_the_label_above_the_brace():
    m, _ = layers(SHAPES["over"])
    body, brace, label = bounds(m["body"]), bounds(m["brace"]), bounds(m["label"])
    assert label[3] < brace[1] and brace[3] < body[1]
    assert body[1] - brace[3] == pytest.approx(0.3 * EM * PX, abs=3)


@pytest.mark.parametrize("side", ["under", "over"])
def test_the_ends_turn_one_way_and_the_middle_the_other(side):
    brace = layers(SHAPES[side])[0]["brace"]
    left, top, right, bottom = bounds(brace)
    for column in (left, right - 1):
        rows = np.nonzero(brace[:, column])[0]
        if side == "under":
            assert rows.max() + 1 < bottom - 10
        else:
            assert rows.min() > top + 10


def column_rows(mask, x):
    rows = np.nonzero(mask[:, x])[0]
    assert len(rows), f"no ink in column {x}"
    assert rows[-1] - rows[0] + 1 == len(rows), f"a hole in column {x}"
    return int(rows[0]), int(rows[-1])


@pytest.mark.parametrize("side", ["under", "over"])
@pytest.mark.parametrize("body", [r"\mathrm{HHHHHHH}", "a+b+c+d+e+f", "MMMMMMMMM", "a+b+c"])
def test_the_brace_has_no_seams(side, body):
    tex = r"\%sbrace{%s}" % (side, body)
    m, zero = layers(tex)
    brace = m["brace"]
    left, _, right, _ = bounds(brace)
    for x in range(left, right):
        assert brace[:, x].any(), f"no ink in column {x}"
    (drawn,) = F._compose_braces(tex)[1]
    share = (drawn.width - 4 * ADV) / 2
    for start in (drawn.x + ADV, drawn.x + drawn.width - ADV - share):
        a, b = int(np.ceil(zero + start * PX)) + 1, int(np.floor(zero + (start + share) * PX)) - 1
        assert b - a > 4, "no rule to look at"
        rows = [column_rows(brace, x) for x in range(a, b)]
        thick = [bottom - top + 1 for top, bottom in rows]
        assert max(thick) - min(thick) <= 1
        assert thick[0] == pytest.approx(RULE_HEIGHT * PX, abs=1.5)
        for outside, inside in ((a - 3, rows[0]), (b + 2, rows[-1])):
            assert column_rows(brace, outside) == pytest.approx(inside, abs=1)
        for x in range(a - 4, a + 1):
            column_rows(brace, x)
        for x in range(b - 1, b + 4):
            column_rows(brace, x)


@pytest.mark.parametrize("side", ["under", "over"])
def test_the_middle_tip_and_the_label_are_centred_on_the_body(side):
    m, _ = layers(SHAPES[side])
    body, label, brace = bounds(m["body"]), bounds(m["label"]), bounds(m["brace"])
    point = brace[3] - 1 if side == "under" else brace[1]
    middle = np.nonzero(m["brace"][point])[0].mean()
    centre = (body[0] + body[2] - 1) / 2
    assert middle == pytest.approx(centre, abs=2)
    assert (label[0] + label[2] - 1) / 2 == pytest.approx(centre, abs=2)


# the outlines of the outer tips reach past their advance, so the ink is this much wider than the brace
OVERHANG = -F._tip(0x7c, 0.0).get_extents().x0 + F._tip(0x7d, 0.0).get_extents().x1 - ADV  # points


@pytest.mark.parametrize("side", ["under", "over"])
def test_a_wide_body_and_the_brace_are_one_width(side):
    body = r"\mathrm{HHHHHHHHHH}"
    left, _, right, _ = bounds(layers(r"\%sbrace{%s}" % (side, body))[0]["brace"])
    assert right - left == pytest.approx((F._measure(body)[0] + OVERHANG) * PX, abs=3)


@pytest.mark.parametrize("side", ["under", "over"])
def test_a_narrow_body_has_the_shortest_brace(side):
    left, _, right, _ = bounds(layers(r"\%sbrace{x}" % side)[0]["brace"])
    assert right - left == pytest.approx((4 * ADV + OVERHANG) * PX, abs=3)


@pytest.mark.parametrize("tex", [
    r"\underbrace{x}_{a+b+c+d+e+f+g} = 1", r"\overbrace{x}^{a+b+c+d+e+f+g} = 1"])
def test_a_wide_label_pushes_the_text_after_it(tex):
    m, _ = layers(tex)
    assert bounds(m["line"])[0] > bounds(m["label"])[2]


def runs(mask):
    """[(first, past last)] of each run of inked columns."""
    xs = np.nonzero(mask.any(axis=0))[0]
    cuts = np.nonzero(np.diff(xs) > 1)[0]
    return list(zip(np.r_[xs[:1], xs[cuts + 1]], np.r_[xs[cuts], xs[-1:]] + 1))


def gaps_beside_the_body(body):
    """Ink gaps from the first + to the body and from the body to the second +: plain, then with a brace."""
    plain = runs(ink(render_formula(f"a + {body} + c")))
    assert len(plain) == 4 + len(runs(ink(render_formula(body))))
    m, _ = layers(r"a + \underbrace{%s}_{n} + c" % body)
    line = runs(m["line"])
    assert len(line) == 4
    left, _, right, _ = bounds(m["body"])
    return (plain[2][0] - plain[1][1], plain[-2][0] - plain[-3][1]), (left - line[1][1], line[2][0] - right)


@pytest.mark.parametrize("body", [r"\mathrm{HHHH}", "bbbbb"])
def test_an_operator_beside_a_brace_is_spaced_as_beside_a_letter(body):
    assert F._measure(body)[0] > 4 * ADV
    plain, braced = gaps_beside_the_body(body)
    assert braced == pytest.approx(plain, abs=2)


def test_beside_a_narrow_body_the_operators_stand_off_by_the_shortest_brace():
    plain, braced = gaps_beside_the_body("b")
    padding = (4 * ADV - F._measure("b")[0]) / 2 * PX
    assert braced == pytest.approx((plain[0] + padding, plain[1] + padding), abs=2)


def solid_colours(png):
    a = rgba(png)
    return {tuple(c) for c in a[a[:, :, 3] == 255][:, :3]}


def test_every_part_is_the_colour_of_a_one_line_formula():
    one = solid_colours(F._render("MMMM"))
    tex = r"\mathrm{M} \underbrace{\mathrm{MMMM}}_{\mathrm{M}}"
    with rc_context({"mathtext.fontset": "cm"}):
        texts, braces = F._compose_braces(tex)
        fig = F._brace_figure(texts, braces)
    assert {t.get_color() for t in fig.texts} == {F.COLOR}
    assert one and solid_colours(render_formula(tex)) == one


# ---- end to end ----------------------------------------------------------------------------------------------

FORMS = [
    r"\underbrace{a+b}", r"\underbrace{a+b}_{n}", r"\overbrace{a+b}", r"\overbrace{a+b}^{n}",
    r"\underbrace{a+b}_n", r"\overbrace{a+b}^\alpha", r"\underbrace {a+b} _ {n}",
    r"x = \underbrace{a+b}_{\text{two terms}} + c", r"\sum_{i} \overbrace{x_i}^{n} \le \frac{a}{b}",
    r"\left( a \right) \underbrace{b}_{c} \left[ d \right]", r"\{ \underbrace{b}_{c} \}",
    r"\underbrace{\{ x \}}_{S}", r"\underbrace{\left( \frac{a}{b} \right)}_{r}",
]


@pytest.mark.parametrize("tex", FORMS)
def test_each_form_draws_and_draws_the_same_twice(tex):
    png = render_formula(tex)
    assert ink(png).any()
    F._render_braces.cache_clear()
    assert render_formula(tex) == png


@pytest.mark.parametrize("deck,plain", [
    (r"\mathop{\underbrace{a+b}}\limits_{n}", r"\underbrace{a+b}_{n}"),
    (r"\mathop{\overbrace{a+b}}\limits^{n}", r"\overbrace{a+b}^{n}"),
    (r"\mathop{\underbrace{a+b}}_{n}", r"\underbrace{a+b}_{n}"),
    (r"\mathop{\overbrace{a+b}}^n", r"\overbrace{a+b}^{n}"),
    (r"\mathop {  \underbrace {a+b}  } \limits _ {n}", r"\underbrace{a+b}_{n}"),
    (r"\mathop{\underbrace{a+b}}\limits", r"\underbrace{a+b}"),
    (r"\mathop{\overbrace{a+b}}", r"\overbrace{a+b}"),
    (r"x + \mathop{\underbrace{a}}\limits_{1} + y", r"x + \underbrace{a}_{1} + y"),
])
def test_the_deck_form_is_the_plain_form(deck, plain):
    assert render_formula(deck) == render_formula(plain)


@pytest.mark.parametrize("typed,meant", [
    (r"a \le \underbrace{b}", r"a \leq \underbrace{b}"),
    (r"\underbrace{b} \ge a", r"\underbrace{b} \geq a"),
    (r"\underbrace{a \le b}_{c \ge d}", r"\underbrace{a \leq b}_{c \geq d}"),
    (r"x^ {10} \underbrace{y^ {10}}_{z^ {10}}", r"x^{10} \underbrace{y^{10}}_{z^{10}}"),
])
def test_the_text_the_body_and_the_label_are_rewritten(typed, meant):
    assert render_formula(typed) == render_formula(meant)


def test_two_braces_draw_side_by_side():
    tex = r"\underbrace{a}_{1} + \overbrace{b}^{2}"
    texts, (first, second) = F._compose_braces(tex)
    assert [t.role for t in texts] == ["line", "body", "label", "body", "label"]
    assert (first.over, second.over) == (False, True) and first.x + first.width < second.x
    m, _ = layers(tex)
    assert bounds(m["line"])[0] > first.width * PX
    assert ink(render_formula(tex)).any()


def test_a_formula_without_a_brace_command_is_not_a_brace_formula():
    assert render_formula(r"x + y") == F._render("x + y")


def refused(tex):
    with pytest.raises(FormulaError) as e:
        render_formula(tex)
    return str(e.value)


@pytest.mark.parametrize("tex", [
    r"{\underbrace{a}}", r"\frac{\underbrace{a}}{b}", r"\sqrt{\overbrace{a}}", r"\left( \underbrace{a} \right)",
    r"\left\{ \overbrace{a} \right.", r"\underbrace{\overbrace{a}}", r"\underbrace{a}_{\overbrace{b}}",
    r"\overbrace{a}^\underbrace{b}", r"\text{\underbrace{a}}", r"x^\underbrace{a}", r"x_ \overbrace{a}",
    r"x^{\underbrace{a}}", r"\mathop{x \underbrace{a}}\limits_{n}", r"\mathop{\underbrace{a} x}",
    r"{\mathop{\underbrace{a}}\limits_{n}}", r"x^\mathop{\underbrace{a}}", r"\textcolor{red}{\underbrace{a}}",
    r"\underbrace{b} + {\underbrace{a}}", r"a} \underbrace{b}",
    r"\hat\underbrace{a}_{n}", r"\frac\overbrace{a}^{n}", r"\sqrt[3]\underbrace{a}_{n}",
    # the second argument of a command that takes two
    r"\overset{a}\underbrace{b}_{n}", r"\underset{a}\overbrace{b}^{n}", r"\frac{a}\underbrace{b}_{n}",
    r"\binom{a} \overbrace{b}^{n}", r"\stackrel{a}\underbrace{b}_{n}", r"\overset{a{b}}\underbrace{c}_{n}",
])
def test_a_brace_below_the_top_level_is_refused(tex):
    assert refused(tex) == PLACE


@pytest.mark.parametrize("tex", [
    r"\alpha\underbrace{b}_{n}", r"\_\underbrace{a}_{n}",
    # a command whose arguments are all there
    r"\overset{a}{b}\underbrace{c}_{n}", r"\sqrt[3]{a}\underbrace{b}_{n}", r"\hat{a}\underbrace{b}_{n}",
    r"\{a\}\underbrace{b}_{n}", r"{a}\underbrace{b}_{n}",
])
def test_a_brace_after_what_takes_no_argument_draws(tex):
    assert ink(render_formula(tex)).any()


@pytest.mark.parametrize("tagged", [
    r"\tag{1} \underbrace{a}_{n} = 1",
    r"\underbrace{a}_{n} \tag{1} = 1",
    r"\tag{2}\underbrace{a}_{n} = 1 \tag{1}",  # the last tag is the one drawn, as without a brace
])
def test_a_tag_is_drawn_at_the_end_of_the_line(tagged):
    assert render_formula(tagged) == render_formula(r"\underbrace{a}_{n} = 1 \tag{1}")


def test_a_tag_beside_a_brace_is_drawn_last():
    # what _rewrite makes of a tag in a formula without a brace, written out
    assert render_formula(r"\tag{1} \underbrace{a}_{n} = 1") == render_formula(r"\underbrace{a}_{n} = 1 \quad(1)")


@pytest.mark.parametrize("bare,braced", [
    (r"\underbrace{a+b}_\mathbb{N}", r"\underbrace{a+b}_{\mathbb{N}}"),
    (r"\overbrace{a}^\frac{1}{2}", r"\overbrace{a}^{\frac{1}{2}}"),
])
def test_a_command_as_a_label_takes_its_arguments(bare, braced):
    assert render_formula(bare) == render_formula(braced)


@pytest.mark.parametrize("tex", [
    r"\underbrace{a} \begin{aligned} b \end{aligned}",
    r"\begin{cases} \overbrace{a} & b \end{cases}",
    r"\begin{aligned} \underbrace{a}_{n} &= b \\ c &= d \end{aligned}",
])
def test_a_brace_with_an_environment_is_refused(tex):
    assert refused(tex) == ENVIRONMENT


@pytest.mark.parametrize("side", ["under", "over"])
@pytest.mark.parametrize("after", ["", " a", "{a", r"\alpha"])
def test_a_brace_without_its_group_is_refused(side, after):
    assert refused(r"\%sbrace%s" % (side, after)) == PART[side]


@pytest.mark.parametrize("side", ["under", "over"])
@pytest.mark.parametrize("tex", [r"\%sbrace{}", r"\%sbrace{  }", r"\mathop{\%sbrace{}}"])
def test_an_empty_brace_is_refused(side, tex):
    assert refused(tex % side) == EMPTY[side]


@pytest.mark.parametrize("tex,side", [
    (r"\underbrace{a}_", "under"), (r"\underbrace{a}_{n", "under"), (r"\overbrace{a}^", "over"),
    (r"\mathop{\overbrace{a}}\limits^", "over"), (r"\underbrace{a}_\{", "under"),
])
def test_a_label_that_cannot_be_read_is_refused(tex, side):
    assert refused(tex) == LABEL[side]


@pytest.mark.parametrize("tex", [
    r"\underbrace{a}^{n}", r"\overbrace{a}_{n}", r"\underbrace{a}_{1}^{2}", r"\overbrace{a}^{1}_{2}",
    r"\mathop{\underbrace{a}}\limits^{n}",
])
def test_a_label_on_the_wrong_side_is_refused(tex):
    assert refused(tex) == SIDE


def test_three_scripts_are_refused_as_a_limit_is():
    assert refused(r"\underbrace{a}_{1}^{2}_{3}") == "A limit takes one _ and one ^ at most."


def test_a_longer_command_name_is_not_a_brace():
    assert not F._BRACE_COMMAND.search(r"\underbraced{a}")
    assert r"\underbraced" in refused(r"\underbraced{a}")


def test_an_empty_label_is_no_label():
    assert render_formula(r"\underbrace{a}_{}") == render_formula(r"\underbrace{a}")
    assert render_formula(r"\underbrace{a}_{ }") == render_formula(r"\underbrace{a}")


@pytest.mark.parametrize("tex", [r"\underbrace{\nope}", r"\underbrace{a}_{\nope}", r"\nope \underbrace{a}"])
def test_what_mathtext_cannot_draw_is_refused_with_its_message(tex):
    assert refused(tex).startswith("Can't draw this formula: ") and r"\nope" in refused(tex)


def test_the_route_draws_the_deck_form_and_names_what_it_refuses():
    client = TestClient(main.app)
    deck = r"\mathop{\underbrace{a+b}}\limits_{n}"
    ok = client.get(formula_link(deck))
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert ok.content == render_formula(deck)
    bad = client.get(formula_link(r"\underbrace{a}^{n}"))
    assert bad.status_code == 422 and bad.json()["detail"] == SIDE


@pytest.mark.parametrize("before,takes", [
    ("x^", True), ("x_ ", True), (r"\_", False), (r"x\^ ", False), (r"\\_", True), (r"\_^", True),
    (r"\hat ", True), (r"\frac", True), (r"\sqrt[3] ", True), (r"\alpha", False), (r"\hat{a}", False), ("", False),
])
def test_what_makes_the_next_thing_an_argument(before, takes):
    assert F._takes_the_next(before) is takes


# #60's guard on matplotlib's one shared parser reaches the brace pictures too (see test_formula_parser_state).
BRACED = [r"\underbrace{x^2 + 1}_{n}", r"\overbrace{a_1 + b}^{k} + c"]


@pytest.mark.parametrize("bad", [r"\log_", r"\sin_", r"\max^"])
@pytest.mark.parametrize("good", BRACED)
def test_a_refused_formula_does_not_change_the_next_brace_picture(bad, good):
    # _measure's cache is left filled, so the brace picture's own drawing is the first parse after the refused one
    F._render_braces.cache_clear()
    F._measure.cache_clear()
    before = render_formula(good)
    F._render_braces.cache_clear()
    with pytest.raises(FormulaError):
        render_formula(bad)
    assert render_formula(good) == before


def test_brace_pictures_drawn_on_eight_threads_match_those_drawn_on_one():
    from concurrent.futures import ThreadPoolExecutor

    def draw(tex):
        try:
            return render_formula(tex)
        except FormulaError as e:
            return f"refused: {e}"

    formulas = []
    for n in range(60):
        formulas += [rf"\underbrace{{\log_2 y + {n}}}_{{n}}", rf"\log_2 x + {n}", r"\log_"]

    def clear():
        F._render.cache_clear()
        F._render_braces.cache_clear()
        F._measure.cache_clear()

    clear()
    alone = [draw(t) for t in formulas]
    clear()
    with ThreadPoolExecutor(8) as pool:
        together = list(pool.map(draw, formulas))
    assert [t for t, a, b in zip(formulas, alone, together) if a != b] == []


@pytest.mark.parametrize("typed,latex", [
    (r"\underbrace{x²}_{n}", r"\underbrace{x^{2}}_{n}"),
    (r"\overbrace{a ± b}^{k}", r"\overbrace{a \pm b}^{k}"),
    (r"\underbrace{a + b}_{n²}", r"\underbrace{a + b}_{n^{2}}"),
    (r"\underbrace{\textsf{a b}}_{n}", r"\underbrace{\mathsf{a\ b}}_{n}"),
])
def test_a_brace_formula_gets_the_typed_and_textsf_rewrites(typed, latex):
    # #65's typed characters and #61's \textsf reach the brace path as they reach the others
    assert render_formula(typed) == render_formula(latex)


@pytest.mark.parametrize("tex,role", [
    (r"\underbrace{x}_{\substack{i\\j}}", "label"),
    (r"\overbrace{a+b}^{\substack{1\\2}}", "label"),
    (r"\underbrace{\sum_{\substack{i\\j}} x_{ij}}_{n}", "body"),
])
def test_a_stack_in_a_brace_keeps_its_struts(tex, role):
    # #64's \substack reaches a brace's part and label through _rewrite, with a strut before each row
    texts, _ = F._compose_braces(F._typed(F._clean(tex)))
    (text,) = [t.text for t in texts if t.role == role and "substack" in t.text]
    assert text.count(r"\substack{" + F.STRUT) == 1 and text.count(F.STRUT) == 2
    assert render_formula(tex).startswith(b"\x89PNG")


def test_an_empty_stack_in_a_brace_label_is_refused():
    with pytest.raises(FormulaError, match=r"\\substack needs rows"):
        render_formula(r"\underbrace{x}_{\substack{}}")
