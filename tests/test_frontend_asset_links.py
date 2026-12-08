"""Links the api hands out are api-relative (/source/fixture-asset/...). At work the UI and the api are on
different hosts, so such a link must go through assetSrc (frontend/src/api.ts) before the browser loads it;
otherwise the UI host answers with its own index.html and the image is blank.

The frontend has no test runner, so this scans its source: every image src and every markdown image link
built from an api `.url` must be wrapped in assetSrc(...), and the editor's minio:// resolver must pass its
results through assetSrc too.
"""
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "frontend" / "src"

# <img src={...}>, image.create({ src: ... }), and `![alt](${...})` templates
_SRC_ATTR = re.compile(r"\bsrc(?:=\{|:\s*)([^,}\n]+)")
_MD_LINK = re.compile(r"\]\(\$\{([^}]*)\}\)")


def unwrapped_api_links(text: str):
    """(line number, expression) for each image link built from a `.url` without assetSrc."""
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        for pattern in (_SRC_ATTR, _MD_LINK):
            for m in pattern.finditer(line):
                expr = m.group(1)
                if re.search(r"\burl\b|\.url\b", expr) and "assetSrc(" not in expr:
                    found.append((n, expr.strip()))
    return found


# Expressions that already hold an assetSrc result. Each entry needs a reason.
ALREADY_WRAPPED = {
    ("assetPlaceholders.ts", "hit.url"),  # the cache stores assetSrc(url), see resolveAssetPlaceholders
}


def _sources():
    return sorted(p for p in SRC.rglob("*") if p.suffix in (".ts", ".tsx"))


def test_every_image_link_from_the_api_goes_through_assetSrc():
    offenders = [f"{p.relative_to(SRC)}:{n}: {expr}"
                 for p in _sources() for n, expr in unwrapped_api_links(p.read_text(encoding="utf-8"))
                 if (p.relative_to(SRC).as_posix(), expr) not in ALREADY_WRAPPED]
    assert not offenders, "image links that skip assetSrc:\n" + "\n".join(offenders)


def test_the_editor_resolver_passes_resolved_links_through_assetSrc():
    editor = (SRC / "components" / "MarkdownEditor.tsx").read_text(encoding="utf-8")
    assert "assetSrc(presigned)" in editor


def test_the_checker_catches_the_drawer_regression():
    # The three call sites as they were before the fix (regression from the SourceReader port).
    before = "\n".join([
        "const node = schema.nodes.image.create({ src: asset.url, alt: altText });",
        "const imageMarkdown = `\\n\\n![${filename}](${url})\\n\\n`;",
        "e.dataTransfer.setData('text/plain', `![${image.filename}](${image.url})`);",
    ])
    assert [n for n, _ in unwrapped_api_links(before)] == [1, 2, 3]
    after = "const node = schema.nodes.image.create({ src: assetSrc(asset.url), alt: altText });"
    assert unwrapped_api_links(after) == []
