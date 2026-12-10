"""_persist_project saves each section's also_relevant slide ids, in order, on the TargetNode."""
from src.services.generator_service import GeneratorService


class Graph:
    def __init__(self):
        self.calls = []

    def execute_query(self, query, params=None):
        self.calls.append((query, params or {}))
        return []


def test_also_relevant_ids_persisted_in_order():
    svc = GeneratorService.__new__(GeneratorService)
    svc.neo4j_client = Graph()
    sections = [
        {"title": "A", "also_relevant": [
            {"slide_id": "s9", "evidence": 3, "primary_section": "B"},
            {"slide_id": "s2", "evidence": 2, "primary_section": "B"}]},
        {"title": "B"},
    ]
    svc._persist_project(sections, title="T")
    creates = [p for q, p in svc.neo4j_client.calls if "CREATE (t:TargetNode" in q]
    assert "also_relevant_ids: $also_relevant_ids" in next(q for q, _ in svc.neo4j_client.calls if "CREATE (t:TargetNode" in q)
    assert [p["also_relevant_ids"] for p in creates] == [["s9", "s2"], []]
