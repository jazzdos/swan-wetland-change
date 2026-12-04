---
id: st-21fe
title: Adopt the CDSE overlap minimum-sample floor Jarrod approved
type: task
epic: st-3d0f
priority: P1
complexity: hard
depends_on: []
discovered_from: st-59c8
touches: [LEARNINGS.md, docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md, docs/research/2026-12-04-cdse-overlap.py, tests/test_cdse_overlap.py, tests/test_cdse_overlap_preregistration.py]
exclusive: false
created: 2026-12-04
updated: 2026-12-04
---
## Description

On 2026-12-04 Jarrod answered part (1) of st-59c8's park question with "approve recommended". The orchestrator had recommended, with its rationale in the same conversation:

- approve item 1 of ADR 0018's "Open for Jarrod before the decision run": a minimum-sample floor with ADR 0018's example values, at least 30 matched rows from at least 10 matched acquisitions, below which the overlap is inconclusive rather than pass or fail. Rationale: the committed rules fail only when a rule cannot be computed (no matched rows), so a run that breaks part way (for example `backfill-cdse` stopping with exit 3 on an eodata 401 or 403) could pass O1 to O3 on a handful of rows and send ADR 0018 to Jarrod for acceptance; a working run (95 matched acquisitions, each with a row per covered polygon) never falls below the floor, so it costs nothing on a good run.
- decline item 2: O1 and O2 keep counting clear pixels with the DEA WO check's mask `clear_mask(scl, green, nir, swir16)`, as committed. Rationale: it matches the mask verify already uses for the water check, red goes invalid almost only where the other bands do, so O1 and O2 would barely move, and the change would add code to a pre-registered comparison just before the run. The reported `valid_fraction` differences already cover the mask-change risk in ADR 0018's Limits.

ADR 0018 says these items are adopted only by a dated LEARNINGS.md amendment committed before the overlap decision run. This story writes that amendment and makes the comparison script apply the floor, so st-59c8 can run.

Work:

- Append a dated amendment to the section `## Pre-registered rules (CDSE overlap, 2026-12-04)` in LEARNINGS.md, as added lines only (no earlier line changes). It adopts the floor: count the matched rows (as that section defines them) and the distinct matched acquisitions those rows come from; the floor is checked before O1 to O3; with fewer than 30 matched rows or fewer than 10 such acquisitions the overlap is inconclusive: nothing merges, ADR 0018 records the counts and the inconclusive result and stays Proposed, O1 to O3 are reported for context only, and whether to rerun is Jarrod's decision. At or above the floor the committed rules apply unchanged, including "a rule that cannot be computed does not hold" (for example no finite O3 rows). It records that item 2 was declined and the mask stays as committed. It discloses who set each term: the example values were written in ADR 0018 (st-3c22); the orchestrator recommended adopting them and declining item 2; Jarrod replied "approve recommended" on 2026-12-04. It states that no overlap data has been measured: on 2026-12-04 the three staging roots did not exist and st-59c8 had not run.
- Make `docs/research/2026-12-04-cdse-overlap.py` apply the floor and report the result as inconclusive below it, with the counts, in its outputs; extend `tests/test_cdse_overlap.py` (and any test that pins the overlap pre-registration section) to cover it.
- Record Jarrod's 2026-12-04 answer to both open items in ADR 0018's "Open for Jarrod before the decision run" paragraph (dated). The ADR's Status line, Decision and Pre-registration summary are otherwise unchanged, apart from adding the floor to the summary list if that list is meant to be complete.

## Acceptance Criteria

- [ ] LEARNINGS.md holds a dated amendment to the CDSE overlap pre-registration that adopts the floor of at least 30 matched rows from at least 10 matched acquisitions (else inconclusive), records that the red-band clear mask was declined, and discloses who set each term and that no overlap data had been measured
- [ ] `git diff $(git merge-base HEAD main) HEAD -- LEARNINGS.md` shows only added lines
- [ ] Tests show the comparison script evaluates O1 to O3 at exactly 30 matched rows from 10 acquisitions and reports inconclusive at 29 rows or at 9 acquisitions
- [ ] O1 and O2 still count clear pixels with `clear_mask(scl, green, nir, swir16)` (the script's mask call is unchanged)
- [ ] ADR 0018 records Jarrod's 2026-12-04 answer to both open items and its Status line is unchanged
- [ ] The four gates each exit 0

## Shared constraints (epic "Fill the 2022 Collection 1 gap from CDSE baseline 05.10")

- Leave these byte-identical: `src/wetland_change/catalogue/`, `src/wetland_change/config.py`, `src/wetland_change/pipeline.py`, `src/wetland_change/raster/`, `src/wetland_change/stats.py`, `src/wetland_change/mask.py`, everything under `src/wetland_change/verify/`, `config/pipeline.toml`, `.github/workflows/` and `scripts/fetch_aoi.py`. st-b6bf's pre-registered rows reuse `discover`, the guards of `process_scene`, `check_band_scaling` and `read_stack`; st-dd0d lists every commit to `verify/`, `pipeline.toml`, `pipeline.yml` or `fetch_aoi.py` until its sample closes. Reuse these by import (private helpers included) instead of editing them.
- Never read or write the shared output store (`s3://<OUTPUT_BUCKET>/`): st-b6bf bars any read of it until its decision files are committed. Never run `run`, `backfill`, `score` or `verify` over a scene sensed on or after 2026-11-12. Never read a pipeline.yml or verify.yml run log, a `docs/research/verification-*.md` other than `verification-20261029T131944Z.md` and `verification-20261111T175303Z.md`, or an st-dd0d sample report.
- Staging roots are local: `/Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1`, `.../staging/overlap-cdse` and `.../staging/cdse-2022`.
- `data/external/` is untracked and absent from story worktrees. Symlink it from the main checkout (`ln -s /Users/jarrodbaker/Documents/swan-wetland-change/data/external data/external`) before any command or test that loads the AOI; never commit it.
- CDSE eodata S3 keys: 1Password vault `luminosity`, item `swan-wetland`; field `credential` is the access key, field `password` the secret. Load them as `CDSE_S3_ACCESS_KEY=$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)` and `CDSE_S3_SECRET_KEY=$(op item get swan-wetland --vault luminosity --fields label=password --reveal)` with `AWS_PROFILE` and the `AWS_*` key variables unset. Never print, log, commit or store them.
- Run Python that reads downloaded files with `-I`. Docs use flat prose and no em dashes. Every dataset first used gets a `data/SOURCES.md` row in the same commit (AGENTS.md).
- Gates, one per line: `uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q`.

## Implementation Notes

- 2026-12-04T13:08:30.181Z: 2026-12-04 orchestrator facts for the planner: (1) The overlap pre-registration is LEARNINGS.md line 1050 `## Pre-registered rules (CDSE overlap, 2026-12-04)`; it defines Matched acquisition and Matched row, O1 to O3, the cannot-be-computed rule and the Decision paragraph; tests/test_cdse_overlap.py is the only test file that names the section. Place the amendment so that only lines are added (for example a dated `### Amendment (2026-12-04): minimum-sample floor` subsection at the end of that section, before the next `## ` heading). (2) Blindness: st-b6bf decision files are not committed, so never open, grep, cat or diff any docs/research/verification-*.md other than verification-20261029T131944Z.md and verification-20261111T175303Z.md (exclude docs/research/verification-* from every grep or rg), never read the output store, run logs, or use claude-mem memory search or observation tools. (3) Nothing is run against real data in this story: the comparison script is only tested offline; the three staging roots do not exist. (4) Build agents do not commit, merge or push and never edit stories/; data/external is not needed by test_cdse_overlap.py; if a command needs it and it is absent in the worktree, create it once with ln -s from the main checkout, never when it exists. Kit code standards apply (scope.md, python/core.md); flat prose, no em dashes.

## Implementation Plan

# st-21fe plan: adopt the CDSE overlap minimum-sample floor

Worktree: `/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-21fe` (branch `story/st-21fe`, at main 7c4cd80, clean). The baseline `tests/test_cdse_overlap.py` passes, and the script already passes ruff, ruff format and mypy.

## Pointers checked against the worktree

- `LEARNINGS.md` line 1050 is `## Pre-registered rules (CDSE overlap, 2026-12-04)`. It is the last `## ` section, ends at line 1090 ("Process. The comparison script and its tests are committed before the decision run.") and the file ends with a newline. Appending at EOF therefore adds a subsection inside that section, and the diff contains added lines only. The section writes each paragraph as a single unwrapped line.
- `docs/research/2026-12-04-cdse-overlap.py`:
  - `Evaluation(o1, o2, o3).decision` returns pass or fail.
  - `evaluate(rows)` checks n then runs O1 to O3.
  - `report()` writes `decision`.
  - `main()` prints `decision ...: O1 ..., N matched rows`.
  - Docstring lines 35-37 say "There is no inconclusive outcome and no minimum sample size", and this must change.
  - `source_masks` calls `clear_mask(stack.scl, stack.green, stack.nir, stack.swir16)` and must stay untouched.
  - The script is outside the ruff and mypy gate targets (`src tests scripts`), so lint it explicitly.
- `tests/test_cdse_overlap.py` is the only test that names the section, and only in its docstring check. These existing tests assume no floor and must change:
  - `test_rules_that_cannot_be_computed_fail`, `test_all_rules_holding_passes` and `test_a_single_failure_fails_the_decision` use 20 rows from one acquisition.
  - `test_decision_is_pass_only_when_all_three_hold` constructs `Evaluation(o1, o2, o3)`.
  - `test_end_to_end_on_tiny_staging_roots` and `test_main_writes_both_outputs` expect "fail", but the tiny roots give 2 rows from 1 acquisition.
  - `test_json_is_strict_and_holds_the_reported_breakdowns` expects pass or fail.
- `tests/test_cdse_backfill.py` imports `overlap` but uses only `cdse_scene` and `read_side`, so it is unaffected.
- Other LEARNINGS scanners (`test_config.py` `^Outcome:` and `^NDVI row rule:` regexes, `test_repo_hygiene.py` scratch paths, the `## ` ordering checks) are not hit by the amendment text below.
- ADR 0018 is `docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md`. It has the Status line `Status: Proposed 2026-12-04. Amends 0001.`, a `## Pre-registration` "In summary" list (which is complete, so it gets a floor bullet), and the "Open for Jarrod before the decision run" paragraph with items 1 and 2. st-3c22 wrote ADR 0018 (commits 4d0f1b6, 414f261, 7e5211c).

## Steps (one batch, two parallel tasks with disjoint files)

### Task T1: the script applies the floor (TDD)

Files: `docs/research/2026-12-04-cdse-overlap.py` and `tests/test_cdse_overlap.py`.

Script changes:
1. Add constants `MIN_MATCHED_ROWS = 30`, `MIN_MATCHED_ACQUISITIONS = 10` and `AMENDMENT`.
2. Add `SampleFloor(rows, acquisitions)` with `.met`, and `sample_floor(rows)`, which counts `len(rows)` and the distinct `row.key`.
3. Make `Evaluation` take `floor` as its first field. `decision` returns "inconclusive" when the floor is not met, and otherwise pass or fail exactly as now.
4. `evaluate()` keeps the n = 0 check first, then builds the floor and O1 to O3 (always computed).
5. Add `floor_json()` and put a top-level `"sample_floor"` block in the JSON report.
6. Add `summary_line(evaluation)` and have `main` print it.
7. Update the docstring: Authority cites the amendment, lines 35-37 describe the floor, and the outputs paragraph mentions the floor counts and the summary line.
8. Leave `source_masks` and every `clear_mask` line unchanged.

What the tests prove:
- `test_thresholds_are_exact_decimals` pins 30 and 10.
- `test_sample_floor_*` shows the floor counts distinct acquisitions, not rows, and that the boundary is at exactly 30 and 10.
- `test_rules_decide_at_the_floor` (30 rows from 10 acquisitions) shows O1 to O3 decide: holding rows pass and O1-failing rows fail. This is the first half of AC3.
- `test_below_the_floor_is_inconclusive`, parametrised over (29, 10), (30, 9) and (29, 9) with both holding and failing rows, shows the decision is inconclusive and O1 to O3 are still computed. This is the second half of AC3.
- `evaluate([])` gives inconclusive. 30 rows from 10 acquisitions with NaN NDVI gives fail, which shows the cannot-be-computed rule still applies at the floor.
- The truth table over floor met and not met, crossed with the 8 rule combinations.
- Report-level tests use `dataclasses.replace` on a real `_run` result to show that the JSON `decision` and `sample_floor` follow the floor.
- The end-to-end, main and strict-JSON tests now expect "inconclusive" with the exact floor block and summary line.
- The docstring test pins the amendment name and the removal of "no minimum sample size".
- AC4 is shown by `test_clear_mask_ignores_red`, which is unchanged, and by a `git diff` check that no `clear_mask` line changed.

### Task T2: pre-registration amendment, ADR 0018 answer and pin tests

Files: `LEARNINGS.md` (append only), `docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md` and a new `tests/test_cdse_overlap_preregistration.py`.

1. Append `### Amendment (2026-12-04): minimum-sample floor` at the EOF of LEARNINGS.md, using the exact text given in the task. It covers:
   - the adopted floor, checked before O1 to O3, with the inconclusive consequences;
   - "unchanged at or above the floor", including the cannot-be-computed rule;
   - item 2 declined, with the mask kept;
   - who set each term: ADR 0018 by st-3c22, the orchestrator's recommendation with its rationale, and Jarrod's "approve recommended" on 2026-12-04;
   - that no overlap data had been measured, because the staging roots were absent and st-59c8 had not run.
2. In ADR 0018:
   - Insert one floor bullet into the Pre-registration summary list, before the "If O1 to O3 all hold" bullet.
   - Add a dated "Answered 2026-12-04" paragraph after open item 2.
   - Change nothing else: Status, Decision and the other bullets stay as they are.
3. The new test file pins:
   - the section heading and the amendment heading once each, with the amendment inside the section after the Process line;
   - the fixed phrases of the amendment, with whitespace normalised;
   - the ADR answer phrases.

   This proves AC1 and AC5 (answer recorded).
4. AC2 and the unchanged Status line are checked with `git diff`: LEARNINGS.md shows 0 deleted lines, and the ADR diff touches no `Status:` line.

## Verification (after both tasks)

1. Run `git diff $(git merge-base HEAD main) -- LEARNINGS.md`, plus the working-tree diff before the commit. It shows added lines only.
2. Run `git diff -- docs/research/2026-12-04-cdse-overlap.py | grep clear_mask`. No changed line calls `clear_mask`.
3. Run `uv run ruff check docs/research/2026-12-04-cdse-overlap.py`, `uv run ruff format --check docs/research/2026-12-04-cdse-overlap.py` and `uv run mypy docs/research/2026-12-04-cdse-overlap.py`.
4. Run the four gates one per line, and each must exit 0:
   - `uv run ruff check src tests scripts`
   - `uv run ruff format --check src tests scripts`
   - `uv run mypy src scripts`
   - `uv run pytest -q`

## Constraints carried into every task

- Never commit, merge or push, and never edit `stories/`.
- Never open or grep `docs/research/verification-*` other than `verification-20261029T131944Z.md` and `verification-20261111T175303Z.md`.
- Never read the output store or run logs, and never use claude-mem search or observation tools.
- Leave these byte-identical: `src/wetland_change/{catalogue/,config.py,pipeline.py,raster/,stats.py,mask.py,verify/}`, `config/pipeline.toml`, `.github/workflows/` and `scripts/fetch_aoi.py`.
- Run nothing against real data.
- Write flat prose with no em dashes.
- Follow the kit standards in `~/.claude/plugins/cache/shousper-kit/kit/1.7.0/code-standards/{scope.md,python/core.md}`.
