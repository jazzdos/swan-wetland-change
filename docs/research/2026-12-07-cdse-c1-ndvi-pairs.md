# c1 and CDSE NDVI against DEA NBART, paired by acquisition, 2026-12-07

No decision rule was registered for this comparison (`pre_registration` in the JSON: none: values reported without a decision rule (st-e700)). Machine-readable results: `docs/research/2026-12-07-cdse-c1-ndvi-pairs.json`; row-level values: `docs/research/2026-12-07-cdse-c1-ndvi-pairs.csv`. Story st-e700.

## Result

For the rows compared on both sides, 12254 rows, c1 has 4415 outside the 0.05 tolerance (36.0%) and CDSE has 4392 outside (35.8%). The difference, CDSE minus c1, is -0.2 percentage points.

Paired counts over the same 12254 rows:

| outside on both | CDSE only | c1 only | neither |
|---|---|---|---|
| 4148 | 244 | 267 | 7595 |

Summary line of the run: `both sides: 12254 rows compared; c1 outside 4415 (36.0%), cdse outside 4392 (35.8%), difference -0.2 pp; outside both 4148, cdse only 244, c1 only 267, neither 7595; downloaded 95, verified 95, deleted 95`

For scale, `docs/research/2026-12-05-cdse-gap-run.md` records 158 of 679 compared rows outside for c1 2026 rows against DEA NBART. That is a different set of acquisitions and no like-for-like comparison is made here.

## Method

The tolerance is 0.05 on the absolute difference between the stored `ndvi_median` and the NDVI median recomputed from DEA NBART. Pixels are SCL-clear, using each side's own SCL and its own stored `ndvi_median`. A row needs at least 100 compared pixels or it is skipped. DEA NBART items are chosen and their maturity handled as in `wetland_change.verify.ndvi`. Rows are paired by acquisition and `polygon_id`. Only identifier and NDVI fields are read from the staged rows. The "both sides" set holds the rows scored on both sides, whether within tolerance or outside.

## Commands

The comparison ran once, from the worktree root, with `AWS_PROFILE` and the `AWS_*` key variables unset. The CDSE keys came from the environment (`CDSE_S3_ACCESS_KEY` and `CDSE_S3_SECRET_KEY`) and are not recorded here.

```
uv run python -I docs/research/2026-12-07-cdse-c1-ndvi-pairs.py \
    --c1-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1 \
    --cdse-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse \
    --cdse-cache scratch/cdse-cache \
    --out-csv docs/research/2026-12-07-cdse-c1-ndvi-pairs.csv \
    --out-json docs/research/2026-12-07-cdse-c1-ndvi-pairs.json \
    --download
```

Start 2026-12-07T05:14:47Z, end 2026-12-07T13:34:26Z, wall time 8 h 19 min 39 s, exit code 0. The script's own `started_at` and `finished_at` are 2026-12-07T05:14:48.695650+00:00 and 2026-12-07T13:34:24.761697+00:00.

The log has 34 WARNING lines and no 429, SlowDown, quota or refused-access line. Of these, 29 are GDAL range requests that failed with `response_code=0` and 4 are GDAL `HTTP error code: 0` lines, on Earth Search and DEA COG reads, retried by GDAL. One is a DEA STAC lookup that timed out (`ReadTimeout` on explorer.dea.ga.gov.au) for the CDSE side of the acquisition `S2A_MSIL2A_20230225T021341_N0510_R060_T50JLL_20240818T182308` (2023-02-25, T50JLL).

## Both-sides tables

Shares are the outside count over the rows compared on both sides. Difference is CDSE share minus c1 share in percentage points.

Overall

| scope | rows | c1 outside | c1 share | CDSE outside | CDSE share | difference pp | outside both | CDSE only | c1 only | neither |
|---|---|---|---|---|---|---|---|---|---|---|
| all | 12254 | 4415 | 36.0% | 4392 | 35.8% | -0.2 | 4148 | 244 | 267 | 7595 |

Per layer

| layer | rows | c1 outside | c1 share | CDSE outside | CDSE share | difference pp | outside both | CDSE only | c1 only | neither |
|---|---|---|---|---|---|---|---|---|---|---|
| dea_waterbody | 11681 | 4345 | 37.2% | 4318 | 37.0% | -0.2 | 4088 | 230 | 257 | 7106 |
| ramsar | 573 | 70 | 12.2% | 74 | 12.9% | 0.7 | 60 | 14 | 10 | 489 |

Per tile

| tile | rows | c1 outside | c1 share | CDSE outside | CDSE share | difference pp | outside both | CDSE only | c1 only | neither |
|---|---|---|---|---|---|---|---|---|---|---|
| 50HLJ | 4117 | 1294 | 31.4% | 1331 | 32.3% | 0.9 | 1253 | 78 | 41 | 2745 |
| 50HLK | 4190 | 1432 | 34.2% | 1367 | 32.6% | -1.6 | 1290 | 77 | 142 | 2681 |
| 50HMJ | 1192 | 517 | 43.4% | 530 | 44.5% | 1.1 | 505 | 25 | 12 | 650 |
| 50HMK | 1992 | 908 | 45.6% | 927 | 46.5% | 1.0 | 872 | 55 | 36 | 1029 |
| 50JLL | 329 | 86 | 26.1% | 72 | 21.9% | -4.3 | 72 | 0 | 14 | 243 |
| 50JML | 434 | 178 | 41.0% | 165 | 38.0% | -3.0 | 156 | 9 | 22 | 247 |

`dea_item_differs` (rows where the two sides used a different DEA NBART item) is 0 overall and in every layer and tile.

## Context

Rows with a stored row on both sides: 27235 (JSON `both_stored_rows`). This equals `counts.two_sided_rows` 27235 in `docs/research/2026-12-05-cdse-overlap.json`, which also has `matched_acquisitions` 95; this run matched 95 acquisitions. Of the 27235 rows, 12254 were scored on both sides.

Per-side totals (rows are the 27235 two-sided rows of each side):

| side | rows | compared | within | outside | skipped |
|---|---|---|---|---|---|
| c1 | 27235 | 12386 | 7912 | 4474 | 14849 |
| CDSE | 27235 | 12345 | 7896 | 4449 | 14890 |

Skip reasons, c1: 12815 fewer than N compared pixels; 2034 stored ndvi_median is not finite. Skip reasons, CDSE: 12847 fewer than N compared pixels; 47 find_nbart_item error: ReadTimeout; 1996 stored ndvi_median is not finite.

One-sided acquisitions: c1 only, 0. CDSE only, 1: 2022-12-02T02:13:39Z R060 T50JML, item `S2B_MSIL2A_20221202T021339_N0510_R060_T50JML_20240809T071012`. Succeeded and in window: c1 95, CDSE 96, matched 95; none outside the window.

Limit: the DEA STAC lookup for the CDSE side of the 2023-02-25 T50JLL acquisition timed out, so all 47 CDSE rows of that acquisition carry `skip_reason_cdse` `find_nbart_item error: ReadTimeout`. Its 26 rows compared on the c1 side are therefore not in the both-sides set. This report does not recompute what those rows would have shown.

## 2022 gap-check context

Computed from the committed `docs/research/2026-12-05-cdse-gap-checks-ndvi.csv` only (sha256 `159ca41e91e30ab69d603f76b921a5374e01d4199567ec630e8746439c234870`), with no new CDSE or DEA read. These rows are CDSE rows against DEA NBART for 2022-01 to 2022-11. The overlap window covers 2022-12 to 2023-02 (2022-12-01 to 2023-02-28), so it does not cover the 11 months 2022-01 to 2022-11. A same-months c1 baseline for those months would be a separate story.

By month

| month | rows | compared | within | outside | skipped | outside share |
|---|---|---|---|---|---|---|
| 2022-01 | 11524 | 5410 | 2941 | 2469 | 6114 | 45.6% |
| 2022-02 | 9137 | 3937 | 2290 | 1647 | 5200 | 41.8% |
| 2022-03 | 4487 | 1925 | 1329 | 596 | 2562 | 31.0% |
| 2022-04 | 6259 | 2899 | 1790 | 1109 | 3360 | 38.3% |
| 2022-05 | 8522 | 4116 | 2107 | 2009 | 4406 | 48.8% |
| 2022-06 | 3568 | 1202 | 430 | 772 | 2366 | 64.2% |
| 2022-07 | 1321 | 212 | 64 | 148 | 1109 | 69.8% |
| 2022-08 | 3306 | 1115 | 415 | 700 | 2191 | 62.8% |
| 2022-09 | 2879 | 1097 | 522 | 575 | 1782 | 52.4% |
| 2022-10 | 8422 | 3539 | 1829 | 1710 | 4883 | 48.3% |
| 2022-11 | 3470 | 1520 | 837 | 683 | 1950 | 44.9% |
| total | 62895 | 26972 | 14554 | 12418 | 35923 | 46.0% |

By layer

| layer | rows | compared | within | outside | skipped | outside share |
|---|---|---|---|---|---|---|
| dea_waterbody | 61529 | 25662 | 13696 | 11966 | 35867 | 46.6% |
| ramsar | 1366 | 1310 | 858 | 452 | 56 | 34.5% |

## Downloads

Downloaded 95 products, verified 95, 570 files, 36635729635 bytes, deleted 95. Access refused: false. After the run `scratch/cdse-cache` was empty.

## Code and inputs

- Script: `docs/research/2026-12-07-cdse-c1-ndvi-pairs.py`, sha256 `f458c823790e28a7a0e97dc61569c1742ba3e7bb29664b2013862d97b132352a`, at code commit `e71260fe79d1462e7d53a55ef35bfe258c9887ee`. The script file is unchanged between the pre-run and post-run sha256 lists (`scratch/runs/pre-sha256.txt` and `post-sha256.txt` are identical).
- Gap script `docs/research/2026-12-04-cdse-gap-checks.py`, sha256 `1507263c6dda52268108013369697efe2697f56ac48d460ae16f14198b0f6099`. The 2026-12-05 gap-run report does not record this hash. `git diff --exit-code 8ed45ac6fe61f12afd4c9d7950ac790c11bcaff1 -- docs/research/2026-12-04-cdse-gap-checks.py` is empty (exit 0), so the script equals the one the gap check ran from.
- The three 2026-12-05 gap-check outputs equal the sha256 recorded in `docs/research/2026-12-05-cdse-gap-run.md`: `2026-12-05-cdse-gap-checks-waterbodies.csv` b1ae33375ecf5ef7ada99bb4835e6dca689b9129f3c68f1e171ae97c3fc24591, `2026-12-05-cdse-gap-checks-ndvi.csv` 159ca41e91e30ab69d603f76b921a5374e01d4199567ec630e8746439c234870, `2026-12-05-cdse-gap-checks.json` 364b7d54f29e5a5568b8c045dc7b621f723c45dbb53f147c44eb1eed0434207f. They were unchanged by the run.
- The frozen paths are unchanged: `git diff --exit-code $(git merge-base HEAD main) -- src/wetland_change/catalogue src/wetland_change/config.py src/wetland_change/pipeline.py src/wetland_change/raster src/wetland_change/stats.py src/wetland_change/mask.py src/wetland_change/verify config/pipeline.toml .github/workflows scripts/fetch_aoi.py` exits 0.
- `config/pipeline.toml` sha256 `9c726e3dcadbed2ca8cffbfae569accf11ceb7962fcf0fab06f8b4ef4cd8d39e`; `config/cdse-overlap.toml` sha256 `bf60285f226c2e5e39cbdb70b3c4ebf0a1bcaebd4fc74d0fc9369c2c414ffdea`.
- Outputs: `docs/research/2026-12-07-cdse-c1-ndvi-pairs.csv` sha256 `5d0b75c7c59de3e349249d6653c18d7939f306aa20641aee5edb494043c0234b`, `docs/research/2026-12-07-cdse-c1-ndvi-pairs.json` sha256 `6e0c0870aaa8e779e61e573ae74ebc49bfba6958c113055c4acf7b941ed4d975`.
- Operation CRS EPSG:32750. Source CRS: c1 EPSG:32750, CDSE EPSG:32750. Units: NDVI and absolute difference are unitless, outside share is a fraction, `difference_pp` is percentage points, CDSE share minus c1 share, `n_compared` counts 10 m pixels.

## Decision

None. The values are reported without a decision rule. Any follow-up before st-587f is Jarrod's call.
