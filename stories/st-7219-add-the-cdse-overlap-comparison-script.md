---
id: st-7219
title: Add the CDSE overlap comparison script
type: feature
epic: st-3d0f
priority: P1
complexity: hard
depends_on: [st-3c22, st-a33f]
touches: [docs/research/2026-12-04-cdse-overlap.py, tests/test_cdse_overlap.py]
exclusive: false
created: 2026-11-17
updated: 2026-12-04
---
## Description

Write the script that applies the pre-registered CDSE overlap rules O1 to O3 (LEARNINGS.md, section `## Pre-registered rules (CDSE overlap, ...)`, committed by the ADR 0018 story; read it first and implement it exactly) to two local staging roots covering 2022-12-01 to 2023-02-28: one from Earth Search c1 (`wetland-change backfill`) and one from CDSE (`wetland-change backfill-cdse --cdse-config config/cdse-overlap.toml --keep-downloads`). The run story executes it; this story writes and tests it. LEARNINGS.md requires the script and its tests to be committed before the decision run.

Script `docs/research/<today>-cdse-overlap.py` (date the day you write it), argparse options `--c1-root`, `--cdse-root`, `--cdse-cache`, `--out-csv`, `--out-json`, and a docstring giving the run command:

- Matched acquisitions: succeeded ledger rows from both roots with equal sensing time to the second, relative orbit and tile.
- Pixels: rebuild each c1 `SceneItem` from its ledger `source_item` with `parse_item` and each CDSE `SceneItem` with the CDSE adapter over the cache files, read both with `read_stack` and a plain `RasterioReader`, and compute clear and wet pixels per polygon by calling the same functions `process_scene` uses (`clear_mask` in `src/wetland_change/mask.py`, `water_pixels` in `src/wetland_change/stats.py`, the polygon rasterisation and the configured water setting per polygon). Do not reimplement a threshold.
- Matched rows, counts a, b, n, per-row agreement and gap_pp, pooled agreement and O1 to O3 exactly as the pre-registration defines them, in `fractions.Fraction` arithmetic, floats only for display.
- Outputs: a CSV with one row per matched row (acquisition, layer, polygon id, tile, a, b, n, agreement, gap_pp, both ndvi_median values, both valid_fraction values, SCL class 6 counts) and a JSON with the O1 to O3 values, thresholds, pass or fail each, the overall decision, and the reported-only breakdowns (per layer, per tile, SCL class 6 agreement, valid_fraction differences, rows and acquisitions present on one side only).

Tests `tests/test_cdse_overlap.py`, loading the script by path as `tests/test_research_scripts.py` does, on synthetic stacks and tiny staging roots in `tmp_path` (no network).

## Acceptance Criteria

- [ ] `ls docs/research/*-cdse-overlap.py` lists one script and `uv run python -I <script> --help` exits 0.
- [ ] Tests compute a, b, n by hand for a synthetic pair and assert the script's agreement and gap_pp equal them as `Fraction`s.
- [ ] Tests show rows with `valid_fraction` at 0.8 on either side, or fewer than 100 mutually clear pixels, are excluded from the matched set, and that one-sided acquisitions appear only in the reported breakdown.
- [ ] Tests at the boundaries: pooled agreement exactly 0.98 passes O1, |gap_pp| exactly 5.0 counts inside O2, an O2 share exactly 0.95 passes, a median difference exactly 0.02 passes O3, and a value just past each fails; any single failure makes the overall decision fail.
- [ ] A test asserts the wet call matches `water_pixels` for the polygon's configured water setting, including the ramsar-21 setting.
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

- 2026-12-04T07:02:01.096Z: 2026-12-04 orchestrator: the CDSE overlap pre-registration in LEARNINGS.md was corrected in a feedback round before it merged (st-3c22, 2a94334) and governs over this description wherever they differ. Clear is clear_mask(scl, green, nir, swir16) and inside the polygon, the mask of the DEA WO check in src/wetland_change/verify/wo.py, not the CLEAR_BANDS mask (with red) that process_scene uses; call clear_mask with exactly those four arrays. valid_fraction and ndvi_median are the stored observation-row values. Edge cases as pre-registered: a matched row with n = 0 stops the script with an error; O3 uses matched rows whose two ndvi_median values are finite, and dropped rows are counted and reported; an even-count median is the mean of the two middle values in Fraction; a rule that cannot be computed does not hold, so the overlap fails. There is no inconclusive outcome and no minimum-sample floor: those and the red-band mask are open questions in ADR 0018, not in force. The live AOI admits relative-orbit-17 edge passes on 50HMJ and 50HMK; do not filter by orbit.

## Implementation Plan

# st-7219 plan: CDSE overlap comparison script

Worktree: `/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-7219` (branch `story/st-7219`, at main `dac1891`). The baseline suite passes.

## Verified against the code

- The pre-registration is in LEARNINGS.md at line 1050, `## Pre-registered rules (CDSE overlap, 2026-12-04)`. It was merged by st-3c22, and the implementation note on this story says it governs over the story text.
- Acquisition keys already exist and are reused by import: `c1_key(item)` and `cdse_key(item)` in `src/wetland_change/sources/cdse/scope.py` (st-a33f, merged) return `AcquisitionKey(sensed, orbit, tile)`.
  - The c1 key is parsed from `s2:product_uri`. c1 has no orbit property, and its `datetime` is a per-tile granule time about 13 minutes after the product sensing time.
  - The committed fixtures `tests/fixtures/cdse/es_c1_dec2022.json` and `cdse_dec2022_c1held.json` give equal keys (2022-12-27T02:13:41, 60, 50HMK).
- The CDSE adapter is `scene_from_cdse_item(item, local_paths, settings)` in `src/wetland_change/sources/cdse/adapter.py`. Settings come from `config/cdse-overlap.toml` via `load_cdse_settings`. Asset keys are B03_10m, B04_10m, B08_10m, B11_20m, SCL_20m and product_metadata.
- `wetland-change backfill-cdse` (st-7714) and the downloader (st-f80f) are not merged yet. The script relies on their written specs:
  - The CDSE ledger `source_item` is the CDSE item JSON, because `entry_for` stores `scene.raw`.
  - The cache layout is `<cache_dir>/<item id>/<file name of the asset href>`.
  - The script documents both and fails loudly (`FileNotFoundError` naming the path) if a file is missing.
- `process_scene` pieces reused unchanged: `parse_item`, `read_stack`, `RasterioReader`, `plan_window`, `rasterise`, `clear_mask(scl, green, nir, swir16)` (the WO-check mask, not CLEAR_BANDS), `water_pixels`, `WaterConfig.for_polygon`, `read_ledger`, `latest_entries`, `read_observations` and `cli._load`.
- `config/pipeline.toml` has no ramsar-21 override today, so ramsar-21 uses the global mndwi -0.1 setting. `verify.min_clear_pixels` is 100.
- Offline feasibility was prototyped in scratch and the prototypes were deleted:
  - Tiny GeoTIFFs on origin (389300, 6442720) read through `read_stack` with real `parse_item` and adapter scenes.
  - GDAL opens a GTiff saved under a `.jp2` name.
  - Hand counts on the planned arrays: n=6, a=2, b=1 with mndwi; a=1, b=1 with scl6; SCL6 counts 2, 2, 1, 1.
  - The 20x20 polygon gives n=400, a=8, b=16, and boxes of 9x11 and 10x10 rasterise to 99 and 100 pixels.

## Files

- Create `docs/research/2026-12-04-cdse-overlap.py`.
- Create `tests/test_cdse_overlap.py`.
- Nothing else changes: src/, config/, LEARNINGS.md and data/SOURCES.md stay as they are. No dataset is first used here, because the script is not run.

## Steps

### 1. Script skeleton, exact rule arithmetic, parser and docstring (task 1)

Script contents:
- Constants: the window from 2022-12-01T00:00:00Z to 2023-02-28T23:59:59Z, `VALID_FRACTION_MIN=0.8` (strictly above), `MIN_CLEAR_PIXELS=100`, and thresholds as decimal-string Fractions (49/50, 5, 19/20, 1/50).
- Data classes: `PixelCounts`, `MatchedRow` (with agreement and gap_pp properties), `RuleResult` and `Evaluation` (decision is pass only when all three rules hold).
- Functions: `row_agreement` and `row_gap_pp` (both raise on n = 0), `exact_ndvi`, `median` (an even count gives the mean of the two middle values), `gap_within`, `rule_o1`, `rule_o2`, `o3_from_differences`, `rule_o3` and `evaluate`.
- `build_parser` with options `--c1-root`, `--cdse-root`, `--cdse-cache`, `--out-csv`, `--out-json`, plus `--config` and `--cdse-config` defaults.
- A docstring with the run command.

What the tests prove:
- There is exactly one `*-cdse-overlap.py`, and `python -I <script> --help` exits 0 and lists the options. This covers AC1.
- The docstring holds the run command and the parser requires the five paths.
- Thresholds are exact decimals.
- agreement and gap_pp are `Fraction`s, and n = 0 raises at the row level and in `evaluate`.
- O1 boundaries: exactly 0.98 passes and 0.97 or 0.9799 fails. Pooling is by counts, not by the mean of the rows.
- O2 boundaries: |gap_pp| exactly 5 and -5 count inside, 5.01 and 6 do not; a share of exactly 19/20 passes and 18/19 fails.
- O3 boundaries: exactly 1/50 passes and 1/50 + 1e-12 fails. Both even and odd medians are checked. Non-finite NDVI is dropped and counted, and the float conversion is exact.
- A rule that cannot be computed does not hold, so the decision is fail.
- Each of O1, O2 and O3 failing alone gives a fail decision, and all eight combinations of RuleResults are checked. This covers AC4.

### 2. Pixel counts and scene rebuilding (task 2)

Script functions:
- `source_masks` computes clear as `clear_mask(scl, green, nir, swir16) & inside` and wet as `water_pixels(setting, stack, clear)`.
- `pixel_counts(..., water=, polygon_id=)` gives a, b, n and the SCL6 counts. It raises `GridMismatchError` when the shape, transform or EPSG differ.
- `require_same_grid`.
- `cdse_local_paths` builds `<cache>/<item id>/<basename of href>` and checks each file exists.
- `c1_scene` uses `parse_item`, and `cdse_scene` uses the adapter.
- `polygon_counts` runs `plan_window`, then `read_stack`, `rasterise` and `pixel_counts`.

What the tests prove:
- A hand-counted synthetic pair gives exactly a=2, b=1, n=6, and agreement and gap_pp equal `Fraction(1,2)` and `Fraction(50,3)`. This covers AC2.
- A red NaN does not remove a pixel from clear, so the four-band mask is used and not CLEAR_BANDS.
- Using the real config, the script's wet call equals `water_pixels(water.for_polygon(pid), ...)` for ramsar-21, ramsar-15 (scl6), ramsar-28 (ndwi), ramsar-56, ramsar-12 and a dea polygon. This covers AC5.
- An override changes the counts on the same arrays, so the lookup happens per polygon.
- A grid mismatch raises.
- The cache path layout is as specified, a missing file raises, and `cdse_scene` builds from the committed fixture.
- `polygon_counts` on tiny GeoTIFFs gives n=400, a=8, b=16.

### 3. Staging roots, matching, run, outputs and main (task 3)

Script functions:
- `local_root` refuses `://` and non-directories.
- `read_side` reads the latest succeeded ledger rows. It applies a collection guard, so swapped roots raise. It gets keys from `c1_key` or `cdse_key`, applies the window filter, raises on duplicate keys, and reads the stored observation rows.
- `match_acquisitions` matches on the full key, so orbit is part of the key and no orbit is filtered.
- `run`:
  - Stored rows from both sides are paired, and rows on one side only are recorded.
  - Rows with stored valid_fraction > 0.8 on both sides go on to pixels. The rest are recorded as excluded.
  - Pixels are read only for acquisitions with candidates. The grid guard runs first.
  - Rows with n < 100 are excluded, the rest become `MatchedRow`s, and then `evaluate` runs.
- Outputs:
  - CSV: one row per matched row with the specified columns, plus exact Fraction strings.
  - JSON:
    - O1 to O3 values, exact strings, thresholds and holds flags, and the decision.
    - Counts, CRS (source and operation EPSG:32750), units, script sha256 and git commit.
    - Reported only: per layer and per tile, SCL6 agreement, valid_fraction differences, one-sided acquisitions and rows, and excluded rows.
    - Written with `allow_nan=False`.
- `load_inputs` wraps `cli._load` and requires both the ramsar and dea_waterbody layers.
- `main` refuses URL roots with `parser.error` before any read. It writes the outputs only after everything has been computed and exits 0 for either decision.

What the tests prove (end to end on tiny staging roots in tmp_path, built with the real `write_observations`, `entry_for` and `write_ledger`, offline):
- The CSV has exactly ramsar-901 (a=8, b=16, n=400, 47/50, gap -2) and ramsar-903 (n=100, the boundary), and O1 is 119/125 so the decision is fail.
- c1 matches CDSE by product URI even though the ledger datetimes differ.
- valid_fraction 0.8 on either side is excluded, and so is n=99. This covers AC3.
- One-sided acquisitions (their hrefs point at missing files and are never read) and a one-sided row appear only in the reported breakdown. This covers AC3.
- An orbit 17 pair matches, and the same time and tile on a different orbit does not.
- A duplicate key raises, swapped roots raise, and an out-of-window item is counted rather than matched.
- `main` refuses an s3:// root with exit 2 and writes nothing.
- `main` with a monkeypatched `load_inputs` writes both files and returns 0.
- The JSON has no NaN and holds every required key.

### 4. Close-out

- `ls docs/research/*-cdse-overlap.py` lists one file.
- `uv run python -I docs/research/2026-12-04-cdse-overlap.py --help` exits 0.
- Run the four gates, one per line.
- `git diff --stat main -- src config LEARNINGS.md scripts .github` prints nothing.

## Risks and assumptions

- The cache layout and the CDSE `source_item` come from the unmerged st-f80f and st-7714 specs. If those land differently, the script fails loudly. The run story (st-59c8) cannot edit the script, so a mismatch would need a new story.
- Duplicate acquisition keys on one side, a polygon missing from the AOI, a None plan window or a grid mismatch all stop the script with an error, the same policy as n = 0. Nothing is silently dropped.
- The valid_fraction filter compares the stored float with `> 0.8`. For a realistic n_pixels this equals the exact comparison of n_clear/n_pixels with 4/5. `Fraction(0.8)` is not used, because it exceeds 4/5.
