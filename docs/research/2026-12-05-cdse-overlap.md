# CDSE overlap result, 2026-12-05

Pre-registration: `LEARNINGS.md`, section "Pre-registered rules (CDSE overlap, 2026-12-04)" and its "Amendment (2026-12-04): minimum-sample floor". Decision record: `docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md` (ADR 0018). Machine-readable results: `docs/research/2026-12-05-cdse-overlap.json` and `docs/research/2026-12-05-cdse-overlap.csv`. All values below are copied from the JSON, the run manifests, the ledgers and the downloads manifests.

## Result

Decision: pass. The sample floor is met, with 11700 matched rows from 95 matched acquisitions against a floor of 30 rows from 10 acquisitions. O1 (pooled agreement) is 0.9915 against a threshold of at least 0.98 and holds. O2 (share of matched rows with |gap_pp| at most 5.0) is 0.9714 against at least 0.95 and holds. O3 (median absolute `ndvi_median` difference) is 0.0023 against at most 0.02 and holds. Summary line from the script: `decision pass: floor met, 11700 matched rows from 95 acquisitions (floor 30 from 10); O1 0.9915 (holds), O2 0.9714 (holds), O3 0.0023 (holds)`.

## Commands

The window for every run is 2022-12-01 to 2023-02-28. Times are UTC and come from the run log `scratch/overlap-runs.txt` (the `scratch/` directory is untracked). The comparison and the commands below ran with `AWS_PROFILE` and the `AWS_*` key variables unset. The CDSE keys were supplied through the environment variables `CDSE_S3_ACCESS_KEY` and `CDSE_S3_SECRET_KEY` and are not recorded here.

1. Earth Search c1 backfill. Run id `20261204T134151Z`, 2026-12-04 13:41:49Z to 18:23:56Z, exit 0. Discovered 95, processed 95, failed 0, rejected 0, skipped_seen 0, skipped by filter 15.

   ```
   uv run wetland-change backfill --start 2022-12-01 --end 2023-02-28 --output-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1
   ```

2. CDSE run 1. Run id `20261204T134158Z`, 2026-12-04 13:41:52Z to 16:05:21Z, exit 2. Discovered 96, processed 86, failed 10, rejected 48, skipped_seen 0.

   ```
   uv run wetland-change backfill-cdse --start 2022-12-01 --end 2023-02-28 --cdse-config config/cdse-overlap.toml --keep-downloads --output-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse
   ```

3. Cache check of the kept files by size and sha3-256 against `cdse/downloads-20261204T134158Z.json`, on 2026-12-05 after the drive was reconnected, with the committed script `docs/research/2026-12-05-cdse-cache-check.py` (sha256 `d5eb59902e01b4252da2078da778db3a08aee9fdcf3d6311d53459e338c8bae8`), run from the st-59c8 worktree root as `uv run python -I <scratch copy of the script> /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse/cdse/downloads-20261204T134158Z.json <worktree root>`, where the scratch copy has the same sha256 as the committed script; the `local_path` values in the record are relative to the repository root. The script prints `items N files_ok M bad K` and exits 1 if any file is missing or fails. Output saved in `scratch/cache-check-run1.txt`: items 87, files_ok 522, bad 0, exit 0. The script reads the sha3-256 multihash of each file with `parse_multihash` from `wetland_change.sources.cdse.download`. The kept cache is deleted after commit, so this script and its output are the audit trail for the check. The downloads manifest holds 87 items and 522 files, and every file has `verified` true.

4. CDSE rerun on the same root with the same flags as run 2. Run id `20261205T032153Z`, 2026-12-05 03:21:45Z to 03:31:31Z, exit 0. Discovered 10, processed 10, failed 0, rejected 0, skipped_seen 134. Its downloads manifest `cdse/downloads-20261205T032153Z.json` holds 10 items and 60 files, all with `verified` true.

5. Comparison script (no run id). 2026-12-05 03:31:45Z to 08:32:15Z, exit 0.

   ```
   uv run python -I docs/research/2026-12-04-cdse-overlap.py \
       --c1-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1 \
       --cdse-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse \
       --cdse-cache scratch/cdse-cache \
       --out-csv docs/research/2026-12-05-cdse-overlap.csv \
       --out-json docs/research/2026-12-05-cdse-overlap.json
   ```

   The log `scratch/overlap-compare.log` has no ERROR lines. It has one transient Earth Search read warning (HTTP code 0 on `S2A_T50JLL_20230205T022545_L2A` B03, retried by GDAL).

## Stopped run and rerun

CDSE run 1 (run id `20261204T134158Z`) ended with 86 of 96 items processed and 10 failed because the external USB drive holding the download cache (`/Volumes/External`, reached through the `scratch/cdse-cache` symlink) disconnected at about 16:04 UTC on 2026-12-04. This was a storage stop and not a content result. The ledger error text of the 10 failed items is a `FileExistsError` on `scratch/cdse-cache` for 9 items and a `RasterioIOError` on a missing `scratch/cdse-cache/.../T50HMK_20230220T021349_SCL_20m.jp2` for 1 item.

Jarrod reconnected the drive on 2026-12-05 ("reconnected external drive continue"). The kept files of run 1 were then verified by size and sha3-256 against `downloads-20261204T134158Z.json`: items 87, files_ok 522, bad 0 (script `docs/research/2026-12-05-cdse-cache-check.py`, step 3 above; output in `scratch/cache-check-run1.txt`). One rerun on the same root (run id `20261205T032153Z`) handled the 10 items: discovered 10, processed 10, failed 0, skipped_seen 134.

The c1 run was unaffected: it ran from 13:41:49Z to 18:23:56Z on 2026-12-04 with exit 0 and no failures. Both CDSE runs are recorded in the ledger (run 1: 86 succeeded, 48 rejected, 10 failed; rerun: 10 succeeded). The comparison used the ledger's latest entry per item, which gives 96 succeeded and 48 rejected over 144 distinct items.

## Code and inputs

| input | value |
|---|---|
| code commit (`git_commit` in the JSON and in all three run manifests) | `834f75b2e73f4266cdfc873a979723f48691fc82` |
| comparison script | `docs/research/2026-12-04-cdse-overlap.py` |
| script sha256 (measured, equal to the JSON `script_sha256`) | `2bcbf24474dd4e62165b253e16d22e7041f86c80ba7a6f9b688a12eef3e3e450` |
| `config/pipeline.toml` sha256 (equal to `config_sha256` in all three run manifests) | `9c726e3dcadbed2ca8cffbfae569accf11ceb7962fcf0fab06f8b4ef4cd8d39e` |
| `config/cdse-overlap.toml` sha256 (equal to `cdse_config_sha256` in both downloads manifests) | `bf60285f226c2e5e39cbdb70b3c4ebf0a1bcaebd4fc74d0fc9369c2c414ffdea` |
| `uv.lock` sha256 (run manifests) | `533bda9d034830070e91ea7f1d9f8d786918226c2b3f77f5764a6e60248b8397` |
| `docs/research/2026-12-05-cdse-overlap.csv` sha256 | `b825361637875c847f78c09afa8e2707923c1c592aa91a7a70e6e438a29da006` |
| `docs/research/2026-12-05-cdse-overlap.json` sha256 | `ab890c828cbcf00961d8aaec6ab73fc9fe21074fee8484911981e87ce7182592` |
| comparison window | 2022-12-01T00:00:00+00:00 to 2023-02-28T23:59:59+00:00 |
| c1 staging root | `/Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1` |
| CDSE staging root | `/Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse` |
| CDSE cache | `scratch/cdse-cache`, symlink to `/Volumes/External/swan-wetland-change/cdse-cache` |

Runtime in the run manifests: Python 3.12.12, GDAL 3.12.2, PROJ 9.8.1, rasterio 1.5.2, numpy 2.5.4, geopandas 1.2.0, pyarrow 26.0.0, package version 0.1.0.

## Item counts

Sources. Earth Search c1: endpoint `https://earth-search.aws.element84.com/v1`, collection `sentinel-2-c1-l2a`, processing baseline 05.09. CDSE: endpoint `https://stac.dataspace.copernicus.eu/v1`, collection `sentinel-2-l2a` (recorded for succeeded items; rejected ledger rows carry no collection), processing baseline N0510.

Totals from the JSON and the run manifests.

| count | Earth Search c1 | CDSE |
|---|---|---|
| discovered (admitted by the run) | 95 | 96 in run 1, 10 in the rerun |
| ledger items (distinct, latest entry) | 95 | 144 |
| succeeded | 95 | 96 |
| failed (latest entry) | 0 | 0 (10 in run 1, all succeeded in the rerun) |
| rejected | 0 | 48 (33 cloud cover, 15 outside AOI) |
| skipped by filter | 15 | 0 |
| skipped_seen | 0 | 0 in run 1, 134 in the rerun |
| matched acquisitions | 95 | 95 |
| acquisitions on one side only | 0 | 1 |

Per tile and relative orbit, latest ledger entry per item (item counts).

| tile | relative orbit | c1 succeeded | CDSE succeeded | CDSE rejected | c1 failed or rejected | CDSE failed |
|---|---|---|---|---|---|---|
| 50HLJ | R060 | 12 | 12 | 6 | 0 | 0 |
| 50HLK | R060 | 12 | 12 | 6 | 0 | 0 |
| 50HMJ | R017 | 15 | 15 | 3 | 0 | 0 |
| 50HMJ | R060 | 12 | 12 | 6 | 0 | 0 |
| 50HMK | R017 | 0 | 0 | 18 | 0 | 0 |
| 50HMK | R060 | 15 | 15 | 3 | 0 | 0 |
| 50JLL | R060 | 14 | 14 | 4 | 0 | 0 |
| 50JML | R060 | 15 | 16 | 2 | 0 | 0 |
| total | | 95 | 96 | 48 | 0 | 0 |

The c1 and CDSE succeeded totals by tile are 50HLJ 12 and 12, 50HLK 12 and 12, 50HMJ 27 and 27, 50HMK 15 and 15, 50JLL 14 and 14, 50JML 15 and 16. The one CDSE item without a c1 counterpart is `S2B_MSIL2A_20221202T021339_N0510_R060_T50JML_20240809T071012` (acquisition 2022-12-02T02:13:39Z R060 T50JML), which has 93 observation rows. Relative orbit and baseline come from the product name in the ledger (`product_uri`, or the item id for rejected CDSE items). The JSON `counts` block gives `c1_only_acquisitions` 0, `cdse_only_acquisitions` 1, `c1_outside_window` 0 and `cdse_outside_window` 0.

## Matched acquisitions and rows

| quantity | count |
|---|---|
| matched acquisitions | 95 |
| matched rows | 11700 |
| two-sided rows (observation rows present on both sides) | 27235 |
| candidate rows excluded by `valid_fraction` (not above 0.8 on both sides) | 4539 |
| rows excluded for fewer than 100 mutually clear pixels (`verify.min_clear_pixels`) | 10996 |
| rows dropped from O3 for a non-finite `ndvi_median` | 0 |

The two-sided rows equal 11700 + 4539 + 10996. The O3 row count used is 11700.

Floor, checked before O1 to O3.

| floor | required | observed | met |
|---|---|---|---|
| matched rows | at least 30 | 11700 | yes |
| distinct matched acquisitions | at least 10 | 95 | yes |

## Rules

| rule | definition | value | exact value | threshold | result |
|---|---|---|---|---|---|
| O1 | pooled agreement over all matched rows | 0.9915 | 68075485/68661971 | at least 0.98 | holds |
| O2 | share of matched rows with abs(gap_pp) at most 5.0 | 0.9714 | 2273/2340 | at least 0.95 | holds |
| O3 | median absolute `ndvi_median` difference | 0.0023 | 1235793/536870912 | at most 0.02 | holds |

Supporting counts. O1: sum of a + b is 586486 over a sum of n of 68661971 mutually clear pixels, 11700 rows. O2: 11365 of 11700 rows are within 5.0 percentage points. O3: 11700 rows used, 0 dropped. Unrounded values: O1 0.991458357640214, O2 0.9713675213675214, O3 0.002301843836903572.

Decision: pass. All three rules hold above the floor. Under the pre-registration, a pass sends ADR 0018 to Jarrod for acceptance, and acceptance is Jarrod's call. ADR 0018 stays Proposed until he decides, and nothing from CDSE enters the output store before then.

## Reported only, not decision inputs

O1 to O3 per layer.

| layer | rows | O1 | O1 holds | O2 | O2 holds | O3 | O3 holds |
|---|---|---|---|---|---|---|---|
| ramsar | 558 | 0.9962 | yes | 1.0000 | yes | 0.0013 | yes |
| dea_waterbody | 11142 | 0.9839 | yes | 0.9699 | yes | 0.0024 | yes |

O1 to O3 per tile. Tile is the Sentinel-2 tile of the matched acquisition.

| tile | rows | O1 | O1 holds | O2 | O2 holds | O3 | O3 holds |
|---|---|---|---|---|---|---|---|
| 50HLJ | 3982 | 0.9938 | yes | 0.9839 | yes | 0.0018 | yes |
| 50HLK | 4072 | 0.9904 | yes | 0.9614 | yes | 0.0029 | yes |
| 50HMJ | 1086 | 0.9854 | yes | 0.9770 | yes | 0.0012 | yes |
| 50HMK | 1796 | 0.9800 | no | 0.9627 | yes | 0.0029 | yes |
| 50JLL | 348 | 0.9898 | yes | 0.9799 | yes | 0.0029 | yes |
| 50JML | 416 | 0.9821 | yes | 0.9639 | yes | 0.0031 | yes |

The 50HMK O1 value is 0.9799886687417776 (exact 3571848/3644785), below 0.98, so the JSON records `holds` false although 4-decimal display shows 0.9800. The per-tile and per-layer values are not decision inputs.

Other reported items.

- SCL class 6 agreement over all matched rows: 0.9863 (exact 67718307/68661971; sum of SCL class 6 a + b is 943664 over a sum of n of 68661971).
- `valid_fraction` difference, c1 minus CDSE, stored observation values. Matched rows (11700): minimum -0.1905, median 0.0, median absolute difference 0.0, maximum 0.1991. Two-sided rows (27235): minimum -1.0, median 0.0, median absolute difference 0.0, maximum 1.0.
- Rows present on one side only: c1 only 0, CDSE only 0.
- Acquisitions present on one side only: c1 only none; CDSE only 1 (`S2B_MSIL2A_20221202T021339_N0510_R060_T50JML_20240809T071012`, 2022-12-02T02:13:39Z R060 T50JML, 93 rows).
- The JSON `reported.excluded_rows` lists each of the 10996 rows excluded for fewer than 100 mutually clear pixels (with n) and each of the 4539 rows excluded by `valid_fraction` (with both values).

## Units and CRS

- Source CRS: EPSG:32750 for Earth Search c1 and for CDSE (the JSON `crs.source` block; the run manifests record `operation_epsg` 32750).
- Operation CRS: EPSG:32750.
- Agreement and shares (O1, O2, SCL class 6 agreement, `valid_fraction`) are fractions.
- `gap_pp` is in percentage points.
- `ndvi_median` and its differences (O3) are dimensionless.
- Pixel counts (a, b, n) are 10 m pixels, the configured resolution.
