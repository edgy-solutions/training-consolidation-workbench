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
        return F._ink_box(fig, pieces).padded(0.04)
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


# ---- braces around a matrix, and scripts on it ---------------------------------------------------------------

def braced(tex_inside, prefix="", after=""):
    return f"{prefix}{{{tex_inside}}}{after}"


@pytest.mark.parametrize("tex,left,right,scripts", [
    (braced(deck("(", ")", BODY), after="^{T}"), "(", ")", "^{T}"),
    (braced(deck("[", "]", BODY), prefix="B=", after="^{-1}"), "[", "]", "^{-1}"),
    # rev-e's table escapes the bar for markdown; a single bar is what omml2latex writes, and both must draw
    (braced(deck("|", ".", BODY), after="_{x=0}"), "|", ".", "_{x=0}"),
    (braced(deck(r"\|", ".", BODY), after="_{x=0}"), "|", ".", "_{x=0}"),
    (braced(env("matrix", BODY), after="^{T}"), ".", ".", "^{T}"),
])
def test_the_forms_a_deck_writes_for_a_script_on_a_matrix_draw(tex, left, right, scripts):
    assert render_formula(tex).startswith(b"\x89PNG")
    _, pieces = F._compose(F._clean(tex))
    assert [p.text for p in pieces if p.role == "cell"] == ["a", "b", "c", "d"]
    assert not [p for p in pieces if p.role == "suffix"]
    frame = [p for p in pieces if p.role == "delimiters"]
    scripted = [p for p in frame if p.text.endswith(scripts)]
    assert len(scripted) == 1 and scripted[0].text.startswith(r"\left%s " % left)
    assert scripted[0].text.endswith(r"\right%s%s" % (right, scripts))


@pytest.mark.parametrize("scripts", ["", "^{T}", "_{0}^{-1}"])
@pytest.mark.parametrize("inside", [env(k, BODY) for k in KINDS] + [
    deck("(", ")", BODY), deck(r"\{", ".", BODY), deck(r"\|", r"\|", BODY), deck(".", ".", BODY),
    deck("[", "]", BODY, kind="array")])
def test_one_pair_of_braces_changes_nothing(inside, scripts):
    plain = render_formula(f"A = {inside}{scripts} x")
    assert render_formula(braced(inside, "A = ", scripts + " x")) == plain
    assert render_formula(braced(f"  {inside}\n ", "A = ", scripts + " x")) == plain


@pytest.mark.parametrize("a,b", [
    ("^{B}_{A}", "_{A}^{B}"), ("^B _A", "_{A}^{B}"), (" ^ { B } _ { A }", "_{A}^{B}"), ("^T", "^{T}"),
    (r"_\alpha", r"_{\alpha}"), (r"^\le", r"^{\leq}"),
    # a prime after a matrix goes to its corner, as ^{\prime} does, not to mid-height
    ("'", r"^{\prime}"), (" ''", r"^{\prime\prime}"), ("'^{2}", r"^{\prime 2}"), ("'_{x}", r"_{x}^{\prime}"),
    ("'^\\mathrm{T}", r"^{\prime \mathrm{T}}"),
    # a prime after the subscript goes to the corner too; drawn as text, it would be φ before a script
    ("_{ij}'^{2}", "'_{ij}^{2}"), ("_{x} ' ^T", "'_{x}^T"), ("_{ij}'", "'_{ij}"),
])
@pytest.mark.parametrize("kind", ["matrix", "pmatrix", "Vmatrix"])
def test_scripts_are_the_same_however_they_are_typed(kind, a, b):
    assert render_formula(env(kind, BODY, suffix=a)) == render_formula(env(kind, BODY, suffix=b))


@pytest.mark.parametrize("suffix", ["'^{2}^{3}", "^{2}'_{x}", "^{2}'", "'_{x}'"])
def test_a_double_superscript_is_refused(suffix):
    # TeX's double superscript: primes after a ^, or a second run of them
    with pytest.raises(FormulaError, match="^A matrix takes one _ and one \\^ at most\\.$"):
        render_formula(env("pmatrix", BODY, suffix=suffix))


def test_a_script_after_the_matrix_scripts_stays_in_the_suffix():
    _, pieces = F._compose(F._clean(env("pmatrix", BODY, suffix="^{2} f'")))
    assert [p.text for p in pieces if p.role == "suffix"] == ["f'"]


def test_a_script_takes_one_character_and_the_rest_stays_the_suffix():
    _, pieces = F._compose(F._clean(env("pmatrix", BODY, suffix="^-1 _{n} + y^2")))
    assert [p.text for p in pieces if p.role == "delimiters"][0].endswith(r"\right)^{-}")
    assert [p.text for p in pieces if p.role == "suffix"] == ["1 _{n} + y^2"]
    _, pieces = F._compose(F._clean(env("pmatrix", BODY, suffix="^{-1} _n + y^2")))
    assert [p.text for p in pieces if p.role == "delimiters"][0].endswith(r"\right)_{n}^{-1}")
    assert [p.text for p in pieces if p.role == "suffix"] == ["+ y^2"]


@pytest.mark.parametrize("kind", ["pmatrix", "Vmatrix", "matrix"])
def test_the_deck_form_with_a_script_is_the_named_matrix(kind):
    left, right = {"pmatrix": ("(", ")"), "Vmatrix": (r"\|", r"\|"), "matrix": (".", ".")}[kind]
    assert render_formula(deck(left, right, BODY, suffix="^{T}")) == render_formula(env(kind, BODY, suffix="^{T}"))


@pytest.mark.parametrize("kind", ["matrix", "pmatrix", "Vmatrix"])
@pytest.mark.parametrize("scripts", ["^{T}", "_{x=0}", "_{0}^{-1}"])
def test_the_suffix_starts_a_thin_space_after_the_scripted_piece(kind, scripts):
    layout, pieces = F._compose(F._clean(env(kind, BODY, suffix=scripts + " g")))
    piece = next(p for p in pieces if p.role == "delimiters" and p.text.endswith(scripts))
    suffix = next(p for p in pieces if p.role == "suffix")
    assert suffix.x == pytest.approx(piece.x + _measure(piece.text)[0] + 0.17 * EM)
    if kind == "matrix":  # no delimiter: the script follows the block itself, with no delimiter gap
        assert 0 <= piece.x + F._glyphs(piece.text)[0][0] - layout.block[1] < 0.1 * EM


def column_runs(mask):
    """(first, end) of every run of inked columns."""
    edges = np.diff(np.concatenate(([0], mask.any(axis=0).astype(int), [0])))
    return list(zip(np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0]))


def block_parts(tex):
    """(ink, ink left of the cells' block, ink right of it, the cells' (top, bottom) of ink) from the picture."""
    layout, pieces = F._compose(F._clean(tex))
    with rc_context({"mathtext.fontset": "cm"}):
        x0 = crop_of(F._figure(pieces), pieces).x0 * F.DPI
    ink = rgba(render_formula(tex))[:, :, 3] > 32
    left, right = ink.copy(), ink.copy()
    left[:, max(int(layout.block[0] * PX - x0), 0):] = False
    right[:, :int(layout.block[1] * PX - x0) + 1] = False
    middle = ink & ~left & ~right
    return ink, left, right, (bounds(middle)[1], bounds(middle)[3])


SCRIPTED = {  # (the matrix with {rows} and {s} for the scripts, runs of ink the closing side has)
    "pmatrix": (lambda rows, s: env("pmatrix", rows, suffix=s), 1),
    "bmatrix": (lambda rows, s: env("bmatrix", rows, suffix=s), 1),
    "bar-dot": (lambda rows, s: deck(r"\|", ".", rows, suffix=s), 0),
    "braced": (lambda rows, s: braced(env("matrix", rows), after=s), 0),
}


@pytest.mark.parametrize("suffix", ["", " g"])
@pytest.mark.parametrize("mark,script", [("^", "T"), ("_", "0")])
@pytest.mark.parametrize("n", [2, 8])
@pytest.mark.parametrize("form", SCRIPTED)
def test_a_script_sits_at_its_corner_of_the_block(form, n, mark, script, suffix):
    make, closing = SCRIPTED[form]
    tex = make(" \\\\ ".join([UPRIGHT] * n), f"{mark}{{{script}}}{suffix}")
    ink, left, right, span = block_parts(tex)
    for edge in (ink[0], ink[-1], ink[:, 0], ink[:, -1]):
        assert not edge.any()
    runs_ = column_runs(right)
    assert len(runs_) == closing + 1 + bool(suffix), runs_  # delimiter, script, suffix, none touching
    if closing:
        columns = slice(*runs_[0])
        span = (bounds(right[:, columns])[1], bounds(right[:, columns])[3])
    elif left.any():
        span = (bounds(left)[1], bounds(left)[3])
    a, b = runs_[closing]
    box = bounds(right[:, a:b])
    centre, quarter = (box[1] + box[3]) / 2, (span[1] - span[0]) / 4
    if mark == "^":
        assert span[0] <= centre <= span[0] + quarter, (centre, span)
    else:
        assert span[1] - quarter <= centre <= span[1], (centre, span)


@pytest.mark.parametrize("n", [2, 8])
@pytest.mark.parametrize("form", SCRIPTED)
def test_a_subscript_and_a_superscript_take_both_corners(form, n):
    make, closing = SCRIPTED[form]
    ink, _, right, span = block_parts(make(" \\\\ ".join([UPRIGHT] * n), "^{T}_{0}"))
    scripts = right[:, column_runs(right)[closing][0]:]
    middle = (span[0] + span[1]) // 2
    assert scripts[:middle].any() and scripts[middle:].any()
    for edge in (ink[0], ink[-1], ink[:, 0], ink[:, -1]):
        assert not edge.any()


@pytest.mark.parametrize("kind", KINDS)
def test_a_wide_script_at_the_end_is_neither_cut_off_nor_padded(kind):
    for scripts in ("_{x=0}", "^{MMM}", "_{MMM}^{i}"):
        assert max(margins(env(kind, rows_of(2, "H"), suffix=scripts))) <= 0.04 * F.DPI + 4


def test_a_block_too_tall_for_brackets_still_takes_a_script_without_them():
    tex = env("matrix", r" \\ ".join([r"\sum_{i=1}^{n} x_i"] * 8), suffix="^T")
    assert render_formula(tex).startswith(b"\x89PNG")


@pytest.mark.parametrize("scripts", ["^{}", r"_{\,}"])
def test_an_empty_script_still_draws(scripts):
    for kind in ("matrix", "pmatrix"):
        assert render_formula(env(kind, BODY, suffix=scripts)).startswith(b"\x89PNG")


# ---- the two bars of \| --------------------------------------------------------------------------------------

def bar_pairs(tex):
    """For each side of a \\| matrix, (gap, height, height) in pixels of its two bars."""
    ink, left, right, _ = block_parts(tex)
    out = []
    for side in (left, right):
        found = column_runs(side)
        assert len(found) == 2, found
        heights = [bounds(side[:, a:b])[3] - bounds(side[:, a:b])[1] for a, b in found]
        out.append((found[1][0] - found[0][1], *heights))
    return out


def test_the_bars_of_a_norm_stay_as_far_apart_as_in_one_line():
    one_line = column_runs(rgba(F._render(r"\|"))[:, :, 3] > 32)
    natural = one_line[1][0] - one_line[0][1]
    for make in (lambda rows: env("Vmatrix", rows), lambda rows: deck(r"\|", r"\|", rows)):
        measured = [bar_pairs(make(" \\\\ ".join([UPRIGHT] * n))) for n in range(1, 9)]
        gaps = [side[0] for pair in measured for side in pair]
        assert max(gaps) - min(gaps) <= 1, gaps
        assert all(abs(g - natural) <= 1 for g in gaps), (natural, gaps)
        for pair in measured:
            for _, a, b in pair:
                assert abs(a - b) <= 1, pair


@pytest.mark.parametrize("left,right", [(r"\|", "."), (".", r"\|"), (r"\|", ")"), ("(", r"\|")])
@pytest.mark.parametrize("scripts", ["", "^{T}"])
def test_a_norm_bar_on_one_side_only(left, right, scripts):
    ink, l, r, _ = block_parts(deck(left, right, " \\\\ ".join([UPRIGHT] * 4), suffix=scripts))
    for side, mask in ((left, l), (right, r)):
        expected = {r"\|": 2, ".": 0}.get(side, 1)
        if mask is r and scripts:
            expected += 1
        found = column_runs(mask)
        assert len(found) == expected, side
        if mask is r and scripts:  # the script comes after every bar: the bars are tall and the last run is not
            heights = [bounds(mask[:, a:b])[3] - bounds(mask[:, a:b])[1] for a, b in found]
            assert heights[-1] < 0.3 * ink.shape[0] and all(h > 0.6 * ink.shape[0] for h in heights[:-1]), heights
    for edge in (ink[0], ink[-1], ink[:, 0], ink[:, -1]):
        assert not edge.any()


# ---- other spellings, and the array's position option --------------------------------------------------------

@pytest.mark.parametrize("spelling,canonical", [
    (r"\vert", "|"), (r"\lvert", "|"), (r"\rvert", "|"), (r"\Vert", r"\|"), (r"\lVert", r"\|"), (r"\rVert", r"\|"),
    (r"\lbrace", r"\{"), (r"\rbrace", r"\}"), (r"\lbrack", "["), (r"\rbrack", "]")])
def test_each_spelling_of_a_delimiter_draws_as_the_canonical_one(spelling, canonical):
    for left, right, want_left, want_right in ((spelling, ".", canonical, "."), (".", spelling, ".", canonical),
                                               (spelling, spelling, canonical, canonical)):
        assert render_formula(deck(left, right, BODY)) == render_formula(deck(want_left, want_right, BODY))


@pytest.mark.parametrize("option", ["[t]", "[b]", "[c]", " [t] "])
def test_an_array_position_option_is_ignored(option):
    plain = render_formula(env("array", BODY))
    assert render_formula(r"\begin{array}%s{cc} %s \end{array}" % (option, BODY)) == plain


@pytest.mark.parametrize("tex,says", [
    (env("pmatrix", BODY, suffix="^a_b^c"), "A matrix takes one _ and one ^ at most."),
    (env("matrix", BODY, suffix="^a^b"), "A matrix takes one _ and one ^ at most."),
    (env("bmatrix", BODY, suffix="_{a} _{b}"), "A matrix takes one _ and one ^ at most."),
    (braced(env("aligned", "a &= b")), "Can't draw this formula: "),
    (braced(env("cases", "a & b")), "Can't draw this formula: "),
    (braced(braced(env("matrix", BODY))), "Can't draw this formula: "),
    (braced(braced(env("pmatrix", BODY)), after="^{T}"), "Can't draw this formula: "),
    (braced(braced(deck("(", ")", BODY))), "Can't draw this formula: "),
    (braced(deck("(", ")", BODY, kind="matrix") + " x"), "Can't draw this formula: "),
    (r"\left( {\begin{matrix} a \end{matrix}} \right)", "can't reach around an environment"),
    (braced(r"\left( \begin{pmatrix} a \end{pmatrix} \right)"), "can't reach around an environment"),
    (env("pmatrix", BODY, suffix="^"), "Can't draw this formula: "),
    (env("pmatrix", r" \\ ".join([r"\sum_{i=1}^{n} x_i"] * 8), suffix="^T"), "brackets can't reach"),
])
def test_what_is_still_refused(tex, says):
    with pytest.raises(FormulaError) as e:
        render_formula(tex)
    assert says in str(e.value)


@pytest.mark.parametrize("scripts", ["^{T}", "_{0}"])
@pytest.mark.parametrize("n", [1, 2, 4, 8])
def test_a_script_sits_as_far_from_the_outer_bar_as_from_a_single_bar(n, scripts):
    def clearance(kind):
        right = block_parts(env(kind, " \\\\ ".join([UPRIGHT] * n), suffix=scripts))[2]
        found = column_runs(right)
        return found[-1][0] - found[-2][1]

    assert clearance("Vmatrix") == pytest.approx(clearance("vmatrix"), abs=2)


@pytest.mark.parametrize("unbraced,with_braces", [
    (r"^\mathrm{T}", r"^{\mathrm{T}}"), (r"^\text{T}", r"^{\text{T}}"), (r"_\frac{1}{2}", r"_{\frac{1}{2}}"),
    (r"_\frac {1} {2}", r"_{\frac{1}{2}}"), (r"^\sqrt[3]{x}", r"^{\sqrt[3]{x}}"),
    (r"^\sqrt [3] {x}", r"^{\sqrt[3]{x}}"), (r"^\sqrt{x}", r"^{\sqrt{x}}"), (r"^\top {y}", r"^{\top} {y}"), (r"^\top{y}", r"^{\top}{y}"),
])
def test_a_command_in_an_unbraced_script_takes_its_arguments(unbraced, with_braces):
    def picture_or_refusal(tex):
        try:
            return render_formula(tex)
        except FormulaError as e:
            return str(e)

    matrix = braced(deck("(", ")", BODY))
    assert picture_or_refusal(matrix + unbraced) == render_formula(matrix + with_braces)


def test_a_command_without_arguments_leaves_the_next_group_in_the_suffix():
    _, pieces = F._compose(F._clean(env("pmatrix", BODY, suffix=r"^\top {y}")))
    assert [p.text for p in pieces if p.role == "suffix"] == ["{y}"]


@pytest.mark.parametrize("suffix", [r"^\frac{1}", r"^\frac{1}{2", r"^\mathrm"])
def test_a_script_command_short_of_an_argument_is_refused(suffix):
    with pytest.raises(FormulaError):
        render_formula(env("pmatrix", BODY, suffix=suffix))
