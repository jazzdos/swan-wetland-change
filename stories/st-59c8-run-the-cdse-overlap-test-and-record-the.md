---
id: st-59c8
title: Run the CDSE overlap test and record the result
type: spike
epic: st-3d0f
priority: P1
depends_on: [st-7714, st-7219, st-21fe]
touches: [docs/research/**, docs/decisions/**, LEARNINGS.md]
exclusive: false
gates: [test]
created: 2026-11-17
updated: 2026-12-05
parked_complexity: routine
---
## Description

Run the pre-registered CDSE overlap test and record the result. Read LEARNINGS.md section `## Pre-registered rules (CDSE overlap, ...)` and ADR 0018 first; this run is their decision run, so the rules and the committed script are used as they stand. Any change to them before the run is a new pre-registration and needs Jarrod.

Steps (long-running commands in the background; about 35 GB of disk for the kept CDSE downloads):

1. `uv run wetland-change backfill --start 2022-12-01 --end 2023-02-28 --output-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1`.
2. With the CDSE keys loaded: `uv run wetland-change backfill-cdse --start 2022-12-01 --end 2023-02-28 --cdse-config config/cdse-overlap.toml --keep-downloads --output-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse`.
3. Run the committed `docs/research/*-cdse-overlap.py` on the two roots and the cache, writing `docs/research/<today>-cdse-overlap.csv` and `.json`.
4. Write `docs/research/<today>-cdse-overlap.md`: commands, code commit, item counts per source and tile, matched acquisitions and rows, O1 to O3 values against their thresholds, the decision, and the reported-only breakdowns.
5. Append to LEARNINGS.md a dated `## Results (CDSE overlap, <today>)` section stating each rule's value and the decision; change no earlier line.
6. Add the numbers, the report path and the script's sha256 to ADR 0018's Evidence section. Leave its status `Proposed`: acceptance is Jarrod's call. If the decision is fail, write in ADR 0018 that nothing merges and the README limitation stands.
7. After the report is committed, delete the overlap CDSE cache.

Add a `data/SOURCES.md` row for the committed overlap CSV (derived from Earth Search c1 and CDSE eodata, the two staging roots, the commit) if the table convention for derived research outputs calls for one.

## Acceptance Criteria

- [ ] `docs/research/<today>-cdse-overlap.md`, `.csv` and `.json` are committed and the JSON holds O1, O2, O3 and a decision of pass or fail.
- [ ] `git diff $(git merge-base HEAD main) HEAD -- docs/research/*-cdse-overlap.py LEARNINGS.md` shows no change to the script and only added lines in LEARNINGS.md, including the heading `## Results (CDSE overlap,`.
- [ ] ADR 0018's Evidence section contains the three values and the report path, and its status line still starts `Status: Proposed`.
- [ ] Both staging roots hold a run manifest and the CDSE manifest shows every file verified.
- [ ] The overlap CDSE cache directory no longer exists.
- [ ] The four gates each exit 0.

## Shared constraints (epic "Fill the 2022 Collection 1 gap from CDSE baseline 05.10")

- Leave these byte-identical: `src/wetland_change/catalogue/`, `src/wetland_change/config.py`, `src/wetland_change/pipeline.py`, `src/wetland_change/raster/`, `src/wetland_change/stats.py`, `src/wetland_change/mask.py`, everything under `src/wetland_change/verify/`, `config/pipeline.toml`, `.github/workflows/` and `scripts/fetch_aoi.py`. st-b6bf's pre-registered rows reuse `discover`, the guards of `process_scene`, `check_band_scaling` and `read_stack`; st-dd0d lists every commit to `verify/`, `pipeline.toml`, `pipeline.yml` or `fetch_aoi.py` until its sample closes. Reuse these by import (private helpers included) instead of editing them.
- Never read or write the shared output store (`s3://<OUTPUT_BUCKET>/`): st-b6bf bars any read of it until its decision files are committed. Never run `run`, `backfill`, `score` or `verify` over a scene sensed on or after 2026-11-12. Never read a pipeline.yml or verify.yml run log, a `docs/research/verification-*.md` other than `verification-20261029T131944Z.md` and `verification-20261111T175303Z.md`, or an st-dd0d sample report.
- Staging roots are local: `/Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1`, `.../staging/overlap-cdse` and `.../staging/cdse-2022`.
- `data/external/` is untracked and absent from story worktrees. Symlink it from the main checkout (`ln -s /Users/jarrodbaker/Documents/swan-wetland-change/data/external data/external`) before any command or test that loads the AOI; never commit it.
- CDSE eodata S3 keys: 1Password vault `luminosity`, item `swan-wetland`; field `credential` is the access key, field `password` the secret. Load them as `CDSE_S3_ACCESS_KEY=$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)` and `CDSE_S3_SECRET_KEY=$(op item get swan-wetland --vault luminosity --fields label=password --reveal)` with `AWS_PROFILE` and the `AWS_*` key variables unset. Never print, log, commit or store them.
- Run Python that reads downloaded files with `-I`. Docs use flat prose and no em dashes. Every dataset first used gets a `data/SOURCES.md` row in the same commit (AGENTS.md).
- Gates, one per line: `uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q`.

## Questions

- 2026-12-04T09:03:20.443Z: Three things before the CDSE overlap decision run. (1) ADR 0018 lists two items 'Open for Jarrod before the decision run', adoptable only by a dated LEARNINGS.md amendment committed before that run: minimum-sample floors (e.g. at least 30 matched rows from at least 10 matched acquisitions, else inconclusive) and counting clear pixels with clear_mask(scl, *CLEAR_BANDS), which adds red, instead of the DEA WO check's mask. Running now forecloses both. Options: (a) decline both and run under the rules as committed; (b) approve one or both, in which case a new story writes the dated amendment and changes the comparison script before the run. (2) Disk: the data volume has 15 GiB free and the run keeps about 35 GB of CDSE downloads in scratch/cdse-cache on the same volume. Options: free about 25 GB, or name another volume for the cache and staging roots. (3) Optional: local main is 19 commits ahead of origin/main; push it so the pre-registration and the committed script carry a GitHub timestamp before the run? The rules only require them committed, which they are. To resume: answer, then story update st-59c8 --status todo.
- 2026-12-04T18:24:13.180Z: The external USB drive (/Volumes/External) disconnected from lux at about 16:04 UTC on 2026-12-04 during the CDSE overlap backfill. 86 of 96 CDSE items were processed, and the last 10 failed only because the download cache on that drive disappeared. The c1 run finished cleanly (95 of 95). The comparison reads the 86 kept downloads from that drive. Options: (a, recommended) reconnect the drive. I then check every kept file against downloads-20261204T134158Z.json, rerun backfill-cdse once on the same root for the 10 failed items (counting the drive loss as a stopped run under the one-rerun rule, with both runs recorded in the report), then run the comparison. (b) Reconnect the drive, but do not count the drive loss as a stop that allows a rerun: compare the 86 processed items as they stand, and the report records the 10 failures. (c) If the drive or its files are lost or damaged, start the CDSE overlap backfill again on a fresh staging root, which means about 37 GB of downloads and about 2.5 hours. Which?

## Implementation Notes

- 2026-12-04T09:32:51.791Z: 2026-12-04 orchestrator (st-6936 re-measure): the overlap window 2022-12-01 to 2023-02-28 admits 96 CDSE items (R060 81, R017 15, all N0510) and 95 c1 items (R060 80, R017 15, all 05.09); all 95 c1 acquisitions have a CDSE twin and CDSE has one extra on 50JML R060. The kept CDSE downloads are about 40 GB (96 x 412 MB), not about 35 GB, so the disk part of the parked question needs about 40 GB free on the cache volume plus room for both staging roots.
- 2026-12-04T13:05:48.009Z: 2026-12-04 Jarrod answered parts (2) and (3) of the park question; part (1) is still open (he asked for the orchestrator recommendation and its rationale first). (2) Disk: use the external drive connected to lux (this machine, hostname lux), mounted at /Volumes/External: exFAT over USB, 336 GiB free on 2026-12-04, while the internal data volume had 35 GiB free against about 40 GB of kept downloads. Plan for the run: create /Volumes/External/swan-wetland-change/cdse-cache and, in the worktree the run starts from, make scratch/cdse-cache a symlink to it (exFAT holds no symlinks, so the link lives on the internal disk). cache_dir in config/cdse-overlap.toml stays scratch/cdse-cache, so no config or pre-registered file changes; the overlap script reads the same cache through its --cdse-cache default. The three staging roots stay at the committed local paths (observations, ledger and manifests only, small). Check /Volumes/External is mounted and writable before the run. (3) Push: Jarrod asked to push on 2026-12-04; local main is pushed to GitHub in the same session, before any overlap run.
- 2026-12-04T13:08:20.962Z: 2026-12-04 Jarrod answered part (1) with "approve recommended". The orchestrator recommendation: approve item 1 of ADR 0018 "Open for Jarrod before the decision run" with the example values (at least 30 matched rows from at least 10 matched acquisitions, else inconclusive) and decline item 2 (O1 and O2 keep clear_mask(scl, green, nir, swir16)). st-21fe writes the dated LEARNINGS.md amendment, the floor in docs/research/2026-12-04-cdse-overlap.py and the ADR 0018 record; this story now depends on st-21fe and runs under the amended rules. All three parts of the park question are answered: (2) cache on /Volumes/External via a scratch/cdse-cache symlink (note above), (3) main pushed to GitHub on 2026-12-04 at 13:06 UTC (origin/main 9733a82). Unparked.
- 2026-12-04T13:39:49.537Z: 2026-12-04 orchestrator scope for this pass. (1) Rules: the run is the decision run under LEARNINGS.md "Pre-registered rules (CDSE overlap, 2026-12-04)" plus its "Amendment (2026-12-04): minimum-sample floor" (st-21fe, merged f7caef2, pushed to GitHub as part of e38d3d7 at 13:39 UTC before the run). The decision can be pass, fail or inconclusive (below 30 matched rows or 10 matched acquisitions); AC1 "a decision of pass or fail" is read as the decision field the committed script writes, inconclusive included. The script docs/research/2026-12-04-cdse-overlap.py is used exactly as committed on main. (2) Who runs what: the orchestrator runs steps 1 to 3 itself in background shells from the st-59c8 worktree, once each, with the CDSE keys loaded inline and never printed (the decision run runs once; a network stop gets one rerun, both recorded). Build agents never run backfill, backfill-cdse or the comparison script, never load keys and never touch the staging roots or the cache. The plan batches cover only what follows the run: the report docs/research/2026-12-04-cdse-overlap.md, the LEARNINGS.md `## Results (CDSE overlap, 2026-12-04)` section (added lines only), the ADR 0018 Evidence entry (values, report path, script sha256; Status stays Proposed; on fail or inconclusive say nothing merges and the README limitation stands), and a data/SOURCES.md row only if the table convention calls for one for derived research outputs. The plan text must list the exact run commands with flags checked against --help, the pre-run checks and the post-run cache deletion, so the orchestrator can execute them. (3) Cache: scratch/cdse-cache in the st-59c8 worktree is a symlink to /Volumes/External/swan-wetland-change/cdse-cache (exFAT, USB, 336 GiB free); delete the target directory and the link after the report is committed. (4) The worktree needs data/external linked once from the main checkout (it is absent). (5) Blindness for st-b6bf still holds: no output store, no run logs, no verification-*.md other than the two seen ones, no claude-mem search; the overlap scenes are 2022-12 to 2023-02, well before 2026-11-12.
- 2026-12-04T13:42:00.544Z: 2026-12-04 pre-run record (orchestrator): code commit 834f75b (main, pushed to GitHub in e38d3d7 at 13:39 UTC); docs/research/2026-12-04-cdse-overlap.py sha256 2bcbf24474dd4e62165b253e16d22e7041f86c80ba7a6f9b688a12eef3e3e450 (the plan text gives a different leading digest by mistake; this value is shasum -a 256 of the committed file, equal to main). Both staging roots absent before the run; /Volumes/External 336 GiB free; scratch/cdse-cache links to /Volumes/External/swan-wetland-change/cdse-cache. Runs 1 (backfill, c1) and 2 (backfill-cdse --keep-downloads, keys exported inline in a subshell, never printed) started in parallel at about 13:45 UTC from the st-59c8 worktree, logs scratch/overlap-c1.log and scratch/overlap-cdse.log, times and exits in scratch/overlap-runs.txt.
- 2026-12-04T16:06:31.711Z: 2026-12-05 orchestrator: CDSE run 1 (run id 20261204T134158Z, 13:41:52Z to 16:05:21Z) exited 2: discovered 96, processed 86, failed 10, rejected 48, stopped_by null. The 10 failures are the last 10 items in order (from S2B_MSIL2A_20230220T021349_N0510_R060_T50HMK_20240814T052117 on). Each failed because scratch/cdse-cache, a symlink to /Volumes/External/swan-wetland-change/cdse-cache, stopped resolving: the external USB drive is no longer attached to lux (diskutil list external shows only the Time Machine image). This is a local storage stop, not a content result. The 86 kept downloads are on that drive, and run 3 reads them through --cdse-cache, so the drive has to be reconnected before run 3. Plan once it is back: check each kept file against downloads-20261204T134158Z.json (exFAT, removed mid-write), rerun backfill-cdse once on the same root under the one-rerun rule for a stopped run, record both runs in the report, then run 3. The c1 run (bej864gy6) is unaffected and still running (46 observation files at 16:05Z).
- 2026-12-04T18:24:13.102Z: 2026-12-05 orchestrator: c1 run (run id 20261204T134151Z, 13:41:49Z to 18:23:56Z) exited 0: discovered 95, processed 95, failed 0, skipped_filter 15, 0 ERROR lines in scratch/overlap-c1.log. At 18:24Z the external drive is still not attached, so verification of the kept CDSE downloads, the CDSE rerun and run 3 cannot start.
- 2026-12-05T03:12:17.072Z: 2026-12-05 Jarrod replied "reconnected external drive continue". Read as option (a): the earlier reply said the drive loss would count as a stopped run under the one-rerun rule unless he objected before the rerun, and he did not. /Volumes/External is mounted again (exFAT, 305 GiB free) with 87 item folders (31 GB) in the cache. Next: check every kept file in downloads-20261204T134158Z.json for size and sha3-256 (record in scratch/cache-check-run1.txt), rerun backfill-cdse once on the same root, record both runs, then run 3.

## Implementation Plan

# st-59c8 plan: run the CDSE overlap test, record the result

Verified in /Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-59c8 (HEAD 834f75b = main):
- The script `docs/research/2026-12-04-cdse-overlap.py` exists (sha256 2bfa388beb4bdeed260b1e27ee3bb8ab56b20f013b35470da9f8814df7118c2b). It takes `--c1-root --cdse-root --cdse-cache --out-csv --out-json` (all required) plus optional `--config`/`--cdse-config`. Exit 0 whenever both files are written. Decision is pass, fail or inconclusive.
- LEARNINGS.md ends with `## Pre-registered rules (CDSE overlap, 2026-12-04)` and `### Amendment (2026-12-04): minimum-sample floor`. Floor: fewer than 30 matched rows or fewer than 10 matched acquisitions gives inconclusive.
- ADR 0018 `docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md` has a Status line `Status: Proposed 2026-12-04. Amends 0001.` and an Evidence section ending "The overlap result will be recorded here after the decision run."
- `config/cdse-overlap.toml` has `cache_dir = "scratch/cdse-cache"` (relative to cwd, so run from the worktree root). `scratch/` is gitignored and does not exist yet. `data/external` is already symlinked in the worktree.
- `backfill` and `backfill-cdse` flags match the story (checked with --help). Manifests: `runs/<run id>.json` in each root, plus `cdse/downloads-<run id>.json` in the CDSE root (per-file `verified` booleans and a `stopped_by` field). Ledger parts are under `ledger/year=<Y>/`.
- `data/SOURCES.md` already has rows for derived research outputs (for example the 2026-11-06 ramsar-12-confirm CSV and the issue-2 repro JSONs), so the table convention calls for a row for the overlap CSV. Add one in the same commit.

## A. Orchestrator-only run steps (build agents never run these)

All from the worktree root. Pre-run checks:
1. `test -d /Volumes/External && touch /Volumes/External/.w && rm /Volumes/External/.w`; `df -h /Volumes/External` shows at least 60 GiB free; internal volume has room for the staging roots (small).
2. `mkdir -p /Volumes/External/swan-wetland-change/cdse-cache && mkdir -p scratch && ln -s /Volumes/External/swan-wetland-change/cdse-cache scratch/cdse-cache` (skip if the link exists). Confirm `ls -ld scratch/cdse-cache` is a symlink.
3. `mkdir -p /Users/jarrodbaker/Documents/swan-wetland-change-data/staging` and confirm `overlap-c1` and `overlap-cdse` do not exist yet (a rerun after a network stop gets a fresh run id on the same root and is recorded in the report).
4. `git status --short` clean apart from the board file; `git rev-parse HEAD` recorded as the code commit; `sha256sum docs/research/2026-12-04-cdse-overlap.py` equals 2bfa388b...e450; `data/external` resolves.

Run 1 (background, c1, no keys needed):
`uv run wetland-change backfill --start 2022-12-01 --end 2023-02-28 --output-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1 > scratch/overlap-c1.log 2>&1`
(scratch/ is gitignored; the manifest JSON goes to stdout, so the log holds it.)

Run 2 (background, after run 1 or in parallel; keys inline, never printed or logged):
`env -u AWS_PROFILE -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN CDSE_S3_ACCESS_KEY="$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)" CDSE_S3_SECRET_KEY="$(op item get swan-wetland --vault luminosity --fields label=password --reveal)" uv run wetland-change backfill-cdse --start 2022-12-01 --end 2023-02-28 --cdse-config config/cdse-overlap.toml --keep-downloads --output-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse > scratch/overlap-cdse.log 2>&1`
Exit 0 expected; exit 2 means a scene failed, exit 3 means eodata 401/403. Do not retry on a content failure; one rerun is allowed only for a network stop, and both runs are then recorded in the report.

Post-run checks: each root has `runs/*.json`; the CDSE root's `cdse/downloads-*.json` has `stopped_by` null and every `items[].files[].verified` true (check with `uv run python -I -c ...` reading the file). Item counts expected near c1 95, CDSE 96.

Run 3 (comparison, once):
`uv run python -I docs/research/2026-12-04-cdse-overlap.py --c1-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1 --cdse-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse --cdse-cache scratch/cdse-cache --out-csv docs/research/2026-12-04-cdse-overlap.csv --out-json docs/research/2026-12-04-cdse-overlap.json | tee scratch/overlap-summary.txt`
(If the date has rolled past 2026-12-04 UTC, use the actual run date everywhere below in place of 2026-12-04; the script file name stays.) Record the commands, run ids, exit codes and the summary line for the report.

## B. Build tasks (after A, batch 1, all independent files)

1. Report `docs/research/2026-12-04-cdse-overlap.md`: commands, code commit and script sha256, item counts per source and tile (from the two run manifests and ledgers), matched acquisitions and rows (and rows excluded by valid_fraction and min_clear_pixels), floor counts, O1 to O3 values against 0.98, 0.95 and 0.02, the decision, the reported-only breakdowns (per layer, per tile, SCL class 6 agreement, valid_fraction differences, one-sided rows and acquisitions), source and operation CRS EPSG:32750, units. All numbers read from the committed JSON, none recomputed by hand. Flat prose, no em dashes.
2. LEARNINGS.md: append only a `## Results (CDSE overlap, 2026-12-04)` section stating each rule's value, the floor counts and the decision. ADR 0018: append the numbers, report path and script sha256 to Evidence; Status line unchanged; on fail or inconclusive add that nothing merges and the README limitation stands (inconclusive adds that rerun is Jarrod's decision).
3. `data/SOURCES.md`: add one table row for `docs/research/2026-12-04-cdse-overlap.csv` (derived from Earth Search c1 and CDSE eodata via the two staging roots and the code commit), with the CSV sha256.

## C. Orchestrator close-out

- Acceptance checks: `git diff $(git merge-base HEAD main) HEAD -- docs/research/*-cdse-overlap.py LEARNINGS.md` shows no script change and only added LEARNINGS lines including the heading; JSON holds O1, O2, O3 and `decision`; ADR status still starts `Status: Proposed`.
- Four gates, one per line, each exit 0: ruff check, ruff format --check, mypy, pytest -q (test_sources.py checks SOURCES.md host and checksum rows).
- Commit (report, csv, json, LEARNINGS.md, ADR, SOURCES.md). Then delete the cache: `rm -rf /Volumes/External/swan-wetland-change/cdse-cache && rm scratch/cdse-cache`. Confirm `ls scratch/cdse-cache` fails. Staging roots stay.
