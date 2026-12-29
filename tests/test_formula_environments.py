"""aligned and cases are laid out cell by cell: the layout by numbers, then the real path end to end."""
import io
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from src.publishing import formula as F
from src.publishing.formula import (
    FONT_SIZE, FormulaError, _brace, _layout, _measure, _row_baselines, formula_link, render_formula,
    render_stack, with_formulas)
from src.workbench import main

EM = float(FONT_SIZE)


def cell(w, h=20.0, d=6.0):
    return (w, h, d)


EMPTY = (0.0, 0.0, 0.0)


def placed(layout, row, col):
    return next(p for p in layout.pieces if p.role == "cell" and p.row == row and p.col == col)


# ---- _layout, with made-up metrics ---------------------------------------------------------------------------

ALIGNED = [[cell(10), cell(50)], [cell(30), cell(20)], [cell(5), cell(80)]]


def test_aligned_rows_share_one_alignment_point_per_pair():
    lay = _layout("aligned", ALIGNED, None, None)
    points = {placed(lay, i, 1).x for i in range(3)}
    assert len(points) == 1 and points == {30.0}


def test_aligned_right_cell_ends_where_the_left_cell_begins():
    lay = _layout("aligned", ALIGNED, None, None)
    for i, row in enumerate(ALIGNED):
        assert placed(lay, i, 0).x + row[0][0] == pytest.approx(placed(lay, i, 1).x)


def test_aligned_pairs_are_two_em_apart():
    rows = [[cell(10), cell(50), cell(7), cell(9)], [cell(30), cell(20), cell(3), cell(40)]]
    lay = _layout("aligned", rows, None, None)
    end_of_first = placed(lay, 0, 1).x + 50  # the widest left cell of pair 0
    widest_right = 7
    assert placed(lay, 0, 2).x + widest_right == pytest.approx(end_of_first + 2 * EM + widest_right)
    # the second pair's alignment point is the first pair's end plus 2 em plus its widest right cell
    assert placed(lay, 0, 3).x == pytest.approx(30 + 50 + 2 * EM + 7)
    assert placed(lay, 1, 3).x == placed(lay, 0, 3).x


def test_an_empty_cell_takes_no_width():
    rows = [[EMPTY, cell(40)], [cell(0.0), cell(40)]]
    lay = _layout("aligned", rows, None, None)
    assert placed(lay, 0, 1).x == 0.0 and placed(lay, 1, 1).x == 0.0
    # the same for cases: an empty first column puts the second one at the gap alone
    lay = _layout("cases", [[EMPTY, cell(40)]], None, None)
    assert placed(lay, 0, 1).x == pytest.approx(EM)


CASES = [[cell(40), cell(60)], [cell(25), cell(10)], [cell(70)]]


def test_cases_columns_are_left_aligned_one_em_apart():
    lay = _layout("cases", CASES, None, None, brace=(12.0, 40.0, 10.0))
    assert len({placed(lay, i, 0).x for i in range(3)}) == 1
    assert placed(lay, 0, 1).x == placed(lay, 1, 1).x
    assert placed(lay, 0, 1).x - placed(lay, 0, 0).x == pytest.approx(70 + EM)  # widest first cell + 1 em


def test_cases_brace_sits_left_of_the_block_with_a_fifth_of_an_em():
    brace = (12.0, 40.0, 10.0)
    lay = _layout("cases", CASES, None, None, brace=brace)
    assert lay.brace[0] == 0.0
    assert placed(lay, 0, 0).x - (lay.brace[0] + brace[0]) == pytest.approx(0.2 * EM)


def test_prefix_and_suffix_sit_on_the_baseline_a_thin_space_from_the_block():
    lay = _layout("aligned", ALIGNED, cell(100), cell(60))
    pre = next(p for p in lay.pieces if p.role == "prefix")
    suf = next(p for p in lay.pieces if p.role == "suffix")
    assert (pre.x, pre.y, suf.y) == (0.0, 0.0, 0.0)
    assert placed(lay, 0, 0).x + 10 == pytest.approx(100 + 0.17 * EM + 30)  # right cell 10 wide, widest right cell 30
    assert suf.x == pytest.approx(placed(lay, 0, 1).x + 80 + 0.17 * EM)


@pytest.mark.parametrize("depth_above,height_below,pitch", [
    (6.0, 20.0, 1.2 * EM),  # a short row: the 1.2 em floor wins
    (14.0, 22.0, 14.0 + 22.0 + 0.25 * EM),  # a deep row over a tall one: depth + height + 0.25 em wins
])
def test_row_pitch_is_the_larger_of_the_floor_and_the_clearance(depth_above, height_below, pitch):
    rows = [[cell(10, 10, depth_above)], [cell(10, height_below, 2.0)]]
    ys, _, _ = _row_baselines(rows)
    assert ys[0] - ys[1] == pytest.approx(pitch)
    # ... and the clearance depends on the depth above and the height below
    assert max(1.2 * EM, depth_above + height_below + 0.25 * EM) == pytest.approx(pitch)


def test_pitch_uses_the_tallest_and_deepest_cell_of_a_row():
    rows = [[cell(10, 10, 3), cell(10, 10, 15)], [cell(10, 5, 1), cell(10, 22, 1)]]
    ys, _, _ = _row_baselines(rows)
    assert ys[0] - ys[1] == pytest.approx(15 + 22 + 0.25 * EM)


def test_the_block_is_centred_on_the_math_axis():
    for rows in (ALIGNED, [[cell(10, 30, 12)]], [[cell(5)], [cell(5, 40, 20)], [cell(5)], [cell(5)]]):
        lay = _layout("aligned", rows, None, None)
        top = max(lay.rows[i] + max(c[1] for c in rows[i]) for i in range(len(rows)))
        bottom = min(lay.rows[i] - max(c[2] for c in rows[i]) for i in range(len(rows)))
        assert (top + bottom) / 2 == pytest.approx(0.25 * EM)
        assert lay.centre == pytest.approx(0.25 * EM)


# ---- the real path, by numbers -------------------------------------------------------------------------------

ALIGNED_TEX = r"\begin{aligned} a &= b \\ c &= d + e \end{aligned}"
CASES_TEX = r"f(x) = \begin{cases} x & x \ge 0 \\ -x & \text{otherwise} \end{cases}"


def size(png):
    return Image.open(io.BytesIO(png)).size


def cases_rows(n):
    return r"\begin{cases} " + r" \\ ".join(f"x_{i} & x \\ge {i}" for i in range(n)) + r" \end{cases}"


def aligned_rows(n):
    return r"\begin{aligned} " + r" \\ ".join(f"a_{i} &= b_{i}" for i in range(n)) + r" \end{aligned}"


@pytest.mark.parametrize("tex", [
    ALIGNED_TEX,
    "\\begin{aligned}\n a &= b \\\\\n c &= d + e\n\\end{aligned}",
    "\\begin{aligned} a &= b \\\\ \n c &= d + e \\\\ \\end{aligned}",
    r"\begin{aligned} a &= b \\ c &= d + e \\ \end{aligned}",
    CASES_TEX,
    cases_rows(1),
    cases_rows(8),
    r"\begin{aligned} a &= b & c &= d & e &= f & g &= h \\ i &= j & k &= l & m &= n & o &= p \end{aligned}",
    r"\begin{aligned} a \le b &= \tfrac{1}{2} \\ &= x^ {2} \end{aligned}",
    r"\begin{aligned}[t] a &= b \\ c &= d \end{aligned}",
    r"\begin{aligned}[b] a &= b \\ c &= d \end{aligned}",
    r"\begin{aligned}[c] a &= b \\ c &= d \end{aligned}",
    r"y = \begin{aligned} a &= b \end{aligned} \quad (1)",
    r"$$\begin{aligned} a &= b \\ c &= d \end{aligned}$$",
])
def test_these_draw_and_draw_the_same_twice(tex):
    a = render_formula(tex)
    assert a.startswith(b"\x89PNG") and a == render_formula(tex)
    F._render_environment.cache_clear()
    assert a == render_formula(tex)  # not just a cache hit


def test_a_trailing_row_break_and_newlines_change_nothing():
    plain = render_formula(ALIGNED_TEX)
    assert render_formula("\\begin{aligned} a &= b \\\\\n c &= d + e \\\\ \\end{aligned}") == plain
    assert render_formula("\\begin{aligned}\n a &= b\n \\\\ c   &=   d + e\n\\end{aligned}") == plain
    assert render_formula(r"\begin{aligned}[t] a &= b \\ c &= d + e \end{aligned}") == plain


def test_more_rows_make_a_taller_picture_and_a_wider_cell_a_wider_one():
    assert size(render_formula(aligned_rows(3)))[1] > size(render_formula(aligned_rows(2)))[1]
    assert size(render_formula(cases_rows(3)))[1] > size(render_formula(cases_rows(2)))[1]
    narrow = render_formula(r"\begin{aligned} a &= b \\ c &= d \end{aligned}")
    wide = render_formula(r"\begin{aligned} a &= b \\ c &= d + e + f + g \end{aligned}")
    assert size(wide)[0] > size(narrow)[0]


def test_a_cell_mathtext_refuses_gives_the_usual_message():
    with pytest.raises(FormulaError) as e:
        render_formula(r"\begin{aligned} a &= \foo{x} \end{aligned}")
    assert r"Unknown symbol: \foo" in str(e.value) and "line:" not in str(e.value)
    with pytest.raises(FormulaError) as e:
        render_formula(r"\begin{cases} \frac{1}{2 & x \end{cases}")
    assert str(e.value).startswith("Can't draw this formula")


def cases_block(n):
    metrics = [[_measure(f"x_{i}"), _measure(f"x \\geq {i}")] for i in range(n)]
    _, top, bottom = _row_baselines(metrics)
    return top - bottom


@pytest.mark.parametrize("n", range(1, 9))
def test_the_brace_is_as_tall_as_the_block_and_not_much_taller(n):
    block = cases_block(n)
    picked = _brace(block)
    assert picked is not None
    _, (w, h, d) = picked
    assert block <= h + d <= 1.35 * block


def test_a_brace_taller_than_any_construction_is_refused_by_name():
    assert _brace(10_000.0) is None


def test_the_row_limit_is_eight():
    render_formula(aligned_rows(8)), render_formula(cases_rows(8))
    for tex in (aligned_rows(9), cases_rows(9)):
        with pytest.raises(FormulaError) as e:
            render_formula(tex)
        assert "At most 8 rows" in str(e.value) and "has 9" in str(e.value)


def test_the_pair_limit_is_four():
    four = r"\begin{aligned} " + " & ".join(f"a{i}" for i in range(8)) + r" \end{aligned}"
    five = r"\begin{aligned} " + " & ".join(f"a{i}" for i in range(9)) + r" \end{aligned}"
    render_formula(four)
    with pytest.raises(FormulaError) as e:
        render_formula(five)
    assert "At most 4 aligned pairs" in str(e.value)


# ---- what is refused, with the message ----------------------------------------------------------------------

@pytest.mark.parametrize("tex,says", [
    (r"\begin{smallmatrix} a & b \end{smallmatrix}",
     "only the aligned, cases and matrix environments (matrix, pmatrix, bmatrix, Bmatrix, vmatrix, Vmatrix, array) are laid out, not smallmatrix"),
    (r"\begin{gather} a \end{gather}",
     "only the aligned, cases and matrix environments (matrix, pmatrix, bmatrix, Bmatrix, vmatrix, Vmatrix, array) are laid out, not gather"),
    (r"\begin{aligned} a &= b \end{aligned} \begin{cases} c \end{cases}", "One environment per formula"),
    (r"\begin{cases} x & \begin{aligned} a \end{aligned} \end{cases}", "One environment per formula"),
    (r"\begin{aligned} a &= b", "needs its own \\end"),
    (r"a &= b \end{aligned}", "needs its own \\end"),
    (r"\begin{aligned} a &= b \end{cases}", "the names must match"),
    (r"\end{aligned} a \begin{aligned}", "needs its own \\end"),
    ("a \\\\ b", "One line only: insert each line of a multi-line formula as its own formula."),
    (r"x \begin{aligned} a \end{aligned} \\ y", "One line only"),
    (r"x \begin{aligned} a \end{aligned} & y", "An & next to an environment belongs inside it"),
    (r"x & y \begin{aligned} a \end{aligned}", "An & next to an environment belongs inside it"),
    (r"\left( \begin{aligned} a \end{aligned} \right)", "can't reach around an environment"),
    (r"\left( \begin{aligned} a \end{aligned}", "can't reach around an environment"),
    (r"\begin{aligned} a \end{aligned} \right)", "can't reach around an environment"),
    ("a\nb", "One line only"),
    ("x\n\\begin{aligned} a \\end{aligned}", "One line only"),
    ("\\begin{aligned} a \\end{aligned}\ny", "One line only"),
    (r"\begin{aligned}  \end{aligned}", "is empty"),
    (r"\begin{cases} a & b & c \end{cases}", "at most two cells"),
    ("\\begin{aligned} a \\end{aligned} " + "x" * 400, "limit"),
])
def test_what_is_refused_names_the_construct_and_never_echoes_the_formula(tex, says):
    with pytest.raises(FormulaError) as e:
        render_formula(tex)
    assert says in str(e.value)
    assert "Exception" not in str(e.value) and "line:" not in str(e.value)


def test_an_escaped_ampersand_is_not_an_alignment_mark():
    assert F._clean(r"R \& D") == r"R \& D"  # not the stray-& refusal (mathtext decides what it draws)
    assert F._clean(r"\begin{aligned} a \& b &= c \end{aligned}")


def test_a_formula_without_an_environment_is_untouched():
    assert render_formula(r"F_n = \sqrt{K/M}") == F._render(r"F_n = \sqrt{K/M}")


@pytest.mark.parametrize("tex", [r"R & D", r"\text{R & D} = x", r"\mathrm{S&P}_{500}", r"a &= b"])
def test_a_plain_ampersand_in_a_one_line_formula_draws_as_it_did_before_environments(tex):
    png = render_formula(tex)  # these drew before environments were laid out; saved ones must still draw
    assert png == F._render(F._tighten(F._rewrite(tex)))
    assert Image.open(io.BytesIO(png)).getchannel("A").getbbox() is not None


# ---- the route and the export -------------------------------------------------------------------------------

def test_the_route_draws_a_cases_formula_and_names_what_it_refuses():
    client = TestClient(main.app)
    ok = client.get(formula_link(CASES_TEX))
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert ok.content == render_formula(CASES_TEX)
    assert client.get(f"/source/formula.png?tex={quote(CASES_TEX, safe='')}").status_code == 200
    # the editor's check is this same route; the newline may arrive removed
    assert client.get(formula_link(ALIGNED_TEX.replace(" \\\\ ", " \\\\\n "))).status_code == 200
    bad = client.get(formula_link(r"\begin{smallmatrix} a \end{smallmatrix}"))
    assert bad.status_code == 422 and "matrix" in bad.json()["detail"]
    amp = client.get(formula_link("R & D"))
    assert amp.status_code == 200 and amp.content == render_formula("R & D")
    stray = client.get(formula_link(r"x & y \begin{aligned} a \end{aligned}"))
    assert stray.status_code == 422 and "An & next to an environment" in stray.json()["detail"]


def test_the_export_draws_what_the_preview_draws():
    resolve = with_formulas(lambda ref: b"asset")
    assert resolve(formula_link(CASES_TEX)) == render_formula(CASES_TEX)
    assert resolve(formula_link(ALIGNED_TEX)) == render_formula(ALIGNED_TEX)
    assert render_stack([CASES_TEX]) == render_formula(CASES_TEX)
    stacked = render_stack([ALIGNED_TEX, r"x^2"])
    assert stacked.startswith(b"\x89PNG") and size(stacked)[1] > size(render_formula(ALIGNED_TEX))[1]
    assert resolve(formula_link(r"\begin{smallmatrix} a \end{smallmatrix}")) is None


def test_an_empty_cell_draws_nothing_and_has_no_width():
    assert _measure("") == (0.0, 0.0, 0.0)
    empty = size(render_formula(r"\begin{aligned} &= b \end{aligned}"))[0]
    filled = size(render_formula(r"\begin{aligned} \phantom{x} &= b \end{aligned}"))[0]
    assert empty < filled


@pytest.mark.parametrize("kind", ["aligned", "cases"])
@pytest.mark.parametrize("brk", [r"\\*", r"\\[4pt]", r"\\*[2ex]", r"\\ ", r"\\[-1.5em]"])
def test_a_row_break_with_a_star_or_a_dimension_is_a_plain_row_break(kind, brk):
    plain = f"\\begin{{{kind}}} a &= b \\\\ c &= d \\end{{{kind}}}"
    typed = f"\\begin{{{kind}}} a &= b {brk} c &= d \\end{{{kind}}}"
    assert F._split_environment(typed)[2] == F._split_environment(plain)[2]
    assert render_formula(typed) == render_formula(plain)


def test_a_bracket_after_a_space_stays_in_the_next_row():
    rows = F._split_environment(r"\begin{aligned} a &= b \\ [a,b] &= c \end{aligned}")[2]
    assert rows == [["a", "= b"], ["[a,b]", "= c"]]
    assert F._split_environment(r"\begin{aligned} a &= b \\[4pt] c &= d \end{aligned}")[2] == [["a", "= b"], ["c", "= d"]]


@pytest.mark.parametrize("last", [r"\\[4pt]", r"\\*", r"\\*[1em]"])
def test_a_trailing_row_break_with_an_option_is_not_a_row(last):
    rows = F._split_environment(r"\begin{aligned} a &= b " + last + r" \end{aligned}")[2]
    assert rows == [["a", "= b"]]


def test_a_left_without_its_right_never_echoes_the_formula():
    with pytest.raises(FormulaError) as e:
        render_formula(r"\left( \begin{aligned} secretvar \end{aligned} \right)")
    assert "secretvar" not in str(e.value) and "Expected" not in str(e.value)


def test_brackets_inside_the_cells_or_balanced_outside_draw():
    render_formula(r"\left( x \right) \begin{aligned} \left( a \right) &= b \end{aligned}")
