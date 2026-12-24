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

Still refused, with the parser's message: environments (aligned, cases, matrix...), \\\\, \\boxed,
\\underbrace/\\overbrace, \\SI and \\ce.
"""
import io
import re
from functools import lru_cache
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


class FormulaError(ValueError):
    """The expression can't be rendered; str(e) is a message for the person who typed it."""


def _clean(tex: str) -> str:
    tex = (tex or "").strip()
    # People paste "$...$", "$$...$$", "\(...\)" or "\[...\]"; mathtext wants the bare expression.
    for left, right in (("$$", "$$"), ("$", "$"), ("\\(", "\\)"), ("\\[", "\\]")):
        if len(tex) > len(left) + len(right) and tex.startswith(left) and tex.endswith(right):
            tex = tex[len(left):-len(right)].strip()
            break
    if not tex:
        raise FormulaError("Type a formula first.")
    if len(tex) > MAX_TEX:
        raise FormulaError(f"That formula is {len(tex)} characters; the limit is {MAX_TEX}.")
    if "\n" in tex or "\\\\" in tex:
        raise FormulaError("One line only: insert each line of a multi-line formula as its own formula.")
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
        hint = " The formula renderer has no environments (aligned, matrix) or \\boxed."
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


def render_formula(tex: str) -> bytes:
    """PNG bytes (transparent background, dark text) for one LaTeX expression; FormulaError when it can't."""
    tex = _clean(tex)
    try:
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
