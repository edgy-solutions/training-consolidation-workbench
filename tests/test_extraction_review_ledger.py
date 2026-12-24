"""The screen's reviewer rules, all through record_verdict (ruling 5). The ledger's own rules are in test_review_ledger_contract.py."""
from datetime import datetime, timedelta, timezone

import pytest

from src.extraction_review.ledger import (FakeLedger, LedgerConflict, LedgerError, LedgerFault, LedgerRuleError, PieceFacts,
                                          ledger, record_verdict)

H = "a" * 64
DOC = "repo/doc.md"
PID = "repo/doc.md#p1"
PROPOSED = PieceFacts(kind="warning", type="proposed", suggested_type="caution", source_changed=False)
TERM = PieceFacts(kind="term", type=None, suggested_type=None, source_changed=False)


def rec(led, status="approved", facts=PROPOSED, **kw):
    args = dict(doc_id=DOC, piece_id=PID, text_sha256=H, status=status, reviewer_id="u1", reviewer_role="role",
                facts=facts, chosen_type="note" if facts is PROPOSED and status == "approved" else None)
    args.update(kw)
    return record_verdict(led, **args)


def test_a_refusal_the_screen_does_not_know_is_a_fault_not_a_rule(monkeypatch):
    """Only the refusals a reviewer can cause are 422s; anything else (here the ledger's own seq) is a LedgerFault."""
    led = FakeLedger()

    def broken(**kw):
        raise LedgerError("new entry: seq is not an integer of 1 or more")
    monkeypatch.setattr(led, "record", broken)
    with pytest.raises(LedgerFault):
        rec(led)


@pytest.mark.parametrize("kw", [
    {"status": "maybe"}, {"reviewer_id": "  "}, {"reviewer_role": ""}, {"text_sha256": "A" * 64},
    {"text_sha256": "a" * 63}, {"reviewer_id": " u1"}, {"reviewer_id": "u1 "}, {"reviewer_id": "u" * 201},
    {"reviewer_id": "u\n1"}, {"reviewer_id": "u\r1"}, {"reviewer_id": None}, {"piece_id": "other#p"}, {"note": "x" * 501}, {"note": "a\nb"}, {"note": "a\rb"},
])
def test_shape_refusals(kw):
    with pytest.raises(LedgerRuleError):
        rec(FakeLedger(), **kw)


def test_reviewer_id_at_limit_ok_and_stored_as_given():
    assert rec(FakeLedger(), reviewer_id="u" * 200).reviewer_id == "u" * 200


def test_note_at_limit_ok():
    assert rec(FakeLedger(), note="x" * 500).note == "x" * 500


def test_refusal_messages_name_no_piece():
    with pytest.raises(LedgerRuleError) as e:
        rec(FakeLedger(), piece_id="other#p")
    assert DOC not in str(e.value) and "other" not in str(e.value)


def test_proposed_approve_needs_a_valid_type():
    for bad in (None, "proposed", "bogus"):
        with pytest.raises(LedgerRuleError):
            rec(FakeLedger(), chosen_type=bad)


def test_proposed_reject_and_withdraw_take_no_type():
    led = FakeLedger()
    with pytest.raises(LedgerRuleError):
        rec(led, status="rejected", chosen_type="note")
    rec(led, status="rejected")
    with pytest.raises(LedgerRuleError):
        rec(led, status="unreviewed", chosen_type="note")
    assert rec(led, status="unreviewed").status == "unreviewed"


def test_other_pieces_take_no_type():
    with pytest.raises(LedgerRuleError):
        rec(FakeLedger(), facts=TERM, chosen_type="note")
    assert rec(FakeLedger(), facts=TERM).chosen_type == ""
    structural_warning = PieceFacts("warning", "caution", None, False)
    with pytest.raises(LedgerRuleError):
        rec(FakeLedger(), facts=structural_warning, chosen_type="note")


def test_source_changed_cannot_be_approved_but_can_be_rejected():
    facts = PieceFacts("warning", "proposed", "note", True)
    led = FakeLedger()
    with pytest.raises(LedgerRuleError, match="can be rejected, not approved"):
        rec(led, facts=facts, chosen_type="note")
    assert rec(led, status="rejected", facts=facts).status == "rejected"


def test_withdraw_with_no_entry_refused():
    with pytest.raises(LedgerRuleError, match="nothing to withdraw"):
        rec(FakeLedger(), status="unreviewed")


def test_same_status_and_type_refused_different_type_allowed():
    led = FakeLedger()
    rec(led)
    with pytest.raises(LedgerRuleError, match="already approved"):
        rec(led)
    assert rec(led, chosen_type="warning").seq == 2
    with pytest.raises(LedgerRuleError, match="already unreviewed"):
        rec(led, status="unreviewed")
        rec(led, status="unreviewed")


def test_withdraw_then_reapprove_and_latest_wins_history_kept():
    led = FakeLedger()
    rec(led)
    rec(led, status="unreviewed")
    rec(led)
    h = led.history(DOC, PID, H)
    assert [e.seq for e in h] == [1, 2, 3]
    assert [e.status for e in h] == ["approved", "unreviewed", "approved"]
    assert led.latest(DOC, PID, H) == h[-1]
    assert led.latest(DOC, PID, "b" * 64) is None


def test_history_is_a_copy_append_only():
    led = FakeLedger()
    rec(led)
    led.history(DOC, PID, H).clear()
    assert len(led.history(DOC, PID, H)) == 1
    assert not any(hasattr(led, n) for n in ("delete", "remove", "update", "overwrite"))


def test_seq_conflict(monkeypatch):
    led = FakeLedger()
    rec(led)
    monkeypatch.setattr(led, "_history", lambda *a: [])  # another writer took seq 1 since we looked
    with pytest.raises(LedgerConflict):
        rec(led, status="rejected", facts=TERM, chosen_type=None)
    assert len(led._entries) == 1


def test_suggested_type_comes_from_facts_and_identity_from_args():
    e = rec(FakeLedger(), chosen_type="warning", reviewer_id="u9")
    assert (e.suggested_type, e.chosen_type, e.reviewer_id, e.reviewer_role) == ("caution", "warning", "u9", "role")
    with pytest.raises(TypeError):
        rec(FakeLedger(), suggested_type="note")  # the caller cannot pass one


def test_reviewed_at_from_clock():
    led = FakeLedger(clock=lambda: datetime(2026, 12, 19, 10, 11, 12, 999, tzinfo=timezone.utc))
    assert rec(led).reviewed_at == "2026-12-19T10:11:12Z"


def test_type_rule_applies_to_warnings_only():
    # a non-warning piece whose data says type "proposed" is not a proposed warning: no type to choose
    odd = PieceFacts(kind="term", type="proposed", suggested_type=None, source_changed=False)
    assert rec(FakeLedger(), facts=odd, chosen_type=None).status == "approved"
    with pytest.raises(LedgerRuleError):
        rec(FakeLedger(), facts=odd, chosen_type="note")


@pytest.mark.parametrize("value", ["real", "off", "true", "on", ""])
def test_ledger_env_only_fake_turns_it_on(monkeypatch, value):
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_LEDGER", value)
    assert ledger() is None


def test_reviewed_at_is_utc_for_a_non_utc_clock():
    plus2 = timezone(timedelta(hours=2))
    led = FakeLedger(clock=lambda: datetime(2026, 12, 19, 12, 0, 0, tzinfo=plus2))
    assert rec(led).reviewed_at == "2026-12-19T10:00:00Z"


def test_ledger_env(monkeypatch):
    monkeypatch.delenv("WB_EXTRACTION_REVIEW_LEDGER", raising=False)
    assert ledger() is None
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_LEDGER", "fake")
    assert ledger() is ledger() and ledger() is not None


# ---- record_verdict's own rules (the ledger's are in test_review_ledger_contract.py) ----

def test_suggested_type_is_derived_from_the_piece():
    led = FakeLedger()
    assert rec(led, facts=PieceFacts("warning", "proposed", "caution", False), chosen_type="note").suggested_type == "caution"
    assert rec(led, facts=PieceFacts("warning", "proposed", None, False), piece_id=PID + "2", chosen_type="note").suggested_type == "untyped"
    assert rec(led, facts=PieceFacts("warning", "proposed", "bogus", False), piece_id=PID + "3", chosen_type="note").suggested_type == "untyped"
    assert rec(led, facts=TERM, piece_id=PID + "4").suggested_type == ""
    assert rec(led, facts=PieceFacts("warning", "caution", "note", False), piece_id=PID + "5").suggested_type == ""


def test_none_becomes_empty_at_the_boundary_and_back_in_the_view():
    from src.extraction_review.ledger import entry_view
    e = rec(FakeLedger(), facts=TERM)
    assert (e.suggested_type, e.chosen_type) == ("", "")
    v = entry_view(e)
    assert (v["suggested_type"], v["chosen_type"], "schema" in v) == (None, None, False)
    u = entry_view(rec(FakeLedger(), facts=PieceFacts("warning", "proposed", None, False), chosen_type="note"))
    assert (u["suggested_type"], u["chosen_type"]) == (None, "note")


def test_ledger_errors_become_rule_errors_and_conflicts(monkeypatch):
    led = FakeLedger()
    rec(led, facts=TERM)
    with pytest.raises(LedgerRuleError, match="already approved") as e:
        rec(led, facts=TERM)
    assert DOC not in str(e.value)
    monkeypatch.setattr(led, "_history", lambda *a: [])
    with pytest.raises(LedgerConflict):
        rec(led, facts=TERM, status="rejected")


def test_the_ledger_is_not_asked_when_the_source_changed():
    led = FakeLedger()
    with pytest.raises(LedgerRuleError, match="can be rejected"):
        rec(led, facts=PieceFacts("term", None, None, True))
    assert len(led.for_document(DOC)) == 0
