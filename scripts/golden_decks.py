"""The golden decks: one small JSON file per slide type and template, summarising what the exporter writes for the
synthetic per-type course (tests/slide_type_fixtures.py).

    uv run --frozen python scripts/golden_decks.py --write   # rewrite tests/fixtures/golden_decks/<template>/<type>.json
    uv run --frozen python scripts/golden_decks.py           # exit 1 and print a diff when the export no longer matches

A file holds, per slide of that type's pages, in deck order: the layout name, each placeholder's idx and text (a
picture placeholder reads as a picture), the picture count, the figure ids the page was built from (never bytes), the
real tables (rows of cell text) and the notes text. Nothing in it is a time or a path.
"""
import argparse
import difflib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pptx import Presentation  # noqa: E402

from src.publishing.deck_export import export_deck, load_mapping  # noqa: E402
from src.publishing.pagination import SLIDE_TYPES, deck_pages  # noqa: E402
from tests.deck_fixtures import resolver  # noqa: E402
from tests.slide_type_fixtures import course  # noqa: E402
from tests.test_preview_export_parity import _mapping  # noqa: E402

GOLDEN = ROOT / "tests" / "fixtures" / "golden_decks"
TEMPLATES = ("standin", "type-roles")  # the two whose layouts differ for the slide types


def summarize_slide(slide, page) -> dict:
    placeholders, tables = [], []
    for ph in sorted(slide.placeholders, key=lambda p: p.placeholder_format.idx):
        idx = ph.placeholder_format.idx
        if ph.has_text_frame:
            placeholders.append({"idx": idx, "text": [p.text for p in ph.text_frame.paragraphs]})
        else:
            placeholders.append({"idx": idx, "picture": True})
    for sh in slide.shapes:
        if sh.has_table:
            tables.append([[c.text for c in row.cells] for row in sh.table.rows])
    pictures = sum(1 for sh in slide.shapes._spTree if sh.tag.endswith("}pic"))
    notes = slide.notes_slide.notes_text_frame.text if slide.has_notes_slide else ""
    return {"layout": slide.slide_layout.name, "placeholders": placeholders, "pictures": pictures,
            "figures": [page.figure] if page.figure else [], "tables": tables, "notes": notes}


def build(template, work) -> dict:
    """{slide type: the summary of that type's slides} for the course exported under `template`."""
    c = course()
    mapping_path = _mapping(Path(work) / template, template)
    out = export_deck(c, mapping_path, Path(work) / f"{template}.pptx", resolver())
    mapping = load_mapping(mapping_path)
    pages = deck_pages(c, mapping)
    slides = list(Presentation(str(out)).slides)
    assert len(pages) == len(slides)
    return {t: {"slide_type": t, "template": template,
                "slides": [summarize_slide(s, p) for s, p in zip(slides, pages) if p.plan_id and p.slide_type == t]}
            for t in SLIDE_TYPES}


def text(summary) -> str:
    return json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def path_of(template, slide_type) -> Path:
    return GOLDEN / template / f"{slide_type}.json"


def current() -> dict:
    """{(template, type): the text the golden file should hold}."""
    out = {}
    with tempfile.TemporaryDirectory() as work:
        for template in TEMPLATES:
            for t, summary in build(template, work).items():
                out[(template, t)] = text(summary)
    return out


def diffs(want) -> list:
    """Unified diffs of the checked-in files against the export, one string per file that differs or is missing."""
    found = []
    for (template, t), new in sorted(want.items()):
        p = path_of(template, t)
        old = p.read_text(encoding="utf-8") if p.is_file() else ""
        if old != new:
            found.append("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                                      f"{template}/{t}.json (checked in)", f"{template}/{t}.json (export now)")))
    return found


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--write", action="store_true", help="write the golden files instead of checking them")
    args = ap.parse_args(argv)
    want = current()
    if args.write:
        for (template, t), new in want.items():
            p = path_of(template, t)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(new, encoding="utf-8", newline="\n")
        print(f"wrote {len(want)} files under {GOLDEN}")
        return 0
    bad = diffs(want)
    for d in bad:
        print(d)
    if bad:
        print(f"{len(bad)} golden deck file(s) differ; if the change is intended run: uv run --frozen python scripts/golden_decks.py --write")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
