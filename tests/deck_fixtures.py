"""Shared builders for the deck export tests."""
import json
import shutil
from pathlib import Path

from src.publishing.course import FixtureImageResolver, ReaderLookup, build_course
from src.publishing.image_ids import qualify
from src.workbench.fixture_reader import FixtureReader, MultiFixtureReader

ROOT = Path(__file__).resolve().parent
FIXTURE_DIR = ROOT / "fixtures" / "training"
COURSE_JSON = ROOT / "fixtures" / "export" / "hydraulics-course.json"
STANDIN_DIR = ROOT / "fixtures" / "templates" / "standin"
PLANS_COURSE_JSON = ROOT / "fixtures" / "export" / "hydraulics-course-plans.json"
COURSE_ID = json.loads((FIXTURE_DIR / "golden.json").read_text(encoding="utf-8"))["neo4j"]["course"]["props"]["id"]


def reader():
    return MultiFixtureReader([FixtureReader(FIXTURE_DIR)])


def image_id(name):
    return qualify(COURSE_ID, name)


def course_data():
    return json.loads(COURSE_JSON.read_text(encoding="utf-8"))


def golden_course():
    d = course_data()
    return build_course(d["project"], d["nodes"], ReaderLookup(reader()))


def plans_course_data():
    return json.loads(PLANS_COURSE_JSON.read_text(encoding="utf-8"))


def plans_course():
    """The hydraulics project with synthetic slide plans on its leaves."""
    d = plans_course_data()
    return build_course(d["project"], d["nodes"], ReaderLookup(reader()))


def long_course():
    """The golden course with a body that continues, on a leaf and on a section (the shapes the split tests build)."""
    from src.publishing.course import Section, iter_leaves
    course = golden_course()
    list(iter_leaves(course))[0].body = "# Pascal's Law\n" + "\n".join(f"- point {i}" for i in range(1, 9))
    next(c for c in course.children if isinstance(c, Section)).body = "\n".join(f"- overview {i}" for i in range(1, 8))
    return course


WORLD_JSON = ROOT.parent / "frontend" / "e2e" / "world.json"


def world_json():
    """The end-to-end world (invented: bread and bicycles), as frontend/e2e/world.json holds it."""
    return json.loads(WORLD_JSON.read_text(encoding="utf-8"))


def world_data():
    """The world in the shape build_course takes: {project, nodes}. The project root is not a node; the project's
    decks are the world's source courses. Its slides have no images, so its pages have no figures."""
    w = world_json()
    nodes = [dict(n, key_concepts=[]) for n in w["outline"] if n["parent_id"] is not None]
    return {"project": {"id": w["project"]["id"], "title": w["project"]["title"], "deck_ids": [c["id"] for c in w["courses"]]},
            "nodes": nodes}


class WorldLookup:
    """Deck lookup for the world's source courses: slide `<id>_p<n>` for n = 1..slideCount, each teaching one concept."""

    def deck_slides(self, deck_id):
        course = next((c for c in world_json()["courses"] if c["id"] == deck_id), None)
        if course is None:
            return None
        return [{"id": f"{deck_id}_p{i}", "course_id": deck_id, "filename": f"{deck_id}.pptx", "number": i,
                 "teaches": [{"name": f"{course['concept']} {i}", "salience": None, "related_terms": []}]}
                for i in range(1, course["slideCount"] + 1)]


def world_course():
    d = world_data()
    return build_course(d["project"], d["nodes"], WorldLookup())


# every course the export tests build, for the preview/export parity test: (name, builder, node data or None)
PARITY_COURSES = [("golden", golden_course, course_data), ("plans", plans_course, plans_course_data),
                  ("long", long_course, course_data), ("world", world_course, world_data)]


def resolver():
    return FixtureImageResolver(reader(), [COURSE_ID])


def copy_standin(dest):
    """A writable copy of the stand-in template folder; returns the mapping path."""
    dest = Path(dest)
    shutil.copytree(STANDIN_DIR, dest, ignore=shutil.ignore_patterns("make_standin.py", "__pycache__"))
    return dest / "deck-template.yaml"
