"""A refused formula leaves nothing behind: the next one draws as it would in a fresh process.

matplotlib keeps one mathtext parser for the whole process. A parse that fails after an operator with a script
(\\log_) used to leave a flag set, and the next formula drawn gained a thin space after its first script.
"""
import pytest
from matplotlib.mathtext import MathTextParser

from src.publishing import formula as F
from src.publishing.formula import FormulaError, render_formula

REFUSED = [r"\log_", r"\operatorname{f}^", r"\sin_", r"\max^", r"\lim_{x\to 0} _ a", r"\log_{"]
DRAWN = [r"x^2+1", r"\sum_i x_i", r"\int_0^1 f", r"a_{n+1} = a_n + d"]
ENVIRONMENT = r"\begin{aligned} x^2 &= y_1 \\ z &= y + 1 \end{aligned}"  # its first cell has a script


def _fresh(tex):
    F._render.cache_clear()
    F._render_environment.cache_clear()
    F._measure.cache_clear()
    return render_formula(tex)


@pytest.mark.parametrize("bad", REFUSED)
@pytest.mark.parametrize("good", DRAWN + [ENVIRONMENT])
def test_a_refused_formula_does_not_change_the_next_picture(bad, good):
    before = _fresh(good)
    with pytest.raises(FormulaError):
        render_formula(bad)
    assert _fresh(good) == before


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
