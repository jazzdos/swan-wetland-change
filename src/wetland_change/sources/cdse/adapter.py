"""Turn one CDSE STAC item into a `SceneItem`, from metadata alone.

Nothing here reads S3, pixels or the file system. The caller supplies the
local path of each asset it has already fetched, keyed by CDSE asset key.
Reflectance scale and offset come from the item's own asset fields and are
checked against the settings, so a processing change fails loudly. No missing
value is defaulted.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from shapely.errors import ShapelyError
from shapely.geometry import shape

from wetland_change.catalogue.item import (
    REFLECTANCE_BANDS,
    BandSpec,
    SceneItem,
    parse_timestamp,
)
from wetland_change.sources.cdse.settings import CdseSettings

_REQUIRED_BAND_FIELDS = ("nodata", "raster:scale", "raster:offset", "gsd")
_GRID_CODE = re.compile(r"^MGRS-(\d{2}[A-Z]{3})$")


class CdseItemError(ValueError):
    """The CDSE item must not be processed; the message says why."""


class CdseScalingError(CdseItemError):
    """An asset's reflectance scale or offset differs from the settings."""


class CdseMissingAssetError(CdseItemError):
    """A required asset, local path or asset field is absent."""


class CdseEpsgError(CdseItemError):
    """The band assets do not carry one consistent EPSG code."""


def _timestamp(props: Mapping[str, Any], key: str, item_id: str) -> dt.datetime:
    value = props.get(key)
    if not isinstance(value, str):
        raise CdseItemError(
            f"{item_id}: properties.{key} is {value!r}, expected an RFC 3339 string"
        )
    try:
        return parse_timestamp(value)
    except ValueError as exc:
        raise CdseItemError(
            f"{item_id}: properties.{key} is {value!r}, not a valid timestamp"
        ) from exc


def _require_prop(props: Mapping[str, Any], key: str, item_id: str) -> Any:
    value = props.get(key)
    if value is None:
        raise CdseMissingAssetError(f"{item_id}: properties.{key} is missing")
    return value


def _number(item_id: str, label: str, value: Any, *, integral: bool) -> float:
    """A finite number from a JSON value, or a `CdseItemError` naming it."""
    if isinstance(value, bool):
        raise CdseItemError(f"{item_id}: {label} is {value!r}, expected a number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise CdseItemError(
            f"{item_id}: {label} is {value!r}, expected a number"
        ) from exc
    if not math.isfinite(number):
        raise CdseItemError(
            f"{item_id}: {label} is {value!r}, expected a finite number"
        )
    if integral and not number.is_integer():
        raise CdseItemError(f"{item_id}: {label} is {value!r}, expected an integer")
    return number


def _require_asset(
    item_id: str,
    assets: Mapping[str, Any],
    local_paths: Mapping[str, str | Path],
    key: str,
) -> tuple[Mapping[str, Any], str]:
    if key not in assets:
        raise CdseMissingAssetError(f"{item_id}: asset {key!r} is not in the item")
    if key not in local_paths:
        raise CdseMissingAssetError(f"{item_id}: asset {key!r} has no local path")
    return assets[key], str(local_paths[key])


def _band(
    item_id: str,
    key: str,
    asset_key: str,
    asset: Mapping[str, Any],
    href: str,
    settings: CdseSettings,
) -> BandSpec:
    missing = [field for field in _REQUIRED_BAND_FIELDS if asset.get(field) is None]
    if missing:
        raise CdseMissingAssetError(f"{item_id}: asset {asset_key!r} lacks {missing}")
    where = f"asset {asset_key!r}"
    scale = _number(
        item_id, f"{where} raster:scale", asset["raster:scale"], integral=False
    )
    offset = _number(
        item_id, f"{where} raster:offset", asset["raster:offset"], integral=False
    )
    nodata = _number(item_id, f"{where} nodata", asset["nodata"], integral=True)
    gsd = _number(item_id, f"{where} gsd", asset["gsd"], integral=True)
    for name, found, expected in (
        ("raster:scale", scale, settings.expected_scale),
        ("raster:offset", offset, settings.expected_offset),
    ):
        if not math.isclose(found, expected, rel_tol=1e-9, abs_tol=0):
            raise CdseScalingError(
                f"{item_id}: asset {asset_key!r} {name} is {found!r}, "
                f"expected {expected!r}"
            )
    return BandSpec(
        key=key,
        href=href,
        nodata=int(nodata),
        scale=scale,
        offset=offset,
        resolution=int(gsd),
    )


def _epsg(item_id: str, codes: Mapping[str, Any]) -> int:
    values: dict[str, int] = {}
    for asset_key, code in codes.items():
        digits = code.removeprefix("EPSG:") if isinstance(code, str) else ""
        if not (
            isinstance(code, str) and code.startswith("EPSG:") and digits.isdigit()
        ):
            raise CdseEpsgError(
                f"{item_id}: asset {asset_key!r} proj:code is {code!r}, "
                "expected 'EPSG:<int>'"
            )
        values[asset_key] = int(digits)
    if len(set(values.values())) != 1:
        raise CdseEpsgError(f"{item_id}: band assets disagree on EPSG: {values}")
    return next(iter(values.values()))


def scene_from_cdse_item(
    item: dict[str, Any],
    local_paths: Mapping[str, str | Path],
    settings: CdseSettings,
) -> SceneItem:
    """Validate a CDSE item dict and build a `SceneItem` over local files.

    Args:
        item: The CDSE STAC item.
        local_paths: Local file path of each fetched asset, keyed by CDSE
            asset key.
        settings: The CDSE backfill settings.

    Raises:
        CdseItemError: The item is not an in-scope CDSE item, or a subclass
            for a scaling, missing-asset or EPSG fault.
    """
    raw_id = item.get("id")
    if not isinstance(raw_id, str) or not raw_id:
        raise CdseMissingAssetError(f"item has no usable id: {raw_id!r}")
    item_id = raw_id
    if item.get("collection") != settings.collection:
        raise CdseItemError(
            f"{item_id}: collection {item.get('collection')!r} is not "
            f"{settings.collection!r}"
        )
    props = item.get("properties")
    if not isinstance(props, dict):
        raise CdseMissingAssetError(f"{item_id}: item has no properties")
    assets = item.get("assets")
    if not isinstance(assets, dict):
        raise CdseMissingAssetError(f"{item_id}: item has no assets")
    raw_geometry = item.get("geometry")
    if raw_geometry is None:
        raise CdseMissingAssetError(f"{item_id}: item has no geometry")
    try:
        footprint = shape(raw_geometry)
    except (TypeError, ValueError, AttributeError, KeyError, ShapelyError) as exc:
        raise CdseItemError(f"{item_id}: geometry is not a valid shape: {exc}") from exc
    grid = _require_prop(props, "grid:code", item_id)
    grid_match = _GRID_CODE.match(grid) if isinstance(grid, str) else None
    if grid_match is None:
        raise CdseItemError(
            f"{item_id}: properties.grid:code is {grid!r}, expected 'MGRS-<tile>'"
        )
    baseline = _require_prop(props, "processing:version", item_id)
    if not isinstance(baseline, str):
        raise CdseItemError(
            f"{item_id}: properties.processing:version is {baseline!r}, "
            "expected a string"
        )
    cloud_cover = _number(
        item_id,
        "properties.eo:cloud_cover",
        _require_prop(props, "eo:cloud_cover", item_id),
        integral=False,
    )

    bands: dict[str, BandSpec] = {}
    codes: dict[str, Any] = {}
    for key in REFLECTANCE_BANDS:
        asset_key: str = getattr(settings.band_assets, key)
        asset, href = _require_asset(item_id, assets, local_paths, asset_key)
        bands[key] = _band(item_id, key, asset_key, asset, href, settings)
        codes[asset_key] = asset.get("proj:code")
    epsg = _epsg(item_id, codes)

    _, scl_href = _require_asset(item_id, assets, local_paths, settings.scl_asset)
    _, metadata_href = _require_asset(
        item_id, assets, local_paths, settings.metadata_asset
    )

    return SceneItem(
        item_id=item_id,
        collection=settings.collection,
        product_uri=f"{item_id}.SAFE",
        datetime=_timestamp(props, "datetime", item_id),
        created=_timestamp(props, "created", item_id),
        updated=_timestamp(props, "updated", item_id),
        tile=grid_match[1],
        processing_baseline=baseline,
        epsg=epsg,
        cloud_cover=cloud_cover,
        geometry_4326=footprint,
        bands=bands,
        scl_href=scl_href,
        product_metadata_href=metadata_href,
        raw=item,
    )
