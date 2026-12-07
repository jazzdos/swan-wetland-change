---
id: st-e700
title: Compare c1 and CDSE NDVI agreement with DEA NBART on the overlap acquisitions
type: spike
priority: P2
complexity: hard
depends_on: []
discovered_from: st-4048
touches: [docs/research/**, tests/**, data/SOURCES.md]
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

## Implementation Notes

- 2026-12-07T04:22:11.784Z: Orchestrator, 2026-12-07. Split as in st-4048. Phase A (build-flow): the new dated script under docs/research/ and its tests, synthetic rows only, no network, no run of the script, no keys, no staging-root reads beyond what tests fake. Phase B (orchestrator only): load the CDSE keys and run the script once over both overlap roots with downloads, from the worktree, recording commands, times and exit codes. Phase C (build-flow): the report and the data/SOURCES.md row from the run outputs, plus any test that pins the report figures. Build agents never load keys, never run the script against real roots, never commit, never edit stories/. Facts checked 2026-12-07: both staging roots exist on the internal disk (/Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1 and overlap-cdse); /Volumes/External is not mounted, so the overlap CDSE cache is unavailable and the CDSE side downloads again. The 2026-12-04 gap-check script has read_staging(root, collection=...), cdse_scene, _ndvi_from_check, _score_row, _ndvi_scene_rows, ndvi_rows, make_fetcher and ndvi_csv_text; reuse by import from its path or by a documented copy, without editing it. The new script needs a c1 scene path (Earth Search item to SceneItem) because the 2026-12-04 script builds CDSE scenes only.

## Questions
