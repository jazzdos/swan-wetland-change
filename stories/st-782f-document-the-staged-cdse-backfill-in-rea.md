---
id: st-782f
title: Document the staged CDSE backfill in README.md
type: chore
epic: st-3d0f
priority: P2
depends_on: [st-7714]
touches: [README.md]
exclusive: false
created: 2026-11-17
updated: 2026-12-04
---
## Description

Document the CDSE 2022 backfill in README.md while it is staged and not merged. ADR 0018 and the epic hold the context.

- Sources table (near line 199, the Copernicus Data Space row): add that CDSE eodata S3 products at baseline 05.10 are the staged source for 2022-01 to 2022-11 (ADR 0018), read with keys from 1Password, and not yet in the store.
- Backfill section (near lines 239 to 269): add a subsection on `wetland-change backfill-cdse` with the full option list, how to load the keys (the `op item get` lines from the shared constraints, keys never echoed), the default cache path, the staging roots, and that its output enters the store only through the merge steps of ADR 0018 after st-b6bf's decision files are committed and ADR 0018 is accepted.
- Leave the limitation bullet near line 669 ("Earth Search Collection 1 has no items before 2022-12 ...") unchanged; the merge story rewrites it when the claim changes.

Docs only.

## Acceptance Criteria

- [ ] `grep -c "backfill-cdse" README.md` is at least 2 and README.md contains `CDSE_S3_ACCESS_KEY`, `CDSE_S3_SECRET_KEY` and `ADR 0018`.
- [ ] Every option shown by `uv run wetland-change backfill-cdse --help` appears in README.md.
- [ ] README.md still contains the line `- Earth Search Collection 1 has no items before 2022-12 for five of six`.
- [ ] `git diff $(git merge-base HEAD main) HEAD -- README.md | grep "^+" | grep -c "—"` prints 0.
- [ ] The four gates each exit 0.

## Shared constraints (epic "Fill the 2022 Collection 1 gap from CDSE baseline 05.10")

- Leave these byte-identical: `src/wetland_change/catalogue/`, `src/wetland_change/config.py`, `src/wetland_change/pipeline.py`, `src/wetland_change/raster/`, `src/wetland_change/stats.py`, `src/wetland_change/mask.py`, everything under `src/wetland_change/verify/`, `config/pipeline.toml`, `.github/workflows/` and `scripts/fetch_aoi.py`. st-b6bf's pre-registered rows reuse `discover`, the guards of `process_scene`, `check_band_scaling` and `read_stack`; st-dd0d lists every commit to `verify/`, `pipeline.toml`, `pipeline.yml` or `fetch_aoi.py` until its sample closes. Reuse these by import (private helpers included) instead of editing them.
- Never read or write the shared output store (`s3://<OUTPUT_BUCKET>/`): st-b6bf bars any read of it until its decision files are committed. Never run `run`, `backfill`, `score` or `verify` over a scene sensed on or after 2026-11-12. Never read a pipeline.yml or verify.yml run log, a `docs/research/verification-*.md` other than `verification-20261029T131944Z.md` and `verification-20261111T175303Z.md`, or an st-dd0d sample report.
- Staging roots are local: `/Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1`, `.../staging/overlap-cdse` and `.../staging/cdse-2022`.
- `data/external/` is untracked and absent from story worktrees. Symlink it from the main checkout (`ln -s /Users/jarrodbaker/Documents/swan-wetland-change/data/external data/external`) before any command or test that loads the AOI; never commit it.
- CDSE eodata S3 keys: 1Password vault `luminosity`, item `swan-wetland`; field `credential` is the access key, field `password` the secret. Load them as `CDSE_S3_ACCESS_KEY=$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)` and `CDSE_S3_SECRET_KEY=$(op item get swan-wetland --vault luminosity --fields label=password --reveal)` with `AWS_PROFILE` and the `AWS_*` key variables unset. Never print, log, commit or store them.
- Run Python that reads downloaded files with `-I`. Docs use flat prose and no em dashes. Every dataset first used gets a `data/SOURCES.md` row in the same commit (AGENTS.md).
- Gates, one per line: `uv run ruff check src tests scripts`, `uv run ruff format --check src tests scripts`, `uv run mypy src scripts`, `uv run pytest -q`.

## Implementation Notes

- 2026-12-04T10:01:02.698Z: 2026-12-04 orchestrator: backfill-cdse (st-7714) is merged on main: logic in src/wetland_change/sources/cdse/backfill.py, command in src/wetland_change/cli.py. Options: --start, --end, --output-root, --config (default config/pipeline.toml), --cdse-config (default config/cdse-backfill.toml), --keep-downloads, --now; check the exact help text and the cache_dir default in config/cdse-backfill.toml rather than trusting this note. Behaviour to document from the code: a URL --output-root (s3:// or any scheme) is refused; missing CDSE_S3_ACCESS_KEY or CDSE_S3_SECRET_KEY exits before any network call; exit 2 when any scene failed, 3 when eodata returns 401 or 403 (the run stops and writes the ledger part and manifests for what finished); each run writes a run manifest and cdse/downloads-<run_id>.json; a rerun skips items the staging ledger holds; the cache folder per product is deleted unless --keep-downloads. config/cdse-overlap.toml is the overlap-window config used by st-59c8 with --keep-downloads. Corrected scale from ADR 0018 (st-6936, merged): 214 gap acquisitions, about 88 GB downloaded and deleted per product; the 96 overlap downloads kept are about 40 GB. In the key-loading example, unset AWS_PROFILE and the AWS_* key variables (env -u ...) and never echo a key. Docs only: README.md is the only file to change; leave the limitation bullet unchanged. Flat prose, no em dashes.

## Implementation Plan

## Verified against the worktree

- `backfill-cdse` is merged (`src/wetland_change/cli.py`, `src/wetland_change/sources/cdse/backfill.py`). `uv run wetland-change backfill-cdse --help` lists exactly: `--start`, `--end`, `--output-root` (all three required), `--config` (default `config/pipeline.toml`), `--cdse-config` (default `config/cdse-backfill.toml`), `--keep-downloads`, `--now`, `--help`.
- `config/cdse-backfill.toml`: `cache_dir = "scratch/cdse-cache"` (relative to the working directory, `scratch/` is gitignored), window 2022-01-01 to 2022-11-30, `exclude_c1_held = true`. `config/cdse-overlap.toml` is the overlap window (2022-12-01 to 2023-02-28, `exclude_c1_held = false`).
- Missing keys exit 1 (not an unspecified code) before any network call. A URL `--output-root` is refused with a usage error. Exit 2 = a scene failed; exit 3 = eodata 401/403, run stops and still writes ledger parts and manifests for finished items. Manifests: `runs/<run_id>.json` and `cdse/downloads-<run_id>.json` under the staging root.
- README.md: sources table is at lines 190-199 (Copernicus Data Space STAC row at 199); "Running locally" section spans 257-389, ending with the Tests block and the live-tests paragraph before `## Querying with DuckDB` (line 391). The limitation bullet is at line 682 and must not be touched. `data/SOURCES.md` already has the CDSE eodata S3 row (line 24), so no change there. ADR 0018 status is Proposed. Only README.md changes.

## Steps

1. Edit `/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-782f/README.md`: add a new row after the `Copernicus Data Space STAC` row in the sources table (see batch prompt for exact text).
2. In the same file add a subsection `### Staged CDSE backfill` inside `## Running locally`, immediately before `## Querying with DuckDB`, with flat prose, one fenced key-loading block, one example command, and a bullet list of every option.
3. Do not touch the limitation bullet at the `Earth Search Collection 1 has no items before 2022-12 for five of six` line, `data/SOURCES.md`, anything under `stories/`, or any source file. Do not commit.
4. Run the acceptance checks (greps, option coverage loop, em dash count, the four gates).

## What the checks prove

- `grep -c "backfill-cdse" README.md` >= 2 and the presence of `CDSE_S3_ACCESS_KEY`, `CDSE_S3_SECRET_KEY`, `ADR 0018` prove the command, key names and ADR are documented.
- The option loop over `--help` output proves every option is documented (no drift from the real CLI).
- The `grep -F` for the limitation line proves it is unchanged.
- The em dash diff count proves the prose rule.
- The four gates prove nothing else broke (docs only, so they pass unchanged).
