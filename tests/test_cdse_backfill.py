"""Offline tests of the CDSE backfill, over synthetic JPEG 2000 products."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq
import pytest

from tests.cdse_backfill_support import (
    SECOND_DATETIME,
    SECOND_ID,
    StubS3,
    aoi_polygon,
    cdse_item,
    product_files,
    write_cdse_config,
)
from tests.cdse_support import ASSET_KEYS, load_cdse_fixture
from tests.test_cdse_overlap import overlap
from tests.test_pipeline import RecordingClient, _config
from wetland_change.catalogue.item import parse_timestamp
from wetland_change.config import PipelineConfig
from wetland_change.ledger import MAX_ATTEMPTS, read_ledger
from wetland_change.manifest import manifest_path
from wetland_change.outputs.geoparquet import observation_path, read_observations
from wetland_change.outputs.provenance import FOOTER_KEYS
from wetland_change.pipeline import RunIdReusedError
from wetland_change.runtime import capture_environment
from wetland_change.sources.cdse.adapter import scene_from_cdse_item
from wetland_change.sources.cdse.backfill import (
    CdseBackfillResult,
    OutputRootError,
    backfill_cdse_once,
    downloads_manifest_path,
    local_output_root,
)
from wetland_change.sources.cdse.scope import cdse_key
from wetland_change.sources.cdse.settings import CdseSettings, load_cdse_settings
from wetland_change.store import OutputStore

NOW = datetime(2026, 12, 4, tzinfo=UTC)
START = datetime(2022, 2, 1, tzinfo=UTC)
END = datetime(2022, 3, 31, 23, 59, 59, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)


class Env:
    """One test's config, clients and output root."""

    def __init__(
        self,
        tmp_path: Path,
        items: list[dict[str, Any]],
        objects: dict[str, bytes],
        *,
        exclude_c1_held: bool = True,
        **s3_kwargs: Any,
    ) -> None:
        self.tmp_path = tmp_path
        self.cfg: PipelineConfig = _config(tmp_path)
        self.cdse_config = write_cdse_config(tmp_path, exclude_c1_held=exclude_c1_held)
        self.settings: CdseSettings = load_cdse_settings(self.cdse_config)
        self.config_path = tmp_path / "pipeline.toml"
        self.config_path.write_text("# test\n")
        self.root = tmp_path / "out"
        self.cdse = RecordingClient(items)
        self.c1 = RecordingClient([]) if exclude_c1_held else None
        self.s3 = StubS3(objects, **s3_kwargs)

    def run(
        self, now: datetime = NOW, *, keep_downloads: bool = False
    ) -> CdseBackfillResult:
        return backfill_cdse_once(
            self.cfg,
            self.settings,
            start=START,
            end=END,
            output_root=self.root,
            cdse_client=self.cdse,
            c1_client=self.c1,
            s3_client=self.s3,
            polygons=[aoi_polygon()],
            now=now,
            config_path=self.config_path,
            cdse_config_path=self.cdse_config,
            keep_downloads=keep_downloads,
        )

    def ledger(self) -> list[dict[str, Any]]:
        return read_ledger(OutputStore(str(self.root))).to_pylist()

    def json_at(self, path: str) -> dict[str, Any]:
        loaded: dict[str, Any] = json.loads((self.root / path).read_text())
        return loaded


def single(
    tmp_path: Path, **kwargs: Any
) -> tuple[Env, dict[str, Any], dict[str, bytes]]:
    files = product_files(tmp_path / "src")
    item, objects = cdse_item(files)
    return Env(tmp_path, [item], objects, **kwargs), item, files


# local_output_root


@pytest.mark.parametrize(
    "value",
    [
        "s3://bucket/x",
        "S3://bucket/x",
        "file:///tmp/x",
        "gs://bucket/x",
        "https://example.invalid/x",
    ],
)
def test_output_root_refuses_urls(value: str) -> None:
    with pytest.raises(OutputRootError, match="local directory") as err:
        local_output_root(value)
    assert value in str(err.value)


def test_output_root_refuses_empty_and_regular_file(tmp_path: Path) -> None:
    with pytest.raises(OutputRootError):
        local_output_root("")
    regular = tmp_path / "file.txt"
    regular.write_text("x")
    with pytest.raises(OutputRootError, match="local directory") as err:
        local_output_root(str(regular))
    assert str(regular) in str(err.value)


def test_output_root_resolves_without_creating(tmp_path: Path) -> None:
    missing = tmp_path / "a" / ".." / "new"
    assert local_output_root(str(missing)) == (tmp_path / "new").resolve()
    assert not (tmp_path / "new").exists()
    assert local_output_root(str(tmp_path)) == tmp_path.resolve()


# staged outputs


def test_staged_outputs(tmp_path: Path) -> None:
    env, item, files = single(tmp_path)
    result = env.run()
    item_id = item["id"]
    path = observation_path(2022, "50HMK", item_id)
    assert path == f"observations/year=2022/tile=50HMK/obs_{item_id}.parquet"
    assert sorted(
        p.relative_to(env.root).as_posix()
        for p in env.root.glob("observations/**/*.parquet")
    ) == [path]
    frame = read_observations(OutputStore(str(env.root)))
    assert len(frame) > 0
    assert frame["dea_wo_agreement"].isna().all()
    footer = pq.read_metadata(env.root / path).metadata
    for key in FOOTER_KEYS:
        assert key.encode() in footer
    assert json.loads(footer[b"copernicus_notice"])["years"] == [2022]

    rows = env.ledger()
    assert len(rows) == 1
    row = rows[0]
    assert row["status"] == "succeeded"
    assert row["collection"] == "sentinel-2-l2a"
    assert row["run_kind"] == "backfill"
    assert row["attempts"] == 1
    assert row["source_item"] == json.dumps(item, sort_keys=True)

    run_id = result.manifest.run_id
    manifest = env.json_at(manifest_path(run_id))
    assert manifest["processed"] == 1
    assert manifest["failed"] == 0
    assert manifest["kind"] == "backfill"
    assert manifest["endpoint"] == env.settings.stac_endpoint
    assert manifest["collection"] == "sentinel-2-l2a"
    assert manifest["operation_epsg"] == 32750
    assert manifest["config_sha256"] == hashlib.sha256(b"# test\n").hexdigest()
    assert path in manifest["observation_files"]

    downloads = env.json_at(downloads_manifest_path(run_id))
    assert result.downloads_path == downloads_manifest_path(run_id)
    assert (
        downloads["cdse_config_sha256"]
        == hashlib.sha256(env.cdse_config.read_bytes()).hexdigest()
    )
    assert downloads["git_commit"] == capture_environment().git_commit
    assert downloads["stopped_by"] is None
    assert len(downloads["items"]) == 1
    listed = downloads["items"][0]["files"]
    assert [f["asset_key"] for f in listed] == list(ASSET_KEYS)
    for entry in listed:
        assert entry["href"].startswith("s3://eodata/")
        assert entry["size"] == len(files[entry["asset_key"]])
        assert entry["algorithm"] == "sha3-256"
        assert entry["verified"] is True

    assert not (tmp_path / "cache" / item_id).exists()
    assert len(env.s3.calls) == 6
    assert {c["Bucket"] for c in env.s3.calls} == {"eodata"}
    assert env.c1 is not None
    assert len(env.c1.main_searches) == 1
    assert result.stopped_by is None


def test_rerun_skips_the_seen_item(tmp_path: Path) -> None:
    env, _, _ = single(tmp_path)
    env.run()
    before_files = sorted(
        p.name for p in (env.root / "ledger").rglob("*") if p.is_file()
    )
    before_table = read_ledger(OutputStore(str(env.root)))
    calls = len(env.s3.calls)
    result = env.run(LATER)
    assert result.manifest.processed == 0
    assert result.manifest.discovered == 0
    assert result.manifest.skipped_seen == 1
    after_files = sorted(
        p.name for p in (env.root / "ledger").rglob("*") if p.is_file()
    )
    assert after_files == before_files
    assert read_ledger(OutputStore(str(env.root))).equals(before_table)
    assert len(env.s3.calls) == calls
    assert len(list((env.root / "runs").glob("*.json"))) == 2
    assert env.json_at(result.downloads_path)["items"] == []


def test_keep_downloads_leaves_a_cache_the_overlap_script_reads(
    tmp_path: Path,
) -> None:
    env, item, files = single(tmp_path)
    env.run(keep_downloads=True)
    item_id = item["id"]
    cache = tmp_path / "cache"
    local: dict[str, Path] = {}
    for key in ASSET_KEYS:
        name = item["assets"][key]["href"].rsplit("/", 1)[-1]
        path = cache / item_id / name
        assert path.read_bytes() == files[key]
        local[key] = path
    loaded = json.loads(env.ledger()[0]["source_item"])
    assert loaded == item
    assert cdse_key(loaded) == cdse_key(item)
    scene = scene_from_cdse_item(loaded, local, env.settings)
    assert scene.item_id == item_id
    assert scene.datetime == parse_timestamp(item["properties"]["datetime"])
    assert scene.tile == "50HMK"
    assert scene.epsg == 32750
    assert Path(scene.bands["green"].href).is_relative_to(cache)
    built = overlap.cdse_scene(loaded, env.settings, cache)
    assert built.item_id == item_id
    side = overlap.read_side(env.root, name="cdse", collection=env.settings.collection)
    assert [s.item_id for s in side.outside_window] == [item_id]


def test_scaling_mismatch_is_a_failed_row(tmp_path: Path) -> None:
    files = product_files(tmp_path / "src", add_offset=-2000)
    item, objects = cdse_item(files)
    env = Env(tmp_path, [item], objects)
    result = env.run()
    rows = env.ledger()
    assert len(rows) == 1
    assert rows[0]["status"] == "failed"
    assert rows[0]["error"].startswith("ScalingMismatch")
    assert rows[0]["collection"] == "sentinel-2-l2a"
    assert result.manifest.failed == 1
    assert result.manifest.processed == 0
    assert not list(env.root.glob("observations/**/*.parquet"))
    assert not (tmp_path / "cache" / item["id"]).exists()
    listed = env.json_at(result.downloads_path)["items"][0]["files"]
    assert len(listed) == 6
    assert all(f["verified"] for f in listed)


@pytest.mark.parametrize("status", [401, 403])
def test_auth_refusal_stops_the_run(tmp_path: Path, status: int) -> None:
    files = product_files(tmp_path / "src")
    first, objects = cdse_item(files)
    second, more = cdse_item(files, item_id=SECOND_ID, sensed=SECOND_DATETIME)
    env = Env(
        tmp_path, [first, second], {**objects, **more}, deny_from_call=7, status=status
    )
    result = env.run()
    assert result.stopped_by is not None
    assert f"HTTP {status}" in result.stopped_by
    assert SECOND_ID in result.stopped_by
    assert len(env.s3.calls) == 7
    rows = env.ledger()
    assert [(r["item_id"], r["status"]) for r in rows] == [(first["id"], "succeeded")]
    assert result.manifest.ledger_files
    for path in result.manifest.ledger_files:
        assert (env.root / path).exists()
    manifest = env.json_at(manifest_path(result.manifest.run_id))
    assert (manifest["processed"], manifest["failed"], manifest["discovered"]) == (
        1,
        0,
        2,
    )
    downloads = env.json_at(result.downloads_path)
    assert downloads["stopped_by"] == result.stopped_by
    assert [i["item_id"] for i in downloads["items"]] == [first["id"]]
    assert (env.root / observation_path(2022, "50HMK", first["id"])).exists()
    assert not (tmp_path / "cache" / first["id"]).exists()
    assert not (tmp_path / "cache" / SECOND_ID).exists()


def test_refusals_are_ledgered_once(tmp_path: Path) -> None:
    files = product_files(tmp_path / "src")
    item, objects = cdse_item(files)
    cloudy = load_cdse_fixture("cdse_50jml_20220225_cloud")
    env = Env(tmp_path, [item, cloudy], objects)
    result = env.run()
    rejected = [r for r in env.ledger() if r["status"] == "rejected"]
    assert len(rejected) == 1
    row = rejected[0]
    assert row["item_id"] == cloudy["id"]
    assert row["error"] == "cloud: cloud cover 20.44 against 20.0"
    assert row["updated"] == parse_timestamp(cloudy["properties"]["updated"])
    assert row["run_kind"] == "backfill"
    assert result.manifest.rejected == 1
    ledger_before = read_ledger(OutputStore(str(env.root)))
    again = env.run(LATER)
    assert again.manifest.rejected == 0
    assert again.manifest.skipped_seen == 2
    assert read_ledger(OutputStore(str(env.root))).equals(ledger_before)


def test_checksum_mismatch_fails_then_retries(tmp_path: Path) -> None:
    files = product_files(tmp_path / "src")
    item, objects = cdse_item(files)
    key = item["assets"]["B04_10m"]["href"].removeprefix("s3://eodata/")
    corrupted = {**objects, key: b"x" + objects[key]}
    env = Env(tmp_path, [item], corrupted)
    result = env.run()
    rows = env.ledger()
    assert len(rows) == 1
    row = rows[0]
    assert row["status"] == "failed"
    assert row["error"].startswith("CdseVerificationError")
    assert row["collection"] == "sentinel-2-l2a"
    assert row["tile"] == "50HMK"
    assert row["attempts"] == 1
    assert row["source_item"] == json.dumps(item, sort_keys=True)
    assert result.manifest.failed == 1
    assert env.json_at(result.downloads_path)["items"] == []
    assert not (tmp_path / "cache" / item["id"]).exists()

    env.s3.objects = objects
    env.run(LATER)
    latest = [r for r in env.ledger() if r["status"] == "succeeded"]
    assert len(latest) == 1
    assert latest[0]["attempts"] == 2


def test_malformed_item_is_a_failed_row(tmp_path: Path) -> None:
    files = product_files(tmp_path / "src")
    item, objects = cdse_item(files)
    del item["properties"]["created"]
    env = Env(tmp_path, [item], objects)
    result = env.run()
    rows = env.ledger()
    assert len(rows) == 1
    row = rows[0]
    assert row["status"] == "failed"
    assert row["error"].startswith("CdseItemError")
    assert "properties.created" in row["error"]
    assert row["attempts"] == 1
    assert row["collection"] == "sentinel-2-l2a"
    assert row["tile"] == "50HMK"
    assert row["run_kind"] == "backfill"
    assert row["source_item"] == json.dumps(item, sort_keys=True)
    assert result.manifest.failed == 1
    assert result.manifest.processed == 0
    assert not list(env.root.glob("observations/**/*.parquet"))
    assert not (tmp_path / "cache" / item["id"]).exists()
    listed = env.json_at(result.downloads_path)["items"][0]["files"]
    assert len(listed) == 6


def test_exhausted_item_is_skipped_on_rerun(tmp_path: Path) -> None:
    files = product_files(tmp_path / "src")
    item, objects = cdse_item(files)
    key = item["assets"]["B04_10m"]["href"].removeprefix("s3://eodata/")
    env = Env(tmp_path, [item], {**objects, key: b"x" + objects[key]})
    for n in range(MAX_ATTEMPTS):
        result = env.run(NOW + timedelta(hours=n))
        assert result.manifest.failed == 1
    assert [r["attempts"] for r in env.ledger()] == [1, 2, 3]
    assert result.manifest.exhausted_items == [item["id"]]
    calls = len(env.s3.calls)
    ledger_before = read_ledger(OutputStore(str(env.root)))

    again = env.run(NOW + timedelta(hours=MAX_ATTEMPTS))
    assert len(env.s3.calls) == calls
    assert again.manifest.discovered == 0
    assert again.manifest.failed == 0
    assert again.manifest.skipped_seen == 1
    assert again.manifest.exhausted_items == [item["id"]]
    assert again.manifest.exhausted == 1
    assert read_ledger(OutputStore(str(env.root))).equals(ledger_before)
    assert env.json_at(again.downloads_path)["items"] == []


def test_same_run_id_is_refused_before_any_search(tmp_path: Path) -> None:
    env, _, _ = single(tmp_path)
    env.run()
    searches = len(env.cdse.main_searches)
    with pytest.raises(RunIdReusedError):
        env.run()
    assert len(env.cdse.main_searches) == searches


def test_downloads_manifest_alone_blocks_a_reused_run_id(tmp_path: Path) -> None:
    env, _, _ = single(tmp_path)
    store = OutputStore(str(env.root))
    store.write_bytes(downloads_manifest_path("20261204T000000Z"), b"{}")
    with pytest.raises(RunIdReusedError):
        env.run()
    assert env.cdse.main_searches == []


def test_c1_client_is_optional_only_without_the_c1_exclusion(tmp_path: Path) -> None:
    env, _, _ = single(tmp_path, exclude_c1_held=False)
    assert env.c1 is None
    assert env.run().manifest.processed == 1

    other = tmp_path / "other"
    other.mkdir()
    env2, _, _ = single(other)
    env2.c1 = None
    with pytest.raises(ValueError, match="c1"):
        env2.run()


def test_bad_bounds_are_refused(tmp_path: Path) -> None:
    env, _, _ = single(tmp_path)
    naive = datetime(2022, 2, 1)
    for start, end in ((naive, END), (START, naive), (END, START)):
        with pytest.raises(ValueError):
            backfill_cdse_once(
                env.cfg,
                env.settings,
                start=start,
                end=end,
                output_root=env.root,
                cdse_client=env.cdse,
                c1_client=env.c1,
                s3_client=env.s3,
                polygons=[aoi_polygon()],
                now=NOW,
                config_path=env.config_path,
                cdse_config_path=env.cdse_config,
            )
    assert env.cdse.main_searches == []
