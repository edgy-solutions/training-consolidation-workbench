"""siunitx's \\num, \\si, \\unit, \\SI and \\qty, rewritten into mathtext at draw time."""
import re

import pytest

from src.publishing.formula import FormulaError, _rewrite, formula_link, render_formula, tex_from_ref

MPS2 = r"{9.81\,\mathrm{m}\,\mathrm{s}^{-2}}"


@pytest.mark.parametrize("alias,canonical", [
    (r"\SI{9.81}{\metre\per\second\squared}", MPS2),
    (r"\si{\kilo\gram}", r"{\mathrm{kg}}"),
    (r"\si{kg}", r"{\mathrm{kg}}"),
    (r"\si{\micro\metre}", r"{\mu\mathrm{m}}"),
    (r"\si{\kilo\ohm}", r"{\mathrm{k}\Omega}"),
    (r"\si{\degreeCelsius}", r"{{}^{\circ}\mathrm{C}}"),
    (r"\si{\percent}", r"{\%}"),
    (r"\num{6.02e23}", r"{6.02\times10^{23}}"),
    (r"\num{1e-3}", r"{1\times10^{-3}}"),
    (r"\num{1.2+-0.1}", r"{1.2\pm0.1}"),
    (r"\num{2x3}", r"{2\times3}"),
    (r"\SI[round-mode=places]{3}{m}", r"{3\,\mathrm{m}}"),
    (r"x^\si{m}", r"x^{\mathrm{m}}"),
    (r"\qty{5}{\newton}", r"{5\,\mathrm{N}}"),
    (r"\unit{\hertz}", r"{\mathrm{Hz}}"),
    (r"\si{\square\metre}", r"{\mathrm{m}^{2}}"),
    (r"\si{\metre\tothe{4}}", r"{\mathrm{m}^{4}}"),
    (r"\si{\per\cubic\metre}", r"{\mathrm{m}^{-3}}"),
    (r"\si{J.mol^{-1}.K^{-1}}", r"{\mathrm{J}\,\mathrm{mol}^{-1}\,\mathrm{K}^{-1}}"),
    (r"\SI{45}{\degree}", r"{45^{\circ}}"),  # set against the number, as siunitx does
    (r"\qty{3}{\arcminute}", r"{3^{\prime}}"),
    (r"\SI{20}{\degreeCelsius}", r"{20\,{}^{\circ}\mathrm{C}}"),  # but a degree Celsius keeps its space
    (r"\si{\square\degree}", r"{{^{\circ}}^{2}}"),
    (r"\si{\arcminute\arcsecond}", r"{^{\prime}\,^{\prime\prime}}"),
    # inside \text, mathtext would print the rewrite as letters, so the text is split round the command
    (r"\text{about \SI{3}{\metre} away}", r"\text{about }{3\,\mathrm{m}}\text{ away}"),
    (r"\text{\num{6.02e23} atoms}", r"{6.02\times10^{23}}\text{ atoms}"),
    (r"\text{at \SI[a=b]{45}{\degree}}", r"\text{at }{45^{\circ}}"),
    (r"\text{in \si{m} or \unit{s}}", r"\text{in }{\mathrm{m}}\text{ or }{\mathrm{s}}"),
    (r"x+\text{a \qty{1}{J}}", r"x+\text{a }{1\,\mathrm{J}}"),
])
def test_a_siunitx_command_draws_the_same_picture(alias, canonical):
    assert render_formula(alias) == render_formula(canonical)


@pytest.mark.parametrize("tex,rewritten", [
    (r"\num{6.02e23}", r"{6.02\times10^{23}}"),
    (r"\num{6.02 E +23}", r"{6.02\times10^{+23}}"),
    (r"\num{e5}", r"{10^{5}}"),
    (r"\num{-e5}", r"{-10^{5}}"),
    (r"\num{+- 2}", r"{\pm2}"),
    (r"\num{2 x 3}", r"{2\times3}"),
    (r"\num{1 234,5}", r"{1234,5}"),
    (r"\num{3\cdot e2}", r"{3\cdot 10^{2}}"),
    (r"\SI{9.81}{\metre\per\second\squared}", MPS2),
    (r"\si{\milli\second}", r"{\mathrm{ms}}"),
    (r"\si{\deca\meter}", r"{\mathrm{dam}}"),
    (r"\si{\micro\ohm}", r"{\mu\Omega}"),
    (r"\si{\kilo\percent}", r"{\mathrm{k}\%}"),
    (r"\si{\per\second}", r"{\mathrm{s}^{-1}}"),
    (r"\si{\per\square\metre}", r"{\mathrm{m}^{-2}}"),
    (r"\si{\metre\cubed}", r"{\mathrm{m}^{3}}"),
    (r"\si{\metre\squared\second}", r"{\mathrm{m}^{2}\,\mathrm{s}}"),
    (r"\si{\raiseto{5}\metre}", r"{\mathrm{m}^{5}}"),
    (r"\si{\per\metre\tothe{-2}}", r"{\mathrm{m}^{2}}"),
    (r"\si{\kilo\metre . \second~\gram}", r"{\mathrm{km}\,\mathrm{s}\,\mathrm{g}}"),
    (r"\si{kg.m/s^2}", r"{\mathrm{kg}\,\mathrm{m}/\mathrm{s}^2}"),
    (r"\si{m~s ^ {-1}}", r"{\mathrm{m}\,\mathrm{s}^{-1}}"),
    (r"\si{V_{rms}}", r"{\mathrm{V}_{rms}}"),
    (r"\si{m^0.5}", r"{\mathrm{m}^0\,5}"),
    (r"\si{\%}", r"{\%}"),
    (r"\si [per-mode={[x]}] {m}", r"{\mathrm{m}}"),
    (r"a=\SI{1}{m}b", r"a={1\,\mathrm{m}}b"),
    (r"\textcolor{red}{\si{m}}", r"{{\mathrm{m}}}"),
    (r"\sin x \sim \sigma", r"\sin x \sim \sigma"),
    (r"\text{about \SI{3}{\metre}}", r"\text{about }{3\,\mathrm{m}}"),
    (r"\text{a \le \si{m}}", r"\text{a \leq }{\mathrm{m}}"),  # the text is rewritten as before
    (r"\text{a b}", r"\text{a b}"),
    (r"\text{\{ \SI{1}{m}}", r"\text{\{ }{1\,\mathrm{m}}"),  # an escaped brace is printed, not a group
    (r"\text{at \SI[x=\num]{1}{m}}", r"\text{at }{1\,\mathrm{m}}"),  # a word in a command's option is its own
])
def test_the_rewrite(tex, rewritten):
    assert _rewrite(tex) == rewritten


PREFIX = r"A prefix such as \kilo needs a unit after it, such as \kilo\metre."
QUALIFIER = r"\per needs a unit after it; \squared, \cubed and \tothe need one before."
PRE_UNIT = r"A unit before the number isn't drawn; write it outside \SI."
TEXT_MATH = r"Put \num, \si, \unit, \SI and \qty outside \text, as in \text{about } \SI{3}{\metre}."
NEEDS_SI = r"\SI needs a number and a unit, such as \SI{9.81}{\metre\per\second\squared}."
NEEDS_QTY = r"\qty needs a number and a unit, such as \qty{9.81}{\metre\per\second\squared}."
NEEDS_si = r"\si needs a unit, such as \si{\metre\per\second}."
NEEDS_UNIT = r"\unit needs a unit, such as \unit{\metre\per\second}."
NEEDS_NUM = r"\num needs a number, such as \num{9.81}."


def unknown(what):
    return f"Can't draw this unit: {what} isn't a unit, prefix or qualifier I know."


@pytest.mark.parametrize("tex,says", [
    (r"\si{\kilo}", PREFIX),
    (r"\si{\kilo\per\metre}", PREFIX),
    (r"\si{\kilo\kilo\metre}", PREFIX),
    (r"\si{\foo}", unknown(r"\foo")),
    (r"\si{\kilo\foo}", unknown(r"\foo")),
    (r"\si{\metre/\second}", unknown("/")),
    (r"\si{m\,s}", unknown(r"\,")),
    (r"\si{\metre\per}", QUALIFIER),
    (r"\si{\per\per\metre}", QUALIFIER),
    (r"\si{\metre\per\squared}", QUALIFIER),
    (r"\si{\squared\metre}", QUALIFIER),
    (r"\si{\cubed}", QUALIFIER),
    (r"\si{\tothe{2}}", QUALIFIER),
    (r"\si{\metre\tothe}", r"\tothe needs a power, such as \tothe{4}."),
    (r"\si{\metre\square}", r"\square, \cubic and \raiseto need a unit after them."),
    (r"\SI{}{m}", NEEDS_SI),
    (r"\SI{1}{}", NEEDS_SI),
    (r"\SI{1}", NEEDS_SI),
    (r"\SI[a=b]{1}", NEEDS_SI),
    (r"\qty{1}", NEEDS_QTY),
    (r"\si{ }", NEEDS_si),
    (r"\si", NEEDS_si),
    (r"\unit{}", NEEDS_UNIT),
    (r"\num{}", NEEDS_NUM),
    (r"\num x", NEEDS_NUM),
    (r"\SI{1}[k]{m}", PRE_UNIT),
    (r"\SI[a=b][k]{1}{m}", PRE_UNIT),
    (r"\text{a {\SI{1}{m}}}", TEXT_MATH),
    (r"\text{a \mbox{\num{2}}}", TEXT_MATH),
    (r"\text{a \SI{1}}", NEEDS_SI),
])
def test_what_is_refused_says_why(tex, says):
    with pytest.raises(FormulaError, match=f"^{re.escape(says)}$"):
        render_formula(tex)


def test_the_stored_link_keeps_the_command():
    tex = r"\SI{9.81}{\metre\per\second\squared}"
    link = formula_link(tex)
    assert "%5CSI" in link and tex_from_ref(link) == tex
