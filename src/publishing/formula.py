"""Formulas as images: LaTeX rendered to a PNG by matplotlib's built-in math renderer (mathtext).

A formula is stored in the section's markdown as an ordinary image whose link carries its source:

    ![F_n = \\sqrt{K/M}](/source/formula.png?tex=F_n%20%3D%20%5Csqrt%7BK%2FM%7D)

The api renders that link on request (for the editor and the previews) and the deck export renders it the
same way, so no image is stored anywhere. mathtext is a parser, not a TeX engine: no files, no shell, no
network. It covers fractions, roots, Greek letters, sub- and superscripts, accents, \\text and most symbols.

A few LaTeX spellings mathtext lacks are rewritten to ones it draws, at draw time only (the stored link is
never changed), by _rewrite: \\le, \\ge -> \\leq, \\geq; \\tfrac -> \\frac; \\stackrel{a}{b} -> \\overset{a}{b};
\\xrightarrow{k}, \\xleftarrow{k} -> \\overset{k}{\\rightarrow}, \\overset{k}{\\leftarrow}; \\bm -> \\boldsymbol;
\\npreceq, \\nsucceq -> \\npreccurlyeq, \\nsucccurlyeq; \\textsf{a b} -> \\mathsf{a\\ b};
\\surd -> the radical sign as a character, which STIXGeneral draws (mathtext has no name for it);
\\tag{n} -> a trailing \\quad(n); \\ce{...} -> upright chemistry (see _ce); siunitx's \\num, \\si, \\unit, \\SI
and \\qty -> the number and unit they stand for (_siunitx). A unit typed as characters draws as its command does
(µ, Ω, °, raised digits; other non-ASCII ones are refused), \\kg, \\um, \\kHz and the other short forms are units
(_SHORT), and a \\pm before a unit or an exponent is bracketed (_number).
Dropped: \\displaystyle, \\textstyle, \\big/\\Big/\\bigg/\\Bigg (and their l/r forms), \\label, \\nonumber,
\\color, and \\textcolor{c}{x} -> x.
\\mathop{X}\\limits, \\operatorname*{n} and \\int\\limits put scripts under and over (\\sum\\limits -> \\sum); bare \\mathop{X} -> {X},
but a \\mathop name of two or more letters becomes \\operatorname.
\\substack{a \\\\ b} is mathtext's own, with a strut before each row so that rows are evenly spaced and an empty
row keeps its place. _rewrite splits the rows, drops a [..] after \\\\, limits them to MAX_ROWS and rewrites each
one. A \\substack inside \\text is refused.
Spaces after ^ and _ are dropped, as TeX drops them (x^ {10} is x^{10}), except inside a \\text body,
where mathtext draws them (_tighten).
Before all of that, typed characters that mathtext would draw as other glyphs are rewritten (_typed): in math
\\pm, \\mu, degrees, superscript and subscript runs, fractions, a few signs, accented A and odd spaces; inside
\\text only the micro sign and spaces. Those with no rewrite, and those with no glyph at all, are refused.

\\underbrace{B} and \\overbrace{B}, with a label after _ or ^ (also as \\mathop{\\underbrace{B}}\\limits_{L}), are
laid out here too, and so is \\boxed{B}, a frame around B (no scripts after it): at the top level of a one-line
formula, several side by side if wanted (_split_braces).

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

Refused with a message of their own: other environments (smallmatrix...), \\\\ outside an environment and
\\substack, & beside one, a second or nested environment, an environment with nothing in any cell, any other
\\left ... \\right around an environment, a second _ or ^ after a matrix, and another letter in an array's column
spec; an \\underbrace or \\overbrace that is not at the top level (inside braces, \\left...\\right or another
brace, or as a script), that is in a formula with an environment, that has no {part} or an empty one, or whose
label is missing or on the wrong side; a \\boxed that is not at the top level or holds a brace or another
\\boxed, that is in a formula with an environment, that has no {part} or an empty one, or that has _ or ^ after it.

An italic letter or an integral sign inks past the text's box, so a picture whose ink reaches an edge is saved
again with a wider pad and cut around the ink (_save); every other picture is the plain tight save.
"""
import io
import os
import re
import threading
from functools import lru_cache, partial
from typing import NamedTuple
from urllib.parse import parse_qs, quote, urlparse

import matplotlib

matplotlib.use("Agg")
from matplotlib import rc_context  # noqa: E402
from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.font_manager import FontProperties, findfont, get_font  # noqa: E402
from matplotlib.ft2font import FT2Font  # noqa: E402
from matplotlib.patches import PathPatch  # noqa: E402
from matplotlib.path import Path  # noqa: E402
from matplotlib.textpath import TextPath  # noqa: E402
from matplotlib.transforms import Affine2D, Bbox  # noqa: E402
from PIL import Image  # noqa: E402

ROUTE = "/source/formula.png"
MAX_TEX = 400
FONT_SIZE = 28
DPI = 200
COLOR = "#1a1a1a"
PAD = 0.04  # clear space around a formula, inches
WIDE_PAD = 0.5  # the pad of the second save, when ink overhangs the text's box
_CMEX = os.path.join(matplotlib.get_data_path(), "fonts", "ttf", "cmex10.ttf")  # TeX's brace tips
MAX_ROWS = 8  # in an environment, and in a \\substack


class FormulaError(ValueError):
    """The expression can't be rendered; str(e) is a message for the person who typed it."""


ONE_LINE = "One line only: insert each line of a multi-line formula as its own formula."
STRAY_AMPERSAND = "An & next to an environment belongs inside it, in one of its cells."
SUBSTACK_EMPTY = r"\substack needs rows, such as \substack{i<n \\ j<m}."
SUBSTACK_ROWS = f"A \\substack can hold at most {MAX_ROWS} rows."
SUBSTACK_TEXT = r"Put \substack outside \text: inside it, mathtext prints it as letters."
TEXT_BREAK = r"Put \\ outside \text: inside it, mathtext draws a stray mark, not a new line."
STRUT = r"\phantom{(}\hspace{-0.3889}"  # starts every \substack row: mathtext spaces rows by their ink without it
CE_GROUP = r"\ce needs a formula in braces, such as \ce{H2O}."
CE_DOLLAR = r"A $ in \ce has no closing $."
CE_BOND = r"A bond inside \ce, such as - or =, isn't drawn yet."
CE_CHAR = r"Can't draw this \ce: {} isn't drawn there."  # .format(the character)
CE_ARROW = r"An arrow in \ce takes at most two labels, as in ->[above][below]."
CE_SPACE = r"Put a space on each side of an arrow or a + in \ce, as in \ce{A + B -> C}."
CE_ARROW_KIND = r"Can't draw this arrow in \ce: {}. The arrows drawn are ->, <-, <-> and <=>."  # .format(arrow)
TEXT_MATH = r"Put \ce, \num, \si, \unit, \SI and \qty outside \text, as in \text{about } \SI{3}{\metre}."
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
    for m in _TEXT.finditer(tex):
        group = _group(tex, m.end())
        if group and _substack_spans(group[0]):
            raise FormulaError(SUBSTACK_TEXT)
        if group and "\\\\" in group[0]:
            raise FormulaError(TEXT_BREAK)
    if "$" in _outside_ce(tex):
        raise FormulaError("Leave out the $ signs inside the formula.")
    return tex


def _outside_ce(tex: str) -> str:
    r"""tex with every \ce{...} group cut out: inside one, $...$ is typed math and _ce reads it."""
    out, pos = [], 0
    for m in _WORD.finditer(tex):
        before = tex[:m.start()]
        is_command = (len(before) - len(before.rstrip("\\"))) % 2 == 0  # not the second half of a \\
        group = _group(tex, m.end()) if m.group(1) == "ce" and is_command and m.start() >= pos else None
        if group:
            out.append(tex[pos:m.start()])
            pos = group[1]
    out.append(tex[pos:])
    return "".join(out)


def _message(e: Exception) -> str:
    lines = [ln.strip() for ln in str(e).splitlines() if ln.strip()]
    # mathtext's ParseFatalException ends with "Unknown symbol: \foo, found '\'  (at char 0), (line:1, col:1)"
    last = lines[-1] if lines else type(e).__name__
    last = re.sub(r"\s*\(at char \d+\), \(line:\d+, col:(\d+)\)", r" (at character \1)", last)
    last = re.sub(r"^\w*(Exception|Error): ", "", last)
    hint = ""
    if "\\begin" in last:
        hint = " The formula renderer lays out only the aligned, cases and matrix environments."
    return f"Can't draw this formula: {last}.{hint}"


_WORD = re.compile(r"\\([A-Za-z]+)(?![A-Za-z])")
_RENAME = {"le": "leq", "ge": "geq", "tfrac": "frac", "bm": "boldsymbol",
           # PowerPoint's converter writes U+22E0 and U+22E1 as these; mathtext has the same glyphs under these names
           "npreceq": "npreccurlyeq", "nsucceq": "nsucccurlyeq"}
_SURD = "\u221a"  # the radical sign alone, TeX's \surd: mathtext keeps it only for its own \sqrt
# a command and the spaces after it, an escaped character, a script mark and the spaces after it, or spaces
_SANS_SPACE = re.compile(r"(\\[A-Za-z]+)(\s*)|\\.|([\^_])\s*|\s+")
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


_ENDS_IN_COMMAND = re.compile(r"\\[A-Za-z]+$")


def _gap(out: list, tex: str, pos: int) -> str:
    """A space where a command was removed, only when without it a command and a letter would join into another word.

    Anywhere else a space would cost something: mathtext does not carry ^ or _ across one, and \\text draws it."""
    return " " if tex[pos:pos + 1].isalpha() and _ENDS_IN_COMMAND.search("".join(out)) else ""


# ---- siunitx: \num, \si, \unit, \SI and \qty, rewritten into mathtext ----------------------------------------

_PREFIXES = {
    "yocto": "y", "zepto": "z", "atto": "a", "femto": "f", "pico": "p", "nano": "n", "micro": r"\mu",
    "milli": "m", "centi": "c", "deci": "d", "deca": "da", "deka": "da", "hecto": "h", "kilo": "k",
    "mega": "M", "giga": "G", "tera": "T", "peta": "P", "exa": "E", "zetta": "Z", "yotta": "Y"}
_UNITS = {
    "metre": "m", "meter": "m", "gram": "g", "second": "s", "ampere": "A", "kelvin": "K", "mole": "mol",
    "candela": "cd", "hertz": "Hz", "newton": "N", "pascal": "Pa", "joule": "J", "watt": "W", "coulomb": "C",
    "volt": "V", "farad": "F", "ohm": r"\Omega", "siemens": "S", "weber": "Wb", "tesla": "T", "henry": "H",
    "lumen": "lm", "lux": "lx", "becquerel": "Bq", "gray": "Gy", "sievert": "Sv", "katal": "kat",
    "litre": "L", "liter": "L", "minute": "min", "hour": "h", "day": "d", "tonne": "t", "electronvolt": "eV",
    "bar": "bar", "radian": "rad", "steradian": "sr", "hectare": "ha", "dalton": "Da", "byte": "B",
    "bit": "bit", "decibel": "dB", "percent": r"\%", "degree": r"^{\circ}",
    "degreeCelsius": r"{}^{\circ}\mathrm{C}", "arcminute": r"^{\prime}", "arcsecond": r"^{\prime\prime}"}

PREFIX_ALONE = r"A prefix such as \kilo needs a unit after it, such as \kilo\metre."
MISPLACED_QUALIFIER = r"\per needs a unit after it; \squared, \cubed and \tothe need one before."
PRE_UNIT = r"A unit before the number isn't drawn; write it outside \SI."


UNIT_CHARACTER = "Can't draw {} in a unit: write it as a command, such as \\micro for µ or \\ohm for Ω."
SHORT_PREFIX = r"A short unit such as \kg has its prefix already: write \kilo\gram or \kg."
# siunitx's short forms as (prefix, symbol); \kilogram is its base unit. No \pm (picometre): that is plus-minus.
_SHORT = {
    "kilogram": ("k", "g"), "kg": ("k", "g"), "g": ("", "g"), "mg": ("m", "g"), "km": ("k", "m"), "m": ("", "m"),
    "cm": ("c", "m"), "mm": ("m", "m"), "um": (r"\mu", "m"), "nm": ("n", "m"), "s": ("", "s"), "ms": ("m", "s"),
    "us": (r"\mu", "s"), "ns": ("n", "s"), "Hz": ("", "Hz"), "kHz": ("k", "Hz"), "MHz": ("M", "Hz"),
    "GHz": ("G", "Hz"), "N": ("", "N"), "kN": ("k", "N"), "Pa": ("", "Pa"), "kPa": ("k", "Pa"), "MPa": ("M", "Pa"),
    "V": ("", "V"), "mV": ("m", "V"), "kV": ("k", "V"), "W": ("", "W"), "mW": ("m", "W"), "kW": ("k", "W"),
    "MW": ("M", "W"), "J": ("", "J"), "kJ": ("k", "J"), "eV": ("", "eV"), "keV": ("k", "eV"), "MeV": ("M", "eV"),
    "K": ("", "K"), "mol": ("", "mol"), "A": ("", "A"), "mA": ("m", "A"), "L": ("", "L"), "mL": ("m", "L")}


def _unknown_unit(what: str) -> FormulaError:
    return FormulaError(f"Can't draw this unit: {what} isn't a unit, prefix or qualifier I know.")


def _option(s: str, i: int):
    """The index after the [...] starting at s[i] (spaces skipped), a ] inside braces not closing it; None if absent."""
    while i < len(s) and s[i] == " ":
        i += 1
    if i >= len(s) or s[i] != "[":
        return None
    depth, j = 0, i + 1
    while j < len(s):
        if s[j] == "\\":
            j += 2
            continue
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
        elif s[j] == "]" and depth == 0:
            return j + 1
        j += 1
    return None


_PLUS_MINUS = re.compile(r"\+ *-")
_BY = re.compile(r"(?<=[\d.,)]) *x *(?=[\d.(+-])")
_LOOSE_SPACE = re.compile(r"(\\[A-Za-z]+ )(?=[A-Za-z])| +")  # the space that ends a command before a letter stays
_EXPONENT = re.compile(r"(\\[A-Za-z]+)|[eE]([+-]?\d+)")  # the first branch steps over commands


_DECIMAL_COMMA = re.compile(r"(?<=\d),(?=\d)")  # braced, or mathtext spaces it as a list: 1, 000
_INNER_PM = re.compile(r"(?<=.)\\pm(?![A-Za-z])")  # a \pm with something before it
# what 10^{n} is multiplied onto: a number, a bracket, or a symbol's command (not an operator or a relation)
_FACTOR_END = re.compile(r"(?:[\d.,)]|\\(?!(?:times|cdot|div|pm|mp|approx|sim|simeq|equiv|cong|propto|le|leq|ge|geq"
                         r"|ll|gg|ne|neq|to|rightarrow|gtrsim|lesssim) ?$)[A-Za-z]+ ?)$")


def _bracketed(n: str) -> bool:
    """Whether n is one bracket from its first character to its last, as in (1.5 \\pm 0.2)."""
    depth = 0
    for i, c in enumerate(n):
        depth += {"(": 1, ")": -1}.get(c, 0)
        if depth == 0:
            return i == len(n) - 1 and c == ")"
    return False


def _number(n: str, before_unit: bool = False) -> str:
    n = _BY.sub(r"\\times ", _PLUS_MINUS.sub(r"\\pm ", n))
    n = _LOOSE_SPACE.sub(lambda m: m.group(1) or "", n)
    n = _DECIMAL_COMMA.sub("{,}", n)
    # an exponent or a unit belongs to both numbers of a ±, so they are bracketed, as siunitx does
    exponent = next((m for m in _EXPONENT.finditer(n) if m.group(2)), None)
    if exponent or before_unit:
        end = exponent.start() if exponent else len(n)
        if _INNER_PM.search(n, 0, end) and not _bracketed(n[:end]):
            n = "(%s)%s" % (n[:end], n[end:])

    def power(m):
        if m.group(1):
            return m.group(1)
        times = r"\times" if _FACTOR_END.search(n[:m.start()]) else ""
        return "%s10^{%s}" % (times, m.group(2))

    return _EXPONENT.sub(power, n)


def _upright(prefix: str, symbol: str) -> str:
    """One unit: letters in one \\mathrm{}; \\mu, \\Omega, \\% and the degree forms outside it."""
    before = ""
    if prefix.startswith("\\"):
        before, prefix = prefix, ""
    if symbol.isalpha():
        return before + r"\mathrm{%s}" % (prefix + symbol)
    return before + (r"\mathrm{%s}" % prefix if prefix else "") + symbol


_TOKEN = re.compile(r"\\([A-Za-z]+)|(\\.)|([\s.~]+)|([A-Za-z]+|.)")


def _macro_unit(u: str) -> str:
    units = []  # [prefix, symbol, power or None, after \per]
    prefix = power = None
    per = False
    pos = 0
    while pos < len(u):
        m = _TOKEN.match(u, pos)
        word, escape, gap, other = m.groups()
        pos = m.end()
        if gap:
            continue
        if escape == r"\%":
            word = "percent"
        elif word is None:
            raise _unknown_unit(escape or other)
        elif word == "mu":  # a typed µ before a unit command, as in µ\metre, which _typed has written as \mu
            word = "micro"
        if word in _SHORT:
            short_prefix, symbol = _SHORT[word]
            if prefix is not None and short_prefix:
                raise FormulaError(SHORT_PREFIX)
            units.append([prefix or short_prefix, symbol, power, per])  # \kilo\m is \kilo\metre, as in siunitx
            prefix = power = None
            per = False
            continue
        if word in _UNITS:
            units.append([prefix or "", _UNITS[word], power, per])
            prefix = power = None
            per = False
            continue
        if word not in _PREFIXES and word not in ("per", "square", "cubic", "raiseto", "squared", "cubed", "tothe"):
            raise _unknown_unit("\\" + word)
        if prefix is not None:
            raise FormulaError(PREFIX_ALONE)
        if word in _PREFIXES:
            prefix = _PREFIXES[word]
            continue
        argument = None
        if word in ("tothe", "raiseto"):
            group = _group(u, pos)
            if not group or not group[0].strip():
                raise FormulaError(rf"\{word} needs a power, such as \{word}{{4}}.")
            argument, pos = group[0].strip(), group[1]
        if word == "per":
            if per or power is not None:
                raise FormulaError(MISPLACED_QUALIFIER)
            per = True
        elif word in ("square", "cubic", "raiseto"):
            power = argument or {"square": "2", "cubic": "3"}[word]
        else:  # squared, cubed, tothe: the unit before
            if not units or per or power is not None:
                raise FormulaError(MISPLACED_QUALIFIER)
            units[-1][2] = argument or {"squared": "2", "cubed": "3"}[word]
    if prefix is not None:
        raise FormulaError(PREFIX_ALONE)
    if per:
        raise FormulaError(MISPLACED_QUALIFIER)
    if power is not None:
        raise FormulaError(r"\square, \cubic and \raiseto need a unit after them.")

    out = []
    for prefix, symbol, power, per in units:
        text = _upright(prefix, symbol)
        if per:
            power = power or "1"
            power = power[1:] if power.startswith("-") else "-" + power.lstrip("+")
        if power:
            if symbol.startswith("^"):  # ^{\circ}^{2} is a double superscript
                text = "{%s}" % text
            text += "^{%s}" % power
        out.append(text)
    return r"\,".join(out)


_TYPED = {"\u00b5": r"\mu", "\u03bc": r"\mu", "\u03a9": r"\Omega", "\u2126": r"\Omega",
          "\u00b7": r"\cdot", "\u22c5": r"\cdot"}  # a middle dot between two units is their product
# what _typed has already written for a typed µ, ∙ and °: the only commands a typed unit holds
_TYPED_WORDS = frozenset(("mu", "cdot", "circ"))
_TYPED_DEGREE = re.compile(r"\{\}\^\{\\circ\}")
_FRACTION = re.compile(r"\\frac(?![A-Za-z])")  # _typed writes a typed ½ as \frac{1}{2}
UNIT_FRACTION = r"A unit can't hold a fraction such as ½: write \per for one unit over another, as in \metre\per\second."
_RAISED = re.compile("[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻]+")
_LOWERED = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻", "0123456789+-")


def _script_argument(a: str) -> str:
    """A power or a subscript of a typed unit, as typed, but with typed characters drawn as their commands."""
    a = a.translate(_LOWERED)
    for c in a:
        if not c.isascii() and c not in _TYPED and c != "°":
            raise FormulaError(UNIT_CHARACTER.format(c))
    return "".join("{%s}" % _TYPED[c] if c in _TYPED else r"{\circ}" if c == "°" else c for c in a)


def _literal_unit(u: str) -> str:
    out, pos = [], 0
    while pos < len(u):
        c = u[pos]
        degree = _TYPED_DEGREE.match(u, pos)
        if degree:  # a typed °: in °C and °F the unit's own sign, spaced off the number; alone it is set against it
            pos = degree.end()
            out.append(r"{}^{\circ}" if u[pos:pos + 1] in ("C", "F") else r"^{\circ}")
            continue
        run = re.compile(r"[A-Za-z]+").match(u, pos)
        if run:
            out.append(r"\mathrm{%s}" % run.group(0))
            pos = run.end()
            continue
        run = _RAISED.match(u, pos)
        if run:
            out.append("^{%s}" % run.group(0).translate(_LOWERED))
            pos = run.end()
            continue
        pos += 1
        if c in ".~":
            out.append(r"\,")
        elif c == "\\":
            word = _WORD.match(u, pos - 1)
            if word and word.group(1) in ("mu", "cdot"):  # _typed's \mu for µ and \cdot for ∙
                out.append("\\" + word.group(1))
                pos = word.end()
                continue
            if u[pos:pos + 1] != "%":
                raise _unknown_unit(u[pos - 1:pos + 1])
            out.append(r"\%")
            pos += 1
        elif c in "^_":  # its argument is kept as typed
            while u[pos:pos + 1] == " ":
                pos += 1
            group = _group(u, pos)
            end = group[1] if group else pos + 1
            out.append(c + _script_argument(u[pos:end]))
            pos = end
        elif c in _TYPED:
            out.append(_TYPED[c])
        elif c == "°":  # in °C and °F the sign is the unit's own, spaced off the number; alone it is set against it
            out.append(r"{}^{\circ}" if u[pos:pos + 1] in ("C", "F") else r"^{\circ}")
        elif not c.isascii():
            raise FormulaError(UNIT_CHARACTER.format(c))
        elif c != " ":
            out.append(c)
    return "".join(out)


def _unit(u: str) -> str:
    """A unit: siunitx's commands (\\metre), or typed (m, µm, m²), as _typed has rewritten it."""
    if _FRACTION.search(u):
        raise FormulaError(UNIT_FRACTION)
    if any(m.group(1) not in _TYPED_WORDS for m in _WORD.finditer(u)):
        return _macro_unit(u)
    return _literal_unit(u)


_SIUNITX = {"num": "a number, such as \\num{9.81}", "si": "a unit, such as \\si{\\metre\\per\\second}",
            "unit": "a unit, such as \\unit{\\metre\\per\\second}",
            "SI": "a number and a unit, such as \\SI{9.81}{\\metre\\per\\second\\squared}",
            "qty": "a number and a unit, such as \\qty{9.81}{\\metre\\per\\second\\squared}"}


_ENDS_RAISED = re.compile(r"\^(?:\w|\{.*\})$")


def _siunitx(word: str, tex: str, pos: int):
    """(the {...} group that stands for the command \\word, whose arguments start at tex[pos]; the index after them)."""
    pos = _option(tex, pos) or pos  # siunitx's options change nothing here
    parts = []
    quantity = partial(_number, before_unit=True)
    for read in {"num": (_number,), "si": (_unit,), "unit": (_unit,)}.get(word, (quantity, _unit)):
        if word in ("SI", "qty") and _option(tex, pos) is not None:
            raise FormulaError(PRE_UNIT)
        group = _group(tex, pos)
        if not group or not group[0].strip():
            raise FormulaError(f"\\{word} needs {_SIUNITX[word]}.")
        parts.append(read(group[0]))
        pos = group[1]
    # siunitx sets a degree, arcminute or arcsecond against its number: 45°, not 45 °
    gap = "" if len(parts) == 2 and parts[1].startswith(("^", "{^")) else r"\,"
    if not gap and len(parts) == 2 and _ENDS_RAISED.search(parts[0]):
        gap = "{}"  # 10^{3}^{\circ} is a double superscript
    return "{%s}" % gap.join(parts), pos


def _sans(body: str) -> str:
    """A \\textsf body for \\mathsf, which drops spaces: each run of spaces becomes one \\ , as text mode draws it.

    PowerPoint's converter pads each symbol with a space of its own and keeps the slide's space as well, so
    \\textsf{ \\alpha  and  \\beta } is the slide's "α and β". One space after a command only ends its name, as in
    TeX; two or more draw one. One space at the start, before a command, is the converter's pad and is dropped.
    Spaces after ^ and _ are dropped, since \\mathsf would refuse x^\\ 2.
    """
    def one(m):
        if m.group(1):
            spaces = len(m.group(2))
            return m.group(1) + ("\\ " if spaces > 1 else " " if spaces else "")
        if m.group(3):
            return m.group(3)
        return m.group(0) if m.group(0).startswith("\\") else "\\ "
    if re.match(r" \\[A-Za-z]", body):
        body = body[1:]
    return _SANS_SPACE.sub(one, body)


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
        elif word in _SIUNITX:
            text, pos = _siunitx(word, tex, end)
            out.append(_rewrite(text))  # as for \ce: a command in the number, such as \le, is rewritten as anywhere
        elif word == "surd":
            out.append(_SURD)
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
        elif word == "text" and first and (pieces := _text_pieces(first[0])):
            # braced, so that a script or an accent before the \text takes every piece
            out.append("{%s}" % "".join(_rewrite(p) if math else "\\text{%s}" % _rewrite(p) for p, math in pieces if p))
            pos = first[1]
        elif word == "ce" and first:
            out.append("{" + _rewrite(_ce(first[0])) + "}")  # braces keep it one group after ^ or _
            pos = first[1]
        elif word == "ce":
            raise FormulaError(CE_GROUP)
        elif word == "stackrel" and second:
            out.append("\\overset{%s}{%s}" % (_rewrite(first[0]), _rewrite(second[0])))
            pos = second[1]
        elif word == "substack":
            rows = _substack_rows(first[0]) if first else []
            if not any(rows):
                raise FormulaError(SUBSTACK_EMPTY)
            if len(rows) > MAX_ROWS:
                raise FormulaError(SUBSTACK_ROWS)
            out.append("\\substack{%s}" % r"\\".join(STRUT + _rewrite(r) for r in rows))
            pos = first[1]
        elif word == "textsf" and first:
            out.append("\\mathsf{%s}" % _sans(_rewrite(first[0])))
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


_IN_TEXT = ("ce",) + tuple(_SIUNITX)  # commands that draw math: inside a \text, mathtext would print their rewrite as letters


def _text_pieces(body: str):
    r"""[(source, is_math)] of a \text body, split around each _IN_TEXT command at its top level, so the command is
    drawn between two \text pieces; None when there is none. One nested deeper in braces is refused with TEXT_MATH."""
    pieces, pos = [], 0
    for m in _WORD.finditer(body):
        before = body[:m.start()]
        if m.group(1) not in _IN_TEXT or (len(before) - len(before.rstrip("\\"))) % 2 or m.start() < pos:
            continue  # another word, an escaped one, or one inside a group already taken
        group = _group(body, m.end()) if m.group(1) == "ce" else None
        if m.group(1) == "ce" and not group:
            continue  # left for _rewrite, which refuses it with the command's own message
        plain = re.sub(r"\\.", "", body[pos:m.start()])  # escaped braces are printed, not groups
        if plain.count("{") != plain.count("}"):
            raise FormulaError(TEXT_MATH)
        # a siunitx command missing an argument is refused here with the command's own message
        end = group[1] if group else _siunitx(m.group(1), body, m.end())[1]
        pieces += [(body[pos:m.start()], False), (body[m.start():end], True)]
        pos = end
    if not pieces:
        return None
    return pieces + [(body[pos:], False)]


# ---- mhchem's \ce: the common subset, turned into mathtext ----------------------------------------------------

_CE_ARROWS = {"<->": r"\leftrightarrow", "<=>": r"\rightleftharpoons", "->": r"\rightarrow", "<-": r"\leftarrow"}
_CE_ARROW_AT = re.compile("|".join(map(re.escape, _CE_ARROWS)))  # the three-character arrows come first
_CE_ARROW_RUN = re.compile(r"(?=[<=>-]*[<>])[<=>-]{2,}")  # an arrow-like run, such as <--> or <=>>, drawn or not
_CE_VARIABLE = re.compile(r"[a-uw-z]")  # a lone lower-case letter other than v (a precipitate): n in n H2O
_CE_WORDS = {"+": "+", "=": "=", "v": r"\downarrow", "^": r"\uparrow"}  # tokens that stand alone
_CE_STATES = ("(aq)", "(s)", "(l)", "(g)", "(sln)")
_CE_NUMBER = re.compile(r"\d+(?:[./]\d+)*")
# a leading number is a coefficient before a letter or (, with any isotope scripts in between
_CE_COEFFICIENT = re.compile(r"(?=[./]*\d)[\d./]+(?=(?:[\^_](?:\{[^{}]*\}|\d+))*[A-Za-z(])")
_CE_LETTERS = re.compile(r"[A-Za-z]+")
_CE_SUBSCRIPT = re.compile(r"\d+|[a-z]")  # after _: a count, or one letter, as in (CH2)_n
_CE_DIGITS = re.compile(r"\d+")
_CE_CHARGE = re.compile(r"[\d+-]+")
# a charge: a run of + or - at the end of the token, or just before its state, as in Na+(aq)
_CE_SIGNS = re.compile(r"[+-]+(?=(?:%s)?$)" % "|".join(map(re.escape, _CE_STATES)))
_CE_COMMAND = re.compile(r"\\[A-Za-z]+")
_CE_BONDED = re.compile(r"[A-Za-z0-9()\[\]{}\\]")  # what stands on both sides of a bond


def _ce_dollar(s: str, i: int):
    """(content, index after the closing $) of the $...$ starting at s[i]."""
    j = i + 1
    while j < len(s):
        if s[j] == "\\":
            j += 2
            continue
        if s[j] == "$":
            return s[i + 1:j], j + 1
        j += 1
    raise FormulaError(CE_DOLLAR)


def _ce_bracket(s: str, i: int):
    """(content, index after the closing bracket) of the arrow label [...] starting at s[i]."""
    depth, j = 0, i
    while j < len(s):
        if s[j] == "\\":
            j += 2
            continue
        if s[j] == "$":
            j = _ce_dollar(s, j)[1]
            continue
        depth += (s[j] == "[") - (s[j] == "]")
        if depth == 0:
            return s[i + 1:j], j + 1
        j += 1
    raise FormulaError(CE_ARROW)


def _ce_label(label: str) -> str:
    label = label.strip()
    if not label:
        return ""
    if label.startswith("$"):
        math, end = _ce_dollar(label, 0)
        if end == len(label):
            return math
    return _ce(label)


def _ce_script(token: str, i: int, plain: re.Pattern):
    """(content, index after) of the ^ or _ argument at token[i]: a {...} as typed, or a run matching plain; None."""
    if token[i + 1:i + 2] == "{":
        return _group(token, i + 1)
    m = plain.match(token, i + 1)
    return (m.group(), m.end()) if m else None


def _ce_species(token: str) -> str:
    """One species, read left to right."""
    if _CE_NUMBER.fullmatch(token):
        return token
    out, i, n = [], 0, len(token)

    def coefficient(i):
        m = _CE_COEFFICIENT.match(token, i)
        if not m:
            return i
        out.append(m.group() + r"\,")
        return m.end()

    i = coefficient(i)
    isotope = ""
    while i < n and token[i] in "^_":
        script = _ce_script(token, i, _CE_DIGITS)
        if not script:
            break
        isotope += "%s{%s}" % (token[i], script[0])
        i = script[1]
    if isotope:
        out.append("{}" + isotope)
    previous = None  # "letters", "count", ")" or "]": what a count, a charge or a . may follow
    while i < n:
        c, kind = token[i], None
        letters, command = _CE_LETTERS.match(token, i), _CE_COMMAND.match(token, i)
        if token[i:] in _CE_STATES:
            out.append(r"\mathrm{%s}" % token[i:])
            i = n
        elif letters:
            out.append(r"\mathrm{%s}" % letters.group())
            i, kind = letters.end(), "letters"
        elif command:
            out.append(command.group())
            i = command.end()
        elif _CE_DIGITS.match(token, i) and previous in ("letters", ")", "]"):
            count = _CE_DIGITS.match(token, i)
            out.append("_{%s}" % count.group())
            i, kind = count.end(), "count"
        elif c in "()[]":
            out.append(c)
            i, kind = i + 1, c
        elif c == "_" and previous in ("letters", ")", "]") and (script := _ce_script(token, i, _CE_SUBSCRIPT)):
            out.append("_{%s}" % script[0])
            i, kind = script[1], "count"
        elif c == "^" and (script := _ce_script(token, i, _CE_CHARGE)):
            out.append("^{%s}" % script[0])
            i = script[1]
        elif c in "+-" and previous and (signs := _CE_SIGNS.match(token, i)):
            out.append("^{%s}" % signs.group())
            i = signs.end()
        elif c == "*" or (c == "." and previous in ("letters", "count", ")", "]")
                          and re.match(r"[A-Za-z0-9]", token[i + 1:i + 2])):
            out.append(r"\cdot")
            i = coefficient(i + 1)
        elif c in "-=#" and _CE_BONDED.match(token[i - 1:i]) and _CE_BONDED.match(token[i + 1:i + 2]):
            raise FormulaError(CE_BOND)
        elif c == "+":
            raise FormulaError(CE_SPACE)  # a + inside a token, as in 2H2+O2
        else:
            raise FormulaError(CE_CHAR.format(c))
        previous = kind
    return "".join(out)


def _ce(body: str) -> str:
    r"""The mathtext for the body of a \ce{...}; FormulaError for what isn't drawn."""
    out, i, n = [], 0, len(body)  # out holds (mathtext, kind): a "number" before a "species" gets a thin space
    while i < n:
        arrow, run = _CE_ARROW_AT.match(body, i), _CE_ARROW_RUN.match(body, i)
        if body[i].isspace():
            i += 1
        elif run and run.group() not in _CE_ARROWS:
            raise FormulaError(CE_ARROW_KIND.format(run.group()))
        elif body[i] == "$":
            math, i = _ce_dollar(body, i)
            # $n$ or $\frac{1}{2}$ is a coefficient; $+$ or $\rightarrow$, with no letter or digit, is not
            out.append((math, "number" if re.search(r"[A-Za-z0-9]", re.sub(r"\\[A-Za-z]+", "", math)) else "math"))
        elif arrow:
            i, labels = arrow.end(), []
            while body[i:i + 1] == "[":
                if len(labels) == 2:
                    raise FormulaError(CE_ARROW)
                label, i = _ce_bracket(body, i)
                labels.append(_ce_label(label))
            if i < n and not body[i].isspace():
                raise FormulaError(CE_SPACE)
            drawn = _CE_ARROWS[arrow.group()]
            above, below = (labels + ["", ""])[:2]
            if above:
                drawn = r"\overset{%s}{%s}" % (above, drawn)
            if below:
                drawn = r"\underset{%s}{%s}" % (below, drawn)
            out.append((drawn, "arrow"))
        else:
            j = i
            while j < n and not body[j].isspace() and body[j] != "$":
                j += 1
            token, i = body[i:j], j
            if _CE_ARROW_AT.search(token):
                raise FormulaError(CE_SPACE)
            if token in _CE_WORDS:
                out.append((_CE_WORDS[token], "word"))
            elif _CE_NUMBER.fullmatch(token) or _CE_VARIABLE.fullmatch(token):
                out.append((_ce_species(token), "number"))  # a coefficient typed apart from its species: 2 H2O, n H2O
            else:
                out.append((_ce_species(token), "species"))
    result = ""
    for k, (drawn, kind) in enumerate(out):
        if k:
            result += r"\," if out[k - 1][1] == "number" and kind == "species" else " "
        result += drawn
    if not result:
        raise FormulaError(CE_GROUP)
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


def _savefig(fig, pad: float, box=None) -> bytes:
    """The figure saved in its tight box, or in box (inches), with pad around it."""
    buf = io.BytesIO()
    # savefig pads only a box it computes itself, so a given one is padded here
    fig.savefig(buf, format="png", dpi=DPI, transparent=True,
                bbox_inches="tight" if box is None else box.padded(pad), pad_inches=pad)
    return buf.getvalue()


def _save(fig, box=None) -> bytes:
    """The figure as a PNG that cuts off no ink. The tight box is the text's box, which an overhanging glyph leaves;
    box, when given, is saved in instead of the tight box, and is re-cut the same way."""
    png = _savefig(fig, PAD, box)
    image = Image.open(io.BytesIO(png))
    w, h = image.size
    ink = image.getchannel("A").getbbox()
    if not ink or (ink[0] > 0 and ink[1] > 0 and ink[2] < w and ink[3] < h):
        return png
    wide = Image.open(io.BytesIO(_savefig(fig, WIDE_PAD, box)))
    left, top, right, bottom = wide.getchannel("A").getbbox()
    off, grow = round((WIDE_PAD - PAD) * DPI), round(PAD * DPI)  # off: where the plain picture sits in the wide one
    crop = (max(min(off, left - grow), 0), max(min(off, top - grow), 0),
            min(max(off + w, right + grow), wide.width), min(max(off + h, bottom + grow), wide.height))
    buf = io.BytesIO()
    wide.crop(crop).save(buf, format="png", dpi=(DPI, DPI))
    return buf.getvalue()


# ---- typed characters: rewritten or refused before mathtext sees them -------------------------------------------
# The cm fontset looks up U+00A1-U+00C4 by raw code in the Computer Modern fonts, which keep other glyphs there
# (a typed plus-minus draws delta), and draws a dummy sign for a character no font has. Neither raises.

TEXT_CHARACTER = "Put {} outside \\text: inside it, mathtext draws another character."
TYPED_CHARACTER = "Can't draw {}: mathtext draws another character in its place. Write it as a LaTeX command."
_DEGREE = "\u00b0"
_SIGNS = {
    "±": r"\pm", "\u00b5": r"\mu", "½": r"\frac{1}{2}", "¼": r"\frac{1}{4}", "¾": r"\frac{3}{4}",
    "\u2219": r"\cdot",  # bullet operator, pasted from PDFs as a product: cm draws kappa, upright fonts a caron
    "£": r"\sterling", "¢": r"\cent", "¥": r"\yen", "©": r"\copyright", "®": r"\circledR", "§": r"\S", "¶": r"\P",
    "À": r"\grave{A}", "Á": r"\acute{A}", "Â": r"\hat{A}", "Ã": r"\tilde{A}", "Ä": r"\ddot{A}",
}
_SUPERSCRIPTS = dict(zip("²³¹⁰ⁱ⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ", "2310i456789+-=()n"))
_SUBSCRIPTS = dict(zip("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₔₕₖₗₘₙₚₛₜ", "0123456789+-=()aeox\u0259hklmnpst"))
_FIXED_SPACES = [chr(c) for c in range(0x2002, 0x200B)] + ["\u202f"]
_DROPPED = {"\u00ad": "", "\u200b": ""}  # soft hyphen, zero-width space
_MATH_SPACES = {"\u00a0": " ", **dict.fromkeys(_FIXED_SPACES, r"\,"), **_DROPPED}
_TEXT_SWAPS = {"\u00b5": "\u03bc", "\u00a0": " ", **dict.fromkeys(_FIXED_SPACES, " "), **_DROPPED}
# drawn as something else: all of U+00A1-U+00C4 but the left guillemet, the not sign and the middle dot
_MISDRAWN = {chr(c) for c in range(0xA1, 0xC5)} - set("«¬·")
_IN_TABLE = {_DEGREE, *_SIGNS, *_SUPERSCRIPTS, *_SUBSCRIPTS}


@lru_cache(maxsize=1)
def _fallback_charmap() -> frozenset:
    """Code points STIXGeneral has: where mathtext looks when cm has no glyph, before it draws the dummy sign."""
    return frozenset(get_font(findfont("STIXGeneral")).get_charmap())


def _no_glyph(c: str) -> bool:
    return ord(c) not in _fallback_charmap()


def _typed_text(part: str) -> str:
    """A \\text body with its command: mathtext reads no commands there, so only plain characters can stand in."""
    out = []
    for c in part:
        if c in _TEXT_SWAPS:
            c = _TEXT_SWAPS[c]
        elif c.isspace():
            c = " "
        elif not c.isascii() and (c in _IN_TABLE or c in _MISDRAWN or _no_glyph(c)):
            raise FormulaError(TEXT_CHARACTER.format(c))
        out.append(c)
    return "".join(out)


def _typed_text_group(part: str, body: str) -> str:
    """A \\text group, part, with its body. A \\ce or siunitx command in it is drawn as math (_text_pieces), so its
    typed characters follow the math rules, as in \\text{at \\SI{20}{°C}}; the rest follows _typed_text's."""
    try:
        pieces = _text_pieces(body)
    except FormulaError:
        pieces = None  # _rewrite refuses it later, with the same message
    if not pieces:
        return _typed_text(part)
    out = [part[:len(part) - len(body) - 1]]  # \text{, with any spaces before the brace
    for source, is_math in pieces:
        if is_math:
            _typed_math(source, 0, len(source), out)
        else:
            out.append(_typed_text(source))
    return "".join(out) + "}"


# a math run that ends in a superscript or a subscript, which a second one of the same sign cannot follow
_ENDS_IN_SCRIPT = {sign: re.compile(r"\%s ?(?:\w|\\[A-Za-z]+|\{[^{}]*\})$" % sign) for sign in "^_"}
# a group just opened by a sign, as in x^{ or s_ {, or a root's index just opened, \sqrt[: the script is already there
_OPENS_SCRIPT = {"^": re.compile(r"(?:\^ ?\{|\\sqrt ?\[)$"), "_": re.compile(r"_ ?\{$")}


def _unescaped(tex: str, i: int) -> bool:
    """Whether tex[i] follows an even number of backslashes, so is not escaped."""
    return (i - len(tex[:i].rstrip("\\"))) % 2 == 0


def _typed_math(tex: str, pos: int, end: int, out: list) -> None:
    """Append tex[pos:end], which is math, to out with its typed characters rewritten."""
    while pos < end:
        c, after = tex[pos], pos + 1
        if c.isascii():
            piece = c
        elif c in _SUPERSCRIPTS or c in _SUBSCRIPTS or c == _DEGREE:
            done = "".join(out).rstrip(" ")
            if c == _DEGREE:
                sign, script = "^", r"\circ"
            else:
                table, sign = (_SUPERSCRIPTS, "^") if c in _SUPERSCRIPTS else (_SUBSCRIPTS, "_")
                while after < end and tex[after] in table:
                    after += 1
                script = "".join(table[d] for d in tex[pos:after])
            if done[-1:] in ("^", "_") and _unescaped(done, len(done) - 1):
                piece = "{%s}" % script  # x^² is x^{2}: the sign is typed already
            elif (m := _OPENS_SCRIPT[sign].search(done)) and _unescaped(done, m.start()):
                piece = script  # x^{²} is x^{2}, x^{°} is x^{\circ}, \sqrt[³]{x} is \sqrt[3]{x}: raised once, not twice
            elif _ENDS_IN_SCRIPT[sign].search(done) or (c == _DEGREE and not (
                    done[-1:].isalnum() or done[-1:] in (")", "]", "}"))):
                piece = "{}%s{%s}" % (sign, script)  # m²° would be a double superscript; °C has no base
            else:
                piece = "%s{%s}" % (sign, script)
        elif c in _SIGNS:
            piece = _SIGNS[c]
        elif c in _MATH_SPACES:
            piece = _MATH_SPACES[c]
        elif c.isspace():
            piece = " "  # a line or paragraph separator, an ideographic space: spaces, as they were before
        elif c in _MISDRAWN or _no_glyph(c):
            raise FormulaError(TYPED_CHARACTER.format(c))
        else:
            piece = c
        before = tex[:pos]
        if piece != " " and (len(before) - len(before.rstrip("\\"))) % 2:
            piece = tex[pos:after]  # after a lone backslash a rewrite would make \\, a row break; mathtext reports it
        out.append(piece)
        if not c.isascii():
            out.append(_gap(out, tex, after))  # \mu m, not \mum
        pos = after


def _typed(tex: str) -> str:
    """Rewrite or refuse the typed characters mathtext would draw wrongly; \\text bodies have their own rules."""
    out, pos = [], 0
    for m in _TEXT.finditer(tex):
        group = _group(tex, m.end()) if m.start() >= pos else None
        if group:
            _typed_math(tex, pos, m.start(), out)
            out.append(_typed_text_group(tex[m.start():group[1]], group[0]))
            pos = group[1]
    _typed_math(tex, pos, len(tex), out)
    return "".join(out)


# matplotlib has one mathtext parser for the whole process, and the PNG route runs on a thread pool. Every parse here
# holds this lock, with the reset before it, so one request can neither clear another's flag mid-parse nor share the
# parser with it. Reentrant, so code that holds it may still call _measure.
_PARSER = threading.RLock()


def _fresh_parser():
    """Clear the flag that matplotlib's one shared mathtext parser leaves set when a parse fails.

    The parser sets _needs_space_after_subsuper on an operator such as \\log followed by _ or ^, and clears it only
    when a parse succeeds. After a refused formula (\\log_ for one), the next formula drawn would gain a thin space
    after its first script, and _render's cache would keep that picture. Called before every parse here, under
    _PARSER.
    """
    from matplotlib.mathtext import MathTextParser

    if MathTextParser._parser is not None:
        MathTextParser._parser._needs_space_after_subsuper = False


@lru_cache(maxsize=256)
def _render(tex: str) -> bytes:
    with _PARSER, rc_context({"mathtext.fontset": "cm"}):
        _fresh_parser()
        fig = Figure()
        fig.text(0, 0, f"${tex}$", fontsize=FONT_SIZE, color=COLOR)
        return _save(fig)


# ---- environments: aligned, cases and matrices, laid out here and drawn cell by cell ---------------------------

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


# a matrix script's argument when it is not a {group}: one command, one escaped character or one character. Its
# arguments go with a command (_argument_end, shared with the limits).
_MATRIX_SCRIPT_ARG = re.compile(r"\\(?:[A-Za-z]+|.)|[^\\{}^_ ]")


def _matrix_scripts(suffix):
    """({"_" or "^": argument}, the rest) of the scripts a matrix's suffix starts with.

    Primes among the scripts are the superscript, before any ^ argument, as in TeX: '^{2} and _{ij}'^{2} put
    ^{\\prime 2} at the corner. Primes after a ^, or a second run of them, are a double superscript and refused.
    A script without a whole argument stays in the rest, for mathtext to report."""
    found, pos, primes = {}, 0, 0
    while True:
        rest = suffix[pos:].lstrip(" ")
        run = len(rest) - len(rest.lstrip("'"))
        if run:
            if primes or "^" in found:
                raise FormulaError("A matrix takes one _ and one ^ at most.")
            primes, pos = run, len(suffix) - len(rest) + run
            continue
        if not rest.startswith(("_", "^")):
            break
        mark, rest = rest[0], rest[1:].lstrip(" ")
        group = _group(rest, 0)
        if group:
            argument, end = group
        else:
            m = _MATRIX_SCRIPT_ARG.match(rest)
            end = None if not m else _argument_end(rest, m.group(0)[1:], m.end()) if m.group(0)[0] == "\\" else m.end()
            if end is None:
                break
            argument = rest[:end]
        if mark in found:
            raise FormulaError("A matrix takes one _ and one ^ at most.")
        found[mark] = argument
        pos = len(suffix) - len(rest) + end
    if primes:
        found["^"] = "\\prime" * primes + (" " + found["^"] if "^" in found else "")
    return found, _strip(suffix[pos:])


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
        if "\n" in outside or "\\\\" in _outside_substack(outside):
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
    if kind in _MATRICES and widest > MAX_COLS:
        raise FormulaError(f"At most {MAX_COLS} columns in a matrix; this one has {widest}.")
    return kind, _strip(prefix), rows, _strip(suffix), delims, align


@lru_cache(maxsize=512)
def _measure(tex, size=FONT_SIZE):
    """(width, height above the baseline, depth) in points of one mathtext string; (0, 0, 0) when empty."""
    if not tex:
        return (0.0, 0.0, 0.0)
    from matplotlib.mathtext import MathTextParser

    with _PARSER, rc_context({"mathtext.fontset": "cm"}):
        _fresh_parser()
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
    with _PARSER, rc_context({"mathtext.fontset": "cm"}):
        _fresh_parser()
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
        found, suffix = _matrix_scripts(suffix)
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
    """The box in inches to save a matrix with delimiters in, without padding: _save pads it, and re-cuts it when a
    letter beside the matrix inks past it.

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
    return Bbox.from_extents(min(xs), tight.y0, max(xs), tight.y1)


@lru_cache(maxsize=256)
def _render_environment(tex: str) -> bytes:
    _, pieces = _compose(tex)
    with _PARSER, rc_context({"mathtext.fontset": "cm"}):
        _fresh_parser()
        fig = _figure(pieces)
        return _save(fig, _ink_box(fig, pieces) if any(p.role == "delimiters" for p in pieces) else None)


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
    with _PARSER, rc_context({"mathtext.fontset": "cm"}):
        _fresh_parser()
        texts, braces = _compose_braces(tex)
        return _save(_brace_figure(texts, braces))


def render_formula(tex: str) -> bytes:
    """PNG bytes (transparent background, dark text) for one LaTeX expression; FormulaError when it can't."""
    tex = _clean(tex)
    try:
        tex = _typed(tex)  # first, so that both paths and _rewrite see only what mathtext draws rightly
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
