"""The matrix kinds: the layout by numbers, the picture's pixels, then what draws and what is refused."""
import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from PIL import Image

from src.publishing import formula as F
from src.publishing.formula import (
    FONT_SIZE, FormulaError, _layout, _measure, _row_baselines, formula_link, render_formula)
from src.workbench import main

EM = float(FONT_SIZE)
PX = F.DPI / 72  # pixels per point
EMPX = EM * PX

PLAIN = ("matrix", "array")
KINDS = ("matrix", "pmatrix", "bmatrix", "Bmatrix", "vmatrix", "Vmatrix", "array")
DELIMITERS = ("(", ")", "[", "]", r"\{", r"\}", "|", r"\|", r"\langle", r"\rangle",
              r"\lfloor", r"\rfloor", r"\lceil", r"\rceil")


def env(kind, body, prefix="", suffix="", spec=None):
    if kind == "array":
        body = "{%s} %s" % (spec or "cc", body)
    return " ".join(s for s in (prefix, f"\\begin{{{kind}}} {body} \\end{{{kind}}}", suffix) if s)


def deck(left, right, body, prefix="", suffix="", kind="matrix"):
    """The form omml2latex writes for a PowerPoint matrix."""
    if kind == "array":
        body = "{cc}\n" + body
    return " ".join(s for s in (prefix, f"\\left{left} \\begin{{{kind}}}\n{body}\n\\end{{{kind}}} \\right{right}",
                                suffix) if s)


def rows_of(n, cell="a"):
    return " \\\\\n".join([f"{cell} & b"] * n)


# ---- _layout, with made-up metrics ---------------------------------------------------------------------------

def cell(w, h=20.0, d=6.0):
    return (w, h, d)


def placed(layout, row, col):
    return next(p for p in layout.pieces if p.role == "cell" and p.row == row and p.col == col)


ROWS = [[cell(10), cell(50), cell(20)], [cell(30), cell(20), cell(40)]]


def test_columns_are_one_em_apart_and_cells_centred_on_the_widest():
    lay = _layout("matrix", ROWS, None, None)
    widths, starts = [30, 50, 40], [0.0, 30 + EM, 30 + 50 + 2 * EM]
    for i, row in enumerate(ROWS):
        for c, m in enumerate(row):
            assert placed(lay, i, c).x == pytest.approx(starts[c] + (widths[c] - m[0]) / 2), (i, c)
    assert lay.block == pytest.approx((0.0, 120 + 2 * EM))
    assert lay.brace is None


def test_array_letters_align_left_centre_and_right_and_extra_columns_are_centred():
    rows = [[cell(10), cell(10), cell(10), cell(10)], [cell(30), cell(30), cell(30), cell(30)]]
    lay = _layout("matrix", rows, None, None, align="lcr")
    starts = [c * (30 + EM) for c in range(4)]
    assert [placed(lay, 0, c).x - starts[c] for c in range(4)] == pytest.approx([0, 10, 20, 10])
    assert [placed(lay, 1, c).x for c in range(4)] == pytest.approx(starts)


def test_a_ragged_row_leaves_its_missing_cells_empty():
    lay = _layout("matrix", [[cell(10)], [cell(20), cell(30), cell(40)]], None, None)
    assert [(p.row, p.col) for p in lay.pieces] == [(0, 0), (1, 0), (1, 1), (1, 2)]
    assert placed(lay, 0, 0).x == pytest.approx(5)
    assert lay.block[1] == pytest.approx(90 + 2 * EM)


@pytest.mark.parametrize("sides", [(12.0, 9.0), (12.0, None), (None, 9.0), (None, None)])
def test_prefix_and_suffix_sit_a_thin_space_from_the_delimiters_or_the_block(sides):
    left, right = sides
    frame = None if sides == (None, None) else (200.0, 40.0, 10.0)
    lay = _layout("matrix", ROWS, cell(100), cell(60), brace=frame, sides=sides)
    x0 = 100 + 0.17 * EM  # the delimiter's outer edge, or the block's
    start = x0 + (0 if left is None else left + 0.15 * EM)
    assert lay.block[0] == pytest.approx(start)
    if frame:
        assert lay.brace[0] == pytest.approx(x0)
    outer = lay.block[1] + (0 if right is None else 0.15 * EM + right)
    suf = next(p for p in lay.pieces if p.role == "suffix")
    assert suf.x == pytest.approx(outer + 0.17 * EM)


def test_the_block_is_centred_on_the_axis_and_the_delimiters_on_the_block():
    lay = _layout("matrix", ROWS * 2, None, None, brace=(100.0, 90.0, 20.0), sides=(10.0, 10.0))
    ys, top, bottom = _row_baselines(ROWS * 2)
    assert lay.rows[0] + top - ys[0] + lay.rows[-1] + bottom - ys[-1] == pytest.approx(2 * 0.25 * EM)
    assert lay.brace[1] == pytest.approx(0.25 * EM - (90 - 20) / 2)


# ---- the delimiter piece -------------------------------------------------------------------------------------

def test_the_delimiters_are_one_piece_around_the_shortest_contents_that_reach():
    _, pieces = F._compose(F._clean(env("pmatrix", rows_of(3))))
    frame = [p for p in pieces if p.role == "delimiters"]
    assert len(frame) == 1 and frame[0].text.startswith(r"\left( ") and frame[0].text.endswith(r" \right)")
    metrics = [[_measure("a"), _measure("b")]] * 3
    _, top, bottom = _row_baselines(metrics)
    totals = [_measure(r"\left( %s \right." % c) for c in F._BRACE_CONTENTS]
    contents = min((h + d, c) for (_, h, d), c in zip(totals, F._BRACE_CONTENTS) if h + d >= top - bottom)[1]
    assert contents in frame[0].text


@pytest.mark.parametrize("kind", PLAIN)
def test_a_plain_matrix_has_no_delimiter_piece(kind):
    for tex in (env(kind, rows_of(2)), deck(".", ".", rows_of(2), kind=kind)):
        layout, pieces = F._compose(F._clean(tex))
        assert layout.brace is None and {p.role for p in pieces} == {"cell"}


@pytest.mark.parametrize("tex,texts", [
    (env("matrix", r"a \le b & x^ {2} \\ \tfrac{1}{2} & -c"), [r"a \leq b", "x^{2}", r"\frac{1}{2}", "-c"]),
    (deck("(", ")", r"a \ge b & {x} \\ y & -z"), [r"a \geq b", "{x}", "y", "-z"]),
])
def test_cells_are_rewritten_and_tightened_and_get_no_binary_brace(tex, texts):
    pieces = F._compose(F._clean(tex))[1]
    assert [p.text for p in pieces if p.role == "cell"] == texts


# ---- the pixels ----------------------------------------------------------------------------------------------

def rgba(png):
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))


def bounds(mask):
    """(left, top, right, bottom) in pixels of the True pixels."""
    ys, xs = np.nonzero(mask)
    assert len(xs), "no ink"
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def cropped(tex):
    a = rgba(render_formula(tex))[:, :, 3]
    left, top, right, bottom = bounds(a)
    return a[top:bottom, left:right]


def crop_of(fig, pieces):
    """The box, in inches, that the picture was saved in."""
    if any(q.role == "delimiters" for q in pieces):
        return F._ink_box(fig, pieces)
    fig.dpi = F.DPI
    return fig.get_tightbbox(FigureCanvasAgg(fig).get_renderer()).padded(0.04)


def drawn(tex):
    """(ink mask, layout, [(piece, ink bounds)] of the cells, prefix and suffix, picture height)."""
    layout, pieces = F._compose(F._clean(tex))
    with rc_context({"mathtext.fontset": "cm"}):
        crop = crop_of(F._figure(pieces), pieces)
    ink = rgba(render_formula(tex))[:, :, 3] > 32
    height, width = ink.shape
    assert abs(width - crop.width * F.DPI) <= 1 and abs(height - crop.height * F.DPI) <= 1
    x0, y0 = crop.x0 * F.DPI, crop.y0 * F.DPI
    out = []
    for p in pieces:
        if p.role in ("brace", "delimiters") or not p.text:
            continue
        w, h, d = p.size
        pad = 2.5 * PX
        area = (slice(max(int(height - ((p.y + h) * PX - y0) - pad), 0), int(height - ((p.y - d) * PX - y0) + pad) + 1),
                slice(max(int(p.x * PX - x0 - pad), 0), int((p.x + w) * PX - x0 + pad) + 1))
        mask = np.zeros(ink.shape, bool)
        mask[area] = ink[area]
        out.append((p, bounds(mask)))
    return ink, layout, out, height


def sides(ink, cells):
    """The ink left and right of the cells once their own ink is taken out: the delimiters."""
    only = ink.copy()
    for _, b in cells:
        only[b[1]:b[3], b[0]:b[2]] = False
    middle = (min(b[0] for _, b in cells) + max(b[2] for _, b in cells)) // 2
    left, right = only.copy(), only.copy()
    left[:, middle:] = False
    right[:, :middle] = False
    return left, right


@pytest.mark.parametrize("n", range(1, 7))
@pytest.mark.parametrize("kind", KINDS)
def test_no_ink_touches_the_edge(kind, n):
    for prefix, suffix, cell_ in (("", "", "a"), ("f(x) =", "g_p", r"\frac{\frac{a}{b}}{c}")):
        a = rgba(render_formula(env(kind, rows_of(n, cell_), prefix, suffix)))[:, :, 3]
        assert a.any()
        for edge in (a[0], a[-1], a[:, 0], a[:, -1]):
            assert not edge.any()


@pytest.mark.parametrize("kind", KINDS)
def test_each_cell_is_centred_in_its_column(kind):
    ink, _, cells, _ = drawn(env(kind, r"MMMMMM & H \\ H & MMMMMM \\ HHH & HHH"))
    assert len(cells) == 6
    for col in (0, 1):
        centres = [(b[0] + b[2]) / 2 for p, b in cells if p.col == col]
        assert max(centres) - min(centres) <= 2, centres


def test_an_array_moves_its_cells_left_and_right_in_the_picture():
    _, _, cells, _ = drawn(env("array", r"MMMMMM & H & MMMMMM \\ H & MMMMMM & H", spec="l c r"))
    ink = {(p.row, p.col): b for p, b in cells}
    assert abs(ink[0, 0][0] - ink[1, 0][0]) <= 3  # left edges
    assert abs((ink[0, 1][0] + ink[0, 1][2]) / 2 - (ink[1, 1][0] + ink[1, 1][2]) / 2) <= 2
    assert abs(ink[0, 2][2] - ink[1, 2][2]) <= 3  # right edges
    assert ink[1, 0][2] < ink[0, 0][2] - 50 and ink[1, 2][0] > ink[0, 2][0] + 50


def test_columns_are_an_em_of_ink_apart():
    ink, _, cells, _ = drawn(env("matrix", r"H & H"))
    (_, a), (_, b) = cells
    assert b[0] - a[2] == pytest.approx(EMPX, abs=0.15 * EMPX)


UPRIGHT = r"\mathrm{H} & \mathrm{H}"  # an italic H leans, which alone unbalances the two ink gaps


def ink_gaps(tex):
    """(left, right) pixels of blank between each delimiter's ink and the cells' boxes; None for a side without ink.

    The block's edges come from the layout; what is measured against them is the picture."""
    layout, pieces = F._compose(F._clean(tex))
    boxes = [(p.x, p.x + p.size[0]) for p in pieces if p.role == "cell" and p.text]
    with rc_context({"mathtext.fontset": "cm"}):
        x0 = crop_of(F._figure(pieces), pieces).x0 * F.DPI
    start, end = min(b[0] for b in boxes) * PX - x0, max(b[1] for b in boxes) * PX - x0
    assert (start, end) == pytest.approx((layout.block[0] * PX - x0, layout.block[1] * PX - x0), abs=1)
    ink = rgba(render_formula(tex))[:, :, 3] > 32
    _, _, cells, _ = drawn(tex)
    left, right = sides(ink, cells)
    return (start - bounds(left)[2] if left.any() else None, bounds(right)[0] - end if right.any() else None)


DECK_DELIMITERS = [("(", ")"), ("[", "]"), (r"\{", r"\}"), ("|", "|"), (r"\|", r"\|"), (r"\langle", r"\rangle"),
                   (r"\lfloor", r"\rfloor"), (r"\lceil", r"\rceil"), (")", "("), ("]", "["), (r"\}", r"\{"),
                   (r"\rangle", r"\langle"), (r"\rfloor", r"\lfloor"), (r"\rceil", r"\lceil"),
                   (r"\{", "."), (".", r"\|"), ("(", ".")]


@pytest.mark.parametrize("n", [1, 2, 4, 8])
@pytest.mark.parametrize("left,right", DECK_DELIMITERS)
def test_each_delimiter_ink_is_a_delimiter_gap_from_the_block(left, right, n):
    for side, gap in zip((left, right), ink_gaps(deck(left, right, " \\\\ ".join([UPRIGHT] * n)))):
        if side == ".":
            assert gap is None
        else:
            assert gap == pytest.approx(0.15 * EMPX, abs=2)


@pytest.mark.parametrize("n", [1, 2, 4, 8])
@pytest.mark.parametrize("kind", [k for k in KINDS if k not in PLAIN])
def test_each_kind_has_its_ink_a_delimiter_gap_from_the_block(kind, n):
    for gap in ink_gaps(env(kind, " \\\\ ".join([UPRIGHT] * n))):
        assert gap == pytest.approx(0.15 * EMPX, abs=2)


def check_delimiters(tex):
    ink, _, cells, _ = drawn(tex)
    left, right = sides(ink, cells)
    cells = [b for _, b in cells]
    top, bottom = min(c[1] for c in cells), max(c[3] for c in cells)
    measured = []
    for side, mask in (("left", left), ("right", right)):
        box = bounds(mask)
        assert box[1] <= top + 3 and box[3] >= bottom - 3, (side, box, top, bottom)
        assert (box[1] + box[3]) / 2 == pytest.approx((top + bottom) / 2, abs=3), side
        gap = min(c[0] for c in cells) - box[2] if side == "left" else box[0] - max(c[2] for c in cells)
        assert 0.08 * EMPX <= gap <= 0.4 * EMPX, (side, gap / EMPX)
        measured.append(gap)
    assert abs(measured[0] - measured[1]) <= 3, measured


@pytest.mark.parametrize("n", range(1, 7))
@pytest.mark.parametrize("kind", [k for k in KINDS if k not in PLAIN])
def test_the_delimiters_span_the_cells_centred_and_evenly_spaced(kind, n):
    check_delimiters(env(kind, " \\\\ ".join([UPRIGHT] * n)))


@pytest.mark.parametrize("n", [1, 3, 8])
@pytest.mark.parametrize("left,right", [
    (r"\langle", r"\rangle"), (r"\lfloor", r"\rfloor"), (r"\lceil", r"\rceil")])
def test_the_delimiters_only_a_deck_form_has_span_the_cells_too(left, right, n):
    check_delimiters(deck(left, right, " \\\\ ".join([UPRIGHT] * n)))


def runs(mask):
    """The number of separate runs of inked columns."""
    cols = mask.any(axis=0).astype(int)
    return int((np.diff(np.concatenate(([0], cols))) == 1).sum())


@pytest.mark.parametrize("kind,bars", [("vmatrix", 1), ("Vmatrix", 2)])
@pytest.mark.parametrize("n", [1, 3])
def test_bars(kind, bars, n):
    ink, _, cells, _ = drawn(env(kind, rows_of(n, "H")))
    left, right = sides(ink, cells)
    assert (runs(left), runs(right)) == (bars, bars)


def test_bmatrix_in_braces_is_not_pmatrix_in_parentheses():
    shapes = []
    for kind in ("Bmatrix", "pmatrix"):
        ink, _, cells, _ = drawn(env(kind, rows_of(4, "H")))
        left = sides(ink, cells)[0]
        x0, y0, x1, y1 = bounds(left)
        shapes.append((left[y0:y1, x0:x1], int(left[:, x0:x0 + 2].any(axis=1).sum())))
    (brace, cusp), (paren, bow) = shapes
    assert brace.shape != paren.shape or not np.array_equal(brace, paren)
    assert cusp < bow / 2  # a brace's leftmost ink is its point, a parenthesis' a long flat bow


def test_the_missing_side_of_a_deck_form_draws_nothing():
    ink, _, cells, _ = drawn(deck("(", ".", rows_of(2, "H")))
    left, right = sides(ink, cells)
    assert left.any() and not right.any()
    ink, _, cells, _ = drawn(deck(".", ")", rows_of(2, "H")))
    left, right = sides(ink, cells)
    assert right.any() and not left.any()


def margins(tex):
    """(left, right) pixels of blank from the picture's edge to the first inked column."""
    a = rgba(render_formula(tex))[:, :, 3]
    cols = np.nonzero(a.any(axis=0))[0]
    return int(cols[0]), int(a.shape[1] - 1 - cols[-1])


@pytest.mark.parametrize("n", [1, 2, 4, 8])
@pytest.mark.parametrize("left,right", DECK_DELIMITERS)
def test_a_deck_form_has_no_wide_margin(left, right, n):
    assert max(margins(deck(left, right, " \\\\ ".join([UPRIGHT] * n)))) <= 0.04 * F.DPI + 2


@pytest.mark.parametrize("n", [1, 2, 4, 8])
@pytest.mark.parametrize("kind", [k for k in KINDS if k not in PLAIN])
def test_a_named_matrix_has_no_wide_margin(kind, n):
    for tex in (env(kind, " \\\\ ".join([UPRIGHT] * n)), env(kind, " \\\\ ".join(["1 & 2"] * n))):
        assert max(margins(tex)) <= 0.04 * F.DPI + 2


@pytest.mark.parametrize("kind", [k for k in KINDS if k not in PLAIN])
def test_a_prefix_and_suffix_are_not_cut_off_the_sides(kind):
    tex = env(kind, rows_of(8, "H"), prefix="f =", suffix="g")
    assert max(margins(tex)) <= 0.04 * F.DPI + 4  # a letter's own side bearing comes on top of the padding
    _, _, cells, _ = drawn(tex)
    assert {p.role for p, _ in cells} == {"prefix", "suffix", "cell"}


def test_a_cell_has_the_colour_and_size_of_a_one_line_formula():
    def solid(png):
        a = rgba(png)
        return {tuple(c) for c in a[a[:, :, 3] == 255][:, :3]}

    one = solid(F._render("MMMM"))
    assert one and solid(render_formula(env("matrix", "MMMM"))) == one
    assert solid(render_formula(env("pmatrix", "MMMM"))) == one
    a, b = cropped("H_p MM"), cropped(env("matrix", "H_p MM"))
    assert abs(a.shape[0] - b.shape[0]) <= 1 and abs(a.shape[1] - b.shape[1]) <= 1


def test_a_prefix_and_a_suffix_flank_the_delimiters():
    ink, _, cells, _ = drawn(env("bmatrix", rows_of(3, "H"), prefix="A =", suffix="x"))
    boxes = {p.role: b for p, b in cells}
    left, right = sides(ink, cells)
    assert boxes["prefix"][2] < bounds(left)[0]
    assert boxes["suffix"][0] > bounds(right)[2]


# ---- end to end ----------------------------------------------------------------------------------------------

BODY = "a & b \\\\\nc & d"


@pytest.mark.parametrize("tex", [env(k, BODY) for k in KINDS] + [
    deck("(", ")", BODY), deck("[", "]", BODY, prefix="A =", suffix="x"), deck("|", ".", BODY, kind="array"),
    deck(r"\langle", r"\rceil", BODY), r"$$\left( \begin{matrix} a \end{matrix} \right)$$",
    r"\left (\begin{matrix} a \end{matrix}\right ]", "\\left(\n\\begin{matrix} a \\end{matrix}\n\\right)",
    r"\left( x \right) \left[ \begin{matrix} a \end{matrix} \right] \left( y \right)",
    env("matrix", r"a \\ "), env("matrix", r"a & \\ & b & c"), env("matrix", r" & ".join("abcdefgh")),
    env("matrix", r" \\ ".join("abcdefgh")), env("array", "a & b & c", spec=" l r "),
])
def test_these_draw_and_draw_the_same_twice(tex):
    a = render_formula(tex)
    assert a.startswith(b"\x89PNG")
    F._render_environment.cache_clear()
    assert a == render_formula(tex)


@pytest.mark.parametrize("kind,left,right", [
    ("pmatrix", "(", ")"), ("bmatrix", "[", "]"), ("Bmatrix", r"\{", r"\}"),
    ("vmatrix", "|", "|"), ("Vmatrix", r"\|", r"\|")])
@pytest.mark.parametrize("body", [BODY, rows_of(4, r"\frac{a}{b}")], ids=["2x2", "tall"])
def test_the_deck_form_is_the_named_matrix_byte_for_byte(kind, left, right, body):
    assert render_formula(deck(left, right, body)) == render_formula(env(kind, body))
    assert render_formula(deck(left, right, body, prefix="A =")) == render_formula(env(kind, body, prefix="A ="))


def test_the_kinds_draw_differently_and_a_trailing_row_break_changes_nothing():
    pictures = {k: render_formula(env(k, BODY)) for k in KINDS}
    assert pictures["matrix"] == pictures["array"]
    assert len({pictures[k] for k in KINDS}) == 6
    assert render_formula(env("matrix", BODY + r" \\")) == pictures["matrix"]


@pytest.mark.parametrize("tex,says", [
    (env("smallmatrix", "a"), "only the aligned, cases and matrix environments (matrix, pmatrix, bmatrix, Bmatrix, "
                              "vmatrix, Vmatrix, array) are laid out, not smallmatrix."),
    (r"\begin{a b} a \end{a b}", "Vmatrix, array) are laid out."),
    (r"\left( \begin{pmatrix} a \end{pmatrix} \right)", "can't reach around an environment"),
    (r"\left( \begin{aligned} a \end{aligned} \right)", "can't reach around an environment"),
    (r"\left\{ \begin{cases} a \end{cases} \right.", "can't reach around an environment"),
    (r"\left( x = \begin{matrix} a \end{matrix} \right)", "can't reach around an environment"),
    (r"\left( \begin{matrix} a \end{matrix} + 1 \right)", "can't reach around an environment"),
    (r"\left( \begin{matrix} a \end{matrix}", "can't reach around an environment"),
    (r"\begin{matrix} a \end{matrix} \right)", "can't reach around an environment"),
    (r"\left( \left( \begin{matrix} a \end{matrix} \right) \right)", "can't reach around an environment"),
    (r"\left< \begin{matrix} a \end{matrix} \right>", "can't reach around an environment"),
    (r"\begin{matrix} \begin{matrix} a \end{matrix} \end{matrix}", "One environment per formula"),
    (r"\begin{matrix} a \end{matrix} \begin{matrix} b \end{matrix}", "One environment per formula"),
    (r"\begin{matrix} a \end{pmatrix}", "the names must match"),
    (r"\begin{matrix} a \end{matrix} \\ b", "One line only"),
    (r"\begin{matrix} a \end{matrix} & b", "An & next to an environment"),
    (env("matrix", ""), "The matrix environment is empty."),
    (env("pmatrix", r" & \\ & "), "The pmatrix environment is empty."),
    (env("array", ""), "The array environment is empty."),
    (env("matrix", r" \\ ".join(["a"] * 9)), "At most 8 rows in an environment; this one has 9."),
    (env("bmatrix", " & ".join(["a"] * 9)), "At most 8 columns in a matrix; this one has 9."),
    (r"\begin{array} a & b \end{array}", "An array needs its column spec, such as {cc}."),
    (r"\begin{array}{cc a \end{array}", "An array needs its column spec, such as {cc}."),
    (r"\begin{array}{ } a \end{array}", "An array needs its column spec, such as {cc}."),
    (r"\begin{array}{c|c} a & b \end{array}", "Only l, c and r are drawn in an array's column spec, not |."),
    (r"\begin{array}{@c} a \end{array}", "Only l, c and r are drawn in an array's column spec, not @."),
    (r"\begin{array}{p{2cm}} a \end{array}", "Only l, c and r are drawn in an array's column spec, not p."),
    (r"\begin{array}{{c}} a \end{array}", "Only l, c and r are drawn in an array's column spec, not {."),
    (env("pmatrix", r" \\ ".join([r"\sum_{i=1}^{n} x_i"] * 8)),
     "The matrix brackets can't reach this tall a block; use fewer or shorter rows."),
])
def test_what_is_refused_and_how_it_says_so(tex, says):
    with pytest.raises(FormulaError) as e:
        render_formula(tex)
    assert says in str(e.value)
    assert "Exception" not in str(e.value) and "line:" not in str(e.value)


def test_a_block_too_tall_for_brackets_still_draws_without_them():
    assert render_formula(env("matrix", r" \\ ".join([r"\sum_{i=1}^{n} x_i"] * 8))).startswith(b"\x89PNG")


def test_the_route_draws_the_deck_form_and_names_what_it_refuses():
    client = TestClient(main.app)
    tex = deck("(", ")", BODY)
    ok = client.get(formula_link(tex))
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert ok.content == render_formula(env("pmatrix", BODY))
    bad = client.get(formula_link(env("smallmatrix", "a")))
    assert bad.status_code == 422 and "smallmatrix" in bad.json()["detail"]
