---
id: st-21fe
title: Adopt the CDSE overlap minimum-sample floor Jarrod approved
type: task
epic: st-3d0f
priority: P1
complexity: hard
depends_on: []
discovered_from: st-59c8
touches: [LEARNINGS.md, docs/research/2026-12-04-cdse-overlap.py, tests/test_cdse_overlap.py, docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md]
exclusive: false
created: 2026-12-04
updated: 2026-12-04
---
## Description

On 2026-12-04 Jarrod answered part (1) of st-59c8's park question with "approve recommended". The orchestrator had recommended, with its rationale in the same conversation:

- approve item 1 of ADR 0018's "Open for Jarrod before the decision run": a minimum-sample floor with ADR 0018's example values, at least 30 matched rows from at least 10 matched acquisitions, below which the overlap is inconclusive rather than pass or fail. Rationale: the committed rules fail only when a rule cannot be computed (no matched rows), so a run that breaks part way (for example `backfill-cdse` stopping with exit 3 on an eodata 401 or 403) could pass O1 to O3 on a handful of rows and send ADR 0018 to Jarrod for acceptance; a working run (95 matched acquisitions, each with a row per covered polygon) never falls below the floor, so it costs nothing on a good run.
- decline item 2: O1 and O2 keep counting clear pixels with the DEA WO check's mask `clear_mask(scl, green, nir, swir16)`, as committed. Rationale: it matches the mask verify already uses for the water check, red goes invalid almost only where the other bands do, so O1 and O2 would barely move, and the change would add code to a pre-registered comparison just before the run. The reported `valid_fraction` differences already cover the mask-change risk in ADR 0018's Limits.

ADR 0018 says these items are adopted only by a dated LEARNINGS.md amendment committed before the overlap decision run. This story writes that amendment and makes the comparison script apply the floor, so st-59c8 can run.

Work:

- Append a dated amendment to the section `## Pre-registered rules (CDSE overlap, 2026-12-04)` in LEARNINGS.md, as added lines only (no earlier line changes). It adopts the floor: count the matched rows (as that section defines them) and the distinct matched acquisitions those rows come from; the floor is checked before O1 to O3; with fewer than 30 matched rows or fewer than 10 such acquisitions the overlap is inconclusive: nothing merges, ADR 0018 records the counts and the inconclusive result and stays Proposed, O1 to O3 are reported for context only, and whether to rerun is Jarrod's decision. At or above the floor the committed rules apply unchanged, including "a rule that cannot be computed does not hold" (for example no finite O3 rows). It records that item 2 was declined and the mask stays as committed. It discloses who set each term: the example values were written in ADR 0018 (st-3c22); the orchestrator recommended adopting them and declining item 2; Jarrod replied "approve recommended" on 2026-12-04. It states that no overlap data has been measured: on 2026-12-04 the three staging roots did not exist and st-59c8 had not run.
- Make `docs/research/2026-12-04-cdse-overlap.py` apply the floor and report the result as inconclusive below it, with the counts, in its outputs; extend `tests/test_cdse_overlap.py` (and any test that pins the overlap pre-registration section) to cover it.
- Record Jarrod's 2026-12-04 answer to both open items in ADR 0018's "Open for Jarrod before the decision run" paragraph (dated). The ADR's Status line, Decision and Pre-registration summary are otherwise unchanged, apart from adding the floor to the summary list if that list is meant to be complete.

## Acceptance Criteria

- [ ] LEARNINGS.md holds a dated amendment to the CDSE overlap pre-registration that adopts the floor of at least 30 matched rows from at least 10 matched acquisitions (else inconclusive), records that the red-band clear mask was declined, and discloses who set each term and that no overlap data had been measured
- [ ] `git diff $(git merge-base HEAD main) HEAD -- LEARNINGS.md` shows only added lines
- [ ] Tests show the comparison script evaluates O1 to O3 at exactly 30 matched rows from 10 acquisitions and reports inconclusive at 29 rows or at 9 acquisitions
- [ ] O1 and O2 still count clear pixels with `clear_mask(scl, green, nir, swir16)` (the script's mask call is unchanged)
- [ ] ADR 0018 records Jarrod's 2026-12-04 answer to both open items and its Status line is unchanged
- [ ] The four gates each exit 0

## Shared constraints (epic "Fill the 2022 Collection 1 gap from CDSE baseline 05.10")

- Leave these byte-identical: `src/wetland_change/catalogue/`, `src/wetland_change/config.py`, `src/wetland_change/pipeline.py`, `src/wetland_change/raster/`, `src/wetland_change/stats.py`, `src/wetland_change/mask.py`, everything under `src/wetland_change/verify/`, `config/pipeline.toml`, `.github/workflows/` and `scripts/fetch_aoi.py`. st-b6bf's pre-registered rows reuse `discover`, the guards of `process_scene`, `check_band_scaling` and `read_stack`; st-dd0d lists every commit to `verify/`, `pipeline.toml`, `pipeline.yml` or `fetch_aoi.py` until its sample closes. Reuse these by import (private helpers included) instead of editing them.
- Never read or write the shared output store (`s3://<OUTPUT_BUCKET>/`): st-b6bf bars any read of it until its decision files are committed. Never run `run`, `backfill`, `score` or `verify` over a scene sensed on or after 2026-11-12. Never read a pipeline.yml or verify.yml run log, a `docs/research/verification-*.md` other than `verification-20261029T131944Z.md` and `verification-20261111T175303Z.md`, or an st-dd0d sample report.
- Staging roots are local: `/Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1`, `.../staging/overlap-cdse` and `.../staging/cdse-2022`.
- `data/external/` is untracked and absent from story worktrees. Symlink it from the main checkout (`ln -s /Users/jarrodbaker/Documents/swan-wetland-change/data/external data/external`) before any command or test that loads the AOI; never commit it.
- CDSE eodata S3 keys: 1Password vault `luminosity`, item `swan-wetland`; field `credential` is the access key, field `password` the secret. Load them as `CDSE_S3_ACCESS_KEY=$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)` and `CDSE_S3_SECRET_KEY=$(op item get swan-wetland --vault luminosity --fields label=password --reveal)` with `AWS_PROFILE` and the `AWS_*` key variables unset. Never print, log, commit or store them.
- Run Python that reads downloaded files with `-I`. Docs use flat prose and no em dashes. Every dataset first used gets a `data/SOURCES.md` row in the same commit (AGENTS.md).
- Gates, one per line: `uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q`.
