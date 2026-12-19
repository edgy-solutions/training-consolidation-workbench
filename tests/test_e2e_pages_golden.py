"""frontend/e2e/pages-golden.json is what the api's pagination answers now for the end-to-end plan lists."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _script():
    spec = importlib.util.spec_from_file_location("e2e_pages_golden", ROOT / "scripts" / "e2e_pages_golden.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_checked_in_golden_file_is_current():
    mod = _script()
    assert mod.GOLDEN.read_text(encoding="utf-8") == mod.text(mod.build()), \
        "run: uv run --frozen python scripts/e2e_pages_golden.py"


def test_the_long_wheel_case_makes_two_pages():
    mod = _script()
    cases = json.loads(mod.GOLDEN.read_text(encoding="utf-8"))["cases"]
    pages = next(c["pages"] for c in cases.values() if c["name"] == "long-wheel")
    assert len(pages) == 2 and all(p["plan_id"] == "sec-wheels/1" for p in pages)
