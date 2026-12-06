---
id: st-3d0f
title: Fill the 2022 Collection 1 gap from CDSE baseline 05.10
type: epic
priority: P1
depends_on: [st-3c22, st-4048, st-587f, st-59c8, st-717c, st-7219, st-7714, st-782f, st-8a07, st-a33f, st-c062, st-c911, st-ef8c, st-f80f, st-6936]
touches: []
exclusive: false
created: 2026-11-17
updated: 2026-12-06
parked_complexity: routine
---
## Description

Fill the Earth Search Collection 1 gap of 2022-01-01 to 2022-11-30 (spike S4 in LEARNINGS.md) with Copernicus Data Space (CDSE) `sentinel-2-l2a` products, ESA's 2024 reprocessing at baseline 05.10. Jarrod directed "use for 2022 gap" on 2026-11-16 and approved the design on 2026-11-17. The design doc stays uncommitted (kit:brainstorming rule) at `/Users/jarrodbaker/Documents/swan-wetland-change/docs/plans/2026-11-17-cdse-2022-gap-design.md`, untracked in the main checkout and absent from story worktrees; ADR 0018 (first child) carries its substance into the repo. The design names the record ADR 0018: number 0017 went to the private-bucket decision (`docs/decisions/0017-private-output-bucket-again.md`) on 2026-11-17, and 0014 and 0015 are held by st-b6bf and st-dd0d.

Facts measured 2026-11-16 and 2026-11-17:

- CDSE STAC `https://stac.dataspace.copernicus.eu/v1`, collection `sentinel-2-l2a`, AOI bbox, cloud below 20 percent: 187 items on 186 acquisitions from 2022-01-01 to 2022-11-30, all N0510. Earth Search c1 holds 1 of those acquisitions (50JLL); the fill is 185 (50HLJ 25, 50HLK 33, 50HMJ 28, 50HMK 30, 50JLL 34, 50JML 35). Acquisition S2B 2022-02-25 R060 T50HMK has two products.
- Band assets `B03_10m`, `B04_10m`, `B08_10m`, `B11_20m`, `SCL_20m` are JP2 on `s3://eodata/...` with `raster:scale` 0.0001, `raster:offset` -0.1, `nodata` 0, `proj:code`, `proj:transform`, `file:size` and `file:checksum` (multihash prefix 1620, read as sha3-256). There is no `raster:bands` array and no item-level `proj:code`. `product_metadata` is MTD_MSIL2A.xml (BOA_QUANTIFICATION_VALUE 10000, BOA_ADD_OFFSET -1000, PROCESSING_BASELINE 05.10).
- Windowed `/vsis3/` JP2 reads take about 29 s per 10 m window; downloading one scene's five bands takes about 31 s for 412 MB, and local reads are fast. The backfill downloads per scene.
- From 2022-12-01 to 2023-02-28 Earth Search holds 80 items at baseline 05.09 and CDSE 81 at N0510; all 80 Earth Search acquisitions have a CDSE counterpart and no product name is shared.

Decisions: stage the backfill now in local roots and merge into the store only after st-b6bf's decision files are committed; a separate CDSE adapter under `src/wetland_change/sources/cdse/` feeds the unchanged `process_scene`; an overlap test (rules O1 to O3, pre-registered in LEARNINGS.md) gates the merge; ADR 0018 is accepted only on Jarrod's approval after the overlap result.

Children, in dependency order: ADR 0018 and the overlap pre-registration; CDSE discovery and adapter; eodata downloader; `backfill-cdse` command; catalogue provenance; README; overlap comparison script; overlap run; gap-row check script; staged gap run; pre-registration of the extended-history re-test; `spearman_min` recalibration (after st-b6bf); merge into the store; re-test of H1 to H4. Nothing enters the shared output store before st-b6bf's decision files are committed and Jarrod accepts ADR 0018.

## Acceptance Criteria

- [ ] Every child story of this epic is done.

## Implementation Notes

- 2026-11-17T13:04:13.691Z: 2026-11-17: the design doc is now committed on main at docs/plans/2026-11-17-cdse-2022-gap-design.md (Jarrod asked to commit and push), so story worktrees have it; the body's 'stays uncommitted' sentence is superseded.
- 2026-12-04T06:11:52.654Z: 2026-12-04: park cleared. st-3c22 merged to local main as 2a94334 after a fact-check and feedback round (ADR 0018 Proposed; the floors and the red-band clear mask are listed as open questions for Jarrod, not in force). Jarrod asked to work on blockers.
- 2026-12-04T06:12:22.153Z: 2026-12-04: depends_on set to the 14 child stories so story ready holds the epic until every child is done (its only acceptance criterion); the loop had nominated the epic while its children were open.
- 2026-12-06T03:19:02.283Z: 2026-12-06: ADR 0018 accepted by Jarrod (d26c457). The merge into the store still waits on st-b6bf's decision files through st-8a07 and st-587f.

## Questions

- 2026-12-04T04:55:01.099Z: The epic cannot progress in this run. st-3c22 (ADR 0018 and the CDSE overlap pre-registration) is in-review on branch story/st-3c22 (commit 4d0f1b6, all four gates passed), and all 13 remaining child stories depend on it. Merge mode is local, so it needs your merge. Options: (a) review and merge story/st-3c22 into main, then clear this park with 'story update st-3d0f --status todo' so a loop can take the children; (b) ask me to merge it; (c) request changes to ADR 0018 or the O1 to O3 thresholds first. The epic itself closes only when every child is done.
