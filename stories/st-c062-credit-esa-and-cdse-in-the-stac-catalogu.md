---
id: st-c062
title: Credit ESA and CDSE in the STAC catalogue for CDSE items
type: feature
epic: st-3d0f
priority: P2
depends_on: [st-a33f]
touches: [src/wetland_change/stac/catalogue.py, tests/test_catalogue_cdse.py]
exclusive: false
created: 2026-11-17
updated: 2026-12-04
---
## Description

Make `wetland-change build-catalogue` credit the right producer and source item for observations made from CDSE products (ledger `collection` `sentinel-2-l2a`, ADR 0018), and change nothing for Collection 1 items. The merge story runs `build-catalogue` over the store once the staged 2022 rows are copied in, so this must land first.

In `src/wetland_change/stac/catalogue.py` (`KEPT_PROPERTIES` near line 85, providers near line 97, `derived_from` near lines 154 to 160):

- For a CDSE-derived item: providers name ESA as producer and processor (baseline 05.10 reprocessing) and the Copernicus Data Space Ecosystem as host, in place of the Element 84 Earth Search entry; the `derived_from` link points to the CDSE STAC item, `https://stac.dataspace.copernicus.eu/v1/collections/sentinel-2-l2a/items/<item_id>` (the `self` link of the ledger's `source_item` JSON); `processing:version` or the equivalent kept property carries the CDSE baseline.
- Collection 1 items keep their current output exactly.
- Use the CDSE item fixture committed under `tests/fixtures/cdse/` by the discovery story for the ledger's `source_item`.

## Acceptance Criteria

- [ ] A test builds the catalogue from a ledger holding one c1 row and one CDSE row and asserts the CDSE item's `derived_from` href equals the CDSE `self` href and its providers include ESA and the Copernicus Data Space Ecosystem and exclude Element 84.
- [ ] The same test asserts the c1 item's JSON equals the JSON produced from a c1-only ledger.
- [ ] Every existing test in `tests/` that covers the catalogue passes unchanged (`git diff $(git merge-base HEAD main) HEAD -- tests` shows only added lines in catalogue test files).
- [ ] The built catalogue validates with pystac (`validate_all`) in the test.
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

- 2026-12-04T10:28:34.042Z: 2026-12-04 orchestrator: (1) src/wetland_change/stac/ is NOT the protected src/wetland_change/catalogue/ package (that is STAC search and discover); editing stac/catalogue.py is in scope, catalogue/ stays byte-identical. (2) Today PROVIDERS (stac/catalogue.py near line 97) is applied only at collection level in build_catalogue; items carry no providers. So the CDSE credit is item-level: a CDSE-derived item (ledger row collection == 'sentinel-2-l2a', available as entry['collection'] in _item) gets a 'providers' property (ESA producer and processor, Copernicus Data Space Ecosystem host, plus the DBCA and DEA licensor entries if you keep them per item, never Element 84), and its derived_from link already comes from the source item's https self link. A c1 item must stay byte-identical, so do not add item-level providers to c1 items. (3) The c1-only invariant covers the whole built catalogue: a build from a c1-only ledger must produce byte-identical collection.json, item JSON and items.parquet to main. If you also credit CDSE at collection level, do it only when the ledger holds a CDSE row, and keep the collection description accurate in that case; or leave the collection unchanged and say why in the plan. (4) Baseline: CDSE source items carry 'processing:version' (for example '05.10'), c1 items carry 's2:processing_baseline'. Check the c1 fixture tests/fixtures/cdse/es_c1_*.json and existing c1 test fixtures for 'processing:version' before adding it to KEPT_PROPERTIES; if any c1 item has it, keep it for CDSE rows only. (5) CDSE ledger rows: source_item is json.dumps of the unmodified CDSE STAC item (see src/wetland_change/sources/cdse/backfill.py and tests/cdse_backfill_support.py for how rows are built); use a fixture from tests/fixtures/cdse/ (cdse_50hmk_20220225_new.json or cdse_dec2022_c1held.json) as source_item. (6) AC: existing catalogue tests unchanged; add new tests in a new or existing tests/test_catalogue*.py with only added lines. Follow the kit code standards (scope.md, python/core.md; the edit hook requires reading them). The build task must not commit and must never edit stories/.

## Implementation Plan

## Findings from the worktree (verified against reality)

- `src/wetland_change/stac/catalogue.py` is not the protected `catalogue/` package; editing it is in scope.
- Today `PROVIDERS` (Element 84, ESA producer+licensor, DBCA, DEA) is applied only at collection level; items carry no providers. `derived_from` already comes from the source item's `https://` `self` link, so a CDSE item already links to `https://stac.dataspace.copernicus.eu/v1/collections/sentinel-2-l2a/items/<id>`. The missing pieces are the item-level producer/processor/host credit and the baseline.
- CDSE fixtures (`tests/fixtures/cdse/cdse_50hmk_20220225_new.json`, `cdse_dec2022_c1held.json`) carry `properties["processing:version"] == "05.10"`, `grid:code`, `platform`, `constellation`, `instruments`, `eo:cloud_cover`, `created`, `updated`, a `self` link, and no `s2:processing_baseline`, `s2:product_uri` or `proj:epsg`. No c1 fixture (`tests/fixtures/cdse/es_c1_*.json`, `tests/conftest.py` fixture item) has `processing:version`; so it is added only for CDSE rows to keep c1 output byte-identical regardless.
- CDSE ledger rows have `collection == "sentinel-2-l2a"` (constant `CDSE_COLLECTION` in `src/wetland_change/sources/cdse/settings.py`, a light module; `sources/` and `sources/cdse/` `__init__` are empty, so the import is safe) and `source_item = json.dumps(<unmodified CDSE item>, sort_keys=True)`. `entry["collection"]` is available in `_item`.
- Existing tests assert the collection `providers` equal `PROVIDERS` exactly with length 4 on a c1-only ledger, so `PROVIDERS` must keep its value and a c1-only build must not change at all (collection.json, item JSON, items.parquet).
- Decision on the collection: a collection that says "Sentinel-2 Collection 1 ..." and credits only Element 84 for hosting would be inaccurate once it holds CDSE items. So only when the ledger holds a processed CDSE entry, the collection description gains one sentence and the providers gain the CDSE host entry. With no CDSE entry the collection is untouched. (ESA is already a collection-level producer.)
- Item-level `processing:version` is written without declaring the processing extension in `stac_extensions` (declaring it would make `validate_all` fetch a remote schema; undeclared extension fields are valid STAC and the offline tests stay offline).
- No new dataset is first used (fixtures already committed by the discovery story), so no `data/SOURCES.md` row.

## Steps

1. Tests first, in a NEW file `tests/test_catalogue_cdse.py` (so `git diff main -- tests` shows only added lines; `tests/test_catalogue.py` is not edited). Helpers: a c1 `LedgerEntry` via `entry_for(fixture_scene, status="succeeded", attempts=1, run_id="r1", processed_at=T0, n_rows=2, observation_path=observation_path(scene.year, scene.tile, scene.item_id))`; a CDSE `LedgerEntry(...)` built by hand from `load_cdse_fixture("cdse_50hmk_20220225_new")` (collection `CDSE_COLLECTION`, datetime/created/updated parsed from the item, tile `50HMK`, cloud_cover from `eo:cloud_cover`, product_uri `f"{id}.SAFE"`, status `succeeded`, attempts 1, run_id `r2`, n_rows 2, observation_path via `observation_path(2022, "50HMK", id)`, `source_item=json.dumps(item, sort_keys=True)`, `run_kind=RUN_KIND_BACKFILL`); ledger tables via `entries_to_table`. Tests:
   - `test_cdse_item_derived_from_is_the_cdse_self_href`: build with c1+CDSE ledger; the CDSE item's single `derived_from` href equals the fixture's `self` link href (`https://stac.dataspace.copernicus.eu/v1/collections/sentinel-2-l2a/items/S2B_MSIL2A_20220225T021339_N0510_R060_T50HMK_20240530T002218`).
   - `test_cdse_item_providers_credit_esa_and_cdse_not_element_84`: item `properties["providers"]` names include "European Space Agency (ESA)" with roles producer and processor, include "Copernicus Data Space Ecosystem" with role host, and no name contains "Element 84"; DBCA and DEA licensor entries are present.
   - `test_cdse_item_carries_processing_version`: `properties["processing:version"] == "05.10"`; the CDSE item has no `s2:processing_baseline`.
   - `test_c1_item_unchanged_by_cdse_row` (AC 2): `to_dict(include_self_link=True, transform_hrefs=False)` of the c1 item built from the mixed ledger equals that built from the c1-only ledger; also assert the c1 item has no `providers` and no `processing:version`.
   - `test_c1_only_collection_is_unchanged`: c1-only build has `providers == PROVIDERS` list and the original description string (guards the c1 invariant for the collection).
   - `test_mixed_collection_credits_cdse_and_describes_it`: mixed build has the CDSE host in collection providers (and still Element 84) and a description mentioning the Copernicus Data Space Ecosystem and baseline 05.10.
   - `test_mixed_catalogue_validates_and_writes_parquet` (AC 4): `build_and_write` the mixed ledger into a tmp `OutputStore` (ledger via `write_ledger`), reload with `StoreStacIO` and call `pystac.validation.validate_all(catalog, stac_io=io)` (returns None), and read `items.parquet` with duckdb to confirm both items present and no exception from mixed provider columns.
   Run them: they must fail (RED) before the code change.
2. Implement in `src/wetland_change/stac/catalogue.py`:
   - import `CDSE_COLLECTION` from `wetland_change.sources.cdse.settings`.
   - Split the four provider tuples into named module constants (`_ELEMENT_84`, `_ESA`, `_DBCA`, `_DEA`) and set `PROVIDERS = (_ELEMENT_84, _ESA, _DBCA, _DEA)` with identical values. Add `_CDSE_ESA` (name "European Space Agency (ESA)", roles PRODUCER, PROCESSOR, LICENSOR, url https://www.esa.int/, description noting the Level-2A reprocessing at the baseline in `processing:version`), `_CDSE_HOST` (name "Copernicus Data Space Ecosystem", roles HOST, url https://dataspace.copernicus.eu/), and `CDSE_ITEM_PROVIDERS = (_CDSE_ESA, _CDSE_HOST, _DBCA, _DEA)`. Keep `KEPT_PROPERTIES` unchanged.
   - In `_item`, when `entry["collection"] == CDSE_COLLECTION`: after building `properties`, add `"processing:version": props["processing:version"]` if present, and `"providers": [provider dicts]` (build with `pystac.Provider(...).to_dict()` or plain dicts with `roles=[str(r) ...]`). c1 rows take the existing path untouched. Leave the `derived_from` loop as is.
   - In `build_catalogue`, compute `has_cdse = any(e["collection"] == CDSE_COLLECTION for e in processed_entries(ledger))` (reuse the entries list already computed; refactor to hold `entries = processed_entries(ledger)` and build items from it). When `has_cdse`, append a sentence to the description (for example "Observations from 2022-01 to 2022-11 that Collection 1 lacks come from Copernicus Data Space Ecosystem Sentinel-2 L2A baseline 05.10 products (ADR 0018).") and append `_CDSE_HOST` to the collection providers; otherwise the strings and providers are exactly as today.
   - Update the module docstring with one flat-prose paragraph on the CDSE item credit and the collection condition. No em dashes.
3. Run the gates one per line: `uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q`. If a test or command needs the AOI, first `ln -s /Users/jarrodbaker/Documents/swan-wetland-change/data/external data/external` in the worktree and never commit it. Check `git diff $(git merge-base HEAD main) HEAD -- tests` (plus the working tree) shows only added lines. Do not commit; do not touch `stories/`; leave the protected paths byte-identical.
