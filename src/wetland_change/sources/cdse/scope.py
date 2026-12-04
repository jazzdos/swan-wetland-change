"""Which CDSE products the backfill may take, decided from STAC metadata only.

`evaluate_scope` applies the refusals below to each CDSE item in input order
and the first match wins. Every refusal is logged at INFO with the item id.

1. malformed item: the acquisition key, processing time, cloud cover or
   footprint cannot be read.
2. out of window: sensed outside the closed window clipped to the settings.
3. cloud: `eo:cloud_cover` missing, not finite, or at or above the limit, so
   a value exactly at the limit is refused.
4. outside AOI: the footprint intersects none of the AOI polygons.
5. baseline: `processing:version` is not a string starting with the
   configured baseline prefix.
6. held by c1: `exclude_c1_held` is set and Earth Search Collection 1 holds
   the same acquisition. A c1 item whose acquisition key cannot be read
   raises `ValueError` naming it, because it could hold an acquisition the
   CDSE twin would then take a second time.

Items that survive are grouped by acquisition key (sensing second, relative
orbit, tile). Each group keeps the item with the greatest processing time,
the last `_YYYYMMDDTHHMMSS` of the id, with ties broken by the greater id.
The others are refused as superseded duplicates. Deduplication runs last on
purpose: the rule is one item per acquisition after the cloud filter, so every
other refusal settles first which items compete for an acquisition. The ADR
0018 Context section holds the measured counts
(docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md).

The key differs by source because the two catalogues describe the product
differently. CDSE gives the product sensing start in `properties.datetime`,
`sat:relative_orbit` and `grid:code`. Earth Search Collection 1 has no orbit
and a per-tile granule time in `properties.datetime`, so its key is parsed
from `s2:product_uri`. Collection 1 holds items at any cloud cover, so the
Collection 1 search sends no cloud filter.

Callers open the STAC clients with `catalogue.search.open_client`.
"""

from __future__ import annotations

import logging
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any, NamedTuple

from shapely.errors import ShapelyError
from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from wetland_change.catalogue.item import parse_timestamp
from wetland_change.catalogue.search import StacClient
from wetland_change.config import StacConfig
from wetland_change.sources.cdse.settings import CdseSettings

logger = logging.getLogger(__name__)

SEARCH_LIMIT = 100
C1_PAD = timedelta(days=1)

_PRODUCT_URI = re.compile(
    r"^S2[ABC]_MSIL2A_(\d{8}T\d{6})_N\d{4}_R(\d{3})_T(\d{2}[A-Z]{3})"
    r"_\d{8}T\d{6}(\.SAFE)?$"
)
_GRID_CODE = re.compile(r"^MGRS-(\d{2}[A-Z]{3})$")
_PROCESSING_TIME = re.compile(r"_(\d{8}T\d{6})(?!.*_\d{8}T\d{6})")
_TIME_FORMAT = "%Y%m%dT%H%M%S"


class RefusalReason(StrEnum):
    OUT_OF_WINDOW = "out of window"
    CLOUD = "cloud"
    OUTSIDE_AOI = "outside AOI"
    BASELINE = "baseline"
    HELD_BY_C1 = "held by c1"
    SUPERSEDED = "superseded duplicate"
    MALFORMED = "malformed item"


@dataclass(frozen=True)
class Refusal:
    item_id: str
    reason: RefusalReason
    detail: str


@dataclass
class ScopeResult:
    admitted: list[dict[str, Any]]
    refused: list[Refusal]


class AcquisitionKey(NamedTuple):
    sensed: datetime
    orbit: int
    tile: str


def _properties(item: dict[str, Any]) -> dict[str, Any]:
    props = item.get("properties")
    if not isinstance(props, dict):
        raise ValueError("item has no properties")
    return props


def _utc_second(value: datetime) -> datetime:
    if value.tzinfo is None:
        raise ValueError(f"naive datetime {value.isoformat()}")
    return value.astimezone(UTC).replace(microsecond=0)


def cdse_key(item: dict[str, Any]) -> AcquisitionKey:
    """Key of a CDSE item from datetime, sat:relative_orbit and grid:code."""
    props = _properties(item)
    raw_time = props.get("datetime")
    orbit = props.get("sat:relative_orbit")
    grid = props.get("grid:code")
    if not isinstance(raw_time, str):
        raise ValueError(f"datetime is {raw_time!r}")
    if not isinstance(orbit, int) or isinstance(orbit, bool):
        raise ValueError(f"sat:relative_orbit is {orbit!r}")
    match = _GRID_CODE.match(grid) if isinstance(grid, str) else None
    if match is None:
        raise ValueError(f"grid:code is {grid!r}")
    return AcquisitionKey(_utc_second(parse_timestamp(raw_time)), orbit, match[1])


def c1_key(item: dict[str, Any]) -> AcquisitionKey:
    """Key of an Earth Search c1 item, parsed from s2:product_uri."""
    uri = _properties(item).get("s2:product_uri")
    match = _PRODUCT_URI.match(uri) if isinstance(uri, str) else None
    if match is None:
        raise ValueError(f"s2:product_uri is {uri!r}")
    sensed = datetime.strptime(match[1], _TIME_FORMAT).replace(tzinfo=UTC)
    return AcquisitionKey(sensed, int(match[2]), match[3])


def _processing_time(item_id: str) -> datetime:
    match = _PROCESSING_TIME.search(item_id)
    if match is None:
        raise ValueError(f"no processing time in id {item_id!r}")
    return datetime.strptime(match[1], _TIME_FORMAT).replace(tzinfo=UTC)


def clip_window(
    settings: CdseSettings, window: tuple[datetime, datetime]
) -> tuple[datetime, datetime]:
    """Intersect a caller window with the settings window, both closed."""
    start, end = window
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("window bounds must be timezone-aware")
    clipped = (max(start, settings.start), min(end, settings.end))
    if clipped[0] > clipped[1]:
        raise ValueError(
            f"window {start.isoformat()}/{end.isoformat()} does not overlap "
            f"{settings.start.isoformat()}/{settings.end.isoformat()}"
        )
    return clipped


@dataclass(frozen=True)
class _Parsed:
    item: dict[str, Any]
    item_id: str
    key: AcquisitionKey
    processed: datetime


def _refuse(
    refused: list[Refusal], item_id: str, reason: RefusalReason, detail: str
) -> None:
    logger.info("refused %s: %s (%s)", item_id, reason.value, detail)
    refused.append(Refusal(item_id, reason, detail))


def _c1_keys(c1_items: list[dict[str, Any]]) -> set[AcquisitionKey]:
    keys: set[AcquisitionKey] = set()
    for item in c1_items:
        try:
            keys.add(c1_key(item))
        except ValueError as exc:
            raise ValueError(
                f"cannot read the acquisition key of c1 item {item.get('id')!r}: {exc}"
            ) from exc
    return keys


def _check(
    item: dict[str, Any],
    *,
    settings: CdseSettings,
    cloud_cover_max: float,
    polygons_4326: list[BaseGeometry],
    window: tuple[datetime, datetime],
    c1_held: set[AcquisitionKey],
) -> tuple[_Parsed | None, RefusalReason | None, str]:
    """The parsed item if it passes every per-item rule, else a refusal."""
    item_id = str(item.get("id"))
    try:
        key = cdse_key(item)
        processed = _processing_time(item_id)
        props = _properties(item)
        cloud_raw = props.get("eo:cloud_cover")
        cloud = None if cloud_raw is None else float(cloud_raw)
        footprint = shape(item["geometry"])
    except (KeyError, TypeError, ValueError, AttributeError, ShapelyError) as exc:
        return None, RefusalReason.MALFORMED, f"{type(exc).__name__}: {exc}"
    if not window[0] <= key.sensed <= window[1]:
        return None, RefusalReason.OUT_OF_WINDOW, f"sensed {key.sensed.isoformat()}"
    if cloud is None or not math.isfinite(cloud) or not cloud < cloud_cover_max:
        return (
            None,
            RefusalReason.CLOUD,
            f"cloud cover {cloud} against {cloud_cover_max}",
        )
    if not any(footprint.intersects(poly) for poly in polygons_4326):
        return None, RefusalReason.OUTSIDE_AOI, "footprint misses every polygon"
    version = props.get("processing:version")
    if not (isinstance(version, str) and version.startswith(settings.baseline_prefix)):
        return None, RefusalReason.BASELINE, f"processing:version {version!r}"
    if settings.exclude_c1_held and key in c1_held:
        return (
            None,
            RefusalReason.HELD_BY_C1,
            f"c1 holds {key.tile} {key.sensed:%Y-%m-%dT%H:%M:%S}",
        )
    return _Parsed(item, item_id, key, processed), None, ""


def evaluate_scope(
    cdse_items: list[dict[str, Any]],
    c1_items: list[dict[str, Any]],
    *,
    settings: CdseSettings,
    cloud_cover_max: float,
    polygons_4326: list[BaseGeometry],
    window: tuple[datetime, datetime],
) -> ScopeResult:
    """Admit or refuse each CDSE item; see the module docstring for the order."""
    clipped = clip_window(settings, window)
    c1_held = _c1_keys(c1_items) if settings.exclude_c1_held else set()
    refused: list[Refusal] = []
    survivors: list[_Parsed] = []
    for item in cdse_items:
        parsed, reason, detail = _check(
            item,
            settings=settings,
            cloud_cover_max=cloud_cover_max,
            polygons_4326=polygons_4326,
            window=clipped,
            c1_held=c1_held,
        )
        if parsed is not None:
            survivors.append(parsed)
        elif reason is not None:
            _refuse(refused, str(item.get("id")), reason, detail)

    groups: dict[AcquisitionKey, list[_Parsed]] = {}
    for parsed in survivors:
        groups.setdefault(parsed.key, []).append(parsed)
    kept: list[_Parsed] = []
    for group in groups.values():
        winner = max(group, key=lambda p: (p.processed, p.item_id))
        kept.append(winner)
        for parsed in group:
            if parsed is not winner:
                _refuse(
                    refused,
                    parsed.item_id,
                    RefusalReason.SUPERSEDED,
                    f"kept {winner.item_id}",
                )
    kept.sort(key=lambda p: (p.key.sensed, p.key.tile, p.item_id))
    logger.info("CDSE scope: %d admitted, %d refused", len(kept), len(refused))
    return ScopeResult(admitted=[p.item for p in kept], refused=refused)


def _rfc3339(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


def search_cdse(
    client: StacClient,
    settings: CdseSettings,
    *,
    bbox: tuple[float, float, float, float],
    window: tuple[datetime, datetime],
) -> list[dict[str, Any]]:
    """CDSE items over the clipped window; no cloud query, so cloudy items return."""
    start, end = clip_window(settings, window)
    search = client.search(
        collections=[settings.collection],
        bbox=list(bbox),
        datetime=f"{_rfc3339(start)}/{_rfc3339(end)}",
        limit=SEARCH_LIMIT,
    )
    return list(search.items_as_dicts())


def search_c1(
    client: StacClient,
    stac_cfg: StacConfig,
    *,
    bbox: tuple[float, float, float, float],
    window: tuple[datetime, datetime],
) -> list[dict[str, Any]]:
    """Collection 1 items over the window padded one day each side, any cloud."""
    start, end = window
    search = client.search(
        collections=[stac_cfg.collection],
        bbox=list(bbox),
        datetime=f"{_rfc3339(start - C1_PAD)}/{_rfc3339(end + C1_PAD)}",
        limit=SEARCH_LIMIT,
    )
    return list(search.items_as_dicts())


def discover_cdse(
    cdse_client: StacClient,
    c1_client: StacClient,
    settings: CdseSettings,
    stac_cfg: StacConfig,
    *,
    bbox: tuple[float, float, float, float],
    polygons_4326: list[BaseGeometry],
    window: tuple[datetime, datetime],
) -> ScopeResult:
    """Search CDSE, search c1 only when it can hold items back, then scope."""
    clipped = clip_window(settings, window)
    cdse_items = search_cdse(cdse_client, settings, bbox=bbox, window=clipped)
    c1_items: list[dict[str, Any]] = []
    if settings.exclude_c1_held:
        c1_items = search_c1(c1_client, stac_cfg, bbox=bbox, window=clipped)
    return evaluate_scope(
        cdse_items,
        c1_items,
        settings=settings,
        cloud_cover_max=stac_cfg.cloud_cover_max,
        polygons_4326=polygons_4326,
        window=clipped,
    )
