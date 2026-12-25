"""Typed characters that mathtext draws as other glyphs: rewritten to what draws rightly, or refused."""
import re
from pathlib import Path

import pytest
from matplotlib import rc_context
from matplotlib.font_manager import FontProperties
from matplotlib.mathtext import MathTextParser

from src.publishing.formula import (TEXT_CHARACTER, TYPED_CHARACTER, FormulaError, _typed, formula_link,
                                    render_formula, tex_from_ref)

SAME = [
    ("x ± 5", r"x \pm 5"),
    ("x±y", r"x\pm y"),
    ("5 µm", r"5 \mu m"),
    ("5 µ\u00adm", r"5 \mu m"),
    ("20°C", r"20^{\circ}C"),
    ("°C", r"{}^{\circ}C"),
    ("T = °C", r"T = {}^{\circ}C"),
    ("x °", r"x ^{\circ}"),
    ("(x)°", r"(x)^{\circ}"),
    ("[x]°", r"[x]^{\circ}"),
    ("{x}°", r"{x}^{\circ}"),
    ("E = mc²", r"E = mc^{2}"),
    ("m³", r"m^{3}"),
    ("s⁻¹", r"s^{-1}"),
    ("x⁰⁴⁵⁶⁷⁸⁹", r"x^{0456789}"),
    ("x⁽ⁿ⁺ⁱ⁼⁾", r"x^{(n+i=)}"),
    ("x₁₂", r"x_{12}"),
    ("x₀₃₄₅₆₇₈₉", r"x_{03456789}"),
    ("x₍₊₋₌₎", r"x_{(+-=)}"),
    ("xₐₑₒₓₕₖₗₘₙₚₛₜ", r"x_{aeoxhklmnpst}"),
    ("xₔ", "x_{\u0259}"),
    ("x₁²", r"x_{1}^{2}"),
    ("x^²", r"x^{2}"),  # the sign is typed already: the character is its argument
    ("x_₁₂", r"x_{12}"),
    ("x^ ³", r"x^{3}"),
    ("90^°", r"90^{\circ}"),
    ("m²°", r"m^{2}{}^{\circ}"),  # a second superscript, not a double one
    ("x^{2}°", r"x^{2}{}^{\circ}"),
    ("x_{1}₂", r"x_{1}{}_{2}"),
    ("x^2²", r"x^2{}^{2}"),  # after a one-character script, a command script, a script with a space
    ("x^\\alpha²", r"x^\alpha{}^{2}"),
    ("x^ 2²", r"x^2{}^{2}"),
    ("x^{²}", r"x^{2}"),  # a group the same sign just opened: raised once, not twice
    ("x^ {²³}", r"x^{23}"),
    ("s^{⁻¹}", r"s^{-1}"),
    ("x_{₁}", r"x_{1}"),
    ("x_ {₁₂}", r"x_{12}"),
    (r"\sqrt[³]{x}", r"\sqrt[3]{x}"),
    ("N∙m", r"N\cdot m"),  # U+2219, the bullet operator: cm draws kappa
    (r"\mathrm{N∙m}", r"\mathrm{N\cdot m}"),
    ("a\u2028b", "a b"),  # separators are spaces, as before
    ("a\u3000b", "a b"),
    ("\\text{a\u3000b}", r"\text{a b}"),
    ("½", r"\frac{1}{2}"),
    ("¼", r"\frac{1}{4}"),
    ("¾", r"\frac{3}{4}"),
    ("£5", r"\sterling 5"),
    ("¢x", r"\cent x"),
    ("¥x", r"\yen x"),
    ("©x", r"\copyright x"),
    ("®x", r"\circledR x"),
    ("§x", r"\S x"),
    ("¶x", r"\P x"),
    ("À", r"\grave{A}"),
    ("Á", r"\acute{A}"),
    ("Â", r"\hat{A}"),
    ("Ã", r"\tilde{A}"),
    ("Ä", r"\ddot{A}"),
    ("a\u00a0b", r"a b"),
    ("5\u202fm", r"5\,m"),
    ("5\u2002m\u200an", r"5\,m\,n"),
    ("a\u00adb\u200bc", r"abc"),
    (r"\text{5 µm}", "\\text{5 \u03bcm}"),
    ("\\text{a\u00a0b}", r"\text{a b}"),
    ("\\text{a\u202fb}", r"\text{a b}"),
    ("\\text {a\u00adb\u200bc}", r"\text{abc}"),
    (r"\text{a}°", r"\text{a}^{\circ}"),
    (r"\textcolor{red}{±}", r"\pm"),
]


@pytest.mark.parametrize("typed,latex", SAME)
def test_a_typed_character_draws_as_its_latex(typed, latex):
    assert render_formula(typed) == render_formula(latex)


@pytest.mark.parametrize("typed,latex", [
    (r"\begin{aligned} x &= 5 ± 1 \end{aligned}", r"\begin{aligned} x &= 5 \pm 1 \end{aligned}"),
    (r"\begin{aligned} x &= 5 \\ &± 1 \end{aligned}", r"\begin{aligned} x &= 5 \\ &\pm 1 \end{aligned}"),
    (r"\begin{aligned} T &= 20° \\ d &= 5 µm \end{aligned}",
     r"\begin{aligned} T &= 20^{\circ} \\ d &= 5 \mu m \end{aligned}"),
    (r"\begin{aligned} E &= mc² \\ y &= x₁₂ + ½ \end{aligned}",
     r"\begin{aligned} E &= mc^{2} \\ y &= x_{12} + \frac{1}{2} \end{aligned}"),
    (r"T° = \begin{cases} Ä & \text{if µ} \\ £ & s⁻¹ \end{cases}",
     "T^{\\circ} = \\begin{cases} \\ddot{A} & \\text{if \u03bc} \\\\ \\sterling & s^{-1} \\end{cases}"),
])
def test_rewrites_reach_environment_cells(typed, latex):
    assert render_formula(typed) == render_formula(latex)


def _glyphs(tex):
    with rc_context({"mathtext.fontset": "cm"}):
        parsed = MathTextParser("path").parse(f"${_typed(tex)}$", dpi=200, prop=FontProperties(size=28))
    return [(Path(font.fname).stem, font.get_glyph_name(index)) for font, _, _, index, _, _ in parsed.glyphs]


@pytest.mark.parametrize("typed,glyph", [
    ("±", ("cmsy10", "plusminus")),
    ("µ", ("cmmi10", "mu")),
    ("£", ("STIXGeneral", "sterling")),
    ("¢", ("STIXGeneral", "cent")),
    ("¥", ("STIXGeneral", "yen")),
    ("©", ("STIXGeneral", "copyright")),
    ("®", ("STIXGeneral", "registered")),
    ("§", ("cmsy10", "section")),
    ("¶", ("cmsy10", "paragraph")),
    (r"\text{µ}", ("STIXGeneral", "uni03BC")),
])
def test_the_rewrite_draws_the_right_glyph(typed, glyph):
    assert _glyphs(typed) == [glyph]


@pytest.mark.parametrize("c", list("±°²¹½£Ä¡¤¿₁ⁿ∙😀中"))
def test_text_refuses_what_it_cannot_rewrite(c):
    with pytest.raises(FormulaError, match=re.escape(TEXT_CHARACTER.format(c))):
        render_formula(r"\text{%s}" % c)


@pytest.mark.parametrize("c", list("¡¤¦¨ª¯´¸º»¿") + ["😀", "中", "\u2072", "\ufeff"])
def test_a_character_with_no_right_glyph_is_refused(c):
    for tex in (f"x {c} y", r"\begin{aligned} x &= %s \end{aligned}" % c):
        with pytest.raises(FormulaError, match=re.escape(TYPED_CHARACTER.format(c))):
            render_formula(tex)


@pytest.mark.parametrize("typed", [r"\±", r"\begin{aligned} x \± y \end{aligned}"])
def test_a_backslash_before_a_character_makes_no_row_break(typed):
    assert "\\\\" not in _typed(typed)
    with pytest.raises(FormulaError, match="Can't draw this formula"):
        render_formula(typed)


def test_characters_that_drew_rightly_are_unchanged():
    # Left as typed, so everything after _typed sees what it saw before, and draws what it drew.
    for c in "éüñÅ×÷·¬«−≤≥→∞∑αΩℝ":
        for tex in (f"x {c} y", r"\text{a %s b}" % c, r"\begin{aligned} x &= %s \end{aligned}" % c):
            assert _typed(tex) == tex
            render_formula(tex)


def test_the_stored_link_keeps_the_typed_character():
    typed = "x ± 5 µm²"
    assert tex_from_ref(formula_link(typed)) == typed


@pytest.mark.parametrize("typed,source", [
    ("20°", r"20^{\circ}"),
    ("x °", r"x ^{\circ}"),
    ("(x)°", r"(x)^{\circ}"),
    ("[x]°", r"[x]^{\circ}"),
    ("{x}°", r"{x}^{\circ}"),
    ("°C", r"{}^{\circ}C"),
    ("= °C", r"= {}^{\circ}C"),
    ("x^°", r"x^{\circ}"),
    ("m²°", r"m^{2}{}^{\circ}"),
    (r"\^°", r"\^{}^{\circ}"),  # an escaped sign waits for nothing
])
def test_the_degree_sign_takes_a_base_only_after_one(typed, source):
    # Compared as source: with no base, mathtext draws ^{\circ} and {}^{\circ} alike.
    assert _typed(typed) == source


@pytest.mark.parametrize("typed,source", [
    ("x^{²}", r"x^{2}"),
    (r"\sqrt [³]{x}", r"\sqrt [3]{x}"),
    ("x^{°}", r"x^{\circ}"),
    ("x^{₁}", r"x^{_{1}}"),  # a subscript in a superscript's group is still lowered
    (r"\^{²}", r"\^{^{2}}"),  # \^ is the hat accent, not a sign: the character keeps its own
])
def test_a_script_group_takes_the_character_unraised_only_after_its_own_sign(typed, source):
    assert _typed(typed) == source


@pytest.mark.parametrize("typed,ascii_", [
    (r"\ce{H₂O}", r"\ce{H2O}"),
    (r"\ce{Fe³⁺}", r"\ce{Fe^3+}"),
    (r"\ce{SO₄²⁻}", r"\ce{SO4^2-}"),
    (r"\ce{NH₄⁺}", r"\ce{NH4+}"),
    (r"\ce{2H₂ + O₂ -> 2H₂O}", r"\ce{2H2 + O2 -> 2H2O}"),
])
def test_typed_scripts_in_a_ce_draw_as_its_own_spelling(typed, ascii_):
    # \ce refuses a character it has no rule for; the rewrite comes first, so these reach it as scripts
    assert render_formula(typed) == render_formula(ascii_)


@pytest.mark.parametrize("typed", [r"\ce{A → B}", r"\ce{α-Fe}"])
def test_a_ce_still_refuses_a_character_it_has_no_rule_for(typed):
    with pytest.raises(FormulaError, match=r"\\ce"):
        render_formula(typed)
