"""\\surd: TeX's radical sign alone, drawn as the character mathtext keeps for its own \\sqrt."""
from pathlib import Path

import pytest
from matplotlib import rc_context
from matplotlib.font_manager import FontProperties
from matplotlib.mathtext import MathTextParser

from src.publishing.formula import FormulaError, _rewrite, formula_link, render_formula, tex_from_ref


def glyphs(tex):
    with rc_context({"mathtext.fontset": "cm"}):
        parsed = MathTextParser("path").parse(f"${_rewrite(tex)}$", dpi=200, prop=FontProperties(size=28))
    return [(Path(font.fname).stem, font.get_glyph_name(index)) for font, _, _, index, _, _ in parsed.glyphs]


@pytest.mark.parametrize("tex,drawn", [
    (r"\surd", "\u221a"),
    (r"\surd 2", "\u221a 2"),
    (r"\surd2", "\u221a2"),
    (r"x \surd y", "x \u221a y"),
    (r"\surd{x}", "\u221a{x}"),
    (r"a^{\surd}", "a^{\u221a}"),
    (r"\frac{\surd 3}{2}", "\\frac{\u221a 3}{2}"),
])
def test_surd_is_the_radical_sign(tex, drawn):
    assert _rewrite(tex) == drawn
    assert render_formula(tex) == render_formula(drawn)


def test_it_draws_the_radical_glyph():
    assert glyphs(r"\surd 2") == [("STIXGeneral", "uni221A"), ("cmr10", "two")]


@pytest.mark.parametrize("tex", [r"\surdx", r"\surds"])
def test_a_longer_word_is_not_surd(tex):
    with pytest.raises(FormulaError):
        render_formula(tex)


def test_sqrt_is_unchanged():
    assert _rewrite(r"\sqrt{2} + \sqrt[3]{x}") == r"\sqrt{2} + \sqrt[3]{x}"


def test_the_stored_link_keeps_surd():
    assert tex_from_ref(formula_link(r"\surd 2")) == r"\surd 2"
