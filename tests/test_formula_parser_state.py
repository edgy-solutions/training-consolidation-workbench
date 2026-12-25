"""A refused formula leaves nothing behind: the next one draws as it would in a fresh process.

matplotlib keeps one mathtext parser for the whole process. A parse that fails after an operator with a script
(\\log_) used to leave a flag set, and the next formula drawn gained a thin space after its first script.
"""
from concurrent.futures import ThreadPoolExecutor

import pytest
from matplotlib.mathtext import MathTextParser

from src.publishing import formula as F
from src.publishing.formula import FormulaError, render_formula

REFUSED = [r"\log_", r"\operatorname{f}^", r"\sin_", r"\max^", r"\lim_{x\to 0} _ a", r"\log_{"]
DRAWN = [r"x^2+1", r"\sum_i x_i", r"\int_0^1 f", r"a_{n+1} = a_n + d"]
ENVIRONMENT = r"\begin{aligned} x^2 &= y_1 \\ z &= y + 1 \end{aligned}"  # its first cell has a script


def _clear():
    F._render.cache_clear()
    F._render_environment.cache_clear()
    F._measure.cache_clear()


def _fresh(tex):
    _clear()
    return render_formula(tex)


@pytest.mark.parametrize("bad", REFUSED)
@pytest.mark.parametrize("good", DRAWN + [ENVIRONMENT])
def test_a_refused_formula_does_not_change_the_next_picture(bad, good):
    before = _fresh(good)
    with pytest.raises(FormulaError):
        render_formula(bad)
    assert _fresh(good) == before


# One cell and nothing else, so the cell's own script sets the picture's size; see the next test.
SCRIPT_ONLY = [r"\begin{aligned} x^2 \end{aligned}", r"\begin{cases} x^2 \end{cases}"]


@pytest.mark.parametrize("bad", REFUSED)
@pytest.mark.parametrize("good", SCRIPT_ONLY)
def test_a_refused_formula_does_not_change_the_next_environment(bad, good):
    # _measure's cache is left filled, so the environment's own drawing is the first parse after the refused one:
    # only the reset in _render_environment keeps the flag out of it.
    _clear()
    before = render_formula(good)
    F._render_environment.cache_clear()
    with pytest.raises(FormulaError):
        render_formula(bad)
    assert render_formula(good) == before


MATRIX = r"\begin{pmatrix} \log_2 x & b \\ c & d \end{pmatrix}^{T}"  # its first cell has a script after an operator


@pytest.mark.parametrize("bad", REFUSED)
def test_a_refused_formula_does_not_change_the_next_matrix(bad):
    # with _measure's cache left filled, the matrix's delimiters (_glyphs) are the first parse after the refused one
    _clear()
    before = render_formula(MATRIX)
    F._render_environment.cache_clear()
    with pytest.raises(FormulaError):
        render_formula(bad)
    assert render_formula(MATRIX) == before


@pytest.mark.parametrize("bad", REFUSED)
def test_a_refused_formula_does_not_change_the_next_measure(bad):
    F._measure.cache_clear()
    before = F._measure("x^2+1")
    with pytest.raises(FormulaError):
        render_formula(bad)
    F._measure.cache_clear()
    assert F._measure("x^2+1") == before


def test_the_flag_cleared_is_still_matplotlibs():
    # _fresh_parser sets a private attribute; if a matplotlib upgrade renames it, this fails rather than the fix
    # quietly doing nothing.
    render_formula("x^2")
    assert MathTextParser._parser is not None
    assert hasattr(MathTextParser._parser, "_needs_space_after_subsuper")


def _many():
    out = []
    for n in range(100):
        out += [rf"\log_2 y+{n}", rf"\sin^2 x+{n}", rf"x^2+{n}", rf"\frac{{a}}{{b}}+{n}",
                rf"\begin{{aligned}} \log_2 x &= {n} \end{{aligned}}", r"\log_",
                rf"\begin{{pmatrix}} \log_2 x & {n} \end{{pmatrix}}^{{T}}"]  # its delimiters parse in _glyphs
    return out


def _draw(tex):
    try:
        return render_formula(tex)
    except FormulaError as e:
        return f"refused: {e}"


def test_formulas_drawn_on_eight_threads_match_those_drawn_on_one():
    # The PNG route runs on a thread pool and matplotlib has one parser: without the lock, one request's reset takes
    # the thin space out of another's \log_2 y, and valid formulas are refused while another parse is under way.
    formulas = _many()
    _clear()
    alone = [_draw(t) for t in formulas]
    _clear()
    with ThreadPoolExecutor(8) as pool:
        together = list(pool.map(_draw, formulas))
    assert [t for t, a, b in zip(formulas, alone, together) if a != b] == []
