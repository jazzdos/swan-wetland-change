---
id: st-6936
title: "Correct ADR 0018's CDSE counts, which came from a Ramsar-only bbox"
type: chore
epic: st-3d0f
priority: P2
depends_on: []
discovered_from: st-a33f
touches: [docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md]
exclusive: false
created: 2026-12-04
updated: 2026-12-04
---

## Description

The design probe behind ADR 0018's Context and Limits figures (lost; not committed) searched the Ramsar-only bbox (115.61389, -33.10388, 116.04035, -31.70659). The approved scope rule and discover use the AOI as discover computes it: 27 Ramsar plus 1404 DEA Waterbodies polygons, bbox 115.5095, -33.25992, 116.41971, -31.49306. A metadata probe on 2026-12-04 for st-a33f found, over that AOI from 2022-01-01 to 2022-11-30 with cloud below 20: 245 items on 244 acquisitions, and the scope rule admits 214 (50HLJ 25, 50HLK 33, 50HMJ 55, 50HMK 32, 50JLL 34, 50JML 35). 29 of them are relative-orbit-17 eastern edge passes (50HMJ 27, 50HMK 2) that touch only waterbody polygons (1 to 32 each), the same kind of pass discover admits from c1 (24 of 140 admitted c1 items from 2023-01 to 2023-06). So ADR 0018's 216, 187, 186 and 185 figures, the per-tile split, the 80 and 81 overlap item counts and the transfer estimate (about 110 GB, 2.5 hours) understate the fill. Re-measure from STAC metadata only (CDSE https://stac.dataspace.copernicus.eu/v1 sentinel-2-l2a, Earth Search sentinel-2-c1-l2a) over the AOI as discover computes it (wetland_change.cli._load on config/pipeline.toml, data/external symlinked from the main checkout), using the st-a33f scope module once merged: 2022 CDSE items, gap acquisitions per tile and orbit, the c1-held count, and the overlap window 2022-12-01 to 2023-02-28 on both sides. Then correct the ADR's Context, Evidence and Limits text and say the earlier figures came from a Ramsar-only bbox probe. Docs only. Out of scope for st-a33f, whose code applies the approved rule correctly. Epic shared constraints apply: never read or write the output store or /Users/jarrodbaker/Documents/swan-wetland-change-data/, never open a docs/research/verification-*.md other than the two named in the epic, no run logs; flat prose, no em dashes.

## Acceptance Criteria

- [ ] ADR 0018 states the gap fill count over the AOI as discover computes it
- [ ] with the per-tile split and the orbit-17 share
- [ ] and the overlap item counts on both sides
- [ ] each re-measured from STAC metadata on the commit date and dated in the text.
- [ ] ADR 0018 says the earlier 216
- [ ] 187
- [ ] 186
- [ ] 185
- [ ] 80 and 81 figures came from a probe over the Ramsar-only bbox.
- [ ] The transfer size and time estimate in Limits is recomputed for the corrected gap and overlap scene counts at the measured rate (about 412 MB and 31 s per scene).
- [ ] Line 2 of the ADR is unchanged
- [ ] the diff changes no line under the Decision or Pre-registration headings
- [ ] and LEARNINGS.md is unchanged.
- [ ] No em dash in added lines
- [ ] and uv run ruff check src tests scripts
- [ ] uv run ruff format --check src tests scripts
- [ ] uv run mypy src scripts and uv run pytest -q each exit 0.

## Implementation Plan

## Implementation Notes

## Questions
