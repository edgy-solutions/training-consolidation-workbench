"""A synthetic course with one section per slide type, for the per-type parity tests and the golden decks.

Every text is invented, generic engineering-training prose. Each section's plans are built so the type's interesting
cases occur under the default capacities: a body long enough to continue, a figure where one is allowed, a table where
`table_rows` is above 0, and for hero both a statement and an image. One plan (in the documentary section) is untitled.
The figure is the one image the fixture reader holds; the project and deck are the hydraulics ones.
"""
from src.publishing.course import ReaderLookup, build_course
from src.publishing.pagination import SLIDE_TYPES
from src.workbench.slide_plans import stored_json
from tests.deck_fixtures import plans_course_data, reader

FIG = "![Schematic](fixture://images/895392accf24--slide_4_img_0.png)"
DECK = plans_course_data()["project"]["deck_ids"][0]
SRC = [f"{DECK}_p{n}" for n in (1, 2)]


def _bullets(prefix, n):
    return "\n".join(f"- {prefix} {i}" for i in range(1, n + 1))


def _rows(n):
    return "| Item | Value | Unit |\n|---|---|---|\n" + "\n".join(f"| Item {i} | {10 * i} | mm |" for i in range(1, n + 1))


def _sentences(n):
    return " ".join(f"Sentence {i} states one further generic detail about the inspected assembly." for i in range(1, n + 1))


# type -> [(plan id suffix, title, markdown)]
PLANS = {
    "documentary": [
        ("a", "Inspection steps", _bullets("Check step", 8) + "\n\n" + FIG),
        ("b", "", _bullets("Untitled step", 7)),
    ],
    "split": [("a", "Assembly overview", _sentences(9) + "\n\n" + FIG)],
    "grid": [("a", "Quick checks", _bullets("Short check", 7) + "\n\n" + FIG)],
    "hero": [
        ("a", "Key statement", "Every connection is checked twice before the line is pressurised, and no exception is made "
                               "for a connection that was checked yesterday by someone else on the crew."),
        ("b", "Hero image", FIG),
    ],
    "content_caption": [
        ("a", "Captioned figure", "Figure 1: the assembly in its rest position.\n\n" + FIG),
        ("b", "Captioned table", "Measured values for the sample.\n\n" + _rows(5)),
    ],
    "table": [("a", "Reference values", "Values as measured.\n\n" + _rows(11)),
              ("b", "Reference chart", "The same values, charted.\n\n" + FIG)],
    "blank": [("a", "Free notes", _sentences(14) + "\n\n" + FIG)],
}


def course_data():
    nodes = [{"id": "n-root", "parent_id": "proj-hydraulics", "title": "Slide types", "order": 0, "content_markdown": "",
              "key_concepts": [], "source_refs": [], "is_unassigned": False}]
    for order, t in enumerate(SLIDE_TYPES, start=1):
        plans = [{"id": f"{t}-{sfx}", "title": title, "slide_type": t, "content_markdown": md, "origin": "edited",
                  "source_slide_ids": list(SRC)} for sfx, title, md in PLANS[t]]
        content = "\n\n".join(p["content_markdown"] for p in plans)
        nodes.append({"id": f"n-{t}", "parent_id": "n-root", "title": f"Section {t}", "order": order,
                      "content_markdown": content, "key_concepts": [f"Concept for {t}"], "source_refs": list(SRC),
                      "is_unassigned": False, "notes": f"Presenter note for the {t} section.",
                      "slide_plans": stored_json(1, content, plans)})
    return {"project": plans_course_data()["project"], "nodes": nodes}


def course():
    d = course_data()
    return build_course(d["project"], d["nodes"], ReaderLookup(reader()))


def leaf_id(slide_type):
    return f"n-{slide_type}"
