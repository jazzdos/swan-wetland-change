import copy
from pathlib import Path
from typing import Any

import pytest

from tests.cdse_support import REPO_ROOT, load_cdse_fixture, local_paths
from wetland_change.catalogue.item import parse_timestamp
from wetland_change.sources.cdse.adapter import (
    CdseEpsgError,
    CdseItemError,
    CdseMissingAssetError,
    CdseScalingError,
    scene_from_cdse_item,
)
from wetland_change.sources.cdse.settings import CdseSettings, load_cdse_settings

FIXTURE = "cdse_50hmk_20220225_new"


@pytest.fixture
def settings() -> CdseSettings:
    return load_cdse_settings(REPO_ROOT / "config" / "cdse-backfill.toml")


@pytest.fixture
def item() -> dict[str, Any]:
    return load_cdse_fixture(FIXTURE)


def test_in_scope_item_becomes_scene(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path
) -> None:
    paths = local_paths(item, tmp_path)
    scene = scene_from_cdse_item(item, paths, settings)
    props = item["properties"]

    assert scene.item_id == item["id"]
    assert scene.collection == "sentinel-2-l2a"
    assert scene.product_uri == item["id"] + ".SAFE"
    assert scene.datetime == parse_timestamp(props["datetime"])
    assert scene.created == parse_timestamp(props["created"])
    assert scene.updated == parse_timestamp(props["updated"])
    assert scene.tile == "50HMK"
    assert scene.processing_baseline == "05.10"
    assert scene.cloud_cover == 3.37
    assert scene.epsg == 32750
    assert scene.geometry_4326.geom_type == item["geometry"]["type"]
    assert not scene.geometry_4326.is_empty
    assert scene.raw is item

    assert tuple(scene.bands) == ("green", "red", "nir", "swir16")
    expected_assets = {
        "green": "B03_10m",
        "red": "B04_10m",
        "nir": "B08_10m",
        "swir16": "B11_20m",
    }
    for key, asset in expected_assets.items():
        band = scene.bands[key]
        assert band.key == key
        assert band.scale == 0.0001
        assert band.offset == -0.1
        assert band.nodata == 0
        assert band.href == str(paths[asset])
    assert [b.resolution for b in scene.bands.values()] == [10, 10, 10, 20]
    assert scene.scl_href == str(paths["SCL_20m"])
    assert scene.product_metadata_href == str(paths["product_metadata"])


@pytest.mark.parametrize(
    ("field", "value"), [("raster:scale", 0.0002), ("raster:offset", 0.0)]
)
def test_scaling_mismatch_is_refused(
    item: dict[str, Any],
    settings: CdseSettings,
    tmp_path: Path,
    field: str,
    value: float,
) -> None:
    bad = copy.deepcopy(item)
    bad["assets"]["B03_10m"][field] = value
    with pytest.raises(CdseScalingError, match="B03_10m"):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


def test_missing_band_asset_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path
) -> None:
    paths = local_paths(item, tmp_path)
    bad = copy.deepcopy(item)
    del bad["assets"]["B11_20m"]
    with pytest.raises(CdseMissingAssetError, match="B11_20m"):
        scene_from_cdse_item(bad, paths, settings)


def test_missing_local_path_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path
) -> None:
    paths = local_paths(item, tmp_path)
    del paths["B04_10m"]
    with pytest.raises(CdseMissingAssetError, match="B04_10m"):
        scene_from_cdse_item(item, paths, settings)


@pytest.mark.parametrize("asset", ["product_metadata", "SCL_20m"])
def test_missing_metadata_or_scl_asset_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path, asset: str
) -> None:
    paths = local_paths(item, tmp_path)
    bad = copy.deepcopy(item)
    del bad["assets"][asset]
    with pytest.raises(CdseMissingAssetError, match=asset):
        scene_from_cdse_item(bad, paths, settings)


@pytest.mark.parametrize("asset", ["product_metadata", "SCL_20m"])
def test_missing_metadata_or_scl_local_path_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path, asset: str
) -> None:
    paths = local_paths(item, tmp_path)
    del paths[asset]
    with pytest.raises(CdseMissingAssetError, match=asset):
        scene_from_cdse_item(item, paths, settings)


@pytest.mark.parametrize("field", ["nodata", "raster:scale", "raster:offset", "gsd"])
def test_band_missing_a_field_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path, field: str
) -> None:
    bad = copy.deepcopy(item)
    del bad["assets"]["B08_10m"][field]
    with pytest.raises(CdseMissingAssetError, match="B08_10m"):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


def test_disagreeing_epsg_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path
) -> None:
    bad = copy.deepcopy(item)
    bad["assets"]["B08_10m"]["proj:code"] = "EPSG:32649"
    with pytest.raises(CdseEpsgError, match="32649"):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


@pytest.mark.parametrize("code", [None, "32750", 32750])
def test_missing_or_malformed_epsg_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path, code: Any
) -> None:
    bad = copy.deepcopy(item)
    if code is None:
        del bad["assets"]["B04_10m"]["proj:code"]
    else:
        bad["assets"]["B04_10m"]["proj:code"] = code
    with pytest.raises(CdseEpsgError):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


def test_wrong_collection_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path
) -> None:
    bad = copy.deepcopy(item)
    bad["collection"] = "sentinel-2-c1-l2a"
    with pytest.raises(CdseItemError, match="collection"):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


@pytest.mark.parametrize("key", ["datetime", "created", "updated"])
def test_missing_timestamp_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path, key: str
) -> None:
    bad = copy.deepcopy(item)
    bad["properties"][key] = None
    with pytest.raises(CdseItemError, match=key):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


@pytest.mark.parametrize("key", ["grid:code", "processing:version", "eo:cloud_cover"])
def test_missing_required_property_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path, key: str
) -> None:
    for missing in ("absent", "none"):
        bad = copy.deepcopy(item)
        if missing == "absent":
            del bad["properties"][key]
        else:
            bad["properties"][key] = None
        with pytest.raises(CdseMissingAssetError, match=key):
            scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


@pytest.mark.parametrize(
    "grid", ["50HMK", "MGRS-5HMK", "MGRS-50hmk", 5, ["MGRS-50HMK"]]
)
def test_malformed_grid_code_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path, grid: Any
) -> None:
    bad = copy.deepcopy(item)
    bad["properties"]["grid:code"] = grid
    with pytest.raises(CdseItemError, match="grid:code"):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


@pytest.mark.parametrize("value", ["lots", True, float("nan"), float("inf"), [1]])
def test_non_numeric_cloud_cover_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path, value: Any
) -> None:
    bad = copy.deepcopy(item)
    bad["properties"]["eo:cloud_cover"] = value
    with pytest.raises(CdseItemError, match="eo:cloud_cover"):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


def test_non_string_processing_version_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path
) -> None:
    bad = copy.deepcopy(item)
    bad["properties"]["processing:version"] = 5.1
    with pytest.raises(CdseItemError, match="processing:version"):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


@pytest.mark.parametrize("field", ["nodata", "gsd", "raster:scale", "raster:offset"])
@pytest.mark.parametrize("value", ["abc", True, float("nan")])
def test_non_numeric_band_field_is_refused(
    item: dict[str, Any],
    settings: CdseSettings,
    tmp_path: Path,
    field: str,
    value: Any,
) -> None:
    bad = copy.deepcopy(item)
    bad["assets"]["B03_10m"][field] = value
    with pytest.raises(CdseItemError, match=field):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


@pytest.mark.parametrize("field", ["nodata", "gsd"])
def test_non_integral_nodata_or_gsd_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path, field: str
) -> None:
    bad = copy.deepcopy(item)
    bad["assets"]["B03_10m"][field] = 10.5
    with pytest.raises(CdseItemError, match=field):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


@pytest.mark.parametrize("field", ["id", "properties", "assets", "geometry"])
def test_missing_top_level_field_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path, field: str
) -> None:
    paths = local_paths(item, tmp_path)
    bad = copy.deepcopy(item)
    del bad[field]
    with pytest.raises(CdseMissingAssetError, match=field if field != "id" else "id"):
        scene_from_cdse_item(bad, paths, settings)


@pytest.mark.parametrize("geometry", [{"type": "Nope"}, {"type": "Polygon"}, "x"])
def test_invalid_geometry_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path, geometry: Any
) -> None:
    bad = copy.deepcopy(item)
    bad["geometry"] = geometry
    with pytest.raises(CdseItemError, match="geometry"):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


def test_unparseable_timestamp_is_refused(
    item: dict[str, Any], settings: CdseSettings, tmp_path: Path
) -> None:
    bad = copy.deepcopy(item)
    bad["properties"]["created"] = "yesterday"
    with pytest.raises(CdseItemError, match="created"):
        scene_from_cdse_item(bad, local_paths(bad, tmp_path), settings)


def test_error_classes_are_value_errors() -> None:
    for cls in (CdseScalingError, CdseMissingAssetError, CdseEpsgError):
        assert issubclass(cls, CdseItemError)
    assert issubclass(CdseItemError, ValueError)
