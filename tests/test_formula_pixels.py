"""What is drawn: aligned and cases checked on the picture's pixels, not on the layout's numbers."""
import io

import numpy as np
import pytest
from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from PIL import Image

from src.publishing import formula as F
from src.publishing.formula import FormulaError, render_formula

PX = F.DPI / 72  # pixels per point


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


def env(kind, body, prefix="", suffix=""):
    return " ".join(s for s in (prefix, f"\\begin{{{kind}}} {body} \\end{{{kind}}}", suffix) if s)


# ---- nothing is cut off --------------------------------------------------------------------------------------

def rows_of(kind, n, cell):
    one = f"{cell} &= b" if kind == "aligned" else f"{cell} & x"
    return r" \\ ".join([one] * n)


@pytest.mark.parametrize("prefix,suffix,cell", [
    ("", "", "a"),
    ("f(x) =", "", "a_p"),
    ("", r"\quad (1)", "a"),
    ("f(x) =", "g", r"\frac{\frac{a}{b}}{c}"),
    ("", "", r"\sum_{i=1}^{n}"),
])
@pytest.mark.parametrize("n", range(1, 7))
@pytest.mark.parametrize("kind", ["aligned", "cases"])
def test_no_ink_touches_the_edge(kind, n, prefix, suffix, cell):
    a = rgba(render_formula(env(kind, rows_of(kind, n, cell), prefix, suffix)))[:, :, 3]
    assert a.any()
    for edge in (a[0], a[-1], a[:, 0], a[:, -1]):
        assert not edge.any()


# ---- every piece is drawn where _layout puts it --------------------------------------------------------------

# cells of clearly different widths and depths, so a moved, swapped or resized piece leaves its box
ALIGNED = env("aligned", r"MMMMMM &= HH \\ HHH &= MMMM + p_p \\ H &= HHHHH_p", "EEEE = H", "HHH")
CASES = env("cases", r"HHHH_p & MM \\ MM & HHHHHH_p \\ H & M", "EEE = H", "HHHHH")


def drawn(tex):
    """The picture's alpha, the layout, and for each piece its box and the ink in it, in pixels."""
    layout, pieces = F._compose(F._clean(tex))
    with rc_context({"mathtext.fontset": "cm"}):
        fig = F._figure(pieces)
        fig.dpi = F.DPI
        # the box savefig crops to: its corner is the picture's bottom left
        crop = fig.get_tightbbox(FigureCanvasAgg(fig).get_renderer()).padded(0.04)
    a = rgba(render_formula(tex))[:, :, 3]
    height, width = a.shape
    assert abs(width - crop.width * F.DPI) <= 1 and abs(height - crop.height * F.DPI) <= 1
    x0, y0 = crop.x0 * F.DPI, crop.y0 * F.DPI
    out, inside = [], np.zeros(a.shape, bool)
    for p in pieces:
        w, h, d = p.size
        box = (p.x * PX - x0, height - ((p.y + h) * PX - y0), (p.x + w) * PX - x0, height - ((p.y - d) * PX - y0))
        pad = 2.5 * PX
        area = (slice(max(int(box[1] - pad), 0), int(box[3] + pad) + 1),
                slice(max(int(box[0] - pad), 0), int(box[2] + pad) + 1))
        inside[area] = True
        mask = np.zeros(a.shape, bool)
        mask[area] = a[area] > 32
        assert mask.any(), f"nothing drawn where the {p.role} {p.row},{p.col} belongs"
        out.append((p, box, bounds(mask)))
    assert not (a[~inside] > 32).any(), "ink outside every piece's box"
    return layout, out, height, y0


@pytest.mark.parametrize("tex,count", [(ALIGNED, 8), (CASES, 9)])
def test_each_piece_fills_its_box(tex, count):
    _, pieces, _, _ = drawn(tex)
    assert len(pieces) == count
    for p, box, ink in pieces:
        if p.role != "brace":  # the brace's width includes its invisible contents
            assert ink == pytest.approx(box, abs=3.5 * PX), (p.role, p.row, p.col)


@pytest.mark.parametrize("tex", [ALIGNED, CASES])
def test_rows_run_downwards_and_the_prefix_and_suffix_flank_the_block(tex):
    _, pieces, _, _ = drawn(tex)
    cells = [(p, ink) for p, _, ink in pieces if p.role == "cell"]
    rows = [[ink for p, ink in cells if p.row == i] for i in range(3)]
    for above, below in zip(rows, rows[1:]):
        assert max(i[3] for i in above) < min(i[1] for i in below)
    ink = {p.role: ink for p, _, ink in pieces if p.role != "cell"}
    left = [i for _, i in cells] + ([ink["brace"]] if "brace" in ink else [])
    assert ink["prefix"][2] < min(i[0] for i in left)
    assert ink["suffix"][0] > max(i[2] for _, i in cells)


@pytest.mark.parametrize("tex", [
    CASES,
    env("cases", r"HH & M \\ HH & M"),
    env("cases", r" \\ ".join([r"\frac{a}{b} & x"] * 5)),
])
def test_the_brace_covers_the_block_and_is_centred_on_it(tex):
    layout, pieces, height, y0 = drawn(tex)
    brace = next(ink for p, _, ink in pieces if p.role == "brace")
    cells = [ink for p, _, ink in pieces if p.role == "cell"]
    tol = 3 * PX
    assert brace[1] <= min(i[1] for i in cells) + tol and brace[3] >= max(i[3] for i in cells) - tol
    assert (brace[1] + brace[3]) / 2 == pytest.approx(height - (layout.centre * PX - y0), abs=4 * PX)
    assert brace[2] < min(i[0] for i in cells)


# ---- colour and size, against the one-line render ------------------------------------------------------------

def solid_colours(png):
    a = rgba(png)
    return {tuple(c) for c in a[a[:, :, 3] == 255][:, :3]}


def test_cells_are_drawn_in_the_colour_of_a_one_line_formula():
    one = solid_colours(F._render("MMMM"))
    assert one and solid_colours(render_formula(env("aligned", "MMMM"))) == one
    assert solid_colours(render_formula(env("cases", "MMMM & H"))) == one


def test_a_cell_is_drawn_at_the_size_of_a_one_line_formula():
    one, cell = cropped("H_p MM"), cropped(env("aligned", "H_p MM"))
    assert abs(one.shape[0] - cell.shape[0]) <= 1 and abs(one.shape[1] - cell.shape[1]) <= 1


# ---- spellings are rewritten and tightened in cells and in the prefix ----------------------------------------

@pytest.mark.parametrize("typed,meant", [
    (r"x^ {10}", r"x^{10}"),
    (r"x^\color{red} 2", r"x^{2}"),  # \color and its group are dropped, then the space after ^
    (r"a \le b", r"a \leq b"),
])
@pytest.mark.parametrize("place", [
    lambda s: env("aligned", s),
    lambda s: env("cases", f"{s} & H"),
    lambda s: env("aligned", "H", prefix=s),
    lambda s: env("aligned", "H", suffix=s),
], ids=["aligned-cell", "cases-cell", "prefix", "suffix"])
def test_a_spelling_draws_what_it_means(place, typed, meant):
    assert np.array_equal(rgba(render_formula(place(typed))), rgba(render_formula(place(meant))))


def test_a_block_too_tall_for_the_brace_is_refused_by_name():
    with pytest.raises(FormulaError) as e:
        render_formula(env("cases", r" \\ ".join([r"\sum_{i=1}^{n} x_i & x"] * 8)))
    assert str(e.value) == "The cases brace can't reach this tall a block; use fewer or shorter rows."


# ---- a bracket after \\ is an option only when it holds a length ---------------------------------------------

@pytest.mark.parametrize("brk", [r"\\", r"\\*"])
def test_a_bracket_without_a_length_starts_the_next_row(brk):
    tex = env("cases", f"0 & x<0 {brk}[0,1] & x>0")
    assert F._split_environment(tex)[2] == [["0", "x<0"], ["[0,1]", "x>0"]]
    _, pieces, _, _ = drawn(tex)
    assert [p.text for p, _, _ in pieces if p.role == "cell" and p.row == 1] == ["[0,1]", "x>0"]


@pytest.mark.parametrize("brk", [
    r"\\[4pt]", r"\\*[-2 mm]", r"\\[\jot]", r"\\[ \baselineskip ]", r"\\[+.5em]", r"\\[1.ex]"])
def test_a_bracket_with_a_length_is_an_option(brk):
    rows = F._split_environment(env("aligned", f"a &= b {brk} c &= d"))[2]
    assert rows == [["a", "= b"], ["c", "= d"]]


@pytest.mark.parametrize("bracket", ["[a]", "[4]", "[pt]", r"[\alpha]", "[4pt, 1]"])
def test_other_brackets_are_kept(bracket):
    assert F._split_environment(env("aligned", rf"a \\{bracket} c"))[2] == [["a"], [f"{bracket} c"]]


# ---- a control space at the end of a piece -------------------------------------------------------------------

@pytest.mark.parametrize("tex", [
    env("cases", r"0,\ & x<0 \\ 1 & x \ge 0"),
    env("cases", r"0 & x<0 \\ 1 & x \ge 0\ "),
    env("aligned", r"a\ \\ b\ "),
    env("aligned", "a", prefix=r"f =\ "),
    env("aligned", "a", suffix="g\\ \n"),
    r"$" + env("aligned", "a", suffix="g\\ ") + r" $",
])
def test_a_trailing_control_space_draws(tex):
    assert render_formula(tex).startswith(b"\x89PNG")


@pytest.mark.parametrize("typed", ["x\\ ", "  x\\   ", "$x\\ $", "\\(x\\ \\)", "x\\\n"])
def test_a_one_line_trailing_control_space_draws_x_and_no_dollar(typed):
    assert F._clean(typed) == "x\\ "
    assert np.array_equal(cropped(typed), cropped("x"))


# ---- an environment with nothing in it, and a leading binary operator ----------------------------------------

@pytest.mark.parametrize("kind,body", [
    ("aligned", " & "), ("aligned", r" & \\ & "), ("cases", ""), ("cases", r" & \\ ")])
def test_an_environment_with_no_content_is_empty(kind, body):
    with pytest.raises(FormulaError) as e:
        render_formula(env(kind, body, prefix="f ="))
    assert str(e.value) == f"The {kind} environment is empty."


def widest_gaps(a):
    """Widths of the runs of blank columns between the ink, left to right."""
    xs = np.nonzero(a.any(axis=0))[0]
    return [b - c - 1 for c, b in zip(xs, xs[1:]) if b - c > 1]


@pytest.mark.parametrize("op", ["+", "-", r"\pm", r"\times"])
def test_a_binary_operator_starting_a_right_hand_cell_is_spaced(op):
    tight = widest_gaps(cropped(f"{op} d"))[-1]
    spaced = widest_gaps(cropped(env("aligned", f"a &{op} d")))[-1]
    assert spaced >= tight + 4 * PX


def test_only_a_right_hand_aligned_cell_gets_the_binary_spacing():
    pieces = F._compose(env("aligned", r"+a &-b & -c &= d \\ &\cdots"))[1]
    assert [p.text for p in sorted(pieces, key=lambda p: (p.row, p.col))] == ["+a", "{}-b", "-c", "= d", "", r"\cdots"]
    assert [p.text for p in F._compose(env("cases", "-a & -b"))[1]][:2] == ["-a", "-b"]
