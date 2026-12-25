"""Formulas as images: LaTeX rendered to a PNG by matplotlib's built-in math renderer (mathtext).

A formula is stored in the section's markdown as an ordinary image whose link carries its source:

    ![F_n = \\sqrt{K/M}](/source/formula.png?tex=F_n%20%3D%20%5Csqrt%7BK%2FM%7D)

The api renders that link on request (for the editor and the previews) and the deck export renders it the
same way, so no image is stored anywhere. mathtext is a parser, not a TeX engine: no files, no shell, no
network. It covers fractions, roots, Greek letters, sub- and superscripts, accents, \\text and most symbols.

A few LaTeX spellings mathtext lacks are rewritten to ones it draws, at draw time only (the stored link is
never changed), by _rewrite: \\le, \\ge -> \\leq, \\geq; \\tfrac -> \\frac; \\stackrel{a}{b} -> \\overset{a}{b};
\\xrightarrow{k}, \\xleftarrow{k} -> \\overset{k}{\\rightarrow}, \\overset{k}{\\leftarrow}; \\bm -> \\boldsymbol;
\\tag{n} -> a trailing \\quad(n); \\substack{a \\\\ b} -> rows stacked with \\genfrac (at most MAX_ROWS). The
stack's box holds a blank, which render_formula trims from the image (_trim) and an environment leaves out of its
row spacing (_ink_measure); a \\left ... \\right pair still grows to cover it. Dropped: \\displaystyle,
\\textstyle, \\big/\\Big/\\bigg/\\Bigg (and their l/r forms), \\label, \\nonumber, \\color, and \\textcolor{c}{x} -> x.
Spaces after ^ and _ are dropped, as TeX drops them (x^ {10} is x^{10}), except inside a \\text body,
where mathtext draws them (_tighten).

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

Refused with a message of their own: other environments (matrix...), \\\\ outside an environment and \\substack, & beside one,
a second or nested environment, and an environment with nothing in any cell. Still refused with the parser's
message: \\boxed, \\underbrace/\\overbrace, \\SI and \\ce.
"""
import io
import re
from functools import lru_cache
from typing import NamedTuple
from urllib.parse import parse_qs, quote, urlparse

import matplotlib

matplotlib.use("Agg")
from matplotlib import rc_context  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

ROUTE = "/source/formula.png"
MAX_TEX = 400
FONT_SIZE = 28
DPI = 200
COLOR = "#1a1a1a"
MAX_ROWS = 8  # in an environment, and in a \\substack


class FormulaError(ValueError):
    """The expression can't be rendered; str(e) is a message for the person who typed it."""


ONE_LINE = "One line only: insert each line of a multi-line formula as its own formula."
STRAY_AMPERSAND = "An & next to an environment belongs inside it, in one of its cells."
SUBSTACK_EMPTY = r"\substack needs rows, such as \substack{i<n \\ j<m}."
SUBSTACK_ROWS = f"A \\substack can hold at most {MAX_ROWS} rows."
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
        if "\n" in tex or "\\\\" in _outside_substack(tex):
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
    if "\\begin" in last or "\\boxed" in last:
        hint = " The formula renderer has no \\boxed, and lays out only the aligned and cases environments."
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


def _substack_spans(tex: str) -> list:
    """(start, end, content) of every outermost \\substack{...} in tex."""
    spans, pos = [], 0
    for m in _WORD.finditer(tex):
        before = tex[:m.start()]
        is_command = (len(before) - len(before.rstrip("\\"))) % 2 == 0  # not the second half of a \\
        group = _group(tex, m.end()) if m.group(1) == "substack" and is_command and m.start() >= pos else None
        if group:
            spans.append((m.start(), group[1], group[0]))
            pos = group[1]
    return spans


def _outside_substack(tex: str) -> str:
    """tex with every \\substack{...} group cut out: the \\\\ in one breaks its rows, not the formula's line."""
    out, pos = [], 0
    for start, end, _ in _substack_spans(tex):
        out.append(tex[pos:start])
        pos = end
    out.append(tex[pos:])
    return "".join(out)


def _substack_rows(content: str) -> list:
    """The rows of a \\substack's content: split at each \\\\ outside braces, one trailing empty row dropped."""
    rows, depth, last, i = [], 0, 0, 0
    while i < len(content):
        if content[i] == "\\":
            m = _ROW_BREAK.match(content, i)
            if m and depth == 0:
                rows.append(content[last:i])
                last = m.end()
            i = m.end() if m else i + 2  # an escaped character (\\{ \\}) is not a brace
            continue
        depth += {"{": 1, "}": -1}.get(content[i], 0)
        i += 1
    rows.append(content[last:])
    rows = [_strip(r) for r in rows]
    if len(rows) > 1 and not rows[-1]:
        rows.pop()
    return rows


def _has_stack(tex: str) -> bool:
    """Whether tex holds a \\substack of two or more rows, at any depth."""
    for _, _, content in _substack_spans(tex):
        rows = _substack_rows(content)
        if len(rows) > 1 or _has_stack(rows[0]):
            return True
    return False


def _in_superscript(tex: str, i: int) -> bool:
    """Whether the command at tex[i] is a superscript: right after a ^, or inside a group opened right after one
    (x^ {a \\substack{..}} as well as x^{\\substack{..}}); the innermost group decides."""
    if tex[:i].rstrip().endswith("^"):
        return True
    depth = 0
    for j in range(i - 1, -1, -1):
        c = tex[j]
        if c in "{}" and j and tex[j - 1] == "\\":
            continue  # \\{ and \\} are printed braces
        if c == "}":
            depth += 1
        elif c == "{" and depth:
            depth -= 1
        elif c == "{":
            return tex[:j].rstrip().endswith("^")
    return False


_STACK = r"\genfrac{}{}{0}{0}{%s}{%s}"  # one over the other, no rule, at the current size


def _stack(rows: list, superscript: bool) -> str:
    """rows, one over the other. Nesting with an empty item gives every row the same tight pitch, and leaves a
    blank on the far side from the operator: below the rows in a subscript, above them in a superscript."""
    if len(rows) == 1:
        return "{%s}" % rows[0]
    out = "{}"  # the empty item; mathtext refuses a bare {} as a genfrac argument, so G braces it again
    for row in rows if superscript else reversed(rows):
        out = _STACK % ((out, row) if superscript else (row, out))
    return "{%s}" % out


_ENDS_IN_COMMAND = re.compile(r"\\[A-Za-z]+$")


def _gap(out: list, tex: str, pos: int) -> str:
    """A space where a command was removed, only when without it a command and a letter would join into another word.

    Anywhere else a space would cost something: mathtext does not carry ^ or _ across one, and \\text draws it."""
    return " " if tex[pos:pos + 1].isalpha() and _ENDS_IN_COMMAND.search("".join(out)) else ""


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
        if word in _RENAME:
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
        elif word == "substack":
            rows = _substack_rows(first[0]) if first else []
            if not any(rows):
                raise FormulaError(SUBSTACK_EMPTY)
            if len(rows) > MAX_ROWS:
                raise FormulaError(SUBSTACK_ROWS)
            out.append(_stack([_rewrite(r) or "{}" for r in rows], _in_superscript(tex, m.start())))
            pos = first[1]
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


def _split_rows(body):
    """body split at its row breaks; a \\\\ inside a \\substack breaks that stack's rows, not the environment's."""
    spans = _substack_spans(body)
    rows, last = [], 0
    for m in _ROW_BREAK.finditer(body):
        if not any(start <= m.start() < end for start, end, _ in spans):
            rows.append(body[last:m.start()])
            last = m.end()
    rows.append(body[last:])
    return rows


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
        if "\n" in outside or "\\\\" in _outside_substack(outside):
            raise FormulaError(ONE_LINE)
        if _AMPERSAND.search(outside):
            raise FormulaError(STRAY_AMPERSAND)
    if kind == "aligned":
        body = _OPTION.sub("", body, count=1)
    body = _strip(re.sub(r"\s+", " ", body))
    rows = [[_strip(c) for c in _AMPERSAND.split(r)] for r in _split_rows(body)]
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
def _measure(tex):
    """(width, height above the baseline, depth) in points of one mathtext string; (0, 0, 0) when empty."""
    if not tex:
        return (0.0, 0.0, 0.0)
    from matplotlib.font_manager import FontProperties
    from matplotlib.mathtext import MathTextParser

    with rc_context({"mathtext.fontset": "cm"}):
        w, h, d, _, _ = MathTextParser("path").parse(f"${tex}$", dpi=DPI, prop=FontProperties(size=FONT_SIZE))
    k = 72.0 / DPI
    return (w * k, (h - d) * k, d * k)


@lru_cache(maxsize=256)
def _ink_measure(tex):
    """_measure, with height and depth cut to the ink: a \\substack's box holds a blank (_stack), which would
    otherwise push the rows of an environment apart. Width and baseline are unchanged."""
    from PIL import Image

    w, h, d = _measure(tex)
    image = Image.open(io.BytesIO(_render(tex))).convert("RGBA")
    ink = image.getchannel("A").getbbox()
    if not ink:
        return (w, h, d)
    pad, k = 0.04 * DPI, 72.0 / DPI  # savefig's pad, and points per pixel
    above, below = max(0.0, ink[1] - pad) * k, max(0.0, image.height - pad - ink[3]) * k
    return (w, max(0.0, h - above), max(0.0, d - below))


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
    source_prefix, source_suffix = prefix, suffix
    prefix, suffix = fix(prefix), fix(suffix)
    size = lambda drawn, source: _ink_measure(drawn) if _has_stack(source) else _measure(drawn)  # noqa: E731
    metrics = [[size(c, s) for c, s in zip(rc, rs)] for rc, rs in zip(cells, rows)]
    pm, sm = size(prefix, source_prefix), size(suffix, source_suffix)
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


def _trim(png: bytes) -> bytes:
    """png cut to its inked rows plus savefig's own padding, the width unchanged: tight bbox crops to the boxes
    of the text, and a stack's box holds a blank."""
    from PIL import Image

    image = Image.open(io.BytesIO(png)).convert("RGBA")
    ink = image.getchannel("A").getbbox()
    if not ink:
        return png
    pad = round(0.04 * DPI)
    buf = io.BytesIO()
    image.crop((0, max(0, ink[1] - pad), image.width, min(image.height, ink[3] + pad))).save(
        buf, format="PNG", dpi=(DPI, DPI))
    return buf.getvalue()


def render_formula(tex: str) -> bytes:
    """PNG bytes (transparent background, dark text) for one LaTeX expression; FormulaError when it can't."""
    tex = _clean(tex)
    try:
        png = _render_environment(tex) if _is_environment(tex) else _render(_tighten(_rewrite(tex)))
        return _trim(png) if _has_stack(tex) else png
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
