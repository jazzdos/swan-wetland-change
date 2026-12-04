"""Download Copernicus Data Space (CDSE) Sentinel-2 product files from eodata S3.

Windowed `/vsis3/` JP2 reads are far too slow, so the 2022 backfill downloads
whole band files and the product XML into a local cache and reads them there.
Each file is proved against the STAC item that names it: the byte count must
equal `file:size` and the digest must match `file:checksum`, a hex multihash.

Cache layout, read by another script: `<cache_dir>/<item id>/<file name>`, where
the file name is the last path segment of the asset href.

Multihash code 0x16 (band files) and code 0xd5 (the product XML) both carry a
32-byte sha3-256 digest, checked in full; a live probe on 2026-12-04 reproduced
the 0xd5 digest of a product XML as sha3-256 (md5, sha256 and blake2b-256 did
not match). `_HASH_ALGORITHMS` is the one place that maps a code to a hash
constructor.

Endpoint, region and cache directory are always arguments. No logging, and no
exception message or repr carries a key or an environment value.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path
from typing import Any, Final, Protocol

import botocore.exceptions
import botocore.session
from botocore.config import Config

from wetland_change.raster.retry import is_transient_error, retry_transient

DEFAULT_ASSET_KEYS: Final[tuple[str, ...]] = (
    "B03_10m",
    "B04_10m",
    "B08_10m",
    "B11_20m",
    "SCL_20m",
    "product_metadata",
)
ACCESS_KEY_ENV: Final = "CDSE_S3_ACCESS_KEY"
SECRET_KEY_ENV: Final = "CDSE_S3_SECRET_KEY"

_CHUNK: Final = 1024 * 1024
_SHA3_256_CODES: Final = (0x16, 0xD5)
_SHA3_256_LENGTH: Final = 32
_MAX_VARINT_BYTES: Final = 9
_HEX: Final = re.compile(r"[0-9a-fA-F]+")

#: Multihash code -> (algorithm name, hash constructor).
_HASH_ALGORITHMS: Final[dict[int, tuple[str, Callable[[], Any]]]] = {
    0x16: ("sha3-256", hashlib.sha3_256),
    0xD5: ("sha3-256", hashlib.sha3_256),
}


class CdseDownloadError(Exception):
    """Base class for downloader failures."""


class CdseCredentialsError(CdseDownloadError):
    """The S3 credentials are not set."""


class CdseAuthError(CdseDownloadError):
    """eodata answered 401 or 403; never retried, so the caller can stop the run."""


class CdseVerificationError(CdseDownloadError):
    """A file or checksum failed verification against the STAC item."""


@dataclass(frozen=True)
class Multihash:
    code: int
    length: int
    digest: bytes


def _read_varint(data: bytes, start: int, what: str) -> tuple[int, int]:
    value = 0
    for offset in range(_MAX_VARINT_BYTES):
        index = start + offset
        if index >= len(data):
            raise CdseVerificationError(f"malformed multihash: truncated {what}")
        byte = data[index]
        value |= (byte & 0x7F) << (7 * offset)
        if not byte & 0x80:
            return value, index + 1
    raise CdseVerificationError(f"malformed multihash: {what} varint too long")


def parse_multihash(hex_text: str) -> Multihash:
    """Decode a hex multihash: varint code, varint length, then the digest."""
    if not hex_text or len(hex_text) % 2 or not _HEX.fullmatch(hex_text):
        raise CdseVerificationError(
            "malformed multihash: not an even-length hex string"
        )
    data = bytes.fromhex(hex_text)
    code, pos = _read_varint(data, 0, "code")
    length, pos = _read_varint(data, pos, "length")
    digest = data[pos:]
    if len(digest) != length:
        raise CdseVerificationError(
            f"malformed multihash: length {length} but {len(digest)} digest bytes"
        )
    if code in _SHA3_256_CODES and length != _SHA3_256_LENGTH:
        raise CdseVerificationError(
            f"malformed multihash: sha3-256 needs {_SHA3_256_LENGTH} bytes, "
            f"got {length}"
        )
    return Multihash(code=code, length=length, digest=digest)


@dataclass(frozen=True)
class S3Credentials:
    access_key: str = field(repr=False)
    secret_key: str = field(repr=False)


def credentials_from_env(environ: Mapping[str, str] = os.environ) -> S3Credentials:
    access_key = environ.get(ACCESS_KEY_ENV)
    secret_key = environ.get(SECRET_KEY_ENV)
    if not access_key or not secret_key:
        raise CdseCredentialsError(
            f"CDSE S3 credentials missing: set both {ACCESS_KEY_ENV} and "
            f"{SECRET_KEY_ENV} (1Password item luminosity / swan-wetland)"
        )
    return S3Credentials(access_key=access_key, secret_key=secret_key)


class S3Client(Protocol):
    def get_object(self, *, Bucket: str, Key: str) -> Any: ...  # noqa: N803


def make_client(endpoint: str, region: str, credentials: S3Credentials) -> Any:
    """Build a path-style S3 client for eodata. Builds without network access."""
    return botocore.session.get_session().create_client(
        "s3",
        endpoint_url=endpoint,
        region_name=region,
        aws_access_key_id=credentials.access_key,
        aws_secret_access_key=credentials.secret_key,
        config=Config(
            s3={"addressing_style": "path"},
            retries={"total_max_attempts": 1},
            connect_timeout=30,
            read_timeout=120,
        ),
    )


@dataclass(frozen=True)
class DownloadRecord:
    asset_key: str
    href: str
    local_path: Path
    size: int
    checksum: str
    algorithm: str
    verified: bool

    def as_manifest(self) -> dict[str, Any]:
        return {
            "asset_key": self.asset_key,
            "href": self.href,
            "local_path": str(self.local_path),
            "size": self.size,
            "checksum": self.checksum,
            "algorithm": self.algorithm,
            "verified": self.verified,
        }


@dataclass(frozen=True)
class DownloadPlan:
    item_id: str
    asset_key: str
    href: str
    bucket: str
    key: str
    destination: Path
    size: int
    checksum: str


def _unsafe_name(name: str) -> bool:
    return name in ("", ".", "..") or "/" in name or "\\" in name


def plan_download(
    item: Mapping[str, Any], asset_key: str, cache_dir: Path
) -> DownloadPlan:
    """Resolve where one asset comes from and where it lands. Never defaults a field."""
    item_id = item.get("id")
    if not isinstance(item_id, str) or _unsafe_name(item_id):
        raise CdseDownloadError(f"item id is not a safe directory name: {item_id!r}")

    def fail(reason: str) -> CdseDownloadError:
        return CdseDownloadError(f"item {item_id} asset {asset_key}: {reason}")

    asset = (item.get("assets") or {}).get(asset_key)
    if not isinstance(asset, Mapping):
        raise fail("asset missing")
    href = asset.get("href")
    if not isinstance(href, str) or not href.startswith("s3://"):
        raise fail("href is missing or not an s3:// URL")
    size = asset.get("file:size")
    if not isinstance(size, int) or isinstance(size, bool):
        raise fail("file:size is missing or not an integer")
    checksum = asset.get("file:checksum")
    if not isinstance(checksum, str) or not checksum:
        raise fail("file:checksum is missing")
    bucket, _, key = href.removeprefix("s3://").partition("/")
    if not bucket or not key:
        raise fail("href has no bucket or key")
    name = key.rsplit("/", 1)[-1]
    if _unsafe_name(name):
        raise fail("href file name is not safe")
    return DownloadPlan(
        item_id=item_id,
        asset_key=asset_key,
        href=href,
        bucket=bucket,
        key=key,
        destination=cache_dir / item_id / name,
        size=size,
        checksum=checksum,
    )


def _verify(plan: DownloadPlan, multihash: Multihash, size: int, digest: bytes) -> str:
    """Check size then digest; return the algorithm name. Raise on any mismatch."""
    algorithm = _HASH_ALGORITHMS[multihash.code][0]
    if size != plan.size:
        raise CdseVerificationError(
            f"item {plan.item_id} asset {plan.asset_key}: "
            f"size {size} != file:size {plan.size}"
        )
    if digest != multihash.digest:
        raise CdseVerificationError(
            f"item {plan.item_id} asset {plan.asset_key}: {algorithm} checksum mismatch"
        )
    return algorithm


def _hasher_for(multihash: Multihash, plan: DownloadPlan) -> Any:
    entry = _HASH_ALGORITHMS.get(multihash.code)
    if entry is None:
        raise CdseVerificationError(
            f"item {plan.item_id} asset {plan.asset_key}: "
            f"unsupported multihash code {multihash.code:#x}"
        )
    return entry[1]()


def _verify_cached(plan: DownloadPlan, multihash: Multihash) -> str | None:
    """Algorithm name if the cached file verifies, else None."""
    path = plan.destination
    if not path.is_file():
        return None
    hasher = _hasher_for(multihash, plan)
    size = 0
    with path.open("rb") as handle:
        while chunk := handle.read(_CHUNK):
            size += len(chunk)
            hasher.update(chunk)
    try:
        return _verify(plan, multihash, size, hasher.digest())
    except CdseVerificationError:
        return None


def _status(exc: BaseException) -> int | None:
    if isinstance(exc, botocore.exceptions.ClientError):
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
        return status if isinstance(status, int) else None
    return None


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, CdseDownloadError):
        return False
    if isinstance(exc, botocore.exceptions.ClientError):
        status = _status(exc)
        return status is not None and (status == 429 or status >= 500)
    if isinstance(
        exc,
        botocore.exceptions.ConnectionError
        | botocore.exceptions.HTTPClientError
        | botocore.exceptions.IncompleteReadError,
    ):
        return True
    return is_transient_error(exc)


def _fetch(client: S3Client, plan: DownloadPlan, multihash: Multihash) -> str:
    """One download attempt into a temp file, verified, then moved into place."""
    destination = plan.destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = destination.with_name(destination.name + ".part")
    try:
        try:
            response = client.get_object(Bucket=plan.bucket, Key=plan.key)
        except botocore.exceptions.ClientError as exc:
            status = _status(exc)
            if status in (401, 403):
                raise CdseAuthError(
                    f"item {plan.item_id} asset {plan.asset_key}: "
                    f"eodata returned HTTP {status}"
                ) from exc
            raise
        hasher = _hasher_for(multihash, plan)
        size = 0
        body = response["Body"]
        with temp.open("wb") as handle:
            while chunk := body.read(_CHUNK):
                handle.write(chunk)
                size += len(chunk)
                hasher.update(chunk)
        algorithm = _verify(plan, multihash, size, hasher.digest())
        os.replace(temp, destination)
        return algorithm
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def download_item(
    item: Mapping[str, Any],
    *,
    client: S3Client,
    cache_dir: Path,
    asset_keys: tuple[str, ...] = DEFAULT_ASSET_KEYS,
    attempts: int = 3,
    sleep: Callable[[float], None] = time.sleep,
) -> list[DownloadRecord]:
    """Fetch and verify each asset into the cache; verified cached files are kept."""
    records: list[DownloadRecord] = []
    for asset_key in asset_keys:
        plan = plan_download(item, asset_key, cache_dir)
        multihash = parse_multihash(plan.checksum)
        algorithm = _verify_cached(plan, multihash)
        if algorithm is None:
            algorithm = retry_transient(
                partial(_fetch, client, plan, multihash),
                attempts=attempts,
                is_transient=_is_transient,
                sleep=sleep,
            )
        records.append(
            DownloadRecord(
                asset_key=asset_key,
                href=plan.href,
                local_path=plan.destination,
                size=plan.size,
                checksum=plan.checksum,
                algorithm=algorithm,
                verified=True,
            )
        )
    return records
