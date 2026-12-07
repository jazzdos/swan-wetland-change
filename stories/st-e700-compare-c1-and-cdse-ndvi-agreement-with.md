---
id: st-e700
title: Compare c1 and CDSE NDVI agreement with DEA NBART on the overlap acquisitions
type: spike
priority: P2
complexity: hard
depends_on: []
discovered_from: st-4048
touches: [data/SOURCES.md, docs/research/2026-12-07-cdse-c1-ndvi-pairs.csv, docs/research/2026-12-07-cdse-c1-ndvi-pairs.json, docs/research/2026-12-07-cdse-c1-ndvi-pairs.md, docs/research/2026-12-07-cdse-c1-ndvi-pairs.py, stories/st-e700-compare-c1-and-cdse-ndvi-agreement-with.md, tests/test_cdse_ndvi_pairs.py]
exclusive: false
created: 2026-12-07
updated: 2026-12-07
---

## Description

Proposed by the orchestrator on 2026-12-07 and approved by Jarrod ('do optional'). The st-4048 gap check (docs/research/2026-12-05-cdse-gap-run.md) found 12418 of 26972 compared CDSE 2022 NDVI rows (46 percent) outside 0.05 of DEA NBART on the same SCL-clear pixels. The only Collection 1 figure, 158 of 679 compared rows outside (23 percent) in docs/research/verification-20261111T175303Z.md, comes from one November 2026 date, so the two are not like-for-like and no cause was assigned. The overlap test passed with a median absolute NDVI difference of 0.0023 between CDSE and c1 on 11700 matched rows, so the open question is whether the 46 percent is a property of the check (Sen2Cor L2A against DEA NBART, season, water-dominated polygons) or of the CDSE rows. This story answers it on the overlap acquisitions before st-587f writes CDSE rows into the output store.

Method. Run the NDVI check of docs/research/2026-12-04-cdse-gap-checks.py (tolerance 0.05, the same SCL-clear pixel rule, the same DEA NBART item selection and maturity handling) on both staged overlap roots from st-59c8: /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1 (Earth Search c1) and /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse (CDSE baseline 05.10), window 2022-12-01 to 2023-02-28. Pair rows by acquisition and polygon_id as docs/research/2026-12-05-cdse-overlap.csv does. Each side uses its own SCL and its own stored ndvi_median. The c1 side reads Earth Search COGs. The CDSE side downloads the products again with the project downloader (the overlap cache is gone), verifies them and deletes them after use. The committed 2026-12-04 script and the st-4048 outputs stay byte-identical: the new code is a new dated script under docs/research/ that reuses the check, plus tests.

Constraints. Nothing is read from the output store (st-b6bf blindness); c1 values come only from the overlap-c1 root. No docs/research/verification-*.md other than verification-20261029T131944Z.md and verification-20261111T175303Z.md is opened, no pipeline.yml or verify.yml run log is read, and no claude-mem search or observation tool is used. The st-c911 pre-registration (H1 to H4 and the spearman_min recalibration) is protected: read only identifiers and NDVI fields from staged rows, and compute or print no water area, wet share, z score or rho from any staged root. Frozen paths stay byte-identical (src/wetland_change/catalogue/, src/wetland_change/config.py, src/wetland_change/pipeline.py, src/wetland_change/raster/, src/wetland_change/stats.py, src/wetland_change/mask.py, src/wetland_change/verify/, config/pipeline.toml, .github/workflows/, scripts/fetch_aoi.py). CDSE keys load from 1Password (vault luminosity, item swan-wetland; field credential is the access key, field password the secret) into CDSE_S3_ACCESS_KEY and CDSE_S3_SECRET_KEY with AWS_PROFILE and the AWS_* key variables unset, and are never printed, logged, committed or stored. Symlink data/external from the main checkout and never commit it; run Python that reads downloaded files with -I. There is no decision rule: the values are reported and any follow-up before st-587f is Jarrod's call. The overlap window does not cover the 2022 gap months (January to November); the report says so, and a same-months c1 baseline would be a separate story.

## Acceptance Criteria

- [ ] A new dated script under docs/research/ runs the NDVI check on both overlap roots and writes a paired CSV with one row per acquisition and polygon_id holding the c1 and CDSE stored ndvi_median and the DEA NBART value and absolute difference and within flag and skip reason for each side
- [ ] A dated report under docs/research/ gives for rows compared on both sides the row count and the outside share for c1 and for CDSE and their difference in percentage points and the paired counts (outside on both or CDSE only or c1 only or neither) overall and per layer and per tile
- [ ] The report gives the outside share of the committed 2022 gap-check NDVI CSV by month and by layer computed from that committed CSV only and names the 2022 months the overlap window does not cover
- [ ] The report states the values without a decision and records that any follow-up before st-587f is Jarrod's call
- [ ] docs/research/2026-12-04-cdse-gap-checks.py and the three 2026-12-05 gap-check outputs match the sha256 values recorded in docs/research/2026-12-05-cdse-gap-run.md and no frozen path changes
- [ ] data/SOURCES.md has a row for the new outputs in the same commit and the report records the script sha256 and code commit and commands and run times and download counts (downloaded and verified and deleted)
- [ ] Tests on synthetic rows cover pairing and the both-sides filter and the paired counts with no network and the four gates pass

## Implementation Plan

# st-e700 plan: c1 and CDSE NDVI agreement with DEA NBART on the overlap acquisitions

Worktree: `/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-e700` (branch `story/st-e700`, HEAD 62db218, clean). Main is at 8ea5e42, which adds only the orchestrator note to the story file. Everything below was checked in the worktree on 2026-12-07.

## Verified facts

- `docs/research/2026-12-04-cdse-gap-checks.py` has sha256 `1507263c6dda52268108013369697efe2697f56ac48d460ae16f14198b0f6099`. `git diff 8ed45ac6fe61f12afd4c9d7950ac790c11bcaff1 HEAD` is empty for it and for `src/wetland_change`, `config`, `.github` and `scripts/fetch_aoi.py`, so it is byte-identical to the code commit of the st-4048 gap run.
- `docs/research/2026-12-05-cdse-gap-run.md` records sha256 for the three outputs only: waterbodies CSV `b1ae3337...`, NDVI CSV `159ca41e...`, JSON `364b7d54...`. All three re-measure equal. The report does not record the script's sha256, so AC5 cannot be met literally for the script. The plan covers it in three ways. The new script pins `1507263c...` and refuses to load any other bytes. A test checks the pin against the file. The Phase C report records that hash and the empty `git diff` against 8ed45ac.
- Gap-script names reused by path import: `StagedScene`, `StoredRow`, `NdviRow`, `RunTally`, `item_epsgs`, `local_root`, `_ndvi_skip`, `_scaling_failure`, `_SceneContext`, `_score_row`, `_ndvi_scene_rows`, `count_rows`, `summarise`, `_csv_text`, `make_fetcher`, `load_inputs`, `MEDIAN_TOLERANCE`, `NO_DEA_ITEM`, `NOT_CACHED` and `EODATA_REFUSED`. The script's module attribute `read_stack` is the patch point in tests.
- `read_staging` is not reused. It reads `water_ha_index`, `valid_fraction` and `scene_coverage`, and the st-c911 protection allows only identifier and NDVI fields. The new reader projects the observation parquet to `item_id, polygon_id, aoi_layer, tile, datetime, ndvi_median`. It fills the three unused `StoredRow` fields with NaN; `_score_row` and `_ndvi_skip` never read them.
- The gap script builds CDSE scenes only. A c1 scene is `parse_item(item, collection=cfg.stac.collection, required_assets=cfg.stac.required_assets)`, as `verify/run.py` and the overlap script do. Its hrefs are Earth Search https COGs, read with `RasterioReader`.
- Acquisition keys come from `c1_key` and `cdse_key` in `src/wetland_change/sources/cdse/scope.py`. The label format is `acquisition_label` of `docs/research/2026-12-04-cdse-overlap.py` (`2022-12-27T02:13:41Z R060 T50HMK`). Overlap CSV row order is (sensed, tile, orbit, layer, polygon_id).
- `docs/research/2026-12-05-cdse-overlap.json` counts: 95 matched acquisitions, 1 CDSE-only, 0 c1-only, 0 outside the window, 27235 two-sided rows. Expect about 95 CDSE downloads of about 371 MB each (about 35 GB, deleted one at a time) and several hours of run time. The gap check took 4 h 36 min for 214 scenes; the overlap comparison took 5 h.
- `config/cdse-overlap.toml` has the window 2022-12-01T00:00:00Z to 2023-02-28T23:59:59Z, `cache_dir = "scratch/cdse-cache"`, and the same asset keys and endpoint as `config/cdse-backfill.toml`.
- Both staging roots exist on the internal disk. They were listed, not read. `/Volumes/External` is not mounted and the worktree has no `scratch/`. The disk has 31 GiB free.
- `data/external` is absent in the worktree and present in the main checkout.
- The gates do not cover `docs/research/`. The existing research scripts pass `ruff check`, `ruff format --check` and `mypy` (strict) run on them directly, so the new script must too. The baseline `uv run pytest -q` passes.
- `tests/test_repo_hygiene.py` fails if a research `.md` names a git-ignored `scratch/*.py` or `scratch/*.sh` script. `tests/test_cdse_gap_checks.py` and `tests/test_cdse_overlap.py` glob `*-cdse-gap-checks.py` and `*-cdse-overlap.py`, and the new name matches neither.

## Phases (as the orchestrator note sets them)

- **Phase A, build-flow (the batches below).** Adds the new script `docs/research/2026-12-07-cdse-c1-ndvi-pairs.py` and `tests/test_cdse_ndvi_pairs.py`. Tests use synthetic rows and stubs only. Nothing uses the network or keys, the script is never run against real roots, and no staging root is read. Then kit:verify, and the orchestrator commits on `story/st-e700`. The commit must exist before Phase B, so the run records a code commit that contains the script.
- **Phase B, orchestrator only.** Runs the script once over both roots with `--download`.
- **Phase C, build-flow, filed after Phase B.** The report, the `data/SOURCES.md` row and the pinning tests. Its task prompt is below. It is not in `batches`, because build-flow would run it before the outputs exist.

## Phase A design (script API)

1. Loader. `load_gap_checks(path=GAP_SCRIPT, *, sha256=GAP_SCRIPT_SHA256)` raises `ValueError` on a hash mismatch. It registers the module in `sys.modules` under `research_cdse_gap_checks_for_ndvi_pairs` before exec. The module-level `gap = load_gap_checks()`.
2. Constants. `SCRIPT_RELPATH`, `GAP_SCRIPT_RELPATH`, `GAP_SCRIPT_SHA256`, `GAP_NDVI_CSV_RELPATH`, `GAP_NDVI_CSV_SHA256 = 159ca41e...`, `WINDOW_START`, `WINDOW_END`, `GAP_MONTHS` (2022-01 to 2022-11), `STAGED_COLUMNS`, `NO_STORED_ROW = "no stored row for this polygon on this side"` and `PRE_REGISTRATION`.
3. Staging reader. `read_staged_observations` (projected columns) and `read_side(root, *, name, collection, key_of)` returning `Side` (name, succeeded, scenes keyed by `AcquisitionKey`, outside_window, source_epsgs). It applies the window filter and checks the collection. A duplicate key or a duplicate row raises `ValueError`.
4. Pairing and counts. `match_acquisitions`, `acquisition_label`, `SideValue`, `PairedRow` and `pair_rows`, which takes the stored ndvi_median from staged rows and sets `NO_STORED_ROW` for a polygon a side lacks. Also `both_sides`, `both_stored_count`, `paired_counts` (rows, outside and share per side, `difference_pp = 100*(cdse_outside - c1_outside)/rows`, outside both, CDSE only, c1 only, neither, `dea_item_differs`) and `grouped_counts`.
5. Gap CSV breakdown. `read_gap_ndvi_csv` (sha256-checked) and `gap_csv_breakdown` (total, by_month, by_layer). `window_months()` returns 2022-12, 2023-01 and 2023-02. `months_not_covered()` returns 2022-01 to 2022-11.
6. Scene paths (batch 2). `c1_scene_rows` follows the steps of `gap._ndvi_scene_rows` without the cache or download, with the same skip reasons in the same order. The CDSE side calls `gap._ndvi_scene_rows` unchanged with `keep_downloads=False`. `DownloadCounts` and `counting_fetcher` count verified products, files and bytes from the downloader's `DownloadRecord` list.
7. Run and outputs (batch 2). `run()` refuses identical roots and a root inside the configured output root. It walks the matched acquisitions in key order, c1 first and then CDSE, and never touches one-sided acquisitions. Outputs are `PAIR_COLUMNS` with the CSV writer from `gap._csv_text`, and a strict JSON from `report()`. `write_outputs` writes nothing on a fault.
8. CLI (batch 2). `main()` takes `--c1-root`, `--cdse-root`, `--out-csv` and `--out-json` (all required), plus `--cdse-cache`, `--download`, `--config` (default `config/pipeline.toml`), `--cdse-config` (default `config/cdse-overlap.toml`) and `--gap-ndvi-csv` (default the committed CSV, resolved from the script's location). Exit codes: 0 when written, 1 for `--download` without keys (before anything else), 2 for argparse or root errors, 3 when eodata refused access (outputs still written). It prints one summary line.

## What each test proves (tests/test_cdse_ndvi_pairs.py)

- Loader tests prove the reuse is by import of the byte-identical 2026-12-04 script and that a changed file is refused (AC1, AC5).
- The gap-run hash test proves the three 2026-12-05 outputs match the sha256 and byte sizes in the gap-run md (AC5).
- Reader tests prove that only identifier and NDVI columns are read, with staged water and valid values never reaching the rows. They also cover the window filter, the collection check and duplicate refusal (constraints).
- Pairing, filter and count tests run on synthetic rows: union pairing, the `NO_STORED_ROW` side, the both-sides filter, paired counts with the CDSE-minus-c1 sign, and groups per layer and per tile (AC7).
- The breakdown test on the committed gap CSV reproduces the gap-run md totals (26972 compared, 12418 outside; dea_waterbody 25662/11966; ramsar 1310/452). The uncovered-months test returns 2022-01 to 2022-11 (AC3).
- c1-path tests show the c1 scene goes through verify's lookup and scene check with the same arguments and skip reasons as the CDSE path (AC1 "same check").
- Download tests show that downloaded, verified, files, bytes and deleted are counted, that a folder is deleted after its scene, that an existing folder is kept, and that an auth refusal ends in exit 3 with outputs written (AC6 counts).
- Output tests show one CSV row per acquisition and polygon_id with every per-side column, a strict JSON, no water or wet or rho key anywhere, and no keys in the output (AC1, constraints).
- CLI tests cover `--help` under `-I` (exit 0), a URL root (exit 2), missing keys (exit 1 with nothing called) and the summary line.

## Phase B: orchestrator run (not a build task)

Run from the worktree, after the Phase A commit.

1. Pre-run checks:
   - `ln -s /Users/jarrodbaker/Documents/swan-wetland-change/data/external data/external` (never commit it).
   - `git status --short` is empty. Record `git rev-parse HEAD`.
   - `shasum -a 256 docs/research/2026-12-04-cdse-gap-checks.py docs/research/2026-12-05-cdse-gap-checks-ndvi.csv docs/research/2026-12-05-cdse-gap-checks-waterbodies.csv docs/research/2026-12-05-cdse-gap-checks.json docs/research/2026-12-07-cdse-c1-ndvi-pairs.py > scratch/runs/pre-sha256.txt` (after `mkdir -p scratch/runs scratch/cdse-cache`).
   - `find scratch/cdse-cache -mindepth 1 | wc -l` prints 0, and `df -h .` shows at least 10 GiB free.
   - `uv run python -I docs/research/2026-12-07-cdse-c1-ndvi-pairs.py --help` exits 0.
   - Check the keys without printing them: `[ -n "$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)" ] && echo access-key-ok`, and the same for `label=password`.
2. Run, in the background, once:
   ```
   D=$(date -u +%F)
   ( unset AWS_PROFILE AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN AWS_DEFAULT_REGION AWS_REGION
     CDSE_S3_ACCESS_KEY=$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)
     CDSE_S3_SECRET_KEY=$(op item get swan-wetland --vault luminosity --fields label=password --reveal)
     export CDSE_S3_ACCESS_KEY CDSE_S3_SECRET_KEY
     date -u +%FT%TZ > scratch/runs/pairs.start
     uv run python -I docs/research/2026-12-07-cdse-c1-ndvi-pairs.py --c1-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1 --cdse-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse --cdse-cache scratch/cdse-cache --out-csv docs/research/$D-cdse-c1-ndvi-pairs.csv --out-json docs/research/$D-cdse-c1-ndvi-pairs.json --download > scratch/runs/pairs.out 2> scratch/runs/pairs.log
     echo $? > scratch/runs/pairs.exit
     date -u +%FT%TZ > scratch/runs/pairs.end )
   ```
   - D is the UTC date at launch. If the run crosses midnight UTC, keep D, and the report states both dates.
   - Watch the log for `429`, `SlowDown`, `quota` and `refused access`.
   - Exit 3 means eodata refused access. The outputs are written, so park the story with the counts.
   - Any other non-zero exit means nothing was written. Inspect the log, rerun once if the cause is transient, and record both runs.
3. Post-run checks:
   - `find scratch/cdse-cache -mindepth 1 -maxdepth 1 | wc -l` prints 0.
   - The JSON `downloads` shows downloaded = verified = deleted, which should equal the matched acquisitions (expected 95), and `refused` false.
   - Re-run the sha256 command into `scratch/runs/post-sha256.txt`. Apart from the two new outputs it must equal the pre-run file.
   - `git status --short` shows only the two new outputs untracked.
   - `grep -c WARNING scratch/runs/pairs.log`.
   - Hand to Phase C with D, the code commit and the `scratch/runs/pairs.*` files.

## Phase C task (file as a separate build-flow after Phase B; do not run before the outputs exist)

Task id `e700-report`. The prompt, self-contained:

> Work only in `/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-e700` (branch `story/st-e700`). The orchestrator ran `docs/research/2026-12-07-cdse-c1-ndvi-pairs.py` once and gives you: the date D, the code commit, the outputs `docs/research/<D>-cdse-c1-ndvi-pairs.csv` and `.json`, and `scratch/runs/pairs.{start,end,exit,out,log}`, `pre-sha256.txt` and `post-sha256.txt`.
>
> Write three things:
> 1. The report `docs/research/<D>-cdse-c1-ndvi-pairs.md`.
> 2. One `data/SOURCES.md` table row.
> 3. Pinning tests appended to `tests/test_cdse_ndvi_pairs.py`.
>
> Every number must come from the JSON, the CSV or the scratch/runs files; none is computed by hand.
>
> Rules:
> - Never load keys, never run the script, and never read the staging roots under `/Users/jarrodbaker/Documents/swan-wetland-change-data` or any output store.
> - Never open a `docs/research/verification-*.md` other than `verification-20261029T131944Z.md` and `verification-20261111T175303Z.md`. You need neither: quote the c1 2026 figure (158 of 679 compared rows outside) from `docs/research/2026-12-05-cdse-gap-run.md`.
> - Read no pipeline.yml or verify.yml run log and use no claude-mem tool.
> - Report no water area, wet share, z score or rho.
> - Never name a `scratch/*.py` or `scratch/*.sh` script in the report (`tests/test_repo_hygiene.py`).
> - Do not commit and do not edit `stories/`.
> - Write flat prose with no em dashes and headers that name their content.
>
> Report sections:
> - **Result.** For rows compared on both sides: the row count, outside count and share for c1 and for CDSE, and the difference in percentage points (CDSE minus c1). Then the paired counts: outside on both, CDSE only, c1 only, neither.
> - **Method.** The tolerance is 0.05. Pixels are SCL-clear, using each side's own SCL and its own stored ndvi_median. DEA NBART items are chosen and their maturity handled as in `wetland_change.verify.ndvi`. Rows are paired by acquisition and polygon_id. Only identifier and NDVI fields are read from the staged rows.
> - **Commands.** The exact command line, start and end UTC times, wall time and exit code. Note that keys came from the environment and are not recorded.
> - **Both-sides tables.** Overall, per layer and per tile. Columns: rows, c1 outside, c1 share, CDSE outside, CDSE share, difference pp, outside both, CDSE only, c1 only, neither.
> - **Context.**
>   - Rows with a stored row on both sides (the JSON `both_stored_rows`), compared with the overlap JSON `counts.two_sided_rows` 27235 and `matched_acquisitions` 95. Read only the `counts` block of `docs/research/2026-12-05-cdse-overlap.json`.
>   - `dea_item_differs`.
>   - Per-side totals and skip reasons.
>   - The one-sided acquisitions.
> - **2022 gap-check context.** A table by month and one by layer from the JSON `gap_2022` block, stated as computed from the committed `docs/research/2026-12-05-cdse-gap-checks-ndvi.csv` only. Name the 2022 months the overlap window does not cover, January to November 2022 (the window covers December 2022 to February 2023). Say that a same-months c1 baseline would be a separate story.
> - **Downloads.** Downloaded, verified products, files, bytes, deleted and refused, and the empty cache check.
> - **Code and inputs.**
>   - The script sha256 and code commit.
>   - The gap-script sha256 `1507263c6dda52268108013369697efe2697f56ac48d460ae16f14198b0f6099`. Note that the gap-run md does not record it, and that `git diff --exit-code 8ed45ac6fe61f12afd4c9d7950ac790c11bcaff1 -- docs/research/2026-12-04-cdse-gap-checks.py` is empty.
>   - The three 2026-12-05 outputs equal to the sha256 recorded in `docs/research/2026-12-05-cdse-gap-run.md`.
>   - The frozen paths unchanged (`git diff --exit-code $(git merge-base HEAD main) -- src/wetland_change/catalogue src/wetland_change/config.py src/wetland_change/pipeline.py src/wetland_change/raster src/wetland_change/stats.py src/wetland_change/mask.py src/wetland_change/verify config/pipeline.toml .github/workflows scripts/fetch_aoi.py`).
>   - The sha256 of the new CSV and JSON. Operation CRS EPSG:32750 and source CRS from the JSON. Units.
> - **Decision.** None. The values are reported without a decision rule, and any follow-up before st-587f is Jarrod's call.
>
> `data/SOURCES.md` row (7 columns):
> - Source: "c1 and CDSE NDVI pairs against DEA NBART on the overlap acquisitions (st-e700)".
> - URL: n/a (derived from the Earth Search sentinel-2-c1-l2a, CDSE eodata and DEA NBART rows above).
> - Licence: Copernicus Sentinel data terms (free, open). CC BY 4.0 for DEA NBART values. The CSV holds only Ramsar site ids (DBCA-010, CC BY-NC 4.0) and DEA Waterbodies ids (CC BY 4.0), with no geometry or names.
> - Fetched: D.
> - sha256: the CSV and JSON hashes, with the script sha256 and code commit.
> - CRS: EPSG:32750, NDVI unitless.
> - redistribute_public: true.
>
> Tests to append:
> - (a) Recompute `paired_counts`, `grouped_counts` per layer and per tile, and `both_stored_count` from the committed paired CSV with the script's functions, and assert they equal the JSON.
> - (b) `gap_csv_breakdown(read_gap_ndvi_csv(...))` equals the JSON `gap_2022` blocks.
> - (c) The JSON downloads values are pinned: downloaded = verified = deleted, and refused false.
> - (d) The report text contains the headline figures exactly as formatted, plus the script sha256 and code commit.
> - (e) The sha256 of the CSV and JSON equal the values in the new `data/SOURCES.md` row.
>
> Then run the four gates one per line (`uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q`) and the frozen-path diff, each with exit 0. Report back without committing. The orchestrator commits the report, both outputs, the SOURCES row and the tests together.

## AC mapping

- AC1: script and paired CSV (A1, A2, Phase B).
- AC2: report both-sides figures (Phase C, from JSON `both_sides`).
- AC3: gap CSV by month and by layer, and uncovered months (A1 functions, Phase B JSON, Phase C report).
- AC4: no decision (Phase C).
- AC5: hash pins and tests (A1), and the frozen-path diff (verification in A1, A2 and C).
- AC6: SOURCES row and report records (Phase C); download counts come from the JSON (A2).
- AC7: synthetic tests and the four gates (A1, A2).

## Implementation Notes

- 2026-12-07T04:22:11.784Z: Orchestrator, 2026-12-07. Split as in st-4048. Phase A (build-flow): the new dated script under docs/research/ and its tests, synthetic rows only, no network, no run of the script, no keys, no staging-root reads beyond what tests fake. Phase B (orchestrator only): load the CDSE keys and run the script once over both overlap roots with downloads, from the worktree, recording commands, times and exit codes. Phase C (build-flow): the report and the data/SOURCES.md row from the run outputs, plus any test that pins the report figures. Build agents never load keys, never run the script against real roots, never commit, never edit stories/. Facts checked 2026-12-07: both staging roots exist on the internal disk (/Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1 and overlap-cdse); /Volumes/External is not mounted, so the overlap CDSE cache is unavailable and the CDSE side downloads again. The 2026-12-04 gap-check script has read_staging(root, collection=...), cdse_scene, _ndvi_from_check, _score_row, _ndvi_scene_rows, ndvi_rows, make_fetcher and ndvi_csv_text; reuse by import from its path or by a documented copy, without editing it. The new script needs a c1 scene path (Earth Search item to SceneItem) because the 2026-12-04 script builds CDSE scenes only.
- 2026-12-07T05:15:00.873Z: 2026-12-07: Phase A committed on story/st-e700 as e71260f (docs/research/2026-12-07-cdse-c1-ndvi-pairs.py, tests/test_cdse_ndvi_pairs.py); four gates pass (2234 passed). Deviations accepted by the orchestrator: the JSON key test exempts the layer identifier dea_waterbody; report() keeps an unused settings parameter; the docstring keeps noqa E501 for the run command. Phase B launched 2026-12-07T05:14:47Z from the worktree with --download over both overlap roots; pre-run sha256 of the gap-check script (1507263c...) and the three 2026-12-05 outputs match; cache empty; 30 GiB free. A stale lease during this multi-hour run is expected; re-claim re-attaches to the worktree.
- 2026-12-07T13:35:34.814Z: 2026-12-07: Phase B run finished 2026-12-07T13:34:26Z, exit 0, one run (started 05:14:47Z, code commit e71260f). Summary: both sides 12254 rows compared; c1 outside 4415 (36.0%), CDSE outside 4392 (35.8%), difference -0.2 pp; outside both 4148, CDSE only 244, c1 only 267, neither 7595. Downloads 95 downloaded, 95 verified, 95 deleted (570 files, 36635729635 bytes), refused false; cache empty after the run; pre and post sha256 of the gap-check script, the three 2026-12-05 outputs and the new script identical. One DEA STAC lookup timed out for the CDSE side of 2023-02-25 T50JLL, so its 26 c1-compared rows are not in the both-sides set. Phase C (report, SOURCES row, pinning tests) launched in build-flow.

## Questions
