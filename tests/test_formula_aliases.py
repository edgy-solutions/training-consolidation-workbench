"""The simple LaTeX aliases are rewritten at draw time into spellings mathtext draws; the stored link never changes."""
import pytest
from fastapi.testclient import TestClient

from src.publishing.formula import (FormulaError, _rewrite, formula_link, render_formula, render_stack,
                                    texs_from_ref)
from src.workbench import main

PAIRS = [
    (r"a \le b", r"a \leq b"),
    (r"a \ge b", r"a \geq b"),
    (r"\tfrac{a}{b}", r"\frac{a}{b}"),
    (r"\stackrel{a}{=}", r"\overset{a}{=}"),
    (r"A \xrightarrow{k} B", r"A \overset{k}{\rightarrow} B"),
    (r"A \xleftarrow{k} B", r"A \overset{k}{\leftarrow} B"),
    (r"\bm{x}", r"\boldsymbol{x}"),
    (r"\displaystyle\sum x", r"\sum x"),
    (r"\textstyle\sum x", r"\sum x"),
    (r"\bigl( x \bigr)", r"( x )"),
    (r"\Bigg( x \Bigg)", r"( x )"),
    (r"x \label{eq:1}", r"x"),
    (r"x \nonumber", r"x"),
    (r"{\color{red} x} + y", r"{ x} + y"),
    (r"\textcolor{red}{\frac{a}{b}}", r"\frac{a}{b}"),
    (r"\stackrel{\frac{a}{b}}{=}", r"\overset{\frac{a}{b}}{=}"),
    (r"x \tag{1}", r"x \quad(1)"),
]


@pytest.mark.parametrize("alias,canonical", PAIRS)
def test_alias_draws_exactly_like_its_canonical_form(alias, canonical):
    assert render_formula(alias) == render_formula(canonical)


@pytest.mark.parametrize("tex", [r"a \leq b", r"\left( x \right)", r"\leftarrow", r"a \geq b", r"a \colon b",
                                 r"\text{ab}", r"a \ne b", r"\dfrac{a}{b}"])
def test_whole_words_are_left_alone(tex):
    assert _rewrite(tex) == tex


def test_unbalanced_braces_are_left_for_mathtext_to_refuse():
    assert _rewrite(r"\stackrel{a") == r"\stackrel{a"
    with pytest.raises(FormulaError):
        render_formula(r"\stackrel{a")


def test_the_stored_link_keeps_the_original():
    assert texs_from_ref(formula_link(r"a \le b")) == [r"a \le b"]


def test_route_and_export_draw_an_alias():
    r = TestClient(main.app).get(formula_link(r"a \le b"))
    assert r.status_code == 200 and r.content.startswith(b"\x89PNG")
    assert render_stack([r"a \le b"]) == render_stack([r"a \leq b"])
    assert render_stack([r"a \le b", r"\tfrac{a}{b}"]) == render_stack([r"a \leq b", r"\frac{a}{b}"])


@pytest.mark.parametrize("tex,says", [
    (r"\begin{aligned} a &= b \end{aligned}", "environments"),
    (r"\boxed{x}", r"\boxed"),
    ("a \\\\ b", "One line only"),
])
def test_still_refused_with_the_existing_messages(tex, says):
    with pytest.raises(FormulaError) as e:
        render_formula(tex)
    assert says in str(e.value)
