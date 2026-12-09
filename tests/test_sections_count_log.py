"""Every sections request logs how many sections it returned, so a 200 with nothing in it is
visible in the api log."""
from fastapi.testclient import TestClient

from src.workbench import main


def _client(monkeypatch):
    monkeypatch.setenv("SOURCE_READER", "fixture")
    monkeypatch.setitem(main.app.dependency_overrides, main.require_platform_reader, lambda: None)
    return TestClient(main.app)


def test_each_sections_request_logs_its_count(monkeypatch, capsys):
    client = _client(monkeypatch)
    course_id = client.get("/source/tree").json()[0]["children"][0]["id"]

    full = client.get(f"/source/course/{course_id}/sections")
    empty = client.get("/source/course/no-such-deck/sections")

    assert full.status_code == empty.status_code == 200
    assert full.json() and empty.json() == []
    out = capsys.readouterr().out
    assert f"[sections] {course_id}: {len(full.json())} section(s)\n" in out
    assert "[sections] no-such-deck: 0 section(s) (EMPTY)\n" in out
