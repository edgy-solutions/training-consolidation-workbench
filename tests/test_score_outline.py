"""scripts/score_outline.py: the outline scorer runs without a model or stores, and its counts add up."""
import importlib.util
import inspect
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _scorer():
    spec = importlib.util.spec_from_file_location("score_outline", ROOT / "scripts" / "score_outline.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _query_of(fn):
    return re.search(r'query = """(.*?)"""', inspect.getsource(fn), re.S).group(1)


def test_the_mirrored_queries_are_the_generators_queries():
    """A changed generator query must be mirrored in FixtureGraph before the scorer counts again."""
    so = _scorer()
    from src.services.generator_service import GeneratorService as G
    assert so._qhash(_query_of(G._fetch_source_outlines)) == so.FixtureGraph.OUTLINE_QUERY
    assert so._qhash(_query_of(G._fetch_all_slides_for_courses)) == so.FixtureGraph.ALL_SLIDES_QUERY


def test_an_unmirrored_query_is_refused():
    so = _scorer()
    with pytest.raises(RuntimeError, match="does not mirror"):
        so.FixtureGraph([]).execute_query("MATCH (n) DETACH DELETE n", {})


def test_fallback_run_counts_add_up(tmp_path, capsys):
    so = _scorer()
    assert so.main(["--harmonizer", "fallback", "--scenario", "edge", "--scenario", "nested",
                    "--out", str(tmp_path)]) == 0
    data = json.loads((tmp_path / "scores.json").read_text(encoding="utf-8"))
    assert [r["scenario"] for r in data["results"]] == ["edge", "nested"]
    known = {c for c, _ in so.CAUSES}
    for r in data["results"]:
        s = r["slides"]
        assert s["placed"] + s["unplaced"] == s["ingested"] > 0
        assert sum(r["unplaced_by_cause"].values()) == s["unplaced"]
        assert set(r["unplaced_by_cause"]) <= known
        assert all(set(d) == {"deck", "slide", "cause", "why"} for d in r["unplaced"])  # no slide text
    assert (tmp_path / "outlines.json").exists()
    # the outline saved by one run replays to the same scores
    again = tmp_path / "again"
    assert so.main(["--replay", str(tmp_path), "--scenario", "edge", "--scenario", "nested",
                    "--out", str(again)]) == 0
    replayed = json.loads((again / "scores.json").read_text(encoding="utf-8"))
    strip = lambda rs: [{k: v for k, v in r.items() if k not in ("seconds", "model")} for r in rs]  # noqa: E731
    assert strip(replayed["results"]) == strip(data["results"])
    # neither run called the model, so neither claims a retry count; the input was the same
    for r, q in zip(data["results"], replayed["results"]):
        assert r["model"]["retries"] is None and q["model"]["retries"] is None
        assert r["model"]["input_chars"] == q["model"]["input_chars"]


def test_the_committed_baseline_covers_every_set_and_compares_in_three_lines(capsys):
    """Every change is compared against this baseline: it must stay complete and readable."""
    so = _scorer()
    base = ROOT / "tests" / "fixtures" / "outline_score" / "baseline-2026-12-08"
    scores = json.loads((base / "scores.json").read_text(encoding="utf-8"))
    outlines = json.loads((base / "outlines.json").read_text(encoding="utf-8"))
    assert [r["scenario"] for r in scores["results"]] == list(so.SCENARIOS)
    assert set(outlines) == set(so.SCENARIOS)
    assert scores["meta"]["harmonizer"] == "model"
    so.compare(base / "scores.json", base / "scores.json")
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 3 and lines[0].startswith("all: placed 124 -> 124 of 575")


def test_model_time_and_retries_sit_next_to_the_placement_numbers():
    sc = _scorer()
    unmeasured = sc.model_calls({"mode": "replay", "input": [{"a": 1}]})
    assert unmeasured["retries"] is None and unmeasured["input_chars"] > 0
    assert "not called (replay)" in sc.model_line(unmeasured)

    def attempt(n, secs, outcome):
        return {"call": 1, "attempt": n, "seconds": secs, "outcome": outcome, "timeout_s": 600}

    m = sc.model_calls({"mode": "model", "input": [], "attempts": [
        attempt(1, 600.0, "APIConnectionError"), attempt(2, 462.0, "ok")]})
    assert (m["attempts"], m["retries"], m["seconds"], m["over_limit"]) == (2, 1, 1062.0, True)
    assert "1 retries" in sc.model_line(m) and "OVER THE TIME LIMIT" in sc.model_line(m)
    assert sc.model_brief(m) == "1062.0s/1 retries OVER LIMIT"

    clean = sc.model_calls({"mode": "model", "input": [], "attempts": [attempt(1, 148.0, "ok")]})
    assert (clean["retries"], clean["over_limit"]) == (0, False)
