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

Verified in worktree /Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-684e (HEAD 0e77d8a, clean). The only occurrence of the stale figures is src/wetland_change/sources/cdse/scope.py lines 22 to 24 (grep over src, tests, scripts finds nothing else). ADR 0018 Context on main already carries the corrected 2026-12-04 counts, so the story is implementable as written.

1. Read /Users/jarrodbaker/.claude/plugins/cache/shousper-kit/kit/1.7.0/code-standards/scope.md and python/core.md (the code-standards hook requires this before editing Python).
2. Edit src/wetland_change/sources/cdse/scope.py, module docstring only: replace the sentence "Deduplication runs last on purpose: it matches the ADR 0018 counts, 187 items on 186 acquisitions after the cloud filter (docs/decisions/0018-...md)." with a statement of the rule and no quoted counts, plus a pointer to the ADR Context section. Flat prose, no em dashes, lines of at most 79 characters. No code, test, config or other file changes.
3. Verify (each must exit 0, one command per line): uv run ruff check src tests scripts; uv run ruff format --check src tests scripts; uv run mypy src scripts; uv run pytest -q.
4. Verify scope: `git diff --stat` lists only src/wetland_change/sources/cdse/scope.py, the diff hunk lies inside the module docstring (lines 1 to 31), and `grep -n "187 items on 186" src/wetland_change/sources/cdse/scope.py` returns nothing.
5. Do not commit; the orchestrator commits.

Tests: no new test is warranted (docstring only, no behaviour change). The existing suite proves nothing regressed; the diff check proves docstring-only scope.

## Implementation Notes

## Questions
