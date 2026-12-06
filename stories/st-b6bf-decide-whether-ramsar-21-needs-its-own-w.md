---
id: st-b6bf
title: Decide whether ramsar-21 needs its own water setting after its agreement failure on 2026-11-11
type: spike
priority: P3
complexity: hard
depends_on: []
discovered_from: st-a32a
touches: [LEARNINGS.md, config/pipeline.toml, docs/decisions/0014-ramsar-21-water-setting.md, docs/research/2026-11-12-ramsar-21-confirm.py, tests/test_config.py]
exclusive: false
created: 2026-11-12
updated: 2026-12-06
parked_complexity: hard
---

## Description

GitHub issue #2, the one ramsar water failure. On the 2026-11-11 pass ramsar-21 on tile 50HLJ scored agreement 0.8539 against its agreement_min of 0.91 on 3,299 mutually clear pixels (global setting MNDWI above -0.1). The pipeline calls 0.7051 of those pixels wet and DEA WO calls 0.5608 wet, a gap of +14.43 pp, and SCL class 6 agrees with WO at 0.8369. Under ADR 0008 an agreement failure on a ramsar polygon fails the run, so this row is a legitimate alert and stays one after st-a32a.

Context. ramsar-21 passed agreement on all six measured dates from 2026-09-12 to 2026-10-29 (docs/research/2026-11-05-wet-area-gap.csv). Its NDVI median moved from -0.808 on 2026-10-29 to -0.052 on 2026-11-11, so the polygon is drying, and the over-call against WO appeared as it dried. This is the pattern found for ramsar-12 (LEARNINGS.md 'ramsar-12 wet area gap': the extra wet pixels sit on the polygon edge and are mostly SCL class 4 or 5). The st-2a78 pre-registration notes that the dry end of the season was covered only by seen rows. Evidence file: /Users/jarrodbaker/Documents/swan-wetland-change/scratch/issue-2-repro/verification-20261111-scenes-20261112T032325Z.json (untracked, absolute path).

What this story decides, with the ADR 0005 mechanism and the st-2a78 method: whether ramsar-21 gets a per-polygon override in config/pipeline.toml. The seen row and the six seen dates only nominate candidates. The decision is made on a confirmatory sample of passes not yet seen for ramsar-21, by rules written into LEARNINGS.md before the script exists: a minimum sample (at least 6 confirmatory rows on at least 3 acquisition dates after 2026-11-01, inside DEA's WO retention), the clause (absolute wet gap of 5.0 pp or less at the chosen setting on every confirmatory row), a gain over the global setting, no over-correction, and an agreement_min by the ADR 0005 convention that is at least 0.91. If the minimum sample does not exist yet when the story is planned, park it with the count of passes available and the date by which three are expected, because the drying season has only begun. DEA WO is unvalidated, so the result measures consistency with WO and not accuracy.

No limit is loosened without the confirmatory sample. The outcome is recorded in an ADR as decided by the pre-registered rule under Jarrod's request to complete the outstanding work and not yet approved by Jarrod.

## Acceptance Criteria

- [ ] LEARNINGS.md holds a pre-registration section for this story committed before the research script: disclosure of the seen rows and the candidate settings and the confirmatory sample and the numbered decision rules
- [ ] The confirmatory sample has at least 6 ramsar-21 rows on at least 3 acquisition dates after 2026-11-01 or the story is parked with the count available
- [ ] docs/research holds the script and its CSV and text summary with gap and agreement per row at the global setting and at each candidate and at SCL class 6
- [ ] An override for ramsar-21 is added to config/pipeline.toml only if every pre-registered rule holds and otherwise the global setting stays and the failed rule ids are recorded
- [ ] An ADR records the outcome with evidence files and sha256 values and a status line saying it is not yet approved by Jarrod
- [ ] ruff check and ruff format --check and mypy and pytest all exit 0

## Implementation Plan

# st-b6bf plan, 2026-12-04 pass: Phase A (script and decision tests), one status run, then Phase B or re-park

## 0. Facts checked in the worktree (story/st-b6bf at ed1ba22, equal to main)

- LEARNINGS.md `## Pre-registered hypotheses (st-b6bf, 2026-11-14)` is lines 361 to 443 and is identical to its text in 6cd8c66. `## Spike results` is line 444. `## Live run findings` is line 909.
- docs/research/2026-11-12-ramsar-21-confirm.{py,csv,txt} and docs/decisions/0014-ramsar-21-water-setting.md do not exist. The ADRs present are 0001 to 0013 and 0016 to 0018.
- config/pipeline.toml: global setting mndwi -0.1 with agreement_min 0.91; overrides for ramsar-15, ramsar-28 and ramsar-56 and none for ramsar-21; stac.cloud_cover_max 20.0; verify.min_clear_pixels 100; aoi.operation_epsg 32750. Since 6cd8c66 only a `[catalogue]` comment has changed.
- None of the modules the pre-registration names has changed since 6cd8c66: catalogue/search.py (`discover`), verify/wo.py (`find_wo_href`, `WO_EXCLUDE`, `WO_WET`, `dea_reader`, `wo_check`), windows.py (`plan_window`), stats.py (`rasterise`, `water_pixels`), mask.py (`clear_mask`), raster/read.py (`read_stack`) and raster/scaling.py. pipeline.py changed only in `score_changes`, so the `process_scene` guards and `SceneGridError` still read as the pre-registration describes.
- Seen values. docs/research/2026-11-05-wet-area-gap.csv holds the six ramsar-21 rows: n 5,756 to 5,885, with gap_pp as floats. In docs/research/2026-11-12-issue-2-repro-20261111.json (sha256 9b53bbd3...a26a, as recorded) the 2026-11-11 seen row is the single `water_vs_dea_s2_wo` check with detail.polygon_id ramsar-21 and detail.item S2B_T50HLJ_20261111T022009_L2A: n 3299, wet_area_diff_pp 14.42861473173689, which is a-b = 476.
- tests/test_config.py::test_repo_config_water_overrides_match_learnings asserts the exact set of override ids, so a ramsar-21 override must also update that test (Phase B). tests/test_ramsar21_preregistration.py::test_no_ramsar_21_override_before_adr_0014 skips once ADR 0014 exists. Its docstring hands that check to tests/test_config.py.
- `uv run mypy <script>` (strict) and `uv run ruff check|format --check <script>` work on a docs/research script given by path. I checked this on the ramsar-12 script.
- The worktree has no data/external. The Ramsar layer is at /Users/jarrodbaker/Documents/swan-wetland-change-data/aoi/dbca_010_ramsar_sites.geojson.
- `load_fixture_item(local=False)` in tests/conftest.py, passed through `parse_item`, gives a SceneItem's metadata: band scale 0.0001, offset -0.1, nodata 0, and the fixture XML's ESA Q 10000 and A -1000. Fake readers can serve synthetic arrays for those hrefs, so the Phase A tests read no pixel of any real scene.
- Planner disclosure (for ADR 0014). This pass read only code, the st-b6bf section, the six seen CSV rows, the seen JSON's ramsar-21 checks, ADR 0010, the ramsar-12 Spike results entry, commit subjects, and `git diff 6cd8c66 HEAD` limited to config/pipeline.toml and src/wetland_change/pipeline.py. It opened no verification-*.md, no output store object and no run log, made no network call and used no memory tool. `uv run --offline` created the gitignored .venv in the worktree, and one offline Python call read the Thomsons fixture clip to size a test. That clip is 50HLK on 2026-10-27, not ramsar-21.

## 1. Script design: docs/research/2026-11-12-ramsar-21-confirm.py

- Pure core. Constants from the pre-registration. Fraction arithmetic on integer counts (n, a, b, pipeline_wet, wo_wet) per row and setting. Settings: -0.10 (global), the six candidates -0.05 to +0.20, and scl6, which is for context only.
- Reproduction gate. It reads the seven seen items at -0.10 and compares them against the recorded n (exact match) and gap_pp (within 0.01 pp, exact). The six recorded rows come from the wet-area-gap CSV and the seventh from the issue-2 JSON. A 'no WO item' row is left out and does not fail the gate. Any other failure stops the run before any confirmatory read, with exit 3 and no file.
- Sample. `discover` runs with the pre-registered arguments over 2026-11-12T00:00:00Z to 2026-12-31T23:59:59Z. Items are probed one UTC date at a time in ascending order. The close falls on the first date that brings the count to at least 6 rows on at least 3 dates, and every item of that date is probed. Later items are listed as 'acquired after the close' and are never read. If the minimum is not met, the close is 2026-12-31. The sample is closed when today (UTC) is after the closing date. A decision run is allowed from the closing date plus 2 days.
- `status` mode. Seen rows are counted at -0.10 only. For each confirmatory item, the probe reads only what the row test needs: the guards (grid and item EPSG, scale and offset against the ESA XML), the window, the WO lookup, the two grids, then green, nir, swir16 and SCL (not red) and the WO raster, giving n. It computes no index, wet share, agreement or gap, prints the item statuses and counts, and writes no file.
- `decide` mode. It runs the gate, then the same status-level probe to recompute the close. It refuses with exit 4 and writes no file if the sample has not closed or today is before the closing date plus 2 days. Otherwise it re-reads the row items with `read_stack`, checks that each n is unchanged, and counts every setting for the gate-passed seen rows and the confirmatory rows. It then applies the selection and R1 to R6 in exact rational arithmetic, compares the result with the last status output (`--last-status`), and writes the CSV and the TXT only at the end. The TXT ends with the pre-registered outcome lines.
- Exit codes: 0 ok, 3 gate failed, 4 decision refused. Any exception exits non-zero and writes nothing.

## 2. Phase A, three sequential build-flow batches (all edit the same two files)

New files: docs/research/2026-11-12-ramsar-21-confirm.py and tests/test_ramsar21_confirm.py. No other file changes.

1. A1, foundation: constants, Setting, Role, Counts, SettingRow, `date_from_item_id`, `load_recorded_seen`, `compare_seen`, GateRow and GateResult, DropReason and SampleEntry, `find_close`, `sample_close`, `is_closed`, `earliest_decision_date`, `decision_allowed`, `format_status`, `parse_status`, `compare_status`. Tests and what they prove:
   - Constants equal the pre-registration and the repository config.
   - SEEN_ITEMS equals the ids pinned by tests/test_ramsar21_preregistration.py.
   - Counts rejects inconsistent counts and gives exact Fraction gap and agreement.
   - The loader returns the seven committed seen values in order and fails loudly on a missing or duplicated row.
   - The gate needs an exact n and a gap within 0.01 pp: the boundary 2.01 against 2.00 passes and 2.02 fails. n 3299 with a-b 476 reproduces the 2026-11-11 row. A left-out row does not fail the gate.
   - The close: one row per date closes on the 6th date; two rows per date close on the 3rd; every row of the closing date counts; a sample that never meets the minimum gets no close. Closed, earliest-run and allowed values are checked at D, D+1 and D+2 and at the window end.
   - The status text lists each item and its status, the counts and the close. Its item lines hold no gap, agreement or wet value. On a gate failure it lists no confirmatory item. parse_status and compare_status round-trip and report added, removed and changed items and a changed closing date.
2. A2, decision: `rows_at`, `pooled_agreement`, `mean_abs_gap_pp`, `mean_signed_gap_pp`, `agreement_floor`, `check_rows`, `select_threshold`, RuleValues and `evaluate_candidate`, Decision and `decide`, `outcome_lines`, `override_toml`, the CSV (`COLUMNS`, `write_rows`, `load_rows`, `split_roles`) and `build_report`. Tests and what they prove:
   - Selection takes the lowest exact mean absolute gap. Ties go to the lower threshold, including a case where float means would pick the other candidate.
   - The agreement floor is exact at the hundredth boundary.
   - Each of R2 to R6 fails alone. The boundaries (5.0 pp, 0.005, two thirds with strict wins, 2.0 pp, a floor of exactly 0.91) pass.
   - R1 gives an inconclusive keep-global with context values. Zero rows gives no selection.
   - R6 pools only the seen rows given, that is the gate-passed ones, plus the confirmatory rows. The Sept to Oct seen-row check is reported.
   - Invalid row sets raise.
   - The outcome lines and the override table are exact, and the table loads through `load_config` as the expected WaterSetting.
   - The CSV round-trips exactly, with LF line endings and sorted rows, and an edited derived column raises.
   - The report carries every row at all 8 settings, the gate, the dropped items, the status differences, the CRS and units, R1 to R6, and ends with the outcome lines.
3. A3, raster reads, orchestration and CLI: RowPixels, ItemProbe, the Measurer protocol, LiveMeasurer (`probe(scene, *, keep_pixels)`, `count`), `read_clear_inputs`, `count_setting`, `run_gate`, `probe_sample`, `run_status`, `run_decision`, `check_config`, `open_live_inputs`, `build_parser`, `main` and the final module docstring. Tests use synthetic scene arrays and fakes only. They prove:
   - The status probe never reads red and never calls water_pixels or count_setting, and it gives the same n as the decision probe.
   - The drop reasons (no window, no WO item, grid differs, fewer than 100) and the raising guards: an EPSG mismatch or a scaling mismatch raises before any pixel read.
   - count_setting's counts are exact.
   - Orchestration: the gate runs first and a gate failure reads no confirmatory item. Status and refused decision runs count no confirmatory setting. Items after the close are never probed. An allowed decision run counts all 8 settings for the right items and stops if n changes between reads.
   - check_config accepts the repository config and rejects drift.
   - main writes the CSV and the TXT only on exit 0, and the parser requires its arguments.
   - Importing the script does no file or network I/O.

Verification for every batch, from the worktree, one command per line:
```
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run mypy src scripts
uv run pytest -q
uv run ruff check docs/research/2026-11-12-ramsar-21-confirm.py
uv run ruff format --check docs/research/2026-11-12-ramsar-21-confirm.py
uv run mypy docs/research/2026-11-12-ramsar-21-confirm.py
```

## 3. After build-flow (orchestrator, this pass)

4. Run kit:verify, then commit Phase A on story/st-b6bf as `st-b6bf: Add the ramsar-21 confirmatory script and its decision tests` and record the commit id. ADR 0014 cites it.
5. Run the status mode once from the worktree:
   ```
   cd /Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-b6bf
   set -o pipefail; uv run python docs/research/2026-11-12-ramsar-21-confirm.py status --ramsar /Users/jarrodbaker/Documents/swan-wetland-change-data/aoi/dbca_010_ramsar_sites.geojson | tee docs/research/2026-11-12-ramsar-21-status.txt
   ```
   Record the UTC start time, the exit code and the printed counts. The script writes no file itself; tee keeps the record that `decide --last-status` needs.
6. Branch on the result:
   - Exit 3, gate failed. Apply the Reproduction gate paragraph: at most two fixes to the script's reading code in total, never to a constant, rule or the sample, each recorded with its date. Park with the gate message if the cause is outside the script or the last allowed attempt still fails.
   - Exit 0 with `decision run allowed today: no`. Re-park (section 5).
   - Exit 0 with `decision run allowed today: yes`. Go to Phase B.

## 4. Phase B (orchestrator launches; not in this pass's batches)

B1. Run the decision exactly once:
```
cd /Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-b6bf
uv run python docs/research/2026-11-12-ramsar-21-confirm.py decide --ramsar /Users/jarrodbaker/Documents/swan-wetland-change-data/aoi/dbca_010_ramsar_sites.geojson --last-status docs/research/2026-11-12-ramsar-21-status.txt
```
Record the UTC start and end times and the exit code. Exit 0 writes docs/research/2026-11-12-ramsar-21-confirm.csv and .txt.
- A network failure before the files are written: rerun once and record both attempts. If the rerun also stops, or the run stops for any other reason, record the outcome as 'inconclusive'. The global setting then stays, with no CSV or TXT.
- Exit 3: handle as the gate rule above.
- Exit 4 (the recomputed close moved): re-park.

B2. Commit the CSV, the TXT and docs/research/2026-11-12-ramsar-21-status.txt at once as `st-b6bf: Record the ramsar-21 decision run`. The blindness rules end only with this commit.

B3. Write docs/decisions/0014-ramsar-21-water-setting.md, modelled on ADR 0010:
- Title `# 0014 ramsar-21 water setting`.
- A `Status:` line saying it was decided by the pre-registered rule in LEARNINGS.md 'Pre-registered hypotheses (st-b6bf, 2026-11-14)' under Jarrod's request to complete the outstanding work, on <date>, and is not yet approved by Jarrod.
- `Applies 0005.`
- Context: issue #2 and the 2026-11-11 row.
- Decision-making: pre-registration 6cd8c66, the Phase A commit id, the status run(s), the decision run attempts with UTC times, and the gate attempts.
- Disclosure:
  - the seen rows only nominated;
  - the 2026-11-16 issue #3 deviation (step headers, error lines and counts only);
  - the 2026-11-17 claude-mem note-taker reading verification-20261116T202701Z.md and memory observation 49723 (pooled verdicts and Spearman values seen, no ramsar-21 or 50HLJ value); whether this needs more than disclosure is Jarrod's decision;
  - the 2026-11-15 attribution backfills;
  - this planner's disclosure (section 0);
  - the November to December dry-season sample against an all-year override;
  - DEA WO is unvalidated, so this is consistency with WO and not accuracy;
  - two rows from one date are not independent.
- Decision:
  - a line `Chosen outcome: override` or `Chosen outcome: keep-global`, and for an override the lines `threshold = <T>` and `agreement_min = <x>` (the ADR 0010 parse format);
  - the three or two outcome lines exactly as the TXT ends;
  - the per-threshold table;
  - R1 to R6 with values;
  - rows below agreement_min and the Sept to Oct seen rows that fail at T.
- Evidence: lines in the tests/test_config.py SHA_LINE format, ``- `docs/research/<file>` sha256 `<hex>` ``, for 2026-11-12-ramsar-21-confirm.py, .csv, .txt, 2026-11-12-ramsar-21-status.txt, 2026-11-05-wet-area-gap.csv and 2026-11-12-issue-2-repro-20261111.json.

B4. Append a dated entry `### ramsar-21 setting confirmation (<decision run date>)` at the end of `## Spike results`, immediately before `## Live run findings`. Use added lines only and change no earlier line. It holds the rows, the sample, the per-threshold values, R1 to R6, the gate and run attempts with dates, the differences from the last status run, and the outcome lines `ramsar-21 water setting: <outcome>` and `Failed rules: <ids|none>`, plus `ramsar-21 override: ...` for an override. Never start a line with `Outcome:`. tests/test_config.py reads the first such line for ramsar-12.

B5. Only if R1 to R6 all hold: add the `[water.overrides.ramsar-21]` table printed in the TXT (method "mndwi", threshold T, agreement_min) to config/pipeline.toml, with a comment naming ADR 0014, in the same commit as ADR 0014. On keep-global, leave pipeline.toml untouched.

B6. Add to tests/test_config.py:
- sha256 check of the ADR 0014 evidence lines;
- recomputation: load the script by path, `split_roles(load_rows(csv))`, `decide(...)`, and assert outcome, threshold and agreement_min equal the ADR lines and the LEARNINGS `^ramsar-21 water setting: (override|keep-global)$` line;
- the config holds a ramsar-21 override if and only if the outcome is override;
- ADR 0014's Status line contains 'not yet approved by Jarrod'.

Extend test_repo_config_water_overrides_match_learnings so ramsar-21 joins the expected ids only for an override.

B7. Run the seven verification commands, then kit:verify. Commit as `st-b6bf: Record ADR 0014, the ramsar-21 water setting`, then run kit:finish-branch. Pushing main needs Jarrod's ask.

## 5. Re-park (when the decision run is not yet allowed)

Record on the story:
- the status run's date and exit code;
- the gate result;
- each confirmatory item with its date and status;
- the rows and dates counts;
- whether the minimum is met, with the closing date if so, and the earliest decision run.

Resume on or after the earliest decision run when one is printed. Otherwise resume on or after the next 50HLJ passes (about 5 days later). In every case the sample closes at the end of 2026-12-31, so the decision run is due on or after 2027-01-02. The blindness rules stay in force until the decision files are committed. Commit or keep the status file (docs/research/2026-11-12-ramsar-21-status.txt) so the next decision run can pass it to `--last-status`.

## Implementation Notes

- 2026-11-14T12:09:55.295Z: 2026-11-14: Jarrod replied 'push & approved recommended' to the park question. The question did not label a recommendation. The orchestrator's recommendation, taken as approved, is option (b): commit the LEARNINGS.md pre-registration now (candidates, rules R1 to R6 and a forward-looking sample of eligible 50HLJ passes from 2026-11-12 to 2026-12-31), then park the measurement until six eligible passes exist.
- 2026-11-14T12:51:59.044Z: 2026-11-14, scope of this pass (orchestrator): plan the pre-registration only. Deliverables are a LEARNINGS.md section placed after the st-dd0d pre-registration and before '## Spike results', a README Limitations clause if one is needed, and a test that pins the section's place and fixed parameters, in the pattern of tests/test_waterbody_limit_preregistration.py. Nothing is measured; no script, CSV or ADR is written; no override is added to config or code. The outcome ADR is 0014. The section must disclose who set each term exactly: option (b) and its sample window (eligible 50HLJ passes from 2026-11-12 to 2026-12-31) were the orchestrator's recommendation, taken as approved under Jarrod's reply 'push & approved recommended'; the question labelled no recommendation. Do not write that Jarrod approved the terms directly. Blindness: nobody opens any docs/research/verification-*.md other than verification-20261029T131944Z.md and verification-20261111T175303Z.md, any run log of a pipeline run newer than 43475454140, or any verification/ object in the output store; only commit metadata, gh run list JSON fields and catalogue item metadata (no pixel read) may be read. Build agents do not run git add or git commit, do not merge or push, do not edit stories/, and use no AWS credentials, aws CLI, S3 output store or terraform; the orchestrator commits on story/st-b6bf, merges to local main and re-parks the story until six eligible passes exist. The push to GitHub needs Jarrod's ask.
- 2026-11-14T13:30:43.912Z: 2026-11-14: after the report that said option (b) and the terms of this pre-registration were the orchestrator's picks, Jarrod replied 'push approve recommended'. The orchestrator's reading: the terms stand as committed in 6cd8c66 (no amendment to LEARNINGS.md) and main is to be pushed. This is the orchestrator's reading of a three-word reply, not a term-by-term approval, and the LEARNINGS.md section still says the terms were the orchestrator's. Pre-push metadata check at 2026-11-14 13:30 UTC: the newest pipeline run is still 43475454140 (started 2026-11-13 17:42 UTC), which predates the confirmatory window's first 50HLJ acquisition (2026-11-16), so no confirmatory pass had been processed when the rule reached GitHub.
- 2026-11-14T13:38:27.400Z: 2026-11-14 13:40 UTC: after the push, the orchestrator told Jarrod its reading in words (both pre-registrations approved as committed, the st-dd0d 30-row minimum kept, no amendment) and that a change to the 30-row minimum had to be said before the scheduled run of 2026-11-14 at about 17:40 UTC. Jarrod replied 'go'. The orchestrator's reading: no change. No pipeline run had started since 43475454140 when he replied.
- 2026-11-15T06:52:58.640Z: 2026-11-15: the attribution backfill read and rewrote output-store objects on Jarrod's instruction ("you do bucket back fill", then "approved 1"). It ran through .github/workflows/backfill.yml on main at 4f68d2e: dry run 43673543667, then write run 43677125903 (04:31 to 06:51 UTC, all four jobs succeeded). The commands rewrite only the attribution blocks (observation footers, dea_attribution, copernicus_notice) and rebuild the STAC catalogue; they change no data values. The orchestrator read only each command's summary count line: footers scanned 1156, rewritten 0, skipped 1156, failed 0; DEA attribution scanned 1947, rewritten 1947, failed 0; Copernicus notice scanned 1953, rewritten 1953, failed 0; build-catalogue 1158 files written. No object content, path list or verification record was read.
- 2026-11-15T14:26:14.712Z: 2026-11-15: the DBCA-010 attribution backfill read and rewrote output-store objects on Jarrod's instruction ("approved tofu plan and park written confirmation from dbca - contineu without it"; ADR 0016 precondition 2). It ran through .github/workflows/backfill.yml on main at cbe0510: dry run 43709760325, then write run 43714356660 (12:32 to 14:25 UTC, all five jobs succeeded). The commands rewrite only the attribution blocks (observation footers, dea_attribution, copernicus_notice, dbca_attribution) and rebuild the STAC catalogue; they change no data values. The orchestrator read only each command's summary count line: footers scanned 1156, rewritten 0, skipped 1156, failed 0; DEA attribution scanned 1947, rewritten 0, skipped 1947, failed 0; Copernicus notice scanned 1953, rewritten 0, skipped 1953, failed 0; DBCA-010 attribution scanned 1946, rewritten 1946, skipped 0, failed 0; build-catalogue 1158 files written. No object content, path list or verification record was read.
- 2026-11-16T10:23:38.819Z: 2026-11-16 (before any read): Jarrod lifted the blindness rules ('lift blindness') so the orchestrator can diagnose the weekly verify failure: verify.yml run 43791803460 on 36bac3e, step 'Verify the latest daily run', GitHub issue #3 (the same step failed in run 42548248931 on 2026-11-09). The orchestrator reads that run's failed-step log, filtered to error and summary lines first, and opens more (the 42548248931 log, the latest daily run's report) only if the diagnosis needs it. A follow-up note lists exactly what was read and whether any sample value of this story was seen. This is a deviation from the Blindness section of this story's pre-registration in LEARNINGS.md, made on Jarrod's instruction; the decision run must disclose it.
- 2026-11-16T10:32:36.567Z: 2026-11-16 diagnosis read list (after the lift). Read: (1) the job log of verify.yml run 43791803460, limited to step headers, error lines, line-shape counts and timestamps of the verify step, whose only output was rasterio DummySession INFO lines before the 20-minute step timeout; the live-test and freshness output lines were not read. (2) the job log of verify.yml run 42548248931 (2026-11-09, older than 43475454140): verify exit 2 'no daily run with processed scenes', freshness pass/FAIL verdict lines only. (3) the verify step of pipeline run 43072355326 (2026-11-11, the seen pass of both stories, older than 43475454140): timestamps and counts of pass/skip/FAIL/warn verdict lines, with no check name, polygon or value. (4) issue #1 and #2 comments and gh run JSON step timings. No verification-*.md report, output-store object or verification JSON was opened, and no wetland-change command was run. No sample value of this story was seen. Cause of issue #3: the 20-minute step timeout, not a check; filed as a separate story.
- 2026-11-17T12:44:23.580Z: 2026-11-17 blindness disclosure (orchestrator, session 31ac0fbc). The claude-mem note-taker, a background process that summarises session activity and is not a story agent, read docs/research/verification-20261116T202701Z.md (the report of scheduled pipeline run 43949836711, 2026-11-16) at about 11:09 UTC on 2026-11-17, after origin/main was merged into local main as 905de12, and stored a summary as memory observation 49723. Its title, which names failing live water and NDVI rows, is injected into session-start context. At about 12:45 UTC the orchestrator fetched that observation and saw the report's matrix verdicts (water extent live, NDVI, end to end), the advisory scored-pass counts and pooled agreement for water_vs_dea_s2_wo against dea_waterbody and for ndvi_vs_dea_nbart, and the Spearman water-check values. No story agent or orchestrator tool call opened the report file itself (checked in the transcripts of sessions 2e5436a2 and 31ac0fbc). The figures are not repeated here so that the planner of this story stays blind to them. The observation names no ramsar-21 row and no 50HLJ value; the 2026-11-16 50HLJ pass (S2C_T50HLJ_20261116T022210_L2A) is in the confirmatory window and was processed by that run. Whether this needs more than disclosure is Jarrod's decision.
- 2026-12-04T06:11:52.888Z: 2026-12-04: park cleared under its own resume rule (on or after 2026-12-03). Jarrod asked to work on blockers. Next: plan the confirmatory script and its status mode; the blindness rules in the 2026-11-14 note still hold until the decision files are committed.
- 2026-12-04T11:36:48.631Z: Scope of this pass (orchestrator, 2026-12-04): Phase A only goes to build-flow now. Phase A: write docs/research/2026-11-12-ramsar-21-confirm.py and its decision tests (tests/test_ramsar21_confirm.py or similar), exactly to the LEARNINGS.md section "## Pre-registered hypotheses (st-b6bf, 2026-11-14)" (definitions, candidates, seen rows, reproduction gate, confirmatory sample via discover with the stated arguments, close, status mode, decision mode, selection, R1 to R6 with exact rational arithmetic, override form, reported values, CSV and TXT outputs and the outcome lines). Tests pass on synthetic rows only: no network, no pixel read of a real scene, no run of the script in either mode inside build-flow. The orchestrator commits Phase A on story/st-b6bf, then runs the status mode once (pixel reads of confirmatory items limited to what the row test needs, no index, no file), and only if the sample has closed and today (UTC) is on or after the second UTC day after the closing date does it run Phase B: the decision run writing docs/research/2026-11-12-ramsar-21-confirm.csv and .txt, ADR 0014 docs/decisions/0014-ramsar-21-water-setting.md (status not yet approved by Jarrod, evidence files with sha256, the Phase A commit id), a dated Spike results entry in LEARNINGS.md with the outcome lines (only added lines; no earlier line changes), and the [water.overrides.ramsar-21] table in config/pipeline.toml only if R1 to R6 all hold. Otherwise the story is re-parked with the status counts. The plan text should describe Phase B steps so the orchestrator can launch them, but its batches cover Phase A only. Blindness (pre-registration and the 2026-11-14 note) holds for every agent: never open, grep, cat, diff or search any docs/research/verification-*.md other than verification-20261029T131944Z.md and verification-20261111T175303Z.md; exclude docs/research/verification-* from every grep or rg (use --exclude or a path list) and never run repo-wide searches whose output could include them; never read the output store, never read a pipeline or verify.yml run log newer than 43475454140, never call wetland-change run, backfill, score or verify, and never use claude-mem memory search or observation tools (a memory observation summarises a forbidden report). Build agents use no AWS credentials, do not commit, merge or push, and never edit stories/. Kit code standards apply (scope.md, python/core.md). Flat prose, no em dashes.
- 2026-12-04T12:58:04.772Z: 2026-12-04 pass (orchestrator). Phase A committed on story/st-b6bf as c646e87 (docs/research/2026-11-12-ramsar-21-confirm.py and tests/test_ramsar21_confirm.py, written before any decision run; ADR 0014 must cite c646e87) and merged to local main. Status mode run once, 2026-12-04T12:53:59Z to 12:55:21Z UTC, exit 0, recorded in docs/research/2026-11-12-ramsar-21-status.txt (cbd8766): reproduction gate pass on all 7 seen rows (each n exact, each gap within 0.0001 pp of the recorded value; no fix attempt used). Confirmatory items from discover: S2C_T50HLJ_20261116T022210_L2A 2026-11-16 row, S2C_T50HLJ_20261126T022335_L2A 2026-11-26 row, S2B_T50HLJ_20261201T022251_L2A 2026-12-01 row; no item dropped or rejected. Sample: 3 rows on 3 dates, minimum 6 rows on 3 dates not met, not closed, no decision run allowed. Catalogue metadata only (Earth Search, 2026-12-04 about 13:00 UTC): 50HLJ items in the window are 11-16 (15.4 percent cloud), 11-18 (54.6), 11-21 (49.8), 11-26 (0.0), 12-01 (0.1); none after 12-01 was listed. Four gates exit 0 on the branch. Nothing was measured for a confirmatory item beyond the status row test; blindness rules still hold until the decision files are committed. Status run reads in this session: only the status output above, its stderr (probed lines) and the 50HLJ catalogue metadata.
- 2026-12-06T03:19:02.206Z: 2026-12-06: Jarrod replied 'push and accept'; the push question is answered. Main is pushed to GitHub with d26c457 at its tip, before the decision run.

## Questions

- 2026-11-14T11:59:54.874Z: The st-b6bf minimum confirmatory sample does not exist yet, so the story parks under its own rule. Facts checked on 2026-11-14 against Earth Search, the DEA STAC and the AOI file:

- ramsar-21 (Peel-Yalgorup System, 59.9 ha) lies only on tile 50HLJ. That gives one row per acquisition date, so the minimum of 6 rows means 6 dates, not 3.
- After 2026-11-01 the catalogue holds three 50HLJ items:
  - 2026-11-01, cloud 42.4 percent, above cloud_cover_max 20, never processed.
  - 2026-11-06, cloud 34.1 percent, above cloud_cover_max 20, never processed.
  - 2026-11-11, cloud 12.1 percent. This is the seen row.
- Eligible confirmatory passes today: 0 rows on 0 dates.
- The next 50HLJ acquisitions are 11-16, 11-18, 11-21, 11-26, 12-01, 12-06 and so on. Last season, 9 of 16 50HLJ acquisition dates from 2025-11-01 to 2025-12-31 were under 20 percent cloud.
- If every pass is clear, three eligible dates arrive by 2026-11-21 and six by 2026-12-01.
- At last season's clear share, three arrive by about 2026-12-06 and six by about 2026-12-26.

In the meantime the daily pipeline scores ramsar-21 against WO on each new pass, commits the verification report (agreement values without polygon ids) and alerts if the pass fails. Which do you want?

(a) Park with nothing committed and re-plan on or after 2026-12-26.
(b) Commit the LEARNINGS.md pre-registration now, while no confirmatory pass exists. It would hold the candidates, rules R1 to R6 and a forward-looking sample: eligible 50HLJ passes from 2026-11-12 to a fixed end date, such as 2026-12-31. Then park the measurement until six eligible passes exist.
- 2026-11-14T13:25:00.665Z: Pre-registration committed on story/st-b6bf (6cd8c66) and merged to local main (8ad1c09) on 2026-11-14; nothing is measured and no override is added. The confirmatory sample holds 0 rows on 0 dates (no 50HLJ item after 2026-11-11 existed at about 12:55 UTC). It takes ramsar-21 passes acquired from 2026-11-12 to 2026-12-31 under the 20 percent cloud limit and closes at the end of the first acquisition date holding at least 6 rows on at least 3 dates, and no later than 2026-12-31. Expected close: about 2026-12-01 if every pass is clear, about 2026-12-26 at last season's clear share. Resume (unpark and plan the script, then its status mode) on or after 2026-12-03, or earlier when Earth Search lists six 50HLJ items under 20 percent cloud acquired from 2026-11-12, judged by catalogue metadata only. Until the decision files are committed, no verification report other than the two seen, no run log of a run newer than 43475454140 and no output-store object may be opened. For Jarrod: push main so the pre-registration is on GitHub before the 2026-11-16 pass of tile 50HLJ is processed. Option (b) and the window were chosen by the orchestrator under 'push & approved recommended'; the earlier question labelled no recommendation. The candidates (MNDWI above -0.05 to +0.20 in steps of 0.05) and the wording of R1 to R6 are the planner's; say so before 2026-11-16 if any term should change.
- 2026-12-04T12:58:19.931Z: The st-b6bf confirmatory sample has not closed, so the story parks under its own rule. Status run 2026-12-04 12:54 UTC (exit 0): the reproduction gate passed on all 7 seen rows, and the sample holds 3 rows on 3 dates (S2C 2026-11-16, S2C 2026-11-26, S2B 2026-12-01) against the minimum of 6 rows on at least 3 dates; ramsar-21 lies only on 50HLJ, so that means 3 more eligible dates. 50HLJ items in the window so far: 11-16 (15.4 percent cloud), 11-18 (54.6), 11-21 (49.8), 11-26 (0.0), 12-01 (0.1). If every coming pass is clear, three more arrive by about 2026-12-11 and the decision run is allowed from about 2026-12-13; at last season's clear share (9 of 16 dates) they arrive by about 2026-12-21. If they never arrive, the sample closes at the end of 2026-12-31 and the decision run is due on or after 2027-01-02. The script (c646e87) and the status record (cbd8766) are committed and merged to local main; ADR 0014, the CSV and TXT, the LEARNINGS.md entry and any override wait for the decision run, and the blindness rules hold until then. To resume: story update st-b6bf --status todo once Earth Search lists three more 50HLJ items under 20 percent cloud acquired after 2026-12-01 (catalogue metadata only), on or after the second UTC day after the third one's date, or on or after 2027-01-02 at the latest; the next pass re-runs status, then decide if allowed. One question for Jarrod: local main is 38 commits ahead of origin/main; push it so the confirmatory script carries a GitHub timestamp before the decision run? The pre-registration only requires the script committed before that run, which it is.
