# ForTeachers PRD

Version 0.2 · Updated 2026-10-13.

> **Historical (2026-12).** This PRD was written for a hosted browser SaaS. The product
> is now a single-user program on the teacher's own computer, with the model work done
> by the teacher's own AI subscription (ADR-015, `docs/ARCHITECTURE.md`). Sections 1 to 3
> and 6 (the worksheet journey and the quality gates) still describe the product.
> Section 4 "SaaS decisions" and milestone M5 no longer apply: there are no accounts,
> server-side provider secrets, hosting or billing.

This document specifies the target and milestones, not a claim that all features
below have shipped.

## 1. Product

ForTeachers is a browser workspace for teachers to turn their worksheets into
editable solution documents in their own teaching style. Its unit of work is a
worksheet containing ordered problems, not a chat message.

The first subject is mathematics. The first implementation connects real source
uploads, problem confirmation, per-problem memos, document frames, model-backed
draft generation, editing, approval and PDF/Markdown output. No catalog fixture
may silently stand in for a live model result.

## 2. Two customer journeys

### Existing materials to my explanation style

1. Upload a worksheet and its corresponding solutions.
2. Confirm problem-to-solution matches.
3. Review inferred explanation preferences backed by actual source locations.
4. Edit, add, disable or delete preferences.
5. Compare example explanations before applying the changes.

The profile has global, unit and optional problem-type scopes. More specific
rules inherit from the general profile. Explicit teacher edits are not overwritten
by later analysis. One-off draft edits do not automatically change the profile.
Users see ordinary Korean cards and examples, never prompts, JSON or Markdown.

This source-grounded inference journey is a later milestone; manually authored
policy or a hardcoded sample is not evidence that it is implemented.

### Worksheet to a finished solution document

1. Upload PDF, image or text in the first milestone.
2. Inspect ordered problems in grid or focused view alongside their source.
3. Correct missing/split/merged problems and confirm the original conditions.
4. Add a separate explanation memo to each problem.
5. Choose standard, lesson or misconception-oriented document structure.
6. Generate solutions; see genuine progress and recover partial failures.
7. Edit text, mathematical expressions and final answers.
8. Approve the exact revision and export it.

Unrecognized scanned pages require visible correction. The product does not
pretend a filename scan or a blank region is successful OCR.

## 3. Product experience

Liner is a reference for quiet, document-centered interaction, not copied branding
or research-oriented text. ForTeachers uses a problem rail, source preview and
editable solution document. Account, saved worksheets and document state replace
OS folder connection as the primary experience. Details of model routing and
tokens do not dominate the teacher's screen.

Generation, upload and save failures preserve edits and provide recovery.
Refresh/reopening retrieves the server's saved revision and job state.

## 4. SaaS decisions

- Browser-first, same-origin authenticated API.
- Source documents and worksheet revisions are stored on the server per owner.
- Provider credentials remain server environment secrets.
- A local single-instance server is the development/alpha deployment baseline;
  it is not a claim of a hosted, billed or horizontally scalable production SaaS.
- Public hosting requires TLS, operational session settings, backups, deletion
  procedures, request limits and deployment acceptance tests.
- Desktop artifacts remain historical and are not the release target.

## 5. Milestones

| Milestone | Deliverable | Acceptance |
| --- | --- | --- |
| M1 | Upload, ordered confirmation and memos, frames, real drafts, editing, approval, PDF/Markdown | A real worksheet completes the full browser journey; failure is never fabricated success |
| M2 | Paired teacher materials and inferred editable global/unit/type persona | Every inferred preference opens its source; teacher changes affect generation and survive reanalysis |
| M3 | Partial AI rewrites, revision comparison, expanded frames and formats | Accept/reject a local rewrite without replacing unrelated edits |
| M4 | DOCX, HWPX, direct HWP, optional Google Docs | Each format passes equation/font/figure/pagination and content-equality checks |
| M5 | Hosted pilot and production operations | Account isolation, recovery, deletion, cost controls and teacher-time improvement demonstrated |

HWP and HWPX are separate deliverables. DOCX download and creating a Google Docs
document are also separate integrations. Early PDF uses the browser print engine;
direct generated-PDF download is a later export adapter unless implemented and
verified explicitly.

## 6. Quality gates

- Problem numbers, ordering, conditions, choices and shared source content remain
  traceable to the uploaded original; uncertainty is visible.
- Unsupported mathematical checks remain unverified, not marked pass.
- Changing a problem or memo invalidates its old solution.
- Editing an explanation invalidates approval and requires new review.
- All approved problems and their final answers appear in the output.
- A4 output survives long Korean text, formulas and page boundaries.
- The editor and exports use the same revision and structured document.
- Genuine teacher evaluation measures completion time, major rewrite frequency,
  style fit and mathematical errors on held-out worksheets.

## 7. Non-goals of M1

Inferred personas, all-subject correctness, perfect handwritten OCR, arbitrary
custom frames, billing, organization collaboration, student analytics, automatic
student distribution and every export format are not M1 completion claims.
