"""The fake review ledger, and the workbench's own reviewer rules.

`FakeLedger` mirrors doc-tools' review ledger (`doctools_review_ledger`, pinned at d59645c: `validate`, `LedgerWriter.record`, `ReviewLedger.for_document`,
schema `review-ledger-entry/2`) in memory: it enforces the ledger's rules and nothing else. The screen's own rules live in ONE place,
`record_verdict` (ruling 5). Append-only: there is no method that changes or removes an entry."""
from __future__ import annotations

import os
import re
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone

SCHEMA = "review-ledger-entry/2"
UNREVIEWED, APPROVED, REJECTED = "unreviewed", "approved", "rejected"
STATUSES = (UNREVIEWED, APPROVED, REJECTED)
CHOSEN_TYPES = ("warning", "caution", "note")
WARNING_TYPES = CHOSEN_TYPES
SUGGESTED_TYPES = CHOSEN_TYPES + ("untyped",)
MAX_NOTE = 500
MAX_REVIEWER_ID = 200
_SHA = re.compile(r"^[0-9a-f]{64}$")
_WHEN = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class LedgerError(Exception):
    """A ledger problem: a rule refusal or a taken seq. Messages name a field, never a document, piece or note."""


@dataclass(frozen=True)
class Entry:
    doc_id: str
    piece_id: str
    text_sha256: str
    status: str
    reviewer_role: str
    reviewed_at: str
    seq: int
    note: str = ""
    reviewer_id: str = ""
    suggested_type: str = ""
    chosen_type: str = ""
    schema: str = SCHEMA


@dataclass(frozen=True)
class Status:
    status: str
    reviewer_role: str = ""
    reviewed_at: str = ""
    chosen_type: str = ""


def validate(entry: Entry) -> None:
    """The real `validate` for schema /2. Says which rule, never the value."""
    def bad(why):
        raise LedgerError(f"new entry: {why}")

    if not isinstance(entry.doc_id, str) or not entry.doc_id.strip():
        bad("doc_id is empty")
    if not isinstance(entry.piece_id, str) or not entry.piece_id.strip():
        bad("piece_id is empty")
    if not entry.piece_id.startswith(entry.doc_id):
        bad("piece_id does not belong to doc_id")
    if not isinstance(entry.text_sha256, str) or not _SHA.match(entry.text_sha256):
        bad("text_sha256 is not 64 lowercase hex")
    if entry.status not in STATUSES:
        bad("status is not one of the three")
    if not isinstance(entry.reviewer_role, str) or not entry.reviewer_role.strip():
        bad("reviewer_role is blank")
    if not isinstance(entry.reviewed_at, str) or not _WHEN.match(entry.reviewed_at):
        bad("reviewed_at is not a UTC time")
    if isinstance(entry.seq, bool) or not isinstance(entry.seq, int) or entry.seq < 1:
        bad("seq is not an integer of 1 or more")
    if not isinstance(entry.note, str) or len(entry.note) > MAX_NOTE or "\n" in entry.note or "\r" in entry.note:
        bad(f"note is longer than {MAX_NOTE} or has a newline")
    if entry.schema != SCHEMA:
        bad("schema differs")
    for name in ("reviewer_id", "suggested_type", "chosen_type"):
        if not isinstance(getattr(entry, name), str):
            bad(f"field {name} has the wrong type")
    rid = entry.reviewer_id
    if not rid.strip() or rid != rid.strip() or len(rid) > MAX_REVIEWER_ID or "\n" in rid or "\r" in rid:
        bad("reviewer_id is blank, padded, too long or has a newline")
    if entry.suggested_type and entry.suggested_type not in SUGGESTED_TYPES:
        bad("suggested_type is not a known type")
    if entry.chosen_type and entry.chosen_type not in CHOSEN_TYPES:
        bad("chosen_type is not warning, caution or note")
    if entry.chosen_type and not entry.suggested_type:
        bad("chosen_type given for a piece with no suggested_type")
    if entry.chosen_type and entry.status != APPROVED:
        bad("chosen_type given with a status that is not approved")
    if entry.suggested_type and entry.status == APPROVED and not entry.chosen_type:
        bad("approving a proposed warning needs a chosen_type")


class DocumentReview:
    """One document's entries, as `ReviewLedger.for_document` returns them."""

    def __init__(self, entries):
        self._entries = tuple(entries)
        latest: dict = {}
        for e in self._entries:
            k = (e.piece_id, e.text_sha256)
            if k not in latest or e.seq > latest[k].seq:
                latest[k] = e
        self._latest = latest

    @property
    def entries(self) -> tuple:
        return self._entries

    def __len__(self) -> int:
        return len(self._entries)

    def latest(self) -> dict:
        """(piece_id, text_sha256) -> the entry with the highest seq."""
        return dict(self._latest)

    def status(self, piece_id: str, text_sha256: str) -> Status:
        e = self._latest.get((piece_id, text_sha256))
        if e is None:
            return Status(UNREVIEWED)
        return Status(e.status, e.reviewer_role, e.reviewed_at, e.chosen_type)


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

    def for_document(self, doc_id: str) -> DocumentReview:
        """Every entry for one document. Raises on an entry not at the key its content names (e.g. another document's) and on a gap in a piece's sequence."""
        with self._lock:
            keyed = [(k, e) for k, e in self._entries.items() if k[0] == doc_id]
        entries = [e for _, e in keyed]
        seqs: dict = {}
        for k, e in keyed:
            if k != (e.doc_id, e.piece_id, e.text_sha256, e.seq):    # the real reader's key check (its "another document" backstop is dead code)
                raise LedgerError("entry is not at the key its content names")
            seqs.setdefault((e.piece_id, e.text_sha256), []).append(e.seq)
        for s in seqs.values():
            if sorted(s) != list(range(1, len(s) + 1)):
                raise LedgerError("sequence has a gap or a repeat")
        return DocumentReview(entries)

    def record(self, *, doc_id, piece_id, text_sha256, status, reviewer_role, reviewer_id,
               suggested_type="", chosen_type="", note="") -> Entry:
        """Append one decision, as doc-tools' `LedgerWriter.record` does: validate, then refuse withdrawing with no entry and repeating
        the latest status and chosen type, then create seq = latest + 1 (create-only)."""
        when = self._clock().astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        def entry(seq):
            return Entry(doc_id=doc_id, piece_id=piece_id, text_sha256=text_sha256, status=status,
                         reviewer_role=reviewer_role, reviewed_at=when, seq=seq, note=note, reviewer_id=reviewer_id,
                         suggested_type=suggested_type, chosen_type=chosen_type)

        validate(entry(1))
        with self._lock:
            existing = self._history(doc_id, piece_id, text_sha256)
            last = existing[-1] if existing else None
            if last is None and status == UNREVIEWED:
                raise LedgerError("nothing to withdraw: no entry for this piece")
            if last is not None and last.status == status and last.chosen_type == chosen_type:
                raise LedgerError(f"already {status}")
            new = entry((last.seq if last else 0) + 1)
            key = (doc_id, piece_id, text_sha256, new.seq)
            if key in self._entries:
                raise LedgerError("entry already exists: that sequence number was taken")
            self._entries[key] = new
            return new


# ---- the screen's own rules: ONE place (ruling 5) --------------------------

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


class LedgerFault(Exception):
    """The ledger refused for a reason the screen does not know (500). Its wording is never shown: it can name a key."""


_FRIENDLY = (
    ("status is not", f"status must be one of {', '.join(STATUSES)}"),
    ("reviewer_id", f"a reviewer id is required: one line of at most {MAX_REVIEWER_ID} characters, no padding"),
    ("reviewer_role", "a reviewer role is required"),
    ("text_sha256", "text_sha256 must be 64 lowercase hex characters"),
    ("doc_id", "the piece id must start with the document id"),
    ("piece_id", "the piece id must start with the document id"),
    ("note", f"the reason must be one line of at most {MAX_NOTE} characters"),
    ("nothing to withdraw", "nothing to withdraw: no verdict for this piece"),
)


def _rule_message(err: LedgerError, proposed: bool) -> str | None:
    """The reviewer's words for a refusal the screen knows; None for any other, whose wording is not shown."""
    why = str(err).removeprefix("new entry: ").removeprefix("field ")
    if why.startswith("already "):
        return why
    if why.startswith("chosen_type given with a status"):
        return "only an approval carries a chosen type"
    if why.startswith("chosen_type") or why.startswith("approving a proposed warning"):
        return (f"approving a proposed warning needs a type: {', '.join(WARNING_TYPES)}" if proposed
                else "only a proposed warning has a type to choose")
    for needle, msg in _FRIENDLY:
        if why.startswith(needle):
            return msg
    return None


def record_verdict(ledger: FakeLedger, *, doc_id, piece_id, text_sha256, status, reviewer_id, reviewer_role,
                   facts: PieceFacts, chosen_type=None, note="") -> Entry:
    """The one place the screen's rules live. Refuses approving a changed source (the ledger does not know it), derives
    suggested_type from the piece (never the caller), and turns the ledger's refusals into 422 / 409. `None` in, `""` to the ledger."""
    if facts.source_changed and status == APPROVED:
        raise LedgerRuleError("the source changed since this piece was found; it can be rejected, not approved")
    proposed = facts.kind == "warning" and facts.type == "proposed"
    suggested = ""
    if proposed:
        suggested = facts.suggested_type if facts.suggested_type in CHOSEN_TYPES else "untyped"
    try:
        return ledger.record(doc_id=doc_id, piece_id=piece_id, text_sha256=text_sha256, status=status,
                             reviewer_role=reviewer_role, reviewer_id=reviewer_id, suggested_type=suggested,
                             chosen_type=chosen_type or "", note=note)
    except LedgerError as e:
        if "entry already exists" in str(e):
            raise LedgerConflict("that sequence number was taken") from None
        msg = _rule_message(e, proposed)
        if msg is None:
            raise LedgerFault() from None
        raise LedgerRuleError(msg) from None


def entry_view(entry: Entry | None) -> dict | None:
    """An entry as the HTTP API has always shown it: no `schema`, `None` for an empty type (and for `untyped`, which the
    API never showed)."""
    if entry is None:
        return None
    d = asdict(entry)
    d.pop("schema")
    d["suggested_type"] = d["suggested_type"] if d["suggested_type"] in CHOSEN_TYPES else None
    d["chosen_type"] = d["chosen_type"] or None
    return d


_LEDGER: FakeLedger | None = None


def ledger() -> FakeLedger | None:
    global _LEDGER
    if os.getenv("WB_EXTRACTION_REVIEW_LEDGER", "").strip().lower() == "fake":
        if _LEDGER is None:
            _LEDGER = FakeLedger()
        return _LEDGER
    return None
