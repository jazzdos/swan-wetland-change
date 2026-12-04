"""CDSE product downloader: layout, verification, retry and credential hygiene."""

from __future__ import annotations

import hashlib
import io
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from botocore.exceptions import (
    ClientError,
    ConnectionClosedError,
    IncompleteReadError,
)

import tests.cdse_support as cdse_support
from tests.cdse_support import load_cdse_fixture
from wetland_change.sources.cdse.download import (
    DEFAULT_ASSET_KEYS,
    CdseAuthError,
    CdseCredentialsError,
    CdseDownloadError,
    CdseVerificationError,
    DownloadRecord,
    Multihash,
    S3Credentials,
    credentials_from_env,
    download_item,
    make_client,
    parse_multihash,
    plan_download,
)

ITEM_ID = "S2X_MSIL2A_20221227T021341_TEST"
PREFIX = "Sentinel-2/MSI/L2A_N0500/2022/12/27/PROD.SAFE/GRANULE/G/IMG_DATA/R10m/"
NAME = "T50HMK_20221227T021341_B03_10m.jp2"
KEY = PREFIX + NAME
DATA = b"synthetic jp2 bytes " * 100


def sha3_checksum(data: bytes) -> str:
    return "1620" + hashlib.sha3_256(data).hexdigest()


def make_item(
    data: bytes = DATA,
    *,
    checksum: str | None = None,
    size: int | None = None,
    asset_key: str = "B03_10m",
    name: str = NAME,
) -> dict[str, Any]:
    return {
        "id": ITEM_ID,
        "assets": {
            asset_key: {
                "href": f"s3://eodata/{PREFIX}{name}",
                "file:size": len(data) if size is None else size,
                "file:checksum": checksum
                if checksum is not None
                else sha3_checksum(data),
            }
        },
    }


def client_error(status: int) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": "X", "Message": "m"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "GetObject",
    )


class StubClient:
    def __init__(self, *outcomes: bytes | BaseException) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, str]] = []

    def get_object(self, *, Bucket: str, Key: str) -> Any:  # noqa: N803
        self.calls.append({"Bucket": Bucket, "Key": Key})
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return {"Body": io.BytesIO(outcome)}


def no_sleep(seconds: float) -> None:
    return None


def run(
    item: dict[str, Any],
    client: StubClient,
    cache: Path,
    *,
    keys: tuple[str, ...] = ("B03_10m",),
    sleep: Callable[[float], None] = no_sleep,
    attempts: int = 3,
) -> list[DownloadRecord]:
    return download_item(
        item,
        client=client,
        cache_dir=cache,
        asset_keys=keys,
        attempts=attempts,
        sleep=sleep,
    )


def leftovers(cache: Path) -> list[Path]:
    return [p for p in cache.rglob("*") if p.is_file()]


def test_verified_download_writes_file_and_record(tmp_path: Path) -> None:
    item = make_item()
    client = StubClient(DATA)
    (record,) = run(item, client, tmp_path)
    dest = tmp_path / ITEM_ID / NAME
    assert dest.read_bytes() == DATA
    assert leftovers(tmp_path) == [dest]
    assert record.asset_key == "B03_10m"
    assert record.href == item["assets"]["B03_10m"]["href"]
    assert record.local_path == dest
    assert record.size == len(DATA)
    assert record.checksum == sha3_checksum(DATA)
    assert record.algorithm == "sha3-256"
    assert record.verified is True
    assert client.calls == [{"Bucket": "eodata", "Key": KEY}]
    manifest = record.as_manifest()
    assert manifest["local_path"] == str(dest)
    assert manifest["algorithm"] == "sha3-256"


def test_size_mismatch_raises_and_leaves_nothing(tmp_path: Path) -> None:
    item = make_item(size=len(DATA) + 1)
    with pytest.raises(CdseVerificationError):
        run(item, StubClient(DATA), tmp_path)
    assert leftovers(tmp_path) == []


def test_checksum_mismatch_raises_and_leaves_nothing(tmp_path: Path) -> None:
    other = bytes(b ^ 1 for b in DATA)
    assert len(other) == len(DATA)
    item = make_item(checksum=sha3_checksum(DATA))
    with pytest.raises(CdseVerificationError):
        run(item, StubClient(other), tmp_path)
    assert leftovers(tmp_path) == []


def test_verified_cache_hit_is_not_fetched(tmp_path: Path) -> None:
    dest = tmp_path / ITEM_ID / NAME
    dest.parent.mkdir(parents=True)
    dest.write_bytes(DATA)
    client = StubClient()
    (record,) = run(make_item(), client, tmp_path)
    assert client.calls == []
    assert record.verified is True
    assert record.local_path == dest


def test_bad_cached_file_is_refetched(tmp_path: Path) -> None:
    dest = tmp_path / ITEM_ID / NAME
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"x" * len(DATA))
    client = StubClient(DATA)
    run(make_item(), client, tmp_path)
    assert len(client.calls) == 1
    assert dest.read_bytes() == DATA
    assert leftovers(tmp_path) == [dest]


@pytest.mark.parametrize("status", [401, 403])
def test_auth_errors_stop_after_one_call(tmp_path: Path, status: int) -> None:
    client = StubClient(client_error(status), DATA)
    with pytest.raises(CdseAuthError) as info:
        run(make_item(), client, tmp_path)
    assert len(client.calls) == 1
    assert leftovers(tmp_path) == []
    assert str(status) in str(info.value)
    assert ITEM_ID in str(info.value)
    assert not issubclass(CdseAuthError, CdseVerificationError)
    assert not issubclass(CdseVerificationError, CdseAuthError)
    assert issubclass(CdseAuthError, CdseDownloadError)


def test_503_then_success_retries_once(tmp_path: Path) -> None:
    slept: list[float] = []
    client = StubClient(client_error(503), DATA)
    (record,) = run(make_item(), client, tmp_path, sleep=slept.append)
    assert len(client.calls) == 2
    assert record.verified is True
    assert len(slept) == 1


def test_three_503s_raise_after_three_calls(tmp_path: Path) -> None:
    client = StubClient(client_error(503), client_error(503), client_error(503))
    with pytest.raises(ClientError):
        run(make_item(), client, tmp_path)
    assert len(client.calls) == 3
    assert leftovers(tmp_path) == []


def test_connection_closed_is_retried(tmp_path: Path) -> None:
    client = StubClient(
        ConnectionClosedError(
            endpoint_url="https://eodata.example", connection_error="x"
        ),
        DATA,
    )
    (record,) = run(make_item(), client, tmp_path)
    assert len(client.calls) == 2
    assert record.verified is True


def test_incomplete_read_mid_stream_is_retried(tmp_path: Path) -> None:
    class Truncated:
        def __init__(self) -> None:
            self.sent = False

        def read(self, n: int) -> bytes:
            if not self.sent:
                self.sent = True
                return DATA[:3]
            raise IncompleteReadError(actual_bytes=3, expected_bytes=len(DATA))

    class TruncatedFirstClient(StubClient):
        def get_object(self, *, Bucket: str, Key: str) -> Any:  # noqa: N803
            if not self.calls:
                self.calls.append({"Bucket": Bucket, "Key": Key})
                return {"Body": Truncated()}
            return super().get_object(Bucket=Bucket, Key=Key)

    client = TruncatedFirstClient(DATA)
    (record,) = run(make_item(), client, tmp_path)
    assert len(client.calls) == 2
    assert record.verified is True
    assert len(leftovers(tmp_path)) == 1


def test_404_is_not_retried(tmp_path: Path) -> None:
    client = StubClient(client_error(404), DATA)
    with pytest.raises(ClientError):
        run(make_item(), client, tmp_path)
    assert len(client.calls) == 1
    assert leftovers(tmp_path) == []


def test_verification_error_is_not_retried(tmp_path: Path) -> None:
    client = StubClient(DATA, DATA)
    with pytest.raises(CdseVerificationError):
        run(make_item(size=len(DATA) + 5), client, tmp_path)
    assert len(client.calls) == 1


def test_stream_failure_removes_part_file(tmp_path: Path) -> None:
    class Broken:
        def read(self, n: int) -> bytes:
            if not hasattr(self, "sent"):
                self.sent = True
                return b"partial"
            raise OSError("boom")

    class BrokenClient(StubClient):
        def get_object(self, *, Bucket: str, Key: str) -> Any:  # noqa: N803
            self.calls.append({"Bucket": Bucket, "Key": Key})
            return {"Body": Broken()}

    with pytest.raises(OSError):
        run(make_item(), BrokenClient(), tmp_path, attempts=1)
    assert leftovers(tmp_path) == []


ACCESS = "AKIA-distinctive-access-9d2f"
SECRET = "distinctive-secret-77aa"


def assert_clean(exc: BaseException, environ: dict[str, str]) -> None:
    for text in (str(exc), repr(exc)):
        for value in environ.values():
            if value:
                assert value not in text
    assert "CDSE_S3_ACCESS_KEY" in str(exc)
    assert "CDSE_S3_SECRET_KEY" in str(exc)
    assert "swan-wetland" in str(exc)


def test_missing_secret_from_monkeypatched_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CDSE_S3_ACCESS_KEY", ACCESS)
    monkeypatch.setenv("UNRELATED_ONE", "value-one-xyz")
    monkeypatch.setenv("UNRELATED_TWO", "value-two-xyz")
    monkeypatch.delenv("CDSE_S3_SECRET_KEY", raising=False)
    with pytest.raises(CdseCredentialsError) as info:
        credentials_from_env()
    assert_clean(
        info.value,
        {
            "CDSE_S3_ACCESS_KEY": ACCESS,
            "UNRELATED_ONE": "value-one-xyz",
            "UNRELATED_TWO": "value-two-xyz",
        },
    )


def test_missing_access_key_explicit_environ() -> None:
    environ = {"CDSE_S3_SECRET_KEY": SECRET, "HOME": "/home/someone-distinct"}
    with pytest.raises(CdseCredentialsError) as info:
        credentials_from_env(environ)
    assert_clean(info.value, environ)


def test_empty_value_is_missing() -> None:
    environ = {"CDSE_S3_ACCESS_KEY": ACCESS, "CDSE_S3_SECRET_KEY": "", "X": "other-val"}
    with pytest.raises(CdseCredentialsError) as info:
        credentials_from_env(environ)
    assert_clean(info.value, environ)


def test_credentials_from_env_success() -> None:
    creds = credentials_from_env(
        {"CDSE_S3_ACCESS_KEY": ACCESS, "CDSE_S3_SECRET_KEY": SECRET}
    )
    assert creds == S3Credentials(ACCESS, SECRET)


def test_credentials_repr_hides_values() -> None:
    text = repr(S3Credentials("AK-visible-check", "SK-visible-check"))
    assert "AK-visible-check" not in text
    assert "SK-visible-check" not in text


DIGEST = bytes(range(32))


def test_multihash_sha3_256() -> None:
    mh = parse_multihash("1620" + DIGEST.hex())
    assert mh == Multihash(code=0x16, length=32, digest=DIGEST)


def test_multihash_two_byte_code() -> None:
    mh = parse_multihash("d50120" + DIGEST.hex())
    assert mh == Multihash(code=0xD5, length=32, digest=DIGEST)


@pytest.mark.parametrize(
    "text",
    [
        "161f" + DIGEST[:31].hex(),
        "1620" + DIGEST[:31].hex(),
        "1620" + DIGEST.hex() + "00",
        "1620" + DIGEST.hex()[:-1],
        "1620" + "zz" * 32,
        "",
        "16",
        "d501",
        "d5012" + "0" * 63,
    ],
)
def test_multihash_rejects_malformed(text: str) -> None:
    with pytest.raises(CdseVerificationError):
        parse_multihash(text)


def test_default_asset_keys_match_support() -> None:
    assert DEFAULT_ASSET_KEYS == cdse_support.ASSET_KEYS


@pytest.mark.parametrize("asset_key", DEFAULT_ASSET_KEYS)
def test_plan_download_layout_on_real_fixture(tmp_path: Path, asset_key: str) -> None:
    item = load_cdse_fixture("cdse_dec2022_c1held")
    href = item["assets"][asset_key]["href"]
    plan = plan_download(item, asset_key, tmp_path)
    assert plan.bucket == "eodata"
    assert plan.key == href.removeprefix("s3://eodata/")
    assert plan.destination == tmp_path / item["id"] / href.rsplit("/", 1)[-1]
    assert plan.size == item["assets"][asset_key]["file:size"]
    assert plan.checksum == item["assets"][asset_key]["file:checksum"]


def test_plan_missing_checksum_raises(tmp_path: Path) -> None:
    item = make_item()
    del item["assets"]["B03_10m"]["file:checksum"]
    with pytest.raises(CdseDownloadError) as info:
        plan_download(item, "B03_10m", tmp_path)
    assert ITEM_ID in str(info.value)
    assert "B03_10m" in str(info.value)


def test_plan_non_s3_href_raises(tmp_path: Path) -> None:
    item = make_item()
    item["assets"]["B03_10m"]["href"] = "https://example.org/x.jp2"
    with pytest.raises(CdseDownloadError):
        plan_download(item, "B03_10m", tmp_path)


def test_plan_missing_asset_raises(tmp_path: Path) -> None:
    with pytest.raises(CdseDownloadError):
        plan_download(make_item(), "B08_10m", tmp_path)


@pytest.mark.parametrize("bad_size", [None, "12", 1.5, True])
def test_plan_bad_size_raises(tmp_path: Path, bad_size: Any) -> None:
    item = make_item()
    item["assets"]["B03_10m"]["file:size"] = bad_size
    with pytest.raises(CdseDownloadError):
        plan_download(item, "B03_10m", tmp_path)
    del item["assets"]["B03_10m"]["file:size"]
    with pytest.raises(CdseDownloadError):
        plan_download(item, "B03_10m", tmp_path)


@pytest.mark.parametrize("name", ["..", ".", ""])
def test_plan_bad_file_name_raises(tmp_path: Path, name: str) -> None:
    item = make_item(name=name)
    with pytest.raises(CdseDownloadError):
        plan_download(item, "B03_10m", tmp_path)


def test_plan_backslash_file_name_raises(tmp_path: Path) -> None:
    item = make_item(name="a\\..\\b.jp2")
    with pytest.raises(CdseDownloadError):
        plan_download(item, "B03_10m", tmp_path)


@pytest.mark.parametrize("item_id", ["", ".", "..", "a/b", "a\\b"])
def test_plan_bad_item_id_raises(tmp_path: Path, item_id: str) -> None:
    item = make_item()
    item["id"] = item_id
    with pytest.raises(CdseDownloadError):
        plan_download(item, "B03_10m", tmp_path)


def test_unsupported_multihash_code_raises(tmp_path: Path) -> None:
    item = make_item(checksum="1220" + hashlib.sha256(DATA).hexdigest())
    with pytest.raises(CdseVerificationError):
        run(item, StubClient(DATA), tmp_path)
    assert leftovers(tmp_path) == []


XML = b"<xml>product metadata</xml>"


def xml_item(size: int, digest: str | None = None) -> dict[str, Any]:
    return make_item(
        XML,
        checksum="d50120" + (digest or hashlib.sha3_256(XML).hexdigest()),
        size=size,
        asset_key="product_metadata",
        name="MTD_MSIL2A.xml",
    )


def test_d5_code_is_verified_as_sha3_256(tmp_path: Path) -> None:
    (record,) = run(
        xml_item(len(XML)), StubClient(XML), tmp_path, keys=("product_metadata",)
    )
    assert record.algorithm == "sha3-256"
    assert record.verified is True
    assert (tmp_path / ITEM_ID / "MTD_MSIL2A.xml").read_bytes() == XML


def test_d5_wrong_digest_raises_and_leaves_nothing(tmp_path: Path) -> None:
    item = xml_item(len(XML), digest="ab" * 32)
    with pytest.raises(CdseVerificationError):
        run(item, StubClient(XML), tmp_path, keys=("product_metadata",))
    assert leftovers(tmp_path) == []


def test_d5_wrong_size_raises(tmp_path: Path) -> None:
    with pytest.raises(CdseVerificationError):
        run(
            xml_item(len(XML) + 1),
            StubClient(XML),
            tmp_path,
            keys=("product_metadata",),
        )
    assert leftovers(tmp_path) == []


def test_make_client_builds_without_network() -> None:
    client = make_client(
        "https://eodata.dataspace.copernicus.eu", "default", S3Credentials("AK", "SK")
    )
    assert client.meta.endpoint_url == "https://eodata.dataspace.copernicus.eu"
    assert client.meta.region_name == "default"
    assert client.meta.config.retries["total_max_attempts"] == 1
    assert client.meta.config.s3["addressing_style"] == "path"
