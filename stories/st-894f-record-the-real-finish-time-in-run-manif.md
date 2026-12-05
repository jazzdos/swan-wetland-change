---
id: st-894f
title: Record the real finish time in run manifests
type: bug
priority: P3
depends_on: [st-dd0d]
discovered_from: st-4048
touches: [src/wetland_change/pipeline.py, src/wetland_change/sources/cdse/backfill.py, tests/__init__.py]
exclusive: false
created: 2026-12-05
updated: 2026-12-05
---

## Description

Every run manifest written by run, backfill and backfill-cdse has finished_at equal to started_at, because both writers set manifest.finished_at = now, where now is the run clock fixed at start (src/wetland_change/pipeline.py lines 563 and 755, src/wetland_change/sources/cdse/backfill.py line 380). Seen in runs/20261204T134151Z.json (overlap-c1), runs/20261204T134158Z.json and 20261205T032153Z.json (overlap-cdse) and runs/20261205T085838Z.json (cdse-2022): a 3 h 34 min run records zero duration. Reports currently take wall time from shell start and end files instead. Out of scope for st-4048, which runs the backfill and writes reports only; pipeline.py is held byte-identical until st-dd0d's sample closes, hence the dependency. The fix must keep now as the run clock for every other field (watermarks, ledger timestamps, created_from) and read the wall clock only for finished_at.

## Acceptance Criteria

- [ ] A run manifest written by backfill-cdse has finished_at later than started_at when the run takes measurable time
- [ ] shown by a test that injects a clock
- [ ] Manifests written by run and backfill likewise record the wall-clock finish
- [ ] each covered by a test
- [ ] Every other field that uses the run clock (watermark
- [ ] ledger processed_at
- [ ] discovery created_from) is unchanged
- [ ] shown by the existing tests passing unmodified
- [ ] The four gates each exit 0

## Implementation Plan

## Implementation Notes

## Questions
