"""mhchem's \\ce{...}: species, charges, states and arrows, rewritten at draw time."""
import re

import pytest

from src.publishing.formula import (CE_ARROW, CE_ARROW_KIND, CE_BOND, CE_CHAR, CE_DOLLAR, CE_GROUP, CE_SPACE, TEXT_MATH,
                                    FormulaError, _ce, _rewrite, _text_pieces, formula_link, render_formula,
                                    texs_from_ref)


@pytest.mark.parametrize("tex,same_as", [
    (r"\ce{H2O}", r"\mathrm{H}_{2}\mathrm{O}"),
    (r"\ce{2H2 + O2 -> 2H2O}",
     r"2\,\mathrm{H}_{2} + \mathrm{O}_{2} \rightarrow 2\,\mathrm{H}_{2}\mathrm{O}"),
    (r"\ce{Na+}", r"\mathrm{Na}^{+}"),
    (r"\ce{SO4^2-}", r"\mathrm{SO}_{4}^{2-}"),
    (r"\ce{Fe^{3+}}", r"\mathrm{Fe}^{3+}"),
    (r"\ce{e-}", r"\mathrm{e}^{-}"),
    (r"\ce{NaCl(aq)}", r"\mathrm{NaCl}\mathrm{(aq)}"),
    (r"\ce{Na+(aq)}", r"\mathrm{Na}^{+}\mathrm{(aq)}"),
    (r"\ce{Cl-(aq)}", r"\mathrm{Cl}^{-}\mathrm{(aq)}"),
    (r"\ce{SO4^2-(aq)}", r"\mathrm{SO}_{4}^{2-}\mathrm{(aq)}"),
    (r"\ce{NaCl(s) -> Na+(aq) + Cl-(aq)}",
     r"\mathrm{NaCl}\mathrm{(s)} \rightarrow \mathrm{Na}^{+}\mathrm{(aq)} + \mathrm{Cl}^{-}\mathrm{(aq)}"),
    (r"\ce{(NH4)2SO4}", r"(\mathrm{NH}_{4})_{2}\mathrm{SO}_{4}"),
    (r"\ce{[Cu(NH3)4]^2+}", r"[\mathrm{Cu}(\mathrm{NH}_{3})_{4}]^{2+}"),
    (r"\ce{CuSO4*5H2O}", r"\mathrm{CuSO}_{4}\cdot5\,\mathrm{H}_{2}\mathrm{O}"),
    (r"\ce{CuSO4.5H2O}", r"\mathrm{CuSO}_{4}\cdot5\,\mathrm{H}_{2}\mathrm{O}"),
    (r"\ce{^{14}C}", r"{}^{14}\mathrm{C}"),
    (r"\ce{^{14}_{6}C}", r"{}^{14}_{6}\mathrm{C}"),
    (r"\ce{A <=> B}", r"\mathrm{A} \rightleftharpoons \mathrm{B}"),
    (r"\ce{A <-> B}", r"\mathrm{A} \leftrightarrow \mathrm{B}"),
    (r"\ce{A <- B}", r"\mathrm{A} \leftarrow \mathrm{B}"),
    (r"\ce{A ->[\Delta] B}", r"\mathrm{A} \overset{\Delta}{\rightarrow} \mathrm{B}"),
    (r"\ce{A ->[H2O] B}", r"\mathrm{A} \overset{\mathrm{H}_{2}\mathrm{O}}{\rightarrow} \mathrm{B}"),
    (r"\ce{A ->[$h\nu$][cat] B}", r"\mathrm{A} \underset{\mathrm{cat}}{\overset{h\nu}{\rightarrow}} \mathrm{B}"),
    (r"\ce{CO2 ^}", r"\mathrm{CO}_{2} \uparrow"),
    (r"\ce{AgCl v}", r"\mathrm{AgCl} \downarrow"),
    (r"x^\ce{H2}", r"x^{\mathrm{H}_{2}}"),
    (r"\ce{$n$ H2O}", r"n\,\mathrm{H}_{2}\mathrm{O}"),
    (r"\ce{2 H2 + O2 -> 2 H2O}", r"\ce{2H2 + O2 -> 2H2O}"),
    (r"\ce{1/2 H2O}", r"1/2\,\mathrm{H}_{2}\mathrm{O}"),
    (r"\ce{1.5 O2}", r"1.5\,\mathrm{O}_{2}"),
    (r"\ce{n H2O}", r"\mathrm{n}\,\mathrm{H}_{2}\mathrm{O}"),
    (r"\ce{H_2O}", r"\ce{H2O}"),
    (r"\ce{C_6H_{12}O_6}", r"\ce{C6H12O6}"),
    (r"\ce{SO_4^2-}", r"\ce{SO4^2-}"),
    (r"\ce{KCr(SO4)2.12H2O}", r"\mathrm{KCr}(\mathrm{SO}_{4})_{2}\cdot12\,\mathrm{H}_{2}\mathrm{O}"),
    (r"\ce{Mg(OH).H2O}", r"\mathrm{Mg}(\mathrm{OH})\cdot\mathrm{H}_{2}\mathrm{O}"),
    (r"\ce{[Cu].H2O}", r"[\mathrm{Cu}]\cdot\mathrm{H}_{2}\mathrm{O}"),
    (r"\ce{A ->[[Pt]] B}", r"\mathrm{A} \overset{[\mathrm{Pt}]}{\rightarrow} \mathrm{B}"),
    (r"\ce{A ->[$x]$] B}", r"\mathrm{A} \overset{x]}{\rightarrow} \mathrm{B}"),
    (r"\ce{A ->[$k$ H2O] B}", r"\mathrm{A} \overset{k\,\mathrm{H}_{2}\mathrm{O}}{\rightarrow} \mathrm{B}"),
    (r"\text{water \ce{H2O}}", r"\text{water }{\mathrm{H}_{2}\mathrm{O}}"),
    (r"\text{a \ce{H2O} b \ce{O2}}", r"\text{a }{\mathrm{H}_{2}\mathrm{O}}\text{ b }{\mathrm{O}_{2}}"),
    (r"\ce{1/2O2}", r"1/2\,\mathrm{O}_{2}"),
    (r"\ce{ H2O }", r"\mathrm{H}_{2}\mathrm{O}"),
    # a script or an accent takes the whole \text, as it does when the braces are typed
    (r"x_\text{a \ce{H2O}}", r"x_{\text{a \ce{H2O}}}"),
    (r"x^\text{\ce{H2O} b}", r"x^{\text{\ce{H2O} b}}"),
    (r"\bar\text{a \ce{H2}}", r"\bar{\text{a \ce{H2}}}"),
    (r"\ce{Ca(OH)_2}", r"\ce{Ca(OH)2}"),
    (r"\ce{[Cu]_2}", r"\ce{[Cu]2}"),
    (r"\ce{CuSO_4.5H2O}", r"\ce{CuSO4.5H2O}"),  # an adduct dot after a _ count
    (r"\ce{(CH2)_n}", r"\ce{(CH2)_{n}}"),
    (r"\ce{A $+$ B}", r"\mathrm{A} + \mathrm{B}"),  # a sign in $...$ is not a coefficient
    (r"\ce{A $\rightarrow$ B}", r"\mathrm{A} \rightarrow \mathrm{B}"),
])
def test_ce_draws_the_same_picture_as_the_mathtext_written_out(tex, same_as):
    assert render_formula(tex) == render_formula(same_as)


@pytest.mark.parametrize("body,expected", [
    ("A + B = C", r"\mathrm{A} + \mathrm{B} = \mathrm{C}"),
    ("v ^", r"\downarrow \uparrow"),
    ("->", r"\rightarrow"),
    ("<-", r"\leftarrow"),
    ("<->", r"\leftrightarrow"),
    ("<=>", r"\rightleftharpoons"),
    ("<=>[\\Delta]", r"\overset{\Delta}{\rightleftharpoons}"),
    ("->[a b][H2]", r"\underset{\mathrm{H}_{2}}{\overset{\mathrm{a} \mathrm{b}}{\rightarrow}}"),
    ("->[][B]", r"\underset{\mathrm{B}}{\rightarrow}"),
    ("->[A][]", r"\overset{\mathrm{A}}{\rightarrow}"),
    ("->[]", r"\rightarrow"),
    ("->[$x y$]", r"\overset{x y}{\rightarrow}"),
    (r"$a \le b$", r"a \le b"),
    ("2H2O", r"2\,\mathrm{H}_{2}\mathrm{O}"),
    ("0.5(NH4)", r"0.5\,(\mathrm{NH}_{4})"),
    ("12", "12"),
    ("1.5", "1.5"),
    ("2^{14}C", r"2\,{}^{14}\mathrm{C}"),
    ("^14_6C", r"{}^{14}_{6}\mathrm{C}"),
    ("_{6}C", r"{}_{6}\mathrm{C}"),
    ("NaCl", r"\mathrm{NaCl}"),
    ("[Cu]2", r"[\mathrm{Cu}]_{2}"),
    ("H2O(l)", r"\mathrm{H}_{2}\mathrm{O}\mathrm{(l)}"),
    ("C(s)", r"\mathrm{C}\mathrm{(s)}"),
    ("O2(g)", r"\mathrm{O}_{2}\mathrm{(g)}"),
    ("X(sln)", r"\mathrm{X}\mathrm{(sln)}"),
    ("Na^+(aq)", r"\mathrm{Na}^{+}\mathrm{(aq)}"),
    ("Ca^2+", r"\mathrm{Ca}^{2+}"),
    ("NH4+", r"\mathrm{NH}_{4}^{+}"),
    ("O--", r"\mathrm{O}^{--}"),
    ("A*2B", r"\mathrm{A}\cdot2\,\mathrm{B}"),
    ("CaSO4.0.5H2O", r"\mathrm{CaSO}_{4}\cdot0.5\,\mathrm{H}_{2}\mathrm{O}"),
    (r"\Delta", r"\Delta"),
    (r"\alpha D", r"\alpha \mathrm{D}"),
])
def test_ce_rewrites(body, expected):
    assert _ce(body) == expected


def test_ce_beside_other_text_is_one_group():
    assert _rewrite(r"\Delta H = \ce{H2O}") == r"\Delta H = {\mathrm{H}_{2}\mathrm{O}}"


def test_a_ce_inside_text_is_drawn_between_two_text_pieces():
    assert _rewrite(r"\text{a \ce{H2O} b}") == r"{\text{a }{\mathrm{H}_{2}\mathrm{O}}\text{ b}}"
    assert _rewrite(r"\text{\ce{H2O}}") == r"{{\mathrm{H}_{2}\mathrm{O}}}"
    assert _rewrite(r"\text{a b}") == r"\text{a b}"
    assert _rewrite(r"\text{a \le \ce{H2}}") == r"{\text{a \leq }{\mathrm{H}_{2}}}"  # the text is rewritten as before
    # a \ce inside the one taken is part of it
    assert _rewrite(r"\text{a \ce{A ->[$\ce{B}$] C}}") == r"{\text{a }%s}" % _rewrite(r"\ce{A ->[$\ce{B}$] C}")
    assert _rewrite(r"\text{a \{ \ce{H2O}}") == r"{\text{a \{ }{\mathrm{H}_{2}\mathrm{O}}}"  # an escaped brace is printed
    assert _text_pieces(r"a \\ce{H2O}") is None  # a row break, then the letters ce: not split


def test_a_capital_typed_apart_is_not_a_coefficient():
    assert _ce("C O2") == r"\mathrm{C} \mathrm{O}_{2}"


def test_an_escaped_dollar_inside_math_in_ce_is_kept():
    assert _ce(r"$a\$$ H2O") == r"a\$\,\mathrm{H}_{2}\mathrm{O}"
    assert render_formula(r"\ce{$a\$$ H2O}").startswith(b"\x89PNG")


def test_math_inside_ce_gets_the_usual_renames():
    assert _rewrite(r"\ce{$a \le b$}") == r"{a \leq b}"


@pytest.mark.parametrize("tex,says", [
    (r"\ce{}", CE_GROUP),
    (r"\ce{  }", CE_GROUP),
    (r"\ce H2O", CE_GROUP),
    (r"x + \ce", CE_GROUP),
    (r"\ce{$x}", CE_DOLLAR),
    (r"\ce{A ->[$x] B}", CE_DOLLAR),
    (r"\ce{CH3-CH3}", CE_BOND),
    (r"\ce{CH2=CH2}", CE_BOND),
    (r"\ce{CH#CH}", CE_BOND),
    (r"\ce{A|B}", CE_CHAR.format("|")),
    (r"\ce{A & B}", CE_CHAR.format("&")),
    (r"\ce{H_}", CE_CHAR.format("_")),
    (r"\ce{SO4_2}", CE_CHAR.format("_")),  # a _ count follows letters or a bracket, not a count
    (r"\ce{_H}", CE_CHAR.format("_")),
    (r"\ce{{H}}", CE_CHAR.format("{")),
    (r"\ce{A ->[a][b][c] B}", CE_ARROW),
    (r"\ce{A ->[a B}", CE_ARROW),
    (r"\ce{A->B}", CE_SPACE),
    (r"\ce{A ->B}", CE_SPACE),
    (r"\ce{A-> B}", CE_SPACE),
    (r"\ce{A ->[x]B}", CE_SPACE),
    (r"\ce{A<=>B}", CE_SPACE),
    (r"\ce{A!B}", CE_CHAR.format("!")),
    (r"\ce{10^{-3}}", CE_CHAR.format("1")),
    (r"\ce{2H2+O2 -> 2H2O}", CE_SPACE),
    (r"\ce{A <--> B}", CE_ARROW_KIND.format("<-->")),
    (r"\ce{A <=>> B}", CE_ARROW_KIND.format("<=>>")),
    (r"\ce{A <<=> B}", CE_ARROW_KIND.format("<<=>")),
    (r"\text{a {\ce{H2O}}}", TEXT_MATH),
    (r"\begin{aligned} a &= b \\ce{$x$} \end{aligned}", "Leave out the $ signs inside the formula."),
    (r"\ce{Na+-(aq)x}", CE_SPACE),
    (r"$x$ + \ce{H2O}", "Leave out the $ signs inside the formula."),
])
def test_refusals(tex, says):
    with pytest.raises(FormulaError, match=f"^{re.escape(says)}$"):
        render_formula(tex)


def test_the_stored_link_keeps_ce():
    tex = r"\ce{2H2 + O2 -> 2H2O}"
    assert texs_from_ref(formula_link(tex)) == [tex]
