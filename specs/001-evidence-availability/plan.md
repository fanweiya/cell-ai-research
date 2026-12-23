# Plan: Evidence availability report

Proposed scope: inspect `evidence_export.py` and `tests/test_evidence_export.py`; reuse existing digest, strict path and deterministic export behavior. Add a bounded, read-only report to the existing export path and its fixture tests. Keep existing index and Copilot response shape unless explicitly extended. Avoid real model calls and deployment. Validate missing/invalid/unsafe data, exact round trip and versioning via fixtures. Existing tests and Python/Node CI remain mandatory.
