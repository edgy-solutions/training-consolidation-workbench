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
Spaces after ^ and _ are dropped, as TeX drops them (x^ {10} is x^{10}), except inside a \\text body,
where mathtext draws them (_tighten).

Environments are laid out here, not by mathtext (which has none): a formula is
[prefix] \\begin{E} body \\end{E} [suffix] with E = aligned, cases or a matrix kind (matrix, pmatrix, bmatrix,
Bmatrix, vmatrix, Vmatrix, array), exactly one environment. Rows split on
\\\\, \\\\* or \\\\[dim] (the dimension is ignored; a trailing one is ignored too; a bracket that holds
no dimension is text of the next row), cells on &; newlines and runs of spaces in the body are spaces; a [t], [b] or
[c] after \\begin{aligned} or \\begin{array} is accepted and ignored. Every cell is drawn by mathtext on its own, at computed
positions (_layout): aligned pairs its columns right, left, right, left... on one alignment point per pair,
2 em between pairs; cases is two left-aligned columns 1 em apart behind a left brace. Rows are at least
1.2 em apart. The block is centred on the math axis of the prefix. Limits: MAX_ROWS rows, MAX_PAIRS aligned
pairs (8 columns), and as many cases rows as the brace construction reaches (_brace). A binary operator that
starts a right-hand aligned cell is spaced as binary, as in TeX.

A matrix kind is a grid of columns MATRIX_COL_GAP apart, each centred on its widest cell (an array's column
spec, of l, c and r only, aligns them; columns past the spec are centred). pmatrix, bmatrix, Bmatrix, vmatrix
and Vmatrix put ( ), [ ], \\{ \\}, | | and \\| \\| around it. Each \\| side is drawn as two | bars BAR_GAP apart at
any height (mathtext would scale the gap with the glyph). A matrix or array may instead be wrapped directly as
\\left<d> \\begin{matrix} ... \\end{matrix} \\right<d> (the form PowerPoint equations arrive in), with any of
( ) [ ] \\{ \\} | \\| \\langle \\rangle \\lfloor \\rfloor \\lceil \\rceil or . on either side. The two delimiters are
one mathtext piece (two when a side is \\|), their ink DELIM_GAP from the block, as tall as the construction reaches.
After \\left and \\right, \\vert, \\lvert and \\rvert mean |; \\Vert, \\lVert and \\rVert mean \\|; \\lbrace, \\rbrace,
\\lbrack and \\rbrack mean \\{ \\} [ ]. One pair of braces may enclose a matrix, with or without that \\left ... \\right
(the form a transposed or inverted deck matrix arrives in). One _ and one ^ right after a matrix, in either order,
go on its delimiter piece, so they sit at the top and bottom corners; a matrix without delimiters then gets a piece
with . on both sides. The argument is a {group}, one character or one command; a command takes its own arguments with
it, as TeX counts them (^\\mathrm{T}, _\\frac{1}{2}, ^\\sqrt[3]{x}). Limits: MAX_ROWS rows, MAX_COLS
columns.

Refused with a message of their own: other environments (smallmatrix...), \\\\ outside an environment, & beside
one, a second or nested environment, an environment with nothing in any cell, any other \\left ... \\right around
an environment, a second _ or ^ after a matrix, and another letter in an array's column spec. Still refused with the parser's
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
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.transforms import Bbox  # noqa: E402

ROUTE = "/source/formula.png"
MAX_TEX = 400
FONT_SIZE = 28
DPI = 200
COLOR = "#1a1a1a"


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
    if "\\begin" in last or "\\boxed" in last:
        hint = " The formula renderer has no \\boxed, and lays out only the aligned, cases and matrix environments."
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


# ---- environments: aligned, cases and matrices, laid out here and drawn cell by cell ---------------------------

MAX_ROWS = 8
MAX_PAIRS = 4
AXIS = 0.25  # the math axis above the baseline, in em
THIN = 0.17  # prefix/suffix to block, em
PAIR_GAP = 2.0  # aligned: between right/left pairs, em
CASES_GAP = 1.0  # cases: between the two columns, em
BRACE_GAP = 0.2  # cases: brace to block, em
MATRIX_COL_GAP = 1.0  # matrices: between columns, em (TeX's 2\arraycolsep)
DELIM_GAP = 0.15  # matrices: a delimiter's ink to the block, em
BAR_GAP = 0.154  # matrices: between the ink of the two bars of \|, em: the gap the unscaled \| glyph has
MAX_COLS = 8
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
# the matrix kinds and the delimiters each draws by itself
_MATRICES = {"matrix": None, "pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "Bmatrix": (r"\{", r"\}"),
             "vmatrix": ("|", "|"), "Vmatrix": (r"\|", r"\|"), "array": None}
# other spellings of a delimiter, drawn as the one they stand for
_ALIASES = {r"\vert": "|", r"\lvert": "|", r"\rvert": "|", r"\Vert": r"\|", r"\lVert": r"\|", r"\rVert": r"\|",
            r"\lbrace": r"\{", r"\rbrace": r"\}", r"\lbrack": "[", r"\rbrack": "]"}
_DELIMITER = (r"(\(|\)|\[|\]|\\\{|\\\}|\||\\\||\\(?:langle|rangle|lfloor|rfloor|lceil|rceil"
              r"|vert|lvert|rvert|Vert|lVert|rVert|lbrace|rbrace|lbrack|rbrack)(?![A-Za-z])|\.)")
_WRAP_LEFT = re.compile(r"\\left\s*" + _DELIMITER + r"\s*$")  # \left<d> directly before \begin
_WRAP_RIGHT = re.compile(r"^\s*\\right\s*" + _DELIMITER)  # \right<d> directly after \end


class Placement(NamedTuple):
    role: str  # "prefix", "suffix" or "cell"
    row: int
    col: int
    x: float  # points, left edge of the piece
    y: float  # points, baseline, up


class Layout(NamedTuple):
    pieces: tuple
    brace: tuple  # (x, y_baseline) of the cases brace or the matrix delimiters, or None
    centre: float  # y of the block's centre
    rows: tuple  # baseline y of each row
    block: tuple = None  # matrices: (left, right) x of the cells' block


def _row_baselines(rows):
    """Baseline y of each row, the first at 0 and going down; and the block's top and bottom (y)."""
    heights = [max([c[1] for c in r] + [0.0]) for r in rows]
    depths = [max([c[2] for c in r] + [0.0]) for r in rows]
    ys = [0.0]
    for i in range(1, len(rows)):
        ys.append(ys[-1] - max(MIN_PITCH * EM, depths[i - 1] + heights[i] + ROW_PAD * EM))
    return ys, ys[0] + heights[0], ys[-1] - depths[-1]


def _layout(kind, rows, prefix, suffix, brace=None, align="", sides=(None, None)):
    """Where every piece goes. rows is a list of rows of (width, height, depth) in points, one per cell (an empty
    cell is (0, 0, 0)); prefix, suffix and brace are such triples or None. Returns a Layout: x, y per piece,
    y up, the prefix's baseline at 0 and the block centred AXIS em above it.

    For a matrix, brace is the piece holding both delimiters, sides the ink width of each delimiter (None for a side
    without one) and align an array's column letters; the returned brace x is then the left edge of the ink."""
    ys, top, bottom = _row_baselines(rows)
    shift = AXIS * EM - (top + bottom) / 2  # moves the block's centre onto the axis
    ys = [y + shift for y in ys]
    cols = max(len(r) for r in rows)
    pieces, x = [], 0.0
    if prefix and prefix[0] > 0:
        pieces.append(Placement("prefix", 0, 0, 0.0, 0.0))
        x = prefix[0] + THIN * EM
    brace_at = block = None
    if kind == "matrix":
        left, right = sides
        widths = [max([r[c][0] for r in rows if len(r) > c] + [0.0]) for c in range(cols)]
        if brace:
            # one piece: it starts at its left delimiter's ink, and is centred on the block's centre
            brace_at = (x, AXIS * EM - (brace[1] - brace[2]) / 2)
        if left is not None:
            x += left + DELIM_GAP * EM
        start = x
        starts = [x]
        for c in range(1, cols):
            starts.append(starts[-1] + widths[c - 1] + MATRIX_COL_GAP * EM)
        for i, r in enumerate(rows):
            for c, m in enumerate(r):
                # letters past the widest row are ignored (LaTeX would add empty columns); columns past them centre
                share = {"l": 0.0, "r": 1.0}.get(align[c:c + 1], 0.5)
                pieces.append(Placement("cell", i, c, starts[c] + share * (widths[c] - m[0]), ys[i]))
        end = starts[-1] + widths[-1]
        block = (start, end)
        if right is not None:
            end += DELIM_GAP * EM + right
    elif kind == "cases":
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
    return Layout(tuple(pieces), brace_at, AXIS * EM, tuple(ys), block)


def _unbrace(head, tail):
    """(head, tail) without the { that ends head and the } that starts tail; None unless both are there."""
    h, t = head.rstrip(), tail.lstrip()
    if not (h.endswith("{") and t.startswith("}")) or (len(h[:-1]) - len(h[:-1].rstrip("\\"))) % 2:  # \{ is printed
        return None
    return h[:-1], t[1:]


# a script's argument when it is not a {group}: one command or one character
_SCRIPT_ARGUMENT = re.compile(r"\\(?:[A-Za-z]+|.)|[^\\{}^_ ]")
# the commands that take arguments, which go with them into a script; \sqrt also takes an optional [...] first
_TWO_GROUPS = frozenset("frac dfrac tfrac binom overset underset stackrel".split())
_ONE_GROUP = frozenset(("sqrt mathbb mathrm mathbf mathit mathsf mathtt mathcal mathfrak mathscr text textrm textit "
                        "textbf textsf texttt operatorname overline underline hat bar vec tilde dot ddot widehat "
                        "widetilde acute grave breve check").split())


def _argument_end(text, m):
    """Index after the unbraced script argument m matched at the start of text, its own arguments included; None when
    a required one is missing or unbalanced."""
    word, end = m.group(0)[1:], m.end()
    if word == "sqrt":
        rest = text[end:].lstrip(" ")
        if rest.startswith("[") and "]" in rest:
            end = len(text) - len(rest) + rest.index("]") + 1
    for _ in range(2 if word in _TWO_GROUPS else 1 if word in _ONE_GROUP else 0):
        group = _group(text, end)
        if not group:
            return None
        end = group[1]
    return end


def _scripts(suffix):
    """({"_" or "^": argument}, the rest) of the scripts a matrix's suffix starts with.

    A script without a whole argument stays in the rest, for mathtext to report."""
    found, pos = {}, 0
    while True:
        rest = suffix[pos:].lstrip(" ")
        if not rest.startswith(("_", "^")):
            break
        mark, rest = rest[0], rest[1:].lstrip(" ")
        group = _group(rest, 0)
        if group:
            argument, end = group
        else:
            m = _SCRIPT_ARGUMENT.match(rest)
            end = _argument_end(rest, m) if m else None
            if end is None:
                break
            argument = rest[:end]
        if mark in found:
            raise FormulaError("A matrix takes one _ and one ^ at most.")
        found[mark] = argument
        pos = len(suffix) - len(rest) + end
    return found, _strip(suffix[pos:])


def _split_environment(tex):
    """(kind, prefix, rows of cell source, suffix, delimiters, column letters) of a formula with one environment.

    delimiters is (left, right) as typed after \\left and \\right, "." for none, or None for no delimiters at all."""
    found = _ENV_TAG.findall(tex)
    begins = [n for w, n in found if w == "begin"]
    if len(begins) > 1:
        raise FormulaError("One environment per formula: a second or a nested \\begin isn't laid out.")
    if len(found) != 2 or [w for w, _ in found] != ["begin", "end"] or found[0][1] != found[1][1]:
        raise FormulaError("Every \\begin needs its own \\end, and the names must match.")
    kind = found[0][1].strip()
    if kind not in ("aligned", "cases") and kind not in _MATRICES:
        raise FormulaError("Can't draw this formula: only the aligned, cases and matrix environments "
                           "(matrix, pmatrix, bmatrix, Bmatrix, vmatrix, Vmatrix, array) are laid out"
                           + (f", not {kind}." if re.fullmatch(r"\w{1,20}\*?", kind) else "."))
    begin, end = list(_ENV_TAG.finditer(tex))
    prefix, body, suffix = tex[:begin.start()], tex[begin.end():end.start()], tex[end.end():]
    delims = _MATRICES.get(kind)
    if kind in _MATRICES:
        head, tail = prefix, suffix
        if kind in ("matrix", "array"):
            left, right = _WRAP_LEFT.search(prefix), _WRAP_RIGHT.match(suffix)
            if left and right:
                delims = tuple(_ALIASES.get(d, d) for d in (left.group(1), right.group(1)))
                head, tail = prefix[:left.start()], suffix[right.end():]
        braced = _unbrace(head, tail)
        if braced and not _unbrace(*braced):  # one pair only
            head, tail = braced
        prefix, suffix = head, tail
    if delims == (".", "."):
        delims = None
    if len(_LEFT.findall(prefix)) > len(_RIGHT.findall(prefix)) or len(_RIGHT.findall(suffix)) > len(_LEFT.findall(suffix)):
        raise FormulaError("A \\left ... \\right pair can't reach around an environment; "
                           "put the brackets inside the cells, or leave them out.")
    for outside in (prefix, suffix):
        if "\n" in outside or "\\\\" in outside:
            raise FormulaError(ONE_LINE)
        if _AMPERSAND.search(outside):
            raise FormulaError(STRAY_AMPERSAND)
    if kind in ("aligned", "array"):
        body = _OPTION.sub("", body, count=1)
    body = _strip(re.sub(r"\s+", " ", body))
    align = ""
    if kind == "array":
        spec = _group(body, 0)
        align = spec[0].replace(" ", "") if spec else ""
        if not align:
            raise FormulaError("An array needs its column spec, such as {cc}.")
        for ch in align:
            if ch not in "lcr":
                raise FormulaError(f"Only l, c and r are drawn in an array's column spec, not {ch}.")
        body = _strip(body[spec[1]:])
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
    if kind in _MATRICES and widest > MAX_COLS:
        raise FormulaError(f"At most {MAX_COLS} columns in a matrix; this one has {widest}.")
    return kind, _strip(prefix), rows, _strip(suffix), delims, align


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


@lru_cache(maxsize=None)
def _ladder(delimiter):
    """[(drawn height in points, tex, (width, height above baseline, depth), contents)] of \\left<delimiter> around
    every entry of _BRACE_CONTENTS, shortest first."""
    out = []
    for c in _BRACE_CONTENTS:
        tex = r"\left%s %s \right." % (delimiter, c)
        m = _measure(tex)
        out.append((m[1] + m[2], tex, m, c))
    return sorted(out)


def _rung(delimiter, height):
    """The shortest rung of delimiter's ladder at least height points tall, or None when none reaches it."""
    return next((r for r in _ladder(delimiter) if r[0] >= height), None)


def _brace_ladder():
    """[(drawn height in points, tex, metrics)] of every cases brace, shortest first."""
    return [r[:3] for r in _ladder(r"\{")]


def _brace(height):
    """(tex, metrics) of the shortest brace at least height points tall, or None when none reaches it."""
    picked = _rung(r"\{", height)
    return picked[1:3] if picked else None


@lru_cache(maxsize=512)
def _glyphs(tex):
    """(x, ink left, ink right) in points of every glyph of a mathtext string, all from the string's start.

    x is exact, unlike _measure's widths, which are rounded up to a pixel. The ink edges are the font's glyph box
    at the size mathtext scaled the glyph to: a tall | has side bearings of more than an em, so its ink, not its
    advance box, is what has to sit DELIM_GAP from a matrix."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.ft2font import LoadFlags
    from matplotlib.mathtext import MathTextParser

    k = 72.0 / DPI
    out = []
    with rc_context({"mathtext.fontset": "cm"}):
        parsed = MathTextParser("path").parse(f"${tex}$", dpi=DPI, prop=FontProperties(size=FONT_SIZE))
        for font, size, _, index, x, _ in parsed.glyphs:
            font.set_size(size, DPI)
            xmin, _, xmax, _ = font.load_glyph(index, flags=LoadFlags.NO_HINTING).bbox
            out.append((x * k, (x + xmin / 64) * k, (x + xmax / 64) * k))
    return tuple(out)


class Delimiter(NamedTuple):
    advance: float  # the width mathtext gives the glyph, points
    ink_left: float  # its ink, from the glyph's origin
    ink_right: float


def _delimiter_metrics(contents, delims):
    """(width of the contents, (left, right) Delimiter or None for ".", width of \\hspace{1}), in points."""
    inner = _glyphs(r"\left. %s \right)" % contents)[-1][0]
    left = right = None
    if delims[0] != ".":
        advance = _glyphs(r"\left%s %s \right)" % (delims[0], contents))[-1][0] - inner
        left = Delimiter(advance, *_glyphs(r"\left%s %s \right." % (delims[0], contents))[0][1:])
    if delims[1] != ".":
        x, ink_left, ink_right = _glyphs(r"\left. %s \right%s" % (contents, delims[1]))[-1]
        right = Delimiter(0.0, ink_left - x, ink_right - x)  # nothing follows it, so its advance is not needed
    unit = _glyphs(r"\left. %s \hspace{1} \right)" % contents)[-1][0] - inner
    return inner, (left, right), unit


class Piece(NamedTuple):
    role: str  # "prefix", "suffix", "cell", "brace" (cases) or "delimiters" (matrices)
    row: int
    col: int
    text: str  # the mathtext drawn there
    x: float  # points, left edge
    y: float  # points, baseline, up
    size: tuple  # (width, height, depth) in points


def _around(contents, delims, space):
    """The mathtext of one delimiter piece: delims around invisible contents, widened by space ems."""
    return r"\left%s %s \hspace{%.4f} \right%s" % (delims[0], contents, space, delims[1])


def _delimiter_piece(contents, delims, left_ink, right_ink, block_end):
    """(x, text) of the piece whose opening ink starts at left_ink and whose closing ink starts at right_ink.

    A . side has no ink: the piece then starts at left_ink, or ends at block_end."""
    inner, (opening, closing), unit = _delimiter_metrics(contents, delims)
    x = left_ink - (opening.ink_left if opening else 0.0)
    origin = right_ink - closing.ink_left if closing else block_end
    return x, _around(contents, delims, (origin - x - (opening.advance if opening else 0.0) - inner) / unit)


def _compose(tex: str):
    """(Layout, pieces) of an environment formula: what _figure draws and where."""
    kind, prefix, rows, suffix, delims, align = _split_environment(tex)
    fix = lambda s: _tighten(_rewrite(s)) if s else ""  # noqa: E731
    cells = [[fix(c) for c in r] for r in rows]
    if kind == "aligned":
        cells = [["{}" + c if i % 2 and _BINARY_START.match(c) else c for i, c in enumerate(r)] for r in cells]
    scripts = ""
    if kind in _MATRICES:
        found, suffix = _scripts(suffix)
        scripts = "".join("%s{%s}" % (mark, fix(found[mark])) for mark in "_^" if mark in found)
        if scripts and not delims:
            delims = (".", ".")  # something for the scripts to sit on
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
    sides = (None, None)
    if delims:
        _, top, bottom = _row_baselines(metrics)
        if delims == (".", "."):
            # nothing has to reach around the block, and the scripts sit at the contents' corners: the tallest within it
            ladder = _ladder(".")
            picked = ([r for r in ladder if r[0] <= top - bottom] or ladder[:1])[-1]
        else:
            picked = _rung("(", top - bottom)
        if picked is None:
            raise FormulaError("The matrix brackets can't reach this tall a block; use fewer or shorter rows.")
        contents = picked[3]
        # \| is two | bars: one in the delimiter piece like any other, its twin in a second piece further out
        near = tuple("|" if d == r"\|" else d for d in delims)
        far = tuple("|" if d == r"\|" else "." for d in delims)
        inner, (opening, closing), unit = _delimiter_metrics(contents, near)
        sides = [d.ink_right - d.ink_left if d else None for d in (opening, closing)]
        if far != (".", "."):
            _, (far_opening, far_closing), _ = _delimiter_metrics(contents, far)
            for i, d in enumerate((far_opening, far_closing)):
                if d:
                    sides[i] += BAR_GAP * EM + d.ink_right - d.ink_left
        brace = _measure(_around(contents, near, 0.0))  # the space changes the width only: height and depth place it
    layout = _layout("matrix" if kind in _MATRICES else kind, metrics, pm, sm, brace, align, tuple(sides))
    frames = []  # (x, text) of each delimiter piece
    after = None  # where the piece with the scripts ends
    if delims:
        # layout.brace[0] is where the left ink starts, and each closing ink starts a set distance past the block
        start, end = layout.brace[0], layout.block[1]
        right = end + DELIM_GAP * EM if closing else None
        if far != (".", "."):
            x, text = _delimiter_piece(contents, far, start,
                                       right + closing.ink_right - closing.ink_left + BAR_GAP * EM
                                       if far_closing else None, end)
            frames.append((x, text))
            if far_opening:
                start += far_opening.ink_right - far_opening.ink_left + BAR_GAP * EM
        frames.append(_delimiter_piece(contents, near, start, right, end))
        if scripts:
            i = 0 if far[1] != "." else -1  # the outermost closing delimiter carries them
            x, text = frames[i]
            frames[i] = (x, text + scripts)
            after = x + _measure(text + scripts)[0]
        layout = layout._replace(brace=(frames[0][0], layout.brace[1]))
    elif layout.brace:
        frames = [(layout.brace[0], brace_tex)]
    pieces = []
    for p in layout.pieces:
        text = prefix if p.role == "prefix" else suffix if p.role == "suffix" else cells[p.row][p.col]
        size = pm if p.role == "prefix" else sm if p.role == "suffix" else metrics[p.row][p.col]
        x = after + THIN * EM if p.role == "suffix" and after is not None else p.x
        pieces.append(Piece(p.role, p.row, p.col, text, x, p.y, size))
    for x, text in frames:
        role = "delimiters" if delims else "brace"
        pieces.append(Piece(role, 0, 0, text, x, layout.brace[1], _measure(text) if delims else brace))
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


def _ink_box(fig, pieces):
    """The box in inches to save a matrix with delimiters in, padding included.

    savefig's tight box takes the delimiter piece's advance boxes, side bearings of more than an em on tall ones, so
    across, the box runs over the other pieces' text boxes and the delimiters' ink. Up and down it is the tight box."""
    fig.dpi = DPI  # text is measured at the resolution it is saved at
    renderer = FigureCanvasAgg(fig).get_renderer()
    tight = fig.get_tightbbox(renderer)
    xs = []  # inches
    for piece, artist in zip([p for p in pieces if p.text], fig.texts):
        if piece.role == "delimiters":
            glyphs = _glyphs(piece.text)
            if not piece.text.startswith(r"\left. "):
                xs.append((piece.x + glyphs[0][1]) / 72)
            # without a closing delimiter or a script the piece ends in \right. and has no ink of its own out there
            if not piece.text.endswith(r"\right.") and glyphs:
                xs.append((piece.x + max(g[2] for g in glyphs)) / 72)
        else:
            box = artist.get_window_extent(renderer)  # pixels
            xs += [box.x0 / DPI, box.x1 / DPI]
    # savefig pads only a box it computes itself, so this one is padded here
    return Bbox.from_extents(min(xs), tight.y0, max(xs), tight.y1).padded(0.04)


@lru_cache(maxsize=256)
def _render_environment(tex: str) -> bytes:
    _, pieces = _compose(tex)
    with rc_context({"mathtext.fontset": "cm"}):
        buf = io.BytesIO()
        fig = _figure(pieces)
        box = _ink_box(fig, pieces) if any(p.role == "delimiters" for p in pieces) else "tight"
        fig.savefig(buf, format="png", dpi=DPI, transparent=True, bbox_inches=box, pad_inches=0.04)
    return buf.getvalue()


def render_formula(tex: str) -> bytes:
    """PNG bytes (transparent background, dark text) for one LaTeX expression; FormulaError when it can't."""
    tex = _clean(tex)
    try:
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
