---
id: st-7714
title: Add the backfill-cdse command
type: feature
epic: st-3d0f
priority: P1
complexity: hard
depends_on: [st-a33f, st-f80f]
touches: [src/wetland_change/cli.py, src/wetland_change/sources/cdse/backfill.py, tests/cdse_backfill_support.py, tests/test_cdse_backfill.py, tests/test_cli.py, tests/test_cli_backfill_cdse.py]
exclusive: false
created: 2026-11-17
updated: 2026-12-04
---
## Description

Add the `wetland-change backfill-cdse` command that ties the CDSE search, downloader and adapter (sources/cdse/, from the two producer stories) to the unchanged `process_scene`, writing staged observations, ledger parts and a manifest into a local root. ADR 0018 and the epic hold the context.

Signature: `wetland-change backfill-cdse --start YYYY-MM-DD --end YYYY-MM-DD --output-root DIR [--config config/pipeline.toml] [--cdse-config config/cdse-backfill.toml] [--keep-downloads] [--now ISO]`. Add the command to `src/wetland_change/cli.py` and keep its logic in `src/wetland_change/sources/cdse/backfill.py`.

- Refuse an `--output-root` that has a URL scheme (`s3://` or any other) or is not a local directory path: the staged rows reach the store only through the merge story. Refuse before any network call when either `CDSE_S3_ACCESS_KEY` or `CDSE_S3_SECRET_KEY` is missing, naming both and the 1Password item, never a value.
- Per admitted item, in sensing order: skip it if the staging ledger already holds its (item_id, updated); download; build the `SceneItem`; process it through `_process_one` in `src/wetland_change/pipeline.py` (import it; do not edit pipeline.py) with `run_kind` backfill, a plain `RasterioReader()`, a local `OutputStore`, `wo_lookup=None` (so `dea_wo_agreement` stays null, ADR 0009) and the operation EPSG from config; then delete the product's cache folder unless `--keep-downloads`. Items the search refuses become rejected ledger rows with their reason, as `backfill_once` records rejections.
- An auth error (401 or 403) stops the run at once and still writes the ledger part and manifest for what finished. Guard failures inside `process_scene` (scaling, EPSG, grid) give a failed ledger row as for c1. Exit code 2 when any scene failed, as `backfill` does.
- Write one run manifest (`write_manifest`) and a download manifest `<output-root>/cdse/downloads-<run_id>.json` holding the CDSE config sha256, the code commit, and the per-file records from the downloader (asset key, s3 href, size, checksum, algorithm, verified).
- Observation files land at `observations/year=<Y>/tile=<T>/obs_<item_id>.parquet` with the unchanged schema and footers (provenance, Copernicus notice for the rows' years). The ledger `collection` column reads `sentinel-2-l2a`.

End-to-end test, offline: write synthetic JP2 band and SCL files with rasterio's JP2OpenJPEG driver and a small MTD_MSIL2A.xml with BOA_QUANTIFICATION_VALUE 10000 and BOA_ADD_OFFSET -1000, feed a fake CDSE search result built from the committed `tests/fixtures/cdse/` item (hrefs pointed at the synthetic files through a stub S3 client), and run the command with typer's `CliRunner` into `tmp_path`.

## Acceptance Criteria

- [ ] The end-to-end test runs `backfill-cdse` into `tmp_path` and asserts: one observation file at `observations/year=2022/tile=<T>/obs_<item_id>.parquet`, ledger rows with `collection == "sentinel-2-l2a"` and status succeeded, `dea_wo_agreement` null in every observation row, one run manifest, one `cdse/downloads-<run_id>.json` with `verified` true for every file, and the cache folder deleted.
- [ ] A rerun of the same command into the same root processes nothing new (ledger unchanged, test).
- [ ] With `--keep-downloads` the cache folder remains (test).
- [ ] A synthetic XML with BOA_ADD_OFFSET -2000 gives a failed ledger row from `check_band_scaling` and exit code 2 (test).
- [ ] `--output-root s3://bucket/x` and a missing `CDSE_S3_ACCESS_KEY` each exit non-zero before any search or download call (tests assert the stubs were not called).
- [ ] A stubbed 403 on the second item stops the run and leaves a manifest and ledger part for the first item (test).
- [ ] `uv run wetland-change backfill-cdse --help` lists all options above.
- [ ] `git diff --stat $(git merge-base HEAD main) HEAD -- src/wetland_change/catalogue src/wetland_change/config.py src/wetland_change/pipeline.py src/wetland_change/raster src/wetland_change/verify config/pipeline.toml .github` prints nothing.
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

- 2026-12-04T08:25:09.056Z: 2026-12-04 orchestrator: (1) Both producers are merged on main: sources/cdse/settings.py, adapter.py (scene_from_cdse_item), scope.py (discover_cdse, evaluate_scope, clip_window, RefusalReason) from st-a33f, and sources/cdse/download.py (credentials_from_env, make_client, download_item, DownloadRecord.as_manifest, CdseAuthError, CdseCredentialsError, CdseVerificationError) from st-f80f. Reuse them by import; do not re-implement. Every CDSE checksum, product_metadata included, is a verified sha3-256 digest. (2) The merged overlap script docs/research/2026-12-04-cdse-overlap.py (st-7219) is a downstream consumer and must keep working unchanged: it reads the CDSE staging root's ledger, takes source_item as the CDSE STAC item JSON (entry_for stores json.dumps(scene.raw), so scene.raw must be the unmodified CDSE item dict), keys it with cdse_key, rebuilds the scene with scene_from_cdse_item over <cdse-cache>/<item id>/<last href segment> (the layout download_item writes; --keep-downloads must leave it), checks the ledger collection is sentinel-2-l2a, and reads observation rows by item_id via read_observations. Add a test that the ledger source_item of a backfill-cdse row round-trips through cdse_key and scene_from_cdse_item. (3) The tests are offline: stub the CDSE STAC search and the S3 client; no live run of backfill-cdse in this story, and no credentials needed in tests (set dummy env values with monkeypatch). (4) If rasterio's JP2OpenJPEG driver cannot write in this environment, report that rather than switching format silently.

## Implementation Plan

## st-7714 plan: `wetland-change backfill-cdse`

Worktree: `/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-7714` (branch `story/st-7714`, clean, baseline `uv run pytest -q` exits 0).

### Checked against the code (2026-12-04)
- Both producers are on the branch: `src/wetland_change/sources/cdse/{settings,adapter,scope,download}.py`. Search and scope come from `scope.search_cdse`, `scope.search_c1`, `scope.evaluate_scope` and `scope.clip_window`. `discover_cdse` only composes these three, and its `ScopeResult` drops the raw items, so a refusal's `updated` would be lost (rerun dedupe needs it). Downloads use `download.download_item`, `credentials_from_env`, `make_client`, `CdseAuthError`, `DownloadRecord.as_manifest` and `_unsafe_name`. Scenes come from `adapter.scene_from_cdse_item` and `CdseItemError`. Processing uses `pipeline._process_one`, `_tally` and `_refuse_reused_run_id`, all imported. Ledger and manifest code is reused unchanged.
- JP2 writing works here. rasterio 1.5.2 with GDAL 3.12.2 has JP2OpenJPEG, and it writes losslessly with `QUALITY="100", REVERSIBLE="YES"`. `RasterioReader` reads the local JP2 grid as EPSG:32750. A scratch prototype ran the full chain: synthetic JP2 and XML, stub S3, `download_item`, `scene_from_cdse_item`, then `_process_one` into a local `OutputStore`. Every case behaved as required:
  - The observation file was written at `observations/year=2022/tile=50HMK/obs_<id>.parquet` with every footer key and `copernicus_notice` years `[2022]`.
  - `dea_wo_agreement` was null.
  - A rerun wrote no new rows.
  - A 403 on the second item stopped the run cleanly.
  - BOA_ADD_OFFSET -2000 gave a failed row reading `ScalingMismatch: green: raster:bands offset -0.1 != -2000.0/10000.0`.
- Synthetic raster placement: origin (450000, 6460000) in EPSG:32750 sits on the 20 m lattice. A polygon box (450100, 6459500, 450500, 6459900) falls inside the footprint of the `cdse_50hmk_20220225_new` fixture.
- The overlap script `docs/research/2026-12-04-cdse-overlap.py` reads the following, and this design keeps every one:
  - `source_item` as the raw CDSE item: `scene.raw` is the item exactly as the search returned it.
  - The `collection == sentinel-2-l2a` check.
  - The cache layout `<cache>/<id>/<href last segment>`, which is the layout `download_item` writes.
  - Observations, through `read_observations`.
- `tests/test_sources.py` fails on any URL host in `src/` that is not in `data/SOURCES.md`, and on any file under `tests/fixtures/` whose sha256 is not listed there. So the new code must not contain URL hosts, and the tests must generate all synthetic data in `tmp_path` and add no fixture files. No dataset is read, so `data/SOURCES.md` does not change. README is story st-782f's.

### Design decisions (the spec leaves these open)
1. **Skip rule:** "the ledger already holds its (item_id, updated)" means the item is in `seen_keys(ledger) | exhausted_keys(ledger)`. That is, it succeeded, or it failed MAX_ATTEMPTS times. This is the same rule `backfill_once` uses, so a failure under the cap is retried on rerun.
2. **Rejection dedupe:** a refusal becomes `rejected_entry(id, f"{reason.value}: {detail}", updated=<item updated>, run_kind="backfill")` and is written as ledger part 0. It is not written again when `(id, updated, reason)` is already in `rejected_keys(ledger)`. This is what keeps a rerun from changing the ledger.
3. **Download and adapter failures:** any non-auth exception from `download_item`, or a `CdseItemError` from the adapter, gives a failed ledger row. The row is built from the raw item (collection `sentinel-2-l2a`, attempts counted, error `Type: message`). Failures inside `process_scene` go through `_process_one` as for c1.
4. **Auth stop:** `CdseAuthError` (HTTP 401 or 403) breaks the loop at once and writes no row for that item. The run manifest, the ledger parts written so far, and the downloads manifest (with `stopped_by` set) are still written. The CLI exits 3.
5. **Exit codes:** any failed scene exits 2. A refusal before any network call exits non-zero: `BadParameter` (2) for the output root, dates or config, and 1 for missing credentials.
6. **Clients:** the c1 client is opened only when `exclude_c1_held` is set. The overlap config skips Earth Search entirely.
7. **No compaction, scoring or catalogue.** The merge story runs `compact-ledger`, `score` and `build-catalogue`.
8. **Run manifest:**

   | Field | Value |
   |---|---|
   | `kind` | `backfill` |
   | `endpoint` | CDSE STAC endpoint |
   | `collection` | `sentinel-2-l2a` |
   | `datetime_start`, `datetime_end` | the clipped window |
   | `config_sha256` | sha256 of the pipeline TOML |

   The downloads manifest is `cdse/downloads-<run_id>.json` and holds:
   - `cdse_config_sha256` and `git_commit`
   - endpoints, window, `keep_downloads`, `cache_dir`, `stopped_by`
   - `items: [{item_id, files: [DownloadRecord.as_manifest()]}]`

### Steps
1. **Batch 1, T1:** `src/wetland_change/sources/cdse/backfill.py`, with `local_output_root`, `OutputRootError`, `downloads_manifest_path`, `CdseBackfillResult` and `backfill_cdse_once`. Shared helpers go in `tests/cdse_backfill_support.py`: JP2 writer, XML, item builder, `StubS3`, polygon, config writer. Library tests go in `tests/test_cdse_backfill.py`. Each test proves one thing:
   - URL and file roots are refused, and a missing or existing directory is accepted.
   - Staged outputs land correctly, with the ledger, manifest, downloads manifest and cache deletion as specified.
   - A rerun writes nothing.
   - `keep_downloads` leaves the cache layout, and `source_item` round-trips through `cdse_key`, `scene_from_cdse_item` and the overlap script's `cdse_scene` and `read_side`.
   - XML offset -2000 gives a failed row.
   - 401 or 403 on the second item stops the run.
   - Refusals are logged once.
   - A checksum mismatch gives a failed row, and a rerun then succeeds.
   - A reused run id is refused before any search.
   - The c1 search is skipped when `exclude_c1_held` is false.
2. **Batch 2, T2:** the `backfill-cdse` command in `src/wetland_change/cli.py`, tested through `CliRunner` in `tests/test_cli_backfill_cdse.py`. Each test proves one thing:
   - `--help` lists all seven options.
   - The AC end-to-end run into `tmp_path` produces the specified outputs, and a rerun leaves the ledger unchanged.
   - `--keep-downloads` keeps the cache folder.
   - XML offset -2000 gives exit 2.
   - A 403 gives exit 3 and leaves the manifest and ledger part.
   - An `s3://` or `file://` root, or a missing access or secret key, exits non-zero before `open_client`, `make_client` or `_load` is called, and no secret is printed.
   - The same `--now` twice is refused.

   T2 also adds `backfill-cdse` to the command lists in `tests/test_cli.py`.
3. **Verify:**
   - The four gates, one per line.
   - `uv run wetland-change backfill-cdse --help`.
   - `git diff --stat $(git merge-base HEAD main) HEAD -- src/wetland_change/catalogue src/wetland_change/config.py src/wetland_change/pipeline.py src/wetland_change/raster src/wetland_change/verify config/pipeline.toml .github` (and `stats.py`, `mask.py`, `scripts/fetch_aoi.py`) prints nothing.
