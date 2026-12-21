# Extraction review

A reviewer screen for model-found pieces of playbooks (doc-tools `docs/contracts/playbook-structure.md`, review ledger section 13). A piece
needs review when it has `found_by: "model"`; a structural piece is never reviewed. No model extraction exists yet, so the pieces come from
fixtures and the verdicts go to an in-memory fake ledger. Nothing here reads or writes Neo4j, the vector store or a model.

## What it reads and writes

- Reads pieces from a piece source (today: fixtures in `tests/fixtures/extraction_review/cases/`, see the README there).
- Reads and appends verdicts in a review ledger (today: a process-wide in-memory fake; lost on restart).
- Routes, all under `/extraction-review/`: `GET access`, `GET queue?state=open|decided`, `GET piece`, `POST verdicts`. With the UI flag off every
  route except `access` answers 404, and `access` answers without asking the decider.
- The POST is guarded by its own switch, `WB_EXTRACTION_REVIEW_WRITES` (`require_extraction_review_writes`), off by default and independent of
  `WB_STORE_WRITES` (architect, 2026-12-19). `access.writes_enabled` reports that switch. The route is declared in `OWN_SWITCH_POSTS`, which
  `tests/test_gap_wb_store_writes.py` checks.

## Flags and settings

| name | meaning |
|---|---|
| `WB_EXTRACTION_REVIEW_UI=on` | the screen and its routes exist |
| `WB_EXTRACTION_REVIEW_SOURCE=fixture` | pieces come from the fixtures; unset means an empty queue |
| `WB_EXTRACTION_REVIEW_LEDGER=fake` | verdicts go to the in-memory fake; unset means no ledger (verdicts answer 503) |
| `WB_EXTRACTION_REVIEW_WRITES=on` | verdicts may be recorded; unset or anything else answers 403 |
| `EXTRACTION_REVIEW_SCOPES` | JSON object `{"<scope>": {"object_type": "<type>", "object": "<directory object id>", "relation": "<relation>"}}` |
| `TOPAZ_DIRECTORY_URL` | the decider; unset denies every scope |

A user reviews a scope when the directory grants them the scope's relation on its object (one relation per scope). The relation's name is the
role the ledger records. A malformed value drops every scope; an entry without a non-blank `object_type`, `object` and `relation` is dropped alone.

## The rulings (architect, 2026-12-19) and where each is enforced

1. A reviewer may change a proposed warning's type; the model's suggestion is preselected, and the ledger records both. Enforced in
   `FakeLedger.record` (type rules); preselection in the screen.
2. The ledger records the reviewer's user id and role. The id is the token's; the role is the signed-in user's directory relation for the
   piece's scope, read on the server (architect, 2026-12-19), never from the request. The route passes both; `record` refuses blanks.
3. Append-only, latest verdict wins, history kept and shown. `record` creates entries with seq = latest + 1 under a lock; a taken seq is a
   conflict (409). No method changes or removes an entry. Repeating the latest status and type is refused; withdrawing (`unreviewed`) needs an entry.
   Approving again with a different type is allowed (architect, 2026-12-19).
4. Scopes map through directory relations, one per scope (`review_scopes_for` in `src/auth/security.py`).
5. Every reviewer rule is enforced in `record()` and nowhere else. The route authenticates, authorizes the scope, checks that the hash is the
   piece's current one (409), and passes facts (`kind`, `type`, `suggested_type`, `source_changed`). A source that changed since the extraction
   read it can be rejected, not approved.

## Ledger entry

doc-tools' `review-ledger-entry/1` (`doc_id`, `piece_id`, `text_sha256`, `status`, `reviewer_role`, `reviewed_at`, `seq`, `note`) plus three:
`reviewer_id`, `suggested_type` (from the piece, never from the caller), `chosen_type` (set only when approving a proposed warning).
`status` is `unreviewed` (a withdrawal), `approved` or `rejected`; `reviewed_at` is the server's UTC clock to the second; `note` is one line of at
most 500 characters.

## Not built

- The real ledger store (the fake is in memory).
- A real piece source (model extraction output); `model` and `prompt_version` read "not recorded" until one exists.
- Chart values.
