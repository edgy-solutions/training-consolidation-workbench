"""The shared review-ledger test set: what any ledger must do.

The rules come from doc-tools d59645cbd1b20b16644166e5f0871a09ccb91c16, package `doctools_review_ledger` (`validate`,
`writer.LedgerWriter.record`, `ReviewLedger.for_document`; contract: playbook-structure.md section 13). Both ledgers run every test: the
workbench's fake, and the real one (a dev-only pin). On Python 3.12 and later a missing package fails the real param; below 3.12, where the
package cannot install, it skips. A ledger is built by a factory taking
`tmp_path` and returns an object with `record(**kw)` and `for_document(doc_id)`.
The screen's own rules are NOT here: see test_extraction_review_ledger.py.
"""
import sys
from datetime import datetime, timezone

import pytest

from src.extraction_review.ledger import FakeLedger, LedgerError

H = "a" * 64
DOC = "repo/doc.md"
PID = "repo/doc.md#p1"

CLOCK = lambda: datetime(2026, 12, 22, 9, 8, 7, tzinfo=timezone.utc)


class RealLedger:
    """The real writer and reader over a directory store, with its errors translated to the workbench's."""

    def __init__(self, tmp_path):
        from doctools_review_ledger import ReviewLedger, open_read_store
        from doctools_review_ledger.writer import LedgerWriter, open_store
        self.store = open_store(str(tmp_path))
        self._writer = LedgerWriter(self.store, clock=CLOCK)
        self._reader = ReviewLedger(open_read_store(str(tmp_path)))

    def _translated(self, fn, *a, **kw):
        from doctools_review_ledger import LedgerError as RealError
        try:
            return fn(*a, **kw)
        except RealError as e:
            raise LedgerError(str(e)) from None

    def record(self, **kw):
        return self._translated(self._writer.record, **kw)

    def for_document(self, doc_id):
        return self._translated(self._reader.for_document, doc_id)


def _fake(tmp_path):
    return FakeLedger(clock=CLOCK)


def _real(tmp_path):
    if sys.version_info < (3, 12):
        pytest.skip("doctools_review_ledger needs Python 3.12")
    return RealLedger(tmp_path)     # on 3.12+ a missing package is an ImportError, not a skip


LEDGER_FACTORIES = [_fake, _real]


@pytest.fixture(params=LEDGER_FACTORIES, ids=["fake", "real"])
def ledger(request, tmp_path):
    return request.param(tmp_path)


def rec(led, **kw):
    args = dict(doc_id=DOC, piece_id=PID, text_sha256=H, status="rejected", reviewer_role="role", reviewer_id="u1")
    args.update(kw)
    return led.record(**args)


def proposed(led, status="approved", chosen_type="note", **kw):
    return rec(led, status=status, suggested_type="caution", chosen_type=chosen_type if status == "approved" else "", **kw)


@pytest.mark.parametrize("kw", [
    {"doc_id": ""}, {"doc_id": "  "}, {"piece_id": ""}, {"piece_id": "other#p"},
    {"text_sha256": "A" * 64}, {"text_sha256": "a" * 63}, {"text_sha256": "a" * 65}, {"text_sha256": "g" * 64},
    {"status": "maybe"}, {"reviewer_role": ""}, {"reviewer_role": "  "},
    {"reviewer_id": ""}, {"reviewer_id": "  "}, {"reviewer_id": " u1"}, {"reviewer_id": "u1 "}, {"reviewer_id": "u" * 201},
    {"reviewer_id": "u\n1"}, {"reviewer_id": "u\r1"}, {"reviewer_id": None},
    {"note": "x" * 501}, {"note": "a\nb"}, {"note": "a\rb"},
    {"suggested_type": "bogus"}, {"chosen_type": "bogus", "suggested_type": "caution", "status": "approved"},
    {"chosen_type": "untyped", "suggested_type": "caution", "status": "approved"},
])
def test_refuses_what_validate_refuses(ledger, kw):
    with pytest.raises(LedgerError):
        rec(ledger, **kw)
    assert ledger.for_document(DOC).entries == ()


def test_accepts_the_edges(ledger):
    assert rec(ledger, reviewer_id="u" * 200, note="x" * 500).reviewer_id == "u" * 200
    for st in ("approved", "rejected"):
        assert rec(ledger, piece_id=f"{PID}-{st}", status=st).status == st


def test_piece_id_must_start_with_doc_id_but_may_equal_it(ledger):
    assert rec(ledger, piece_id=DOC).seq == 1


def test_reviewer_role_is_stored_as_given(ledger):
    assert rec(ledger, reviewer_role=" Role ").reviewer_role == " Role "


def test_type_rules(ledger):
    with pytest.raises(LedgerError):
        rec(ledger, status="approved", chosen_type="note")                       # a chosen type needs a suggested one
    with pytest.raises(LedgerError):
        rec(ledger, status="rejected", suggested_type="caution", chosen_type="note")  # and an approval
    with pytest.raises(LedgerError):
        rec(ledger, status="approved", suggested_type="caution")                 # approving a proposed warning needs one
    for s in ("warning", "caution", "note", "untyped"):
        rec(ledger, piece_id=f"{PID}-{s}", status="rejected", suggested_type=s)
    for c in ("warning", "caution", "note"):
        assert rec(ledger, piece_id=f"{PID}-a{c}", status="approved", suggested_type="untyped", chosen_type=c).chosen_type == c
    assert rec(ledger, piece_id=f"{PID}-plain", status="approved").chosen_type == ""


def test_refusals_name_no_document_piece_or_note(ledger):
    with pytest.raises(LedgerError) as e:
        rec(ledger, doc_id="secretdoc", piece_id="secretdoc#p", note="secretnote", status="maybe")
    assert not any(w in str(e.value) for w in ("secretdoc", "secretnote"))


def test_entry_shape_and_empties(ledger):
    e = rec(ledger)
    assert (e.schema, e.seq, e.note, e.suggested_type, e.chosen_type) == ("review-ledger-entry/2", 1, "", "", "")
    assert (e.doc_id, e.piece_id, e.text_sha256, e.status, e.reviewer_id, e.reviewer_role) == (DOC, PID, H, "rejected", "u1", "role")
    assert e.reviewed_at == "2026-12-22T09:08:07Z"


def test_seq_is_latest_plus_one_per_piece_and_hash(ledger):
    assert rec(ledger).seq == 1
    assert rec(ledger, status="unreviewed").seq == 2
    assert rec(ledger, status="approved").seq == 3
    assert rec(ledger, text_sha256="b" * 64).seq == 1
    assert rec(ledger, piece_id=PID + "2").seq == 1


def test_latest_wins_and_history_is_kept(ledger):
    rec(ledger)
    rec(ledger, status="approved")
    rev = ledger.for_document(DOC)
    assert [e.seq for e in rev.entries] == [1, 2]
    assert rev.latest()[(PID, H)].status == "approved"
    assert rev.status(PID, H).status == "approved"


def test_withdrawing_with_no_entry_is_refused(ledger):
    with pytest.raises(LedgerError, match="nothing to withdraw"):
        rec(ledger, status="unreviewed")
    rec(ledger)
    assert rec(ledger, status="unreviewed").status == "unreviewed"
    with pytest.raises(LedgerError, match="already unreviewed"):
        rec(ledger, status="unreviewed")


def test_repeating_status_and_type_is_refused_a_new_type_is_not(ledger):
    proposed(ledger)
    with pytest.raises(LedgerError, match="already approved"):
        proposed(ledger)
    assert proposed(ledger, chosen_type="warning").seq == 2
    rec(ledger, piece_id=PID + "r")
    with pytest.raises(LedgerError, match="already rejected"):
        rec(ledger, piece_id=PID + "r", note="another reason")


def test_a_refused_record_writes_nothing(ledger):
    rec(ledger)
    with pytest.raises(LedgerError):
        rec(ledger)
    assert len(ledger.for_document(DOC)) == 1


def test_a_taken_seq_is_a_ledger_error(ledger):
    rec(ledger)
    if isinstance(ledger, FakeLedger):
        ledger._history = lambda *a: []     # another writer took seq 1 since we looked
    else:
        ledger.store.list = lambda prefix: []
    with pytest.raises(LedgerError, match="already exists"):
        rec(ledger, status="approved")


def test_entries_cannot_be_changed(ledger):
    e = rec(ledger)
    with pytest.raises(Exception):
        e.status = "approved"
    assert not any(hasattr(ledger, n) for n in ("delete", "remove", "update", "overwrite", "put"))


def test_for_document_reads_one_document_only(ledger):
    rec(ledger)
    rec(ledger, doc_id="repo/other.md", piece_id="repo/other.md#p1")
    rev = ledger.for_document(DOC)
    assert len(rev) == 1 and rev.entries[0].doc_id == DOC
    assert len(ledger.for_document("repo/none.md")) == 0


def test_status_of_an_unseen_piece_is_unreviewed(ledger):
    st = ledger.for_document(DOC).status(PID, H)
    assert (st.status, st.reviewer_role, st.reviewed_at, st.chosen_type) == ("unreviewed", "", "", "")
    proposed(ledger, chosen_type="warning")
    st = ledger.for_document(DOC).status(PID, H)
    assert (st.status, st.reviewer_role, st.chosen_type) == ("approved", "role", "warning")


def test_for_document_refuses_a_seq_gap(ledger):
    e = rec(ledger)
    rec(ledger, status="approved")
    if isinstance(ledger, FakeLedger):
        del ledger._entries[(DOC, PID, H, 1)]
    else:
        from doctools_review_ledger import entry_key
        (ledger.store.root / entry_key(e)).unlink()
    with pytest.raises(LedgerError, match="gap"):
        ledger.for_document(DOC)


def test_for_document_refuses_another_documents_entry(ledger):
    e = rec(ledger, doc_id="repo/other.md", piece_id="repo/other.md#p1")
    if isinstance(ledger, FakeLedger):
        ledger._entries[(DOC, e.piece_id, H, 1)] = e
    else:
        from doctools_review_ledger import piece_prefix
        key = piece_prefix(DOC, e.piece_id, H) + "000001.json"      # the other document's entry, filed under this one
        ledger.store.put_new(key, e.to_json())
    with pytest.raises(LedgerError, match="not at the key its content names"):
        ledger.for_document(DOC)


@pytest.mark.parametrize("piece_id, seq", [("repo/doc.md#p2", 1), (PID, 2)], ids=["wrong-piece", "wrong-seq"])
def test_for_document_refuses_an_entry_filed_under_another_key_of_the_same_document(ledger, piece_id, seq):
    e = rec(ledger)                                                 # names (DOC, PID, H, 1)
    if isinstance(ledger, FakeLedger):
        ledger._entries[(DOC, piece_id, H, seq)] = e
    else:
        from doctools_review_ledger import piece_prefix
        ledger.store.put_new(piece_prefix(DOC, piece_id, H) + f"{seq:06d}.json", e.to_json())
    with pytest.raises(LedgerError, match="not at the key its content names"):
        ledger.for_document(DOC)
