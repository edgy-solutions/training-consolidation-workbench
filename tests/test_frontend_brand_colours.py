"""Every brand-* colour class the frontend uses must be declared in index.css's @theme.

Tailwind 4 takes its theme from CSS. frontend/tailwind.config.js is not loaded (index.css has no
@config), so a colour that exists only there yields no CSS at all: the deck template's Save button
rendered as white text on a transparent background. The frontend has no test runner, so this scans it.
"""
import re
from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[1] / "frontend" / "src"
USE = re.compile(r"\b(?:bg|text|border|ring|from|to|via|fill|stroke|outline|divide|decoration)-brand-([a-z]+)")
DECLARED = re.compile(r"--color-brand-([a-z]+)\s*:")


def used_brand_colours():
    found = {}
    for path in list(FRONTEND.rglob("*.tsx")) + list(FRONTEND.rglob("*.ts")):
        for m in USE.finditer(path.read_text(encoding="utf-8")):
            found.setdefault(m.group(1), path.name)
    return found


def declared_brand_colours(css):
    theme = re.search(r"@theme\s*\{([^}]*)\}", css)
    return set(DECLARED.findall(theme.group(1))) if theme else set()


def test_every_brand_colour_used_is_declared_in_the_css_theme():
    declared = declared_brand_colours((FRONTEND / "index.css").read_text(encoding="utf-8"))
    used = used_brand_colours()
    assert used, "expected the frontend to use brand colours"
    missing = {c: f for c, f in used.items() if c not in declared}
    assert not missing, f"brand colours used but not declared in index.css @theme: {missing}"


def test_the_check_flags_a_theme_without_the_colour():
    assert declared_brand_colours('@import "tailwindcss";') == set()
    assert declared_brand_colours("@theme {\n  --color-brand-teal: #0d9488;\n}") == {"teal"}
