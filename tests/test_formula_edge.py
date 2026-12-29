"""An italic letter or an integral sign inks past the text's box: the picture keeps that ink."""
import io

import pytest
from matplotlib import rc_context
from matplotlib.figure import Figure
from PIL import Image

from src.publishing import formula as F
from src.publishing.formula import render_formula

OVERHANG = [r"\int", r"\oint", r"\iint", "V", r"U = 5\,V", r"\mathit{f}", r"a \int", r"\int\int",
            r"\!f", r"\mathcal{F}", r"\sqrt{\int}", r"\frac{x}{\int}", r"x^{\int}"]  # \!f reaches the left edge
# typed characters that #65 leaves to mathtext's STIX fallback: a plain save cuts each at the left or right edge
TYPED_OVERHANG = [r"\!ƒ", r"\!∫", r"\!μ", r"\!∮"]
# #64's stacks: a row overhangs like a formula does
STACK_OVERHANG = [r"\substack{\int\\j}", r"x_{\substack{\int\\V}}", r"\!\substack{a\\b}"]
# #58's braces: the text beside a brace overhangs like a formula does
BRACE_OVERHANG = [r"\underbrace{a}_{n} V", r"\overbrace{a}^{n} V"]
# #59's boxes are drawn with the braces, and the text beside one overhangs the same way
BOX_OVERHANG = [r"\boxed{a} V"]
# #56's matrices: the text beside one overhangs the same way, with or without delimiters
MATRIX_OVERHANG = [r"\begin{matrix} a \end{matrix} V", r"\begin{pmatrix} a \end{pmatrix} V",
                   r"\begin{pmatrix} a \end{pmatrix} \int"]
ALIGNED = r"\begin{aligned} a &= b + c \\ d &= e \end{aligned}"
ALIGNED_V = r"\begin{aligned} U &= 5\,V \end{aligned}"
EVERY_OVERHANG = (OVERHANG + TYPED_OVERHANG + STACK_OVERHANG + BRACE_OVERHANG + BOX_OVERHANG + MATRIX_OVERHANG
                  + [ALIGNED_V])
CLEAR = round(0.04 * F.DPI) - 1


def saved(tex, pad):
    """The formula saved by a plain savefig with this pad, a matrix with delimiters in the renderer's box: what master
    did when pad is 0.04."""
    tex, box = F._typed(F._clean(tex)), "tight"
    with F._PARSER, rc_context({"mathtext.fontset": "cm"}):
        F._fresh_parser()
        if F._BRACE_COMMAND.search(tex) or F._BOX_COMMAND.search(tex):
            fig = F._brace_figure(*F._compose_braces(tex))
        elif F._is_environment(tex):
            pieces = F._compose(tex)[1]
            fig = F._figure(pieces)
            if any(p.role == "delimiters" for p in pieces):  # the tight box takes the delimiters' side bearings
                box = F._ink_box(fig, pieces).padded(pad)
        else:
            fig = Figure()
            fig.text(0, 0, f"${F._tighten(F._rewrite(tex))}$", fontsize=F.FONT_SIZE, color=F.COLOR)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=F.DPI, transparent=True, bbox_inches=box, pad_inches=pad)
    return buf.getvalue()


def ink(png):
    """(width, height), (left, top, right, bottom) of the ink."""
    im = Image.open(io.BytesIO(png))
    return im.size, im.getchannel("A").getbbox()


@pytest.mark.parametrize("tex", EVERY_OVERHANG)
def test_clear_space_on_every_side(tex):
    (w, h), (left, top, right, bottom) = ink(render_formula(tex))
    assert min(left, top, w - right, h - bottom) >= CLEAR


@pytest.mark.parametrize("tex", EVERY_OVERHANG)
def test_the_ink_is_not_cut(tex):
    _, (left, top, right, bottom) = ink(render_formula(tex))
    _, (wl, wt, wr, wb) = ink(saved(tex, 0.5))
    assert (right - left, bottom - top) == (wr - wl, wb - wt)


def test_the_formula_does_not_move():
    (_, h), box = ink(render_formula(r"U = 5\,V"))
    assert h == 93
    assert box[:2] == (13, 12)


@pytest.mark.parametrize("tex", ["x", r"\int x", r"\frac{a}{b}", r"\sqrt{f}", "E = mc^2", ALIGNED,
                                 r"\underbrace{a+b}_{n}", r"\boxed{x}", r"\boxed{E = mc^2}",
                                 r"\begin{matrix} a & b \end{matrix}", r"\begin{pmatrix} a & b \end{pmatrix}"])
def test_a_formula_whose_ink_fits_is_the_plain_save(tex):
    assert render_formula(tex) == saved(tex, 0.04)


@pytest.mark.parametrize("tex", ["V", ALIGNED_V])
def test_a_recut_picture_keeps_its_dpi(tex):
    png = render_formula(tex)
    assert png != saved(tex, 0.04)  # it was re-cut
    assert tuple(round(d) for d in Image.open(io.BytesIO(png)).info["dpi"]) == (F.DPI, F.DPI)


@pytest.mark.parametrize("tex", [r"\,", r"\quad", r"\phantom{x}"])
def test_a_formula_with_no_ink_still_draws(tex):
    png = render_formula(tex)
    assert Image.open(io.BytesIO(png)).getchannel("A").getbbox() is None
    assert png == saved(tex, 0.04)


@pytest.mark.parametrize("tex", TYPED_OVERHANG + STACK_OVERHANG + BRACE_OVERHANG + BOX_OVERHANG + MATRIX_OVERHANG)
def test_a_plain_save_cuts_the_typed_and_stacked_overhang(tex):
    # the cases above would pass without the recut if these did not reach an edge
    (w, h), (left, _, right, _) = ink(saved(tex, 0.04))
    assert left == 0 or right == w
