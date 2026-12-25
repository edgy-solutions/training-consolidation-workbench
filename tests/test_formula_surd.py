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


@pytest.mark.parametrize("command,typed", [
    (r"\surd 2", "√2"),
    (r"x \surd y", "x √ y"),
    (r"a^{\surd}", "a^{√}"),
    (r"\text{\surd}", r"\text{√}"),
    (r"\text{a \surd b}", r"\text{a √ b}"),
    (r"\sum_{\substack{\surd i\\j}} x", r"\sum_{\substack{√ i\\j}} x"),  # a \substack row is rewritten too
])
def test_surd_and_the_typed_sign_draw_alike(command, typed):
    assert render_formula(command) == render_formula(typed)


def test_in_a_ce_the_command_draws_and_the_typed_sign_is_refused():
    # \ce refuses a typed character it has no rule for and passes a command on, as with \alpha and α
    assert render_formula(r"\ce{\surd}").startswith(b"\x89PNG")
    with pytest.raises(FormulaError, match=r"\\ce: √ isn't drawn there"):
        render_formula(r"\ce{√}")
