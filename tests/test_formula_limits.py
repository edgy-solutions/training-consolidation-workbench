r"""\mathop, \limits and \operatorname*: rewritten at draw time into \underset and \overset, which mathtext draws."""
import io

import numpy as np
import pytest
from fastapi.testclient import TestClient
from matplotlib._mathtext import Parser
from PIL import Image

from src.publishing import formula as F
from src.publishing.formula import FormulaError, _rewrite, formula_link, render_formula
from src.workbench import main

TWICE = "A limit takes one _ and one ^ at most."


def same(typed, drawn):
    assert render_formula(typed) == render_formula(drawn)


@pytest.mark.parametrize("x,shown", [("lim", r"\operatorname{lim}"), (r"\max", r"\max"), ("f(x)", "f(x)")])
@pytest.mark.parametrize("scripts,drawn", [
    (r"_{a}", r"\underset{a}{%s}"),
    (r"^{b}", r"\overset{b}{%s}"),
    (r"_{a}^{b}", r"\underset{a}{\overset{b}{%s}}"),
    (r"^{b}_{a}", r"\underset{a}{\overset{b}{%s}}"),
])
def test_mathop_limits_draws_as_underset_and_overset(x, shown, scripts, drawn):
    same(r"\mathop{%s}\limits%s" % (x, scripts), drawn % shown)


@pytest.mark.parametrize("typed,drawn", [
    (r"\mathop{X}\limits_a", r"\underset{a}{X}"),
    (r"\mathop{X}\limits_\alpha", r"\underset{\alpha}{X}"),
    (r"\mathop{X}\limits^*", r"\overset{*}{X}"),
    (r"\mathop{X}\limits_a^b", r"\underset{a}{\overset{b}{X}}"),
    (r"\mathop {X} \limits _ {a} ^ {b}", r"\underset{a}{\overset{b}{X}}"),
    (r"\mathop{X}\limits _ a ^ \alpha", r"\underset{a}{\overset{\alpha}{X}}"),
    (r"\mathop{X}\limits_{a \le b}^{c \ge d}", r"\underset{a \leq b}{\overset{c \geq d}{X}}"),
    (r"\mathop{X}", r"{X}"),
    (r"\mathop{X}_{a}", r"{X}_{a}"),
    (r"\mathop{X}\limits", r"{X}"),
    (r"\mathop{\mathop{lim}\limits_{n \to \infty}} {a_n}", r"{\underset{n \to \infty}{\operatorname{lim}}} {a_n}"),
    (r"\mathop{sinc} {x}", r"\operatorname{sinc} {x}"),
    (r"\mathop{\mathop{max}\limits_{x}} {f(x)}", r"{\underset{x}{\operatorname{max}}} {f(x)}"),
    (r"\mathop{{log}_{2}} {x}", r"{\operatorname{log}_{2}} {x}"),
    (r"\mathop{log_2} {x}", r"{\operatorname{log}_{2}} {x}"),
    (r"\mathop{\mathrm{argmax}} {x}", r"\operatorname{argmax} {x}"),
    (r"\mathop{M} {x}", r"{M} {x}"),
    (r"\int\limits_\mathbb{R} f", r"\underset{\mathbb{R}}{\int} f"),
    (r"\mathop{X}\limits_\mathrm{a}", r"\underset{\mathrm{a}}{X}"),
    (r"\mathop{X}\limits_\text{ab}", r"\underset{\text{ab}}{X}"),
    (r"\mathop{X}\limits_\frac{1}{2}", r"\underset{\frac{1}{2}}{X}"),
    (r"\mathop{X}\limits_\frac {1} {2}", r"\underset{\frac{1}{2}}{X}"),
    (r"\mathop{X}\limits_\sqrt[3]{x}", r"\underset{\sqrt[3]{x}}{X}"),
    (r"\mathop{X}\limits_\alpha {y}", r"\underset{\alpha}{X} {y}"),
    (r"\int\limits_{0}^{1} f", r"\underset{0}{\overset{1}{\int}} f"),
    (r"\oint\limits_{0}^{1} f", r"\underset{0}{\overset{1}{\oint}} f"),
    (r"\int \limits _0 f", r"\underset{0}{\int} f"),
    (r"\operatorname*{argmax}_{x} f", r"\underset{x}{\operatorname{argmax}} f"),
    (r"\operatorname{argmax}\limits_{x} f", r"\underset{x}{\operatorname{argmax}} f"),
    (r"\operatorname*{argmax}\limits_{x} f", r"\underset{x}{\operatorname{argmax}} f"),
    (r"\operatorname*{argmax} f", r"{\operatorname{argmax}} f"),
    (r"\sum\limits x", r"\sum x"),
    (r"\sum \limits _ {i=1} ^ n x", r"\sum_{i=1}^n x"),
])
def test_draws_as_the_spelling_mathtext_has(typed, drawn):
    same(typed, drawn)


def test_an_italic_operand_draws_as_mathtexts_underset():
    # the a sits off the italic M's ink because mathtext centres it on the M's box, not because of the rewrite
    same(r"\mathop{M}\limits_{a}", r"\underset{a}{M}")


@pytest.mark.parametrize("word", sorted(F._OVERUNDER))
def test_an_over_under_word_only_loses_its_limits(word):
    assert _rewrite(rf"\{word}\limits_{{a}}^{{b}}") == rf"\{word}_{{a}}^{{b}}"
    same(rf"\{word}\limits_{{a}}^{{b}}", rf"\{word}_{{a}}^{{b}}")


@pytest.mark.skipif(not (hasattr(Parser, "_overunder_symbols") and hasattr(Parser, "_overunder_functions")),
                    reason="this matplotlib keeps its over/under words elsewhere")
def test_the_over_under_words_are_mathtexts_own():
    assert F._OVERUNDER == {w.lstrip("\\") for w in Parser._overunder_symbols | Parser._overunder_functions}


@pytest.mark.parametrize("typed,rewritten", [
    (r"\mathop{X}\limits_{a}", r"\underset{a}{X}"),
    (r"\mathop{X}\limits^{b}_{a}", r"\underset{a}{\overset{b}{X}}"),
    (r"\mathop{X}\limits _ a", r"\underset{a}{X}"),
    (r"\mathop{X}\limits^{c \ge d}", r"\overset{c \geq d}{X}"),
    (r"\mathop{X}\limits", r"{X}"),
    (r"\mathop{X}_{a}", r"{X}_{a}"),
    (r"\mathop{\mathop{a}\limits_{b}}\limits_{c}", r"\underset{c}{\underset{b}{a}}"),
    (r"\mathop{X}\limits_{\mathop{y}\limits^{z}}", r"\underset{\overset{z}{y}}{X}"),
    (r"\mathop{\mathop{lim}\limits_{n \to \infty}} {a_n}", r"{\underset{n \to \infty}{\operatorname{lim}}} {a_n}"),
    (r"\mathop{sinc} {x}", r"\operatorname{sinc} {x}"),
    (r"\mathop{{log}_{2}} {x}", r"{\operatorname{log}_{2}} {x}"),
    (r"\mathop{ {log}^{2}_{b} }", r"{\operatorname{log}_{b}^{2}}"),
    (r"\mathop{max}\limits_{x}", r"\underset{x}{\operatorname{max}}"),
    (r"\mathop{{log}_{2}}\limits_{x}", r"\underset{x}{\operatorname{log}_{2}}"),
    (r"\mathop{a+b}", r"{a+b}"),
    (r"\mathop{X}\limits_\frac {1} {2}", r"\underset{\frac {1} {2}}{X}"),
    (r"\mathop{X}\limits_\alpha {y}", r"\underset{\alpha}{X} {y}"),
    (r"\int\limits_{0}^{1} f", r"\underset{0}{\overset{1}{\int}} f"),
    (r"\le\limits_a", r"\underset{a}{\leq}"),
    (r"\operatorname*{\le}_a", r"\underset{a}{\operatorname{\leq}}"),
    (r"\sum\limits x", r"\sum x"),
    (r"\mathop{\underbrace{x}}\limits_{n}", r"\underset{n}{\underbrace{x}}"),
])
def test_the_rewritten_string(typed, rewritten):
    assert _rewrite(typed) == rewritten


@pytest.mark.parametrize("tex", [
    r"\operatorname{argmax}_{x} f", r"\operatorname {argmax} ^ 2", r"x\limits_a", r"{x}\limits_a", r"\limits_a",
    r"\nolimits", r"\int\nolimits_0", r"\mathop x", r"\mathop\limits_a", r"\operatorname*", r"\mathop{X}\limits_",
    r"\int\limits_{0", r"\int\limitsx",
    r"\mathop*{X}", r"\mathop{X}\limits_\frac{1}", r"\int\limits_\mathbb",
])
def test_anything_else_is_left_alone(tex):
    assert _rewrite(tex) == tex


@pytest.mark.parametrize("body", [
    r"\begin{aligned} %s &= b \end{aligned}",
    r"\begin{cases} %s & x > 0 \end{cases}",
    r"%s = \begin{aligned} a &= b \end{aligned}",
    r"\begin{aligned} a &= b \end{aligned} %s",
])
def test_inside_an_environment(body):
    drawn = render_formula(body % r"\mathop{X}\limits_{a}")
    assert drawn == render_formula(body % r"\underset{a}{X}")
    assert drawn != render_formula(body % "X")


def ink(png):
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGBA"))[:, :, 3] > 0


def columns(tex):
    return np.flatnonzero(ink(render_formula(tex)).any(axis=0))


def gap(tex, name):
    """Blank columns between the ink of the name, drawn alone, and the argument's ink to its right."""
    end = columns(name)
    end = end[-1] - end[0]  # measured from the first ink, which the crop puts in the same place
    all_ = columns(tex) - columns(tex)[0]
    return all_[all_ > end][0] - end - 1


@pytest.mark.parametrize("typed,name,glued", [
    (r"\mathop{sinc} {x}", r"\operatorname{sinc}", r"{sinc} {x}"),
    (r"\mathop{{log}_{2}} {x}", r"\operatorname{log}_{2}", r"{{log}_{2}} {x}"),
    (r"\mathop{\mathop{max}\limits_{x}} {f(x)}", r"\underset{x}{\operatorname{max}}", r"{\underset{x}{max}} {f(x)}"),
])
def test_a_name_stands_apart_from_its_argument(typed, name, glued):
    apart = gap(typed, name)
    assert apart >= 3
    bare = glued[:glued.rindex(" ")]
    assert gap(glued, bare) < apart


@pytest.mark.parametrize("mark,below", [("_", True), ("^", False)])
def test_the_limit_is_centred_under_or_over_the_operator(mark, below):
    mask = ink(render_formula(r"\mathop{\mathrm{M}}\limits%s{a}" % mark))
    rows = np.flatnonzero(mask.any(axis=1))
    gaps = np.flatnonzero(np.diff(rows) > 1)
    assert len(gaps) == 1, "two separate bands of ink"
    top, bottom = rows[:gaps[0] + 1], rows[gaps[0] + 1:]
    bands = [np.flatnonzero(mask[b[0]:b[-1] + 1].any(axis=0)) for b in (top, bottom)]
    m, a = bands if below else bands[::-1]
    assert m[-1] - m[0] > a[-1] - a[0]  # the wide band is the M, so the other one is the a
    assert abs((m[0] + m[-1]) / 2 - (a[0] + a[-1]) / 2) <= 2


@pytest.mark.parametrize("tex", [
    r"\mathop{X}\limits_{a}_{b}", r"\int\limits^{a}^{b}", r"\int\limits_a^b_c",
    r"\operatorname*{f}^a ^ b", r"\begin{aligned} \mathop{X}\limits_{a}_{b} \end{aligned}",
])
def test_a_second_script_of_a_kind_is_refused(tex):
    with pytest.raises(FormulaError) as e:
        render_formula(tex)
    assert str(e.value) == TWICE


@pytest.mark.parametrize("tex,names", [
    (r"x\limits_a", r"\limits"),
    (r"\nolimits", r"\nolimits"),
    (r"\mathop x", r"\mathop"),
    (r"\mathop{\underbrace{x}}\limits_{n}", r"\underbrace"),
])
def test_what_is_still_refused_is_named(tex, names):
    with pytest.raises(FormulaError) as e:
        render_formula(tex)
    assert names in str(e.value)


def test_the_route_draws_the_omml2latex_form_and_refuses_the_rest():
    client = TestClient(main.app)
    ok = client.get(formula_link(r"\mathop{e}\limits_{lim}"))
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert ok.content == render_formula(r"\underset{lim}{e}")
    bad = client.get(formula_link(r"x\limits_a"))
    assert bad.status_code == 422 and r"\limits" in bad.json()["detail"]
