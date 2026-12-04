---
id: st-684e
title: Update the scope module docstring to ADR 0018's corrected counts
type: chore
priority: P2
depends_on: []
discovered_from: st-6936
touches: [src/wetland_change/sources/cdse/scope.py]
exclusive: false
created: 2026-12-04
updated: 2026-12-04
---

## Description

The module docstring of src/wetland_change/sources/cdse/scope.py (lines 22 to 24 at 5cc7c5d) says deduplication runs last because 'it matches the ADR 0018 counts, 187 items on 186 acquisitions after the cloud filter'. st-6936 corrected ADR 0018: those figures came from a probe over the Ramsar-only bbox, and the re-measure on 2026-12-04 over the AOI as discover computes it gives 245 cloud-passing items on 244 acquisitions from 2022-01-01 to 2022-11-30 (one superseded duplicate). Change the docstring sentence to cite the corrected counts, or to state the rule (one item per acquisition after the cloud filter) without quoting counts, which then cannot go stale. Docstring only: no behaviour change. Out of scope for st-6936, which was a docs-only change to the ADR. Epic shared constraints apply; scope.py is not on the byte-identical list.

## Acceptance Criteria

- [ ] The scope.py module docstring no longer contains '187 items on 186 acquisitions'
- [ ] git diff $(git merge-base HEAD main) HEAD --stat lists only src/wetland_change/sources/cdse/scope.py and the diff touches only docstring lines
- [ ] uv run ruff check src tests scripts
- [ ] uv run ruff format --check src tests scripts
- [ ] uv run mypy src scripts and uv run pytest -q each exit 0

## Implementation Plan

## Implementation Notes

## Questions
