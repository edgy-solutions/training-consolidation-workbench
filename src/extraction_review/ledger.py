"""The fake review ledger. `record()` is where every reviewer rule is enforced (ruling 5); the route only
authenticates, authorizes the scope and passes facts. Mirrors doc-tools' LedgerWriter.record, plus the
reviewer id, the suggested type and the chosen type. Append-only: there is no method that changes or removes."""
from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

STATUSES = ("unreviewed", "approved", "rejected")
WARNING_TYPES = ("warning", "caution", "note")
MAX_NOTE = 500
MAX_REVIEWER_ID = 200
_SHA = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class Entry:
    doc_id: str
    piece_id: str
    text_sha256: str
    status: str
    reviewer_id: str
    reviewer_role: str
    reviewed_at: str
    seq: int
    suggested_type: str | None
    chosen_type: str | None
    note: str = ""


@dataclass(frozen=True)
class PieceFacts:
    kind: str
    type: str | None
    suggested_type: str | None
    source_changed: bool


class LedgerRuleError(Exception):
    """A reviewer rule refused the verdict (422). The message never names a document or piece."""


class LedgerConflict(Exception):
    """The seq was taken meanwhile (409)."""


class FakeLedger:
    def __init__(self, clock=None):
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self._entries: dict[tuple[str, str, str, int], Entry] = {}

    def _history(self, doc_id, piece_id, text_sha256) -> list[Entry]:
        found = [e for k, e in self._entries.items() if k[:3] == (doc_id, piece_id, text_sha256)]
        return sorted(found, key=lambda e: e.seq)

    def history(self, doc_id, piece_id, text_sha256) -> list[Entry]:
        with self._lock:
            return self._history(doc_id, piece_id, text_sha256)

    def latest(self, doc_id, piece_id, text_sha256) -> Entry | None:
        h = self.history(doc_id, piece_id, text_sha256)
        return h[-1] if h else None

    def record(self, *, doc_id, piece_id, text_sha256, status, reviewer_id, reviewer_role,
               facts: PieceFacts, chosen_type=None, note="") -> Entry:
        # 1. shape
        if status not in STATUSES:
            raise LedgerRuleError(f"status must be one of {', '.join(STATUSES)}")
        if (not isinstance(reviewer_id, str) or not reviewer_id.strip() or len(reviewer_id) > MAX_REVIEWER_ID
                or "\n" in reviewer_id or "\r" in reviewer_id or reviewer_id != reviewer_id.strip()):
            raise LedgerRuleError(f"a reviewer id is required: one line of at most {MAX_REVIEWER_ID} characters, no padding")
        if not isinstance(reviewer_role, str) or not reviewer_role.strip():
            raise LedgerRuleError("a reviewer role is required")
        if not isinstance(text_sha256, str) or not _SHA.fullmatch(text_sha256):
            raise LedgerRuleError("text_sha256 must be 64 lowercase hex characters")
        if not isinstance(doc_id, str) or not isinstance(piece_id, str) or not piece_id.startswith(doc_id):
            raise LedgerRuleError("the piece id must start with the document id")
        if not isinstance(note, str) or len(note) > MAX_NOTE or "\n" in note or "\r" in note:
            raise LedgerRuleError(f"the reason must be one line of at most {MAX_NOTE} characters")
        # 2. type (ruling 1)
        if facts.kind == "warning" and facts.type == "proposed":
            if status == "approved":
                if chosen_type not in WARNING_TYPES:
                    raise LedgerRuleError(f"approving a proposed warning needs a type: {', '.join(WARNING_TYPES)}")
            elif chosen_type is not None:
                raise LedgerRuleError("only an approval carries a chosen type")
        elif chosen_type is not None:
            raise LedgerRuleError("only a proposed warning has a type to choose")
        # 3. source changed
        if facts.source_changed and status == "approved":
            raise LedgerRuleError("the source changed since this piece was found; it can be rejected, not approved")
        with self._lock:
            hist = self._history(doc_id, piece_id, text_sha256)
            last = hist[-1] if hist else None
            # 4. withdraw / repeat
            if last is None and status == "unreviewed":
                raise LedgerRuleError("nothing to withdraw: no verdict for this piece")
            if last is not None and last.status == status and last.chosen_type == chosen_type:
                raise LedgerRuleError(f"already {status}")
            # 5. create-only seq
            seq = (last.seq if last else 0) + 1
            key = (doc_id, piece_id, text_sha256, seq)
            if key in self._entries:
                raise LedgerConflict("that sequence number was taken")
            when = self._clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            entry = Entry(doc_id, piece_id, text_sha256, status, reviewer_id, reviewer_role.strip(), when,
                          seq, facts.suggested_type, chosen_type, note)
            self._entries[key] = entry
            return entry


_LEDGER: FakeLedger | None = None


def ledger() -> FakeLedger | None:
    global _LEDGER
    if os.getenv("WB_EXTRACTION_REVIEW_LEDGER", "").strip().lower() == "fake":
        if _LEDGER is None:
            _LEDGER = FakeLedger()
        return _LEDGER
    return None
