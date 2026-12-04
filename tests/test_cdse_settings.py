import tomllib
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from wetland_change.sources.cdse.settings import (
    DEFAULT_BACKFILL_CONFIG,
    DEFAULT_OVERLAP_CONFIG,
    CdseSettings,
    load_cdse_settings,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKFILL = REPO_ROOT / DEFAULT_BACKFILL_CONFIG
OVERLAP = REPO_ROOT / DEFAULT_OVERLAP_CONFIG
BAND_KEYS = ["green", "red", "nir", "swir16"]


def _raw() -> dict[str, Any]:
    with BACKFILL.open("rb") as handle:
        return tomllib.load(handle)


def _scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return repr(value)


def _dump(raw: dict[str, Any]) -> str:
    lines = [f"{k} = {_scalar(v)}" for k, v in raw.items() if not isinstance(v, dict)]
    for key, table in raw.items():
        if isinstance(table, dict):
            lines.append(f"\n[{key}]")
            lines.extend(f"{k} = {_scalar(v)}" for k, v in table.items())
    return "\n".join(lines) + "\n"


def _write(tmp_path: Path, raw: dict[str, Any]) -> Path:
    path = tmp_path / "cdse.toml"
    path.write_text(_dump(raw), encoding="utf-8")
    return path


def test_default_paths() -> None:
    assert Path("config/cdse-backfill.toml") == DEFAULT_BACKFILL_CONFIG
    assert Path("config/cdse-overlap.toml") == DEFAULT_OVERLAP_CONFIG


def test_unbroken_round_trip_loads(tmp_path: Path) -> None:
    assert load_cdse_settings(_write(tmp_path, _raw())) == load_cdse_settings(BACKFILL)


def test_backfill_values() -> None:
    s = load_cdse_settings(BACKFILL)
    assert s.stac_endpoint == "https://stac.dataspace.copernicus.eu/v1"
    assert s.collection == "sentinel-2-l2a"
    assert s.start == datetime(2022, 1, 1, tzinfo=UTC)
    assert s.end == datetime(2022, 11, 30, 23, 59, 59, tzinfo=UTC)
    assert s.baseline_prefix == "05."
    assert s.expected_scale == 0.0001
    assert s.expected_offset == -0.1
    assert s.s3_endpoint == "https://eodata.dataspace.copernicus.eu"
    assert s.s3_region == "default"
    assert s.cache_dir == Path("scratch/cdse-cache")
    assert s.band_assets.green == "B03_10m"
    assert s.band_assets.red == "B04_10m"
    assert s.band_assets.nir == "B08_10m"
    assert s.band_assets.swir16 == "B11_20m"
    assert s.scl_asset == "SCL_20m"
    assert s.metadata_asset == "product_metadata"
    assert s.exclude_c1_held is True


def test_overlap_values() -> None:
    s = load_cdse_settings(OVERLAP)
    assert s.start == datetime(2022, 12, 1, tzinfo=UTC)
    assert s.end == datetime(2023, 2, 28, 23, 59, 59, tzinfo=UTC)
    assert s.exclude_c1_held is False


def test_overlap_differs_from_backfill_only_in_window_and_hold_flag() -> None:
    differing = {"start", "end", "exclude_c1_held"}

    def rest(path: Path) -> dict[str, Any]:
        dump = load_cdse_settings(path).model_dump()
        return {k: v for k, v in dump.items() if k not in differing}

    assert rest(BACKFILL) == rest(OVERLAP)


def test_settings_are_frozen() -> None:
    s = load_cdse_settings(BACKFILL)
    with pytest.raises(ValidationError):
        s.scl_asset = "other"  # type: ignore[misc]


@pytest.mark.parametrize("key", [k for k in _raw() if k != "band_assets"])
def test_missing_top_level_key_fails(tmp_path: Path, key: str) -> None:
    raw = _raw()
    del raw[key]
    with pytest.raises(ValidationError):
        load_cdse_settings(_write(tmp_path, raw))


def test_missing_band_assets_table_fails(tmp_path: Path) -> None:
    raw = _raw()
    del raw["band_assets"]
    with pytest.raises(ValidationError):
        load_cdse_settings(_write(tmp_path, raw))


@pytest.mark.parametrize("key", BAND_KEYS)
def test_missing_band_asset_key_fails(tmp_path: Path, key: str) -> None:
    raw = _raw()
    del raw["band_assets"][key]
    with pytest.raises(ValidationError):
        load_cdse_settings(_write(tmp_path, raw))


def test_unknown_top_level_key_fails(tmp_path: Path) -> None:
    raw = _raw()
    raw["surprise"] = "x"
    with pytest.raises(ValidationError):
        load_cdse_settings(_write(tmp_path, raw))


def test_unknown_band_asset_key_fails(tmp_path: Path) -> None:
    raw = _raw()
    raw["band_assets"]["swir22"] = "B12_20m"
    with pytest.raises(ValidationError):
        load_cdse_settings(_write(tmp_path, raw))


def test_naive_start_fails(tmp_path: Path) -> None:
    raw = _raw()
    raw["start"] = datetime(2022, 1, 1)
    with pytest.raises(ValidationError, match="timezone"):
        load_cdse_settings(_write(tmp_path, raw))


def test_naive_end_fails(tmp_path: Path) -> None:
    raw = _raw()
    raw["end"] = datetime(2022, 11, 30)
    with pytest.raises(ValidationError, match="timezone"):
        load_cdse_settings(_write(tmp_path, raw))


def test_start_not_before_end_fails(tmp_path: Path) -> None:
    raw = _raw()
    raw["start"] = raw["end"]
    with pytest.raises(ValidationError, match="before"):
        load_cdse_settings(_write(tmp_path, raw))


@pytest.mark.parametrize("collection", ["sentinel-2-c1-l2a", "other", ""])
def test_wrong_collection_fails(tmp_path: Path, collection: str) -> None:
    raw = _raw()
    raw["collection"] = collection
    with pytest.raises(ValidationError, match="sentinel-2-l2a"):
        load_cdse_settings(_write(tmp_path, raw))


@pytest.mark.parametrize("key", ["baseline_prefix", "scl_asset", "metadata_asset"])
def test_empty_top_level_string_fails(tmp_path: Path, key: str) -> None:
    raw = _raw()
    raw[key] = ""
    with pytest.raises(ValidationError):
        load_cdse_settings(_write(tmp_path, raw))


@pytest.mark.parametrize("key", BAND_KEYS)
def test_empty_band_asset_fails(tmp_path: Path, key: str) -> None:
    raw = _raw()
    raw["band_assets"][key] = ""
    with pytest.raises(ValidationError):
        load_cdse_settings(_write(tmp_path, raw))


def test_settings_type() -> None:
    assert isinstance(load_cdse_settings(BACKFILL), CdseSettings)
