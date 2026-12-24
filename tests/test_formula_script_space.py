"""A space after ^ or _ is skipped, as TeX skips it; mathtext alone would lose the script and draw it level."""
import pytest

from src.publishing.formula import _tighten, render_formula


@pytest.mark.parametrize("typed,plain", [
    (r"x^ {10}", r"x^{10}"),
    (r"x_ {ij}", r"x_{ij}"),
    (r"x^  2", r"x^2"),
    (r"x_1^ 2", r"x_1^2"),
    (r"x^ \alpha", r"x^\alpha"),
    (r"\sum_ {i=1}^ n i", r"\sum_{i=1}^n i"),
    (r"\mathrm{x^ 2}", r"\mathrm{x^2}"),
    (r"x^ \text{max}", r"x^\text{max}"),
    (r"\text{a} x^ 2", r"\text{a} x^2"),
    # A dropped command can leave a space behind a script sign, so _tighten must run after _rewrite.
    (r"x^\color{red} {10}", r"x^{10}"),
    (r"x_\displaystyle {ij}", r"x_{ij}"),
])
def test_a_space_after_a_script_sign_keeps_the_script(typed, plain):
    assert render_formula(typed) == render_formula(plain)


def test_a_space_after_a_script_sign_was_lost_before():
    # The case above would pass vacuously if mathtext drew both alike.
    from src.publishing.formula import _render
    assert _render(r"x^ {10}") != _render(r"x^{10}")


@pytest.mark.parametrize("tex", [
    r"\text{a ^ b}",
    r"\text{a_ b}",
    r"\text {a ^ b}",
    r"\text{x {y} ^ z}",
    r"\text{a \text{b} ^ c}",
])
def test_a_text_body_keeps_its_spaces(tex):
    assert _tighten(tex) == tex


def test_only_the_text_body_is_kept():
    assert _tighten(r"x^ 2 \text{a ^ b} y_ 1") == r"x^2 \text{a ^ b} y_1"


@pytest.mark.parametrize("tex", [r"\_ x", r"\^ x", r"x ^{10}", r"x^{ 10}"])
def test_an_escaped_sign_and_other_spaces_are_left_alone(tex):
    assert _tighten(tex) == tex


def test_a_text_word_inside_a_longer_name_is_not_a_text_body():
    assert _tighten(r"\textrm{a} x^ 2") == r"\textrm{a} x^2"
