"""Reading model-found pieces of playbooks (doc-tools playbook-structure contract).

Only fixtures exist today. Nothing here reads or writes Neo4j, the vector store or a model."""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURE_CASES = REPO_ROOT / "tests" / "fixtures" / "extraction_review" / "cases"


@dataclass(frozen=True)
class Piece:
    doc_id: str
    piece_id: str
    text_sha256: str
    kind: str
    type: str | None
    suggested_type: str | None
    text: str
    repo: str
    path: str
    commit: str
    scope: str
    lines: tuple[int, int]
    source_changed: bool
    contained: bool
    model: str | None
    prompt_version: str | None


def _collapse(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


class FixturePieceSource:
    def __init__(self, root):
        self.root = Path(root)
        self._lines: dict[tuple[str, str], list[str]] = {}

    def _cases(self):
        for case_json in sorted(self.root.glob("*/case.json")):
            yield case_json.parent, json.loads(case_json.read_text(encoding="utf-8"))

    def pieces(self) -> list[Piece]:
        out: list[Piece] = []
        self._lines = {}
        for folder, case in self._cases():
            sources = {s["id"]: s for s in case["sources"]}
            for p in case["pieces"]:
                if p.get("found_by") != "model":
                    continue
                src = sources[p["source"]]
                data = (folder / src["file"]).read_bytes()
                text_lines = data.decode("utf-8").splitlines()
                doc_id = f"{src['repo']}/{src['path']}"
                first, last = p["lines"]
                span = text_lines[first - 1:last]
                text = p["text"]
                piece = Piece(
                    doc_id=doc_id,
                    piece_id=f"{doc_id}#{p['id']}",
                    text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    kind=p["kind"],
                    type=p.get("type"),
                    suggested_type=p.get("suggested_type"),
                    text=text,
                    repo=src["repo"],
                    path=src["path"],
                    commit=src["commit"],
                    scope=src["scope"],
                    lines=(first, last),
                    source_changed=hashlib.sha256(data).hexdigest() != src["md_sha256"],
                    contained=_collapse(text) in _collapse(" ".join(span)),
                    model=p.get("model"),
                    prompt_version=p.get("prompt_version"),
                )
                self._lines[(doc_id, piece.piece_id)] = text_lines
                out.append(piece)
        return out

    def source_lines(self, piece: Piece, context: int = 3) -> list[dict]:
        lines = self._lines.get((piece.doc_id, piece.piece_id))
        if lines is None:
            self.pieces()
            lines = self._lines[(piece.doc_id, piece.piece_id)]
        first, last = piece.lines
        lo, hi = max(1, first - context), min(len(lines), last + context)
        return [{"n": n, "text": lines[n - 1], "hit": first <= n <= last} for n in range(lo, hi + 1)]


def piece_source() -> FixturePieceSource | None:
    if os.getenv("WB_EXTRACTION_REVIEW_SOURCE", "").strip().lower() == "fixture":
        return FixturePieceSource(FIXTURE_CASES)
    return None
