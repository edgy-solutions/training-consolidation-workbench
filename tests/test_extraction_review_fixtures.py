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
