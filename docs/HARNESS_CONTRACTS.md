# Stage contracts

This checkpoint defines additive runtime envelopes, not completed OCR, a new
solver, job recovery, or an export implementation. The canonical Python models
are `server.models`; the browser boundary is `src/saas.ts`. The experiment engine
reads the same envelope with `contracts.stage_artifact_from_json` and explicitly
adapts known sources with `stage_source_from_ref`. Existing extract/explore/narrate
provider wire schemas remain unchanged.

## Seven responsibilities

| Stage | Input and responsibility | Output | Failure and verification scope |
| --- | --- | --- | --- |
| `restore` | Displayed source pages and regions; recover text, math, images, tables, passages and choices without solving | Problem-local blocks, source references and assets | Unreadable or ambiguous content requires review; selectable text extraction is not OCR validation |
| `confirm` | Restored input and teacher corrections; establish semantic input identity | Confirmed problem and input fingerprint | Confirmation is not a mathematical or recognition pass |
| `solve` | Confirmed input and a frozen solving policy; produce feasible methods and candidates | Candidate artifact | Unsupported subjects/methods remain unsupported; a candidate is not verified |
| `verify` | Source-backed candidate and supported independent checks | Separate stage check reports | A math pass is limited to the supported check, not natural-language meaning or teacher fit |
| `narrate` | Selected checked candidate and frozen expression policy; explain without changing mathematical content | Narration artifact and structure reports | Structure can be checked while semantic equivalence and teacher fit remain `unassessed` |
| `approve` | Teacher-reviewed artifact at a known input/revision | Approved artifact identity | Approval is a human decision, not an independent math proof |
| `export` | Approved snapshot and its assets; preserve approval identity in output | Output artifact | Missing assets, unapproved input and unsupported formats must not be reported as successful output |

Teacher-material analysis has two distinct outputs and two application points:
the solving policy constrains `solve` methods, and the expression policy guides
`narrate` wording, emphasis and granularity. `policyVersion` identifies the
snapshot used by an artifact. This envelope does not yet implement freezing jobs
or learning policies; those are separate checkpoints. A new revision does not
retroactively change an older artifact's policy, fingerprint or checks.

## Source, blocks and relationships

`SourceRef` requires `sourceId`, `documentHash`, one-based `page`, and `crop`.
`documentHash`, `imageRef`, asset `contentHash`, and `inputFingerprint` use
`sha256:` followed by exactly 64 lowercase hexadecimal digits. Coordinates are
finite numbers in 0..1, relative to the top-left of the **displayed** page after
rotation/orientation. `crop` is `[left, top, right, bottom]`; left < right and
top < bottom. Optional `textSpan` is a nonempty half-open character interval.
These references are provenance, not a claim that the quoted content was
recognized or interpreted correctly.

Each text/math/image/table block has an explicit stable `id` and optional source
references. Text uses `text`, math uses `latex`, images use `assetId` and `alt`,
and tables use nonempty rectangular string `rows`. Correcting block content
preserves its ID. IDs are not generated when parsing. A passage names existing
`blockIds`; a choice names existing `blockIds`, a label and optional `passageIds`.
An image names an existing asset. Every asset has `id`, `problemId`,
`contentHash`, `mediaType` and a source reference, and belongs to the same problem.
IDs must be unique within each collection. `subject` and `curriculum` are
descriptive metadata, not a solver-support claim.
Block and asset source references must name a document declared by the enclosing
problem/artifact's `sourceRefs`, with the same document hash.

`semantic_input_fingerprint` / `semanticInputFingerprint` hash canonical
UTF-8 JSON with sorted object keys. The input consists of problem text, memo,
subject, curriculum, block content (without block IDs or source coordinates),
passage/choice relationships, and asset ID/hash/media type. Numbering, confirmation,
layout, old checks, revisions and artifact IDs are excluded. Image selection
changes must change the selected bytes' `contentHash`. Source/layout changes
without semantic content changes do not change this fingerprint. Callers obtain
a new fingerprint for edited semantic input; this checkpoint does not modify
existing edit invalidation or generation jobs. A stored old artifact can retain
its old fingerprint as history; format validation is not proof of freshness.

## Artifacts and legacy

A new `StageArtifact` requires `artifactId`, `problemId`, `inputFingerprint`,
`sourceRefs`, `policyVersion`, `checks`, `createdFromRevision`, `stage` and
`status`. Status is one of `pending`, `ready`, `failed`, `needs_review`, `approved`.
Stage checks have a distinct stage and `pass`, `warning`, `fail`, `unsupported`
or `unassessed` status, with a message and optional verifier version.
An artifact is a problem-local content snapshot and is attached through
`Problem.artifacts` or `Solution.artifact`. Attaching another problem's artifact
is rejected. Its identity is supplied by its creator, never a parser.

Existing minimal worksheets and provider-generated presentation solutions
remain readable. A solution without an artifact is explicitly
`contractStatus=legacy_unverified`. New solution envelopes with an artifact
must say `versioned`; that label denotes provenance completeness, not a passed
check. Missing legacy JSON step/check IDs stay missing or null, and missing artifact,
fingerprint and source identities are not invented. Existing presentation checks
are preserved as historical reports, never promoted to new stage checks. Empty
legacy checks stay empty. A teacher's old `approved` flag is not new verification.
Direct provider construction of new presentation steps/checks retains its
existing ID factory; serializing and reading those explicit IDs preserves them.

## Executable examples and boundary guards

`harness-contracts.schema.json` is generated from
`TypeAdapter(StageArtifact | Worksheet).json_schema()`. Its `examples` contain a
complete authored four-block artifact with passage/choice/asset relationships
and a minimal legacy worksheet. `server.test_stage_contracts` validates these
with the real Pydantic parser and JSON Schema validator; `saas.test.ts` parses
the same examples with Zod and checks the same semantic fingerprint.

The generated JSON Schema expresses field types, required fields, hash formats,
stage/status enums and coordinate ranges. Cross-field comparisons (crop order,
text-span order, rectangular rows, ID uniqueness, referential integrity and
problem ownership) are enforced by the runtime boundary validators, not by
standalone JSON Schema. Consumers must use the runtime parser as well as the
structural schema. Arbitrary block text remains data; it cannot set artifact
identity or check authority.

Exact checks:

```sh
uv run --project server python -m unittest server.test_stage_contracts
pnpm test -- saas.test.ts
PYTHONPATH=experiments/solution_space uv run --project server python -m unittest test_stage_contracts test_ingestion test_providers test_pipeline_budget test_verification
pnpm lint
uv run --project server ruff check server
uv run --project server basedpyright
```

## Capability limits

| Capability | Current scope |
| --- | --- |
| Automatic OCR | No configured production OCR provider; scanned pages/images require teacher transcription and review |
| Source formats | Existing UTF-8 text, selectable PDF and PNG/JPEG preview ingestion; no promise of complete scan/diagram/table recognition |
| Subjects | Contract accepts subject-neutral blocks; automatic solving/verification for Korean language, science, social studies and other subjects is unsupported |
| Math verification | Catalog types use `math-v1` (`verified`). Every other curriculum problem uses open mode (ADR-005): CAS checks for `identity`/`transform` steps plus an independent `crosscheck` answer (`cross_checked`); proofs and uncomparable answers are `needs_review`, never passes. A false step or answer disagreement after one repair produces no explanation |
| Narration | Structural checks do not assess natural-language semantic equivalence, explanatory quality or real teacher fit; these remain `unassessed` |
| Teacher policy | Solving and expression responsibilities are separate; full persona inference, policy-learning UI/API and automatic production-policy updates are not implemented here |
| Output | Existing Markdown and browser-print PDF surface; server PDF, HWP, HWPX, DOCX and Google Docs are unsupported |
| Quality evidence | Authored examples and explicit HTTP substitutes do not establish live-model, real-scan, real-teacher or all-subject production quality |
