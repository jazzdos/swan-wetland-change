---
id: st-a33f
title: Add CDSE STAC discovery that yields scoped SceneItems
type: feature
epic: st-3d0f
priority: P1
depends_on: [st-3c22]
touches: [config/cdse-backfill.toml, config/cdse-overlap.toml, data/SOURCES.md, src/wetland_change/sources/__init__.py, src/wetland_change/sources/cdse/__init__.py, src/wetland_change/sources/cdse/adapter.py, src/wetland_change/sources/cdse/scope.py, src/wetland_change/sources/cdse/settings.py, tests/cdse_support.py, tests/fixtures/cdse/cdse_50hmk_20220225_new.json, tests/fixtures/cdse/cdse_50hmk_20220225_old.json, tests/fixtures/cdse/cdse_50jll_20220322_c1held.json, tests/fixtures/cdse/cdse_50jml_20220225_cloud.json, tests/fixtures/cdse/cdse_dec2022_c1held.json, tests/fixtures/cdse/es_c1_50jll_20220322.json, tests/fixtures/cdse/es_c1_dec2022.json, tests/test_cdse_adapter.py, tests/test_cdse_scope.py, tests/test_cdse_settings.py, tests/test_live_cdse_discovery.py, tests/test_sources.py]
exclusive: false
created: 2026-11-17
updated: 2026-12-04
---
## Description

Add the CDSE discovery half of the 2022 gap fill: find the CDSE `sentinel-2-l2a` products that ADR 0018's scope rule admits and turn each into the existing `SceneItem` that `process_scene` consumes. Pure metadata work on STAC dicts; no S3 and no pixels. ADR 0018 (`docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md`) and the epic hold the measured facts.

New package `src/wetland_change/sources/cdse/` (create `src/wetland_change/sources/__init__.py` and `sources/cdse/__init__.py` empty if absent):

- Settings file `config/cdse-backfill.toml` and a pydantic loader in the package, separate from `config.py` (which must stay byte-identical). Keys: `stac_endpoint` (`https://stac.dataspace.copernicus.eu/v1`), `collection` (`sentinel-2-l2a`), `start` (`2022-01-01T00:00:00Z`), `end` (`2022-11-30T23:59:59Z`), `baseline_prefix` (`05.`), `expected_scale` (0.0001), `expected_offset` (-0.1), `s3_endpoint` (`https://eodata.dataspace.copernicus.eu`), `s3_region` (`default`), `cache_dir` (`scratch/cdse-cache`), `band_assets` (green `B03_10m`, red `B04_10m`, nir `B08_10m`, swir16 `B11_20m`), `scl_asset` (`SCL_20m`), `metadata_asset` (`product_metadata`), `exclude_c1_held` (true). Also commit `config/cdse-overlap.toml`, identical except `start` `2022-12-01T00:00:00Z`, `end` `2023-02-28T23:59:59Z` and `exclude_c1_held` false: the overlap test needs CDSE products for acquisitions c1 already holds, and its staging root never enters the store. AOI, cloud limit (`stac.cloud_cover_max`) and operation EPSG come from `config/pipeline.toml` through the unchanged `load_config`.
- Search: CDSE STAC search over the AOI bbox (as `discover` computes it) and the window given by the caller, clipped to the config's `start`/`end`. Admit an item only if sensed inside the window, `eo:cloud_cover` strictly below `cloud_cover_max`, footprint intersecting the AOI, `processing:version` starting with `baseline_prefix`, and, when `exclude_c1_held` is true, Earth Search `sentinel-2-c1-l2a` (config `stac.endpoint`) holding no item, at any cloud cover, for the same acquisition. Acquisition key: sensing time to the second, relative orbit and tile (CDSE `datetime`, `sat:relative_orbit`, `grid:code`; for c1 the same properties or the parts of `s2:product_uri`). Several CDSE products for one acquisition: keep the newest processing time (the last `_YYYYMMDDTHHMMSS` of the product id). Every refused item comes back with a reason (out of window, cloud, outside AOI, baseline, held by c1, superseded duplicate) so the command can log it.
- Adapter: build a `SceneItem` (`src/wetland_change/catalogue/item.py`) from a CDSE item dict plus a mapping of asset key to local file path. `item_id` the CDSE id, `collection` `sentinel-2-l2a`, `product_uri` the id plus `.SAFE`, `created`/`updated` from the item properties, `tile` in the format `parse_item` produces (`grid:code` without `MGRS-`), `processing_baseline` from `processing:version`, `epsg` from the band assets' `proj:code` (all five must agree; the items carry no item-level code), `cloud_cover`, `geometry_4326`, `bands` keyed green, red, nir, swir16 with `BandSpec` href the local path, `nodata`, `scale` and `offset` from the asset's `nodata`, `raster:scale` and `raster:offset`, resolution from `gsd`, `scl_href` and `product_metadata_href` the local paths, `raw` the item dict. Refuse (raise a named error) when any band's scale or offset differs from `expected_scale`/`expected_offset`, when a needed asset or local path is missing, or when the band EPSGs disagree.
- Fixtures under `tests/fixtures/cdse/`: real CDSE item JSON saved from the public STAC (no credentials needed), at least the two products of acquisition S2B 2022-02-25 R060 T50HMK, one in-scope item, one item dated 2022-12 (out of window) and the c1-held 50JLL acquisition with its Earth Search c1 item. Add a "Committed fixture" row to `data/SOURCES.md` for them.

## Acceptance Criteria

- [ ] `config/cdse-backfill.toml` and `config/cdse-overlap.toml` exist, a test shows the overlap file admits a c1-held fixture that the backfill file refuses, and the loader rejects a file with a missing key or an unknown key (tests).
- [ ] Tests on the fixtures show the scope rule admits the in-scope item and refuses each of: out of window, cloud at or above the limit, baseline not starting `05.`, held by c1, the older duplicate of S2B 2022-02-25 R060 T50HMK, each with its reason.
- [ ] A test builds a `SceneItem` from the in-scope fixture with local paths and asserts `collection == "sentinel-2-l2a"`, bands keyed green, red, nir, swir16, scale 0.0001, offset -0.1, nodata 0 and epsg 32750.
- [ ] Tests show the adapter refuses a fixture edited to scale 0.0002, one with a missing `B11_20m` asset, and one whose band EPSGs disagree.
- [ ] A test marked `live` searches CDSE and Earth Search for 2022-01-01 to 2022-11-30 and asserts every admitted product has `processing:version` starting `05.` and sits inside the window; the worker records the admitted count per tile with `story note`.
- [ ] `git diff --stat $(git merge-base HEAD main) HEAD -- src/wetland_change/catalogue src/wetland_change/config.py src/wetland_change/pipeline.py src/wetland_change/raster src/wetland_change/verify config/pipeline.toml` prints nothing.
- [ ] `data/SOURCES.md` has a row naming `tests/fixtures/cdse/`.
- [ ] The four gates each exit 0.

## Shared constraints (epic "Fill the 2022 Collection 1 gap from CDSE baseline 05.10")

- Leave these byte-identical: `src/wetland_change/catalogue/`, `src/wetland_change/config.py`, `src/wetland_change/pipeline.py`, `src/wetland_change/raster/`, `src/wetland_change/stats.py`, `src/wetland_change/mask.py`, everything under `src/wetland_change/verify/`, `config/pipeline.toml`, `.github/workflows/` and `scripts/fetch_aoi.py`. st-b6bf's pre-registered rows reuse `discover`, the guards of `process_scene`, `check_band_scaling` and `read_stack`; st-dd0d lists every commit to `verify/`, `pipeline.toml`, `pipeline.yml` or `fetch_aoi.py` until its sample closes. Reuse these by import (private helpers included) instead of editing them.
- Never read or write the shared output store (`s3://<OUTPUT_BUCKET>/`): st-b6bf bars any read of it until its decision files are committed. Never run `run`, `backfill`, `score` or `verify` over a scene sensed on or after 2026-11-12. Never read a pipeline.yml or verify.yml run log, a `docs/research/verification-*.md` other than `verification-20261029T131944Z.md` and `verification-20261111T175303Z.md`, or an st-dd0d sample report.
- Staging roots are local: `/Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1`, `.../staging/overlap-cdse` and `.../staging/cdse-2022`.
- `data/external/` is untracked and absent from story worktrees. Symlink it from the main checkout (`ln -s /Users/jarrodbaker/Documents/swan-wetland-change/data/external data/external`) before any command or test that loads the AOI; never commit it.
- CDSE eodata S3 keys: 1Password vault `luminosity`, item `swan-wetland`; field `credential` is the access key, field `password` the secret. Load them as `CDSE_S3_ACCESS_KEY=$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)` and `CDSE_S3_SECRET_KEY=$(op item get swan-wetland --vault luminosity --fields label=password --reveal)` with `AWS_PROFILE` and the `AWS_*` key variables unset. Never print, log, commit or store them.
- Run Python that reads downloaded files with `-I`. Docs use flat prose and no em dashes. Every dataset first used gets a `data/SOURCES.md` row in the same commit (AGENTS.md).
- Gates, one per line: `uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q`.

## Implementation Plan

# st-a33f plan: CDSE discovery and SceneItem adapter

All work is in `/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-a33f`. Nothing under `src/wetland_change/catalogue/`, `config.py`, `pipeline.py`, `raster/`, `stats.py`, `mask.py`, `verify/`, `config/pipeline.toml`, `.github/workflows/` or `scripts/fetch_aoi.py` changes. Reuse by import only.

## Verified against the code and live services (2026-12-04)

- `src/wetland_change/sources/` does not exist; create it and `sources/cdse/` with empty `__init__.py` files.
- `SceneItem`, `BandSpec`, `ItemGuardError`, `parse_timestamp` are in `src/wetland_change/catalogue/item.py`. `StacConfig.cloud_cover_max` and `.collection` come from `load_config(config/pipeline.toml)`. `open_client`, `StacClient`, `make_stac_retry` are in `catalogue/search.py`. `union_bbox_4326` is in `aoi.py`. `cli._load(Path)` returns `(cfg, polygons)` (Ramsar plus Waterbodies) and is the way to get the AOI polygons and bbox, as `discover` does. It needs `data/external/` (symlink, never committed; `data/*` is gitignored).
- CDSE items (public STAC, no credentials) have: `properties.datetime` (product sensing start, for example `2022-02-25T02:13:39.024000Z`), `sat:relative_orbit` (int 60), `grid:code` (`MGRS-50HMK`), `processing:version` (`05.10`), `eo:cloud_cover`, `created`, `updated`, `gsd`. Band assets `B03_10m`, `B04_10m`, `B08_10m`, `B11_20m` carry `raster:scale`, `raster:offset`, `nodata`, `gsd`, `proj:code`. `SCL_20m` has `nodata` and `proj:code` but no scale. `product_metadata` is `MTD_MSIL2A.xml`. Items have about 47 assets, so fixtures keep only the 7 the adapter reads.
- **Finding that changes the c1 acquisition key.** Earth Search c1 items have no `sat:relative_orbit`, and their `properties.datetime` is the per-tile granule time (for example 02:26:28 for S2B 2022-09-13 T50JLL), not the product sensing start that CDSE uses (02:13:39 style). So the c1 key must come from `s2:product_uri`, parsed with `^S2[ABC]_MSIL2A_(\d{8}T\d{6})_N\d{4}_R(\d{3})_T(\d{2}[A-Z]{3})_\d{8}T\d{6}(\.SAFE)?$`. This was checked: c1 `S2A_MSIL2A_20220322T021351_N0510_R060_T50JLL_...` pairs with CDSE `datetime` 02:13:51.024, orbit 60, `MGRS-50JLL`. The CDSE key uses `datetime` floored to the second (UTC), `sat:relative_orbit` and `grid:code` without `MGRS-`.
- c1 holds 29 items in 2022-01 to 2022-11 at any cloud cover, so the c1 query must send no cloud filter. The c1 search window is padded by one day each side because the c1 `datetime` differs from the product start.
- Dedupe decision (the story is silent on order): dedupe runs last, among items that already passed window, cloud, AOI, baseline and c1 rules. This matches the ADR 0018 counts (187 items on 186 acquisitions after the cloud filter). The note goes in the module docstring.
- The overlap window (2022-12-01 to 2023-02-28) does not contain the 2022-03-22 c1-held 50JLL acquisition. So a second c1-held pair dated 2022-12 is needed as a fixture. It serves as the "dated 2022-12" item (out of window for backfill) and as the item the overlap file admits.

## Steps

1. **Fixtures and SOURCES row** (`tests/fixtures/cdse/`, `data/SOURCES.md`, `tests/test_sources.py`). Fetch real items, trim, commit.
   - `cdse_50hmk_20220225_new.json`: S2B 2022-02-25 R060 T50HMK, `..._20240530T002218`, cloud 3.37, the in-scope item.
   - `cdse_50hmk_20220225_old.json`: same acquisition, `..._20240519T152632`, the superseded duplicate.
   - `cdse_50jml_20220225_cloud.json`: T50JML `..._20240530T002218`, cloud 20.44 (a real item at or above the limit).
   - `cdse_50jll_20220322_c1held.json` plus `es_c1_50jll_20220322.json`: CDSE `S2A_MSIL2A_20220322T021351_N0510_R060_T50JLL_20240531T081022` and Earth Search `S2A_T50JLL_20220322T022405_L2A`.
   - `cdse_dec2022_c1held.json` plus `es_c1_dec2022.json`: any CDSE item from 2022-12 with cloud below 20 and its Earth Search c1 counterpart (same product start, orbit, tile). Chosen by searching c1 over 2022-12 and matching.
   - CDSE items keep everything except `assets`, which is cut to `B03_10m B04_10m B08_10m B11_20m SCL_20m product_metadata`. The SCL asset still carries its `classification:classes`. Earth Search items keep `id`, `collection`, `type`, `stac_version`, `bbox`, `geometry`, `properties` and no assets.
   - One "Committed fixture: tests/fixtures/cdse/ ..." row in `data/SOURCES.md` lists every file with its sha256, fetch date 2026-12-04, licence "Copernicus Sentinel data terms (free, open)", CRS "EPSG:32750 (asset proj:code); EPSG:4326 footprints", redistribute_public true. A second row records CDSE STAC and Earth Search c1 metadata reads for the gap-fill discovery. Add the directory to `FIXTURE_DIRS` in `tests/test_sources.py`.

2. **Settings** (`src/wetland_change/sources/__init__.py`, `sources/cdse/__init__.py`, `sources/cdse/settings.py`, `config/cdse-backfill.toml`, `config/cdse-overlap.toml`, `tests/test_cdse_settings.py`). Pydantic models `BandAssets` (green, red, nir, swir16) and `CdseSettings` with the 13 keys. `ConfigDict(extra="forbid", frozen=True)`, no defaults, so a missing or unknown key fails. Validators require tz-aware `start < end` and `band_assets` values to be non-empty strings. `load_cdse_settings(path)` follows `load_config`. Tests prove:
   - both shipped files load;
   - values match the story;
   - the overlap file differs from the backfill file only in `start`, `end` and `exclude_c1_held`;
   - removing each key in turn (including each `band_assets` key) raises `ValidationError`;
   - an extra top-level key and an extra `band_assets` key raise;
   - a naive datetime or `start >= end` raises.

3. **Adapter** (`sources/cdse/adapter.py`, `tests/test_cdse_adapter.py`, helper `tests/cdse_support.py` for fixture loading). `CdseItemError(ValueError)` with subclasses `CdseScalingError`, `CdseMissingAssetError`, `CdseEpsgError`. `scene_from_cdse_item(item, local_paths, settings) -> SceneItem`, where `local_paths` maps CDSE asset keys (`B03_10m` ... `SCL_20m`, `product_metadata`) to paths. Tests prove:
   - the in-scope fixture builds a `SceneItem` with `collection == "sentinel-2-l2a"`, bands keyed green, red, nir, swir16, scale 0.0001, offset -0.1, nodata 0, epsg 32750;
   - `item_id`, `product_uri`, `tile == "50HMK"`, `processing_baseline == "05.10"`, band resolutions 10, 10, 10, 20, the local hrefs and `raw is item` are right;
   - the adapter refuses scale 0.0002, offset changed, a missing `B11_20m` asset, a path absent from the mapping, an EPSG disagreement among the four bands and a wrong collection.

4. **Scope rule and search** (`sources/cdse/scope.py`, `tests/test_cdse_scope.py`). Contents:
   - `RefusalReason` (StrEnum: out of window, cloud, outside AOI, baseline, held by c1, superseded duplicate, malformed item);
   - `Refusal(item_id, reason, detail)`;
   - `ScopeResult(admitted, refused)`;
   - `AcquisitionKey(sensed, orbit, tile)` with `cdse_key(item)` and `c1_key(item)`;
   - `clip_window(settings, window)`;
   - `evaluate_scope(cdse_items, c1_items, *, settings, cloud_cover_max, polygons_4326, window)`, which is pure and takes c1 items as a list;
   - `search_cdse(client, settings, bbox, window)` and `search_c1(client, stac_cfg, bbox, window)`;
   - `discover_cdse(cdse_client, c1_client, settings, stac_cfg, *, bbox, polygons_4326, window)`, which skips the c1 search entirely when `exclude_c1_held` is false.

   Rule order is window, cloud (`>= max` or missing refuses), AOI, baseline prefix, c1 held (only if the flag is set), then duplicates keep the newest `_YYYYMMDDTHHMMSS` suffix of the id (ties go to the greater id). Each refusal is logged at INFO with its reason. Tests prove:
   - the 50HMK new item is admitted;
   - each refusal carries its exact reason: Dec item out of window under backfill settings, cloud 20.44 and an item edited to exactly 20.0, `processing:version` edited to `04.00`, the 50JLL c1-held item, a far-away AOI polygon, and the old 50HMK duplicate (reason names the winner);
   - both c1 keys equal for the 50JLL pair and differ when the orbit differs;
   - c1 key parsing refuses a malformed product_uri without crashing;
   - overlap settings admit the Dec c1-held fixture that backfill settings refuse;
   - at an identical widened window, flipping only `exclude_c1_held` flips admission of the 2022-03-22 c1-held item;
   - `discover_cdse` with fake clients sends a c1 search with no `eo:cloud_cover` query and a padded window, and never calls the c1 client when the flag is false;
   - the caller window is clipped to the config window, and a caller window disjoint from the config window raises `ValueError`.

5. **Live test and close-out** (`tests/test_live_cdse_discovery.py`, marked `live`). Symlink `data/external` from the main checkout (never committed). Call `_load`, then `discover_cdse` over 2022-01-01 to 2022-11-30 with real CDSE and Earth Search clients. Assert every admitted item has `processing:version` starting `05.` and a datetime inside the window, and at least one is admitted. Print admitted counts per tile, run it with `-m live`, and record the per-tile counts with `story note`. Run the four gates and the `git diff --stat` protected-path check.

## Acceptance mapping

Each acceptance criterion maps to one of the steps above: AC1 to steps 2 and 4, AC2 to step 4, AC3 and AC4 to step 3, AC5 to step 5, AC6 to the protected-path check, AC7 to step 1, AC8 to the four gates.

## Implementation Notes

- 2026-12-04T06:48:06.484Z: 2026-12-04 build-flow stopped at the live batch on 214 admitted versus ADR 0018's 185. kit:debugging root cause: the design probe searched the Ramsar-only bbox; the approved rule's AOI (as discover computes it, Ramsar plus DEA Waterbodies) adds 29 orbit-17 edge passes touching only waterbody polygons, the same kind of pass discover admits from c1. The code is correct; the ADR count correction is filed as st-6936.
- 2026-12-04T06:59:37.538Z: Live discovery 2026-12-04 (tests/test_live_cdse_discovery.py, config/cdse-backfill.toml, window 2022-01-01T00:00:00Z to 2022-11-30T23:59:59Z, AOI as discover computes it): 214 acquisitions admitted. Per tile: 50HLJ 25, 50HLK 33, 50HMJ 55, 50HMK 32, 50JLL 34, 50JML 35. Per tile and relative orbit: 50HMJ orbit 60 28 and orbit 17 27; 50HMK orbit 60 30 and orbit 17 2; every other tile orbit 60 only. Refused 328: cloud 297, outside AOI 29, held by c1 1, superseded duplicate 1. Every admitted product has processing:version starting 05. and lies inside the window.
