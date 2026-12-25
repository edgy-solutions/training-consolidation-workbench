"""Formulas as images: LaTeX rendered to a PNG by matplotlib's built-in math renderer (mathtext).

A formula is stored in the section's markdown as an ordinary image whose link carries its source:

    ![F_n = \\sqrt{K/M}](/source/formula.png?tex=F_n%20%3D%20%5Csqrt%7BK%2FM%7D)

The api renders that link on request (for the editor and the previews) and the deck export renders it the
same way, so no image is stored anywhere. mathtext is a parser, not a TeX engine: no files, no shell, no
network. It covers fractions, roots, Greek letters, sub- and superscripts, accents, \\text and most symbols.

A few LaTeX spellings mathtext lacks are rewritten to ones it draws, at draw time only (the stored link is
never changed), by _rewrite: \\le, \\ge -> \\leq, \\geq; \\tfrac -> \\frac; \\stackrel{a}{b} -> \\overset{a}{b};
\\xrightarrow{k}, \\xleftarrow{k} -> \\overset{k}{\\rightarrow}, \\overset{k}{\\leftarrow}; \\bm -> \\boldsymbol;
\\tag{n} -> a trailing \\quad(n). Dropped: \\displaystyle, \\textstyle, \\big/\\Big/\\bigg/\\Bigg (and their
l/r forms), \\label, \\nonumber, \\color, and \\textcolor{c}{x} -> x.
\\mathop{X}\\limits, \\operatorname*{n} and \\int\\limits put scripts under and over (\\sum\\limits -> \\sum); bare \\mathop{X} -> {X},
but a \\mathop name of two or more letters becomes \\operatorname.
Spaces after ^ and _ are dropped, as TeX drops them (x^ {10} is x^{10}), except inside a \\text body,
where mathtext draws them (_tighten).

\\underbrace{B} and \\overbrace{B}, with a label after _ or ^ (also as \\mathop{\\underbrace{B}}\\limits_{L}), are
laid out here too, and so is \\boxed{B}, a frame around B (no scripts after it): at the top level of a one-line
formula, several side by side if wanted (_split_braces).

Two environments are laid out here, not by mathtext (which has none): a formula is
[prefix] \\begin{E} body \\end{E} [suffix] with E = aligned or cases, exactly one environment. Rows split on
\\\\, \\\\* or \\\\[dim] (the dimension is ignored; a trailing one is ignored too; a bracket that holds
no dimension is text of the next row), cells on &; newlines and runs of spaces in the body are spaces; a [t], [b] or
[c] after \\begin{aligned} is accepted and ignored. Every cell is drawn by mathtext on its own, at computed
positions (_layout): aligned pairs its columns right, left, right, left... on one alignment point per pair,
2 em between pairs; cases is two left-aligned columns 1 em apart behind a left brace. Rows are at least
1.2 em apart. The block is centred on the math axis of the prefix. Limits: MAX_ROWS rows, MAX_PAIRS aligned
pairs (8 columns), and as many cases rows as the brace construction reaches (_brace). A binary operator that
starts a right-hand aligned cell is spaced as binary, as in TeX.

Refused with a message of their own: other environments (matrix...), \\\\ outside an environment, & beside one,
a second or nested environment, and an environment with nothing in any cell; an \\underbrace or \\overbrace that is
not at the top level (inside braces, \\left...\\right or another brace, or as a script), that is in a formula with an
environment, that has no {part} or an empty one, or whose label is missing or on the wrong side; a \\boxed that is
not at the top level or holds a brace or another \\boxed, that is in a formula with an environment, that has no
{part} or an empty one, or that has _ or ^ after it. Still refused with the parser's message: \\SI and \\ce.
"""
import io
import os
import re
from functools import lru_cache
from typing import NamedTuple
from urllib.parse import parse_qs, quote, urlparse

import matplotlib

matplotlib.use("Agg")
from matplotlib import rc_context  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.font_manager import FontProperties  # noqa: E402
from matplotlib.ft2font import FT2Font  # noqa: E402
from matplotlib.patches import PathPatch  # noqa: E402
from matplotlib.path import Path  # noqa: E402
from matplotlib.textpath import TextPath  # noqa: E402
from matplotlib.transforms import Affine2D  # noqa: E402

ROUTE = "/source/formula.png"
MAX_TEX = 400
FONT_SIZE = 28
DPI = 200
COLOR = "#1a1a1a"
_CMEX = os.path.join(matplotlib.get_data_path(), "fonts", "ttf", "cmex10.ttf")  # TeX's brace tips


class FormulaError(ValueError):
    """The expression can't be rendered; str(e) is a message for the person who typed it."""


ONE_LINE = "One line only: insert each line of a multi-line formula as its own formula."
STRAY_AMPERSAND = "An & next to an environment belongs inside it, in one of its cells."
_AMPERSAND = re.compile(r"(?<!\\)&")  # \& is a printed ampersand
_ENV_WORD = re.compile(r"\\(?:begin|end)(?![A-Za-z])")


def _is_environment(tex: str) -> bool:
    return bool(_ENV_WORD.search(tex))


def _strip(tex: str) -> str:
    """strip() that keeps the space of a trailing control space (`\\ `): a lone backslash would escape the closing $."""
    out = tex.strip()
    if (len(out) - len(out.rstrip("\\"))) % 2 and tex.rstrip() != tex:
        out += " "
    return out


def _clean(tex: str) -> str:
    tex = _strip(tex or "")
    # People paste "$...$", "$$...$$", "\(...\)" or "\[...\]"; mathtext wants the bare expression.
    for left, right in (("$$", "$$"), ("$", "$"), ("\\(", "\\)"), ("\\[", "\\]")):
        if len(tex) > len(left) + len(right) and tex.startswith(left) and tex.endswith(right):
            tex = _strip(tex[len(left):-len(right)])
            break
    if not tex:
        raise FormulaError("Type a formula first.")
    if len(tex) > MAX_TEX:
        raise FormulaError(f"That formula is {len(tex)} characters; the limit is {MAX_TEX}.")
    if not _is_environment(tex):
        if "\n" in tex or "\\\\" in tex:
            raise FormulaError(ONE_LINE)
        # a one-line formula keeps a plain & as text, as before environments were drawn ("R & D")
    if "$" in tex:
        raise FormulaError("Leave out the $ signs inside the formula.")
    return tex


def _message(e: Exception) -> str:
    lines = [ln.strip() for ln in str(e).splitlines() if ln.strip()]
    # mathtext's ParseFatalException ends with "Unknown symbol: \foo, found '\'  (at char 0), (line:1, col:1)"
    last = lines[-1] if lines else type(e).__name__
    last = re.sub(r"\s*\(at char \d+\), \(line:\d+, col:(\d+)\)", r" (at character \1)", last)
    last = re.sub(r"^\w*(Exception|Error): ", "", last)
    hint = ""
    if "\\begin" in last:
        hint = " The formula renderer lays out only the aligned and cases environments."
    return f"Can't draw this formula: {last}.{hint}"


_WORD = re.compile(r"\\([A-Za-z]+)(?![A-Za-z])")
_RENAME = {"le": "leq", "ge": "geq", "tfrac": "frac", "bm": "boldsymbol"}
_DROP = {"displaystyle", "textstyle", "nonumber"} | {
    f"{b}{s}" for b in ("big", "Big", "bigg", "Bigg") for s in ("", "l", "r")}


def _group(s: str, i: int):
    """(content, index after the closing brace) of the {...} starting at s[i] (spaces skipped); None if absent or unbalanced."""
    while i < len(s) and s[i] == " ":
        i += 1
    if i >= len(s) or s[i] != "{":
        return None
    depth, j = 0, i
    while j < len(s):
        if s[j] == "\\":  # an escaped character (\{ \}) is printed, not a brace
            j += 2
            continue
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[i + 1:j], j + 1
        j += 1
    return None


_ENDS_IN_COMMAND = re.compile(r"\\[A-Za-z]+$")


def _gap(out: list, tex: str, pos: int) -> str:
    """A space where a command was removed, only when without it a command and a letter would join into another word.

    Anywhere else a space would cost something: mathtext does not carry ^ or _ across one, and \\text draws it."""
    return " " if tex[pos:pos + 1].isalpha() and _ENDS_IN_COMMAND.search("".join(out)) else ""


# mathtext's own: it puts the scripts of these under and over without being asked
_OVERUNDER = frozenset("sum prod coprod bigcap bigcup bigsqcup bigvee bigwedge bigodot bigotimes bigoplus biguplus "
                       "lim liminf limsup sup max min".split())
_LIMITS = re.compile(r" *\\limits(?![A-Za-z]) *")
_SCRIPT_ARG = re.compile(r"\\[A-Za-z]+|[^ {}\\^_]")  # a script's argument without braces
# the command words that take arguments, by how many braced ones (\\sqrt also an optional [...] first)
_TWO_ARGS = frozenset("frac dfrac tfrac binom overset underset stackrel".split())
_ONE_ARG = frozenset("sqrt mathbb mathrm mathbf mathit mathsf mathtt mathcal mathfrak mathscr text textrm textit textbf "
                     "textsf texttt operatorname overline underline hat bar vec tilde dot ddot widehat widetilde acute "
                     "grave breve check".split())
_OPTIONAL_ARG = re.compile(r" *\[[^\]]*\]")
# a \mathop body that begins as a function's name: two or more letters, alone, braced or in \mathrm
_NAME = re.compile(r"(?:(?:\\mathrm *)?\{([A-Za-z]{2,})\}|([A-Za-z]{2,}))")


def _argument_end(s: str, word: str, i: int):
    """The index after the arguments of the command word ending at s[i]; None if a required one is missing."""
    if word == "sqrt":
        option = _OPTIONAL_ARG.match(s, i)
        i = option.end() if option else i
    for _ in range(2 if word in _TWO_ARGS else 1 if word in _ONE_ARG else 0):
        group = _group(s, i)
        if not group:
            return None
        i = group[1]
    return i


def _scripts(s: str, i: int):
    """(sub or None, sup or None, index after) of at most one _ and one ^ from s[i]; None if one lacks an argument."""
    found, end = {}, i
    while True:
        while s[i:i + 1] == " ":
            i += 1
        mark = s[i:i + 1]
        if mark not in ("_", "^"):
            return found.get("_"), found.get("^"), end
        if mark in found:
            raise FormulaError("A limit takes one _ and one ^ at most.")
        i += 1
        while s[i:i + 1] == " ":
            i += 1
        group = _group(s, i)
        if group:
            found[mark], end = group
        else:
            arg = _SCRIPT_ARG.match(s, i)
            if not arg:
                return None
            end = _argument_end(s, arg.group(0)[1:], arg.end()) if arg.group(0)[0] == "\\" else arg.end()
            if end is None:
                return None
            found[mark] = s[i:end]
        i = end


def _name(body: str):
    """(\\operatorname{L}, its scripts as _{sub}^{sup}) when a \\mathop body is a name L; None otherwise."""
    body = body.strip(" ")
    name = _NAME.match(body)
    scripts = _scripts(body, name.end()) if name else None
    if scripts is None or scripts[2] != len(body):
        return None
    tail = "".join("%s{%s}" % (mark, _rewrite(arg)) for mark, arg in zip("_^", scripts) if arg is not None)
    return "\\operatorname{%s}" % (name.group(1) or name.group(2)), tail


def _operator(word: str, tex: str, end: int):
    """(replacement, index after) for the command word ending at tex[end] when it is a \\mathop, an \\operatorname*
    or has \\limits after it; None when none of those applies or can be read."""
    star = word == "operatorname" and tex[end:end + 1] == "*"
    if word in ("mathop", "operatorname"):
        group = _group(tex, end + star)
        if not group:
            return None
        body, at = group
        name = _name(body) if word == "mathop" else None
        limits = _LIMITS.match(tex, at)
        if not limits and not star:
            if word != "mathop":
                return None
            if name:
                operator, tail = name
                return ("{%s}" % (operator + tail) if tail else operator), at
            return "{%s}" % _rewrite(body), at
    else:
        limits = _LIMITS.match(tex, end)
        if not limits:
            return None
        if word in _OVERUNDER:  # mathtext needs no \\limits here, and reads the scripts itself
            return "\\" + word + _gap(["\\" + word], tex, limits.end()), limits.end()
    scripts = _scripts(tex, limits.end() if limits else at)
    if scripts is None:
        return None
    sub, sup, after = scripts
    if word == "mathop":
        x = "".join(name) if name else _rewrite(body)
    elif word == "operatorname":
        x = "\\operatorname{%s}" % _rewrite(body)
    else:
        x = "\\" + _RENAME.get(word, word)
    if sup is not None:
        x = "\\overset{%s}{%s}" % (_rewrite(sup), x)
    if sub is not None:
        x = "\\underset{%s}{%s}" % (_rewrite(sub), x)
    return ("{%s}" % x if sub is None and sup is None else x), after


def _rewrite(tex: str) -> str:
    """Rewrite the simple LaTeX spellings mathtext lacks into ones it draws; anything unclear is left for mathtext to report."""
    out, tags, pos = [], [], 0
    while True:
        m = _WORD.search(tex, pos)
        if not m:
            out.append(tex[pos:])
            break
        out.append(tex[pos:m.start()])
        word, end = m.group(1), m.end()
        first = _group(tex, end)
        second = _group(tex, first[1]) if first else None
        pos = end
        operator = _operator(word, tex, end)
        if operator:
            out.append(operator[0])
            pos = operator[1]
        elif word in _RENAME:
            out.append("\\" + _RENAME[word])
        elif word in _DROP:
            pass  # what follows a dropped word is never a letter, so nothing can join
        elif word in ("label", "color") and first:
            pos = first[1]
            out.append(_gap(out, tex, pos))
        elif word == "tag" and first:
            tags.append(_rewrite(first[0]))
            pos = first[1]
            out.append(_gap(out, tex, pos))
        elif word == "textcolor" and second:
            out.append("{" + _rewrite(second[0]) + "}")  # braces keep a script's argument whole
            pos = second[1]
        elif word == "stackrel" and second:
            out.append("\\overset{%s}{%s}" % (_rewrite(first[0]), _rewrite(second[0])))
            pos = second[1]
        elif word in ("xrightarrow", "xleftarrow") and first:
            arrow = "rightarrow" if word == "xrightarrow" else "leftarrow"
            out.append("\\overset{%s}{\\%s}" % (_rewrite(first[0]), arrow))
            pos = first[1]
        else:
            out.append(m.group(0))
    result = "".join(out)
    if tags:
        result = f"{result.rstrip()} \\quad({tags[-1]})"
    return result


_SCRIPT_SPACE = re.compile(r"(?<!\\)([\^_])\s+")  # a ^ or _ that is not escaped, and the spaces after it
_TEXT = re.compile(r"\\text")  # \textrm and the like never match: _group needs a brace after the name (spaces allowed), not more letters


def _tighten(tex: str) -> str:
    """Drop the spaces after ^ and _, as TeX does: mathtext would lose the script, so x^ {10} drew its 10 unraised.

    A \\text body keeps its spaces, because mathtext draws them there."""
    out, pos = [], 0
    for m in _TEXT.finditer(tex):
        group = _group(tex, m.end()) if m.start() >= pos else None
        if group:
            out.append(_SCRIPT_SPACE.sub(r"\1", tex[pos:m.start()]))
            out.append(tex[m.start():group[1]])
            pos = group[1]
    out.append(_SCRIPT_SPACE.sub(r"\1", tex[pos:]))
    return "".join(out)


@lru_cache(maxsize=256)
def _render(tex: str) -> bytes:
    with rc_context({"mathtext.fontset": "cm"}):
        fig = Figure()
        fig.text(0, 0, f"${tex}$", fontsize=FONT_SIZE, color=COLOR)
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=DPI, transparent=True, bbox_inches="tight", pad_inches=0.04)
    return buf.getvalue()


# ---- environments: aligned and cases, laid out here and drawn cell by cell -------------------------------------

MAX_ROWS = 8
MAX_PAIRS = 4
AXIS = 0.25  # the math axis above the baseline, in em
THIN = 0.17  # prefix/suffix to block, em
PAIR_GAP = 2.0  # aligned: between right/left pairs, em
CASES_GAP = 1.0  # cases: between the two columns, em
BRACE_GAP = 0.2  # cases: brace to block, em
MIN_PITCH = 1.2  # row baseline to row baseline, em
ROW_PAD = 0.25  # least space between one row's depth and the next row's height, em
EM = float(FONT_SIZE)  # points
_ENV_TAG = re.compile(r"\\(begin|end)\s*\{([^}]*)\}")
_LEFT = re.compile(r"\\left(?![A-Za-z])")
_RIGHT = re.compile(r"\\right(?![A-Za-z])")
# \\, \\*, \\[dim] and \\*[dim] break a row; the star and the option must follow the \\ at once (\\ [a,b] keeps its bracket).
# The bracket is an option only when it holds a TeX dimension or a length command; otherwise it starts the next row.
_DIMENSION = r"[+-]?\s*(?:\d+(?:\.\d*)?|\.\d+)\s*(?:pt|em|ex|mm|cm|in|bp|pc|dd|cc|sp|mu)"
_LENGTH = (r"\\(?:jot|baselineskip|lineskip|parskip|parindent|smallskipamount|medskipamount|bigskipamount"
           r"|arraycolsep|tabcolsep|itemsep|parsep|topsep|partopsep)")
_ROW_BREAK = re.compile(rf"\\\\\*?(?:\[\s*(?:{_DIMENSION}|{_LENGTH})\s*\])?")
# an operator that TeX spaces as binary after the {} that aligned puts before a right-hand cell
_BINARY_START = re.compile(r"(?:[+*-]|\\(?:pm|mp|times|cdot|div|ast|star|circ|bullet|oplus|ominus|otimes|odot"
                           r"|cup|cap|sqcup|sqcap|vee|wedge|setminus)(?![A-Za-z]))")
_OPTION = re.compile(r"^\s*\[[tbc]\]")


class Placement(NamedTuple):
    role: str  # "prefix", "suffix" or "cell"
    row: int
    col: int
    x: float  # points, left edge of the piece
    y: float  # points, baseline, up


class Layout(NamedTuple):
    pieces: tuple
    brace: tuple  # (x, y_baseline) or None
    centre: float  # y of the block's centre
    rows: tuple  # baseline y of each row


def _row_baselines(rows):
    """Baseline y of each row, the first at 0 and going down; and the block's top and bottom (y)."""
    heights = [max([c[1] for c in r] + [0.0]) for r in rows]
    depths = [max([c[2] for c in r] + [0.0]) for r in rows]
    ys = [0.0]
    for i in range(1, len(rows)):
        ys.append(ys[-1] - max(MIN_PITCH * EM, depths[i - 1] + heights[i] + ROW_PAD * EM))
    return ys, ys[0] + heights[0], ys[-1] - depths[-1]


def _layout(kind, rows, prefix, suffix, brace=None):
    """Where every piece goes. rows is a list of rows of (width, height, depth) in points, one per cell (an empty
    cell is (0, 0, 0)); prefix, suffix and brace are such triples or None. Returns a Layout: x, y per piece,
    y up, the prefix's baseline at 0 and the block centred AXIS em above it."""
    ys, top, bottom = _row_baselines(rows)
    shift = AXIS * EM - (top + bottom) / 2  # moves the block's centre onto the axis
    ys = [y + shift for y in ys]
    cols = max(len(r) for r in rows)
    pieces, x = [], 0.0
    if prefix and prefix[0] > 0:
        pieces.append(Placement("prefix", 0, 0, 0.0, 0.0))
        x = prefix[0] + THIN * EM
    brace_at = None
    if kind == "cases":
        if brace:
            # the brace's box is centred on the block's centre
            brace_at = (x, AXIS * EM - (brace[1] - brace[2]) / 2)
            x += brace[0] + BRACE_GAP * EM
        widths = [max([r[c][0] for r in rows if len(r) > c] + [0.0]) for c in range(cols)]
        starts = [x]
        for c in range(1, cols):
            starts.append(starts[-1] + widths[c - 1] + CASES_GAP * EM)
        for i, r in enumerate(rows):
            for c, m in enumerate(r):
                pieces.append(Placement("cell", i, c, starts[c], ys[i]))
        end = starts[-1] + widths[-1]
    else:
        end = x
        for k in range(0, cols, 2):
            right = max([r[k][0] for r in rows if len(r) > k] + [0.0])
            left = max([r[k + 1][0] for r in rows if len(r) > k + 1] + [0.0])
            point = x + right  # the alignment point of this pair
            for i, r in enumerate(rows):
                if len(r) > k:
                    pieces.append(Placement("cell", i, k, point - r[k][0], ys[i]))
                if len(r) > k + 1:
                    pieces.append(Placement("cell", i, k + 1, point, ys[i]))
            end = point + left
            x = end + PAIR_GAP * EM
    if suffix and suffix[0] > 0:
        pieces.append(Placement("suffix", 0, 0, end + THIN * EM, 0.0))
    return Layout(tuple(pieces), brace_at, AXIS * EM, tuple(ys))


def _split_environment(tex):
    """(kind, prefix, rows of cell source, suffix) of a formula with one aligned or cases environment."""
    found = _ENV_TAG.findall(tex)
    begins = [n for w, n in found if w == "begin"]
    if len(begins) > 1:
        raise FormulaError("One environment per formula: a second or a nested \\begin isn't laid out.")
    if len(found) != 2 or [w for w, _ in found] != ["begin", "end"] or found[0][1] != found[1][1]:
        raise FormulaError("Every \\begin needs its own \\end, and the names must match.")
    kind = found[0][1].strip()
    if kind not in ("aligned", "cases"):
        raise FormulaError("Can't draw this formula: only the aligned and cases environments are laid out"
                           + (f", not {kind}." if re.fullmatch(r"\w{1,20}\*?", kind) else "."))
    begin, end = list(_ENV_TAG.finditer(tex))
    prefix, body, suffix = tex[:begin.start()], tex[begin.end():end.start()], tex[end.end():]
    if len(_LEFT.findall(prefix)) > len(_RIGHT.findall(prefix)) or len(_RIGHT.findall(suffix)) > len(_LEFT.findall(suffix)):
        raise FormulaError("A \\left ... \\right pair can't reach around an environment; "
                           "put the brackets inside the cells, or leave them out.")
    for outside in (prefix, suffix):
        if "\n" in outside or "\\\\" in outside:
            raise FormulaError(ONE_LINE)
        if _AMPERSAND.search(outside):
            raise FormulaError(STRAY_AMPERSAND)
    if kind == "aligned":
        body = _OPTION.sub("", body, count=1)
    body = _strip(re.sub(r"\s+", " ", body))
    rows = [[_strip(c) for c in _AMPERSAND.split(r)] for r in _ROW_BREAK.split(body)]
    if len(rows) > 1 and rows[-1] == [""]:
        rows.pop()  # a trailing \\ before \end is not a row
    if not any(c for r in rows for c in r):
        raise FormulaError(f"The {kind} environment is empty.")
    if len(rows) > MAX_ROWS:
        raise FormulaError(f"At most {MAX_ROWS} rows in an environment; this one has {len(rows)}.")
    widest = max(len(r) for r in rows)
    if kind == "aligned" and widest > 2 * MAX_PAIRS:
        raise FormulaError(f"At most {MAX_PAIRS} aligned pairs (8 columns, separated by &); this has {widest}.")
    if kind == "cases" and widest > 2:
        raise FormulaError("A cases row has at most two cells: the value and its condition.")
    return kind, _strip(prefix), rows, _strip(suffix)


@lru_cache(maxsize=512)
def _measure(tex, size=FONT_SIZE):
    """(width, height above the baseline, depth) in points of one mathtext string; (0, 0, 0) when empty."""
    if not tex:
        return (0.0, 0.0, 0.0)
    from matplotlib.mathtext import MathTextParser

    with rc_context({"mathtext.fontset": "cm"}):
        w, h, d, _, _ = MathTextParser("path").parse(f"${tex}$", dpi=DPI, prop=FontProperties(size=size))
    k = 72.0 / DPI
    return (w * k, (h - d) * k, d * k)


# Invisible contents for the cases brace, found by search: \\left\\{ <contents> \\right. grows with what it holds, and
# stacks of \\genfrac{}{}{0}{<style>}{\\phantom{..}}{\\phantom{..}} hold nothing but height. Consecutive entries are
# at most 1.2 times apart from 0.9 em up (the first is the single \\phantom{x}); the tallest draws about 21 em.
_BRACE_CONTENTS = (
    '\\phantom{x}',
    '\\genfrac{}{}{0}{1}{\\phantom{x}}{\\phantom{x}}',
    '\\phantom{\\frac{a}{b}}',
    '\\genfrac{}{}{0}{1}{\\phantom{x}}{\\phantom{\\frac{a}{b}}}',
    '\\genfrac{}{}{0}{1}{\\phantom{x}}{\\genfrac{}{}{0}{1}{\\phantom{x}}{\\genfrac{}{}{0}{1}{\\phantom{x}}{\\phantom{\\frac{a}{b}}}}}',
    '\\genfrac{}{}{0}{1}{\\phantom{\\frac{a}{b}}}{\\genfrac{}{}{0}{1}{\\phantom{x}}{\\phantom{\\frac{a}{b}}}}',
    '\\genfrac{}{}{0}{1}{\\phantom{x}}{\\phantom{\\int}}',
    '\\genfrac{}{}{0}{1}{\\phantom{\\frac{a}{b}}}{\\phantom{\\int}}',
    '\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{\\frac{a}{b}}}{\\phantom{x}}}{\\phantom{x}}',
    '\\genfrac{}{}{0}{1}{\\phantom{\\int}}{\\genfrac{}{}{0}{1}{\\genfrac{}{}{0}{1}{\\phantom{x}}{\\phantom{\\frac{a}{b}}}}{\\genfrac{}{}{0}{1}{\\phantom{x}}{\\phantom{\\int}}}}',
    '\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{x}}{\\genfrac{}{}{0}{0}{\\phantom{x}}{\\phantom{x}}}}{\\phantom{\\frac{a}{b}}}',
    '\\genfrac{}{}{0}{0}{\\phantom{x}}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{x}}{\\phantom{x}}}{\\genfrac{}{}{0}{0}{\\phantom{x}}{\\phantom{x}}}}',
    '\\genfrac{}{}{0}{0}{\\phantom{\\frac{a}{b}}}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{\\frac{a}{b}}}{\\phantom{x}}}{\\genfrac{}{}{0}{0}{\\phantom{\\frac{a}{b}}}{\\phantom{x}}}}',
    '\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{x}}{\\phantom{x}}}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}',
    '\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\frac{a}{b}}}}{\\genfrac{}{}{0}{0}{\\phantom{x}}{\\phantom{x}}}}',
    '\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{\\frac{a}{b}}}{\\phantom{x}}}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{\\frac{a}{b}}}{\\phantom{\\frac{a}{b}}}}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}}',
    '\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{x}}{\\phantom{x}}}{\\genfrac{}{}{0}{0}{\\phantom{\\frac{a}{b}}}{\\phantom{x}}}}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}}',
    '\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{x}}{\\phantom{x}}}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{x}}{\\phantom{x}}}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}}',
    '\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{x}}{\\phantom{\\int}}}{\\genfrac{}{}{0}{0}{\\phantom{x}}{\\phantom{\\int}}}}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}}',
    '\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{\\frac{a}{b}}}{\\phantom{\\int}}}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}}',
    '\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}}{\\genfrac{}{}{0}{0}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}{\\genfrac{}{}{0}{0}{\\phantom{\\int}}{\\phantom{\\int}}}}',
)


@lru_cache(maxsize=1)
def _brace_ladder():
    """[(drawn height in points, tex, (width, height above baseline, depth))] of every brace, shortest first."""
    out = []
    for c in _BRACE_CONTENTS:
        tex = r"\left\{ %s \right." % c
        m = _measure(tex)
        out.append((m[1] + m[2], tex, m))
    return sorted(out)


def _brace(height):
    """(tex, metrics) of the shortest brace at least height points tall, or None when none reaches it."""
    for total, tex, m in _brace_ladder():
        if total >= height:
            return tex, m
    return None


class Piece(NamedTuple):
    role: str  # "prefix", "suffix", "cell" or "brace"
    row: int
    col: int
    text: str  # the mathtext drawn there
    x: float  # points, left edge
    y: float  # points, baseline, up
    size: tuple  # (width, height, depth) in points


def _compose(tex: str):
    """(Layout, pieces) of an environment formula: what _figure draws and where."""
    kind, prefix, rows, suffix = _split_environment(tex)
    fix = lambda s: _tighten(_rewrite(s)) if s else ""  # noqa: E731
    cells = [[fix(c) for c in r] for r in rows]
    if kind == "aligned":
        cells = [["{}" + c if i % 2 and _BINARY_START.match(c) else c for i, c in enumerate(r)] for r in cells]
    prefix, suffix = fix(prefix), fix(suffix)
    metrics = [[_measure(c) for c in r] for r in cells]
    pm, sm = _measure(prefix), _measure(suffix)
    brace = brace_tex = None
    if kind == "cases":
        _, top, bottom = _row_baselines(metrics)
        picked = _brace(top - bottom)
        if picked is None:
            raise FormulaError("The cases brace can't reach this tall a block; use fewer or shorter rows.")
        brace_tex, brace = picked
    layout = _layout(kind, metrics, pm, sm, brace)
    pieces = []
    for p in layout.pieces:
        text = prefix if p.role == "prefix" else suffix if p.role == "suffix" else cells[p.row][p.col]
        size = pm if p.role == "prefix" else sm if p.role == "suffix" else metrics[p.row][p.col]
        pieces.append(Piece(p.role, p.row, p.col, text, p.x, p.y, size))
    if layout.brace:
        pieces.append(Piece("brace", 0, 0, brace_tex, layout.brace[0], layout.brace[1], brace))
    return layout, tuple(pieces)


def _figure(pieces):
    """A figure with every piece at its place. Positions are in figure coordinates: savefig's tight bbox moves
    only those, so anything placed by another transform is cut off."""
    fig = Figure()
    w_in, h_in = fig.get_size_inches()
    for _, _, _, s, x, y, _ in pieces:
        if s:
            fig.text(x / 72 / w_in, y / 72 / h_in, f"${s}$", fontsize=FONT_SIZE, color=COLOR, va="baseline")
    return fig


@lru_cache(maxsize=256)
def _render_environment(tex: str) -> bytes:
    _, pieces = _compose(tex)
    with rc_context({"mathtext.fontset": "cm"}):
        buf = io.BytesIO()
        _figure(pieces).savefig(buf, format="png", dpi=DPI, transparent=True, bbox_inches="tight", pad_inches=0.04)
    return buf.getvalue()


# ---- blocks: horizontal braces and boxes ----------------------------------------------------------------------
# mathtext has no \underbrace, \overbrace or \boxed, so the line is drawn with a blank of each block's width in it,
# and the block's parts are placed over that blank: B, then a brace and its label, or a frame. The brace is TeX's:
# four tips from cmex10 and two rules. The frame is \fbox's: 3 pt of space inside a 0.4 pt rule, at 10 pt.

SCRIPT = 0.7  # a label's size, as a share of FONT_SIZE: mathtext's script shrink
BODY_GAP = 0.3  # body to brace ink, em
LABEL_GAP = 0.17  # brace ink to label box, em
_BRACE_COMMAND = re.compile(r"\\(under|over)brace(?![A-Za-z])")
_UNDER_TIPS = (0x7c, None, 0x7b, 0x7a, None, 0x7d)  # TeX's \upbracefill; None is a rule
_OVER_TIPS = (0x7a, None, 0x7d, 0x7c, None, 0x7b)  # \downbracefill
BRACE_PLACE = ("An \\underbrace or \\overbrace is drawn only at the top level of a formula: not inside braces, "
               "\\frac, \\sqrt, \\left…\\right or another brace, and not as a script.")
BRACE_ENVIRONMENT = "An \\underbrace or \\overbrace isn't drawn in a formula with an environment."
BRACE_SIDE = "An \\underbrace takes its label below it, with _, and an \\overbrace above it, with ^."

BOX_SEP = 0.3  # body to the inside of the frame, em
BOX_RULE = 0.04  # the frame's thickness, em
_BOX_COMMAND = re.compile(r"\\boxed(?![A-Za-z])")
BOX_PLACE = ("A \\boxed is drawn only at the top level of a formula: not inside braces, \\frac, \\sqrt, "
             "\\left…\\right or a brace, and not as a script.")
BOX_ENVIRONMENT = "A \\boxed isn't drawn in a formula with an environment."
BOX_PART = "A \\boxed needs its part in braces, such as \\boxed{x = 1}."
BOX_EMPTY = "A \\boxed needs something in its braces."
BOX_SCRIPT = "A \\boxed takes no _ or ^ after it."


class Brace(NamedTuple):
    over: bool
    body: str
    label: str  # "" when there is none


class Boxed(NamedTuple):
    body: str


class Box(NamedTuple):
    """One frame with its body, in points; x from the block's left edge, y up from the line's baseline."""
    width: float
    body_x: float
    bottom: float
    top: float


class Framed(NamedTuple):
    x: float
    width: float
    bottom: float
    top: float


class Block(NamedTuple):
    """One brace with its body and label, in points; x from the block's left edge, y up from the line's baseline."""
    width: float
    brace_width: float
    body_x: float
    brace_x: float
    brace_y: float
    label_x: float
    label_y: float
    rule: float  # the length of each of the two rules


class Text(NamedTuple):
    role: str  # "line", "body" or "label"
    text: str
    x: float
    y: float
    fontsize: float
    size: tuple  # (width, height, depth) in points


class Drawn(NamedTuple):
    over: bool
    x: float
    y: float
    width: float


def _word_brace(word, tex, end):
    """(over, index after) when the command word ending at tex[end] starts a brace in either of its forms, else None.
    The index is after the brace's own group, or after the \\mathop group and its \\limits."""
    if word in ("underbrace", "overbrace"):
        group = _group(tex, end)
        return word == "overbrace", group[0] if group else None, group[1] if group else end
    if word != "mathop":
        return None
    outer = _group(tex, end)
    if not outer:
        return None
    inner = outer[0].strip(" ")
    m = _BRACE_COMMAND.match(inner)
    group = _group(inner, m.end()) if m else None
    if not group or inner[group[1]:].strip(" "):
        return None
    limits = _LIMITS.match(tex, outer[1])
    return m.group(1) == "over", group[0], limits.end() if limits else outer[1]


# the end of the text before a brace: a ^ or _ that is not escaped, or a command word (\\sqrt may have its [...])
_SCRIPT_MARK = re.compile(r"(?<!\\)(?:\\\\)*[\^_]\Z")
_LAST_COMMAND = re.compile(r"\\(?:(sqrt) *\[[^\]]*\]|([A-Za-z]+))\Z")


def _last_group_start(text: str):
    """Where the {...} group that ends text starts; None when text doesn't end with one. Escaped braces are text."""
    opened, i = [], 0
    while i < len(text):
        if text[i] == "\\":
            i += 2
            continue
        if text[i] == "{":
            opened.append(i)
        elif text[i] == "}" and opened:
            start = opened.pop()
            if i == len(text) - 1:
                return start
        i += 1
    return None


def _takes_the_next(before: str) -> bool:
    """Whether what follows this text is an argument: of ^ or _, of a command that takes one, or the second argument
    of a command that takes two, such as \\overset{a} or \\frac{a}."""
    before = before.rstrip()
    command = _LAST_COMMAND.search(before)
    if _SCRIPT_MARK.search(before) or (command and (command.group(1) or command.group(2)) in _ONE_ARG | _TWO_ARGS):
        return True
    start = _last_group_start(before)
    command = _LAST_COMMAND.search(before[:start].rstrip()) if start is not None else None
    return bool(command and command.group(2) in _TWO_ARGS)


def _split_braces(tex):
    """(texts, blocks) of a formula with braces or boxes: len(texts) == len(blocks) + 1; a block is a Brace or Boxed."""
    texts, braces = [], []
    depth = left = start = i = 0
    while i < len(tex):
        if tex[i] != "\\":
            depth += {"{": 1, "}": -1}.get(tex[i], 0)
            i += 1
            continue
        m = _WORD.match(tex, i)
        if not m:
            i += 2  # an escaped character (\{ \}) is printed, not a brace
            continue
        word, end = m.group(1), m.end()
        left += (word == "left") - (word == "right")
        if word == "boxed":
            before = tex[start:i]
            if depth or left or _takes_the_next(before):
                raise FormulaError(BOX_PLACE)
            group = _group(tex, end)
            if not group:
                raise FormulaError(BOX_PART)
            body, i = group
            if not body.strip():
                raise FormulaError(BOX_EMPTY)
            if _BRACE_COMMAND.search(body) or _BOX_COMMAND.search(body):
                raise FormulaError(BOX_PLACE)
            if tex[i:].lstrip().startswith(("^", "_")):
                raise FormulaError(BOX_SCRIPT)
            texts.append(before)
            braces.append(Boxed(body))
            start = i
            continue
        found = _word_brace(word, tex, end)
        if not found:
            i = end
            continue
        over, body, at = found
        before = tex[start:i]
        if depth or left or _takes_the_next(before):
            raise FormulaError(BRACE_PLACE)
        name, mark = ("\\overbrace", "^") if over else ("\\underbrace", "_")
        if body is None:
            raise FormulaError(f"An {name} needs its part in braces, such as {name}{{a+b}}{mark}{{n}}.")
        if not body.strip():
            raise FormulaError(f"An {name} needs something in its braces.")
        scripts = _scripts(tex, at)
        if scripts is None:
            raise FormulaError(f"An {name} needs its label after {mark}, such as {name}{{a+b}}{mark}{{n}}.")
        sub, sup, i = scripts
        if (sub if over else sup) is not None:
            raise FormulaError(BRACE_SIDE)
        label = (sup if over else sub) or ""
        if _BRACE_COMMAND.search(body) or _BRACE_COMMAND.search(label):
            raise FormulaError(BRACE_PLACE)
        if _BOX_COMMAND.search(body) or _BOX_COMMAND.search(label):
            raise FormulaError(BOX_PLACE)
        texts.append(before)
        braces.append(Brace(over, body, label))
        start = i
    texts.append(tex[start:])
    return texts, braces


@lru_cache(maxsize=1)
def _tips():
    """(advance, ink bottom, ink top, rule height) of the brace tips at FONT_SIZE, in points."""
    font = FT2Font(_CMEX)
    font.set_size(FONT_SIZE, 72)
    extents = [_tip(code, 0.0).get_extents() for code in _UNDER_TIPS if code]
    return (font.load_char(0x7a).linearHoriAdvance / 65536, min(e.y0 for e in extents),
            max(e.y1 for e in extents), _tip(0x7a, 0.0).get_extents().y1)


def _tip(code, x):
    return TextPath((x, 0), chr(code), size=FONT_SIZE, prop=FontProperties(fname=_CMEX))


def _block(body, label, over):
    """The Block of one brace. body and label are (width, height, depth) in points; label is None without one."""
    advance, bottom, top, _ = _tips()
    bw = max(body[0], 4 * advance)
    width = max(bw, label[0] if label else 0.0)
    if over:
        brace_y = body[1] + BODY_GAP * EM - bottom
        label_y = brace_y + top + LABEL_GAP * EM + label[2] if label else 0.0
    else:
        brace_y = -body[2] - BODY_GAP * EM - top
        label_y = brace_y + bottom - LABEL_GAP * EM - label[1] if label else 0.0
    return Block(width, bw, (width - body[0]) / 2, (width - bw) / 2, brace_y,
                 (width - label[0]) / 2 if label else 0.0, label_y, (bw - 4 * advance) / 2)


def _brace_path(width, over):
    """One horizontal brace of this width as a single path, in points from its left end on the rules' lower edge."""
    advance, _, _, height = _tips()
    rule = (width - 4 * advance) / 2
    parts, x = [], 0.0
    for code in _OVER_TIPS if over else _UNDER_TIPS:
        if code:
            parts.append(_tip(code, x))
            x += advance
        else:
            # wound as the font's outlines are: the other way, the overlap with a tip would be left unfilled
            parts.append(Path([(x, 0), (x, height), (x + rule, height), (x + rule, 0), (x, 0)],
                              [Path.MOVETO, Path.LINETO, Path.LINETO, Path.LINETO, Path.CLOSEPOLY]))
            x += rule
    return Path.make_compound_path(*parts)


def _box(body):
    """The Box around a body of (width, height, depth) in points."""
    pad = (BOX_SEP + BOX_RULE) * EM
    return Box(body[0] + 2 * pad, pad, -body[2] - pad, body[1] + pad)


def _box_path(width, bottom, top):
    """The frame as one path, in points from its left edge on the baseline: the outer rectangle, and the inner one
    wound the other way so that the inside is left unfilled."""
    rule = BOX_RULE * EM
    outer = [(0, bottom), (width, bottom), (width, top), (0, top), (0, bottom)]
    inner = [(rule, bottom + rule), (rule, top - rule), (width - rule, top - rule), (width - rule, bottom + rule),
             (rule, bottom + rule)]
    codes = [Path.MOVETO, Path.LINETO, Path.LINETO, Path.LINETO, Path.CLOSEPOLY]
    return Path.make_compound_path(Path(outer, codes), Path(inner, codes))


_TAG_WORD = re.compile(r"\\tag(?![A-Za-z])")


def _pull_tags(tex: str):
    """(tex without its \\tag{...}s, the last tag's text or None). Each piece around the braces is rewritten on its own,
    so the tag is taken out first and put at the end of the whole line, where _rewrite puts it in a formula without one."""
    out, tags, pos = [], [], 0
    for m in _TAG_WORD.finditer(tex):
        group = _group(tex, m.end()) if m.start() >= pos else None
        if group:
            out.append(tex[pos:m.start()])
            tags.append(group[0])
            pos = group[1]
            out.append(_gap(out, tex, pos))
    out.append(tex[pos:])
    return "".join(out), (tags[-1] if tags else None)


def _compose_braces(tex):
    """(texts, blocks) of a formula with braces or boxes: what _brace_figure draws and where."""
    if _is_environment(tex):
        raise FormulaError(BRACE_ENVIRONMENT if _BRACE_COMMAND.search(tex) else BOX_ENVIRONMENT)
    tex, tag = _pull_tags(tex)
    segments, found = _split_braces(tex)
    fix = lambda s: _tighten(_rewrite(s)) if s.strip() else ""  # noqa: E731
    line, texts, braces = fix(segments[0]), [], []
    for brace, after in zip(found, segments[1:]):
        if isinstance(brace, Boxed):
            body = fix(brace.body)
            bm = _measure(body)
            if bm[0] <= 0:  # blanks only, such as {} or a lone \displaystyle
                raise FormulaError(BOX_EMPTY)
            box = _box(bm)
            x = _measure(line + "{}")[0]
            texts.append(Text("body", body, x + box.body_x, 0.0, FONT_SIZE, bm))
            braces.append(Framed(x, box.width, box.bottom, box.top))
            line += "{\\hspace{%.4f}}" % (box.width / EM) + fix(after)
            continue
        body, label = fix(brace.body), fix(brace.label)
        bm = _measure(body)
        lm = _measure(label, size=FONT_SIZE * SCRIPT) if label else None
        block = _block(bm, lm, brace.over)
        x = _measure(line + "{}")[0]
        texts.append(Text("body", body, x + block.body_x, 0.0, FONT_SIZE, bm))
        if label:
            texts.append(Text("label", label, x + block.label_x, block.label_y, FONT_SIZE * SCRIPT, lm))
        braces.append(Drawn(brace.over, x + block.brace_x, block.brace_y, block.brace_width))
        line += "{\\hspace{%.4f}}" % (block.width / EM) + fix(after)
    if tag is not None:
        line = f"{line.rstrip()} \\quad({_tighten(_rewrite(tag))})"
    return (Text("line", line, 0.0, 0.0, FONT_SIZE, _measure(line)), *texts), tuple(braces)


def _brace_figure(texts, braces):
    """A figure with the texts, braces and frames at their places, in figure coordinates (see _figure)."""
    fig = Figure()
    w_in, h_in = fig.get_size_inches()
    for t in texts:
        fig.text(t.x / 72 / w_in, t.y / 72 / h_in, f"${t.text}$", fontsize=t.fontsize, color=COLOR, va="baseline")
    for b in braces:
        if isinstance(b, Framed):
            path, y = _box_path(b.width, b.bottom, b.top), 0.0
        else:
            path, y = _brace_path(b.width, b.over), b.y
        points = Affine2D().translate(b.x, y).scale(1 / 72 / w_in, 1 / 72 / h_in)
        fig.add_artist(PathPatch(path, transform=points + fig.transFigure,
                                 facecolor=COLOR, edgecolor="none", linewidth=0))
    return fig


@lru_cache(maxsize=256)
def _render_braces(tex: str) -> bytes:
    with rc_context({"mathtext.fontset": "cm"}):
        texts, braces = _compose_braces(tex)
        buf = io.BytesIO()
        _brace_figure(texts, braces).savefig(
            buf, format="png", dpi=DPI, transparent=True, bbox_inches="tight", pad_inches=0.04)
    return buf.getvalue()


def render_formula(tex: str) -> bytes:
    """PNG bytes (transparent background, dark text) for one LaTeX expression; FormulaError when it can't."""
    tex = _clean(tex)
    try:
        if _BRACE_COMMAND.search(tex) or _BOX_COMMAND.search(tex):
            return _render_braces(tex)
        if _is_environment(tex):
            return _render_environment(tex)
        return _render(_tighten(_rewrite(tex)))
    except FormulaError:
        raise
    except Exception as e:  # mathtext raises ValueError/ParseFatalException with a parser message
        raise FormulaError(_message(e)) from None


def formula_link(tex: str) -> str:
    """The api-relative link stored in markdown. Parentheses are encoded so the markdown link stays intact."""
    return f"{ROUTE}?tex={quote(tex, safe='')}"


def texs_from_ref(ref: str):
    """Every LaTeX expression behind a formula link, in order; None when ref is not a formula link.
    One link may carry several (?tex=a&tex=b): the export stacks a section's formulas into one figure."""
    try:
        parsed = urlparse((ref or "").strip())
    except ValueError:
        return None
    if not parsed.path.endswith(ROUTE):
        return None
    values = parse_qs(parsed.query).get("tex")
    return values or None


def tex_from_ref(ref: str):
    """The LaTeX behind a stored formula link (relative or absolute), or None when ref is not one."""
    values = texs_from_ref(ref)
    return values[0] if values else None


def merge_formula_refs(refs):
    """One link that stacks every formula in refs, or None unless every ref is a formula link."""
    texs = []
    for ref in refs:
        found = texs_from_ref(ref)
        if found is None:
            return None
        texs.extend(found)
    return ROUTE + "?" + "&".join(f"tex={quote(t, safe='')}" for t in texs)


STACK_GAP = 0.35  # gap between stacked formulas, as a share of the tallest one's height


def render_stack(texs) -> bytes:
    """PNG with each expression on its own line, centred, transparent; FormulaError for the first that fails."""
    from PIL import Image  # matplotlib depends on Pillow

    if len(texs) == 1:
        return render_formula(texs[0])
    images = [Image.open(io.BytesIO(render_formula(t))).convert("RGBA") for t in texs]
    gap = int(max(i.height for i in images) * STACK_GAP)
    width = max(i.width for i in images)
    height = sum(i.height for i in images) + gap * (len(images) - 1)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    y = 0
    for i in images:
        canvas.paste(i, ((width - i.width) // 2, y))
        y += i.height + gap
    buf = io.BytesIO()
    canvas.save(buf, format="PNG", dpi=(DPI, DPI))
    return buf.getvalue()


def with_formulas(resolve_image):
    """Wrap an export image resolver so formula links render instead of being looked up as source assets."""
    def resolve(ref):
        texs = texs_from_ref(ref)
        if texs is None:
            return resolve_image(ref)
        try:
            return render_stack(texs)
        except FormulaError:
            return None  # the export reports an image it couldn't resolve, as for any other
    return resolve
