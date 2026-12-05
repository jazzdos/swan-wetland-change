---
id: st-4048
title: Run the staged 2022 CDSE backfill and gap-row checks
type: spike
epic: st-3d0f
priority: P1
depends_on: [st-59c8, st-ef8c]
touches: [data/SOURCES.md, docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md, docs/research/2026-12-05-cdse-gap-checks-ndvi.csv, docs/research/2026-12-05-cdse-gap-checks-waterbodies.csv, docs/research/2026-12-05-cdse-gap-checks.json, docs/research/2026-12-05-cdse-gap-run.md, docs/research/2026-12-05-cdse-staging-check.py, stories/st-4048-run-the-staged-2022-cdse-backfill-and-ga.md, stories/st-894f-record-the-real-finish-time-in-run-manif.md]
exclusive: false
gates: [test]
created: 2026-11-17
updated: 2026-12-05
---
## Description

Run the staged CDSE backfill of the 2022 gap and the reported gap-row checks. Start only if ADR 0018's Evidence section and LEARNINGS.md `## Results (CDSE overlap, ...)` record an overall pass; if they record a fail, park this story asking Jarrod whether to cancel the rest of the epic.

Measured scope (epic): about 185 acquisitions, about 76 GB downloaded and deleted per product, a few hours. The CDSE S3 quota for this account has not been checked: watch for HTTP 429 or quota errors, and on a quota stop park with the counts reached instead of retrying in a loop.

1. With the CDSE keys loaded: `uv run wetland-change backfill-cdse --start 2022-01-01 --end 2022-11-30 --output-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/cdse-2022` (background). Rerun the same command after an interruption; it skips finished items.
2. Run the committed `docs/research/*-cdse-gap-checks.py` on that root, writing `docs/research/<today>-cdse-gap-checks.csv` and `.json`.
3. Write `docs/research/<today>-cdse-gap-run.md`: commands, code commit, admitted, succeeded, failed and rejected counts (rejections by reason, all per tile), bytes downloaded, wall time, and the gap-check counts.
4. Add the counts and the report path to ADR 0018's Evidence section; status unchanged.

## Acceptance Criteria

- [ ] The staging root holds observations for 2022 only, one or more ledger parts, a run manifest per run, and download manifests whose files are all verified (a short `-I` Python check over the root, quoted in the report).
- [ ] The report's succeeded count plus failed count equals the admitted count, and it lists every failed item with its error.
- [ ] `docs/research/<today>-cdse-gap-run.md` and the gap-check CSV and JSON are committed, and ADR 0018's Evidence section names the report.
- [ ] The cache directory the run used (`cache_dir` in `config/cdse-backfill.toml`, relative to the worktree) holds no product folder.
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

- 2026-12-04T09:32:51.473Z: 2026-12-04 orchestrator (st-6936 re-measure, STAC metadata only, AOI as discover computes it): the gap fill is 214 acquisitions, not about 185 (50HLJ 25, 50HLK 33, 50HMJ 55, 50HMK 32, 50JLL 34, 50JML 35; 29 are relative-orbit-17 passes on 50HMJ and 50HMK). At about 412 MB and 31 s per scene that is about 88 GB downloaded and deleted per product, about 1.8 hours sequentially. ADR 0018 Context and Limits carry the corrected figures.
- 2026-12-04T11:35:40.506Z: 2026-12-04 orchestrator (st-ef8c merged): run the gap checks with `--download` (and the CDSE keys loaded as for backfill-cdse), because the gap backfill deletes each product after processing and the NDVI comparison needs the CDSE pixels. Without `--download` every NDVI row is a skip "CDSE files not in the download cache". The script fetches each uncached product with the merged downloader and deletes it after that scene unless `--keep-downloads`; missing keys exit 1 before any network call, an eodata 401 or 403 exits 3 after writing the outputs. --out-csv X.csv writes X-waterbodies.csv and X-ndvi.csv; see the script docstring for the command line.
- 2026-12-05T08:55:40.067Z: 2026-12-05 orchestrator: (1) Start condition met. st-59c8 merged (fbf61c4) with LEARNINGS.md '## Results (CDSE overlap, 2026-12-05)' and ADR 0018 Evidence recording an overall pass: 11700 matched rows from 95 acquisitions, O1 0.9915, O2 0.9714, O3 0.0023. ADR 0018 stays Proposed. The staging root is local, so acceptance is not needed for this story; nothing enters the output store. (2) Who runs what, as in st-59c8: the orchestrator runs the backfill and the gap-check script itself, in background shells from the st-4048 worktree, with the CDSE keys loaded inline in a subshell and never printed. Build agents never load keys, never run backfill-cdse or the gap-check script, and never write the staging roots. Build-flow writes only the report, the ADR 0018 Evidence entry and any data/SOURCES.md row, from the run outputs. The plan text must list the exact commands with flags checked against --help (backfill-cdse; docs/research/2026-12-04-cdse-gap-checks.py, including its --download and --keep-downloads options and its exit codes 1 for missing keys and 3 for eodata refusal), the pre-run checks, and the post-run checks. (3) Lessons from st-59c8: the backfill-cdse CDSE run took 2 h 24 min for 96 items, so 214 acquisitions (st-6936 re-measure) is about 5 to 6 hours. The run is network-bound. The external USB drive dropped part way through st-59c8; this run deletes each product after processing, so the cache can stay on the internal disk (35 GiB free) unless the plan finds a larger peak. Check cache_dir in config/cdse-backfill.toml and its free space before the run. The c1 overlap run took 4 h 42 min because it reads remote COGs. (4) data/external must be symlinked into the worktree. Run Python that reads downloaded files with -I. Output dates use the UTC date on which each output is written. (5) A rerun after an interruption is allowed by the story itself (it skips finished items); record every run in the report.
- 2026-12-05T12:33:22.452Z: backfill-1 finished: start 2026-12-05T08:58:36Z, end 2026-12-05T12:32:30Z, exit 0, run 20261205T085838Z at commit 8ed45ac. discovered 214, processed 214, failed 0, exhausted 0, rejected 328 (cloud 297, outside AOI 29, held by c1 1, superseded duplicate 1); log has no WARNING or ERROR lines. 215 ledger parts, 214 observation files; staging root 59M. scratch/cdse-cache empty after the run. Gap checks launched 2026-12-05T12:33Z with --download, outputs docs/research/2026-12-05-cdse-gap-checks.{csv stem,json}.
- 2026-12-05T17:09:37.229Z: gapcheck finished: start 2026-12-05T12:33:07Z, end 2026-12-05T17:09:22Z, exit 0. stdout: waterbodies 61 compared (47 within, 14 outside), 61468 skipped; ndvi 26972 compared (14554 within, 12418 outside), 35923 skipped; downloaded 214, deleted 214. Outputs docs/research/2026-12-05-cdse-gap-checks-{waterbodies,ndvi}.csv and .json (written 2026-12-05 UTC). scratch/cdse-cache empty after the run.
- 2026-12-05T17:26:34.343Z: build-flow done (wf_bf21f0dd-792): report docs/research/2026-12-05-cdse-gap-run.md, ADR 0018 Evidence 'Gap run, 2026-12-05.' paragraph, data/SOURCES.md row; staging check exit 0 (214 obs files, 62895 rows, 215 ledger parts, 1 run and 1 downloads manifest, 1284 files all verified, 79450128427 bytes); verification passed.

## Implementation Plan

# st-4048 plan: run the staged 2022 CDSE backfill and gap-row checks

Worktree: `/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-4048` (branch story/st-4048, HEAD 8ed45ac at planning time). Everything below was checked against the worktree on 2026-12-05.

## Verified facts

- Start condition holds: ADR 0018 Evidence (`docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md`, "Overlap result, decision run of 2026-12-05") and `docs/research/2026-12-05-cdse-overlap.md` record an overall pass (11700 matched rows, 95 acquisitions, O1 0.9915, O2 0.9714, O3 0.0023). ADR status stays Proposed.
- `data/external` is absent in the worktree; the main checkout has `dbca_010_ramsar_sites.geojson` and `dea_waterbodies_v3_swan.geojson`. A symlink is needed before either command (both load the AOI).
- `config/cdse-backfill.toml`: `cache_dir = "scratch/cdse-cache"`, relative to the worktree. `scratch/` does not exist in the worktree and is git-ignored, so the cache lands on the internal disk (29 GiB free now, `/System/Volumes/Data`). Peak use is one product (about 412 MB) at a time because `backfill-cdse` deletes each product folder after processing (no `--keep-downloads`) and the gap-check script deletes each folder it downloaded. `exclude_c1_held = true`, so c1-held items are rejected with reason "held by c1".
- `backfill-cdse` options (from `--help`): `--start`, `--end`, `--output-root` (local path only, URL refused), `--config`, `--cdse-config`, `--keep-downloads`, `--now`. Exit codes: 0 ok, 1 bad output root or missing keys, 2 a scene failed, 3 eodata refused access (HTTP 401/403, run stopped early). Stdout is the run manifest JSON, logs go to stderr. Each run writes `runs/<run_id>.json`, `cdse/downloads-<run_id>.json`, `ledger/year=2026/ledger_<run_id>_<part>.parquet` (one part per item) and `observations/year=2022/tile=<T>/obs_<item>.parquet`. Failed items are retried on rerun (only seen and exhausted items are skipped).
- `docs/research/2026-12-04-cdse-gap-checks.py` options: `--staging-root`, `--out-csv`, `--out-json` (required), `--cdse-cache`, `--download`, `--keep-downloads`, `--config`, `--cdse-config`. `--out-csv X.csv` writes `X-waterbodies.csv` and `X-ndvi.csv` (no `X.csv`). Exit codes: 0 outputs written, 1 `--download` with a key variable missing (before any network call), 3 eodata refused (outputs still written). Last stdout line: `waterbodies: N compared (..), .. skipped; ndvi: ...; downloaded D, deleted E`. The JSON has `downloads.{enabled,keep_downloads,downloaded,deleted,refused}`, `waterbodies.total` and `ndvi.total` (keys compared, within_tolerance, outside_tolerance, skipped), `per_tile` and `per_lake` breakdowns. It does not record bytes.
- Ledger columns: item_id, tile, status (succeeded, failed, rejected), attempts, error (rejected rows carry `<reason>: <detail>`; failed rows carry `<ExceptionType>: <message>`), run_id, processed_at, n_rows, observation_path. Observation columns include `item_id`, `datetime`, `tile`.
- `data/SOURCES.md` already has the CDSE eodata download row (line 24) and the overlap output row (line 25). The gap-check outputs need one new derived-output row in the commit that adds them.
- The epic's shared constraints hold for this story because it changes only `docs/research/**`, `docs/decisions/**` and `data/SOURCES.md`. No file under `src/`, `config/`, `scripts/` or `.github/` changes. Never read or write the output store or any `verification-*.md` other than the two permitted ones.

## Who does what

The orchestrator runs steps 1 to 4 itself, in background shells from the worktree, with the CDSE keys loaded inline in a subshell and never printed. Build agents never load keys, never run `backfill-cdse` or the gap-check script, and never write any staging root. Build-flow (steps 5 to 8) runs only after step 4 finishes and writes only the check script output, the report, the ADR Evidence entry, the `data/SOURCES.md` row and the committed gap-check outputs. All dates `<D>` below mean the UTC date on which that output is written (`date -u +%F`).

## Orchestrator steps (not build tasks)

1. Pre-run checks, from the worktree:
   - `ln -s /Users/jarrodbaker/Documents/swan-wetland-change/data/external data/external` (never commit it; `data/*` is ignored).
   - `git status --short` is clean apart from the story file, and `git rev-parse HEAD` is recorded as the code commit (the run manifests record `git_commit`). Do not commit between runs, or note every commit.
   - `df -h .` shows at least 10 GiB free; `ls scratch/cdse-cache` is absent or empty; `ls /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/cdse-2022` is absent or holds only earlier runs of this story.
   - `mkdir -p scratch/runs`.
   - Keys are readable without printing: `[ -n "$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)" ] && echo access-key-ok`, and the same for `password`.
2. Backfill, background, repeat the identical command after any interruption (N = 1, 2, ...):
   ```
   ( unset AWS_PROFILE AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_DEFAULT_REGION AWS_REGION
     CDSE_S3_ACCESS_KEY=$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)
     CDSE_S3_SECRET_KEY=$(op item get swan-wetland --vault luminosity --fields label=password --reveal)
     export CDSE_S3_ACCESS_KEY CDSE_S3_SECRET_KEY
     date -u +%FT%TZ > scratch/runs/backfill-N.start
     uv run wetland-change backfill-cdse --start 2022-01-01 --end 2022-11-30 --output-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/cdse-2022 > scratch/runs/backfill-N.json 2> scratch/runs/backfill-N.log
     echo $? > scratch/runs/backfill-N.exit
     date -u +%FT%TZ > scratch/runs/backfill-N.end )
   ```
   Expected: about 214 admitted items, 5 to 6 hours, about 88 GB transferred and deleted. Watch `scratch/runs/backfill-N.log` for `429`, `SlowDown`, `quota` or `refused access`. On exit 3, a 429 or any quota error, stop and park the story with the counts reached (read from the run manifest and ledger); do not loop retries. On exit 2, inspect the failed items' errors; rerun once if the cause looks transient (network, disk), and record every run. Exit 0 or a final exit 2 with reruns exhausted both go to step 3.
3. Gap checks, background, after the last backfill run (same key loading and unsets; `-I` is required):
   ```
   ( ...same unsets and key loading...
     date -u +%FT%TZ > scratch/runs/gapcheck.start
     uv run python -I docs/research/2026-12-04-cdse-gap-checks.py --staging-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/cdse-2022 --out-csv docs/research/<D>-cdse-gap-checks.csv --out-json docs/research/<D>-cdse-gap-checks.json --download > scratch/runs/gapcheck.out 2> scratch/runs/gapcheck.log
     echo $? > scratch/runs/gapcheck.exit
     date -u +%FT%TZ > scratch/runs/gapcheck.end )
   ```
   `<D>` is the UTC date on which the outputs are written; if the run crosses midnight UTC, rename the three outputs to the date of the write, or use the date at start and state both in the report. Exit 1 (keys missing) means fix key loading and rerun; exit 3 means eodata refused, outputs are written but NDVI rows after the refusal are skips: park with the counts. Without `--keep-downloads` each downloaded product is deleted after its scene.
4. Post-run cache check: `find scratch/cdse-cache -mindepth 1 -maxdepth 1 | wc -l` must print 0 (AC 4). If any product folder remains, record its name and delete only folders the run created. Then hand to build-flow with the dated paths, the `scratch/runs/*` files and the two exit codes.

## Build tasks (sequential batches)

5. Batch 1, `scratch/staging-check.py` (untracked) and its output. A `-I` Python script over the staging root that prints, and exits 1 on any violation:
   - every `observations/year=*` directory is `year=2022` and every row's `datetime` is within 2022-01-01 to 2022-11-30 UTC (reads `datetime` and `item_id` only);
   - one or more `ledger/year=*/ledger_*.parquet` parts exist; latest ledger entry per item (by `processed_at`); counts of succeeded, failed, rejected; rejected counts by reason (the `error` text before the first colon) and by tile; each failed item with tile, attempts and full error;
   - one `runs/<run_id>.json` per run, with discovered, processed, failed, rejected, skipped_seen, started_at, finished_at and git_commit; each run manifest's `git_commit` equal;
   - every `cdse/downloads-*.json` has every file `verified` true, with file count and the sum of `size` in bytes and GB;
   - admitted = succeeded plus failed (latest entry per item); this must equal the first run's `discovered` when no new items appeared between runs, and the script prints both.
   Proves AC 1 and the AC 2 identity. The task saves stdout to `scratch/staging-check-<D>.txt`.
6. Batch 2a, report `docs/research/<D>-cdse-gap-run.md` (flat prose, no em dashes, sections: Result, Commands, Runs, Counts, Failed items, Rejections, Gap checks, Code and inputs, Staging check). It contains: every command line with start and end UTC times and exit code from `scratch/runs/*`; code commit; admitted, succeeded, failed and rejected counts, rejections by reason, all per tile; bytes downloaded (sum of verified file sizes across downloads manifests); wall time per run and total; the gap-check counts (waterbodies and NDVI: compared, within, outside, skipped, plus skip reasons by value from the CSVs; downloaded and deleted from the JSON; note that the gap-check download volume is not recorded in bytes and equals the products downloaded times the per-product size); the status sentence that succeeded plus failed equals admitted; every failed item with its error; the quoted `scratch/staging-check.py` source with its output; the cache check output (AC 4). It states that nothing entered the output store and that gap-check values are reported without a decision (acceptance is Jarrod's under ADR 0018).
7. Batch 2b (parallel with 2a, different files): ADR 0018 Evidence entry and `data/SOURCES.md` row. Add a paragraph to the Evidence section of `docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md` after the overlap paragraph with the admitted, succeeded, failed and rejected counts, the gap-check compared and outside-tolerance counts, and the report path; leave `Status: Proposed` untouched. Add one `data/SOURCES.md` row for the CDSE gap-check outputs (report, both CSVs, JSON, derived from CDSE eodata, DEA Waterbodies v3 and DEA NBART rows; licence as the rows it derives from; fetched `<D>`; sha256 of the three gap-check files; EPSG:32750; redistribute_public true to match those rows).
8. Close-out (kit:verify, then commit without asking, no push or merge): gates one per line, each exit 0: `uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q`. Commit the report, the two gap-check CSVs, the JSON, the ADR edit and the SOURCES row; confirm `git status` shows no `data/external` and no `scratch/`. Then kit:finish-branch.

## What each check proves

- Staging check script: AC 1 (2022-only observations, ledger parts, run manifest per run, all downloads verified) and AC 2 (succeeded plus failed equals admitted, every failure listed).
- `find scratch/cdse-cache` empty: AC 4 (no product left).
- Committed files list and ADR grep for the report name: AC 3.
- Four gates: AC 5 and that no source file was touched.
