"""Slide plans: the read migration, the joined markdown and the validation (src/workbench/slide_plans.py)."""
import json

from src.workbench.slide_plans import STALE_NOTICE, joined_markdown, plans_view, stored_json, validate_plans

NODE = {"id": "n1", "title": "Pumps", "content_markdown": "- a\n- b  \n", "target_layout": "split",
        "source_refs": ["s1", "s2", "s3"], "slide_plans": None}


def plan(i, **kw):
    return {"id": f"p{i}", "title": f"T{i}", "slide_type": "documentary", "content_markdown": f"- c{i}",
            "source_slide_ids": [], "origin": "edited", **kw}


def stored(node, rev, plans, content=None):
    return stored_json(rev, node["content_markdown"] if content is None else content, plans)


def test_no_plans_is_one_plan_byte_equal_to_the_content():
    v = plans_view(NODE)
    assert v == {"rev": 0, "notice": None, "stored": False, "plans": [{
        "id": "n1/1", "title": "Pumps", "slide_type": "split", "content_markdown": "- a\n- b  \n",
        "source_slide_ids": ["s1", "s2", "s3"], "origin": "synthesized"}]}


def test_unknown_layout_and_missing_fields_fall_back():
    v = plans_view({"id": "n2", "target_layout": "weird"})
    p = v["plans"][0]
    assert (p["slide_type"], p["title"], p["content_markdown"], p["source_slide_ids"]) == ("documentary", "", "", [])
    assert plans_view({"id": "n2", "target_layout": None})["plans"][0]["slide_type"] == "documentary"


def test_empty_and_unparseable_plans_are_no_plans(capsys):
    for raw in ("", None, "{not json", "[1]", '{"plans": 3}'):
        v = plans_view({**NODE, "slide_plans": raw})
        assert (v["rev"], v["stored"], v["notice"]) == (0, False, None) and len(v["plans"]) == 1
    assert "WARN" in capsys.readouterr().out


def test_stored_plans_whose_content_changed_open_as_one_slide_with_the_stored_rev():
    raw = stored(NODE, 4, [plan(1), plan(2)], content="something else")
    v = plans_view({**NODE, "slide_plans": raw})
    assert (v["rev"], v["stored"], v["notice"]) == (4, False, STALE_NOTICE)
    assert [p["id"] for p in v["plans"]] == ["n1/1"] and v["plans"][0]["content_markdown"] == NODE["content_markdown"]


def test_stored_plans_are_read_and_filtered_to_the_current_sources():
    raw = stored(NODE, 2, [plan(1, source_slide_ids=["s1", "gone"]), plan(2, source_slide_ids=["s3", "s2"])])
    v = plans_view({**NODE, "slide_plans": raw})
    assert (v["rev"], v["stored"], v["notice"]) == (2, True, None)
    assert [p["source_slide_ids"] for p in v["plans"]] == [["s1"], ["s3", "s2"]]
    narrowed = plans_view({**NODE, "source_refs": ["s2"], "slide_plans": raw})
    assert [p["source_slide_ids"] for p in narrowed["plans"]] == [[], ["s2"]]


def test_joined_markdown():
    one = {"title": "Pumps", "content_markdown": "- a\n\n"}
    assert joined_markdown("Pumps", [one]) == "- a\n\n"
    other = {"title": "Other", "content_markdown": "- a\n\n"}
    assert joined_markdown("Pumps", [other]) == "## Other\n\n- a"
    two = [{"title": "One", "content_markdown": "- a  \n"}, {"title": "", "content_markdown": "- b"}]
    assert joined_markdown("Pumps", two) == "## One\n\n- a\n\n- b"
    assert joined_markdown("Pumps", []) == ""


def test_the_one_plan_round_trip_is_byte_equal():
    v = plans_view(NODE)
    assert joined_markdown(NODE["title"], v["plans"]) == NODE["content_markdown"]


def test_stored_json_is_compact_sorted_and_hashes_the_content():
    raw = stored_json(3, "x", [plan(1)])
    assert " " not in raw.replace("T1", "").replace("- c1", "")
    obj = json.loads(raw)
    assert (obj["v"], obj["rev"], len(obj["content_sha"])) == (1, 3, 64) and list(obj) == sorted(obj)


def test_validate_plans_accepts_good_plans_and_defaults_the_origin():
    p = plan(1, source_slide_ids=["s1"])
    del p["origin"]
    assert validate_plans([p], ["s1", "s2"]) == [] and p["origin"] == "edited"
    assert validate_plans([], ["s1"]) == []


def test_validate_plans_problems():
    def problems(*plans, ids=("s1",)):
        return validate_plans(list(plans), list(ids) if ids is not None else None)

    assert problems("x") == ["plan 1: must be an object"]
    assert validate_plans("x", []) == ["plans must be a list"]
    assert any("id must be a non-empty" in m for m in problems(plan(1, id="")))
    assert any("longer than 200" in m for m in problems(plan(1, id="x" * 201)))
    assert any("used twice" in m for m in problems(plan(1), plan(1)))
    assert any("title" in m for m in problems(plan(1, title="t" * 501)))
    assert any("slide_type" in m for m in problems(plan(1, slide_type="nope")))
    assert any("content_markdown" in m for m in problems(plan(1, content_markdown="x" * 200_001)))
    assert any("content_markdown" in m for m in problems(plan(1, content_markdown=None)))
    assert any("duplicates" in m for m in problems(plan(1, source_slide_ids=["s1", "s1"])))
    assert any("source_slide_ids must be" in m for m in problems(plan(1, source_slide_ids="s1")))
    bad = problems(plan(1, source_slide_ids=["s1", "zz", "yy", "zz"]))
    assert len(bad) == 2 and "zz, yy" in bad[1] or "zz, yy" in bad[0]
    assert any("origin" in m for m in problems(plan(1, origin="robot")))
    assert any("at most 200" in m for m in problems(*[plan(i) for i in range(201)]))
    assert problems(plan(1, source_slide_ids=["anything"]), ids=None) == []


def test_a_stored_rev_that_is_a_bool_or_not_a_whole_number_reads_as_zero():
    sha = json.loads(stored_json(0, NODE["content_markdown"], []))["content_sha"]
    for bad in (True, False, "3", 2.5, None):
        raw = json.dumps({"v": 1, "rev": bad, "content_sha": sha, "plans": [plan(1)]})
        assert plans_view({**NODE, "slide_plans": raw})["rev"] == 0, bad
    assert plans_view({**NODE, "slide_plans": stored(NODE, 1, [plan(1)])})["rev"] == 1  # a True would read as 1
