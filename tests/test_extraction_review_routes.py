"""Extraction review routes: access by scope, queue, piece, verdicts. No graph, no model, no network."""
import json

import pytest
import requests
from fastapi.testclient import TestClient

from src.auth import security
from src.auth.security import User, get_current_user
from src.extraction_review import ledger as ledger_mod
from src.workbench import main

SCOPES = {"ops-internal": {"object": "review:ops", "role": "operations reviewer"},
          "security-internal": {"object": "review:sec", "role": "security reviewer"}}


class Decider:
    def __init__(self, granted):
        self.granted, self.asked = set(granted), []

    def __call__(self, object_id, subject_id):
        self.asked.append((object_id, subject_id))
        return object_id in self.granted


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("TOPAZ_DIRECTORY_URL", "http://topaz.test:9393")
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_UI", "on")
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_SOURCE", "fixture")
    monkeypatch.setenv("WB_EXTRACTION_REVIEW_LEDGER", "fake")
    monkeypatch.setenv("WB_STORE_WRITES", "on")
    monkeypatch.setenv("EXTRACTION_REVIEW_SCOPES", json.dumps(SCOPES))
    monkeypatch.setattr(ledger_mod, "_LEDGER", ledger_mod.FakeLedger())
    def boom(*a, **k):
        raise AssertionError("neo4j must not be touched")
    monkeypatch.setattr(main.neo4j_client, "execute_query", boom)
    monkeypatch.setitem(main.app.dependency_overrides, get_current_user, lambda: User(id="reviewer-1", email="r@example.com"))
    d = Decider({"review:ops"})
    monkeypatch.setattr(security, "_capability_granted", d)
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
                                 '{"ops-internal": {"object": " ", "role": "r"}}', '{"ops-internal": "x"}'])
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
    monkeypatch.setattr(security, "_capability_granted", down)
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


def test_verdict_takes_identity_from_token_and_role_from_scope_config(client, env):
    env.granted.add("review:sec")
    a = verdict(client, pid(client, "#purge-term"), "approved").json()
    b = verdict(client, pid(client, "#handover-term"), "rejected").json()
    assert (a["reviewer_id"], a["reviewer_role"]) == ("reviewer-1", "operations reviewer")
    assert (b["reviewer_id"], b["reviewer_role"]) == ("reviewer-1", "security reviewer")
    assert a["reviewed_at"].endswith("Z") and a["seq"] == 1


def test_client_sent_suggested_type_and_identity_ignored(client):
    p = pid(client, "#team-proposed")
    assert p["suggested_type"] == "caution"
    r = verdict(client, p, "approved", chosen_type="note", suggested_type="warning", reviewer_id="mallory", reviewer_role="boss")
    assert r.status_code == 200
    e = r.json()
    assert (e["suggested_type"], e["chosen_type"], e["reviewer_id"], e["reviewer_role"]) == ("caution", "note", "reviewer-1", "operations reviewer")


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


def test_store_writes_off_is_403(client, monkeypatch):
    monkeypatch.setenv("WB_STORE_WRITES", "off")
    p = pid(client, "#purge-term")
    assert verdict(client, p).status_code == 403
    assert client.get("/extraction-review/access").json()["writes_enabled"] is False


def test_no_ledger_is_503(client, monkeypatch):
    p = pid(client, "#purge-term")
    monkeypatch.delenv("WB_EXTRACTION_REVIEW_LEDGER")
    r = verdict(client, p)
    assert (r.status_code, r.json()["detail"]) == (503, "No review ledger is configured.")
