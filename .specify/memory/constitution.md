# Cell AI Research Constitution

## Core Principles

### I. Evidence before claims
Every scientific statement, comparison and score must remain traceable to the original paper and evidence revision. An abstract, cached text, inspected code or published benchmark each conveys a different level of evidence. Label missing evidence as unknown; never fabricate a reproduction or compare incompatible metrics.

### II. Public, least-access inputs
The public repository accepts public bibliographic facts, permitted source excerpts and reproducible fixtures. Keep private data, credentials, local paths and unreleased material out of specs, test fixtures, generated pages, browser defaults and PRs. Offline commands must not call model or publishing APIs.

### III. Reproducible offline path
Default builds and tests use pinned code and committed or explicitly generated public fixtures. Scope by paper ID and revision. Rebuilding unchanged evidence must be stable; changed source content must get a new digest. Do not turn stale or incomplete cache data into a success claim.

### IV. Test observable behavior
Write a minimal failing test before a behavior change; verify Python and browser/API output where applicable, missing and malformed evidence, timeouts and scope boundaries. Report actual command results, skipped checks and limitations. Preserve existing CI and translation-cache validation.

### V. Small, reviewable changes
Keep a feature spec bounded, update the relevant documentation and tests, and independently verify PR CI before merge. Publishing requires the existing release procedure and actual authorization. Prefer the existing evidence exporter, index and UI interfaces over duplicate pipelines.

## Development workflow

For nontrivial changes, write `spec.md` (user outcome), `plan.md` (implementation boundary) and `tasks.md` (verifiable tasks). Work in a dedicated branch; perform actual repository checks. See [Spec Kit guide](../../docs/SPEC-KIT.md) and [Contributing](../../CONTRIBUTING.md).

## Governance

Existing contribution, security, CI and release rules continue to apply. Amendment requests must explain the reason and validation; the constitution does not grant external service permissions.

**Version**: 1.0.0 | **Ratified**: 2026-12-23 | **Last Amended**: 2026-12-23
