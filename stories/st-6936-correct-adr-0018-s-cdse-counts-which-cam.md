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

## Findings from exploring the worktree (/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-6936, HEAD 5cc7c5d)

- The story's pointers hold. `src/wetland_change/sources/cdse/scope.py` has `search_cdse`, `search_c1`, `evaluate_scope`, `clip_window`, `cdse_key`, `c1_key`, `discover_cdse`. `config/cdse-backfill.toml` (2022-01-01 to 2022-11-30T23:59:59Z, exclude_c1_held true) and `config/cdse-overlap.toml` (2022-12-01 to 2023-02-28T23:59:59Z, exclude_c1_held false) exist. `wetland_change.cli._load` returns 1431 polygons (27 ramsar + 1404 dea_waterbody); `union_bbox_4326` gives (115.50950092, -33.25991675, 116.41971451, -31.49306003).
- The worktree had no `data/external`. A symlink to `/Users/jarrodbaker/Documents/swan-wetland-change/data/external` has already been created at `.worktrees/st-6936/data/external` (gitignored via `data/*`). If it is missing, recreate it with `ln -s /Users/jarrodbaker/Documents/swan-wetland-change/data/external data/external` from the worktree root. `uv run` has already built `.venv` there.
- A STAC-only probe was written and run during planning (2026-12-04, no S3, no keys, no output store). It reproduces the story: 245 cloud-passing items on 244 acquisitions over 2022-01..11, 214 admitted. Indicative results (the implementer MUST re-run and use its own numbers, dated the commit date):
  - CDSE calendar 2022, cloud < 20, bbox: 283 items on 282 acquisitions, all 05.10 (all 2022 items regardless of cloud: 590).
  - Gap window refusals: cloud 297, outside AOI 29, held by c1 1 (S2A_T50JLL_20220322T022405_L2A), superseded duplicate 1, baseline 0. 214 + 1 + 1 + 29 = 245 items; 244 acquisitions.
  - Gap admitted 214: 50HLJ 25, 50HLK 33, 50HMJ 55, 50HMK 32, 50JLL 34, 50JML 35. By orbit R060 185, R017 29 (50HMJ 27, 50HMK 2). R017 items touch 1 to 32 polygons each and none touches a Ramsar polygon. R060 per tile equals the old fill (50HMJ 28, 50HMK 30). R017 share 29/214 = 13.6 percent.
  - c1 control: discover over 2023-01-01..2023-06-30 admits 140 c1 items, 24 of orbit 17 (matches the story).
  - Overlap 2022-12-01..2023-02-28: CDSE admitted 96 (R060 81, R017 15; 50HLJ 12, 50HLK 12, 50HMJ 27, 50HMK 15, 50JLL 14, 50JML 16), all N0510. c1 via `discover` 95 items (R060 80, R017 15; same per tile except 50JML 15), all 05.09, 0 rejected. All 95 c1 acquisitions have a CDSE twin; CDSE has 1 extra (50JML R060). The old 80 and 81 are exactly the R060 counts.
  - Transfer recompute: (214 + 96) = 310 scenes x 412 MB = 127,720 MB, about 128 GB. 310 x 31 s = 9,610 s, about 2.7 hours. (Old text: 110 GB, 2.5 hours for 185 + 80.)
- Stale figures in `docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md` (line numbers at 5cc7c5d): Context lines 15 to 23 (the 'Measured on 2026-11-16 and 2026-11-17' lead-in, 216, 187/186/185 and the per-tile split) and lines 31 to 35 (overlap 80 and 81); Evidence lines 169 to 173 (the dating sentence); Limits line 195 (110 GB, 2.5 hours). None of the stale figures sit under Decision (line 70) or Pre-registration (line 98) or Decision-making (line 44), so no pointer text is needed there. Rejected alternatives holds only per-scene timings (412 MB, 31 s, 14 MB/s) which stay. The same 110 GB figure also sits in `docs/plans/2026-11-17-cdse-2022-gap-design.md` line 260 and the scope.py docstring mentions 187 on 186; both are out of the AC and are left alone (docs-only story, ADR only).

## Steps

1. Re-run the probe (script in the task prompt) from the worktree root: `uv run python <scratch>/probe_st6936.py`. It is throwaway and is not committed. It proves the counts come from `wetland_change.sources.cdse.scope` over `_load` on `config/pipeline.toml`, with STAC metadata only. Use today's date (`date -u +%F`) as the measurement date in the text. If any number differs from the indicative ones above, use the probe's.
2. Edit only `docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md`, in three places:
   a. Context, replace lines 15 to 23 (the lead-in, the 216 bullet and the 187/186/185 bullet): state that earlier figures (216, 187, 186, 185, 80, 81) came from a probe over the Ramsar-only bbox (115.61389, -33.10388, 116.04035, -31.70659), give the AOI as discover computes it (27 Ramsar plus 1404 DEA Waterbodies polygons, bbox 115.5095, -33.25992, 116.41971, -31.49306), then the dated re-measured bullets: 2022 CDSE items, gap items and acquisitions, c1-held count, admitted fill with per-tile split, orbit split with the R017 share and its tile split, and a note that R017 passes touch only waterbody polygons like the 24 of 140 admitted c1 items 2023-01 to 2023-06. Keep the band-asset bullet (lines 24 to 30) and the c1-guard bullet (lines 36 to 38) unchanged, but make the lead-in say those two were observed on 2026-11-16 and 2026-11-17.
   b. Context, replace the overlap bullet (lines 31 to 35): per side counts, orbit and per-tile split, baselines, twin matching, and that the old 80 and 81 equal the R060 counts. Keep the sentence that no product name is shared and that the test compares two baselines and cannot require identical values.
   c. Evidence (lines 169 to 173): say the gap and overlap counts under Context were re-measured on the commit date by an uncommitted probe calling the scope module over the AOI as discover computes it, and that the asset and guard observations and the probe timings under Rejected alternatives date from 2026-11-16 and 2026-11-17. Keep the sentence about the product `S2A_MSIL2A_20221127T021341_N0510_R060_T50JML_20240803T071855` and keep lines 175 to 178.
   d. Limits, replace line 195 with the recomputed estimate: 214 gap scenes plus 96 overlap scenes is 310 scenes at about 412 MB and about 31 s each, about 128 GB and about 2.7 hours sequentially, naming that it replaces the 110 GB and 2.5 hours figure for 185 and 80 scenes. Keep the quota sentence. Add one Limits bullet that the counts are dated and CDSE or Earth Search may add or change items, so the run recounts.
3. Verify (each is the test of the acceptance criteria):
   - Line 2 and header lines 1 to 5, and every line from `## Decision` (line 70) through the end of Pre-registration (line 150), are unchanged: the hunk-range check in the task prompt exits 0.
   - `git diff --quiet -- LEARNINGS.md` exits 0.
   - No added line contains an em dash: `git diff -U0 | grep '^+' | grep -c '—'` prints 0.
   - `uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q` each exit 0 (they will pass untouched since only a markdown file changes).
   - Re-read the ADR: every AC term is present (gap count, per-tile split, orbit-17 share, overlap counts both sides, dated text, earlier 216/187/186/185/80/81 attributed to the Ramsar-only bbox probe, recomputed transfer).
4. Commit the single ADR change on the story branch in the worktree (no push, no merge).

## Implementation Notes

- 2026-12-04T09:03:36.788Z: 2026-12-04 orchestrator: st-a33f is merged, so the scope module is on main: wetland_change.sources.cdse.scope has search_cdse, search_c1, evaluate_scope, clip_window, cdse_key, c1_key and discover_cdse; config/cdse-backfill.toml (2022-01-01 to 2022-11-30, exclude_c1_held true) and config/cdse-overlap.toml (2022-12-01 to 2023-02-28, exclude_c1_held false). Re-measure with a throwaway probe script in the scratchpad (not committed), run from the worktree with data/external symlinked, STAC metadata only: no eodata S3 download and no keys. If any of the stale figures sit under the Decision or Pre-registration headings, leave those lines unchanged and put the correction in Context, Evidence or Limits with a pointer, because the AC forbids touching those headings. st-59c8 (the overlap decision run) is parked, so nothing else edits the ADR meanwhile.

## Questions
