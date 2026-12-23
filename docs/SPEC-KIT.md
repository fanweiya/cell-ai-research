# Spec Kit workflow

The upstream GitHub Spec Kit CLI was initialized at exact version 1.5.1 using the Codex integration and Python scripts. Shared scripts, templates and skills are tracked; local feature state and credentials stay out of Git. No optional extension or automatic publishing is configured.

For a substantive feature, read the constitution and existing CONTRIBUTING.md, create one scoped branch, run the Speckit specify/plan/tasks steps using the available local integration, write behavior tests, and implement. Use `specs/001-evidence-availability/` as a proposed feature example (not implemented). Document actual outcomes and unresolved checks. Small documentation or local repairs can use their existing lightweight workflow. Do not execute arbitrary third-party extensions, contact configured online services, publish or merge solely because a workflow suggests it.

Run the repository's existing `python -m pytest tests/`, `ruff check .`, and `npm test` where available; translation changes must pass the existing cache validation. Missing dependencies must be declared, and PR CI is mandatory. Spec Kit adds planning artifacts and does not replace these checks.
