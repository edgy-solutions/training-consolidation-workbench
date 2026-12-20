"""The extraction review fixtures: copied cases are byte-identical to doc-tools, the source yields the model-found pieces."""
import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from src.extraction_review.pieces import FIXTURE_CASES, FixturePieceSource, piece_source

DOC_TOOLS = Path.home() / "git" / "doc-tools"
COMMIT = "a03657d2b65a8731fc90da067a5a3dcdfe457f34"
COPIED = ["c2_review_status", "c6_warning_kept", "c11_structural_vs_unreviewed", "c12_structural_ties_approved"]
OWN = ["w1_second_scope", "w2_source_changed"]


def _sources(case):
    d = json.loads((FIXTURE_CASES / case / "case.json").read_text())
    return d["sources"]


@pytest.mark.parametrize("case", COPIED + OWN)
def test_md_hash_matches_except_w2(case):
    for s in _sources(case):
        got = hashlib.sha256((FIXTURE_CASES / case / s["file"]).read_bytes()).hexdigest()
        assert (got != s["md_sha256"]) == (case == "w2_source_changed")


@pytest.mark.skipif(not DOC_TOOLS.exists(), reason="doc-tools clone not present")
@pytest.mark.parametrize("case", COPIED)
def test_copied_cases_are_byte_identical(case):
    base = f"tests/fixtures/playbook_structure/conflicts/{case}"
    names = [p.name for p in (FIXTURE_CASES / case).iterdir()]
    for name in names:
        r = subprocess.run(["git", "-C", str(DOC_TOOLS), "show", f"{COMMIT}:{base}/{name}"], capture_output=True)
        if r.returncode != 0:
            pytest.skip("doc-tools commit not available")
        assert (FIXTURE_CASES / case / name).read_bytes() == r.stdout


@pytest.fixture(scope="module")
def pieces():
    return FixturePieceSource(FIXTURE_CASES).pieces()


def test_only_model_found_pieces(pieces):
    # c2: 3, c6: 1, c11: 1, c12: 1, w1: 2, w2: 1
    assert len(pieces) == 9
    assert not any(p.piece_id.endswith(("#handover-proc", "#team-proc", "#structural-term")) for p in pieces)


def test_ids_and_hashes(pieces):
    for p in pieces:
        assert p.doc_id == f"{p.repo}/{p.path}"
        assert p.piece_id.startswith(p.doc_id + "#")
        assert p.text_sha256 == hashlib.sha256(p.text.encode()).hexdigest()
        assert p.model is None and p.prompt_version is None
    assert len({p.piece_id for p in pieces}) == len(pieces)


def test_source_changed_only_on_w2(pieces):
    assert [p.piece_id for p in pieces if p.source_changed] == ["example-playbooks/runbooks/rotate-a-log.md#rotate-proposed"]


def test_contained_for_every_fixture_piece(pieces):
    assert all(p.contained for p in pieces)


def test_source_lines_clamped_with_hit(pieces):
    p = next(p for p in pieces if p.piece_id.endswith("#handover-proposed"))
    lines = FixturePieceSource(FIXTURE_CASES).source_lines(p)
    assert [l["n"] for l in lines] == [6, 7, 8, 9, 10, 11]
    assert [l["n"] for l in lines if l["hit"]] == [9]


def test_piece_source_env(monkeypatch):
    monkeypatch.delenv("WB_EXTRACTION_REVIEW_SOURCE", raising=False)
    assert piece_source() is None
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_SOURCE", "fixture")
    assert piece_source() is not None


def _temp_source(tmp_path, text, md, lines):
    """One model-found term piece over `md`, in a case folder of its own (the shared fixtures stay untouched)."""
    case = tmp_path / "t1"
    case.mkdir()
    (case / "s.md").write_bytes(md.encode())
    (case / "case.json").write_text(json.dumps({
        "sources": [{"id": "s", "file": "s.md", "md_sha256": hashlib.sha256(md.encode()).hexdigest(), "kind": "playbook",
                     "repo": "r", "path": "s.md", "scope": "x", "commit": "1"}],
        "pieces": [{"id": "p", "source": "s", "kind": "term", "found_by": "model", "lines": lines, "text": text}]}))
    return FixturePieceSource(tmp_path)


def test_hash_is_over_the_exact_text(tmp_path):
    text = "  padded\n"
    (piece,) = _temp_source(tmp_path, text, "padded\nmore\n", [1, 1]).pieces()
    assert piece.text == text
    assert piece.text_sha256 == hashlib.sha256(text.encode()).hexdigest()
    assert piece.text_sha256 != hashlib.sha256(text.strip().encode()).hexdigest()


def test_contained_ignores_whitespace_and_line_breaks_only(tmp_path):
    (piece,) = _temp_source(tmp_path, "alpha  beta\ngamma", "alpha beta\ngamma\n", [1, 2]).pieces()
    assert piece.contained is True
    other_dir = tmp_path / "x"
    other_dir.mkdir()
    (other,) = _temp_source(other_dir, "alpha delta", "alpha beta\ngamma\n", [1, 2]).pieces()
    assert other.contained is False


@pytest.mark.parametrize("first", [1, 2])
def test_source_lines_never_start_below_line_one(tmp_path, first):
    src = _temp_source(tmp_path, "x", "one\ntwo\nthree\nfour\nfive\n", [first, first])
    (piece,) = src.pieces()
    lines = src.source_lines(piece)
    assert lines[0]["n"] == 1 and lines[0]["text"] == "one"
    assert [l["n"] for l in lines] == list(range(1, first + 4))


@pytest.mark.parametrize("value", ["real", "off", "fixtures", "on"])
def test_piece_source_only_for_fixture(monkeypatch, value):
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_SOURCE", value)
    assert piece_source() is None
