---
id: st-ef8c
title: Add the 2022 gap-row check script
type: feature
epic: st-3d0f
priority: P2
depends_on: [st-a33f]
touches: [docs/research/2026-12-04-cdse-gap-checks.py, tests/test_cdse_gap_checks.py]
exclusive: false
created: 2026-11-17
updated: 2026-12-04
---
## Description

Write the script for the reported (not decision) checks on the staged 2022-01 to 2022-11 CDSE rows against two independent references, using the existing verify functions unchanged. ADR 0018 lists these checks as reported only.

Script `docs/research/<today>-cdse-gap-checks.py`, argparse options `--staging-root`, `--out-csv`, `--out-json`:

- DEA Waterbodies: for each staged observation row on a DEA Waterbodies polygon, the per-pass comparison of the row's wet share with the DEA Waterbodies wet percentage from the lake's CSV time series (`fetch_series` and `parse_timeseries` in `src/wetland_change/verify/waterbodies.py`), nearest DEA date within 3 days, tolerance 10 pp. Use the per-pass check verify already has if one fits; otherwise call its helpers and keep the tolerance and window as constants named after those in verify.
- NDVI: for each staged scene, the DEA NBART comparison through `find_nbart_item`, `dea_ndvi_median` and `ndvi_median_check` in `src/wetland_change/verify/ndvi.py`, as `ndvi_scene_check` runs it.
- Outputs: a CSV per comparison (scene, polygon, both values, difference, within tolerance or not, skip reason) and a JSON of counts per lake and per tile, with skips by reason.

Tests `tests/test_cdse_gap_checks.py`, loading the script by path, on a tiny staging root in `tmp_path` with the saved Waterbodies excerpt in `tests/fixtures/waterbodies/` and stubbed DEA calls (no network).

## Acceptance Criteria

- [ ] `ls docs/research/*-cdse-gap-checks.py` lists one script and `uv run python -I <script> --help` exits 0.
- [ ] Tests show a pass 2 days from a DEA observation is compared and one 4 days away is skipped with reason, and that differences of 10.0 pp and 10.1 pp fall inside and outside the tolerance.
- [ ] Tests show the NDVI path calls the verify functions (patched stubs record the calls) and records a skip when no NBART item is found.
- [ ] `git diff --stat $(git merge-base HEAD main) HEAD -- src/wetland_change/verify` prints nothing.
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

- 2026-12-04T10:54:14.313Z: 2026-12-04 orchestrator: (1) The staging root that backfill-cdse writes (st-7714, merged; src/wetland_change/sources/cdse/backfill.py) holds observations/year=<Y>/tile=<T>/obs_<item_id>.parquet with the unchanged observation schema, ledger parts with collection sentinel-2-l2a and source_item = json.dumps of the CDSE STAC item, runs/<run_id>.json and cdse/downloads-<run_id>.json. The merged overlap script docs/research/2026-12-04-cdse-overlap.py (st-7219) already reads a staging root (ledger, read_observations by item_id); follow its loading pattern and its argparse/CLI style, and load the new script in tests by path with importlib as tests/test_cdse_overlap.py does. tests/cdse_backfill_support.py has helpers for building a staged root offline. (2) Reuse verify by import, never edit it: src/wetland_change/verify/waterbodies.py (fetch_series, parse_timeseries, and any per-pass check and its window and tolerance constants) and src/wetland_change/verify/ndvi.py (find_nbart_item, dea_ndvi_median, ndvi_median_check, ndvi_scene_check). If verify already defines the 3-day window and 10 pp tolerance as constants, import them; otherwise define local constants named after verify's and say so in the docstring. Use verify's own inclusive or exclusive comparison so 10.0 pp is inside and 10.1 pp outside; build test values so float rounding cannot flip the boundary (for example wet shares 0.50 and 0.60 for 10.0 pp, or compare in exact percentage points the way verify does). (3) Tests are offline: stub fetch_series (or feed parse_timeseries the saved excerpt in tests/fixtures/waterbodies/) and patch the NDVI verify functions with recording stubs; no network, no DEA, no output store. (4) The script is a research script: it is not run against real staging data in this story (st-4048 runs it later), and it needs no data/SOURCES.md row because it adds no dataset; the DEA Waterbodies and NBART rows already exist. (5) Name the script docs/research/2026-12-04-cdse-gap-checks.py (today's date);  must exit 0, so the script must import only installed packages and the wetland_change package, not test helpers. (6) Kit code standards apply (scope.md, python/core.md; the edit hook requires reading them). Docs and docstrings flat prose, no em dashes. The build task must not commit and must never edit stories/.
- 2026-12-04T10:54:27.020Z: Correction to note (5): the shell dropped a code span. It reads: `uv run python -I docs/research/2026-12-04-cdse-gap-checks.py --help` must exit 0, so the script must import only installed packages and the wetland_change package, not test helpers. Also: verify/waterbodies.py has a LAKES dict (lake name to DEA Waterbodies UID) and a TIMESERIES_BASE; it has CHECK_NAME and SPEARMAN_CHECK_NAME but may have no per-pass check, in which case the story says to call its helpers with local constants named after verify's.

## Implementation Plan

## Findings from the worktree (verified)

- verify/waterbodies.py has NO public per-pass check. The per-pass logic is the private `_paired_passes(uid, polygon, rows, dea, *, cfg, min_valid_fraction)` returning `(checks, pipe_pairs, dea_pairs, n_unpaired)`. A row with no DEA date within `max_day_gap` yields NO Check (only `n_unpaired += 1`), so a story-required "skipped with reason" row must be synthesised by the script. Called with a ONE-row frame it applies verify's own rules (nearest DEA day, tie to earlier, coverage < FULL_COVERAGE skip, valid_fraction < min skip, non-finite skip, `measured <= tolerance_pp` inclusive, measured = abs(pipeline_wet - dea_wet) * 100) and the tile/day dedupe is a no-op. Reuse it by import (private helpers allowed by the epic). Also import `LAKES`, `_uid`, `fetch_series`, `parse_timeseries`, `OBSERVATION_COLUMNS`.
- verify's tolerance and window are not module constants; they are defaults of `WaterbodiesVerifyConfig` (config.py: `tolerance_pp=10.0`, `max_day_gap=3`) and `[verify.waterbodies]` in config/pipeline.toml. So the script defines local constants `TOLERANCE_PP = 10.0` and `MAX_DAY_GAP = 3` (named after those fields), builds `WaterbodiesVerifyConfig(tolerance_pp=..., max_day_gap=...)`, and refuses to run if `cfg.verify.waterbodies` differs (same pattern as the overlap script's min_clear_pixels guard). min_valid_fraction comes from `cfg.water.min_valid_fraction` (0.8), as verify/run.py passes it.
- verify/ndvi.py: `ndvi_scene_check(scene, stack, planned, inside, *, measured_median, nbart, reader, scene_grid, expected_epsg, min_pixels)` internally calls `dea_ndvi_median` via `ndvi_median_check`. verify/run.py `_verify_scene` is the reference call sequence: `find_nbart_item(scene, union_bbox_4326(polygons))`, `reader.open_grid(scene.bands["green"].href)`, per polygon `plan_window`, `read_stack`, `rasterise`, stored `ndvi_median` as `measured_median`, `expected_epsg=cfg.aoi.operation_epsg`, `min_pixels=cfg.verify.min_clear_pixels`, DEA reader `verify.wo.dea_reader()`. A Check with `measured is None` is a skip (reason in `detail["reason"]`); `passed False` with `measured None` is the "crs differs"/"grid differs" refusal and is recorded as a skip with that reason.
- The staged CDSE root (st-7714/st-7219 pattern): ledger via `read_ledger`/`latest_entries` (status succeeded, collection `sentinel-2-l2a`, `source_item` = JSON of the CDSE STAC item), rows via `wetland_change.outputs.geoparquet.read_observations(store)` (columns include polygon_id, aoi_layer, item_id, datetime, tile, scene_coverage, valid_fraction, water_ha_index, ndvi_median). The NDVI path needs CDSE pixels: build the scene with `scene_from_cdse_item(item, paths, settings)` over the local download cache `<cache>/<item id>/<asset file name>` (same as `cdse_local_paths` in docs/research/2026-12-04-cdse-overlap.py; that script has a digit-leading name, so copy the small helpers rather than import it). Hence the script takes, besides the three required options, optional `--cdse-cache` (default `settings.cache_dir`), `--config` (default config/pipeline.toml) and `--cdse-config` (default config/cdse-backfill.toml). A scene whose files are not cached is a recorded skip, not a crash.
- `--out-csv` is one option but the story asks for a CSV per comparison: write `<stem>-waterbodies.csv` and `<stem>-ndvi.csv` next to `--out-csv` (stem = path without suffix), and list both in the JSON `outputs` block. Document this in the docstring and `--help`.
- Constraints: nothing under src/wetland_change/verify/ (or the other epic-frozen paths) changes; no data/SOURCES.md row (no new dataset); script not run against real data; no commit; never edit stories/. `data/external` is untracked: symlink it from the main checkout only if a command needs the AOI (the tests here do not).

## Steps

1. Batch 1, task `gap-wb`: create `docs/research/2026-12-04-cdse-gap-checks.py` with module docstring, constants, staging-root reader, the DEA Waterbodies per-pass comparison, and `tests/test_cdse_gap_checks.py` with the waterbody tests (TDD: tests first).
2. Batch 2, task `gap-ndvi-cli`: add the NDVI comparison, JSON summary, CSV/JSON writers, argparse `build_parser`/`main`, and the NDVI plus CLI tests. Then run the four gates and the diff-stat check.

## What each test proves (tests/test_cdse_gap_checks.py, script loaded by path with importlib as tests/test_cdse_overlap.py does)

- `test_exactly_one_script_and_help_exits_zero`: `glob("*-cdse-gap-checks.py")` is exactly the script; `python -I <script> --help` exits 0 and lists `--staging-root`, `--out-csv`, `--out-json`.
- `test_constants_match_verify_config`: TOLERANCE_PP and MAX_DAY_GAP equal the `WaterbodiesVerifyConfig()` defaults.
- Waterbodies: a pass 2 days from the fixture observation (2026-10-10, pc_wet 90.41, from tests/fixtures/waterbodies/qd635epws_v3_excerpt.csv through `parse_timeseries`) is compared (day_gap 2, a measured diff, within flag set); a pass 4 days away (2026-10-14; blank DEA rows 10-09 and 10-17 are dropped by parse_timeseries) is skipped with reason "no DEA Waterbodies observation within 3 days"; differences of 10.0 pp and 10.1 pp are within and outside tolerance (wet shares 0.60 vs 0.50, and 0.601 vs 0.50, on a 100 ha polygon; assert the actual `measured` values, and confirm the boundary case really evaluates `<= 10.0` before relying on it); a coverage-below-1 row and a low-valid_fraction row are skips with verify's reasons; a lake whose series loader raises gives skips "series unavailable"; fetch_series is stubbed, never network.
- NDVI: patched recording stubs of `find_nbart_item` and `ndvi_scene_check` (patched on `wetland_change.verify.ndvi`, which the script calls through the module attribute) record the calls with the scene, union bbox, stored `ndvi_median`, nbart item, `expected_epsg` 32750, `min_pixels` 100; a stub returning no NBART item records a skip "no DEA ARD item for this acquisition" for every row of the scene and never calls `ndvi_scene_check`; a second test lets the real `ndvi_scene_check` run over a fake DEA reader with `ndvi_median_check` and `dea_ndvi_median` wrapped by recorders to prove the verify chain is the one used; an uncached scene is a skip.
- Outputs: the two CSVs have the documented columns and one row per comparison; the JSON has per-lake and per-tile counts with skips by reason (digits normalised), strict JSON (`allow_nan=False`).
- CLI: `main([...])` over a tmp_path staging root with injected stubs writes both CSVs and the JSON and returns 0; a URL `--staging-root` is refused.

## Final gates

`uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q` each exit 0; `git diff --stat $(git merge-base HEAD main) HEAD -- src/wetland_change/verify` prints nothing (and `git status` shows no change under src/wetland_change/verify).
## Orchestrator addition (2026-12-04)

The NDVI path also gets an opt-in `--download` (and `--keep-downloads`) that fetches uncached CDSE products with the merged downloader (`credentials_from_env`, `make_client`, `download_item`) and deletes each product it downloaded after that scene's check unless `--keep-downloads`; folders already cached are never deleted. Reason: st-4048 runs `backfill-cdse` without `--keep-downloads` (88 GB does not fit on disk), so a cache-only NDVI path would skip every scene. Missing keys with `--download` exit 1 before any network call; HTTP 401 or 403 stops further downloads, records skips 'eodata refused access' and exits 3 after writing the outputs. Tests stub the fetcher.
