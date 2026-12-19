# Extraction review fixtures

Pieces for the extraction review screen. No model extraction exists yet, so the screen reads these.
All content is invented. Schema: `playbook-conflict-fixture/1`. The screen ignores `ledger` and `expected`
(they describe ingest and read behaviour, not review).

## Copied cases

`cases/c2_review_status`, `cases/c6_warning_kept`, `cases/c11_structural_vs_unreviewed` and
`cases/c12_structural_ties_approved` are byte-for-byte copies (case.json and every .md it names) of
`tests/fixtures/playbook_structure/conflicts/<case>/` in the doc-tools repo at commit
`a03657d2b65a8731fc90da067a5a3dcdfe457f34`. Do not edit them; a test compares them with the md hashes
in each case.json.

| case | probes |
|---|---|
| c2_review_status | three model-found terms in one scope (ops-internal) |
| c6_warning_kept | one model-found proposed warning (suggested caution) beside structural pieces |
| c11_structural_vs_unreviewed | one model-found term beside a structural one |
| c12_structural_ties_approved | one model-found term beside a structural one |

## Workbench cases

- `cases/w1_second_scope`: scope `security-internal`. A model-found proposed warning (suggested warning), a
  model-found term, and a structural procedure that is never queued. Probes scope filtering and type preselection.
- `cases/w2_source_changed`: scope `ops-internal`. The md file was edited after the extraction read it, so its
  bytes no longer match `md_sha256` (`source_changed`). Probes: reject allowed, approve refused.
