---
id: st-f80f
title: Add the CDSE eodata downloader with checksum verification
type: feature
epic: st-3d0f
priority: P1
depends_on: [st-3c22]
touches: [data/SOURCES.md, src/wetland_change/sources/cdse/download.py, tests/test_cdse_download.py, tests/test_cdse_download_live.py]
exclusive: false
created: 2026-11-17
updated: 2026-12-04
---
## Description

Add the downloader for the CDSE 2022 gap fill: fetch the five band files and the product XML of one CDSE product from eodata S3 into a local cache and prove each file is the one the STAC item describes. Windowed `/vsis3/` JP2 reads took about 29 s per window, against about 31 s to download a whole scene (412 MB), so the backfill downloads and reads local files (ADR 0018, epic).

Module `src/wetland_change/sources/cdse/download.py` (create empty `src/wetland_change/sources/__init__.py` and `sources/cdse/__init__.py` if absent):

- Client: botocore (already a dependency; boto3 is not installed and is not to be added), endpoint `https://eodata.dataspace.copernicus.eu`, region `default`, path-style addressing, keys from `CDSE_S3_ACCESS_KEY` and `CDSE_S3_SECRET_KEY`. Missing either variable: raise an error that names both variables and the 1Password item (`luminosity` / `swan-wetland`) and never a value. Endpoint, region and cache directory are arguments; the `backfill-cdse` story wires them from `config/cdse-backfill.toml`.
- Download: given a CDSE item dict and asset keys (default `B03_10m`, `B04_10m`, `B08_10m`, `B11_20m`, `SCL_20m`, `product_metadata`), split each `s3://eodata/<key>` href into bucket and key, stream to `<cache_dir>/<item id>/<file name>` through a temporary name and rename on success. Skip a file already in the cache only when it verifies.
- Verification per file: size equals the asset's `file:size`; `file:checksum` is a multihash (varint code, varint length, digest). Code 0x16 is sha3-256 and must match; the band and SCL assets measured so far all use it. The `product_metadata` asset carries code 0xd5 with a 32-byte digest: during the live test, find which of md5, sha256, sha3-256 or blake2b-256 reproduces it and implement that one; if none does, verify size only for that code and say so in the result. A mismatch deletes the file and raises.
- Errors: HTTP 401 or 403 raise a distinct error so the command can stop the whole run; 5xx and dropped connections retry up to three times (reuse `retry_transient` from `src/wetland_change/raster/retry.py` by import if its signature fits).
- Result: a record per file (asset key, s3 href, local path, size, checksum, algorithm, verified true or false) that the command writes into its download manifest.
- `data/SOURCES.md`: add the row for CDSE eodata S3 product downloads (url `s3://eodata/Sentinel-2/MSI/L2A_N0500/` via `https://eodata.dataspace.copernicus.eu`, licence Copernicus Sentinel data terms (free, open), fetched "per backfill-cdse run, first used <date>", sha256 "per file: the item's `file:checksum` (sha3-256), verified at download and listed in the run's download manifest", crs EPSG:32750, redistribute_public true). This commit is the first that downloads from eodata.

## Acceptance Criteria

- [ ] Tests with a stub botocore client (no network) cover: a verified download, a size mismatch and a checksum mismatch (each deletes the file and raises), a cached file that verifies and is not fetched again, a 403 raising the distinct auth error, and a 503 retried then succeeding.
- [ ] A test shows a missing `CDSE_S3_SECRET_KEY` raises an error whose message names both variables and contains neither the access key nor any value of the environment.
- [ ] A test decodes a 0x16 multihash and rejects a digest of the wrong length.
- [ ] A test marked `live` downloads the `SCL_20m` asset (about 1.5 MB) and the `product_metadata` asset of product S2A_MSIL2A_20221227T021341_N0510_R060_T50JML_20240807T115431 into a temporary cache and asserts both verify; the worker records the `product_metadata` checksum algorithm with `story note`.
- [ ] With the keys loaded as in the shared constraints, `git log -p $(git merge-base HEAD main)..HEAD | grep -cF "$CDSE_S3_ACCESS_KEY"` and the same for `$CDSE_S3_SECRET_KEY` each print 0.
- [ ] `data/SOURCES.md` has the CDSE eodata row.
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

- 2026-12-04T07:52:34.180Z: 2026-12-04 orchestrator: (1) src/wetland_change/sources/__init__.py and sources/cdse/__init__.py already exist (st-a33f), with settings.py (CdseSettings, band_assets, scl_asset, metadata_asset), adapter.py and scope.py; reuse them, do not recreate. (2) The merged overlap script docs/research/2026-12-04-cdse-overlap.py (st-7219) reads the cache as <cache_dir>/<item id>/<last path segment of the asset href>; keep exactly that layout. (3) The 1Password CLI is signed in on this machine and returns both keys non-interactively. Run live tests as: env -u AWS_PROFILE -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN CDSE_S3_ACCESS_KEY="$(op item get swan-wetland --vault luminosity --fields label=credential --reveal)" CDSE_S3_SECRET_KEY="$(op item get swan-wetland --vault luminosity --fields label=password --reveal)" uv run pytest -m live tests/test_cdse_download_live.py -q, never echoing either value; no test, log line, error message, fixture or exception repr may contain a key. (4) The worker reports which algorithm reproduces the product_metadata 0xd5 checksum in its build result; the orchestrator records it with story note. (5) Fixtures for the stub tests must be synthetic bytes with checksums computed in the test, not downloaded files.
- 2026-12-04T08:22:28.608Z: 2026-12-04 orchestrator: product_metadata checksum algorithm is sha3-256. The asset's file:checksum uses multihash code 0xd5 (varint d5 01, length 0x20), yet its 32-byte digest is the sha3-256 of MTD_MSIL2A.xml; md5, sha256 and blake2b-256 did not reproduce it (live probe on S2A_MSIL2A_20221227T021341_N0510_R060_T50JML_20240807T115431). download.py verifies 0xd5 by full sha3-256 digest. Live test tests/test_cdse_download_live.py passed (SCL_20m and product_metadata verified). git log -p merge-base..HEAD grep counts for both keys: 0 and 0.

## Implementation Plan

## Verified against the worktree (/Users/jarrodbaker/Documents/swan-wetland-change/.worktrees/st-f80f, HEAD ae1112f, clean)

- `src/wetland_change/sources/__init__.py` (empty) and `sources/cdse/__init__.py` already exist, alongside `settings.py`, `adapter.py`, `scope.py`. Do not recreate. `config/cdse-backfill.toml` already holds `s3_endpoint = "https://eodata.dataspace.copernicus.eu"`, `s3_region = "default"`, `cache_dir = "scratch/cdse-cache"`, `scl_asset`, `metadata_asset`, and the four band assets, so the downloader takes endpoint, region and cache_dir as arguments and does not read the TOML.
- `retry_transient(func, *, attempts=3, base_delay=2.0, max_delay=30.0, is_transient=is_transient_error, sleep=time.sleep)` in `src/wetland_change/raster/retry.py` fits: pass a custom `is_transient` and a stub `sleep`. Its default predicate does not understand botocore (`ClientError` carries the status in `response["ResponseMetadata"]["HTTPStatusCode"]`, not `status_code`), so the downloader supplies its own predicate that falls back to `is_transient_error` for everything else. `attempts` counts total tries; use the default 3 (read "retry up to three times" as the helper's default).
- botocore 1.43.125 is installed; boto3 is not and must not be added. `store.py` already builds a botocore client the same way (`botocore.session.get_session().create_client("s3", ..., config=Config(s3={"addressing_style": "path"}))`). mypy overrides already ignore missing botocore stubs, so use a small `Protocol` for the client rather than bare `Any`.
- botocore exception classes for dropped connections: `botocore.exceptions.ConnectionError` (incl. `EndpointConnectionError`, `ConnectTimeoutError`), `HTTPClientError` (incl. `ConnectionClosedError`, `ReadTimeoutError`, `ResponseStreamingError`). Treat these plus `ClientError` with status 429 or 5xx as transient.
- Asset format in `tests/fixtures/cdse/*.json`: `href` is `s3://eodata/Sentinel-2/MSI/L2A_N0500/.../<file name>`, `file:size` is an int, `file:checksum` is a hex multihash. Band and SCL assets look like `1620<64 hex>` (code 0x16 sha3-256, length 0x20). `product_metadata` is `d50120<64 hex>`: varint code `d5 01` = 0xd5, length 0x20, 32-byte digest. 0xd5 is the multihash code for md5 but the digest is 32 bytes, so the live probe decides.
- Cache layout contract from the merged `docs/research/2026-12-04-cdse-overlap.py`: `<cache_dir>/<item id>/<last path segment of the asset href>`. Keep exactly that.
- `tests/cdse_support.py` has `ASSET_KEYS` (the six default keys), `load_cdse_fixture`. `tests/test_sources.py` fails if any host in `src` or `scripts` (patterns `https?://host` and `s3://host`) is absent from a `data/SOURCES.md` table row, so the SOURCES row must land in the same commit as the module (hosts `eodata.dataspace.copernicus.eu` and `eodata`).
- Live tests live in `tests/test_live_*.py` with `pytestmark = pytest.mark.live` (default addopts exclude them) and skip when credentials are absent. The T50JML 2022-12-27 item is not among the saved fixtures, so the live test fetches it from CDSE STAC (`open_client(settings.stac_endpoint)` from `wetland_change.catalogue.search`, covered by the existing CDSE STAC row in SOURCES.md).
- Files that must stay byte-identical (shared constraints) are only imported, never edited: `catalogue/`, `config.py`, `pipeline.py`, `raster/`, `stats.py`, `mask.py`, `verify/`, `config/pipeline.toml`, `.github/workflows/`, `scripts/fetch_aoi.py`.

## Steps

### Batch 1, task 1: module, stub tests, SOURCES row

1. Create `src/wetland_change/sources/cdse/download.py` with:
   - Constants: `DEFAULT_ASSET_KEYS = ("B03_10m", "B04_10m", "B08_10m", "B11_20m", "SCL_20m", "product_metadata")`, `ACCESS_KEY_ENV = "CDSE_S3_ACCESS_KEY"`, `SECRET_KEY_ENV = "CDSE_S3_SECRET_KEY"`, `SHA3_256_CODE = 0x16`, `MD5_CODE_0XD5 = 0xd5`.
   - Errors: `CdseDownloadError(Exception)` base; `CdseCredentialsError`, `CdseAuthError` (HTTP 401 or 403, never retried, lets the command stop the whole run), `CdseVerificationError` (size or checksum mismatch, unsupported checksum code, malformed multihash).
   - `Multihash` frozen dataclass (code, length, digest) and `parse_multihash(hex_text)`: strict hex, unsigned varint decode for code and length, reject trailing or missing digest bytes, reject length differing from the digest length, and for code 0x16 reject any length other than 32.
   - `S3Credentials` frozen dataclass with both fields `repr=False`, and `credentials_from_env(environ=os.environ)`: unset or empty either variable raises `CdseCredentialsError` whose message names `CDSE_S3_ACCESS_KEY`, `CDSE_S3_SECRET_KEY` and the 1Password item (`luminosity` / `swan-wetland`) and contains no value.
   - `make_client(endpoint, region, credentials)`: botocore session `create_client("s3", endpoint_url=endpoint, region_name=region, aws_access_key_id=..., aws_secret_access_key=..., config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 1}, connect_timeout=30, read_timeout=120))`. Retries belong to `retry_transient`, so botocore's own retry is turned down to one attempt.
   - `S3Client` Protocol with `get_object(*, Bucket: str, Key: str) -> Any`.
   - `DownloadRecord` frozen dataclass (asset_key, href, local_path, size, checksum, algorithm, verified) with `as_manifest()` returning JSON-safe values (path as str).
   - `plan_download(item, asset_key, cache_dir)`: reads href, `file:size`, `file:checksum` from the item asset; missing asset, href not starting `s3://`, missing size or checksum raise `CdseDownloadError` naming item id and key (no defaulting); splits bucket and key; destination is `cache_dir/<item id>/<last href segment>`; refuse an item id or file name that is empty, `.`, `..` or contains a path separator.
   - Verification: size equals `file:size`; digest check by code: 0x16 uses `hashlib.sha3_256`; code 0xd5 uses the algorithm the live probe finds (task 2), and until then is verified by size only with `algorithm = "size-only"`; any other code raises `CdseVerificationError`. Hash while streaming the download and re-hash in 1 MiB chunks for cached files.
   - `download_item(item, *, client, cache_dir, asset_keys=DEFAULT_ASSET_KEYS, attempts=3, sleep=time.sleep) -> list[DownloadRecord]`: for each key, if the destination exists and verifies, record it with no fetch; otherwise (absent, or present and failing verification) fetch via `retry_transient` with `_is_transient`, streaming `Body.read(1 MiB)` into `<name>.part` in the item directory, verify the temp file, then `os.replace` to the final name. On any failure the temp file is removed; a size or checksum mismatch deletes the file and raises `CdseVerificationError`; `ClientError` with 401 or 403 raises `CdseAuthError` (chained, message names item id, key and status only); `_is_transient` is True for `ClientError` 429 or 5xx, `botocore.exceptions.ConnectionError`, `HTTPClientError`, otherwise defers to `is_transient_error`, and is False for every `CdseDownloadError`.
   - No logging and no repr or message that includes a credential or an environment value.
2. Create `tests/test_cdse_download.py` (no network, stub client, synthetic bytes, checksums computed in the test with `hashlib.sha3_256`, `sleep` stubbed):
   - verified download: file lands at `<cache>/<item id>/<name>`, bytes equal, no `.part` left, record fields right, stub saw bucket `eodata` and key without the `s3://eodata/` prefix.
   - size mismatch and checksum mismatch (same length, different bytes): each raises `CdseVerificationError`, final file and temp file both absent.
   - cached file that verifies: stub `get_object` call count 0 and record verified; cached file that is corrupt is refetched and replaced.
   - 403 and 401 (parametrized): `CdseAuthError`, exactly one call, nothing left on disk.
   - 503 then success: two calls, file verified, sleep stub called once; persistent 503 raises after 3 attempts; a `botocore.exceptions.ConnectionClosedError` is retried; a 404 `ClientError` is not retried.
   - missing `CDSE_S3_SECRET_KEY`: raises `CdseCredentialsError`; message contains both variable names and `swan-wetland`; with a distinctive access key and unrelated env values set via `monkeypatch`, no value appears in `str(exc)` or `repr(exc)`; same for missing access key and for empty string; `repr(S3Credentials(...))` hides values.
   - multihash: a valid `0x16` hex decodes to code 0x16, length 32, the digest bytes; a code 0x16 multihash with a 31-byte digest (length byte 0x1f, or length 0x20 with 31 bytes) is rejected; trailing bytes, non-hex and empty input are rejected; `d50120...` decodes to code 0xd5 (varint continuation).
   - `plan_download` on the real fixture `cdse_dec2022_c1held` yields the layout `<cache>/<item id>/<last href segment>` for all six `DEFAULT_ASSET_KEYS` (equal to `tests.cdse_support.ASSET_KEYS`), and a missing `file:checksum` or a non-`s3://` href raises; a path-traversing file name is refused.
   - `make_client("https://eodata.dataspace.copernicus.eu", "default", creds)` builds without network, `meta.endpoint_url` and `meta.region_name` match, and the client is path style (Config addressing_style `path`).
3. Edit `data/SOURCES.md`: append the CDSE eodata row. URL `s3://eodata/Sentinel-2/MSI/L2A_N0500/` via `https://eodata.dataspace.copernicus.eu` (read by `src/wetland_change/sources/cdse/download.py`); licence Copernicus Sentinel data terms (free, open); fetched "per backfill-cdse run, first used 2026-12-04"; sha256 column "per file: the item's `file:checksum` (sha3-256), verified at download and listed in the run's download manifest"; crs EPSG:32750; redistribute_public true. Flat prose, no em dashes. `uv run pytest -q tests/test_sources.py` must pass.
4. Commit on the story branch: module, tests and SOURCES row.

### Batch 2, task 2 (after task 1): live test, 0xd5 algorithm, final gates

5. Create `tests/test_cdse_download_live.py` with `pytestmark = pytest.mark.live`: skip with a message naming both variables when either is unset; load the item `S2A_MSIL2A_20221227T021341_N0510_R060_T50JML_20240807T115431` from CDSE STAC using `load_cdse_settings(Path("config/cdse-backfill.toml"))` and `open_client`; build the client with `credentials_from_env` and `make_client` using the settings endpoint and region; `download_item(..., asset_keys=("SCL_20m", "product_metadata"), cache_dir=tmp_path)`; assert two records, both `verified`, files exist with `file:size` bytes, and SCL algorithm is sha3-256. It prints the metadata record's algorithm (not any key).
6. Probe which of md5, sha256, sha3-256, blake2b-256 (`hashlib.blake2b(digest_size=32)`) reproduces the `product_metadata` 0xd5 digest, using a throwaway script outside the repo (scratchpad) run with `python -I`, on the file the live test downloaded. Implement exactly the one that matches in `download.py` (code 0xd5 branch, algorithm name recorded in the record), update the 0xd5 stub test to use it; if none matches, keep size-only for 0xd5 with `algorithm = "size-only"` and say so in a code comment, the SOURCES row wording stays accurate (it says band and SCL checksums are sha3-256), and report it. Report the finding in the build result for the orchestrator's `story note`.
7. Run the live test with the env form in the batch prompt, then the four gates one per line, then the secret grep acceptance check, then commit.

## Acceptance mapping

- Stub tests: step 2. Missing-secret test: step 2. 0x16 decode and wrong-length reject: step 2. Live test and algorithm note: steps 5 and 6. Key-not-in-history grep: step 7. SOURCES row: step 3. Gates: step 7.
