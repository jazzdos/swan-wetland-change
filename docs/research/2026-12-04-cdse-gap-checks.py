r"""Report two independent checks of staged CDSE observation rows for 2022-01 to 2022-11.

The checks compare the observation rows of the CDSE backfill staging root with
references the pipeline did not produce. They report values and whether each row
is within tolerance. They make no decision: acceptance of the backfill is a
separate step under ADR 0018 (docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md).

The two comparisons:

- DEA Waterbodies: for each stored row on a DEA Waterbodies lake polygon, the
  pipeline wet share (water_ha_index divided by the polygon area) is compared with
  the wet share of the nearest DEA Waterbodies v3 time series observation within
  MAX_DAY_GAP days. The pairing, the skip rules and the arithmetic are those of
  wetland_change.verify.waterbodies, called as they are. The tolerance is
  TOLERANCE_PP.
- NDVI: stored ndvi_median is compared with the NDVI median of DEA Surface
  Reflectance NBART for the same acquisition, on the same SCL-clear pixels. The
  DEA lookup, the pixel mask and the arithmetic are those of
  wetland_change.verify.ndvi (find_nbart_item and ndvi_scene_check), called as
  they are. The tolerance is verify's MEDIAN_TOLERANCE (0.05, unitless). A scene
  or DEA grid outside EPSG:32750, or on a different grid, is a skip with the
  reason verify gives.

Every stored row is reported once per comparison as scored (within or outside
tolerance) or skipped with a reason. A skip is never a pass or a fail.

TOLERANCE_PP and MAX_DAY_GAP are local constants named after the fields
tolerance_pp and max_day_gap of wetland_change.config.WaterbodiesVerifyConfig
(10.0 percentage points and 3 days). The run stops if the loaded
verify.waterbodies config differs from them, so a changed tolerance is never
reported under the old value.

Units: the wet share is in percent of the polygon area and the difference is in
percentage points. NDVI is unitless and n_compared counts 10 m pixels. The JSON
records these in a units block, the operation CRS (EPSG:32750), and the source CRS
read from the proj:code of the staged items' assets.

Run from the repository root with data/external present:

  uv run python -I docs/research/2026-12-04-cdse-gap-checks.py \
      --staging-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/cdse-2022 \
      --out-csv docs/research/<run date>-cdse-gap-checks.csv \
      --out-json docs/research/<run date>-cdse-gap-checks.json \
      --download

Options: --staging-root, --out-csv and --out-json are required. --out-csv X.csv
writes X-waterbodies.csv and X-ndvi.csv in the same directory. --cdse-cache is
optional and defaults to the cache_dir of the CDSE config. --config (default
config/pipeline.toml) and --cdse-config (default config/cdse-backfill.toml) are
optional.

The NDVI comparison reads the band, SCL and product XML files of each scene from
the CDSE download cache (<cache>/<item id>/<file name>). Before any pixel is used,
each band's scale and offset are checked against the product XML with
wetland_change.verify.scaling.scaling_check; a mismatch, or an XML that cannot be
read, skips every row of the scene with the reason. The backfill normally
deletes them, so without --download an uncached scene is skipped with the reason
"CDSE files not in the download cache".

--download fetches a scene's files into the cache when they are not there, with
the downloader of the CDSE backfill (wetland_change.sources.cdse.download), using
the endpoint, region and asset keys of --cdse-config. It needs CDSE_S3_ACCESS_KEY
and CDSE_S3_SECRET_KEY in the environment; no key is printed, logged or stored.
By default the product folder this run downloaded is deleted right after that
scene's NDVI check. --keep-downloads keeps it. A product folder that existed in
the cache before the run is never deleted. The JSON records how many products
were downloaded and how many deleted.

Exit codes: 0 when the outputs are written, whatever the counts; 1 when --download
is given and a key variable is missing, before any network call; 3 when eodata
refused access (HTTP 401 or 403). After a refusal that scene and every later
uncached scene are skipped with the reason "eodata refused access", and both
CSVs and the JSON are still written.

The script reads only a local staging root and refuses a URL. It is not run
against real data in the story that adds it.
"""  # noqa: E501

from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import math
import re
import shutil
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Final, Protocol
from urllib.parse import urlsplit

import pandas as pd

from wetland_change.aoi import AoiPolygon, union_bbox_4326
from wetland_change.catalogue.item import SceneItem
from wetland_change.config import PipelineConfig, WaterbodiesVerifyConfig
from wetland_change.ledger import latest_entries, read_ledger
from wetland_change.outputs.geoparquet import read_observations
from wetland_change.raster.read import RasterioReader, RasterReader, read_stack
from wetland_change.sources.cdse.adapter import scene_from_cdse_item
from wetland_change.sources.cdse.download import (
    CdseAuthError,
    CdseCredentialsError,
    S3Credentials,
    credentials_from_env,
    download_item,
    make_client,
)
from wetland_change.sources.cdse.settings import CdseSettings, load_cdse_settings
from wetland_change.stats import rasterise
from wetland_change.store import OutputStore
from wetland_change.verify import ndvi as ndvi_verify
from wetland_change.verify.ndvi import MEDIAN_TOLERANCE
from wetland_change.verify.scaling import scaling_check
from wetland_change.verify.waterbodies import (
    LAKES,
    OBSERVATION_COLUMNS,
    _paired_passes,
    _uid,
    fetch_series,
)
from wetland_change.verify.wo import dea_reader
from wetland_change.windows import plan_window

logger = logging.getLogger(__name__)

CDSE_COLLECTION: Final = "sentinel-2-l2a"
WATERBODY_LAYER: Final = "dea_waterbody"
# Named after WaterbodiesVerifyConfig.tolerance_pp and .max_day_gap.
TOLERANCE_PP: Final = 10.0
MAX_DAY_GAP: Final = 3
NOT_A_LAKE: Final = "polygon is not a DEA Waterbodies lake in LAKES"
NO_DEA_PASS: Final = f"no DEA Waterbodies observation within {MAX_DAY_GAP} days"

NOT_CACHED: Final = "CDSE files not in the download cache"
NO_DEA_ITEM: Final = "no DEA ARD item for this acquisition"
EODATA_REFUSED: Final = "eodata refused access"
SCRIPT_RELPATH: Final = "docs/research/2026-12-04-cdse-gap-checks.py"
PRE_REGISTRATION: Final = "none: reported checks only (ADR 0018)"
_NUMBER: Final = re.compile(r"\d+(?:\.\d+)?")

SeriesLoader = Callable[[str], pd.DataFrame]
# Fetches one STAC item's files into the cache directory it is given.
FetchProduct = Callable[[dict[str, Any], Path], object]


def local_root(value: str, *, option: str) -> Path:
    """Return the resolved local directory, or raise ValueError naming the option."""
    if "://" in value:
        raise ValueError(f"{option}: a URL root is refused, give a local path: {value}")
    path = Path(value).expanduser()
    if not path.is_dir():
        raise ValueError(f"{option}: not an existing directory: {value}")
    return path.resolve()


@dataclass(frozen=True)
class StoredRow:
    """The stored observation values the checks use, for one polygon on one item."""

    layer: str
    polygon_id: str
    item_id: str
    tile: str
    datetime: pd.Timestamp
    scene_coverage: float
    valid_fraction: float
    water_ha_index: float
    ndvi_median: float | None


@dataclass(frozen=True)
class StagedScene:
    """One succeeded ledger item: its parsed source item and stored rows."""

    item_id: str
    datetime: pd.Timestamp
    item: dict[str, Any]
    tile: str
    rows: list[StoredRow]
    source_epsgs: tuple[int, ...] = ()


@dataclass(frozen=True)
class WaterbodyRow:
    """One stored lake row compared with DEA Waterbodies, or the reason it was not.

    value_pipeline and value_reference are wet shares in percent of the polygon
    area. difference is their absolute difference in percentage points.
    within_tolerance is None for a skipped row.
    """

    item_id: str
    tile: str
    layer: str
    polygon_id: str
    lake: str
    datetime: str
    value_pipeline: float | None
    value_reference: float | None
    difference: float | None
    within_tolerance: bool | None
    skip_reason: str
    dea_date: str | None
    day_gap: int | None


def _utc(value: Any) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        return stamp.tz_localize("UTC")
    return stamp.tz_convert("UTC")


def item_epsgs(item: dict[str, Any]) -> tuple[int, ...]:
    """The EPSG codes in the item's asset proj:code (or proj:epsg), sorted."""
    codes: set[int] = set()
    for asset in item.get("assets", {}).values():
        code = asset.get("proj:code")
        if isinstance(code, str) and code.upper().startswith("EPSG:"):
            suffix = code.split(":", 1)[1]
            if suffix.isdigit():
                codes.add(int(suffix))
        elif isinstance(asset.get("proj:epsg"), int):
            codes.add(asset["proj:epsg"])
    return tuple(sorted(codes))


def read_staging(root: Path, *, collection: str) -> list[StagedScene]:
    """Read the succeeded ledger items of a staging root with their stored rows.

    Scenes are sorted by datetime then item id, rows by layer then polygon id.
    """
    store = OutputStore(str(root))
    latest = latest_entries(read_ledger(store))
    if latest.empty:
        return []
    items: dict[str, tuple[pd.Timestamp, dict[str, Any]]] = {}
    for entry in latest[latest["status"] == "succeeded"].itertuples(index=False):
        item_id = str(entry.item_id)
        if entry.collection != collection:
            raise ValueError(
                f"root {root}: item {item_id} has collection {entry.collection!r}, "
                f"expected {collection!r}; the root may be wrong"
            )
        if pd.isna(entry.source_item):
            raise ValueError(f"root {root}: item {item_id} has no source_item")
        items[item_id] = (_utc(entry.datetime), json.loads(entry.source_item))
    observations = read_observations(store)
    selected = observations[observations["item_id"].isin(set(items))]
    rows: dict[str, list[StoredRow]] = {item_id: [] for item_id in items}
    for record in selected.itertuples(index=False):
        ndvi = None if pd.isna(record.ndvi_median) else float(record.ndvi_median)
        rows[str(record.item_id)].append(
            StoredRow(
                layer=str(record.aoi_layer),
                polygon_id=str(record.polygon_id),
                item_id=str(record.item_id),
                tile=str(record.tile),
                datetime=_utc(record.datetime),
                scene_coverage=float(record.scene_coverage),
                valid_fraction=float(record.valid_fraction),
                water_ha_index=float(record.water_ha_index),
                ndvi_median=ndvi,
            )
        )
    scenes = [
        StagedScene(
            item_id=item_id,
            datetime=stamp,
            item=item,
            tile=str(rows[item_id][0].tile) if rows[item_id] else "",
            rows=sorted(rows[item_id], key=lambda r: (r.layer, r.polygon_id)),
            source_epsgs=item_epsgs(item),
        )
        for item_id, (stamp, item) in items.items()
    ]
    return sorted(scenes, key=lambda s: (s.datetime, s.item_id))


def _skip(scene: StagedScene, row: StoredRow, lake: str, reason: str) -> WaterbodyRow:
    return WaterbodyRow(
        item_id=scene.item_id,
        tile=row.tile,
        layer=row.layer,
        polygon_id=row.polygon_id,
        lake=lake,
        datetime=row.datetime.isoformat(),
        value_pipeline=None,
        value_reference=None,
        difference=None,
        within_tolerance=None,
        skip_reason=reason,
        dea_date=None,
        day_gap=None,
    )


def waterbody_rows(
    scenes: Sequence[StagedScene],
    polygons: Sequence[AoiPolygon],
    *,
    cfg: PipelineConfig,
    series_loader: SeriesLoader = fetch_series,
) -> list[WaterbodyRow]:
    """Compare each stored DEA lake row with DEA Waterbodies.

    Raises:
        ValueError: The config's verify.waterbodies differs from the local
            constants, or a stored lake row has no polygon in `polygons`.
    """
    cfg_wb = WaterbodiesVerifyConfig(tolerance_pp=TOLERANCE_PP, max_day_gap=MAX_DAY_GAP)
    if cfg.verify.waterbodies != cfg_wb:
        raise ValueError(
            f"verify.waterbodies in the config is {cfg.verify.waterbodies}, "
            f"but this script reports {cfg_wb}"
        )
    by_id = {p.polygon_id: p for p in polygons}
    series: dict[str, pd.DataFrame | str] = {}
    out: list[WaterbodyRow] = []
    for scene in scenes:
        for row in scene.rows:
            if row.layer != WATERBODY_LAYER:
                continue
            polygon = by_id.get(row.polygon_id)
            if polygon is None:
                raise ValueError(
                    f"item {scene.item_id}: no polygon {row.polygon_id} in the AOI"
                )
            uid = _uid(polygon)
            if uid is None:
                out.append(_skip(scene, row, "", NOT_A_LAKE))
                continue
            lake = LAKES[uid]
            if uid not in series:
                try:
                    series[uid] = series_loader(uid)
                except Exception as exc:  # noqa: BLE001  # any fetch fault skips the lake
                    logger.warning("series for %s unavailable: %r", uid, exc)
                    series[uid] = type(exc).__name__
            loaded = series[uid]
            if isinstance(loaded, str):
                out.append(_skip(scene, row, lake, f"series unavailable: {loaded}"))
                continue
            out.append(
                _compare(
                    scene,
                    row,
                    uid,
                    polygon,
                    loaded,
                    cfg=cfg,
                    cfg_wb=cfg_wb,
                    lake=lake,
                )
            )
    return out


def _compare(
    scene: StagedScene,
    row: StoredRow,
    uid: str,
    polygon: AoiPolygon,
    dea: pd.DataFrame,
    *,
    cfg: PipelineConfig,
    cfg_wb: WaterbodiesVerifyConfig,
    lake: str,
) -> WaterbodyRow:
    one_row = pd.DataFrame(
        {
            "polygon_id": [row.polygon_id],
            "aoi_layer": [row.layer],
            "item_id": [row.item_id],
            "datetime": [row.datetime],
            "tile": [row.tile],
            "scene_coverage": [row.scene_coverage],
            "valid_fraction": [row.valid_fraction],
            "water_ha_index": [row.water_ha_index],
        },
        columns=OBSERVATION_COLUMNS,
    )
    checks, _, _, _ = _paired_passes(
        uid,
        polygon,
        one_row,
        dea,
        cfg=cfg_wb,
        min_valid_fraction=cfg.water.min_valid_fraction,
    )
    if not checks:
        return _skip(scene, row, lake, NO_DEA_PASS)
    (check,) = checks
    detail = check.detail
    reference = float(detail["dea_wet_fraction"]) * 100.0
    if check.passed is None:
        return WaterbodyRow(
            item_id=scene.item_id,
            tile=row.tile,
            layer=row.layer,
            polygon_id=row.polygon_id,
            lake=lake,
            datetime=row.datetime.isoformat(),
            value_pipeline=None,
            value_reference=reference,
            difference=None,
            within_tolerance=None,
            skip_reason=str(detail["reason"]),
            dea_date=str(detail["dea_date"]),
            day_gap=int(detail["day_gap"]),
        )
    return WaterbodyRow(
        item_id=scene.item_id,
        tile=row.tile,
        layer=row.layer,
        polygon_id=row.polygon_id,
        lake=lake,
        datetime=row.datetime.isoformat(),
        value_pipeline=float(detail["pipeline_wet_fraction"]) * 100.0,
        value_reference=reference,
        difference=check.measured,
        within_tolerance=check.passed,
        skip_reason="",
        dea_date=str(detail["dea_date"]),
        day_gap=int(detail["day_gap"]),
    )


@dataclass(frozen=True)
class NdviRow:
    """One stored row compared with the DEA NBART NDVI median, or the reason it was not.

    value_pipeline is the stored ndvi_median and value_reference the DEA NDVI
    median on the same pixels. difference is their absolute difference, unitless.
    within_tolerance is None for a skipped row.
    """

    item_id: str
    tile: str
    layer: str
    polygon_id: str
    datetime: str
    value_pipeline: float | None
    value_reference: float | None
    difference: float | None
    within_tolerance: bool | None
    skip_reason: str
    dea_item: str | None
    dea_maturity: str | None
    n_compared: int | None


@dataclass
class RunTally:
    """Counts the NDVI part collects while it runs, for the JSON and the exit code."""

    downloaded: int = 0
    deleted: int = 0
    refused: bool = False


def cdse_local_paths(
    item: dict[str, Any], settings: CdseSettings, cache: Path
) -> dict[str, Path]:
    """Map each asset key the adapter reads to its file in the download cache.

    The layout is <cache>/<item id>/<file name of the asset href>.

    Raises:
        FileNotFoundError: A file is not cached.
        ValueError: The item lacks an asset.
    """
    keys = (
        settings.band_assets.green,
        settings.band_assets.red,
        settings.band_assets.nir,
        settings.band_assets.swir16,
        settings.scl_asset,
        settings.metadata_asset,
    )
    paths: dict[str, Path] = {}
    for key in keys:
        asset = item.get("assets", {}).get(key)
        if asset is None or not asset.get("href"):
            raise ValueError(f"{item['id']}: asset {key!r} is missing")
        name = PurePosixPath(urlsplit(asset["href"]).path).name
        path = cache / item["id"] / name
        if not path.is_file():
            raise FileNotFoundError(f"{item['id']}: asset {key!r} not cached at {path}")
        paths[key] = path
    return paths


def cdse_scene(item: dict[str, Any], settings: CdseSettings, cache: Path) -> SceneItem:
    return scene_from_cdse_item(item, cdse_local_paths(item, settings, cache), settings)


def _ndvi_skip(scene: StagedScene, row: StoredRow, reason: str) -> NdviRow:
    return NdviRow(
        item_id=scene.item_id,
        tile=row.tile,
        layer=row.layer,
        polygon_id=row.polygon_id,
        datetime=row.datetime.isoformat(),
        value_pipeline=None,
        value_reference=None,
        difference=None,
        within_tolerance=None,
        skip_reason=reason,
        dea_item=None,
        dea_maturity=None,
        n_compared=None,
    )


def _build_scene(
    item: dict[str, Any], settings: CdseSettings, cache: Path
) -> tuple[SceneItem | None, str]:
    """The scene from the cached files, or None and why it could not be built."""
    try:
        return cdse_scene(item, settings, cache), ""
    except FileNotFoundError:
        return None, NOT_CACHED
    except Exception as err:  # noqa: BLE001  # any build fault skips the scene
        logger.warning("scene %s not built: %r", item.get("id"), err)
        return None, f"scene build error: {type(err).__name__}"


def _scaling_failure(scene: SceneItem, reader: RasterReader) -> str:
    """Why the scene's band scale and offset cannot be trusted, or "" when they can.

    Each band's scale and offset must match the ESA product XML, as in the
    pipeline and wetland_change.verify.run.
    """
    try:
        xml_text = reader.read_text(scene.product_metadata_href)
        check = scaling_check(scene, xml_text)
    except Exception as err:  # noqa: BLE001  # an unreadable or odd XML skips the scene
        logger.warning("scaling of %s not checked: %r", scene.item_id, err)
        return f"product XML not checked: {type(err).__name__}"
    if check.passed:
        return ""
    return f"reflectance scaling mismatch: {check.detail.get('error', '')}"


def _is_plain_name(name: str) -> bool:
    return name not in ("", ".", "..") and Path(name).name == name


@dataclass(frozen=True)
class _SceneContext:
    scene: SceneItem
    reader: RasterReader
    grid: Any
    nbart: ndvi_verify.NbartItem
    nbart_reader: RasterReader
    cfg: PipelineConfig


def _ndvi_from_check(
    staged: StagedScene, row: StoredRow, stored: float, check: Any
) -> NdviRow:
    detail = check.detail
    reference = detail.get("dea_ndvi_median")
    compared = detail.get("n_compared")
    base = _ndvi_skip(staged, row, "")
    common: dict[str, Any] = {
        "value_reference": (
            float(reference)
            if isinstance(reference, int | float) and math.isfinite(reference)
            else None
        ),
        "dea_item": detail.get("dea_item"),
        "dea_maturity": detail.get("dea_maturity"),
        "n_compared": None if compared is None else int(compared),
    }
    if check.measured is None:
        return NdviRow(
            **{
                **base.__dict__,
                **common,
                "skip_reason": str(detail.get("reason", "no measurement")),
            }
        )
    return NdviRow(
        **{
            **base.__dict__,
            **common,
            "value_pipeline": stored,
            "difference": float(check.measured),
            "within_tolerance": check.passed,
        }
    )


def _score_row(
    context: _SceneContext,
    staged: StagedScene,
    row: StoredRow,
    polygon: AoiPolygon,
) -> NdviRow:
    planned = plan_window(polygon.geometry, context.grid)
    if planned is None:
        return _ndvi_skip(staged, row, "polygon does not intersect the scene")
    stored = row.ndvi_median
    if stored is None or not math.isfinite(stored):
        return _ndvi_skip(staged, row, "stored ndvi_median is not finite")
    try:
        stack = read_stack(context.scene, planned, context.reader)
        inside = rasterise(polygon.geometry, stack.transform, stack.shape)
    except Exception as err:  # noqa: BLE001  # a pixel fault skips only this row
        logger.warning("pixels for %s not read: %r", row.polygon_id, err)
        return _ndvi_skip(staged, row, f"pixel read error: {type(err).__name__}")
    try:
        check = ndvi_verify.ndvi_scene_check(
            context.scene,
            stack,
            planned,
            inside,
            measured_median=stored,
            nbart=context.nbart,
            reader=context.nbart_reader,
            scene_grid=context.grid,
            expected_epsg=context.cfg.aoi.operation_epsg,
            min_pixels=context.cfg.verify.min_clear_pixels,
        )
    except Exception as err:  # noqa: BLE001  # a check fault skips only this row
        logger.warning("ndvi check for %s failed: %r", row.polygon_id, err)
        return _ndvi_skip(staged, row, f"ndvi_scene_check error: {type(err).__name__}")
    return _ndvi_from_check(staged, row, stored, check)


def _ndvi_scene_rows(
    staged: StagedScene,
    by_id: dict[str, AoiPolygon],
    bbox_4326: tuple[float, float, float, float],
    *,
    cfg: PipelineConfig,
    settings: CdseSettings,
    cache: Path,
    reader: RasterReader,
    nbart_reader_factory: Callable[[], RasterReader],
    fetch_product: FetchProduct | None,
    keep_downloads: bool,
    tally: RunTally,
) -> list[NdviRow]:
    def skip_all(reason: str) -> list[NdviRow]:
        return [_ndvi_skip(staged, row, reason) for row in staged.rows]

    folder = cache / staged.item_id
    is_new_folder = not folder.exists()
    attempted = False
    try:
        scene, reason = _build_scene(staged.item, settings, cache)
        if scene is None and reason == NOT_CACHED and fetch_product is not None:
            if tally.refused:
                return skip_all(EODATA_REFUSED)
            attempted = True
            try:
                fetch_product(staged.item, cache)
            except CdseAuthError:
                tally.refused = True
                return skip_all(EODATA_REFUSED)
            except Exception as err:  # noqa: BLE001  # a download fault skips the scene
                logger.warning("download of %s failed: %r", staged.item_id, err)
                return skip_all(f"download failed: {type(err).__name__}")
            tally.downloaded += 1
            scene, reason = _build_scene(staged.item, settings, cache)
        if scene is None:
            return skip_all(reason)
        scaling_reason = _scaling_failure(scene, reader)
        if scaling_reason:
            return skip_all(scaling_reason)
        try:
            nbart = ndvi_verify.find_nbart_item(scene, bbox_4326)
        except Exception as err:  # noqa: BLE001  # a lookup fault skips the scene
            logger.warning("DEA lookup for %s failed: %r", staged.item_id, err)
            return skip_all(f"find_nbart_item error: {type(err).__name__}")
        if nbart is None:
            return skip_all(NO_DEA_ITEM)
        try:
            grid = reader.open_grid(scene.bands["green"].href)
        except Exception as err:  # noqa: BLE001  # an unreadable scene is skipped
            logger.warning("grid of %s not read: %r", staged.item_id, err)
            return skip_all(f"scene grid error: {type(err).__name__}")
        context = _SceneContext(
            scene=scene,
            reader=reader,
            grid=grid,
            nbart=nbart,
            nbart_reader=nbart_reader_factory(),
            cfg=cfg,
        )
        rows: list[NdviRow] = []
        for row in staged.rows:
            polygon = by_id.get(row.polygon_id)
            if polygon is None:
                raise ValueError(
                    f"item {staged.item_id}: no polygon {row.polygon_id} in the AOI"
                )
            rows.append(_score_row(context, staged, row, polygon))
        return rows
    finally:
        # Only a folder this run created is this run's to delete.
        if (
            attempted
            and is_new_folder
            and not keep_downloads
            and _is_plain_name(staged.item_id)
            and folder.is_dir()
        ):
            shutil.rmtree(folder)
            tally.deleted += 1


def ndvi_rows(
    scenes: Sequence[StagedScene],
    polygons: Sequence[AoiPolygon],
    *,
    cfg: PipelineConfig,
    settings: CdseSettings,
    cache: Path,
    reader: RasterReader,
    nbart_reader_factory: Callable[[], RasterReader] = dea_reader,
    fetch_product: FetchProduct | None = None,
    keep_downloads: bool = False,
    tally: RunTally | None = None,
) -> list[NdviRow]:
    """Compare each stored row's ndvi_median with DEA NBART NDVI, scene by scene.

    `fetch_product` fetches one scene's files into the cache when they are not
    there; None means cache only. A product folder this run created is deleted
    after its scene unless `keep_downloads` is set. `tally` collects the download
    counts and whether eodata refused access.

    Raises:
        ValueError: A stored row has no polygon in `polygons`.
    """
    tally = RunTally() if tally is None else tally
    by_id = {p.polygon_id: p for p in polygons}
    bbox_4326 = union_bbox_4326(list(polygons))
    rows: list[NdviRow] = []
    for staged in scenes:
        rows.extend(
            _ndvi_scene_rows(
                staged,
                by_id,
                bbox_4326,
                cfg=cfg,
                settings=settings,
                cache=cache,
                reader=reader,
                nbart_reader_factory=nbart_reader_factory,
                fetch_product=fetch_product,
                keep_downloads=keep_downloads,
                tally=tally,
            )
        )
    return rows


class Compared(Protocol):
    """What the summary reads from a row of either comparison."""

    @property
    def within_tolerance(self) -> bool | None: ...

    @property
    def skip_reason(self) -> str: ...


def count_rows(rows: Iterable[Compared]) -> dict[str, Any]:
    """Counts of scored and skipped rows; numeric skip reasons collapse to N."""
    within = outside = 0
    skips: dict[str, int] = {}
    total = 0
    for row in rows:
        total += 1
        if row.within_tolerance is None:
            reason = _NUMBER.sub("N", row.skip_reason)
            skips[reason] = skips.get(reason, 0) + 1
        elif row.within_tolerance:
            within += 1
        else:
            outside += 1
    return {
        "rows": total,
        "compared": within + outside,
        "within_tolerance": within,
        "outside_tolerance": outside,
        "skipped": sum(skips.values()),
        "skips_by_reason": dict(sorted(skips.items())),
    }


def summarise[RowT: Compared](
    rows: Iterable[RowT], *, key: Callable[[RowT], str]
) -> dict[str, dict[str, Any]]:
    """Counts per group, where `key` names a row's group."""
    groups: dict[str, list[RowT]] = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row)
    return {name: count_rows(groups[name]) for name in sorted(groups)}


@dataclass(frozen=True)
class GapResult:
    waterbodies: list[WaterbodyRow]
    ndvi: list[NdviRow]
    tally: RunTally
    download_enabled: bool
    keep_downloads: bool
    source_epsgs: tuple[int, ...] = ()


def run(
    staging_root: Path,
    cache: Path,
    *,
    cfg: PipelineConfig,
    settings: CdseSettings,
    polygons: Sequence[AoiPolygon],
    reader: RasterReader,
    series_loader: SeriesLoader = fetch_series,
    nbart_reader_factory: Callable[[], RasterReader] = dea_reader,
    fetch_product: FetchProduct | None = None,
    keep_downloads: bool = False,
) -> GapResult:
    """Run both comparisons over the succeeded scenes of a staging root."""
    scenes = read_staging(staging_root, collection=CDSE_COLLECTION)
    waterbodies = waterbody_rows(scenes, polygons, cfg=cfg, series_loader=series_loader)
    tally = RunTally()
    ndvi = ndvi_rows(
        scenes,
        polygons,
        cfg=cfg,
        settings=settings,
        cache=cache,
        reader=reader,
        nbart_reader_factory=nbart_reader_factory,
        fetch_product=fetch_product,
        keep_downloads=keep_downloads,
        tally=tally,
    )
    return GapResult(
        waterbodies=waterbodies,
        ndvi=ndvi,
        tally=tally,
        download_enabled=fetch_product is not None,
        keep_downloads=keep_downloads,
        source_epsgs=tuple(sorted({c for s in scenes for c in s.source_epsgs})),
    )


WATERBODY_COLUMNS: Final = (
    "scene",
    "tile",
    "lake",
    "polygon_id",
    "layer",
    "pass_datetime",
    "dea_date",
    "day_gap",
    "pipeline_wet_pct",
    "dea_wet_pct",
    "difference_pp",
    "within_tolerance",
    "skip_reason",
)
NDVI_COLUMNS: Final = (
    "scene",
    "tile",
    "polygon_id",
    "layer",
    "pass_datetime",
    "ndvi_pipeline",
    "ndvi_dea",
    "abs_difference",
    "within_tolerance",
    "dea_item",
    "dea_maturity",
    "n_compared",
    "skip_reason",
)


def csv_paths(out_csv: Path) -> tuple[Path, Path]:
    """The waterbodies and NDVI CSV paths derived from --out-csv X.csv."""
    return (
        out_csv.with_name(out_csv.stem + "-waterbodies.csv"),
        out_csv.with_name(out_csv.stem + "-ndvi.csv"),
    )


def _cell(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return repr(value)
    return str(value)


def _csv_text(columns: Sequence[str], records: Iterable[Sequence[object]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for record in records:
        writer.writerow([_cell(value) for value in record])
    return buffer.getvalue()


def waterbody_csv_text(rows: Iterable[WaterbodyRow]) -> str:
    return _csv_text(
        WATERBODY_COLUMNS,
        (
            (
                r.item_id,
                r.tile,
                r.lake,
                r.polygon_id,
                r.layer,
                r.datetime,
                r.dea_date,
                r.day_gap,
                r.value_pipeline,
                r.value_reference,
                r.difference,
                r.within_tolerance,
                r.skip_reason,
            )
            for r in rows
        ),
    )


def ndvi_csv_text(rows: Iterable[NdviRow]) -> str:
    return _csv_text(
        NDVI_COLUMNS,
        (
            (
                r.item_id,
                r.tile,
                r.polygon_id,
                r.layer,
                r.datetime,
                r.value_pipeline,
                r.value_reference,
                r.difference,
                r.within_tolerance,
                r.dea_item,
                r.dea_maturity,
                r.n_compared,
                r.skip_reason,
            )
            for r in rows
        ),
    )


def report(
    result: GapResult,
    *,
    cfg: PipelineConfig,
    inputs: dict[str, Any],
    outputs: dict[str, str],
) -> dict[str, Any]:
    """The JSON document: tolerances, inputs, outputs and the breakdowns."""
    tally = result.tally
    return {
        "script": SCRIPT_RELPATH,
        "pre_registration": PRE_REGISTRATION,
        "tolerances": {
            "waterbodies_tolerance_pp": TOLERANCE_PP,
            "waterbodies_max_day_gap": MAX_DAY_GAP,
            "ndvi_median_tolerance": MEDIAN_TOLERANCE,
        },
        "crs": {
            "operation": f"EPSG:{cfg.aoi.operation_epsg}",
            "source_epsg": [f"EPSG:{code}" for code in result.source_epsgs],
        },
        "units": {
            "wet_pct": "percent of polygon area",
            "difference_pp": "percentage points",
            "ndvi": "unitless",
            "n_compared": "10 m pixels",
        },
        "inputs": inputs,
        "outputs": outputs,
        "downloads": {
            "enabled": result.download_enabled,
            "keep_downloads": result.keep_downloads,
            "downloaded": tally.downloaded,
            "deleted": tally.deleted,
            "refused": tally.refused,
        },
        "waterbodies": {
            "total": count_rows(result.waterbodies),
            "per_lake": summarise(result.waterbodies, key=lambda r: r.lake),
            "per_tile": summarise(result.waterbodies, key=lambda r: r.tile),
        },
        "ndvi": {
            "total": count_rows(result.ndvi),
            "per_tile": summarise(result.ndvi, key=lambda r: r.tile),
            "per_layer": summarise(result.ndvi, key=lambda r: r.layer),
        },
    }


def write_outputs(
    result: GapResult,
    *,
    cfg: PipelineConfig,
    out_csv: Path,
    out_json: Path,
    inputs: dict[str, Any],
) -> None:
    """Write both CSVs and the JSON; a fault while building any text writes none."""
    waterbodies_path, ndvi_path = csv_paths(out_csv)
    outputs = {
        "waterbodies_csv": str(waterbodies_path),
        "ndvi_csv": str(ndvi_path),
        "json": str(out_json),
    }
    document = report(result, cfg=cfg, inputs=inputs, outputs=outputs)
    json_text = json.dumps(document, indent=2, sort_keys=True, allow_nan=False)
    waterbodies_text = waterbody_csv_text(result.waterbodies)
    ndvi_text = ndvi_csv_text(result.ndvi)
    for path in (waterbodies_path, ndvi_path, out_json):
        path.parent.mkdir(parents=True, exist_ok=True)
    waterbodies_path.write_text(waterbodies_text, encoding="utf-8")
    ndvi_path.write_text(ndvi_text, encoding="utf-8")
    out_json.write_text(json_text + "\n", encoding="utf-8")


def load_inputs(config: Path) -> tuple[PipelineConfig, list[AoiPolygon]]:
    """Load the pipeline config and both polygon layers, which must be present."""
    from wetland_change.cli import _load

    cfg, polygons = _load(config)
    layers = {p.layer for p in polygons}
    missing = [layer for layer in ("ramsar", WATERBODY_LAYER) if layer not in layers]
    if missing:
        raise ValueError(
            f"polygon layer(s) {', '.join(missing)} missing; "
            "data/external needs both layers, run scripts/fetch_aoi.py"
        )
    return cfg, polygons


def make_fetcher(settings: CdseSettings, credentials: S3Credentials) -> FetchProduct:
    """A fetcher that downloads one item with the backfill's downloader and settings."""
    client = make_client(settings.s3_endpoint, settings.s3_region, credentials)
    asset_keys = (
        settings.band_assets.green,
        settings.band_assets.red,
        settings.band_assets.nir,
        settings.band_assets.swir16,
        settings.scl_asset,
        settings.metadata_asset,
    )

    def fetch(item: dict[str, Any], cache: Path) -> object:
        return download_item(
            item, client=client, cache_dir=cache, asset_keys=asset_keys
        )

    return fetch


def build_parser() -> argparse.ArgumentParser:
    doc = __doc__ or ""
    parser = argparse.ArgumentParser(
        description=doc.strip().splitlines()[0],
        epilog=(
            "Exit codes: 0 outputs written; 1 --download without "
            "CDSE_S3_ACCESS_KEY and CDSE_S3_SECRET_KEY; 3 eodata refused access "
            "(outputs still written)."
        ),
    )
    parser.add_argument(
        "--staging-root",
        required=True,
        help="local staging root of the CDSE backfill (not a URL)",
    )
    parser.add_argument(
        "--out-csv",
        type=Path,
        required=True,
        help="CSV path stem: X.csv writes X-waterbodies.csv and X-ndvi.csv",
    )
    parser.add_argument(
        "--out-json",
        type=Path,
        required=True,
        help="JSON with the reported values and their breakdowns",
    )
    parser.add_argument(
        "--cdse-cache",
        help=(
            "CDSE download cache, laid out <item id>/<asset file name> "
            "(default: cache_dir of --cdse-config)"
        ),
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help=(
            "fetch a scene's band, SCL and product XML files into the cache when "
            "they are not there; needs CDSE_S3_ACCESS_KEY and CDSE_S3_SECRET_KEY"
        ),
    )
    parser.add_argument(
        "--keep-downloads",
        action="store_true",
        help=(
            "keep the product folders this run downloaded; by default each is "
            "deleted after its scene's NDVI check. A folder that existed before "
            "the run is never deleted"
        ),
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=Path("config/pipeline.toml"),
        help="pipeline config (default: %(default)s)",
    )
    parser.add_argument(
        "--cdse-config",
        type=Path,
        default=Path("config/cdse-backfill.toml"),
        help="CDSE backfill config (default: %(default)s)",
    )
    return parser


def _summary_line(result: GapResult) -> str:
    wb = count_rows(result.waterbodies)
    nd = count_rows(result.ndvi)
    tally = result.tally
    return (
        f"waterbodies: {wb['compared']} compared ({wb['within_tolerance']} within, "
        f"{wb['outside_tolerance']} outside), {wb['skipped']} skipped; "
        f"ndvi: {nd['compared']} compared ({nd['within_tolerance']} within, "
        f"{nd['outside_tolerance']} outside), {nd['skipped']} skipped; "
        f"downloaded {tally.downloaded}, deleted {tally.deleted}"
        f"{'; eodata refused access' if tally.refused else ''}"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        staging_root = local_root(args.staging_root, option="--staging-root")
        cache_arg = (
            None
            if args.cdse_cache is None
            else local_root(args.cdse_cache, option="--cdse-cache")
        )
    except ValueError as err:
        parser.error(str(err))
    logging.basicConfig(level=logging.INFO)
    credentials = None
    if args.download:
        try:
            credentials = credentials_from_env()
        except CdseCredentialsError as err:
            print(err, file=sys.stderr)
            return 1
    cfg, polygons = load_inputs(args.config)
    settings = load_cdse_settings(args.cdse_config)
    cache = settings.cache_dir if cache_arg is None else cache_arg
    fetch_product = None if credentials is None else make_fetcher(settings, credentials)
    result = run(
        staging_root,
        cache,
        cfg=cfg,
        settings=settings,
        polygons=polygons,
        reader=RasterioReader(),
        series_loader=fetch_series,
        nbart_reader_factory=dea_reader,
        fetch_product=fetch_product,
        keep_downloads=args.keep_downloads,
    )
    inputs = {
        "staging_root": str(staging_root),
        "cdse_cache": str(cache.resolve()),
        "config": str(args.config.resolve()),
        "cdse_config": str(args.cdse_config.resolve()),
    }
    write_outputs(
        result, cfg=cfg, out_csv=args.out_csv, out_json=args.out_json, inputs=inputs
    )
    print(_summary_line(result))
    return 3 if result.tally.refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
