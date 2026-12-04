# swan-wetland-change

Scheduled, incremental NDWI and NDVI change detection for the Swan Coastal
Plain Ramsar wetlands from Earth Search Sentinel-2 Collection 1 COGs, with
every output verified against an independent reference.
Design: `docs/plans/2026-10-29-swan-wetland-change-design.md`.

## Verification

Run in this order, one command per line, so a failure names its step:

```
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run mypy src scripts
uv run pytest -q
```

Live tests (`-m live`) hit Earth Search, Planetary Computer and DEA. Run them
before a handoff, never in the default suite.

A deliberately red test is marked `xfail(strict=True)`.

## Layout

```text
CLAUDE.md  AGENTS.md  README.md  LEARNINGS.md  pyproject.toml  uv.lock
config/pipeline.toml  src/wetland_change/  tests/  scripts/  scratch/
data/SOURCES.md  data/external/ (untracked)  outputs/ (untracked)
docs/{plans,decisions,handoffs,research}/
```

## Rules

- Every dataset gets a row in `data/SOURCES.md` (URL, licence, fetch date,
  checksum, CRS, redistribute_public) in the commit that first uses it.
- Reflectance is always DN times scale plus offset read from the item's
  `raster:bands`, never a hard-coded constant, and checked against the ESA
  product XML at run time. The one exception is the CDSE backfill of
  ADR 0018 (acquisitions from 2022-01 to 2022-11 that c1 lacks), whose scale
  and offset come from the assets' `raster:scale` and `raster:offset`, still
  checked against the ESA product XML; nothing from it enters the output
  store before ADR 0018 is accepted.
- Only collection `sentinel-2-c1-l2a`. Never mix in `sentinel-2-l2a`. The one
  exception is the CDSE backfill of ADR 0018 (acquisitions from 2022-01 to
  2022-11 that c1 lacks, collection recorded as `sentinel-2-l2a`); nothing
  from it enters the output store before ADR 0018 is accepted.
- Record the source CRS, operation CRS (EPSG:32750) and units with every
  output.
- Pre-registered hypotheses live in `LEARNINGS.md` before a run tests them.

## Locked decisions

- Sentinel-2 Collection 1 only; Landsat is requester-pays on Earth Search.
  The CDSE backfill of ADR 0018 is the one exception (see the two rules
  above); nothing from it enters the output store before ADR 0018 is
  accepted.
- Ramsar sites (DBCA-010, CC BY-NC 4.0) are the reporting unit; DEA
  Waterbodies polygons (CC BY 4.0) are the verification unit.
- Water area is stored three ways: calibrated index, SCL class 6, and the
  DEA Water Observations agreement score, filled at processing time when DEA
  holds the item and null otherwise (ADR 0009).
