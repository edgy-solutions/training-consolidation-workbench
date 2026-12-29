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
    (r"\Big( x \Big)", r"( x )"),
    (r"\bigg( x \bigg)", r"( x )"),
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
    (r"\begin{smallmatrix} a & b \end{smallmatrix}", "environments"),
    (r"\cancel{x}", r"\cancel"),
    ("a \\\\ b", "One line only"),
])
def test_still_refused_with_the_existing_messages(tex, says):
    with pytest.raises(FormulaError) as e:
        render_formula(tex)
    assert says in str(e.value)


@pytest.mark.parametrize("alias,canonical", [
    (r"a \cdot\textcolor{red}{s}", r"a \cdot s"),
    (r"x \in\textcolor{red}{t}", r"x \in t"),
    (r"\ne\color{red}g", r"\ne g"),
    (r"\alpha\label{a}b", r"\alpha b"),
    (r"\cdot\tag{1}s", r"\cdot s \quad(1)"),
    (r"\alpha\displaystyle b", r"\alpha b"),
    (r"\alpha\label{a}\color{red}b", r"\alpha b"),
])
def test_a_removed_command_never_joins_letters(alias, canonical):
    assert render_formula(alias) == render_formula(canonical)


@pytest.mark.parametrize("alias,canonical", [
    (r"x^\color{red}{10}", r"x^{10}"),
    (r"x_\color{red}{ij}", r"x_{ij}"),
    (r"x^\label{a}{10}", r"x^{10}"),
    (r"x^\displaystyle{10}", r"x^{10}"),
    (r"\text{\color{red}abc}", r"\text{abc}"),
    (r"\text{a\alpha\color{red}(b)}", r"\text{a\alpha(b)}"),
])
def test_a_removed_command_leaves_no_space_where_one_would_show(alias, canonical):
    """mathtext does not carry ^ or _ across a space, and \\text draws one."""
    assert render_formula(alias) == render_formula(canonical)


@pytest.mark.parametrize("alias,canonical", [
    (r"x^\textcolor{red}{10}", r"x^{10}"),
    (r"x_\textcolor{red}{ij}", r"x_{ij}"),
])
def test_textcolor_keeps_a_scripts_argument_whole(alias, canonical):
    assert render_formula(alias) == render_formula(canonical)


@pytest.mark.parametrize("alias,canonical", [
    (r"\xrightarrow{\}}", r"\overset{\}}{\rightarrow}"),
    (r"\stackrel{\{a}{=}", r"\overset{\{a}{=}"),
    (r"\textcolor{red}{\{} a", r"{\{} a"),
])
def test_escaped_braces_are_not_counted(alias, canonical):
    assert render_formula(alias) == render_formula(canonical)


def test_a_balanced_escaped_pair_still_draws():
    assert render_formula(r"\{a\}").startswith(b"\x89PNG")


@pytest.mark.parametrize("alias,canonical", [
    (r"A \xrightarrow{a \le b} B", r"A \overset{a \leq b}{\rightarrow} B"),
    (r"A \xleftarrow{a \le b} B", r"A \overset{a \leq b}{\leftarrow} B"),
    (r"\stackrel{\le}{\ge}", r"\overset{\leq}{\geq}"),
    (r"\textcolor{red}{a \le b}", r"{a \leq b}"),
    (r"\tag{1} x", r"x \quad(1)"),
    (r"x \tag{1} \tag{2}", r"x \quad(2)"),
    (r"\stackrel {a} {=}", r"\overset{a}{=}"),
    (r"\textcolor {red} {x}", r"{x}"),
    (r"x \tag{\bm{a}}", r"x \quad(\boldsymbol{a})"),
])
def test_arguments_are_rewritten_and_placed(alias, canonical):
    assert render_formula(alias) == render_formula(canonical)


def test_stackrel_without_a_second_argument_is_refused_cleanly():
    assert _rewrite(r"\stackrel{a}") == r"\stackrel{a}"  # left for mathtext, no TypeError
    with pytest.raises(FormulaError):
        render_formula(r"\stackrel{a}")


def test_the_length_limit_counts_what_was_typed():
    at_limit = "x" + r"\le " * 99 + r"\le"
    assert len(at_limit) == 400
    assert render_formula(at_limit).startswith(b"\x89PNG")
    padded = "x" + r"\displaystyle" * 30 + "y" * 10
    assert len(padded) == 401
    with pytest.raises(FormulaError) as e:
        render_formula(padded)
    assert "the limit is 400" in str(e.value)
