# CDSE 2022 gap run, 2026-12-05

## Result

One CDSE backfill run (`backfill-1`, run id `20261205T085838Z`) staged the acquisitions from 2022-01-01 to 2022-11-30 that Collection 1 lacks. It discovered 214, processed 214, failed 0 and rejected 328. All 214 admitted items succeeded, so succeeded + failed = admitted (214 + 0 = 214). The staging check reports 0 violations. The two gap checks ran to exit 0 over the staged rows: the DEA Waterbodies check compared 61 of 61529 rows and the NDVI check against DEA NBART compared 26972 of 62895 rows. The values are reported without a decision. Acceptance of ADR 0018 is Jarrod's call. Nothing entered the output store: the backfill wrote to the staging root `/Users/jarrodbaker/Documents/swan-wetland-change-data/staging/cdse-2022`, and the gap check wrote to `docs/research/` and to the download cache `scratch/cdse-cache`, which it emptied.

## Commands

Both commands were run from the worktree `/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-4048` on branch `story/st-4048`. The CDSE keys came from the environment variables `CDSE_S3_ACCESS_KEY` and `CDSE_S3_SECRET_KEY` and are not recorded in any file. `AWS_PROFILE` and the other `AWS_*` variables were unset. The run files in `scratch/runs/` record start time, end time, exit code, output and log, not the command line, so the two command lines below are as the orchestrator issued them (the backfill flags agree with the run manifest fields `datetime_start`, `datetime_end` and `output_root_override`; the gap-check flags agree with the `inputs` and `outputs` blocks of the gap-check JSON).

Backfill, run 1 (start 2026-12-05T08:58:36Z, end 2026-12-05T12:32:30Z, exit code 0):

```
uv run wetland-change backfill-cdse --start 2022-01-01 --end 2022-11-30 --output-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/cdse-2022
```

Gap check (start 2026-12-05T12:33:07Z, end 2026-12-05T17:09:22Z, exit code 0):

```
uv run python -I docs/research/2026-12-04-cdse-gap-checks.py --staging-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/cdse-2022 --out-csv docs/research/2026-12-05-cdse-gap-checks.csv --out-json docs/research/2026-12-05-cdse-gap-checks.json --download
```

`--out-csv` is a path stem, so the script wrote `2026-12-05-cdse-gap-checks-waterbodies.csv` and `2026-12-05-cdse-gap-checks-ndvi.csv`. The summary line of the gap check, from `scratch/runs/gapcheck.out`:

```
waterbodies: 61 compared (47 within, 14 outside), 61468 skipped; ndvi: 26972 compared (14554 within, 12418 outside), 35923 skipped; downloaded 214, deleted 214
```

## Runs

There was one backfill run, with no interruption and no rerun (as the orchestrator recorded). The staging check finds one run manifest and one downloads manifest.

| run | run id | discovered | processed | failed | rejected | skipped_seen | exhausted | wall time |
|---|---|---|---|---|---|---|---|---|
| backfill-1 | 20261205T085838Z | 214 | 214 | 0 | 328 | 0 | 0 | 3 h 33 min 54 s (12834 s) |

Total backfill wall time: 3 h 33 min 54 s, from 2026-12-05T08:58:36Z to 2026-12-05T12:32:30Z. The gap check ran 4 h 36 min 15 s (16575 s), from 2026-12-05T12:33:07Z to 2026-12-05T17:09:22Z. The two together span 8 h 10 min 46 s from the first start to the last end, of which 37 s lies between the backfill end and the gap-check start. Wall times come from `scratch/runs/*.start` and `*.end`. The run manifest's `finished_at` (2026-12-05T08:58:38.842919+00:00) equals its `started_at` because `backfill-cdse` stamps `finished_at` with the run clock fixed at start (`manifest.finished_at = now` in `src/wetland_change/sources/cdse/backfill.py`, as `pipeline.py` does), so it is not a duration.

The manifest's `started_at` is 2026-12-05T08:58:38.842919+00:00, 2.8 s after the `.start` file's 2026-12-05T08:58:36Z.

## Counts

Code commit: the run manifest records `git_commit` 8ed45ac6fe61f12afd4c9d7950ac790c11bcaff1 (the only manifest). The gap check ran from the same worktree at HEAD 8ed45ac6fe61f12afd4c9d7950ac790c11bcaff1; its `git rev-parse HEAD` is not recorded in `scratch/runs/`, the orchestrator recorded it as that commit, and no commit was made on `story/st-4048` between the claim and the gap check. `git rev-parse HEAD` at the time of writing this report also prints that commit.

Counts use the latest ledger entry per item. The ledger holds 542 rows for 542 distinct items, so each item has one entry:

| count | items |
|---|---|
| admitted (succeeded + failed) | 214 |
| succeeded | 214 |
| failed | 0 |
| rejected | 328 |
| ledger distinct items (admitted + rejected) | 542 |

succeeded + failed = admitted: 214 + 0 = 214. The staging check's second reconciliation agrees: the earliest run discovered 214, plus 0 later-run admitted items not seen in the earliest run, equals 214. The staging root holds 214 observation files with 62895 observation rows, all in `year=2022`, and 215 ledger parts.

Bytes downloaded by the backfill (sum of the `size` of every verified file in the downloads manifests; the staging check counts a file that is not `verified: true` as a violation, and found none):

| run | downloads manifest | items | files | bytes | GB (1e9 bytes) |
|---|---|---|---|---|---|
| backfill-1 | downloads-20261205T085838Z.json | 214 | 1284 | 79450128427 | 79.450 |
| total | 1 manifest | 214 | 1284 | 79450128427 | 79.450 |

## Rejections

Rejected: 328 items, by reason and by tile, from the staging check output. Rejected ledger rows carry no tile, so the check reads it from the `_T<tile>_` token of the item id.

| reason | items |
|---|---|
| cloud | 297 |
| held by c1 | 1 |
| outside AOI | 29 |
| superseded duplicate | 1 |
| total | 328 |

| tile | rejected |
|---|---|
| 50HLJ | 44 |
| 50HLK | 35 |
| 50HMJ | 81 |
| 50HMK | 103 |
| 50JLL | 33 |
| 50JML | 32 |
| total | 328 |

Reason by tile:

| reason | 50HLJ | 50HLK | 50HMJ | 50HMK | 50JLL | 50JML | total |
|---|---|---|---|---|---|---|---|
| cloud | 44 | 35 | 81 | 73 | 32 | 32 | 297 |
| held by c1 | 0 | 0 | 0 | 0 | 1 | 0 | 1 |
| outside AOI | 0 | 0 | 0 | 29 | 0 | 0 | 29 |
| superseded duplicate | 0 | 0 | 0 | 1 | 0 | 0 | 1 |
| total | 44 | 35 | 81 | 103 | 33 | 32 | 328 |

The cloud reason is the scope filter's cloud-cover rule (the item log lines read `cloud (cloud cover N against 20.0)`). The one `held by c1` item is `S2A_MSIL2A_20220322T021351_N0510_R060_T50JLL_20240531T081022`, refused because Collection 1 holds 50JLL 2022-03-22T02:13:51. The one `superseded duplicate` item is `S2B_MSIL2A_20220225T021339_N0510_R060_T50HMK_20240519T152632`, refused with `S2B_MSIL2A_20220225T021339_N0510_R060_T50HMK_20240530T002218` kept. Neither was staged.

## Failed items

None. The latest ledger entry of every admitted item is `succeeded`; the run manifest records `failed` 0 and `exhausted` 0, and the staging check prints `failed items:` followed by `none`.

## Gap checks

The values are reported without a decision. Acceptance of ADR 0018 is Jarrod's call, ADR 0018 stays Proposed, and nothing entered the output store. The checks were not pre-registered (the JSON records `pre_registration: "none: reported checks only (ADR 0018)"`). Script: `docs/research/2026-12-04-cdse-gap-checks.py`, run on the 214 staged acquisitions (62895 observation rows). Operation CRS EPSG:32750, source CRS EPSG:32750. Wet share is in percent of the polygon area and differences are in percentage points; NDVI is unitless and `n_compared` counts 10 m pixels.

Tolerances from the JSON: DEA Waterbodies wet share within 10.0 percentage points of the nearest DEA Waterbodies observation within 3 days; NDVI median within 0.05 (absolute difference, unitless) of DEA NBART on the same SCL-clear pixels. A skipped row is neither within nor outside tolerance.

### Waterbodies check

The waterbodies check covers only the lakes in the script's `LAKES` list (Forrestdale Lake, Lake Clifton, Lake Preston, Thomsons Lake). 61381 of 61529 waterbodies rows are skipped as 'polygon is not a DEA Waterbodies lake in LAKES', so the 61 compared rows come from 148 rows on those four lakes.

|  | rows | compared | within tolerance | outside tolerance | skipped |
|---|---|---|---|---|---|
| total | 61529 | 61 | 47 | 14 | 61468 |

Per tile:

| tile | rows | compared | within tolerance | outside tolerance | skipped |
|---|---|---|---|---|---|
| 50HLJ | 14400 | 28 | 19 | 9 | 14372 |
| 50HLK | 21978 | 33 | 28 | 5 | 21945 |
| 50HMJ | 7865 | 0 | 0 | 0 | 7865 |
| 50HMK | 12640 | 0 | 0 | 0 | 12640 |
| 50JLL | 1496 | 0 | 0 | 0 | 1496 |
| 50JML | 3150 | 0 | 0 | 0 | 3150 |

Per lake:

| lake | rows | compared | within tolerance | outside tolerance | skipped |
|---|---|---|---|---|---|
| (no lake, polygon not in LAKES) | 61381 | 0 | 0 | 0 | 61381 |
| Forrestdale Lake | 65 | 16 | 14 | 2 | 49 |
| Lake Clifton | 25 | 13 | 5 | 8 | 12 |
| Lake Preston | 25 | 15 | 14 | 1 | 10 |
| Thomsons Lake | 33 | 17 | 14 | 3 | 16 |

### NDVI check against DEA NBART

|  | rows | compared | within tolerance | outside tolerance | skipped |
|---|---|---|---|---|---|
| total | 62895 | 26972 | 14554 | 12418 | 35923 |

Per tile:

| tile | rows | compared | within tolerance | outside tolerance | skipped |
|---|---|---|---|---|---|
| 50HLJ | 14775 | 7974 | 4349 | 3625 | 6801 |
| 50HLK | 22506 | 10590 | 5914 | 4676 | 11916 |
| 50HMJ | 7865 | 2419 | 1314 | 1105 | 5446 |
| 50HMK | 12896 | 4090 | 1894 | 2196 | 8806 |
| 50JLL | 1598 | 835 | 589 | 246 | 763 |
| 50JML | 3255 | 1064 | 494 | 570 | 2191 |

Per layer:

| layer | rows | compared | within tolerance | outside tolerance | skipped |
|---|---|---|---|---|---|
| dea_waterbody | 61529 | 25662 | 13696 | 11966 | 35867 |
| ramsar | 1366 | 1310 | 858 | 452 | 56 |

### Skip reasons

Counted by value from the two CSVs. The waterbodies CSV has the columns `scene, tile, lake, polygon_id, layer, pass_datetime, dea_date, day_gap, pipeline_wet_pct, dea_wet_pct, difference_pp, within_tolerance, skip_reason`; the NDVI CSV has `scene, tile, polygon_id, layer, pass_datetime, ndvi_pipeline, ndvi_dea, abs_difference, within_tolerance, dea_item, dea_maturity, n_compared, skip_reason`. A row is skipped when `skip_reason` is not empty; no skipped row has a `within_tolerance` value. The CSV counts equal the JSON counts for every reason.

Waterbodies CSV, 61468 skipped rows:

| skip_reason | rows |
|---|---|
| polygon is not a DEA Waterbodies lake in LAKES | 61381 |
| no DEA Waterbodies observation within 3 days | 56 |
| scene_coverage 0.309 below full coverage 0.99 | 22 |
| valid_fraction N below minimum 0.8 (8 distinct measured values, listed next) | 9 |

The nine `valid_fraction` rows by value: 0.000 x 2; 0.059 x 1; 0.112 x 1; 0.119 x 1; 0.184 x 1; 0.308 x 1; 0.400 x 1; 0.581 x 1.

NDVI CSV, 35923 skipped rows:

| skip_reason | rows |
|---|---|
| fewer than 100 compared pixels | 28191 |
| stored ndvi_median is not finite | 7046 |
| no DEA ARD item for this acquisition | 593 |
| find_nbart_item error: HTTPError | 93 |

NDVI skips by layer (JSON `per_layer`): `dea_waterbody` 35867 of 61529 rows, `ramsar` 56 of 1366 rows.

The 93 `find_nbart_item error: HTTPError` rows are all one acquisition, `S2A_MSIL2A_20220710T021401_N0510_R060_T50JML_20240712T221528` (90 `dea_waterbody` rows, 3 `ramsar` rows). The gap-check log holds one DEA STAC search failure for it, `HTTPError('502 Server Error: Bad Gateway for url: https://explorer.dea.ga.gov.au/stac/search')`, which the script recorded as that skip reason. That acquisition was not rechecked. No row's skip reason is a pixel read fault.

### Downloads and log checks

From the JSON `downloads` block: downloaded 214, deleted 214, refused false (eodata did not refuse access), `keep_downloads` false, `enabled` true. `scratch/cdse-cache` holds no product folder after both runs (the staging check's `cache_dir product folders` count below is 0).

The gap-check download volume is not recorded in bytes. The JSON records counts only and no byte total. Inferred, not counted: the gap check fetched the same 214 items and the same six asset keys per item as the backfill (`make_fetcher` in the gap-check script requests the backfill's six keys), so its volume equals the backfill's checksum-verified 79450128427 bytes (79.450 GB, 1284 files) in the table above. No byte count was taken in the gap-check run itself.

`grep -c` for `429`, `SlowDown` and `quota` returns 0 for `scratch/runs/backfill-1.log` and 0 for `scratch/runs/gapcheck.log`. The gap-check log (12 MB) was searched with grep, not read whole. Its WARNING lines are: the one DEA STAC 502 above; and 25 GDAL range-request failures of the form `Request for <range> failed with response_code=0` on DEA NBART reads, with 2 `HTTP error code: 0 ... Retrying again in 2.0 secs` lines. GDAL retried the requests (`GDAL_HTTP_MAX_RETRY` is set in `src/wetland_change/raster/env.py`). `scratch/runs/backfill-1.log` has 0 WARNING lines.

### Context from the earlier verification report

Context only, not a like-for-like comparison, and no cause is assigned: `docs/research/verification-20261111T175303Z.md` lists 1816 `ndvi_vs_dea_nbart` rows, of which 521 are within 0.05, 158 are outside and 1137 are skipped (158 of 679 compared rows are outside). Those rows are Collection 1 rows from 2026, a different set of acquisitions from the 2022 CDSE rows above (12418 of 26972 compared rows outside).

## Code and inputs

Code commit 8ed45ac6fe61f12afd4c9d7950ac790c11bcaff1 (backfill manifest `git_commit`; gap check HEAD as above). The working tree held only the three untracked gap-check files when this report was written. Package version 0.1.0. Runtime from the manifest: gdal 3.12.2, geopandas 1.2.0, numpy 2.5.4, proj 9.8.1, pyarrow 26.0.0, python 3.12.12, rasterio 1.5.2.

sha256 of the gap-check outputs (re-measured with `shasum -a 256` and equal to the values the orchestrator recorded) and of the report-referenced inputs:

| file | bytes | sha256 |
|---|---|---|
| docs/research/2026-12-05-cdse-gap-checks-waterbodies.csv | 11387162 | b1ae33375ecf5ef7ada99bb4835e6dca689b9129f3c68f1e171ae97c3fc24591 |
| docs/research/2026-12-05-cdse-gap-checks-ndvi.csv | 14403641 | 159ca41e91e30ab69d603f76b921a5374e01d4199567ec630e8746439c234870 |
| docs/research/2026-12-05-cdse-gap-checks.json | 8626 | 364b7d54f29e5a5568b8c045dc7b621f723c45dbb53f147c44eb1eed0434207f |
| config/cdse-backfill.toml | 714 | 35ef14bb1f073a05f46cf4b06a0f411b73128ebdd7601a097a05104c19f2caee |
| config/pipeline.toml | 2209 | 9c726e3dcadbed2ca8cffbfae569accf11ceb7962fcf0fab06f8b4ef4cd8d39e |

The backfill manifest's `config_sha256` is 9c726e3dcadbed2ca8cffbfae569accf11ceb7962fcf0fab06f8b4ef4cd8d39e, equal to the `config/pipeline.toml` sha256 above. Collection recorded in the manifest: `sentinel-2-l2a` (ADR 0018 exception). Endpoint: https://stac.dataspace.copernicus.eu/v1.

## Staging check

`docs/research/2026-12-05-cdse-staging-check.py` reads the staging root and reads nothing else. It is committed with this report (6422 bytes, sha256 `7578a47e004d063fbbbfd57030e3e7b4c8ffb24cf256c78ba00b663a2e2dd841`). The run used a byte-identical scratch copy. Its output was saved to `scratch/staging-check-2026-12-05.txt` from this command:

```
uv run python -I <scratch copy of the script> /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/cdse-2022
```

Source of `docs/research/2026-12-05-cdse-staging-check.py`:

```python
"""Check the CDSE 2022 staging root. Prints plain lines; exits 1 on any violation."""

import glob
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq

LO = datetime(2022, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
HI = datetime(2022, 11, 30, 23, 59, 59, tzinfo=timezone.utc)
violations: list[str] = []


def fail(msg: str) -> None:
    violations.append(msg)
    print(f"VIOLATION: {msg}")


def main(root: Path) -> int:
    print(f"root: {root}")

    # 1. observations
    print("== observations ==")
    subdirs = sorted(p.name for p in (root / "observations").iterdir() if p.is_dir())
    print(f"observations subdirectories: {subdirs}")
    for name in subdirs:
        if name != "year=2022":
            fail(f"observations subdirectory {name} is not year=2022")
    obs_files = sorted(glob.glob(str(root / "observations" / "*" / "*" / "*.parquet")))
    obs_rows = 0
    outside = 0
    for f in obs_files:
        t = pq.read_table(f, columns=["datetime", "item_id"])
        obs_rows += t.num_rows
        for dt in t.column("datetime").to_pylist():
            if dt is None or dt < LO or dt > HI:
                outside += 1
    if outside:
        fail(f"{outside} observation rows have datetime outside {LO.isoformat()} to {HI.isoformat()}")
    print(f"observation files: {len(obs_files)}")
    print(f"observation rows: {obs_rows}")

    # 2. ledger
    print("== ledger ==")
    parts = sorted(glob.glob(str(root / "ledger" / "year=*" / "ledger_*.parquet")))
    if not parts:
        fail("no ledger parts")
    print(f"ledger parts: {len(parts)}")
    rows: list[dict] = []
    for f in parts:
        rows.extend(pq.read_table(f).to_pylist())
    first_run: dict[str, str] = {}
    latest: dict[str, dict] = {}
    for r in rows:
        k = r["item_id"]
        if k not in latest or r["processed_at"] > latest[k]["processed_at"]:
            latest[k] = r
        if k not in first_run or r["run_id"] < first_run[k]:
            first_run[k] = r["run_id"]
    status = Counter(r["status"] for r in latest.values())
    print(f"ledger rows: {len(rows)}; distinct items: {len(latest)}")
    for s in ("succeeded", "failed", "rejected"):
        print(f"{s}: {status.get(s, 0)}")
    other = {s: n for s, n in status.items() if s not in ("succeeded", "failed", "rejected")}
    if other:
        print(f"other statuses: {other}")
    rejected = [r for r in latest.values() if r["status"] == "rejected"]
    # rejected ledger rows carry no tile; fall back to the _T<tile>_ token of item_id
    for r in rejected:
        if r["tile"] is None:
            m = re.search(r"_T(\d{2}[A-Z]{3})_", r["item_id"])
            r["tile"] = m.group(1) if m else "unknown"
    by_reason = Counter((r["error"] or "").split(":", 1)[0] for r in rejected)
    by_tile = Counter(r["tile"] for r in rejected)
    print("rejected by reason:")
    for k, n in sorted(by_reason.items()):
        print(f"  {k} | {n}")
    print("rejected by tile:")
    for k, n in sorted(by_tile.items()):
        print(f"  {k} | {n}")
    cross: dict[str, Counter] = defaultdict(Counter)
    for r in rejected:
        cross[(r["error"] or "").split(":", 1)[0]][r["tile"]] += 1
    tiles = sorted(by_tile)
    print("rejected reason-by-tile:")
    print("  reason | " + " | ".join(tiles) + " | total")
    for reason in sorted(cross):
        cells = [str(cross[reason].get(t, 0)) for t in tiles]
        print(f"  {reason} | " + " | ".join(cells) + f" | {by_reason[reason]}")
    print("failed items:")
    failed = [r for r in latest.values() if r["status"] == "failed"]
    for r in sorted(failed, key=lambda r: r["item_id"]):
        print(f"{r['item_id']} | {r['tile']} | {r['attempts']} | {r['error']}")
    if not failed:
        print("  none")
    admitted = status.get("succeeded", 0) + status.get("failed", 0)
    print(f"admitted (succeeded + failed): {admitted}")

    # 3. run manifests
    print("== runs ==")
    run_files = sorted(glob.glob(str(root / "runs" / "*.json")))
    runs = [json.load(open(f)) for f in run_files]
    if not runs:
        fail("zero run manifests")
    for r in runs:
        print(
            f"run_id={r.get('run_id')} started_at={r.get('started_at')} "
            f"finished_at={r.get('finished_at')} discovered={r.get('discovered')} "
            f"processed={r.get('processed')} failed={r.get('failed')} "
            f"rejected={r.get('rejected')} skipped_seen={r.get('skipped_seen')} "
            f"git_commit={r.get('git_commit')}"
        )
    dl_files = sorted(glob.glob(str(root / "cdse" / "downloads-*.json")))
    print(f"run manifests: {len(runs)}; downloads manifests: {len(dl_files)}")
    if len(dl_files) != len(runs):
        fail(f"downloads manifests ({len(dl_files)}) differ from run manifests ({len(runs)})")
    if runs:
        ordered = sorted(runs, key=lambda r: r.get("started_at") or "")
        earliest = ordered[0]
        earliest_id = earliest.get("run_id")
        later_new = sum(
            1
            for k, r in latest.items()
            if r["status"] in ("succeeded", "failed") and first_run[k] != earliest_id
        )
        print(
            f"admitted: {admitted}; earliest-run discovered {earliest.get('discovered')} "
            f"+ later-run admitted items not seen in the earliest run {later_new} = "
            f"{(earliest.get('discovered') or 0) + later_new}"
        )

    # 4. downloads
    print("== downloads ==")
    tot_items = tot_files = tot_bytes = 0
    for f in dl_files:
        d = json.load(open(f))
        items = d.get("items", [])
        nfiles = sum(len(i.get("files", [])) for i in items)
        size = sum(x.get("size", 0) for i in items for x in i.get("files", []))
        bad = sum(1 for i in items for x in i.get("files", []) if x.get("verified") is not True)
        if bad:
            fail(f"{Path(f).name}: {bad} file entries have verified != true")
        print(f"{Path(f).name}: items={len(items)} files={nfiles} bytes={size} GB={size / 1e9:.3f}")
        tot_items += len(items)
        tot_files += nfiles
        tot_bytes += size
    print(f"total: items={tot_items} files={tot_files} bytes={tot_bytes} GB={tot_bytes / 1e9:.3f}")

    print(f"violations: {len(violations)}")
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
```

Output, `scratch/staging-check-2026-12-05.txt`, verbatim:

```
root: /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/cdse-2022
== observations ==
observations subdirectories: ['year=2022']
observation files: 214
observation rows: 62895
== ledger ==
ledger parts: 215
ledger rows: 542; distinct items: 542
succeeded: 214
failed: 0
rejected: 328
rejected by reason:
  cloud | 297
  held by c1 | 1
  outside AOI | 29
  superseded duplicate | 1
rejected by tile:
  50HLJ | 44
  50HLK | 35
  50HMJ | 81
  50HMK | 103
  50JLL | 33
  50JML | 32
rejected reason-by-tile:
  reason | 50HLJ | 50HLK | 50HMJ | 50HMK | 50JLL | 50JML | total
  cloud | 44 | 35 | 81 | 73 | 32 | 32 | 297
  held by c1 | 0 | 0 | 0 | 0 | 1 | 0 | 1
  outside AOI | 0 | 0 | 0 | 29 | 0 | 0 | 29
  superseded duplicate | 0 | 0 | 0 | 1 | 0 | 0 | 1
failed items:
  none
admitted (succeeded + failed): 214
== runs ==
run_id=20261205T085838Z started_at=2026-12-05T08:58:38.842919+00:00 finished_at=2026-12-05T08:58:38.842919+00:00 discovered=214 processed=214 failed=0 rejected=328 skipped_seen=0 git_commit=8ed45ac6fe61f12afd4c9d7950ac790c11bcaff1
run manifests: 1; downloads manifests: 1
admitted: 214; earliest-run discovered 214 + later-run admitted items not seen in the earliest run 0 = 214
== downloads ==
downloads-20261205T085838Z.json: items=214 files=1284 bytes=79450128427 GB=79.450
total: items=214 files=1284 bytes=79450128427 GB=79.450
violations: 0
cache_dir product folders:
0
```

The `cache_dir product folders:` line and the count after it are not printed by the script (its source has no such line); they were appended to the output file after the script ended. The cache_dir product folder count is 0, as required. The script reported 0 violations.
