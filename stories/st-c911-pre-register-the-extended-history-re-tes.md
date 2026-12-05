---
id: st-c911
title: Pre-register the extended-history re-test of H1 to H4
type: chore
epic: st-3d0f
priority: P2
depends_on: [st-4048]
touches: [LEARNINGS.md, stories/st-c911-pre-register-the-extended-history-re-tes.md]
exclusive: false
created: 2026-11-17
updated: 2026-12-05
---
## Description

Pre-register the re-test of the backfill hypotheses H1 to H4 on the history extended back to 2022-01 by the staged CDSE rows, before anyone computes them. Context: LEARNINGS.md section `## Pre-registered hypotheses (st-b983, 2026-11-02)` (H1 to H4 and their definitions), `docs/research/2026-11-02-backfill-analysis.py` (their implementation), ADR 0007 (the `spearman_min` recalibration rule), ADR 0018 and the epic.

Append to LEARNINGS.md a section `## Pre-registered hypotheses (CDSE extended history, <today>)`; change no earlier line and leave every recorded result as it stands. It must state:

- H1 to H4 re-tested with the st-b983 definitions and verdict rules unchanged, on the merged history (store plus the staged `cdse-2022` rows), with the one stated change that H4's window starts 2022-01-01 instead of 2022-12-01. The baselines of H1 to H3 change because earlier dates now exist (ADR 0004 baselines use the same polygon and month on strictly earlier dates); say so.
- An expected verdict for each of H1 to H4 with its reason, written before the run.
- The recalibration: new `spearman_min` is the floor to 0.01 of the lowest per-lake rho minus 0.02 over the merged history, by `docs/research/2026-11-06-spearman-calibration.py` unchanged, as ADR 0007 states; the current value is 0.83.
- The analysis command to be run, and that the script runs at a commit recorded in the results.
- Disclosure of what has been seen: the overlap report, the gap-run report, their counts; no H1 to H4 value and no per-lake rho has been computed on the merged history.

Docs only. Read the store for nothing in this story.

## Acceptance Criteria

- [ ] LEARNINGS.md contains the heading `## Pre-registered hypotheses (CDSE extended history,` and the section names H1, H2, H3 and H4, each with an expected verdict.
- [ ] `git diff --numstat $(git merge-base HEAD main) HEAD -- LEARNINGS.md` shows 0 deleted lines.
- [ ] The section contains `2022-01-01`, `0.02`, `0.83` and `docs/research/2026-11-06-spearman-calibration.py`.
- [ ] `git diff $(git merge-base HEAD main) HEAD -- LEARNINGS.md | grep "^+" | grep -c "—"` prints 0.
- [ ] The four gates each exit 0.

## Shared constraints (epic "Fill the 2022 Collection 1 gap from CDSE baseline 05.10")

- Leave these byte-identical: `src/wetland_change/catalogue/`, `src/wetland_change/config.py`, `src/wetland_change/pipeline.py`, `src/wetland_change/raster/`, `src/wetland_change/stats.py`, `src/wetland_change/mask.py`, everything under `src/wetland_change/verify/`, `config/pipeline.toml`, `.github/workflows/` and `scripts/fetch_aoi.py`. st-b6bf's pre-registered rows reuse `discover`, the guards of `process_scene`, `check_band_scaling` and `read_stack`; st-dd0d lists every commit to `verify/`, `pipeline.toml`, `pipeline.yml` or `fetch_aoi.py` until its sample closes. Reuse these by import (private helpers included) instead of editing them.
- Never read or write the shared output store (`s3://<OUTPUT_BUCKET>/`): st-b6bf bars any read of it until its decision files are committed. Never run `run`, `backfill`, `score` or `verify` over a scene sensed on or after 2026-11-12. Never read a pipeline.yml or verify.yml run log, a `docs/research/verification-*.md` other than `verification-20261029T131944Z.md` and `verification-20261111T175303Z.md`, or an st-dd0d sample report.
- Staging roots are local: `/Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1`, `.../staging/overlap-cdse` and `.../staging/cdse-2022`.
- `data/external/` is untracked and absent from story worktrees. Symlink it from the main checkout (`ln -s /Users/jarrodbaker/Documents/swan-wetland-change/data/external data/external`) before any command or test that loads the AOI; never commit it.
- CDSE eodata S3 keys: 1Password vault `luminosity`, item `swan-wetland`; field `credential` is the access key, field `password` the secret. Load them as `CDSE_S3_ACCESS_KEY=$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)` and `CDSE_S3_SECRET_KEY=$(op item get swan-wetland --vault luminosity --fields label=password --reveal)` with `AWS_PROFILE` and the `AWS_*` key variables unset. Never print, log, commit or store them.
- Run Python that reads downloaded files with `-I`. Docs use flat prose and no em dashes. Every dataset first used gets a `data/SOURCES.md` row in the same commit (AGENTS.md).
- Gates, one per line: `uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q`.

## Implementation Notes

- 2026-12-05T17:29:48.071Z: 2026-12-05 orchestrator: (1) Start condition met: st-4048 merged (9f1df07). Gap-run report docs/research/2026-12-05-cdse-gap-run.md: one backfill-cdse run 20261205T085838Z, 214 admitted, 214 succeeded, 0 failed, 328 rejected; gap checks reported without a decision (waterbodies 61 compared, 47 within, 14 outside, 61468 skipped; NDVI 26972 compared, 14554 within, 12418 outside, 35923 skipped). Overlap report docs/research/2026-12-05-cdse-overlap.md: pass, 11700 matched rows from 95 acquisitions, O1 0.9915, O2 0.9714, O3 0.0023. ADR 0018 is still Proposed; st-587f merges the staged rows into the store only after Jarrod accepts it, and st-717c runs the re-test, so the merged history does not exist yet. (2) What has been seen, for the disclosure: the aggregate counts in those two reports and in ADR 0018 Evidence; the orchestrator also read the ndvi_vs_dea_nbart outcome counts in verification-20261111T175303Z.md (521 within, 158 outside, 1137 skipped) as context for the gap-run report; st-4048 build agents read the gap-check CSV headers and skip-reason columns and the staging check counted observation rows (62895) and files (214). Nobody has examined per-row wet_pct, ndvi_median or water series of the staged rows, and no H1 to H4 value and no per-lake rho has been computed on the merged history. (3) Docs only: this story edits LEARNINGS.md alone. Nobody runs docs/research/2026-11-02-backfill-analysis.py, docs/research/2026-11-06-spearman-calibration.py or any CLI command, and nobody reads the output store or the staging roots; reading those scripts' source to state the command is fine. Expected verdicts are reasoned from the definitions and the results already recorded in LEARNINGS.md, never from a new computation. (4) Heading date: 2026-12-05, the UTC date of writing. data/external is symlinked in the worktree.
- 2026-12-05T17:44:48.555Z: build-flow wf_c8b1f7f8-f21 blocked at batch 0: review found (1) the 'ADR 0007 ... not edited' sentence contradicts ADR 0007 Consequences, st-8a07 and tests/test_config.py::test_spearman_min_matches_adr_0007; (2) H2 reasoning omitted the recorded all-zero Forrestdale Feb-Apr series and the zero_mad path; the fixer changed H2's expected verdict to untestable. Orchestrator reviewing before commit.
- 2026-12-05T17:46:31.638Z: Orchestrator accepted the review fixes: H2 expected verdict untestable (low confidence, not supported the alternative), verified against docs/research/2026-11-03-backfill-hypotheses.md (Feb 4, Mar 5, Apr 3 dates; 0.0 ha on 11 of 12, 0.21 ha on 2023-04-11; comparison median and MAD 0, n 10/17/11; 5 H1 dates zero_mad) and change.py ZERO_MAD; ADR 0007 sentence now matches ADR 0007 Consequences and st-8a07. Gates exit 0.

## Implementation Plan

## Verified against the worktree (/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-c911, branch story/st-c911, merge-base 32db731)

- LEARNINGS.md is 1118 lines, ends with a newline, has 0 em dashes. Last section is `## Results (CDSE overlap, 2026-12-05)`. The st-b983 section (line 43) holds the H1 to H4 definitions; recorded results are at lines 670 to 673 (H1 supported with low flags 2023-12-17 z -8.87 and 2023-12-22 z -5.16; H2 untestable, 0 of 12 dates scored, all `too_few_samples`; H3 not supported, ramsar-56 median delta -14.38 ha over 1 scored date with low flag 2025-08-23 z -3.39, ramsar-52 0 of 5 scored; H4 not supported, rho 0.870/0.897/0.858/0.861). ADR 0007 / the st-9aff section hold the whole-history gate rho (Forrestdale 0.8608, Lake Clifton 0.8555, Lake Preston 0.8568, Thomsons 0.8932) and `spearman_min` 0.83.
- `docs/research/2026-11-02-backfill-analysis.py` (sha256 325d017f...a59e) has subcommand `analyse --start (default 2022-12-01) --end --output-root --out-dir --date [--skip-change-check] [--progress-log]`. H4 start is `--start`, so the stated change is `--start 2022-01-01`. Baselines come from all earlier same-month observations in the store, regardless of `--start`, so staged 2022-01..11 rows change H1 (January 2024), H2 (Feb to Apr 2023) and H3 (Jun to Aug 2025) baselines but not December 2023. `analyse` records `git_head` in the evidence JSON. Its c1-only `untestable_2022_half` and coverage fields are descriptive, not verdict inputs.
- `docs/research/2026-11-06-spearman-calibration.py` (sha256 2fc319de...c185e, matches ADR 0007) takes `--data-root --out --report`. Its default `--out` is the committed 2026-11-06 CSV, so the registered command must give new dated `--out` and `--report` paths. It reads `<data-root>/outputs` locally.
- ADR 0018 merge steps (lines ~155 to 170): step 1 is this LEARNINGS section, step 2 computes the recalibration read-only over store plus staged rows before the copy, steps 3 to 4 copy, `compact-ledger`, `score --start 2022-01-01 --end <today>`. The staged rows end 2022-11-30, so December baselines are unchanged.
- `date -u` gives 2026-12-05, matching the orchestrator's heading date. `data/external` is already symlinked. No prerequisite is missing; nothing contradicts the story.

## Steps

1. Append one section to /Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-c911/LEARNINGS.md (append only, no earlier line touched, no em dash). Exact text is in the task prompt. It contains: heading `## Pre-registered hypotheses (CDSE extended history, 2026-12-05)`; the merged-history definition; H1 to H4 unchanged with the one stated change (H4 window starts 2022-01-01 instead of 2022-12-01) and the statement that H1 to H3 baselines change because earlier dates now exist (ADR 0004); an expected verdict with reason for each of H1 to H4; the recalibration rule (new spearman_min = floor to 0.01 of lowest per-lake rho minus 0.02, `docs/research/2026-11-06-spearman-calibration.py` unchanged, current 0.83); both commands and the commit-recording rule; the disclosure.
2. Check acceptance criteria 1 to 4 by command (below). These are the tests: they prove the heading, H1 to H4 names with expected verdicts, required strings, zero deleted lines and zero em dashes in added lines.
3. Run the four gates one per line (docs-only change, expected to pass unchanged): `uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q`.
4. Commit LEARNINGS.md only (message ends with the Co-Authored-By trailer `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`), then re-run the two git-diff acceptance checks against the merge-base, since they compare HEAD.

## What each check proves

- `grep -c '^## Pre-registered hypotheses (CDSE extended history,' LEARNINGS.md` = 1: heading present once.
- `git diff --numstat $(git merge-base HEAD main) HEAD -- LEARNINGS.md` shows deleted column 0: no earlier line or result changed.
- grep for `2022-01-01`, `0.02`, `0.83`, `docs/research/2026-11-06-spearman-calibration.py` inside the section: required content present.
- `git diff ... | grep "^+" | grep -c "—"` prints 0: flat prose rule.
- Gates exit 0: nothing outside LEARNINGS.md changed.

Out of scope and forbidden: running either research script or any CLI command, reading the output store or the staging roots, editing any file other than LEARNINGS.md.
