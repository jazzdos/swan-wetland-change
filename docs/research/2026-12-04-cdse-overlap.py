r"""Apply the pre-registered CDSE overlap rules O1 to O3 to two staging roots.

Applies O1 to O3 to an Earth Search c1 staging root and a CDSE staging root.

Authority: LEARNINGS.md, section "Pre-registered rules (CDSE overlap, 2026-12-04)",
with its "Amendment (2026-12-04): minimum-sample floor", and ADR 0018
(docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md). That section is the
authority where this text differs.

Definitions, in brief:

- A matched acquisition is an Earth Search c1 item and a CDSE item from 2022-12-01
  to 2023-02-28 with equal sensing time (to the second), relative orbit and tile,
  both succeeded in their staging runs. Orbit is not filtered.
- A matched row is a matched acquisition and one polygon (Ramsar and DEA
  Waterbodies layers) with an observation row from both sources, stored
  valid_fraction strictly above 0.8 on both, and at least 100 mutually clear
  pixels (verify.min_clear_pixels).
- Clear is clear_mask(scl, green, nir, swir16) inside the polygon, the mask the DEA
  WO check uses, and not CLEAR_BANDS, which adds red.
- Wet is water_pixels with the polygon's configured water setting.
- valid_fraction and ndvi_median are the values stored in the observation rows.
- a counts pixels c1 calls wet and CDSE calls dry, b is the reverse, and n is the
  mutually clear count. agreement = 1 - (a + b) / n and gap_pp = 100 * (a - b) / n.
  Pooled agreement is 1 - sum(a + b) / sum(n) over all matched rows.
- All counts and ratios are fractions.Fraction, and stored ndvi_median floats are
  converted exactly. Floats appear only for display.
- A candidate row (stored valid_fraction above 0.8 on both sides) with n = 0
  stops the run with an error instead of being dropped. A candidate row with 1
  to 99 mutually clear pixels is not a matched row; it is excluded and reported
  before the rules run. Rows with a non-finite ndvi_median on either side are
  dropped from O3 and counted.
- O1 holds at pooled agreement of at least 0.98. O2 holds when the share of
  matched rows with |gap_pp| of at most 5.0 is at least 0.95. O3 holds when the
  median absolute ndvi_median difference is at most 0.02.
- The minimum-sample floor of the amendment is checked first. It counts the
  matched rows and the distinct matched acquisitions they come from. With fewer
  than 30 matched rows or fewer than 10 such acquisitions the decision is
  "inconclusive", and O1 to O3 are computed and reported for context only. A run
  with no matched rows is below the floor, so it is inconclusive; the amendment
  supersedes the earlier no-matched-rows failure for that case.
- At or above the floor, a rule that cannot be computed does not hold, and the
  decision is "pass" if O1, O2 and O3 all hold and "fail" otherwise.

The inputs were made with:

  uv run wetland-change backfill --start 2022-12-01 --end 2023-02-28 \
      --output-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1
  uv run wetland-change backfill-cdse --start 2022-12-01 --end 2023-02-28 \
      --cdse-config config/cdse-overlap.toml --keep-downloads \
      --output-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse

The CDSE cache layout is <cdse-cache>/<item id>/<file name of the asset href>, as
written by the eodata downloader.

Run from the repository root with data/external present:

  uv run python -I docs/research/2026-12-04-cdse-overlap.py \
      --c1-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1 \
      --cdse-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse \
      --cdse-cache scratch/cdse-cache \
      --out-csv docs/research/<run date>-cdse-overlap.csv \
      --out-json docs/research/<run date>-cdse-overlap.json

Options: --c1-root, --cdse-root, --cdse-cache, --out-csv and --out-json are
required. --config (default config/pipeline.toml) and --cdse-config (default
config/cdse-overlap.toml) are optional.

The script reads only local roots and refuses a URL root. The c1 pixels are read
anonymously from the Earth Search COGs over https, and the CDSE pixels from the
local cache. Items with no candidate row are never opened. It writes a CSV with
one row per matched row and a JSON with the minimum-sample floor counts, the rules,
the decision and the reported breakdowns (per layer, per tile, SCL class 6
agreement, valid_fraction differences, and rows and acquisitions on one side
only). It prints one summary line with the decision, the floor counts and O1 to O3.
The exit code is 0 when both files are written, whatever the decision. It is
non-zero on any error, and then nothing is written.

Operation CRS is EPSG:32750 and each source's observed grid and item EPSG is recorded
in the JSON crs block; any other EPSG stops the run. Agreement and shares are fractions,
gap_pp is in percentage points, NDVI is unitless, and counts are 10 m pixels.
"""  # noqa: E501

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import logging
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path, PurePosixPath
from typing import Any, Final
from urllib.parse import urlsplit

import numpy as np
import pandas as pd

from wetland_change.aoi import AoiPolygon
from wetland_change.catalogue.item import SceneItem, parse_item
from wetland_change.config import (
    PipelineConfig,
    StacConfig,
    WaterConfig,
    WaterSetting,
)
from wetland_change.ledger import latest_entries, read_ledger
from wetland_change.mask import clear_mask, water_mask_scl
from wetland_change.outputs.geoparquet import read_observations
from wetland_change.raster.read import (
    BandStack,
    RasterioReader,
    RasterReader,
    read_stack,
)
from wetland_change.raster.scaling import check_band_scaling, parse_product_metadata
from wetland_change.runtime import capture_environment
from wetland_change.sources.cdse.adapter import scene_from_cdse_item
from wetland_change.sources.cdse.scope import AcquisitionKey, c1_key, cdse_key
from wetland_change.sources.cdse.settings import CdseSettings, load_cdse_settings
from wetland_change.stats import rasterise, water_pixels
from wetland_change.store import OutputStore
from wetland_change.windows import Grid, plan_window

logger = logging.getLogger(__name__)

SCRIPT_RELPATH: Final = "docs/research/2026-12-04-cdse-overlap.py"
PRE_REGISTRATION: Final = (
    "LEARNINGS.md, Pre-registered rules (CDSE overlap, 2026-12-04)"
)
AMENDMENT: Final = (
    "LEARNINGS.md, Pre-registered rules (CDSE overlap, 2026-12-04), "
    "Amendment (2026-12-04): minimum-sample floor"
)
MIN_MATCHED_ROWS: Final = 30
MIN_MATCHED_ACQUISITIONS: Final = 10
WINDOW_START: Final = datetime(2022, 12, 1, tzinfo=UTC)
WINDOW_END: Final = datetime(2023, 2, 28, 23, 59, 59, tzinfo=UTC)
# The stored value is the float n_clear / n_pixels, so a stored 0.8 compares equal
# and is excluded. Fraction(0.8) is not used, because it exceeds 4/5.
VALID_FRACTION_MIN: Final = 0.8
MIN_CLEAR_PIXELS: Final = 100
O1_AGREEMENT_MIN: Final = Fraction("0.98")
O2_GAP_PP_MAX: Final = Fraction("5.0")
O2_SHARE_MIN: Final = Fraction("0.95")
O3_NDVI_DIFF_MAX: Final = Fraction("0.02")


@dataclass(frozen=True)
class PixelCounts:
    """Pixel counts for one matched row, with c1 as the first source.

    scl6_c1 and scl6_cdse are the mutually clear pixels with SCL class 6 in each
    source. scl6_a counts pixels that are class 6 in c1 and not in CDSE, and
    scl6_b the reverse.
    """

    a: int
    b: int
    n: int
    scl6_c1: int
    scl6_cdse: int
    scl6_a: int
    scl6_b: int


@dataclass(frozen=True)
class MatchedRow:
    """One polygon on one matched acquisition, with both sources' stored values."""

    key: AcquisitionKey
    layer: str
    polygon_id: str
    c1_item_id: str
    cdse_item_id: str
    counts: PixelCounts
    ndvi_c1: float | None
    ndvi_cdse: float | None
    valid_fraction_c1: float
    valid_fraction_cdse: float

    @property
    def tile(self) -> str:
        return self.key.tile

    @property
    def agreement(self) -> Fraction:
        return row_agreement(self.counts.a, self.counts.b, self.counts.n)

    @property
    def gap_pp(self) -> Fraction:
        return row_gap_pp(self.counts.a, self.counts.b, self.counts.n)


@dataclass(frozen=True)
class RuleResult:
    """One rule's value, threshold, outcome and supporting counts."""

    name: str
    value: Fraction | None
    threshold: Fraction
    holds: bool
    detail: dict[str, Any]


@dataclass(frozen=True)
class SampleFloor:
    """The amendment's minimum-sample floor, checked before O1 to O3.

    rows counts the matched rows and acquisitions the distinct matched
    acquisitions those rows come from.
    """

    rows: int
    acquisitions: int

    @property
    def met(self) -> bool:
        return (
            self.rows >= MIN_MATCHED_ROWS
            and self.acquisitions >= MIN_MATCHED_ACQUISITIONS
        )


def sample_floor(rows: Sequence[MatchedRow]) -> SampleFloor:
    """Count the matched rows and the distinct acquisitions they come from."""
    return SampleFloor(rows=len(rows), acquisitions=len({row.key for row in rows}))


@dataclass(frozen=True)
class Evaluation:
    """The sample floor, the three rule results and the decision they give."""

    floor: SampleFloor
    o1: RuleResult
    o2: RuleResult
    o3: RuleResult

    @property
    def decision(self) -> str:
        """Return "inconclusive" below the floor, else "pass" or "fail" on O1 to O3."""
        if not self.floor.met:
            return "inconclusive"
        return "pass" if self.o1.holds and self.o2.holds and self.o3.holds else "fail"


def acquisition_label(key: AcquisitionKey) -> str:
    """Return the key as text, for example 2022-12-27T02:13:41Z R060 T50HMK."""
    sensed = key.sensed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"{sensed} R{key.orbit:03d} T{key.tile}"


def _check_counts(a: int, b: int, n: int) -> None:
    if n == 0:
        raise ValueError(f"matched row has n = 0 (a={a}, b={b}); the run stops")
    if a < 0 or b < 0 or n < 0:
        raise ValueError(f"negative count (a={a}, b={b}, n={n})")
    if a + b > n:
        raise ValueError(f"a + b exceeds n (a={a}, b={b}, n={n})")


def row_agreement(a: int, b: int, n: int) -> Fraction:
    """Return 1 - (a + b) / n exactly."""
    _check_counts(a, b, n)
    return 1 - Fraction(a + b, n)


def row_gap_pp(a: int, b: int, n: int) -> Fraction:
    """Return 100 * (a - b) / n exactly, in percentage points."""
    _check_counts(a, b, n)
    return Fraction(100 * (a - b), n)


def exact_ndvi(value: float | None) -> Fraction | None:
    """Return the exact Fraction of a stored float, or None if missing or not finite."""
    if value is None or not math.isfinite(value):
        return None
    return Fraction(value)


def median(values: Sequence[Fraction]) -> Fraction:
    """Return the median, the mean of the two middle values for an even count."""
    if not values:
        raise ValueError("median of no values")
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return (ordered[mid - 1] + ordered[mid]) / 2


def gap_within(gap_pp: Fraction) -> bool:
    """Return True when |gap_pp| is at most the O2 limit."""
    return abs(gap_pp) <= O2_GAP_PP_MAX


def rule_o1(rows: Sequence[MatchedRow]) -> RuleResult:
    """O1: pooled agreement over all matched rows is at least 0.98."""
    if not rows:
        return RuleResult(
            "O1",
            None,
            O1_AGREEMENT_MIN,
            False,
            {"n_rows": 0, "reason": "no matched rows"},
        )
    sum_a_plus_b = sum(r.counts.a + r.counts.b for r in rows)
    sum_n = sum(r.counts.n for r in rows)
    pooled = 1 - Fraction(sum_a_plus_b, sum_n)
    detail = {"n_rows": len(rows), "sum_a_plus_b": sum_a_plus_b, "sum_n": sum_n}
    return RuleResult(
        "O1", pooled, O1_AGREEMENT_MIN, pooled >= O1_AGREEMENT_MIN, detail
    )


def rule_o2(rows: Sequence[MatchedRow]) -> RuleResult:
    """O2: the share of matched rows with |gap_pp| at most 5.0 is at least 0.95."""
    gap_max = float(O2_GAP_PP_MAX)
    if not rows:
        return RuleResult(
            "O2",
            None,
            O2_SHARE_MIN,
            False,
            {"n_rows": 0, "reason": "no matched rows", "gap_pp_max": gap_max},
        )
    within = sum(1 for r in rows if gap_within(r.gap_pp))
    share = Fraction(within, len(rows))
    detail = {"n_rows": len(rows), "rows_within": within, "gap_pp_max": gap_max}
    return RuleResult("O2", share, O2_SHARE_MIN, share >= O2_SHARE_MIN, detail)


def o3_from_differences(differences: Sequence[Fraction], *, dropped: int) -> RuleResult:
    """O3 from absolute ndvi_median differences: their median is at most 0.02."""
    detail: dict[str, Any] = {
        "n_rows_used": len(differences),
        "n_rows_dropped_non_finite": dropped,
    }
    if not differences:
        detail["reason"] = "no rows with two finite ndvi_median values"
        return RuleResult("O3", None, O3_NDVI_DIFF_MAX, False, detail)
    value = median(differences)
    return RuleResult("O3", value, O3_NDVI_DIFF_MAX, value <= O3_NDVI_DIFF_MAX, detail)


def rule_o3(rows: Sequence[MatchedRow]) -> RuleResult:
    """O3: the median absolute ndvi_median difference is at most 0.02."""
    differences: list[Fraction] = []
    dropped = 0
    for row in rows:
        c1 = exact_ndvi(row.ndvi_c1)
        cdse = exact_ndvi(row.ndvi_cdse)
        if c1 is None or cdse is None:
            dropped += 1
        else:
            differences.append(abs(c1 - cdse))
    return o3_from_differences(differences, dropped=dropped)


def evaluate(rows: Sequence[MatchedRow]) -> Evaluation:
    """Apply the sample floor, then O1 to O3.

    The floor is checked first. O1 to O3 are always computed, but below the floor
    they are reported for context only. A row with n = 0 raises ValueError before
    any rule runs.
    """
    for row in rows:
        row_agreement(row.counts.a, row.counts.b, row.counts.n)
    return Evaluation(sample_floor(rows), rule_o1(rows), rule_o2(rows), rule_o3(rows))


class GridMismatchError(ValueError):
    """The two sources are not on one pixel grid."""


class SceneCrsError(ValueError):
    """A scene's grid or item EPSG is not the operation EPSG."""


def guard_scene(
    scene: SceneItem,
    grid: Grid,
    reader: RasterReader,
    *,
    operation_epsg: int,
    label: str,
) -> None:
    """Apply the pipeline's per-scene guards to one source.

    The grid and item EPSG must both be the operation EPSG, and every band's
    scale and offset must match the ESA product XML. Raises SceneCrsError or
    ScalingMismatch.
    """
    if grid.epsg != operation_epsg or scene.epsg != operation_epsg:
        raise SceneCrsError(
            f"{label}: {scene.item_id}: grid EPSG {grid.epsg}, item EPSG "
            f"{scene.epsg}, operation EPSG {operation_epsg}"
        )
    esa = parse_product_metadata(reader.read_text(scene.product_metadata_href))
    for band in scene.bands.values():
        check_band_scaling(band, esa)


def source_masks(
    stack: BandStack, inside: np.ndarray, setting: WaterSetting
) -> tuple[np.ndarray, np.ndarray]:
    """Return (clear, wet) for one source.

    Clear is clear_mask(scl, green, nir, swir16) inside the polygon, the mask of
    the DEA WO check. It does not use CLEAR_BANDS, which adds red. Wet is
    water_pixels with the polygon's setting.
    """
    clear = clear_mask(stack.scl, stack.green, stack.nir, stack.swir16) & inside
    wet = water_pixels(setting, stack, clear)
    return clear, wet


def pixel_counts(
    c1: BandStack,
    cdse: BandStack,
    inside: np.ndarray,
    *,
    water: WaterConfig,
    polygon_id: str,
) -> PixelCounts:
    """Count a, b, n and the SCL class 6 disagreements for one polygon."""
    if not (c1.shape == cdse.shape == inside.shape):
        raise GridMismatchError(
            f"shapes differ: c1 {c1.shape}, cdse {cdse.shape}, inside {inside.shape}"
        )
    if c1.transform != cdse.transform or c1.epsg != cdse.epsg:
        raise GridMismatchError(
            f"grids differ: c1 {c1.transform!r} EPSG:{c1.epsg}, "
            f"cdse {cdse.transform!r} EPSG:{cdse.epsg}"
        )
    setting = water.for_polygon(polygon_id)
    clear_c1, wet_c1 = source_masks(c1, inside, setting)
    clear_cdse, wet_cdse = source_masks(cdse, inside, setting)
    both = clear_c1 & clear_cdse
    scl6_c1 = both & water_mask_scl(c1.scl)
    scl6_cdse = both & water_mask_scl(cdse.scl)
    return PixelCounts(
        a=int((both & wet_c1 & ~wet_cdse).sum()),
        b=int((both & ~wet_c1 & wet_cdse).sum()),
        n=int(both.sum()),
        scl6_c1=int(scl6_c1.sum()),
        scl6_cdse=int(scl6_cdse.sum()),
        scl6_a=int((scl6_c1 & ~scl6_cdse).sum()),
        scl6_b=int((~scl6_c1 & scl6_cdse).sum()),
    )


def require_same_grid(c1: Grid, cdse: Grid, *, label: str) -> None:
    """Raise GridMismatchError unless transform, size and EPSG are all equal."""
    if (c1.transform, c1.width, c1.height, c1.epsg) != (
        cdse.transform,
        cdse.width,
        cdse.height,
        cdse.epsg,
    ):
        raise GridMismatchError(f"{label}: c1 grid {c1!r} differs from cdse {cdse!r}")


def cdse_local_paths(
    item: dict[str, Any], settings: CdseSettings, cache: Path
) -> dict[str, Path]:
    """Map each asset key the adapter reads to its file in the eodata cache.

    The layout is <cache>/<item id>/<file name of the asset href>.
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


def c1_scene(item: dict[str, Any], stac: StacConfig) -> SceneItem:
    return parse_item(
        item, collection=stac.collection, required_assets=stac.required_assets
    )


def cdse_scene(item: dict[str, Any], settings: CdseSettings, cache: Path) -> SceneItem:
    return scene_from_cdse_item(item, cdse_local_paths(item, settings, cache), settings)


def polygon_counts(
    c1: SceneItem,
    cdse: SceneItem,
    polygon: AoiPolygon,
    *,
    water: WaterConfig,
    reader: RasterReader,
    c1_grid: Grid,
    cdse_grid: Grid,
) -> PixelCounts:
    """Read both sources over the polygon's window and count the disagreement."""
    stacks = []
    for scene, grid in ((c1, c1_grid), (cdse, cdse_grid)):
        planned = plan_window(polygon.geometry, grid)
        if planned is None:
            raise ValueError(
                f"{polygon.polygon_id} does not intersect item {scene.item_id}"
            )
        stacks.append(read_stack(scene, planned, reader))
    c1_stack, cdse_stack = stacks
    inside = rasterise(polygon.geometry, c1_stack.transform, c1_stack.shape)
    return pixel_counts(
        c1_stack,
        cdse_stack,
        inside,
        water=water,
        polygon_id=polygon.polygon_id,
    )


@dataclass(frozen=True)
class SideItem:
    """One succeeded ledger item with its acquisition key and STAC item."""

    key: AcquisitionKey
    item_id: str
    item: dict[str, Any]


@dataclass(frozen=True)
class StoredRow:
    """The stored observation values the rules use, for one polygon on one item."""

    layer: str
    polygon_id: str
    item_id: str
    valid_fraction: float
    ndvi_median: float | None


@dataclass(frozen=True)
class Side:
    """One staging root: its in-window items, the others, and the stored rows.

    rows maps item_id to (layer, polygon_id) to the stored row.
    """

    name: str
    ledger_items: int
    items: dict[AcquisitionKey, SideItem]
    outside_window: list[SideItem]
    rows: dict[str, dict[tuple[str, str], StoredRow]]


def local_root(value: str, *, option: str) -> Path:
    """Return the resolved local directory, or raise ValueError naming the option."""
    if "://" in value:
        raise ValueError(f"{option}: a URL root is refused, give a local path: {value}")
    path = Path(value).expanduser()
    if not path.is_dir():
        raise ValueError(f"{option}: not an existing directory: {value}")
    return path.resolve()


def index_by_key(
    items: Iterable[SideItem], *, name: str
) -> dict[AcquisitionKey, SideItem]:
    """Index items by key. A duplicate key is an ambiguous match and stops the run."""
    indexed: dict[AcquisitionKey, SideItem] = {}
    for side_item in items:
        earlier = indexed.get(side_item.key)
        if earlier is not None:
            raise ValueError(
                f"{name}: acquisition {acquisition_label(side_item.key)} is held by "
                f"two items, {earlier.item_id} and {side_item.item_id}"
            )
        indexed[side_item.key] = side_item
    return indexed


def _in_window(key: AcquisitionKey) -> bool:
    return WINDOW_START <= key.sensed <= WINDOW_END


def read_side(root: Path, *, name: str, collection: str) -> Side:
    """Read one staging root: succeeded ledger items and their stored rows."""
    store = OutputStore(str(root))
    table = read_ledger(store)
    ledger_items = len(set(table.column("item_id").to_pylist()))
    latest = latest_entries(table)
    key_of = c1_key if name == "c1" else cdse_key
    in_window: list[SideItem] = []
    outside: list[SideItem] = []
    if not latest.empty:
        for entry in latest[latest["status"] == "succeeded"].itertuples(index=False):
            item_id = str(entry.item_id)
            if entry.collection != collection:
                raise ValueError(
                    f"{name} root {root}: item {item_id} has collection "
                    f"{entry.collection!r}, expected {collection!r}; "
                    "the roots may be swapped"
                )
            if pd.isna(entry.source_item):
                raise ValueError(
                    f"{name} root {root}: item {item_id} has no source_item"
                )
            item = json.loads(entry.source_item)
            try:
                key = key_of(item)
            except ValueError as exc:
                raise ValueError(
                    f"{name} root {root}: cannot read the key of {item_id}: {exc}"
                ) from exc
            side_item = SideItem(key=key, item_id=item_id, item=item)
            (in_window if _in_window(key) else outside).append(side_item)
    items = index_by_key(in_window, name=name)
    rows: dict[str, dict[tuple[str, str], StoredRow]] = {
        s.item_id: {} for s in items.values()
    }
    observations = read_observations(store)
    selected = observations[observations["item_id"].isin(set(rows))]
    for record in selected.itertuples(index=False):
        ndvi = None if pd.isna(record.ndvi_median) else float(record.ndvi_median)
        stored = StoredRow(
            layer=str(record.aoi_layer),
            polygon_id=str(record.polygon_id),
            item_id=str(record.item_id),
            valid_fraction=float(record.valid_fraction),
            ndvi_median=ndvi,
        )
        per_item = rows[stored.item_id]
        slot = (stored.layer, stored.polygon_id)
        if slot in per_item:
            raise ValueError(
                f"{name}: item {stored.item_id} has two rows for {slot[0]} {slot[1]}"
            )
        per_item[slot] = stored
    return Side(
        name=name,
        ledger_items=ledger_items,
        items=items,
        outside_window=outside,
        rows=rows,
    )


def match_acquisitions(
    c1: Mapping[AcquisitionKey, SideItem], cdse: Mapping[AcquisitionKey, SideItem]
) -> tuple[list[tuple[SideItem, SideItem]], list[SideItem], list[SideItem]]:
    """Return (matched pairs, c1 only, CDSE only), each sorted by key.

    The match is on the whole key, orbit included.
    """
    both = sorted(c1.keys() & cdse.keys())
    matched = [(c1[key], cdse[key]) for key in both]
    c1_only = [c1[key] for key in sorted(c1.keys() - cdse.keys())]
    cdse_only = [cdse[key] for key in sorted(cdse.keys() - c1.keys())]
    return matched, c1_only, cdse_only


def valid_enough(row: StoredRow) -> bool:
    """Return True when the stored valid_fraction is strictly above 0.8."""
    return row.valid_fraction > VALID_FRACTION_MIN


@dataclass(frozen=True)
class Overlap:
    """The result of one run: the matched rows, the evaluation and the reports."""

    rows: list[MatchedRow]
    evaluation: Evaluation
    excluded_valid_fraction: list[dict[str, Any]]
    excluded_min_clear: list[dict[str, Any]]
    c1_only: list[SideItem]
    cdse_only: list[SideItem]
    c1_only_rows: list[dict[str, Any]]
    cdse_only_rows: list[dict[str, Any]]
    two_sided: list[tuple[AcquisitionKey, StoredRow, StoredRow]]
    counts: dict[str, int]
    c1_only_n_rows: dict[str, int]
    cdse_only_n_rows: dict[str, int]
    crs: dict[str, Any]


def run(
    c1_root: Path,
    cdse_root: Path,
    cdse_cache: Path,
    *,
    cfg: PipelineConfig,
    settings: CdseSettings,
    polygons: Sequence[AoiPolygon],
    reader: RasterReader,
) -> Overlap:
    """Match the two roots, read the candidate rows and apply O1 to O3."""
    if cfg.verify.min_clear_pixels != MIN_CLEAR_PIXELS:
        raise ValueError(
            f"verify.min_clear_pixels is {cfg.verify.min_clear_pixels}, "
            f"the pre-registered value is {MIN_CLEAR_PIXELS}"
        )
    c1 = read_side(c1_root, name="c1", collection=cfg.stac.collection)
    cdse = read_side(cdse_root, name="cdse", collection=settings.collection)
    matched, c1_only, cdse_only = match_acquisitions(c1.items, cdse.items)
    by_polygon = {(p.layer, p.polygon_id): p for p in polygons}
    rows: list[MatchedRow] = []
    excluded_valid_fraction: list[dict[str, Any]] = []
    excluded_min_clear: list[dict[str, Any]] = []
    c1_only_rows: list[dict[str, Any]] = []
    cdse_only_rows: list[dict[str, Any]] = []
    two_sided: list[tuple[AcquisitionKey, StoredRow, StoredRow]] = []
    operation_epsg = cfg.aoi.operation_epsg
    observed: dict[str, set[int]] = {"c1": set(), "cdse": set()}
    for c1_item, cdse_item in matched:
        key = c1_item.key
        label = acquisition_label(key)
        c1_rows = c1.rows[c1_item.item_id]
        cdse_rows = cdse.rows[cdse_item.item_id]
        for slot in sorted(c1_rows.keys() - cdse_rows.keys()):
            c1_only_rows.append(_one_sided_row(label, c1_rows[slot]))
        for slot in sorted(cdse_rows.keys() - c1_rows.keys()):
            cdse_only_rows.append(_one_sided_row(label, cdse_rows[slot]))
        candidates: list[tuple[StoredRow, StoredRow]] = []
        for slot in sorted(c1_rows.keys() & cdse_rows.keys()):
            row_c1, row_cdse = c1_rows[slot], cdse_rows[slot]
            two_sided.append((key, row_c1, row_cdse))
            if valid_enough(row_c1) and valid_enough(row_cdse):
                candidates.append((row_c1, row_cdse))
            else:
                excluded_valid_fraction.append(
                    {
                        "acquisition": label,
                        "layer": slot[0],
                        "polygon_id": slot[1],
                        "valid_fraction_c1": row_c1.valid_fraction,
                        "valid_fraction_cdse": row_cdse.valid_fraction,
                    }
                )
        if not candidates:
            logger.info("%s: no candidate rows, items not opened", label)
            continue
        scene_c1 = c1_scene(c1_item.item, cfg.stac)
        scene_cdse = cdse_scene(cdse_item.item, settings, cdse_cache)
        grid_c1 = reader.open_grid(scene_c1.bands["green"].href)
        grid_cdse = reader.open_grid(scene_cdse.bands["green"].href)
        for side, scene, grid in (
            ("c1", scene_c1, grid_c1),
            ("cdse", scene_cdse, grid_cdse),
        ):
            observed[side].update((grid.epsg, scene.epsg))
            guard_scene(
                scene,
                grid,
                reader,
                operation_epsg=operation_epsg,
                label=f"{label} {side}",
            )
        require_same_grid(grid_c1, grid_cdse, label=label)
        logger.info("%s: reading %d candidate rows", label, len(candidates))
        for row_c1, row_cdse in candidates:
            slot = (row_c1.layer, row_c1.polygon_id)
            polygon = by_polygon.get(slot)
            if polygon is None:
                raise ValueError(
                    f"{label}: polygon {slot[0]} {slot[1]} is not in the AOI"
                )
            counts = polygon_counts(
                scene_c1,
                scene_cdse,
                polygon,
                water=cfg.water,
                reader=reader,
                c1_grid=grid_c1,
                cdse_grid=grid_cdse,
            )
            if counts.n == 0:
                # The pre-registration stops here instead of dropping the row:
                # both stored valid_fractions exceed 0.8, so n = 0 means the
                # pixel read itself is wrong.
                raise ValueError(
                    f"{label}: row has n = 0 for {slot[0]} {slot[1]}; the run stops"
                )
            if counts.n < MIN_CLEAR_PIXELS:
                excluded_min_clear.append(
                    {
                        "acquisition": label,
                        "layer": slot[0],
                        "polygon_id": slot[1],
                        "n": counts.n,
                    }
                )
                continue
            rows.append(
                MatchedRow(
                    key=key,
                    layer=slot[0],
                    polygon_id=slot[1],
                    c1_item_id=c1_item.item_id,
                    cdse_item_id=cdse_item.item_id,
                    counts=counts,
                    ndvi_c1=row_c1.ndvi_median,
                    ndvi_cdse=row_cdse.ndvi_median,
                    valid_fraction_c1=row_c1.valid_fraction,
                    valid_fraction_cdse=row_cdse.valid_fraction,
                )
            )
    evaluation = evaluate(rows)
    summary = {
        "c1_ledger_items": c1.ledger_items,
        "c1_succeeded": len(c1.items) + len(c1.outside_window),
        "c1_outside_window": len(c1.outside_window),
        "cdse_ledger_items": cdse.ledger_items,
        "cdse_succeeded": len(cdse.items) + len(cdse.outside_window),
        "cdse_outside_window": len(cdse.outside_window),
        "matched_acquisitions": len(matched),
        "c1_only_acquisitions": len(c1_only),
        "cdse_only_acquisitions": len(cdse_only),
        "two_sided_rows": len(two_sided),
        "excluded_valid_fraction": len(excluded_valid_fraction),
        "excluded_min_clear_pixels": len(excluded_min_clear),
        "matched_rows": len(rows),
    }
    return Overlap(
        rows=rows,
        evaluation=evaluation,
        excluded_valid_fraction=excluded_valid_fraction,
        excluded_min_clear=excluded_min_clear,
        c1_only=c1_only,
        cdse_only=cdse_only,
        c1_only_rows=c1_only_rows,
        cdse_only_rows=cdse_only_rows,
        two_sided=two_sided,
        counts=summary,
        c1_only_n_rows={s.item_id: len(c1.rows[s.item_id]) for s in c1_only},
        cdse_only_n_rows={s.item_id: len(cdse.rows[s.item_id]) for s in cdse_only},
        crs={
            "source": {
                side: [f"EPSG:{code}" for code in sorted(codes)]
                for side, codes in observed.items()
            },
            "operation": f"EPSG:{operation_epsg}",
        },
    )


def _one_sided_row(label: str, row: StoredRow) -> dict[str, Any]:
    return {
        "acquisition": label,
        "layer": row.layer,
        "polygon_id": row.polygon_id,
        "item_id": row.item_id,
    }


CSV_COLUMNS: Final = (
    "acquisition",
    "sensed",
    "relative_orbit",
    "tile",
    "layer",
    "polygon_id",
    "c1_item_id",
    "cdse_item_id",
    "a",
    "b",
    "n",
    "agreement",
    "agreement_exact",
    "gap_pp",
    "gap_pp_exact",
    "ndvi_median_c1",
    "ndvi_median_cdse",
    "ndvi_abs_diff",
    "valid_fraction_c1",
    "valid_fraction_cdse",
    "scl6_c1",
    "scl6_cdse",
    "scl6_a",
    "scl6_b",
)


def _display_ndvi(value: float | None) -> float | str:
    if value is None or not math.isfinite(value):
        return ""
    return value


def csv_rows(rows: Sequence[MatchedRow]) -> list[dict[str, Any]]:
    """Return one dict per matched row, sorted by time, tile, orbit, layer, polygon."""
    ordered = sorted(
        rows,
        key=lambda r: (r.key.sensed, r.key.tile, r.key.orbit, r.layer, r.polygon_id),
    )
    out: list[dict[str, Any]] = []
    for row in ordered:
        c1 = exact_ndvi(row.ndvi_c1)
        cdse = exact_ndvi(row.ndvi_cdse)
        diff = "" if c1 is None or cdse is None else float(abs(c1 - cdse))
        out.append(
            {
                "acquisition": acquisition_label(row.key),
                "sensed": row.key.sensed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "relative_orbit": row.key.orbit,
                "tile": row.key.tile,
                "layer": row.layer,
                "polygon_id": row.polygon_id,
                "c1_item_id": row.c1_item_id,
                "cdse_item_id": row.cdse_item_id,
                "a": row.counts.a,
                "b": row.counts.b,
                "n": row.counts.n,
                "agreement": float(row.agreement),
                "agreement_exact": str(row.agreement),
                "gap_pp": float(row.gap_pp),
                "gap_pp_exact": str(row.gap_pp),
                "ndvi_median_c1": _display_ndvi(row.ndvi_c1),
                "ndvi_median_cdse": _display_ndvi(row.ndvi_cdse),
                "ndvi_abs_diff": diff,
                "valid_fraction_c1": row.valid_fraction_c1,
                "valid_fraction_cdse": row.valid_fraction_cdse,
                "scl6_c1": row.counts.scl6_c1,
                "scl6_cdse": row.counts.scl6_cdse,
                "scl6_a": row.counts.scl6_a,
                "scl6_b": row.counts.scl6_b,
            }
        )
    return out


_COMPARISON: Final = {"O1": "at least", "O2": "at least", "O3": "at most"}


def rule_json(result: RuleResult) -> dict[str, Any]:
    """Return a rule as JSON data, with the exact value as a fraction string."""
    return {
        "value": None if result.value is None else float(result.value),
        "exact": None if result.value is None else str(result.value),
        "threshold": float(result.threshold),
        "threshold_exact": str(result.threshold),
        "comparison": _COMPARISON[result.name],
        "holds": result.holds,
        **result.detail,
    }


def floor_json(floor: SampleFloor) -> dict[str, Any]:
    """Return the sample floor as JSON data."""
    return {
        "amendment": AMENDMENT,
        "matched_rows": floor.rows,
        "acquisitions_with_matched_rows": floor.acquisitions,
        "min_matched_rows": MIN_MATCHED_ROWS,
        "min_acquisitions": MIN_MATCHED_ACQUISITIONS,
        "met": floor.met,
        "o1_to_o3": "decision inputs" if floor.met else "reported for context only",
    }


def _rules_json(evaluation: Evaluation) -> dict[str, Any]:
    return {
        "O1": rule_json(evaluation.o1),
        "O2": rule_json(evaluation.o2),
        "O3": rule_json(evaluation.o3),
    }


def _group_json(rows: Sequence[MatchedRow]) -> dict[str, Any]:
    return {"n_rows": len(rows), **_rules_json(evaluate(rows))}


def _grouped(rows: Sequence[MatchedRow], attribute: str) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[MatchedRow]] = {}
    for row in rows:
        groups.setdefault(getattr(row, attribute), []).append(row)
    return {name: _group_json(groups[name]) for name in sorted(groups)}


def _scl6_agreement(rows: Sequence[MatchedRow]) -> dict[str, Any]:
    sum_a_plus_b = sum(r.counts.scl6_a + r.counts.scl6_b for r in rows)
    sum_n = sum(r.counts.n for r in rows)
    pooled = 1 - Fraction(sum_a_plus_b, sum_n) if sum_n else None
    return {
        "value": None if pooled is None else float(pooled),
        "exact": None if pooled is None else str(pooled),
        "sum_scl6_a_plus_b": sum_a_plus_b,
        "sum_n": sum_n,
    }


def _difference_summary(differences: Sequence[Fraction]) -> dict[str, Any]:
    if not differences:
        return {
            "count": 0,
            "median": None,
            "min": None,
            "max": None,
            "median_abs": None,
        }
    return {
        "count": len(differences),
        "median": float(median(differences)),
        "min": float(min(differences)),
        "max": float(max(differences)),
        "median_abs": float(median([abs(d) for d in differences])),
    }


def _valid_fraction_difference(overlap: Overlap) -> dict[str, Any]:
    matched = [
        Fraction(r.valid_fraction_c1) - Fraction(r.valid_fraction_cdse)
        for r in overlap.rows
    ]
    two_sided = [
        Fraction(c1.valid_fraction) - Fraction(cdse.valid_fraction)
        for _key, c1, cdse in overlap.two_sided
    ]
    return {
        "definition": (
            "valid_fraction(c1) - valid_fraction(CDSE), stored observation values"
        ),
        "matched_rows": _difference_summary(matched),
        "two_sided_rows": _difference_summary(two_sided),
    }


def _one_sided_items(
    items: Sequence[SideItem], n_rows: Mapping[str, int]
) -> list[dict[str, Any]]:
    return [
        {
            "acquisition": acquisition_label(s.key),
            "item_id": s.item_id,
            "n_rows": n_rows[s.item_id],
        }
        for s in items
    ]


def report(overlap: Overlap, *, inputs: dict[str, str]) -> dict[str, Any]:
    """Return the JSON report: floor, rules, decision, counts and breakdowns."""
    evaluation = overlap.evaluation
    return {
        "pre_registration": PRE_REGISTRATION,
        "script": SCRIPT_RELPATH,
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "git_commit": capture_environment().git_commit,
        "inputs": inputs,
        "window": {
            "start": WINDOW_START.isoformat(),
            "end": WINDOW_END.isoformat(),
        },
        "crs": overlap.crs,
        "units": {
            "agreement": "fraction",
            "shares": "fraction",
            "gap_pp": "percentage points",
            "ndvi": "unitless",
            "valid_fraction": "fraction",
            "counts": "10 m pixels",
        },
        "counts": overlap.counts,
        "sample_floor": floor_json(evaluation.floor),
        "rules": _rules_json(evaluation),
        "decision": evaluation.decision,
        "reported": {
            "per_layer": _grouped(overlap.rows, "layer"),
            "per_tile": _grouped(overlap.rows, "tile"),
            "scl6_agreement": _scl6_agreement(overlap.rows),
            "valid_fraction_difference": _valid_fraction_difference(overlap),
            "one_sided": {
                "acquisitions": {
                    "c1_only": _one_sided_items(
                        overlap.c1_only, overlap.c1_only_n_rows
                    ),
                    "cdse_only": _one_sided_items(
                        overlap.cdse_only, overlap.cdse_only_n_rows
                    ),
                },
                "rows": {
                    "c1_only": overlap.c1_only_rows,
                    "cdse_only": overlap.cdse_only_rows,
                },
            },
            "excluded_rows": {
                "valid_fraction": overlap.excluded_valid_fraction,
                "min_clear_pixels": overlap.excluded_min_clear,
            },
        },
    }


def write_outputs(
    overlap: Overlap, *, out_csv: Path, out_json: Path, inputs: dict[str, str]
) -> None:
    """Write the CSV and the strict JSON report."""
    text = json.dumps(
        report(overlap, inputs=inputs), indent=2, sort_keys=True, allow_nan=False
    )
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(CSV_COLUMNS))
        writer.writeheader()
        writer.writerows(csv_rows(overlap.rows))
    out_json.write_text(text + "\n", encoding="utf-8")


def load_inputs(config: Path) -> tuple[PipelineConfig, list[AoiPolygon]]:
    """Load the pipeline config and both polygon layers, which must be present."""
    from wetland_change.cli import _load

    cfg, polygons = _load(config)
    layers = {p.layer for p in polygons}
    missing = [layer for layer in ("ramsar", "dea_waterbody") if layer not in layers]
    if missing:
        raise ValueError(
            f"polygon layer(s) {', '.join(missing)} missing; "
            "data/external needs both layers, run scripts/fetch_aoi.py"
        )
    return cfg, polygons


def build_parser() -> argparse.ArgumentParser:
    doc = __doc__ or ""
    parser = argparse.ArgumentParser(description=doc.strip().splitlines()[0])
    parser.add_argument(
        "--c1-root",
        required=True,
        help="local staging root of the Earth Search c1 backfill (not a URL)",
    )
    parser.add_argument(
        "--cdse-root",
        required=True,
        help="local staging root of the CDSE backfill (not a URL)",
    )
    parser.add_argument(
        "--cdse-cache",
        required=True,
        help="CDSE download cache, laid out <item id>/<asset file name>",
    )
    parser.add_argument(
        "--out-csv", type=Path, required=True, help="CSV with one row per matched row"
    )
    parser.add_argument(
        "--out-json",
        type=Path,
        required=True,
        help="JSON with the floor counts, the rules, the decision and the breakdowns",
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
        default=Path("config/cdse-overlap.toml"),
        help="CDSE overlap config (default: %(default)s)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        c1_root = local_root(args.c1_root, option="--c1-root")
        cdse_root = local_root(args.cdse_root, option="--cdse-root")
        cdse_cache = local_root(args.cdse_cache, option="--cdse-cache")
    except ValueError as exc:
        parser.error(str(exc))
    logging.basicConfig(level=logging.INFO)
    cfg, polygons = load_inputs(args.config)
    settings = load_cdse_settings(args.cdse_config)
    result = run(
        c1_root,
        cdse_root,
        cdse_cache,
        cfg=cfg,
        settings=settings,
        polygons=polygons,
        reader=RasterioReader(),
    )
    inputs = {
        "c1_root": str(c1_root),
        "cdse_root": str(cdse_root),
        "cdse_cache": str(cdse_cache),
        "config": str(args.config.resolve()),
        "cdse_config": str(args.cdse_config.resolve()),
    }
    write_outputs(result, out_csv=args.out_csv, out_json=args.out_json, inputs=inputs)
    print(summary_line(result.evaluation))
    return 0


def _show(rule: RuleResult) -> str:
    value = "n/a" if rule.value is None else f"{float(rule.value):.4f}"
    return f"{value} ({'holds' if rule.holds else 'fails'})"


def summary_line(evaluation: Evaluation) -> str:
    """Return the one-line summary: decision, floor counts and O1 to O3."""
    floor = evaluation.floor
    line = (
        f"decision {evaluation.decision}: "
        f"floor {'met' if floor.met else 'not met'}, "
        f"{floor.rows} matched rows from {floor.acquisitions} acquisitions "
        f"(floor {MIN_MATCHED_ROWS} from {MIN_MATCHED_ACQUISITIONS}); "
        f"O1 {_show(evaluation.o1)}, O2 {_show(evaluation.o2)}, "
        f"O3 {_show(evaluation.o3)}"
    )
    return line if floor.met else f"{line}, for context only"


if __name__ == "__main__":
    raise SystemExit(main())
