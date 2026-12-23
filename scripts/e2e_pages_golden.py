"""Writes frontend/e2e/pages-golden.json: the pages and capacities the api's real pagination answers for the plan
lists in frontend/e2e/pages-cases.json. The end-to-end fake api (e2e/fake-api.ts) answers POST /draft/paginate from
it, so a test sees the page do what it does with a real answer. tests/test_e2e_pages_golden.py checks it is current.

    uv run --frozen python scripts/e2e_pages_golden.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.publishing import pagination  # noqa: E402

E2E = Path(__file__).resolve().parent.parent / "frontend" / "e2e"
CASES = E2E / "pages-cases.json"
GOLDEN = E2E / "pages-golden.json"


def canonical(plans) -> str:
    """The key of a plan list: JSON with sorted keys and no spaces (the fake builds the same string)."""
    return json.dumps(plans, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def build() -> dict:
    caps = pagination.capacities(None)  # the defaults: no template mapping
    cases = {}
    for name, case in json.loads(CASES.read_text(encoding="utf-8")).items():
        plans = case["plans"]
        pages = pagination.plan_pages([dict(p) for p in plans], caps)
        cases[canonical(plans)] = {"name": name, "pages": [pagination.page_json(p) for p in pages]}
    return {"capacities": pagination.capacities_json(caps), "cases": cases}


def text(data: dict) -> str:
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    GOLDEN.write_text(text(build()), encoding="utf-8")
    print(f"wrote {GOLDEN}")
