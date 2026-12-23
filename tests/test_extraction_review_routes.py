"""Extraction review routes: access by scope, queue, piece, verdicts. No graph, no model, no network."""
import json

import pytest
import requests
from fastapi.testclient import TestClient

from src.auth import security
from src.auth.security import User, get_current_user
from src.extraction_review import ledger as ledger_mod
from src.workbench import main

SCOPES = {"ops-internal": {"object_type": "review_scope", "object": "review:ops", "relation": "operations_reviewer"},
          "security-internal": {"object_type": "review_scope", "object": "review:sec", "relation": "safety_reviewer"}}


class Decider:
    """Grants by object id; records every (object_type, object, relation, subject) asked."""
    def __init__(self, granted):
        self.granted, self.asked, self.full = set(granted), [], []

    def __call__(self, object_type, object_id, relation, subject_id):
        self.asked.append((object_id, subject_id))
        self.full.append((object_type, object_id, relation, subject_id))
        return object_id in self.granted


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TOPAZ_DIRECTORY_URL", "http://topaz.test:9393")
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_UI", "on")
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_SOURCE", "fixture")
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_LEDGER", "fake")
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_WRITES", "on")
    monkeypatch.setenv("WB_STORE_WRITES", "off")  # verdicts must not depend on the graph-writes switch
    monkeypatch.setenv("EXTRACTION_REVIEW_SCOPES", json.dumps(SCOPES))
    monkeypatch.setattr(ledger_mod, "_LEDGER", ledger_mod.FakeLedger())
    def boom(*a, **k):
        raise AssertionError("neo4j must not be touched")
    monkeypatch.setattr(main.neo4j_client, "execute_query", boom)
    monkeypatch.setitem(main.app.dependency_overrides, get_current_user, lambda: User(id="reviewer-1", email="r@example.com"))
    d = Decider({"review:ops"})
    monkeypatch.setattr(security, "_relation_granted", d)
    def no_capability(*a, **k):
        raise AssertionError("extraction review asks for the scope's relation, not a capability")
    monkeypatch.setattr(security, "_capability_granted", no_capability)
    return d


@pytest.fixture
def client(env):
    return TestClient(main.app)


def all_pieces(c, state="open"):
    return c.get("/extraction-review/queue", params={"state": state}).json()["pieces"]


def pid(c, suffix):
    return next(p for p in all_pieces(c) + all_pieces(c, "decided") if p["piece_id"].endswith(suffix))


def verdict(c, p, status="rejected", **kw):
    body = {"doc_id": p["doc_id"], "piece_id": p["piece_id"], "text_sha256": p["text_sha256"], "status": status}
    body.update(kw)
    return c.post("/extraction-review/verdicts", json=body)


def test_flag_off_disables_access_and_404s_everything_else(client, env, monkeypatch):
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_UI", "off")
    r = client.get("/extraction-review/access")
    assert r.json() == {"enabled": False, "scopes": [], "source": None, "ledger": None, "writes_enabled": True}
    assert env.asked == []
    assert client.get("/extraction-review/queue").status_code == 404
    assert client.get("/extraction-review/piece", params={"doc_id": "a", "piece_id": "a#b"}).status_code == 404
    assert client.post("/extraction-review/verdicts", json={}).status_code == 404


def test_access_asks_once_per_scope_with_that_scopes_object(client, env):
    r = client.get("/extraction-review/access").json()
    assert r == {"enabled": True, "scopes": ["ops-internal"], "source": "fixture", "ledger": "fake", "writes_enabled": True}
    assert sorted(env.asked) == [("review:ops", "reviewer-1"), ("review:sec", "reviewer-1")]


def test_access_without_source_or_ledger(client, monkeypatch):
    monkeypatch.delenv("WB_EXTRACTION_REVIEW_SOURCE")
    monkeypatch.delenv("WB_EXTRACTION_REVIEW_LEDGER")
    r = client.get("/extraction-review/access").json()
    assert (r["source"], r["ledger"]) == (None, None)
    assert client.get("/extraction-review/queue").json() == {"pieces": []}


def test_unconfigured_directory_is_empty_scopes(client, env, monkeypatch):
    monkeypatch.delenv("TOPAZ_DIRECTORY_URL")
    assert client.get("/extraction-review/access").json()["scopes"] == []
    assert env.asked == []
    assert all_pieces(client) == []


@pytest.mark.parametrize("raw", ["", "not json", "[1]", '{"ops-internal": {"object": "x"}}',
                                 '{"ops-internal": {"object_type": "t", "object": " ", "relation": "r"}}',
                                 '{"ops-internal": {"object_type": "t", "object": "o"}}',
                                 '{"ops-internal": {"object": "o", "relation": "r"}}',
                                 '{"ops-internal": {"object": "x", "role": "r"}}', '{"ops-internal": "x"}'])
def test_bad_scope_config_is_empty(client, env, monkeypatch, raw):
    monkeypatch.setenv("EXTRACTION_REVIEW_SCOPES", raw)
    assert client.get("/extraction-review/access").json()["scopes"] == []
    assert env.asked == []


def test_one_bad_entry_dropped_others_kept(client, env, monkeypatch):
    monkeypatch.setenv("EXTRACTION_REVIEW_SCOPES", json.dumps({"ops-internal": SCOPES["ops-internal"], "bad": {"object": "o"}}))
    assert client.get("/extraction-review/access").json()["scopes"] == ["ops-internal"]


def test_blank_subject_is_denied(client, env):
    main.app.dependency_overrides[get_current_user] = lambda: User(id="", email="r@example.com")
    assert client.get("/extraction-review/access").json()["scopes"] == []
    assert env.asked == []


def test_decider_down_is_503(client, monkeypatch):
    def down(*a):
        raise security.DeciderUnavailable("down")
    monkeypatch.setattr(security, "_relation_granted", down)
    for r in (client.get("/extraction-review/access"), client.get("/extraction-review/queue"),
              client.get("/extraction-review/piece", params={"doc_id": "a", "piece_id": "a#b"}),
              client.post("/extraction-review/verdicts", json={"doc_id": "a", "piece_id": "a#b", "text_sha256": "a" * 64, "status": "rejected"})):
        assert r.status_code == 503
        assert r.json()["detail"] == "The authorization service is unavailable."


def test_queue_only_granted_scopes_warnings_first(client, env):
    pieces = all_pieces(client)
    assert len(pieces) == 7  # nine model-found, two of them in security-internal
    assert not any(p["scope"] == "security-internal" for p in pieces)
    kinds = [p["kind"] for p in pieces]
    assert kinds == sorted(kinds, key=lambda k: k != "warning")
    assert kinds.count("warning") == 2
    env.granted.add("review:sec")
    pieces = all_pieces(client)
    assert len(pieces) == 9
    assert [p["kind"] for p in pieces[:3]] == ["warning"] * 3


def test_open_vs_decided_after_a_verdict(client):
    p = pid(client, "#purge-term")
    assert verdict(client, p, "approved").status_code == 200
    assert p["piece_id"] not in [x["piece_id"] for x in all_pieces(client)]
    decided = all_pieces(client, "decided")
    assert [x["piece_id"] for x in decided] == [p["piece_id"]]
    assert decided[0]["latest"]["status"] == "approved"
    assert verdict(client, p, "unreviewed").status_code == 200
    assert all_pieces(client, "decided") == []
    assert p["piece_id"] in [x["piece_id"] for x in all_pieces(client)]


def test_verdict_takes_identity_from_token_and_role_from_the_directory_relation(client, env):
    env.granted.add("review:sec")
    a = verdict(client, pid(client, "#purge-term"), "approved").json()
    b = verdict(client, pid(client, "#handover-term"), "rejected").json()
    assert (a["reviewer_id"], a["reviewer_role"]) == ("reviewer-1", "operations_reviewer")
    assert (b["reviewer_id"], b["reviewer_role"]) == ("reviewer-1", "safety_reviewer")
    assert a["reviewed_at"].endswith("Z") and a["seq"] == 1


def test_client_sent_suggested_type_and_identity_ignored(client):
    p = pid(client, "#team-proposed")
    assert p["suggested_type"] == "caution"
    r = verdict(client, p, "approved", chosen_type="note", suggested_type="warning", reviewer_id="mallory", reviewer_role="boss")
    assert r.status_code == 200
    e = r.json()
    assert (e["suggested_type"], e["chosen_type"], e["reviewer_id"], e["reviewer_role"]) == ("caution", "note", "reviewer-1", "operations_reviewer")


def test_proposed_warning_needs_type_on_approve(client):
    p = pid(client, "#team-proposed")
    r = verdict(client, p, "approved")
    assert r.status_code == 422
    assert "team" not in r.json()["detail"]


def test_stale_hash_is_409(client):
    p = pid(client, "#purge-term")
    r = verdict(client, {**p, "text_sha256": "f" * 64}, "approved")
    assert r.status_code == 409
    assert r.json()["detail"] == "This piece changed since you opened it. Reload it."


def test_source_changed_approve_422_reject_200(client):
    p = pid(client, "#rotate-proposed")
    assert p["source_changed"] is True
    r = verdict(client, p, "approved", chosen_type="note")
    assert r.status_code == 422
    assert verdict(client, p, "rejected").status_code == 200


def test_repeat_refused_422_and_seq_conflict_409(client, monkeypatch):
    p = pid(client, "#purge-term")
    assert verdict(client, p, "rejected").status_code == 200
    assert verdict(client, p, "rejected").status_code == 422
    def conflict(**kw):
        raise ledger_mod.LedgerConflict("taken")
    monkeypatch.setattr(ledger_mod.ledger(), "record", conflict)
    r = verdict(client, p, "approved")
    assert (r.status_code, r.json()["detail"]) == (409, "Another verdict was recorded meanwhile. Reload it.")


def test_piece_detail_and_history(client):
    p = pid(client, "#purge-term")
    verdict(client, p, "approved", note="looks right")
    verdict(client, p, "unreviewed")
    r = client.get("/extraction-review/piece", params={"doc_id": p["doc_id"], "piece_id": p["piece_id"]}).json()
    assert [h["seq"] for h in r["history"]] == [1, 2]
    assert r["history"][0]["note"] == "looks right"
    assert r["piece"]["latest"]["status"] == "unreviewed"
    assert any(l["hit"] for l in r["source_lines"])


def test_piece_outside_scope_or_missing_is_the_same_404(client):
    sec = ("example-playbooks/runbooks/hand-over-a-shift.md", "example-playbooks/runbooks/hand-over-a-shift.md#handover-term")
    missing = client.get("/extraction-review/piece", params={"doc_id": sec[0], "piece_id": sec[0] + "#nope"})
    out = client.get("/extraction-review/piece", params={"doc_id": sec[0], "piece_id": sec[1]})
    assert out.status_code == missing.status_code == 404
    assert out.json() == missing.json() == {"detail": "Piece not found"}
    import hashlib
    body = {"doc_id": sec[0], "piece_id": sec[1], "text_sha256": hashlib.sha256(b"x").hexdigest(), "status": "rejected"}
    r = client.post("/extraction-review/verdicts", json=body)
    assert (r.status_code, r.json()["detail"]) == (404, "Piece not found")


def test_review_writes_off_is_403_and_reported(client, env, monkeypatch):
    monkeypatch.delenv("WB_EXTRACTION_REVIEW_WRITES")
    p = pid(client, "#purge-term")
    r = verdict(client, p)
    assert (r.status_code, r.json()["detail"]) == (403, "Recording verdicts is held (WB_EXTRACTION_REVIEW_WRITES is not on).")
    assert client.get("/extraction-review/access").json()["writes_enabled"] is False
    assert client.get("/extraction-review/piece", params={"doc_id": p["doc_id"], "piece_id": p["piece_id"]}).json()["history"] == []


def test_graph_writes_on_does_not_open_verdicts(client, monkeypatch):
    monkeypatch.setenv("WB_STORE_WRITES", "on")
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_WRITES", "off")
    assert verdict(client, pid(client, "#purge-term")).status_code == 403
    assert client.get("/extraction-review/access").json()["writes_enabled"] is False


def test_CONTROL_graph_writes_off_does_not_hold_verdicts(client):
    assert security.store_writes_on() is False
    assert verdict(client, pid(client, "#purge-term")).status_code == 200


def test_the_role_is_the_directory_relation_granted_for_the_scope(client, env):
    p = pid(client, "#purge-term")
    e = verdict(client, p).json()
    assert e["reviewer_role"] == "operations_reviewer"
    assert ("review_scope", "review:ops", "operations_reviewer", "reviewer-1") in env.full


def test_the_caller_cannot_name_the_role(client):
    p = pid(client, "#purge-term")
    body = {"doc_id": p["doc_id"], "piece_id": p["piece_id"], "text_sha256": p["text_sha256"], "status": "rejected",
            "reviewer_role": "safety_reviewer"}
    r = client.post("/extraction-review/verdicts", json=body)
    assert r.status_code == 200 and r.json()["reviewer_role"] == "operations_reviewer"


def test_no_ledger_is_503(client, monkeypatch):
    p = pid(client, "#purge-term")
    monkeypatch.delenv("WB_EXTRACTION_REVIEW_LEDGER")
    r = verdict(client, p)
    assert (r.status_code, r.json()["detail"]) == (503, "No review ledger is configured.")


def test_the_directory_is_asked_for_the_configured_relation_on_the_configured_object(monkeypatch):
    sent = []

    class R:
        status_code = 200

        def json(self):
            return {"check": True}

    monkeypatch.setenv("TOPAZ_DIRECTORY_URL", "http://topaz.test:9393")
    monkeypatch.setenv("EXTRACTION_REVIEW_SCOPES", json.dumps({"ops-internal": SCOPES["ops-internal"]}))
    monkeypatch.setattr(security.requests, "post", lambda url, json, **k: sent.append(json) or R())
    assert security.review_scopes_for("reviewer-1") == [("ops-internal", "operations_reviewer")]
    assert sent == [{"object_type": "review_scope", "object_id": "review:ops", "relation": "operations_reviewer",
                     "subject_type": "user", "subject_id": "reviewer-1"}]


def test_blank_scope_name_is_dropped_like_a_blank_value(monkeypatch, capsys):
    good = SCOPES["ops-internal"]
    monkeypatch.setenv("EXTRACTION_REVIEW_SCOPES", json.dumps({"": good, "  ": good, "ops-internal": good}))
    assert list(security.extraction_review_scopes()) == ["ops-internal"]
    assert capsys.readouterr().out.count("WARN") == 2


@pytest.mark.parametrize("subject", ["   ", "\t\n"])
def test_whitespace_subject_is_denied_without_asking_the_directory(monkeypatch, subject):
    monkeypatch.setenv("TOPAZ_DIRECTORY_URL", "http://topaz.test:9393")
    monkeypatch.setenv("EXTRACTION_REVIEW_SCOPES", json.dumps(SCOPES))
    asked = []
    def no_post(*a, **k):
        asked.append(a)
        raise AssertionError("the directory must not be asked")
    monkeypatch.setattr(security.requests, "post", no_post)
    assert security.review_scopes_for(subject) == []
    assert asked == []


def test_access_with_ui_and_writes_off_reports_writes_disabled(client, env, monkeypatch):
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_UI", "off")
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_WRITES", "off")
    r = client.get("/extraction-review/access").json()
    assert r["enabled"] is False and r["writes_enabled"] is False
    monkeypatch.delenv("WB_EXTRACTION_REVIEW_WRITES")
    assert client.get("/extraction-review/access").json()["writes_enabled"] is False


def test_history_holds_only_entries_for_the_current_text(client, monkeypatch, tmp_path):
    import shutil
    from src.extraction_review import pieces as pieces_mod
    cases = tmp_path / "cases"
    shutil.copytree(pieces_mod.FIXTURE_CASES, cases)
    monkeypatch.setattr(pieces_mod, "FIXTURE_CASES", cases)
    p = pid(client, "#purge-term")
    assert verdict(client, p, "approved").status_code == 200
    case_json = next(f for f in cases.glob("*/case.json") if "purge-term" in f.read_text())
    data = json.loads(case_json.read_text())
    piece = next(x for x in data["pieces"] if x["id"] == "purge-term")
    piece["text"] += " (reworded)"
    case_json.write_text(json.dumps(data))
    q = {"doc_id": p["doc_id"], "piece_id": p["piece_id"]}
    r = client.get("/extraction-review/piece", params=q).json()
    assert r["piece"]["text_sha256"] != p["text_sha256"]
    assert r["history"] == [] and r["piece"]["latest"] is None


# ---- rev-a's L6, L17, L18 on #50: the ledger's conflict and the API's view of an entry ----

def test_the_real_ledgers_taken_seq_wording_is_a_409_that_names_no_key(client, monkeypatch):
    """doc-tools' put_new raises LedgerError(f"entry already exists: {key}"); record_verdict maps it to 409 by that wording."""
    p = pid(client, "#purge-term")
    key = f"{p['doc_id']}/{p['piece_id']}/{p['text_sha256']}/000001.json"

    def taken(**kw):
        raise ledger_mod.LedgerError(f"entry already exists: {key}")
    monkeypatch.setattr(ledger_mod.ledger(), "record", taken)
    r = verdict(client, p, "rejected")
    assert (r.status_code, r.json()["detail"]) == (409, "Another verdict was recorded meanwhile. Reload it.")
    assert key not in r.text and p["piece_id"] not in r.text and p["doc_id"] not in r.text


def test_a_ledger_refusal_the_screen_does_not_know_is_fixed_text_that_names_no_key(client, monkeypatch):
    """doc-tools reads a stored entry and raises LedgerError(f"{key}: not JSON"); that wording never reaches the reviewer."""
    p = pid(client, "#purge-term")
    key = f"{p['doc_id']}/{p['piece_id']}/{p['text_sha256']}/000001.json"

    def broken(**kw):
        raise ledger_mod.LedgerError(f"{key}: not JSON")
    monkeypatch.setattr(ledger_mod.ledger(), "record", broken)
    r = verdict(client, p, "rejected")
    assert (r.status_code, r.json()["detail"]) == (500, "The review ledger refused this verdict. Nothing was recorded.")
    assert key not in r.text and p["piece_id"] not in r.text and p["doc_id"] not in r.text and "JSON" not in r.text


def _no_schema_and_null_types(entry, chosen=None):
    assert "schema" not in entry
    assert entry["suggested_type"] is None
    assert entry["chosen_type"] == chosen


def test_every_route_shows_the_entry_view_not_the_stored_entry(client):
    p = pid(client, "#purge-term")
    r = verdict(client, p, "rejected")
    assert r.status_code == 200
    _no_schema_and_null_types(r.json())
    detail = client.get("/extraction-review/piece", params={"doc_id": p["doc_id"], "piece_id": p["piece_id"]}).json()
    _no_schema_and_null_types(detail["piece"]["latest"])
    _no_schema_and_null_types(detail["history"][0])
    _no_schema_and_null_types(pid(client, "#purge-term")["latest"])  # the queue


def test_an_untyped_proposal_shows_suggested_type_null(client, monkeypatch):
    import dataclasses
    from src.extraction_review import pieces as pieces_mod
    source = pieces_mod.piece_source()
    untyped = [dataclasses.replace(x, suggested_type=None) if x.piece_id.endswith("#team-proposed") else x for x in source.pieces()]
    monkeypatch.setattr(pieces_mod, "piece_source", lambda: type("S", (), {"pieces": lambda self: untyped,
                                                                           "source_lines": source.source_lines})())
    p = pid(client, "#team-proposed")
    assert p["suggested_type"] is None
    r = verdict(client, p, "approved", chosen_type="note")
    assert r.status_code == 200
    _no_schema_and_null_types(r.json(), chosen="note")
    detail = client.get("/extraction-review/piece", params={"doc_id": p["doc_id"], "piece_id": p["piece_id"]}).json()
    _no_schema_and_null_types(detail["piece"]["latest"], chosen="note")
    assert ledger_mod.ledger().latest(p["doc_id"], p["piece_id"], p["text_sha256"]).suggested_type == "untyped"
