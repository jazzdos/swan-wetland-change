"""Run the 2026-12-04 NDVI check on the c1 and CDSE overlap roots and pair the rows.

The st-4048 gap check found 12418 of 26972 compared CDSE 2022 NDVI rows (46
percent) outside 0.05 of DEA NBART. This script runs that same check, with the
same SCL-clear pixels, DEA NBART item selection and tolerance, on two staging
roots that hold the same acquisitions: Earth Search Collection 1 and CDSE
baseline 05.10. It pairs the rows of the two roots by acquisition and
polygon_id and reports the share outside tolerance on each side. The values are
reported and nothing is decided: no decision rule exists for them.

The check code is docs/research/2026-12-04-cdse-gap-checks.py. Its file name
starts with digits, so it is loaded by path, and only after its sha256 matches
GAP_SCRIPT_SHA256. A changed file is refused, so the check cannot drift under a
reported result. The committed NDVI table of the gap run is pinned the same way
by GAP_NDVI_CSV_SHA256 and is only read for a by-month and by-layer breakdown.

Only identifier and NDVI fields are read from the staged observation rows:
item_id, polygon_id, aoi_layer, tile, datetime and ndvi_median. No other stored
column is read, so no water area, wet share or coverage value enters the report.

Window: acquisitions sensed from 2022-12-01 to 2023-02-28 (WINDOW_START and
WINDOW_END, the window of config/cdse-overlap.toml). The gap months 2022-01 to
2022-11 lie outside it, so this comparison says nothing about them directly.

Units: NDVI is unitless, shares are fractions between 0 and 1, difference_pp is
percentage points of CDSE minus c1, and n_compared counts 10 m pixels. The
operation CRS is EPSG:32750.

Run, from the repository root, after CDSE_S3_ACCESS_KEY and CDSE_S3_SECRET_KEY
are set in the environment:

    uv run python -I docs/research/2026-12-07-cdse-c1-ndvi-pairs.py \\
        --c1-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-c1 \\
        --cdse-root /Users/jarrodbaker/Documents/swan-wetland-change-data/staging/overlap-cdse \\
        --cdse-cache scratch/cdse-cache \\
        --out-csv docs/research/<run date>-cdse-c1-ndvi-pairs.csv \\
        --out-json docs/research/<run date>-cdse-c1-ndvi-pairs.json \\
        --download

Exit codes: 0 outputs written; 1 --download without keys, before any network
call; 2 argument or root error; 3 eodata refused access, outputs still written.

Each product folder this run downloads is deleted after its scene, and a folder
that existed before the run is never deleted. An acquisition held by one root
only is listed in the JSON and is never checked, read or fetched. This script
is not run in the story that adds it.
"""  # noqa: E501

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
import json
import logging
import sys
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from types import ModuleType
from typing import Any, Final, Protocol

import pandas as pd
import pyarrow.parquet as pq

from wetland_change.aoi import AoiPolygon, union_bbox_4326
from wetland_change.catalogue.item import parse_item
from wetland_change.config import PipelineConfig
from wetland_change.ledger import latest_entries, read_ledger
from wetland_change.outputs.geoparquet import observation_paths
from wetland_change.raster.read import RasterioReader, RasterReader
from wetland_change.runtime import capture_environment
from wetland_change.sources.cdse.download import (
    CdseCredentialsError,
    DownloadRecord,
    credentials_from_env,
)
from wetland_change.sources.cdse.scope import AcquisitionKey, c1_key, cdse_key
from wetland_change.sources.cdse.settings import CdseSettings, load_cdse_settings
from wetland_change.store import OutputStore
from wetland_change.verify.wo import dea_reader

logger = logging.getLogger(__name__)

SCRIPT_RELPATH: Final = "docs/research/2026-12-07-cdse-c1-ndvi-pairs.py"
REPO: Final = Path(__file__).resolve().parents[2]
GAP_SCRIPT_RELPATH: Final = "docs/research/2026-12-04-cdse-gap-checks.py"
GAP_SCRIPT: Final = Path(__file__).resolve().parent / "2026-12-04-cdse-gap-checks.py"
GAP_SCRIPT_SHA256: Final = (
    "1507263c6dda52268108013369697efe2697f56ac48d460ae16f14198b0f6099"
)
GAP_MODULE_NAME: Final = "research_cdse_gap_checks_for_ndvi_pairs"
GAP_NDVI_CSV_RELPATH: Final = "docs/research/2026-12-05-cdse-gap-checks-ndvi.csv"
GAP_NDVI_CSV_SHA256: Final = (
    "159ca41e91e30ab69d603f76b921a5374e01d4199567ec630e8746439c234870"
)
WINDOW_START: Final = datetime(2022, 12, 1, tzinfo=UTC)
WINDOW_END: Final = datetime(2023, 2, 28, 23, 59, 59, tzinfo=UTC)
GAP_MONTHS: Final = (
    "2022-01",
    "2022-02",
    "2022-03",
    "2022-04",
    "2022-05",
    "2022-06",
    "2022-07",
    "2022-08",
    "2022-09",
    "2022-10",
    "2022-11",
)
STAGED_COLUMNS: Final = (
    "item_id",
    "polygon_id",
    "aoi_layer",
    "tile",
    "datetime",
    "ndvi_median",
)
NO_STORED_ROW: Final = "no stored row for this polygon on this side"
NO_CHECK_RESULT: Final = "no check result for this polygon on this side"
PRE_REGISTRATION: Final = "none: values reported without a decision rule (st-e700)"


def file_sha256(path: Path) -> str:
    """Return the hex sha256 of the file's bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_gap_checks(
    path: Path = GAP_SCRIPT, *, sha256: str = GAP_SCRIPT_SHA256
) -> ModuleType:
    """Load the 2026-12-04 gap script by path after checking its sha256.

    Args:
        path: The gap script file.
        sha256: The expected hex digest of the file.

    Raises:
        ValueError: The file's digest differs from `sha256`.
    """
    actual = file_sha256(path)
    if actual != sha256:
        raise ValueError(
            f"{path}: sha256 is {actual}, expected {sha256}; the gap script "
            "changed, so its check is not the one this report names"
        )
    spec = importlib.util.spec_from_file_location(GAP_MODULE_NAME, path)
    if spec is None or spec.loader is None:
        raise ValueError(f"{path}: cannot be loaded as a module")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # needed before exec so dataclasses resolve
    spec.loader.exec_module(module)
    return module


gap = load_gap_checks()


def sensed_text(key: AcquisitionKey) -> str:
    """Return the sensing time of the key as UTC text, 2022-12-27T02:13:41Z."""
    return key.sensed.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def acquisition_label(key: AcquisitionKey) -> str:
    """Return the key as text, for example 2022-12-27T02:13:41Z R060 T50HMK."""
    return f"{sensed_text(key)} R{key.orbit:03d} T{key.tile}"


def in_window(key: AcquisitionKey) -> bool:
    """Whether the acquisition was sensed inside the comparison window."""
    return WINDOW_START <= key.sensed <= WINDOW_END


def _utc(value: Any) -> pd.Timestamp:
    stamp = pd.Timestamp(value)
    if stamp.tzinfo is None:
        return stamp.tz_localize("UTC")
    return stamp.tz_convert("UTC")


def source_epsgs(item: dict[str, Any]) -> tuple[int, ...]:
    """The EPSG codes of the item's assets and its own properties, sorted."""
    codes = set(gap.item_epsgs(item))
    properties = item.get("properties", {})
    epsg = properties.get("proj:epsg")
    if isinstance(epsg, int) and not isinstance(epsg, bool):
        codes.add(epsg)
    code = properties.get("proj:code")
    if isinstance(code, str) and code.upper().startswith("EPSG:"):
        suffix = code.split(":", 1)[1]
        if suffix.isdigit():
            codes.add(int(suffix))
    return tuple(sorted(codes))


def read_staged_observations(
    store: OutputStore, item_ids: Collection[str]
) -> pd.DataFrame:
    """Read only STAGED_COLUMNS of the stored rows of the given items."""
    wanted = set(item_ids)
    frames = [
        pq.read_table(
            BytesIO(store.read_bytes(path)), columns=list(STAGED_COLUMNS)
        ).to_pandas()
        for path in observation_paths(store)
    ]
    if not frames:
        return pd.DataFrame(columns=list(STAGED_COLUMNS))
    observations = pd.concat(frames, ignore_index=True)
    kept = observations[observations["item_id"].isin(wanted)]
    return kept[list(STAGED_COLUMNS)].reset_index(drop=True)


@dataclass(frozen=True)
class Side:
    """The succeeded items of one staging root, keyed by acquisition.

    `succeeded` counts every succeeded ledger item, including those outside the
    window, whose ids are in `outside_window`. `scenes` holds gap.StagedScene
    objects of the in-window items only.
    """

    name: str
    succeeded: int
    scenes: dict[AcquisitionKey, Any]
    outside_window: list[str]
    source_epsgs: tuple[int, ...]


def _stored_row(record: Any) -> Any:
    ndvi = None if pd.isna(record.ndvi_median) else float(record.ndvi_median)
    nan = float("nan")
    return gap.StoredRow(
        layer=str(record.aoi_layer),
        polygon_id=str(record.polygon_id),
        item_id=str(record.item_id),
        tile=str(record.tile),
        datetime=_utc(record.datetime),
        # Never read: the NDVI check does not use these three fields.
        scene_coverage=nan,
        valid_fraction=nan,
        water_ha_index=nan,
        ndvi_median=ndvi,
    )


def read_side(
    root: Path,
    *,
    name: str,
    collection: str,
    key_of: Callable[[dict[str, Any]], AcquisitionKey],
) -> Side:
    """Read the succeeded ledger items of a staging root and their stored rows.

    Args:
        root: The local staging root.
        name: The side's name, c1 or cdse, for the report.
        collection: The collection every succeeded ledger entry must hold.
        key_of: Builds the acquisition key from a source item.

    Raises:
        ValueError: A ledger entry has another collection or no source item, an
            item has no key, two in-window items share a key, or an item has two
            rows for one polygon.
    """
    store = OutputStore(str(root))
    latest = latest_entries(read_ledger(store))
    if latest.empty:
        return Side(name, 0, {}, [], ())
    succeeded = latest[latest["status"] == "succeeded"].sort_values("item_id")
    keyed: dict[AcquisitionKey, tuple[str, pd.Timestamp, dict[str, Any]]] = {}
    outside_window: list[str] = []
    for entry in succeeded.itertuples(index=False):
        item_id = str(entry.item_id)
        if entry.collection != collection:
            raise ValueError(
                f"root {root}: item {item_id} has collection {entry.collection!r}, "
                f"expected {collection!r}; the root may be wrong"
            )
        if pd.isna(entry.source_item):
            raise ValueError(f"root {root}: item {item_id} has no source_item")
        item = json.loads(entry.source_item)
        try:
            key = key_of(item)
        except ValueError as err:
            raise ValueError(
                f"root {root}: item {item_id} has no acquisition key: {err}"
            ) from err
        if not in_window(key):
            outside_window.append(item_id)
            continue
        if key in keyed:
            raise ValueError(
                f"root {root}: acquisition {acquisition_label(key)} is held by "
                f"two items, {keyed[key][0]} and {item_id}"
            )
        keyed[key] = (item_id, _utc(entry.datetime), item)
    key_by_item_id = {item_id: key for key, (item_id, _, _) in keyed.items()}
    observations = read_staged_observations(store, key_by_item_id)
    rows: dict[str, dict[str, Any]] = {item_id: {} for item_id in key_by_item_id}
    for record in observations.itertuples(index=False):
        item_id = str(record.item_id)
        row = _stored_row(record)
        if row.polygon_id in rows[item_id]:
            raise ValueError(
                f"root {root}: item {item_id} has two rows for polygon {row.polygon_id}"
            )
        rows[item_id][row.polygon_id] = row
    scenes = {
        key: gap.StagedScene(
            item_id=item_id,
            datetime=stamp,
            item=item,
            tile=key.tile,
            rows=sorted(rows[item_id].values(), key=lambda r: (r.layer, r.polygon_id)),
            source_epsgs=source_epsgs(item),
        )
        for key, (item_id, stamp, item) in keyed.items()
    }
    epsgs = sorted({code for scene in scenes.values() for code in scene.source_epsgs})
    return Side(name, len(succeeded), scenes, sorted(outside_window), tuple(epsgs))


def match_acquisitions(
    c1: Side, cdse: Side
) -> tuple[list[AcquisitionKey], list[AcquisitionKey], list[AcquisitionKey]]:
    """Return the acquisitions on both sides, on c1 only and on CDSE only."""
    c1_keys = set(c1.scenes)
    cdse_keys = set(cdse.scenes)
    return (
        sorted(c1_keys & cdse_keys),
        sorted(c1_keys - cdse_keys),
        sorted(cdse_keys - c1_keys),
    )


class NdviResult(Protocol):
    """What pairing reads from the NDVI check result of one polygon."""

    @property
    def polygon_id(self) -> str: ...

    @property
    def layer(self) -> str: ...

    @property
    def value_reference(self) -> float | None: ...

    @property
    def difference(self) -> float | None: ...

    @property
    def within_tolerance(self) -> bool | None: ...

    @property
    def skip_reason(self) -> str: ...

    @property
    def dea_item(self) -> str | None: ...

    @property
    def dea_maturity(self) -> str | None: ...

    @property
    def n_compared(self) -> int | None: ...


@dataclass(frozen=True)
class SideValue:
    """One side's stored NDVI and check result for one polygon.

    stored_ndvi and ndvi_dea are unitless NDVI medians, abs_difference their
    absolute difference, and n_compared counts 10 m pixels. within_tolerance is
    None when the check skipped the row or the side holds no stored row.
    """

    item_id: str
    stored_ndvi: float | None
    ndvi_dea: float | None
    abs_difference: float | None
    within_tolerance: bool | None
    skip_reason: str
    dea_item: str | None
    dea_maturity: str | None
    n_compared: int | None


@dataclass(frozen=True)
class PairedRow:
    """One polygon of one acquisition with the c1 and CDSE values side by side."""

    key: AcquisitionKey
    layer: str
    polygon_id: str
    c1: SideValue
    cdse: SideValue

    @property
    def tile(self) -> str:
        return self.key.tile


def _results_by_polygon(
    results: Sequence[NdviResult], scene: Any, name: str
) -> dict[str, NdviResult]:
    stored = {row.polygon_id for row in scene.rows}
    indexed: dict[str, NdviResult] = {}
    for result in results:
        if result.polygon_id not in stored:
            raise ValueError(
                f"{name} item {scene.item_id}: a check result for polygon "
                f"{result.polygon_id} has no stored row"
            )
        if result.polygon_id in indexed:
            raise ValueError(
                f"{name} item {scene.item_id}: two check results for polygon "
                f"{result.polygon_id}"
            )
        indexed[result.polygon_id] = result
    return indexed


def _side_value(scene: Any, stored: Any | None, result: NdviResult | None) -> SideValue:
    if stored is None:
        return SideValue(
            item_id=scene.item_id,
            stored_ndvi=None,
            ndvi_dea=None,
            abs_difference=None,
            within_tolerance=None,
            skip_reason=NO_STORED_ROW,
            dea_item=None,
            dea_maturity=None,
            n_compared=None,
        )
    if result is None:
        return SideValue(
            item_id=scene.item_id,
            stored_ndvi=stored.ndvi_median,
            ndvi_dea=None,
            abs_difference=None,
            within_tolerance=None,
            skip_reason=NO_CHECK_RESULT,
            dea_item=None,
            dea_maturity=None,
            n_compared=None,
        )
    return SideValue(
        item_id=scene.item_id,
        stored_ndvi=stored.ndvi_median,
        ndvi_dea=result.value_reference,
        abs_difference=result.difference,
        within_tolerance=result.within_tolerance,
        skip_reason=result.skip_reason,
        dea_item=result.dea_item,
        dea_maturity=result.dea_maturity,
        n_compared=result.n_compared,
    )


def pair_rows(
    key: AcquisitionKey,
    c1_scene: Any,
    cdse_scene: Any,
    c1_results: Sequence[NdviResult],
    cdse_results: Sequence[NdviResult],
) -> list[PairedRow]:
    """Pair the rows of one acquisition by polygon_id, sorted by layer then id.

    A polygon stored on one side only is paired with a NO_STORED_ROW side. A
    side's stored NDVI is carried even when the check skipped that row.

    Raises:
        ValueError: A result has no stored row, a polygon has two results on
            one side, or the sides disagree on a polygon's layer.
    """
    c1_stored = {row.polygon_id: row for row in c1_scene.rows}
    cdse_stored = {row.polygon_id: row for row in cdse_scene.rows}
    c1_by_polygon = _results_by_polygon(c1_results, c1_scene, "c1")
    cdse_by_polygon = _results_by_polygon(cdse_results, cdse_scene, "cdse")
    paired: list[PairedRow] = []
    for polygon_id in sorted(c1_stored.keys() | cdse_stored.keys()):
        c1_row = c1_stored.get(polygon_id)
        cdse_row = cdse_stored.get(polygon_id)
        present = [row for row in (c1_row, cdse_row) if row is not None]
        layers = sorted({row.layer for row in present})
        if len(layers) > 1:
            raise ValueError(
                f"{acquisition_label(key)}: polygon {polygon_id} is in layers "
                f"{layers} across the two sides"
            )
        layer: str = present[0].layer
        paired.append(
            PairedRow(
                key=key,
                layer=layer,
                polygon_id=polygon_id,
                c1=_side_value(c1_scene, c1_row, c1_by_polygon.get(polygon_id)),
                cdse=_side_value(cdse_scene, cdse_row, cdse_by_polygon.get(polygon_id)),
            )
        )
    return sorted(paired, key=lambda row: (row.layer, row.polygon_id))


def sort_pairs(rows: Iterable[PairedRow]) -> list[PairedRow]:
    """Sort by acquisition time, tile, orbit, layer and polygon_id."""
    return sorted(
        rows,
        key=lambda row: (
            row.key.sensed,
            row.key.tile,
            row.key.orbit,
            row.layer,
            row.polygon_id,
        ),
    )


def both_sides(rows: Iterable[PairedRow]) -> list[PairedRow]:
    """The rows scored on both sides, whether within tolerance or outside."""
    return [
        row
        for row in rows
        if row.c1.within_tolerance is not None and row.cdse.within_tolerance is not None
    ]


def both_stored_count(rows: Iterable[PairedRow]) -> int:
    """The number of rows stored on both sides, scored or skipped."""
    return sum(
        1
        for row in rows
        if row.c1.skip_reason != NO_STORED_ROW and row.cdse.skip_reason != NO_STORED_ROW
    )


def paired_counts(rows: Iterable[PairedRow]) -> dict[str, Any]:
    """Outside-tolerance counts and shares over the rows scored on both sides.

    Shares are fractions of the scored rows. difference_pp is the CDSE share
    minus the c1 share in percentage points. Both are None for no rows.
    """
    scored = both_sides(rows)
    total = len(scored)
    outside_both = sum(
        1
        for row in scored
        if row.c1.within_tolerance is False and row.cdse.within_tolerance is False
    )
    outside_cdse_only = sum(
        1
        for row in scored
        if row.c1.within_tolerance is True and row.cdse.within_tolerance is False
    )
    outside_c1_only = sum(
        1
        for row in scored
        if row.c1.within_tolerance is False and row.cdse.within_tolerance is True
    )
    c1_outside = outside_both + outside_c1_only
    cdse_outside = outside_both + outside_cdse_only
    return {
        "rows": total,
        "c1_outside": c1_outside,
        "cdse_outside": cdse_outside,
        "c1_outside_share": c1_outside / total if total else None,
        "cdse_outside_share": cdse_outside / total if total else None,
        "difference_pp": 100 * (cdse_outside - c1_outside) / total if total else None,
        "outside_both": outside_both,
        "outside_cdse_only": outside_cdse_only,
        "outside_c1_only": outside_c1_only,
        "outside_neither": total - outside_both - outside_cdse_only - outside_c1_only,
        "dea_item_differs": sum(
            1 for row in scored if row.c1.dea_item != row.cdse.dea_item
        ),
    }


def grouped_counts(
    rows: Iterable[PairedRow], key: Callable[[PairedRow], str]
) -> dict[str, dict[str, Any]]:
    """paired_counts per group, where `key` names a row's group, sorted by name."""
    groups: dict[str, list[PairedRow]] = {}
    for row in rows:
        groups.setdefault(key(row), []).append(row)
    return {name: paired_counts(groups[name]) for name in sorted(groups)}


def read_gap_ndvi_csv(path: Path, *, sha256: str = GAP_NDVI_CSV_SHA256) -> str:
    """Return the text of the committed gap NDVI CSV after checking its sha256.

    Raises:
        ValueError: The file's digest differs from `sha256`.
    """
    data = path.read_bytes()
    actual = hashlib.sha256(data).hexdigest()
    if actual != sha256:
        raise ValueError(f"{path}: sha256 is {actual}, expected {sha256}")
    return data.decode("utf-8")


@dataclass
class _Tally:
    within: int = 0
    outside: int = 0
    skipped: int = 0

    def counts(self) -> dict[str, Any]:
        compared = self.within + self.outside
        return {
            "rows": compared + self.skipped,
            "compared": compared,
            "within_tolerance": self.within,
            "outside_tolerance": self.outside,
            "skipped": self.skipped,
            "outside_share": self.outside / compared if compared else None,
        }


def gap_csv_breakdown(text: str) -> dict[str, Any]:
    """Count the gap NDVI rows in total, by month and by layer.

    Only within_tolerance, layer and the month of pass_datetime are read. A row
    with an empty within_tolerance counts as skipped.

    Raises:
        ValueError: A within_tolerance is not true, false or empty.
    """
    total = _Tally()
    by_month: dict[str, _Tally] = {}
    by_layer: dict[str, _Tally] = {}
    for record in csv.DictReader(io.StringIO(text, newline="")):
        month = record["pass_datetime"][:7]
        tallies = (
            total,
            by_month.setdefault(month, _Tally()),
            by_layer.setdefault(record["layer"], _Tally()),
        )
        outcome = record["within_tolerance"]
        for tally in tallies:
            if outcome == "true":
                tally.within += 1
            elif outcome == "false":
                tally.outside += 1
            elif outcome == "":
                tally.skipped += 1
            else:
                raise ValueError(f"within_tolerance is {outcome!r}, not true or false")
    return {
        "total": total.counts(),
        "by_month": {name: by_month[name].counts() for name in sorted(by_month)},
        "by_layer": {name: by_layer[name].counts() for name in sorted(by_layer)},
    }


def window_months() -> list[str]:
    """The YYYY-MM months the window touches, in order."""
    months: list[str] = []
    year, month = WINDOW_START.year, WINDOW_START.month
    while (year, month) <= (WINDOW_END.year, WINDOW_END.month):
        months.append(f"{year:04d}-{month:02d}")
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def months_not_covered() -> list[str]:
    """The gap months the window does not touch."""
    covered = set(window_months())
    return [month for month in GAP_MONTHS if month not in covered]


def c1_scene_rows(
    staged: Any,
    by_id: dict[str, AoiPolygon],
    bbox_4326: tuple[float, float, float, float],
    *,
    cfg: PipelineConfig,
    reader: RasterReader,
    nbart_reader_factory: Callable[[], RasterReader],
) -> list[Any]:
    """Check the stored NDVI of one c1 scene against DEA NBART, row by row.

    This follows gap._ndvi_scene_rows from the scene build onward, with the same
    steps, order and skip reasons, without the CDSE cache or any download. The
    scene is built from the Earth Search item that the root's ledger holds, and
    its pixels are read from the item's COGs.

    Raises:
        ValueError: A staged row has no polygon in `by_id`.
    """

    def skip_all(reason: str) -> list[Any]:
        return [gap._ndvi_skip(staged, row, reason) for row in staged.rows]

    try:
        scene = parse_item(
            staged.item,
            collection=cfg.stac.collection,
            required_assets=cfg.stac.required_assets,
        )
    except Exception as err:  # noqa: BLE001  # any build fault skips the scene
        logger.warning("scene %s not built: %r", staged.item_id, err)
        return skip_all(f"scene build error: {type(err).__name__}")
    scaling_reason = gap._scaling_failure(scene, reader)
    if scaling_reason:
        return skip_all(scaling_reason)
    try:
        nbart = gap.ndvi_verify.find_nbart_item(scene, bbox_4326)
    except Exception as err:  # noqa: BLE001  # a lookup fault skips the scene
        logger.warning("DEA lookup for %s failed: %r", staged.item_id, err)
        return skip_all(f"find_nbart_item error: {type(err).__name__}")
    if nbart is None:
        return skip_all(gap.NO_DEA_ITEM)
    try:
        grid = reader.open_grid(scene.bands["green"].href)
    except Exception as err:  # noqa: BLE001  # an unreadable scene is skipped
        logger.warning("grid of %s not read: %r", staged.item_id, err)
        return skip_all(f"scene grid error: {type(err).__name__}")
    context = gap._SceneContext(
        scene=scene,
        reader=reader,
        grid=grid,
        nbart=nbart,
        nbart_reader=nbart_reader_factory(),
        cfg=cfg,
    )
    rows: list[Any] = []
    for row in staged.rows:
        polygon = by_id.get(row.polygon_id)
        if polygon is None:
            raise ValueError(
                f"item {staged.item_id}: no polygon {row.polygon_id} in the AOI"
            )
        rows.append(gap._score_row(context, staged, row, polygon))
    return rows


@dataclass
class DownloadCounts:
    """What the downloader returned: verified products, files and bytes."""

    verified: int = 0
    files: int = 0
    bytes: int = 0


def counting_fetcher(
    fetch: Callable[[dict[str, Any], Path], object], counts: DownloadCounts
) -> Callable[[dict[str, Any], Path], object]:
    """Wrap a product fetcher so it counts the records the downloader returns.

    A product counts as verified when it returned records and every one is a
    DownloadRecord with verified True. A fetcher that raises is not counted and
    its exception propagates unchanged.
    """

    def counted(item: dict[str, Any], cache: Path) -> object:
        records = fetch(item, cache)
        if isinstance(records, list):
            counts.files += len(records)
            counts.bytes += sum(
                record.size for record in records if isinstance(record, DownloadRecord)
            )
            if records and all(
                isinstance(record, DownloadRecord) and record.verified
                for record in records
            ):
                counts.verified += 1
        return records

    return counted


@dataclass(frozen=True)
class PairResult:
    """Everything one run found, before it is written."""

    rows: list[PairedRow]
    c1: Side
    cdse: Side
    matched: list[AcquisitionKey]
    c1_only: list[AcquisitionKey]
    cdse_only: list[AcquisitionKey]
    c1_results: list[Any]
    cdse_results: list[Any]
    tally: Any
    downloads: DownloadCounts
    download_enabled: bool


class RootError(ValueError):
    """A root is refused: shared, inside the output store, or rejected by read_side."""


def _refuse_shared_or_store_roots(
    c1_root: Path, cdse_root: Path, cfg: PipelineConfig
) -> None:
    c1_path = c1_root.resolve()
    cdse_path = cdse_root.resolve()
    if c1_path == cdse_path:
        raise RootError(f"the c1 and CDSE roots are the same path: {c1_path}")
    store = Path(cfg.output.root).resolve()
    for name, path in (("c1", c1_path), ("cdse", cdse_path)):
        if path == store or store in path.parents:
            raise RootError(
                f"the {name} root {path} is, or is inside, the output store "
                f"{store}; the output store is never read"
            )


def run(
    c1_root: Path,
    cdse_root: Path,
    cache: Path,
    *,
    cfg: PipelineConfig,
    settings: CdseSettings,
    polygons: Sequence[AoiPolygon],
    reader: RasterReader,
    nbart_reader_factory: Callable[[], RasterReader] = dea_reader,
    fetch_product: Callable[[dict[str, Any], Path], object] | None = None,
) -> PairResult:
    """Run the NDVI check on both roots and pair the rows by acquisition.

    The c1 side reads Earth Search COGs. The CDSE side uses the cache and, when
    `fetch_product` is given, downloads an uncached product and deletes it after
    its scene. Only acquisitions held by both roots are checked.

    Raises:
        RootError: The roots are the same path, or one is, or is inside, the
            configured output store, or a root's contents are refused by
            read_side.
    """
    _refuse_shared_or_store_roots(c1_root, cdse_root, cfg)
    try:
        c1 = read_side(
            c1_root, name="c1", collection=cfg.stac.collection, key_of=c1_key
        )
        cdse = read_side(
            cdse_root, name="cdse", collection=settings.collection, key_of=cdse_key
        )
    except RootError:
        raise
    except ValueError as err:
        raise RootError(str(err)) from err
    matched, c1_only, cdse_only = match_acquisitions(c1, cdse)
    by_id = {p.polygon_id: p for p in polygons}
    bbox = union_bbox_4326(list(polygons))
    tally = gap.RunTally()
    counts = DownloadCounts()
    fetch = None if fetch_product is None else counting_fetcher(fetch_product, counts)
    rows: list[PairedRow] = []
    c1_results: list[Any] = []
    cdse_results: list[Any] = []
    for key in matched:
        c1_rows = c1_scene_rows(
            c1.scenes[key],
            by_id,
            bbox,
            cfg=cfg,
            reader=reader,
            nbart_reader_factory=nbart_reader_factory,
        )
        cdse_rows = gap._ndvi_scene_rows(
            cdse.scenes[key],
            by_id,
            bbox,
            cfg=cfg,
            settings=settings,
            cache=cache,
            reader=reader,
            nbart_reader_factory=nbart_reader_factory,
            fetch_product=fetch,
            keep_downloads=False,
            tally=tally,
        )
        c1_results.extend(c1_rows)
        cdse_results.extend(cdse_rows)
        rows.extend(
            pair_rows(key, c1.scenes[key], cdse.scenes[key], c1_rows, cdse_rows)
        )
    return PairResult(
        rows=sort_pairs(rows),
        c1=c1,
        cdse=cdse,
        matched=matched,
        c1_only=c1_only,
        cdse_only=cdse_only,
        c1_results=c1_results,
        cdse_results=cdse_results,
        tally=tally,
        downloads=counts,
        download_enabled=fetch_product is not None,
    )


PAIR_COLUMNS: Final = (
    "acquisition",
    "sensed",
    "relative_orbit",
    "tile",
    "layer",
    "polygon_id",
    "c1_item_id",
    "cdse_item_id",
    "ndvi_median_c1",
    "ndvi_dea_c1",
    "abs_difference_c1",
    "within_tolerance_c1",
    "skip_reason_c1",
    "dea_item_c1",
    "dea_maturity_c1",
    "n_compared_c1",
    "ndvi_median_cdse",
    "ndvi_dea_cdse",
    "abs_difference_cdse",
    "within_tolerance_cdse",
    "skip_reason_cdse",
    "dea_item_cdse",
    "dea_maturity_cdse",
    "n_compared_cdse",
)


def _side_cells(side: SideValue) -> list[object]:
    return [
        side.stored_ndvi,
        side.ndvi_dea,
        side.abs_difference,
        side.within_tolerance,
        side.skip_reason,
        side.dea_item,
        side.dea_maturity,
        side.n_compared,
    ]


def pairs_csv_text(rows: Iterable[PairedRow]) -> str:
    """The paired rows as CSV text with PAIR_COLUMNS as the header."""
    text: str = gap._csv_text(
        PAIR_COLUMNS,
        (
            [
                acquisition_label(row.key),
                sensed_text(row.key),
                row.key.orbit,
                row.key.tile,
                row.layer,
                row.polygon_id,
                row.c1.item_id,
                row.cdse.item_id,
                *_side_cells(row.c1),
                *_side_cells(row.cdse),
            ]
            for row in rows
        ),
    )
    return text


def _items(side: Side, keys: Iterable[AcquisitionKey]) -> list[dict[str, str]]:
    return [
        {"acquisition": acquisition_label(key), "item_id": side.scenes[key].item_id}
        for key in keys
    ]


def _side_report(results: Sequence[Any]) -> dict[str, Any]:
    return {
        "total": gap.count_rows(results),
        "per_tile": gap.summarise(results, key=lambda r: r.tile),
        "per_layer": gap.summarise(results, key=lambda r: r.layer),
    }


def report(
    result: PairResult,
    *,
    cfg: PipelineConfig,
    settings: CdseSettings,
    inputs: dict[str, Any],
    outputs: dict[str, str],
    gap_breakdown: dict[str, Any],
    started_at: str,
    finished_at: str,
) -> dict[str, Any]:
    """The JSON document: provenance, tolerances, counts and the breakdowns."""
    tally = result.tally
    return {
        "script": SCRIPT_RELPATH,
        "script_sha256": file_sha256(Path(__file__)),
        "git_commit": capture_environment().git_commit,
        "gap_script": GAP_SCRIPT_RELPATH,
        "gap_script_sha256": GAP_SCRIPT_SHA256,
        "pre_registration": PRE_REGISTRATION,
        "started_at": started_at,
        "finished_at": finished_at,
        "tolerance": {
            "ndvi_median_tolerance": gap.MEDIAN_TOLERANCE,
            "min_clear_pixels": cfg.verify.min_clear_pixels,
        },
        "window": {
            "start": WINDOW_START.isoformat(),
            "end": WINDOW_END.isoformat(),
            "months": window_months(),
        },
        "crs": {
            "operation": f"EPSG:{cfg.aoi.operation_epsg}",
            "source": {
                "c1": [f"EPSG:{code}" for code in result.c1.source_epsgs],
                "cdse": [f"EPSG:{code}" for code in result.cdse.source_epsgs],
            },
        },
        "units": {
            "ndvi": "unitless",
            "abs_difference": "unitless",
            "outside_share": "fraction",
            "difference_pp": "percentage points, CDSE share minus c1 share",
            "n_compared": "10 m pixels",
        },
        "inputs": inputs,
        "outputs": outputs,
        "acquisitions": {
            "c1_succeeded": result.c1.succeeded,
            "cdse_succeeded": result.cdse.succeeded,
            "c1_in_window": len(result.c1.scenes),
            "cdse_in_window": len(result.cdse.scenes),
            "c1_outside_window": len(result.c1.outside_window),
            "cdse_outside_window": len(result.cdse.outside_window),
            "matched": len(result.matched),
            "c1_only": _items(result.c1, result.c1_only),
            "cdse_only": _items(result.cdse, result.cdse_only),
        },
        "downloads": {
            "enabled": result.download_enabled,
            "downloaded": tally.downloaded,
            "verified": result.downloads.verified,
            "files": result.downloads.files,
            "bytes": result.downloads.bytes,
            "deleted": tally.deleted,
            "refused": tally.refused,
        },
        "sides": {
            "c1": _side_report(result.c1_results),
            "cdse": _side_report(result.cdse_results),
        },
        "both_sides": {
            "both_stored_rows": both_stored_count(result.rows),
            "total": paired_counts(result.rows),
            "per_layer": grouped_counts(result.rows, key=lambda r: r.layer),
            "per_tile": grouped_counts(result.rows, key=lambda r: r.tile),
        },
        "gap_2022": {
            "csv": GAP_NDVI_CSV_RELPATH,
            "csv_sha256": GAP_NDVI_CSV_SHA256,
            **gap_breakdown,
            "months_not_covered": months_not_covered(),
        },
    }


def write_outputs(
    result: PairResult, *, out_csv: Path, out_json: Path, document: dict[str, Any]
) -> None:
    """Write the paired CSV and the JSON; a fault while building either writes none."""
    json_text = json.dumps(document, indent=2, sort_keys=True, allow_nan=False)
    csv_text = pairs_csv_text(result.rows)
    for path in (out_csv, out_json):
        path.parent.mkdir(parents=True, exist_ok=True)
    out_csv.write_text(csv_text, encoding="utf-8")
    out_json.write_text(json_text + "\n", encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    """The command line of the script."""
    doc = __doc__ or ""
    parser = argparse.ArgumentParser(
        description=doc.strip().splitlines()[0],
        epilog=(
            "Exit codes: 0 outputs written; 1 --download without "
            "CDSE_S3_ACCESS_KEY and CDSE_S3_SECRET_KEY, before any network call; "
            "2 argument or root error; 3 eodata refused access (outputs still "
            "written)."
        ),
    )
    parser.add_argument(
        "--c1-root",
        required=True,
        help="local staging root of the Earth Search c1 overlap run (not a URL)",
    )
    parser.add_argument(
        "--cdse-root",
        required=True,
        help="local staging root of the CDSE overlap run (not a URL)",
    )
    parser.add_argument(
        "--out-csv", type=Path, required=True, help="paired rows, one per polygon"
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
            "fetch uncached CDSE products and delete each after its scene; "
            "needs CDSE_S3_ACCESS_KEY and CDSE_S3_SECRET_KEY"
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
        default=Path("config/cdse-overlap.toml"),
        help="CDSE overlap config (default: %(default)s)",
    )
    parser.add_argument(
        "--gap-ndvi-csv",
        type=Path,
        default=REPO / GAP_NDVI_CSV_RELPATH,
        help="committed NDVI table of the 2026-12-05 gap run (default: %(default)s)",
    )
    return parser


def _share(count: int, total: int) -> str:
    return f"{100 * count / total:.1f}%" if total else "n/a"


def summary_line(result: PairResult) -> str:
    """One line with the paired counts and the download tally."""
    counts = paired_counts(result.rows)
    total = counts["rows"]
    difference = counts["difference_pp"]
    difference_text = "n/a" if difference is None else f"{difference:.1f}"
    tally = result.tally
    return (
        f"both sides: {total} rows compared; "
        f"c1 outside {counts['c1_outside']} "
        f"({_share(counts['c1_outside'], total)}), "
        f"cdse outside {counts['cdse_outside']} "
        f"({_share(counts['cdse_outside'], total)}), "
        f"difference {difference_text} pp; "
        f"outside both {counts['outside_both']}, "
        f"cdse only {counts['outside_cdse_only']}, "
        f"c1 only {counts['outside_c1_only']}, "
        f"neither {counts['outside_neither']}; "
        f"downloaded {tally.downloaded}, verified {result.downloads.verified}, "
        f"deleted {tally.deleted}"
        f"{'; eodata refused access' if tally.refused else ''}"
    )


def main(argv: Sequence[str] | None = None) -> int:
    """Run the check on both roots, write the CSV and JSON, return the exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        c1_root = gap.local_root(args.c1_root, option="--c1-root")
        cdse_root = gap.local_root(args.cdse_root, option="--cdse-root")
        cache_arg = (
            None
            if args.cdse_cache is None
            else gap.local_root(args.cdse_cache, option="--cdse-cache")
        )
    except ValueError as err:
        parser.error(str(err))
    started_at = datetime.now(UTC).isoformat()
    logging.basicConfig(level=logging.INFO)
    credentials = None
    if args.download:
        try:
            credentials = credentials_from_env()
        except CdseCredentialsError as err:
            print(err, file=sys.stderr)
            return 1
    cfg, polygons = gap.load_inputs(args.config)
    settings = load_cdse_settings(args.cdse_config)
    cache = settings.cache_dir if cache_arg is None else cache_arg
    gap_breakdown = gap_csv_breakdown(read_gap_ndvi_csv(args.gap_ndvi_csv))
    fetch = None if credentials is None else gap.make_fetcher(settings, credentials)
    try:
        result = run(
            c1_root,
            cdse_root,
            cache,
            cfg=cfg,
            settings=settings,
            polygons=polygons,
            reader=RasterioReader(),
            nbart_reader_factory=dea_reader,
            fetch_product=fetch,
        )
    except RootError as err:
        parser.error(str(err))
    finished_at = datetime.now(UTC).isoformat()
    inputs = {
        "c1_root": str(c1_root),
        "cdse_root": str(cdse_root),
        "cdse_cache": str(cache.resolve()),
        "config": str(args.config.resolve()),
        "cdse_config": str(args.cdse_config.resolve()),
        "config_sha256": file_sha256(args.config),
        "cdse_config_sha256": file_sha256(args.cdse_config),
        "gap_ndvi_csv": str(args.gap_ndvi_csv.resolve()),
    }
    outputs = {"csv": str(args.out_csv), "json": str(args.out_json)}
    document = report(
        result,
        cfg=cfg,
        settings=settings,
        inputs=inputs,
        outputs=outputs,
        gap_breakdown=gap_breakdown,
        started_at=started_at,
        finished_at=finished_at,
    )
    write_outputs(
        result, out_csv=args.out_csv, out_json=args.out_json, document=document
    )
    print(summary_line(result))
    return 3 if result.tally.refused else 0


if __name__ == "__main__":
    raise SystemExit(main())
