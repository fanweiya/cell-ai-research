# Feature: Offline evidence availability report

**Status**: Proposed; implementation not started.

## User scenario

A reader or maintainer builds an index offline and wants to know which catalog papers have verified exported full-text evidence and which lack usable content, so comparison questions can explicitly distinguish missing evidence.

## Requirements

- FR-001: Given a selected catalog and evidence cache, report each paper as exported, missing, invalid or unavailable; retain the stable paper ID and evidence digest when known.
- FR-002: A missing or malformed cache entry cannot become an empty success record; one unreadable entry must not block valid papers.
- FR-003: Repeated identical input yields identical report data; changed cached text updates the digest. Reject unsafe IDs and paths.
- FR-004: The report runs offline with no external service credentials; it does not mutate source papers or claim scientific accuracy.

## Acceptance criteria

For a local fixture of one valid record, one absent cache file and one malformed file, report the corresponding statuses and a digest only for exportable evidence. Rebuilding yields the same data, then changes only the valid revised evidence after content update. Scope is explicit; source passages and model results are not fabricated.
