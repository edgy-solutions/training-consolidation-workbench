"""A failed synthesis keeps its reason on the section, the preview returns it, and the next run clears it.

The page waits on the section's status; when that turns to 'error' it shows this reason instead of
spinning on.
"""
import pytest
from fastapi.testclient import TestClient

from src.services.synthesis_service import SYNTHESIS_ERROR_CHARS, SynthesisService

OWNERSHIP_MARK = "-[:HAS_CHILD*0..]->(n)"


class Recorder:
    """Stands in for the Neo4j client: records each query and answers from a script."""

    def __init__(self, answer=lambda query, params: []):
        self.calls = []
        self.answer = answer

    def execute_query(self, query, params=None):
        self.calls.append((query, params))
        return self.answer(query, params)


def service_with(client):
    service = SynthesisService.__new__(SynthesisService)  # no real database or model clients
    service.neo4j_client = client
    return service


def status_writes(client):
    return [params for query, params in client.calls if "SET n.status = $status" in query]


def test_a_section_with_no_slides_fails_and_keeps_the_reason():
    db = Recorder()
    service_with(db).synthesize_node("n1", "plain")
    assert status_writes(db) == [{"id": "n1", "status": "error", "error": "No source slides found"}]


def test_an_unexpected_failure_keeps_its_message():
    def answer(query, params):
        raise RuntimeError("the model call timed out")
    db = Recorder(answer)
    db_ok = Recorder()
    service = service_with(db)
    # the first query raises; the status write goes through a client that works
    service._update_status = service_with(db_ok)._update_status
    service.synthesize_node("n1", "plain")
    assert status_writes(db_ok) == [{"id": "n1", "status": "error", "error": "the model call timed out"}]


def test_a_long_reason_is_cut_to_the_limit():
    db = Recorder()
    service_with(db)._update_status("n1", "error", "x" * (SYNTHESIS_ERROR_CHARS + 50))
    assert len(status_writes(db)[0]["error"]) == SYNTHESIS_ERROR_CHARS


def test_a_status_that_is_not_an_error_clears_the_reason():
    db = Recorder()
    service_with(db)._update_status("n1", "drafting", "ignored")
    assert status_writes(db)[0]["error"] is None


def test_a_finished_synthesis_clears_the_reason():
    db = Recorder()
    service_with(db)._update_result("n1", "new text", 3, 0)
    query, _ = db.calls[0]
    assert "n.status = 'complete'" in query and "n.synthesis_error = null" in query


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setenv("SOURCE_READER", "fixture")
    monkeypatch.setenv("WB_STORE_WRITES", "on")
    from src.auth.security import User, get_current_user
    from src.workbench import main

    preview = {"content": "old text", "status": "error", "error": "the model call timed out"}

    def answer(query, params):
        if OWNERSHIP_MARK in query:
            return [{"n.id": "n1"}]
        if "n.synthesis_error as error" in query:
            return [preview]
        if "RETURN t.id" in query:
            return [{"t.id": "n1"}]
        return []

    db = Recorder(answer)
    monkeypatch.setattr(main.neo4j_client, "execute_query", db.execute_query, raising=False)

    class NoSynthesis:
        def synthesize_node(self, *args):
            pass

    monkeypatch.setattr(main, "SynthesisService", NoSynthesis)
    main.app.dependency_overrides[get_current_user] = lambda: User(id="u1", email="u1@example.com")
    yield TestClient(main.app), db
    main.app.dependency_overrides.pop(get_current_user, None)


def test_the_preview_returns_the_reason(api):
    client, _ = api
    r = client.get("/synthesis/preview/n1")
    assert r.status_code == 200
    assert r.json() == {"content": "old text", "status": "error", "error": "the model call timed out"}


def test_starting_a_synthesis_clears_the_last_reason(api):
    client, db = api
    r = client.post("/synthesis/trigger", json={"target_node_id": "n1", "tone_instruction": "plain"})
    assert r.status_code == 200
    drafting = [q for q, _ in db.calls if "n.status = 'drafting'" in q]
    assert len(drafting) == 1 and "n.synthesis_error = null" in drafting[0]
