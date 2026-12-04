"""Confirmatory sample for a ramsar-21 water-setting override (st-b6bf).

The authority is the LEARNINGS.md section "Pre-registered hypotheses (st-b6bf,
2026-11-14)". The candidates, the window, the minimum sample, the rules R1 to
R6 and the reproduction gate are fixed there and in the constants below; they
are not changed after results are seen.

Usage (two commands; the path argument may continue on the next line):

    uv run python docs/research/2026-11-12-ramsar-21-confirm.py status --ramsar
    /Users/jarrodbaker/Documents/swan-wetland-change-data/aoi/dbca_010_ramsar_sites.geojson

    uv run python docs/research/2026-11-12-ramsar-21-confirm.py decide --ramsar <same>
    --last-status <saved status stdout> [--out CSV] [--report TXT]

--ramsar is only read.

Both modes first run the reproduction gate: the seven seen rows are read at
MNDWI above -0.10 and compared with their recorded n and gap_pp. A seen row
without a DEA WO item is listed and left out. Any other failing row stops the
run before a confirmatory item is read.

status reads the confirmatory items that `discover` returns for 2026-11-12 to
2026-12-31 in date order and stops probing after the closing date. For each
item it reads the WO lookup, the two grids, and the green, nir, swir16 and SCL
assets and the WO raster, never red, and computes only the count n. It
computes no index, wet share, agreement or gap for a confirmatory item, prints
each item with its row status and drop reason, the rows and dates so far and
whether the sample has closed, and writes no file.

decide refuses, with exit code 4 and the status text, until the sample has
closed and today is at least the closing date plus 2 days. When allowed, it
re-reads every row with `read_stack`, requires n to equal the status probe,
counts all eight settings (the global -0.10, the six candidates and scl6),
applies R1 to R6, and writes the CSV and the TXT report only at the end. A
network failure or any other exception exits non-zero with nothing written.

Exit codes: 0 for a completed status or decision run, 3 when the reproduction
gate failed, 4 when the decision run was refused. Any exception exits non-zero
with a traceback and nothing written.

Reads are anonymous public reads of Earth Search and DEA only; no credential
is used. CRS: the scene and the WO source grids must both be EPSG:32750, and
the operation CRS is EPSG:32750. Units: reflectance and indices are unitless,
gap_pp is in percentage points, and agreement and wet shares are fractions of
10 m pixels. The CSV and the report are deterministic apart from the decision
run date line.

Readings chosen where the section's wording could be taken two ways:

- The gate tolerance is inclusive: a seen row reproduces when its gap_pp
  differs from the recorded value by 0.01 pp or less, compared as exact
  fractions of the stored floats.
- A seen row that is missing from `discover`, was rejected by it, has no
  window, has a WO grid that differs or has too few pixels fails the gate. Only
  the absence of a WO item leaves a seen row out.
- The sample closes at the end of its closing date, so a date is closed only
  when today is later than it. Every row of the closing date counts, and the
  rows counted at a date are all rows on or before it. Items on later dates are
  listed as acquired after the close and are not read.
- A close without the minimum is the end of 2026-12-31, holding every row.
- The earliest decision run is the closing date plus two days, which is the
  second UTC day after it.
- Every comparison of R2 to R6 and of the selection is exact, on Fractions
  built from integer counts. Selection compares (mean absolute gap, threshold),
  so a tie goes to the lower threshold.
- R1 counts distinct confirmatory item ids as rows and distinct pass dates as
  dates. When no confirmatory row exists, R1 is reported with zero rows and
  R2 to R6 are reported as not evaluated.
- The seen rows handed to `decide` are the ones that passed the gate. A seen
  row left out of the gate is absent, so it neither pools into R6 nor is
  listed as failing.
- agreement_min and the R6 pooling use the seen rows given plus the
  confirmatory rows, both at the candidate being evaluated.
- The acquisition date of a scene is its UTC date. The seen items are the
  `discover` results for 2026-09-12 to 2026-11-11 whose ids are in SEEN_ITEMS.
- The config is checked against the constants before any read; a difference
  stops the run, and overrides in the config are ignored.
- A confirmatory item that `discover` rejected is listed with its reason and
  the date in its id. The decision run probes rows without pixels first, then
  re-probes each row with pixels and stops if n differs from the first probe.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from fractions import Fraction
from pathlib import Path
from typing import Final, Literal, NamedTuple, Protocol

import numpy as np
from shapely.geometry.base import BaseGeometry

from wetland_change.aoi import AoiPolygon, load_ramsar, union_bbox_4326
from wetland_change.catalogue.item import SceneItem
from wetland_change.catalogue.search import discover, open_client
from wetland_change.config import PipelineConfig, WaterSetting, load_config
from wetland_change.mask import clear_mask, upsample_2x
from wetland_change.pipeline import SceneGridError
from wetland_change.raster.read import (
    BandStack,
    RasterioReader,
    RasterReader,
    read_stack,
)
from wetland_change.raster.scaling import (
    check_band_scaling,
    parse_product_metadata,
    to_reflectance,
)
from wetland_change.stats import rasterise, water_pixels
from wetland_change.verify.wo import (
    WO_EXCLUDE,
    WO_WET,
    WoLookup,
    dea_reader,
    find_wo_href,
)
from wetland_change.windows import Grid, PlannedWindow, plan_window

logger = logging.getLogger(__name__)

HERE: Final = Path(__file__).resolve().parent
REPO: Final = HERE.parents[1]
POLYGON: Final = "ramsar-21"
COLLECTION: Final = "sentinel-2-c1-l2a"
OPERATION_EPSG: Final = 32750
CLOUD_COVER_MAX: Final = 20.0
GLOBAL_THRESHOLD: Final = -0.10
GLOBAL_AGREEMENT_MIN: Final = 0.91
CANDIDATE_THRESHOLDS: Final = (-0.05, 0.0, 0.05, 0.10, 0.15, 0.20)
WINDOW_START: Final = datetime(2026, 11, 12, 0, 0, 0, tzinfo=UTC)
WINDOW_END: Final = datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC)
SEEN_RANGE_START: Final = datetime(2026, 9, 12, 0, 0, 0, tzinfo=UTC)
SEEN_RANGE_END: Final = datetime(2026, 11, 11, 23, 59, 59, tzinfo=UTC)
SEEN_ITEMS: Final = (
    "S2B_T50HLJ_20260912T022111_L2A",
    "S2C_T50HLJ_20260917T022244_L2A",
    "S2B_T50HLJ_20261002T021907_L2A",
    "S2B_T50HLJ_20261012T021555_L2A",
    "S2C_T50HLJ_20261027T022351_L2A",
    "S2A_T50HLJ_20261029T021516_L2A",
    "S2B_T50HLJ_20261111T022009_L2A",
)
SEEN_GAP_CSV: Final = HERE / "2026-11-05-wet-area-gap.csv"
SEEN_REPRO_JSON: Final = HERE / "2026-11-12-issue-2-repro-20261111.json"
SEEN_REPRO_ITEM: Final = "S2B_T50HLJ_20261111T022009_L2A"
SEEN_CLAUSE_START: Final = date(2026, 9, 12)
SEEN_CLAUSE_END: Final = date(2026, 10, 29)
GATE_TOLERANCE_PP: Final = Fraction(1, 100)
MIN_CLEAR_PIXELS: Final = 100
MIN_ROWS: Final = 6
MIN_DATES: Final = 3
DECISION_DELAY_DAYS: Final = 2
LIMIT_PP: Final = Fraction(5)
MIN_POOLED_GAIN: Final = Fraction(1, 200)
MIN_WIN_SHARE: Final = Fraction(2, 3)
MAX_MEAN_SIGNED_PP: Final = Fraction(2)
AGREEMENT_MARGIN: Final = Fraction(2, 100)
AGREEMENT_MIN_FLOOR: Final = Fraction(91, 100)
RULES: Final = ("R1", "R2", "R3", "R4", "R5", "R6")
DEFAULT_OUT: Final = HERE / "2026-11-12-ramsar-21-confirm.csv"
DEFAULT_REPORT: Final = HERE / "2026-11-12-ramsar-21-confirm.txt"

ITEM_DATE_PATTERN: Final = re.compile(r"_(\d{4})(\d{2})(\d{2})T\d{6}_")
WATER_CHECK_NAME: Final = "water_vs_dea_s2_wo"
ITEM_LINE_PREFIX: Final = "item "
CLOSING_DATE_PREFIX: Final = "closing date: "
NO_CLOSING_DATE: Final = "none"
STATUS_TITLE: Final = "ramsar-21 sample status (LEARNINGS.md st-b6bf pre-registration)"
GATE_HEADING: Final = "== Reproduction gate: seen rows at MNDWI above -0.10 =="
ITEMS_HEADING: Final = "== Confirmatory items acquired 2026-11-12 to 2026-12-31 =="
GATE_FAILED_LINE: Final = (
    "confirmatory items: not read because the reproduction gate failed"
)


@dataclass(frozen=True, slots=True)
class Setting:
    """One water setting: MNDWI above a threshold, or SCL class 6.

    Args:
        method: "mndwi" or "scl6".
        threshold: The MNDWI threshold. None exactly when method is "scl6".
    """

    method: Literal["mndwi", "scl6"]
    threshold: float | None

    def __post_init__(self) -> None:
        if self.method == "scl6" and self.threshold is not None:
            raise ValueError(
                f"Setting: method 'scl6' takes no threshold, got {self.threshold}"
            )
        if self.method == "mndwi" and self.threshold is None:
            raise ValueError("Setting: method 'mndwi' needs a threshold, got None")

    @property
    def label(self) -> str:
        """Signed two-decimal threshold for mndwi, or "scl6"."""
        if self.threshold is None:
            return "scl6"
        return f"{self.threshold:+.2f}"

    def water_setting(self) -> WaterSetting:
        """The pipeline's WaterSetting for this setting at the global floor."""
        return WaterSetting(
            method=self.method,
            threshold=self.threshold,
            agreement_min=GLOBAL_AGREEMENT_MIN,
        )


GLOBAL_SETTING: Final = Setting("mndwi", GLOBAL_THRESHOLD)
CANDIDATE_SETTINGS: Final = tuple(
    Setting("mndwi", threshold) for threshold in CANDIDATE_THRESHOLDS
)
SCL6_SETTING: Final = Setting("scl6", None)
ALL_SETTINGS: Final = (GLOBAL_SETTING, *CANDIDATE_SETTINGS, SCL6_SETTING)


def setting_from_label(label: str) -> Setting:
    """Look a setting up by its label.

    Args:
        label: A label such as "-0.10", "+0.05" or "scl6".

    Returns:
        The matching entry of ALL_SETTINGS.

    Raises:
        ValueError: If no setting has that label.
    """
    for setting in ALL_SETTINGS:
        if setting.label == label:
            return setting
    raise ValueError(f"setting_from_label: unknown setting label {label!r}")


class Role(StrEnum):
    """Whether a row was seen before the pre-registration or is confirmatory."""

    SEEN = "seen"
    CONFIRMATORY = "confirmatory"


@dataclass(frozen=True, slots=True, kw_only=True)
class Counts:
    """Pixel counts of one setting against WO over the mutually clear pixels.

    Args:
        n_mutually_clear: Pixels that are clear in the scene and in WO.
        a_pipeline_only: The setting calls wet and WO calls dry.
        b_wo_only: The setting calls dry and WO calls wet.
        pipeline_wet: Wet pixels of the setting among the mutually clear ones.
        wo_wet: Wet pixels of WO among the mutually clear ones.
    """

    n_mutually_clear: int
    a_pipeline_only: int
    b_wo_only: int
    pipeline_wet: int
    wo_wet: int

    def __post_init__(self) -> None:
        n_mutually_clear = self.n_mutually_clear
        if n_mutually_clear < 1:
            raise ValueError(
                f"Counts: n_mutually_clear must be at least 1, got {n_mutually_clear}"
            )
        named = (
            ("a_pipeline_only", self.a_pipeline_only),
            ("b_wo_only", self.b_wo_only),
            ("pipeline_wet", self.pipeline_wet),
            ("wo_wet", self.wo_wet),
        )
        for name, value in named:
            if not 0 <= value <= n_mutually_clear:
                raise ValueError(
                    f"Counts: {name} {value} is outside 0 to "
                    f"n_mutually_clear {n_mutually_clear}"
                )
        if self.a_pipeline_only > self.pipeline_wet:
            raise ValueError(
                f"Counts: a_pipeline_only {self.a_pipeline_only} exceeds "
                f"pipeline_wet {self.pipeline_wet}"
            )
        if self.b_wo_only > self.wo_wet:
            raise ValueError(
                f"Counts: b_wo_only {self.b_wo_only} exceeds wo_wet {self.wo_wet}"
            )
        if self.pipeline_wet - self.wo_wet != self.a_pipeline_only - self.b_wo_only:
            raise ValueError(
                f"Counts: pipeline_wet {self.pipeline_wet} minus wo_wet "
                f"{self.wo_wet} differs from a_pipeline_only "
                f"{self.a_pipeline_only} minus b_wo_only {self.b_wo_only}"
            )

    @property
    def gap_pp(self) -> Fraction:
        """Wet-area gap in percentage points, 100 * (a - b) / n."""
        return Fraction(
            100 * (self.a_pipeline_only - self.b_wo_only), self.n_mutually_clear
        )

    @property
    def agreement(self) -> Fraction:
        """One minus the share of mutually clear pixels that disagree."""
        disagreeing = self.a_pipeline_only + self.b_wo_only
        return 1 - Fraction(disagreeing, self.n_mutually_clear)


@dataclass(frozen=True, slots=True, kw_only=True)
class SettingRow:
    """One scene-tile at one setting, with the sources it was read from.

    Args:
        role: Seen or confirmatory.
        item_id: Earth Search item id.
        pass_date: UTC acquisition date.
        tile: Sentinel-2 tile.
        setting: The water setting scored.
        wo_href: The DEA WO water asset used.
        scene_epsg: Source CRS of the scene grid.
        wo_epsg: Source CRS of the WO grid.
        counts: Pixel counts against WO.
    """

    role: Role
    item_id: str
    pass_date: date
    tile: str
    setting: Setting
    wo_href: str
    scene_epsg: int
    wo_epsg: int
    counts: Counts

    @property
    def gap_pp(self) -> Fraction:
        """Wet-area gap in percentage points."""
        return self.counts.gap_pp

    @property
    def agreement(self) -> Fraction:
        """Agreement with WO."""
        return self.counts.agreement


def date_from_item_id(item_id: str) -> date | None:
    """Parse the acquisition date from a Sentinel-2 item id.

    Args:
        item_id: An id such as S2B_T50HLJ_20261111T022009_L2A.

    Returns:
        The date, or None when the id has no `_YYYYMMDDTHHMMSS_` part or the
        digits are not a calendar date.
    """
    match = ITEM_DATE_PATTERN.search(item_id)
    if match is None:
        return None
    year, month, day = (int(group) for group in match.groups())
    try:
        return date(year, month, day)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True, kw_only=True)
class RecordedSeen:
    """A seen row's recorded n and gap at the global setting.

    Args:
        item_id: Earth Search item id.
        pass_date: UTC acquisition date.
        n_mutually_clear: Recorded mutually clear pixel count.
        gap_pp: Recorded wet-area gap in percentage points, as stored.
        source: Name of the file the record came from.
    """

    item_id: str
    pass_date: date
    n_mutually_clear: int
    gap_pp: float
    source: str


def _add_record(found: dict[str, RecordedSeen], record: RecordedSeen) -> None:
    if record.item_id not in SEEN_ITEMS:
        raise ValueError(
            f"load_recorded_seen: {record.source} holds a {POLYGON} global-setting "
            f"row for {record.item_id}, which is not a seen item"
        )
    if record.item_id in found:
        raise ValueError(
            f"load_recorded_seen: {POLYGON} item {record.item_id} appears twice "
            f"({found[record.item_id].source} and {record.source})"
        )
    found[record.item_id] = record


def _records_from_csv(gap_csv: Path) -> list[RecordedSeen]:
    with gap_csv.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return [
        RecordedSeen(
            item_id=row["item_id"],
            pass_date=date.fromisoformat(row["pass_date"]),
            n_mutually_clear=int(row["n_mutually_clear"]),
            gap_pp=float(row["gap_pp"]),
            source=gap_csv.name,
        )
        for row in rows
        if row["polygon_id"] == POLYGON
        and row["method"] == "mndwi"
        and float(row["threshold"]) == GLOBAL_THRESHOLD
    ]


def _records_from_json(repro_json: Path) -> list[RecordedSeen]:
    document = json.loads(repro_json.read_text(encoding="utf-8"))
    records = []
    for check in document["checks"]:
        if check.get("name") != WATER_CHECK_NAME:
            continue
        detail = check["detail"]
        if detail.get("polygon_id") != POLYGON or detail.get("item") != SEEN_REPRO_ITEM:
            continue
        pass_date = date_from_item_id(SEEN_REPRO_ITEM)
        if pass_date is None:
            raise ValueError(
                f"load_recorded_seen: no date in item id {SEEN_REPRO_ITEM!r}"
            )
        records.append(
            RecordedSeen(
                item_id=SEEN_REPRO_ITEM,
                pass_date=pass_date,
                n_mutually_clear=int(detail["n_mutually_clear"]),
                gap_pp=float(detail["wet_area_diff_pp"]),
                source=repro_json.name,
            )
        )
    return records


def load_recorded_seen(
    *, gap_csv: Path = SEEN_GAP_CSV, repro_json: Path = SEEN_REPRO_JSON
) -> tuple[RecordedSeen, ...]:
    """Read the recorded n and gap of the seen rows at the global setting.

    Args:
        gap_csv: The wet-area gap CSV holding the first six seen rows.
        repro_json: The reproduction JSON holding the 2026-11-11 row.

    Returns:
        One record per SEEN_ITEMS id, in SEEN_ITEMS order.

    Raises:
        ValueError: If a seen id is missing or appears twice, or a ramsar-21
            global-setting row carries an id outside SEEN_ITEMS.
    """
    found: dict[str, RecordedSeen] = {}
    for record in (*_records_from_csv(gap_csv), *_records_from_json(repro_json)):
        _add_record(found, record)
    for item_id in SEEN_ITEMS:
        if item_id not in found:
            raise ValueError(
                f"load_recorded_seen: no recorded {POLYGON} row for seen item "
                f"{item_id} in {gap_csv.name} or {repro_json.name}"
            )
    return tuple(found[item_id] for item_id in SEEN_ITEMS)


class GateStatus(StrEnum):
    """Outcome of one seen row in the reproduction gate."""

    REPRODUCED = "reproduced"
    LEFT_OUT = "left out"
    FAILED = "failed"


@dataclass(frozen=True, slots=True, kw_only=True)
class GateRow:
    """One seen row's result in the reproduction gate.

    Args:
        recorded: The recorded values the row was compared with.
        status: Reproduced, left out or failed.
        reason: Empty when reproduced.
        counts: The measured counts, None unless the row was measured.
    """

    recorded: RecordedSeen
    status: GateStatus
    reason: str
    counts: Counts | None


def compare_seen(recorded: RecordedSeen, counts: Counts) -> GateRow:
    """Compare a measured seen row with its recorded values.

    Args:
        recorded: The recorded n and gap.
        counts: The counts measured at the global setting.

    Returns:
        A REPRODUCED row when n is equal and the gap is within
        GATE_TOLERANCE_PP of the recorded value, otherwise a FAILED row whose
        reason names the measured and recorded values.
    """
    if counts.n_mutually_clear != recorded.n_mutually_clear:
        reason = (
            f"n_mutually_clear {counts.n_mutually_clear} differs from recorded "
            f"{recorded.n_mutually_clear}"
        )
        return GateRow(
            recorded=recorded, status=GateStatus.FAILED, reason=reason, counts=counts
        )
    recorded_gap = Fraction(recorded.gap_pp)
    if abs(counts.gap_pp - recorded_gap) > GATE_TOLERANCE_PP:
        reason = (
            f"gap_pp {float(counts.gap_pp):+.4f} differs from recorded "
            f"{float(recorded_gap):+.4f} by more than 0.01 pp"
        )
        return GateRow(
            recorded=recorded, status=GateStatus.FAILED, reason=reason, counts=counts
        )
    return GateRow(
        recorded=recorded, status=GateStatus.REPRODUCED, reason="", counts=counts
    )


def gate_left_out(recorded: RecordedSeen, reason: str) -> GateRow:
    """A seen row left out of the gate, for example because DEA has no WO item."""
    return GateRow(
        recorded=recorded, status=GateStatus.LEFT_OUT, reason=reason, counts=None
    )


def gate_failed(recorded: RecordedSeen, reason: str) -> GateRow:
    """A seen row that failed the gate without measured counts."""
    return GateRow(
        recorded=recorded, status=GateStatus.FAILED, reason=reason, counts=None
    )


@dataclass(frozen=True, slots=True)
class GateResult:
    """The reproduction gate over the seen rows.

    Args:
        rows: One entry per seen item.
    """

    rows: tuple[GateRow, ...]

    @property
    def passed(self) -> bool:
        """True when no row failed. A left-out row does not fail the gate."""
        return all(row.status is not GateStatus.FAILED for row in self.rows)

    @property
    def reproduced_ids(self) -> tuple[str, ...]:
        """Item ids of the reproduced rows, in row order."""
        return tuple(
            row.recorded.item_id
            for row in self.rows
            if row.status is GateStatus.REPRODUCED
        )


class DropReason(StrEnum):
    """Why a confirmatory item is listed and is not a row."""

    REJECTED = "rejected by discover"
    NO_WINDOW = "no window for ramsar-21"
    NO_WO_ITEM = "no WO item"
    GRID_DIFFERS = "grid differs"
    TOO_FEW = "fewer than 100 mutually clear pixels"
    AFTER_CLOSE = "acquired after the close"


@dataclass(frozen=True, slots=True, kw_only=True)
class SampleEntry:
    """One item of the confirmatory sample, a row or a dropped item.

    Args:
        item_id: Earth Search item id.
        pass_date: UTC acquisition date, None when it is not known.
        tile: Sentinel-2 tile, None when it is not known.
        drop_reason: None when the item is a row.
        detail: Extra text such as discover's rejection message.
    """

    item_id: str
    pass_date: date | None
    tile: str | None
    drop_reason: DropReason | None
    detail: str = ""

    @property
    def status_text(self) -> str:
        """ "row", or the drop reason with its detail."""
        if self.drop_reason is None:
            return "row"
        text = f"dropped: {self.drop_reason.value}"
        if self.detail:
            return f"{text}: {self.detail}"
        return text


@dataclass(frozen=True, slots=True)
class SampleClose:
    """When the sample closes.

    Args:
        close_date: The UTC date at whose end the sample closes.
        minimum_met: True when the close is the first date meeting the minimum
            sample, False when it is the window end.
    """

    close_date: date
    minimum_met: bool


def find_close(row_dates: Sequence[date]) -> date | None:
    """Find the first date at which the minimum sample is held.

    Args:
        row_dates: One acquisition date per row, in any order.

    Returns:
        The first date d, in ascending order, at which the rows dated on or
        before d number at least MIN_ROWS on at least MIN_DATES distinct dates,
        or None. Every row of a date counts.
    """
    rows_per_date = Counter(row_dates)
    rows_so_far = 0
    for distinct_dates, close_date in enumerate(sorted(rows_per_date), start=1):
        rows_so_far += rows_per_date[close_date]
        if rows_so_far >= MIN_ROWS and distinct_dates >= MIN_DATES:
            return close_date
    return None


def sample_close(row_dates: Sequence[date]) -> SampleClose:
    """The close of the sample for the given row dates.

    Args:
        row_dates: One acquisition date per row, in any order.

    Returns:
        The first date meeting the minimum, otherwise the end of the window,
        where the sample holds every row.
    """
    found = find_close(row_dates)
    if found is None:
        return SampleClose(WINDOW_END.date(), False)
    return SampleClose(found, True)


def is_closed(close: SampleClose, today: date) -> bool:
    """True once the closing date has ended, that is when today is after it."""
    return today > close.close_date


def earliest_decision_date(close: SampleClose) -> date:
    """The first UTC date on which the decision run may start."""
    return close.close_date + timedelta(days=DECISION_DELAY_DAYS)


def decision_allowed(close: SampleClose, today: date) -> bool:
    """True when the sample has closed and the decision delay has passed."""
    return is_closed(close, today) and today >= earliest_decision_date(close)


def _gate_line(row: GateRow) -> str:
    recorded = row.recorded
    prefix = f"gate {recorded.item_id} {recorded.pass_date.isoformat()}"
    if row.status is not GateStatus.REPRODUCED:
        return f"{prefix} {row.status.value}: {row.reason}"
    if row.counts is None:
        raise ValueError(
            f"format_status: reproduced gate row {recorded.item_id} has no counts"
        )
    return (
        f"{prefix} reproduced: n_mutually_clear {row.counts.n_mutually_clear} "
        f"(recorded {recorded.n_mutually_clear}), "
        f"gap_pp {float(row.counts.gap_pp):+.4f} "
        f"(recorded {recorded.gap_pp:+.4f})"
    )


def _item_line(entry: SampleEntry) -> str:
    date_text = "-" if entry.pass_date is None else entry.pass_date.isoformat()
    return f"{ITEM_LINE_PREFIX}{entry.item_id} {date_text} {entry.status_text}"


def _closing_lines(close: SampleClose, today: date) -> list[str]:
    closed = is_closed(close, today)
    allowed = decision_allowed(close, today)
    if close.minimum_met:
        closing = f"{close.close_date.isoformat()} (minimum met)"
    elif closed:
        closing = f"{close.close_date.isoformat()} (window end)"
    else:
        closing = NO_CLOSING_DATE
    earliest = (
        NO_CLOSING_DATE
        if closing == NO_CLOSING_DATE
        else earliest_decision_date(close).isoformat()
    )
    return [
        f"closed: {'yes' if closed else 'no'}",
        f"{CLOSING_DATE_PREFIX}{closing}",
        f"earliest decision run: {earliest}",
        f"decision run allowed today: {'yes' if allowed else 'no'}",
    ]


def format_status(
    *,
    gate: GateResult,
    entries: Sequence[SampleEntry] | None,
    close: SampleClose | None,
    today: date,
) -> str:
    """Format the status-mode text.

    Args:
        gate: The reproduction gate result.
        entries: Every confirmatory item in print order, or None when the gate
            failed and no confirmatory item was read.
        close: The sample close, needed when entries are given.
        today: The UTC date of the run.

    Returns:
        The status text, each line ending in a newline. Item lines carry no
        count, share, gap or agreement.

    Raises:
        ValueError: If entries are given without a close.
    """
    lines = [
        STATUS_TITLE,
        f"today (UTC): {today.isoformat()}",
        "",
        GATE_HEADING,
        *(_gate_line(row) for row in gate.rows),
        f"gate: {'pass' if gate.passed else 'fail'}",
    ]
    if entries is None:
        lines.append(GATE_FAILED_LINE)
        return "\n".join(lines) + "\n"
    if close is None:
        raise ValueError("format_status: entries were given without a sample close")
    rows = [entry for entry in entries if entry.drop_reason is None]
    row_dates = {entry.pass_date for entry in rows if entry.pass_date is not None}
    lines += [
        "",
        ITEMS_HEADING,
        *(_item_line(entry) for entry in entries),
        f"rows: {len(rows)} on {len(row_dates)} dates "
        f"(need at least {MIN_ROWS} on at least {MIN_DATES} dates)",
        *_closing_lines(close, today),
    ]
    return "\n".join(lines) + "\n"


@dataclass(frozen=True, slots=True)
class StatusSnapshot:
    """The parts of a status text that a later run is compared with.

    Args:
        items: Item id to the text after the id on its item line.
        closing_date: The closing date text, or "none".
    """

    items: dict[str, str]
    closing_date: str


def parse_status(text: str) -> StatusSnapshot:
    """Read the item lines and the closing date from a status text.

    Args:
        text: Output of `format_status`.

    Returns:
        The snapshot. Text without item or closing-date lines gives no items
        and the closing date "none".
    """
    items: dict[str, str] = {}
    closing_date = NO_CLOSING_DATE
    for line in text.splitlines():
        if line.startswith(ITEM_LINE_PREFIX):
            _, item_id, remainder = line.split(" ", 2)
            items[item_id] = remainder
        elif line.startswith(CLOSING_DATE_PREFIX):
            closing_date = line.removeprefix(CLOSING_DATE_PREFIX).split(" ")[0]
    return StatusSnapshot(items=items, closing_date=closing_date)


def compare_status(
    previous: StatusSnapshot, current: StatusSnapshot
) -> tuple[str, ...]:
    """Describe how a later status differs from an earlier one.

    Args:
        previous: The earlier snapshot.
        current: The later snapshot.

    Returns:
        A closing-date line first when the dates differ, then one line per
        added, removed or changed item, sorted by item id. Identical snapshots
        give an empty tuple.
    """
    lines: list[str] = []
    if previous.closing_date != current.closing_date:
        lines.append(
            f"{CLOSING_DATE_PREFIX}{previous.closing_date} -> {current.closing_date}"
        )
    for item_id in sorted(previous.items.keys() | current.items.keys()):
        before = previous.items.get(item_id)
        after = current.items.get(item_id)
        if before is None and after is not None:
            lines.append(f"added {item_id}: {after}")
        elif before is not None and after is None:
            lines.append(f"removed {item_id}: {before}")
        elif before != after:
            lines.append(f"changed {item_id}: {before} -> {after}")
    return tuple(lines)


def rows_at(rows: Iterable[SettingRow], setting: Setting) -> list[SettingRow]:
    """The rows scored at one setting, matched by label, in input order."""
    return [row for row in rows if row.setting.label == setting.label]


def pooled_agreement(rows: Sequence[SettingRow]) -> Fraction:
    """One minus summed disagreement over summed mutually clear pixels.

    Raises:
        ValueError: If rows is empty.
    """
    if not rows:
        raise ValueError("pooled_agreement: no rows to pool")
    disagreeing = sum(row.counts.a_pipeline_only + row.counts.b_wo_only for row in rows)
    pixels = sum(row.counts.n_mutually_clear for row in rows)
    return 1 - Fraction(disagreeing, pixels)


def mean_abs_gap_pp(rows: Sequence[SettingRow]) -> Fraction:
    """Exact mean of the absolute gap_pp over the rows.

    Raises:
        ValueError: If rows is empty.
    """
    if not rows:
        raise ValueError("mean_abs_gap_pp: no rows to average")
    return sum((abs(row.gap_pp) for row in rows), Fraction(0)) / len(rows)


def mean_signed_gap_pp(rows: Sequence[SettingRow]) -> Fraction:
    """Exact mean of the signed gap_pp over the rows.

    Raises:
        ValueError: If rows is empty.
    """
    if not rows:
        raise ValueError("mean_signed_gap_pp: no rows to average")
    return sum((row.gap_pp for row in rows), Fraction(0)) / len(rows)


def agreement_floor(disagreeing: int, pixels: int) -> Fraction:
    """Floor to 0.01 of (agreement - AGREEMENT_MARGIN), the ADR 0005 convention.

    Args:
        disagreeing: Summed a plus b over the pooled rows.
        pixels: Summed mutually clear pixels over the pooled rows.

    Returns:
        The exact floor, a multiple of 1/100.
    """
    value = 1 - Fraction(disagreeing, pixels) - AGREEMENT_MARGIN
    return Fraction(math.floor(value * 100), 100)


def _mndwi_threshold(setting: Setting) -> float:
    if setting.threshold is None:
        raise ValueError(f"mndwi_threshold: setting {setting.label} has no threshold")
    return setting.threshold


def _setting_index(setting: Setting) -> int:
    for index, known in enumerate(ALL_SETTINGS):
        if known.label == setting.label:
            return index
    raise ValueError(f"setting_index: unknown setting label {setting.label!r}")


def _check_row_identity(row: SettingRow, *, expected_role: Role) -> None:
    where = f"item {row.item_id} setting {row.setting.label}"
    if row.role is not expected_role:
        raise ValueError(
            f"check_rows: {where} has role {row.role.value}, expected "
            f"{expected_role.value}"
        )
    if expected_role is Role.SEEN:
        if row.item_id not in SEEN_ITEMS:
            raise ValueError(f"check_rows: {where} is a seen row but not a seen item")
        return
    if row.item_id in SEEN_ITEMS:
        raise ValueError(f"check_rows: {where} is a confirmatory row but a seen item")
    first_day, last_day = WINDOW_START.date(), WINDOW_END.date()
    if not first_day <= row.pass_date <= last_day:
        raise ValueError(
            f"check_rows: {where} is dated {row.pass_date.isoformat()}, outside "
            f"{first_day.isoformat()} to {last_day.isoformat()}"
        )


def _check_item_settings(rows: Iterable[SettingRow]) -> None:
    by_item: dict[str, list[SettingRow]] = {}
    for row in rows:
        by_item.setdefault(row.item_id, []).append(row)
    known_labels = [setting.label for setting in ALL_SETTINGS]
    for item_id, own in by_item.items():
        labels = [row.setting.label for row in own]
        for label in labels:
            if label not in known_labels:
                raise ValueError(
                    f"check_rows: item {item_id} has unknown setting {label!r}"
                )
        for label in known_labels:
            found = labels.count(label)
            if found != 1:
                raise ValueError(
                    f"check_rows: item {item_id} setting {label} has {found} rows, "
                    "expected 1"
                )
        pixel_counts = sorted({row.counts.n_mutually_clear for row in own})
        if len(pixel_counts) != 1:
            raise ValueError(
                f"check_rows: item {item_id} has differing n_mutually_clear "
                f"values {pixel_counts}"
            )


def check_rows(
    confirm_rows: Iterable[SettingRow], seen_rows: Iterable[SettingRow]
) -> None:
    """Check that the rows are the sample the pre-registration describes.

    Args:
        confirm_rows: The confirmatory rows, every setting of every item.
        seen_rows: The seen rows that passed the gate.

    Raises:
        ValueError: Naming the item and setting, if a row has the wrong role, a
            confirmatory item is a seen item or is dated outside the window, a
            seen item is not in SEEN_ITEMS, an item lacks exactly one row at
            each setting, or an item's rows differ in n_mutually_clear.
    """
    confirm_list = list(confirm_rows)
    seen_list = list(seen_rows)
    for row in confirm_list:
        _check_row_identity(row, expected_role=Role.CONFIRMATORY)
    for row in seen_list:
        _check_row_identity(row, expected_role=Role.SEEN)
    _check_item_settings([*confirm_list, *seen_list])


def select_threshold(confirm_rows: Iterable[SettingRow]) -> Setting:
    """The candidate with the lowest exact mean absolute gap_pp.

    Args:
        confirm_rows: The confirmatory rows.

    Returns:
        The candidate setting. Ties go to the lower threshold.

    Raises:
        ValueError: If there is no confirmatory row at some candidate.
    """
    rows = list(confirm_rows)
    scored: list[tuple[Fraction, float, Setting]] = []
    for setting in CANDIDATE_SETTINGS:
        own = rows_at(rows, setting)
        if not own:
            raise ValueError(
                f"select_threshold: no confirmatory rows at setting {setting.label}"
            )
        scored.append((mean_abs_gap_pp(own), _mndwi_threshold(setting), setting))
    return min(scored, key=lambda entry: (entry[0], entry[1]))[2]


@dataclass(frozen=True, slots=True, kw_only=True)
class RuleValues:
    """The R2 to R6 inputs for one candidate over the confirmatory rows.

    Args:
        setting: The candidate.
        n_rows: Confirmatory rows at the candidate.
        max_abs_gap_pp: Largest absolute gap_pp (R2).
        mean_abs_gap_pp: Mean absolute gap_pp, the selection score.
        mean_signed_gap_pp: Mean signed gap_pp (R5).
        pooled_agreement: Pooled agreement at the candidate (R3).
        pooled_agreement_global: Pooled agreement at the global setting (R3).
        pooled_gain: The difference of the two (R3).
        win_count: Rows whose agreement beats the global setting's on the same
            item (R4).
        win_share: win_count over n_rows (R4).
        agreement_min: The floored agreement over the seen and confirmatory rows
            at the candidate (R6).
        n_pooled_rows: Seen plus confirmatory rows at the candidate.
        n_below_agreement_min: Pooled rows whose agreement is below
            agreement_min.
        seen_rows_failing: Seen items dated SEEN_CLAUSE_START to SEEN_CLAUSE_END
            that fail agreement_min or the clause at the candidate.
        failed: The failed rule ids among R2 to R6, in order.
    """

    setting: Setting
    n_rows: int
    max_abs_gap_pp: Fraction
    mean_abs_gap_pp: Fraction
    mean_signed_gap_pp: Fraction
    pooled_agreement: Fraction
    pooled_agreement_global: Fraction
    pooled_gain: Fraction
    win_count: int
    win_share: Fraction
    agreement_min: Fraction
    n_pooled_rows: int
    n_below_agreement_min: int
    seen_rows_failing: tuple[str, ...]
    failed: tuple[str, ...]


def _win_count(own: Sequence[SettingRow], global_rows: Sequence[SettingRow]) -> int:
    global_agreement = {row.item_id: row.agreement for row in global_rows}
    wins = 0
    for row in own:
        if row.item_id not in global_agreement:
            raise ValueError(
                f"evaluate_candidate: item {row.item_id} has no row at setting "
                f"{GLOBAL_SETTING.label}"
            )
        if row.agreement > global_agreement[row.item_id]:
            wins += 1
    return wins


def evaluate_candidate(
    setting: Setting,
    confirm_rows: Iterable[SettingRow],
    seen_rows: Iterable[SettingRow],
) -> RuleValues:
    """Compute the R2 to R6 inputs for one candidate.

    Args:
        setting: The candidate.
        confirm_rows: The confirmatory rows.
        seen_rows: The seen rows that passed the reproduction gate. A seen row
            left out of the gate is simply absent.

    Returns:
        The values and the failed rule ids among R2 to R6.

    Raises:
        ValueError: If there is no confirmatory row at the candidate or at the
            global setting.
    """
    confirm_list = list(confirm_rows)
    own = rows_at(confirm_list, setting)
    global_rows = rows_at(confirm_list, GLOBAL_SETTING)
    seen_own = rows_at(seen_rows, setting)
    pooled_rows = [*seen_own, *own]
    max_abs_gap = max((abs(row.gap_pp) for row in own), default=None)
    if max_abs_gap is None:
        raise ValueError(
            f"evaluate_candidate: no confirmatory rows at setting {setting.label}"
        )
    mean_signed = mean_signed_gap_pp(own)
    pooled = pooled_agreement(own)
    pooled_global = pooled_agreement(global_rows)
    gain = pooled - pooled_global
    wins = _win_count(own, global_rows)
    win_share = Fraction(wins, len(own))
    disagreeing = sum(
        row.counts.a_pipeline_only + row.counts.b_wo_only for row in pooled_rows
    )
    pixels = sum(row.counts.n_mutually_clear for row in pooled_rows)
    agreement_min = agreement_floor(disagreeing, pixels)
    seen_failing = tuple(
        row.item_id
        for row in seen_own
        if SEEN_CLAUSE_START <= row.pass_date <= SEEN_CLAUSE_END
        and (row.agreement < agreement_min or abs(row.gap_pp) > LIMIT_PP)
    )
    failed = tuple(
        rule
        for rule, is_failed in (
            ("R2", max_abs_gap > LIMIT_PP),
            ("R3", gain < MIN_POOLED_GAIN),
            ("R4", win_share < MIN_WIN_SHARE),
            ("R5", abs(mean_signed) > MAX_MEAN_SIGNED_PP),
            ("R6", agreement_min < AGREEMENT_MIN_FLOOR),
        )
        if is_failed
    )
    return RuleValues(
        setting=setting,
        n_rows=len(own),
        max_abs_gap_pp=max_abs_gap,
        mean_abs_gap_pp=mean_abs_gap_pp(own),
        mean_signed_gap_pp=mean_signed,
        pooled_agreement=pooled,
        pooled_agreement_global=pooled_global,
        pooled_gain=gain,
        win_count=wins,
        win_share=win_share,
        agreement_min=agreement_min,
        n_pooled_rows=len(pooled_rows),
        n_below_agreement_min=sum(
            1 for row in pooled_rows if row.agreement < agreement_min
        ),
        seen_rows_failing=seen_failing,
        failed=failed,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class Decision:
    """The outcome of the pre-registered rule.

    Args:
        outcome: "override" or "keep-global".
        inconclusive: True exactly when R1 failed.
        failed: The failed rule ids, empty for an override.
        selected: The selected candidate, None without confirmatory rows.
        n_rows: Distinct confirmatory item ids.
        n_dates: Distinct confirmatory acquisition dates.
        candidates: RuleValues for every candidate in CANDIDATE_SETTINGS order,
            empty without confirmatory rows. Reported whatever the outcome.
        agreement_min: The selected candidate's agreement_min, set only for an
            override.
    """

    outcome: Literal["override", "keep-global"]
    inconclusive: bool
    failed: tuple[str, ...]
    selected: Setting | None
    n_rows: int
    n_dates: int
    candidates: tuple[RuleValues, ...]
    agreement_min: Fraction | None


def decide(
    confirm_rows: Sequence[SettingRow], seen_rows: Sequence[SettingRow]
) -> Decision:
    """Apply R1 to R6 of the pre-registration.

    Args:
        confirm_rows: The confirmatory rows.
        seen_rows: The seen rows that passed the reproduction gate.

    Returns:
        The decision. An override only when R1 to R6 all hold.

    Raises:
        ValueError: If check_rows rejects the rows.
    """
    check_rows(confirm_rows, seen_rows)
    if not confirm_rows:
        return Decision(
            outcome="keep-global",
            inconclusive=True,
            failed=("R1",),
            selected=None,
            n_rows=0,
            n_dates=0,
            candidates=(),
            agreement_min=None,
        )
    selected = select_threshold(confirm_rows)
    candidates = tuple(
        evaluate_candidate(setting, confirm_rows, seen_rows)
        for setting in CANDIDATE_SETTINGS
    )
    n_rows = len({row.item_id for row in confirm_rows})
    n_dates = len({row.pass_date for row in confirm_rows})
    if n_rows < MIN_ROWS or n_dates < MIN_DATES:
        return Decision(
            outcome="keep-global",
            inconclusive=True,
            failed=("R1",),
            selected=selected,
            n_rows=n_rows,
            n_dates=n_dates,
            candidates=candidates,
            agreement_min=None,
        )
    chosen = candidates[CANDIDATE_SETTINGS.index(selected)]
    if chosen.failed:
        return Decision(
            outcome="keep-global",
            inconclusive=False,
            failed=chosen.failed,
            selected=selected,
            n_rows=n_rows,
            n_dates=n_dates,
            candidates=candidates,
            agreement_min=None,
        )
    return Decision(
        outcome="override",
        inconclusive=False,
        failed=(),
        selected=selected,
        n_rows=n_rows,
        n_dates=n_dates,
        candidates=candidates,
        agreement_min=chosen.agreement_min,
    )


def outcome_lines(decision: Decision) -> tuple[str, ...]:
    """The outcome lines the pre-registration prescribes, one per line."""
    if decision.outcome == "keep-global":
        return (
            "ramsar-21 water setting: keep-global",
            "Failed rules: " + (", ".join(decision.failed) or "none"),
        )
    if decision.selected is None or decision.agreement_min is None:
        raise ValueError("outcome_lines: an override needs a selected setting")
    threshold = _mndwi_threshold(decision.selected)
    return (
        "ramsar-21 water setting: override",
        "Failed rules: none",
        f"ramsar-21 override: mndwi above {threshold:.2f}, "
        f"agreement_min {float(decision.agreement_min):.2f}",
    )


def override_toml(decision: Decision) -> str:
    """The `[water.overrides.ramsar-21]` table for an override decision.

    Raises:
        ValueError: If the decision is not an override.
    """
    if (
        decision.outcome != "override"
        or decision.selected is None
        or decision.agreement_min is None
    ):
        raise ValueError(
            f"override_toml: decision outcome is {decision.outcome}, not override"
        )
    threshold = _mndwi_threshold(decision.selected)
    return (
        f"[water.overrides.{POLYGON}]\n"
        'method = "mndwi"\n'
        f"threshold = {threshold:.2f}\n"
        f"agreement_min = {float(decision.agreement_min):.2f}\n"
    )


COLUMNS: Final = (
    "role",
    "item_id",
    "pass_date",
    "tile",
    "setting",
    "method",
    "threshold",
    "wo_href",
    "scene_epsg",
    "wo_epsg",
    "operation_epsg",
    "n_mutually_clear",
    "a_pipeline_only",
    "b_wo_only",
    "pipeline_wet",
    "wo_wet",
    "pipeline_wet_share",
    "wo_wet_share",
    "gap_pp",
    "agreement",
)


def _row_sort_key(row: SettingRow) -> tuple[int, date, str, str, int]:
    role_order = 0 if row.role is Role.SEEN else 1
    return (
        role_order,
        row.pass_date,
        row.tile,
        row.item_id,
        _setting_index(row.setting),
    )


def _threshold_text(setting: Setting) -> str:
    return "" if setting.threshold is None else f"{setting.threshold:.2f}"


def _derived_columns(counts: Counts) -> dict[str, float]:
    pixels = counts.n_mutually_clear
    return {
        "pipeline_wet_share": float(Fraction(counts.pipeline_wet, pixels)),
        "wo_wet_share": float(Fraction(counts.wo_wet, pixels)),
        "gap_pp": float(counts.gap_pp),
        "agreement": float(counts.agreement),
    }


def write_rows(rows: Iterable[SettingRow], path: Path) -> None:
    """Write one CSV line per row and setting, sorted for a stable file.

    The share, gap and agreement columns are floats for display only. They are
    rebuilt from the integer counts when the file is read back.

    Args:
        rows: The rows to write.
        path: The CSV file to write.
    """
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        for row in sorted(rows, key=_row_sort_key):
            counts = row.counts
            writer.writerow(
                {
                    "role": row.role.value,
                    "item_id": row.item_id,
                    "pass_date": row.pass_date.isoformat(),
                    "tile": row.tile,
                    "setting": row.setting.label,
                    "method": row.setting.method,
                    "threshold": _threshold_text(row.setting),
                    "wo_href": row.wo_href,
                    "scene_epsg": row.scene_epsg,
                    "wo_epsg": row.wo_epsg,
                    "operation_epsg": OPERATION_EPSG,
                    "n_mutually_clear": counts.n_mutually_clear,
                    "a_pipeline_only": counts.a_pipeline_only,
                    "b_wo_only": counts.b_wo_only,
                    "pipeline_wet": counts.pipeline_wet,
                    "wo_wet": counts.wo_wet,
                    **_derived_columns(counts),
                }
            )


def _cell_error(row: dict[str, str], column: str, problem: str) -> ValueError:
    return ValueError(
        f"load_rows: item {row.get('item_id')} setting {row.get('setting')} "
        f"column {column}: {problem}"
    )


def _cell_int(row: dict[str, str], column: str) -> int:
    try:
        return int(row[column])
    except ValueError as err:
        raise _cell_error(row, column, f"{row[column]!r} is not an integer") from err


def _load_row(row: dict[str, str]) -> SettingRow:
    setting = setting_from_label(row["setting"])
    if row["method"] != setting.method:
        raise _cell_error(
            row, "method", f"{row['method']!r} differs from {setting.method!r}"
        )
    if row["threshold"] != _threshold_text(setting):
        raise _cell_error(
            row,
            "threshold",
            f"{row['threshold']!r} differs from {_threshold_text(setting)!r}",
        )
    if _cell_int(row, "operation_epsg") != OPERATION_EPSG:
        raise _cell_error(
            row,
            "operation_epsg",
            f"{row['operation_epsg']!r} differs from {OPERATION_EPSG}",
        )
    try:
        counts = Counts(
            n_mutually_clear=_cell_int(row, "n_mutually_clear"),
            a_pipeline_only=_cell_int(row, "a_pipeline_only"),
            b_wo_only=_cell_int(row, "b_wo_only"),
            pipeline_wet=_cell_int(row, "pipeline_wet"),
            wo_wet=_cell_int(row, "wo_wet"),
        )
    except ValueError as err:
        raise _cell_error(row, "counts", str(err)) from err
    for column, recomputed in _derived_columns(counts).items():
        try:
            stored = float(row[column])
        except ValueError as err:
            raise _cell_error(row, column, f"{row[column]!r} is not a number") from err
        if stored != recomputed:
            raise _cell_error(
                row, column, f"{stored!r} differs from {recomputed!r} from the counts"
            )
    return SettingRow(
        role=Role(row["role"]),
        item_id=row["item_id"],
        pass_date=date.fromisoformat(row["pass_date"]),
        tile=row["tile"],
        setting=setting,
        wo_href=row["wo_href"],
        scene_epsg=_cell_int(row, "scene_epsg"),
        wo_epsg=_cell_int(row, "wo_epsg"),
        counts=counts,
    )


def load_rows(path: Path) -> list[SettingRow]:
    """Read a CSV written by `write_rows`, rebuilding every row from its counts.

    Args:
        path: The CSV file.

    Returns:
        The rows in file order.

    Raises:
        ValueError: Naming the item, setting and column, if the header is wrong,
            setting, method and threshold disagree, operation_epsg is not
            OPERATION_EPSG, or a derived column differs from the value
            recomputed from the counts.
    """
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != COLUMNS:
            raise ValueError(
                f"load_rows: {path.name} has columns {reader.fieldnames}, "
                f"expected {list(COLUMNS)}"
            )
        records = list(reader)
    return [_load_row(record) for record in records]


class RowsByRole(NamedTuple):
    """Rows split by role."""

    confirmatory: tuple[SettingRow, ...]
    seen: tuple[SettingRow, ...]


def split_roles(rows: Iterable[SettingRow]) -> RowsByRole:
    """Split rows into confirmatory and seen, each in input order."""
    listed = list(rows)
    return RowsByRole(
        confirmatory=tuple(row for row in listed if row.role is Role.CONFIRMATORY),
        seen=tuple(row for row in listed if row.role is Role.SEEN),
    )


REPORT_TITLE: Final = (
    "ramsar-21 confirmatory sample (LEARNINGS.md st-b6bf pre-registration)"
)
REPORT_DEFINITIONS: Final = (
    "definitions: n is mutually clear pixels, a is setting wet and WO dry, b is the "
    "reverse, gap_pp = 100 * (a - b) / n, agreement = 1 - (a + b) / n"
)
NO_ROWS_NOTE: Final = "no confirmatory rows"


def _heading(text: str) -> list[str]:
    return ["", f"== {text} =="]


def _timestamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parameter_lines() -> list[str]:
    return [
        f"collection: {COLLECTION}",
        f"polygon: {POLYGON}",
        f"window: {_timestamp(WINDOW_START)} to {_timestamp(WINDOW_END)}",
        f"cloud cover below: {CLOUD_COVER_MAX:.1f}",
        f"minimum mutually clear pixels per row: {MIN_CLEAR_PIXELS}",
        f"global setting: MNDWI above {GLOBAL_SETTING.label}",
        "candidates: MNDWI above "
        + ", ".join(setting.label for setting in CANDIDATE_SETTINGS),
        "scl6: reported for context only",
        f"rule R1: at least {MIN_ROWS} rows on at least {MIN_DATES} dates",
        f"rule R2: absolute gap_pp at most {float(LIMIT_PP):.1f} on every row",
        f"rule R3: pooled agreement gain at least {float(MIN_POOLED_GAIN):.3f}",
        f"rule R4: strict wins over the global setting on at least {MIN_WIN_SHARE} "
        "of rows",
        f"rule R5: absolute mean signed gap_pp at most {float(MAX_MEAN_SIGNED_PP):.1f}",
        f"rule R6: agreement_min, the floor to 0.01 of pooled agreement minus "
        f"{float(AGREEMENT_MARGIN):.2f}, at least {float(AGREEMENT_MIN_FLOOR):.2f}",
        f"gate tolerance: {float(GATE_TOLERANCE_PP):.2f} pp",
    ]


def _epsg_text(codes: Iterable[int]) -> str:
    distinct = sorted(set(codes))
    return ", ".join(f"EPSG:{code}" for code in distinct) if distinct else "none"


def _crs_lines(rows: Sequence[SettingRow]) -> list[str]:
    return [
        "source CRS: Sentinel-2 scene grid "
        f"{_epsg_text(row.scene_epsg for row in rows)}, DEA WO grid "
        f"{_epsg_text(row.wo_epsg for row in rows)}",
        f"operation CRS: EPSG:{OPERATION_EPSG}",
        "units: reflectance and indices unitless; gap_pp in percentage points; "
        "agreement and wet shares are fractions of mutually clear 10 m pixels",
    ]


def _rows_lines(rows: Sequence[SettingRow]) -> list[str]:
    lines: list[str] = []
    current_item: str | None = None
    for row in sorted(rows, key=_row_sort_key):
        counts = row.counts
        if row.item_id != current_item:
            current_item = row.item_id
            lines.append(
                f"{row.role.value} {row.item_id} {row.pass_date.isoformat()} "
                f"{row.tile} n={counts.n_mutually_clear} wo={row.wo_href}"
            )
        shares = _derived_columns(counts)
        lines.append(
            f"  {row.setting.label}: "
            f"pipeline_wet_share={shares['pipeline_wet_share']:.4f} "
            f"wo_wet_share={shares['wo_wet_share']:.4f} "
            f"gap_pp={shares['gap_pp']:+.4f} agreement={shares['agreement']:.4f} "
            f"a={counts.a_pipeline_only} b={counts.b_wo_only}"
        )
    return lines


def _per_setting_lines(confirm_rows: Sequence[SettingRow]) -> list[str]:
    lines = []
    for setting in ALL_SETTINGS:
        own = rows_at(confirm_rows, setting)
        suffix = " (context only)" if setting.method == "scl6" else ""
        if not own:
            lines.append(f"{setting.label}: rows=0{suffix}")
            continue
        lines.append(
            f"{setting.label}: rows={len(own)} "
            f"pooled_agreement={float(pooled_agreement(own)):.4f} "
            f"mean_abs_gap_pp={float(mean_abs_gap_pp(own)):.4f} "
            f"mean_signed_gap_pp={float(mean_signed_gap_pp(own)):+.4f}{suffix}"
        )
    return lines


def _candidate_line(values: RuleValues) -> str:
    failed = ", ".join(values.failed) or "none"
    return (
        f"{values.setting.label}: rows={values.n_rows} "
        f"max_abs_gap_pp={float(values.max_abs_gap_pp):.4f} "
        f"mean_abs_gap_pp={float(values.mean_abs_gap_pp):.4f} "
        f"mean_signed_gap_pp={float(values.mean_signed_gap_pp):+.4f} "
        f"pooled_agreement={float(values.pooled_agreement):.4f} "
        f"pooled_agreement_global={float(values.pooled_agreement_global):.4f} "
        f"pooled_gain={float(values.pooled_gain):+.4f} "
        f"win_count={values.win_count} win_share={float(values.win_share):.4f} "
        f"agreement_min={float(values.agreement_min):.2f} "
        f"pooled_rows={values.n_pooled_rows} "
        f"below_agreement_min={values.n_below_agreement_min} "
        f"seen_rows_failing={len(values.seen_rows_failing)} failed: {failed}"
    )


def _rule_lines(decision: Decision, values: RuleValues | None) -> list[str]:
    r1_verdict = "fail" if "R1" in decision.failed else "pass"
    lines = [
        f"R1 sample: {decision.n_rows} rows on {decision.n_dates} dates, need at "
        f"least {MIN_ROWS} on at least {MIN_DATES}, {r1_verdict}"
    ]
    if values is None:
        return lines + [f"{rule} not evaluated ({NO_ROWS_NOTE})" for rule in RULES[1:]]
    suffix = " (context only)" if decision.inconclusive else ""
    verdicts = {rule: "fail" if rule in values.failed else "pass" for rule in RULES}
    return lines + [
        f"R2 clause: max absolute gap_pp {float(values.max_abs_gap_pp):.4f}, need "
        f"{float(LIMIT_PP):.1f} or less, {verdicts['R2']}{suffix}",
        f"R3 gain: pooled agreement gain {float(values.pooled_gain):+.4f}, need at "
        f"least {float(MIN_POOLED_GAIN):.4f}, {verdicts['R3']}{suffix}",
        f"R4 consistency: {values.win_count} strict wins of {values.n_rows} rows, "
        f"share {float(values.win_share):.4f}, need at least "
        f"{float(MIN_WIN_SHARE):.4f}, {verdicts['R4']}{suffix}",
        f"R5 no over-correction: mean signed gap_pp "
        f"{float(values.mean_signed_gap_pp):+.4f}, need absolute value "
        f"{float(MAX_MEAN_SIGNED_PP):.1f} or less, {verdicts['R5']}{suffix}",
        f"R6 floor: agreement_min {float(values.agreement_min):.2f}, need at "
        f"least {float(AGREEMENT_MIN_FLOOR):.2f}, {verdicts['R6']}{suffix}",
    ]


def _decision_lines(decision: Decision) -> list[str]:
    values = (
        None
        if decision.selected is None
        else decision.candidates[CANDIDATE_SETTINGS.index(decision.selected)]
    )
    if decision.selected is None or values is None:
        lines = [f"Selected T: none ({NO_ROWS_NOTE})"]
        below = f"rows below agreement_min at T: not evaluated ({NO_ROWS_NOTE})"
        failing = (
            f"seen rows {SEEN_CLAUSE_START.isoformat()} to "
            f"{SEEN_CLAUSE_END.isoformat()} failing agreement_min or the "
            f"{float(LIMIT_PP):.1f} pp clause at T: not evaluated ({NO_ROWS_NOTE})"
        )
    else:
        lines = [f"Selected T: {decision.selected.label}"]
        below = (
            f"rows below agreement_min {float(values.agreement_min):.2f} at T: "
            f"{values.n_below_agreement_min} of {values.n_pooled_rows} "
            "(seen plus confirmatory)"
        )
        failing = (
            f"seen rows {SEEN_CLAUSE_START.isoformat()} to "
            f"{SEEN_CLAUSE_END.isoformat()} failing agreement_min or the "
            f"{float(LIMIT_PP):.1f} pp clause at T: "
            f"{', '.join(values.seen_rows_failing) or 'none'}"
        )
    return [*lines, *_rule_lines(decision, values), below, failing]


def build_report(
    *,
    today: date,
    gate: GateResult,
    entries: Sequence[SampleEntry],
    close: SampleClose,
    confirm_rows: Sequence[SettingRow],
    seen_rows: Sequence[SettingRow],
    decision: Decision,
    status_differences: Sequence[str],
) -> str:
    """Build the deterministic decision-run report.

    The only line that depends on the run date is the decision run date.

    Args:
        today: The UTC date of the decision run.
        gate: The reproduction gate result.
        entries: Every confirmatory item, rows and dropped items, in print order.
        close: The sample close.
        confirm_rows: The confirmatory rows, every setting.
        seen_rows: The seen rows that passed the gate, every setting.
        decision: The decision computed from those rows.
        status_differences: Lines describing how this run differs from the last
            status run.

    Returns:
        The report text, ending in the outcome lines and a newline.
    """
    all_rows = [*seen_rows, *confirm_rows]
    sample_rows = [entry for entry in entries if entry.drop_reason is None]
    sample_dates = {
        entry.pass_date for entry in sample_rows if entry.pass_date is not None
    }
    left_out = [
        _gate_line(row) for row in gate.rows if row.status is GateStatus.LEFT_OUT
    ]
    closing_kind = "minimum met" if close.minimum_met else "window end"
    lines = [
        REPORT_TITLE,
        REPORT_DEFINITIONS,
        *_heading("Parameters"),
        *_parameter_lines(),
        *_heading("CRS and units"),
        *_crs_lines(all_rows),
        *_heading("Decision run"),
        f"decision run date (UTC): {today.isoformat()}",
        f"{CLOSING_DATE_PREFIX}{close.close_date.isoformat()} ({closing_kind})",
        f"earliest decision run: {earliest_decision_date(close).isoformat()}",
        *_heading("Reproduction gate"),
        *(_gate_line(row) for row in gate.rows),
        f"gate: {'pass' if gate.passed else 'fail'}",
        *_heading("Seen rows left out"),
        *(left_out or ["none"]),
        *_heading("Confirmatory items"),
        *(_item_line(entry) for entry in entries),
        f"rows: {len(sample_rows)} on {len(sample_dates)} dates",
        *_heading("Differences from the last status run"),
        *(status_differences or ["none"]),
        *_heading("Rows"),
        *_rows_lines(all_rows),
        *_heading("Per setting over the confirmatory rows"),
        *_per_setting_lines(confirm_rows),
        *_heading("R2 to R6 for every candidate"),
        *([_candidate_line(values) for values in decision.candidates] or ["none"]),
        *_heading("Decision"),
        *_decision_lines(decision),
    ]
    if decision.outcome == "override":
        lines += [
            *_heading("Override table for config/pipeline.toml"),
            *override_toml(decision).splitlines(),
        ]
    lines += [
        "",
        f"Inconclusive: {'yes' if decision.inconclusive else 'no'}",
        *outcome_lines(decision),
    ]
    return "\n".join(lines) + "\n"


EXIT_OK: Final = 0
EXIT_GATE_FAILED: Final = 3
EXIT_NOT_ALLOWED: Final = 4
EXIT_RESULTS_EXIST: Final = 5


@dataclass(frozen=True, slots=True, eq=False)
class RowPixels:
    """The arrays one row is counted from, on the planned 10 m window.

    Args:
        stack: The five-band reflectance stack from `read_stack`.
        clear: The scene clear mask inside the polygon.
        mutually_clear: Clear in the scene and in WO.
        wo: The raw WO uint8 array.
    """

    stack: BandStack
    clear: np.ndarray
    mutually_clear: np.ndarray
    wo: np.ndarray


@dataclass(frozen=True, slots=True, kw_only=True)
class ItemProbe:
    """What reading one scene-tile for the row test found.

    Args:
        item_id: Earth Search item id.
        pass_date: UTC acquisition date.
        tile: Sentinel-2 tile.
        drop_reason: None for a row, otherwise why the item is not one.
        wo_href: The WO water asset, None when no WO item was found or the
            polygon has no window.
        scene_epsg: Source CRS of the scene grid.
        wo_epsg: Source CRS of the WO grid, None when it was not opened.
        n_mutually_clear: Mutually clear pixels, None when they were not read.
        pixels: The row's arrays, only for a row probed with keep_pixels.
    """

    item_id: str
    pass_date: date
    tile: str
    drop_reason: DropReason | None
    wo_href: str | None
    scene_epsg: int
    wo_epsg: int | None
    n_mutually_clear: int | None
    pixels: RowPixels | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True, eq=False)
class ClearInputs:
    """The four inputs of the scene clear mask, on the planned 10 m window.

    Args:
        green: Green reflectance.
        nir: Near-infrared reflectance.
        swir16: Shortwave-infrared reflectance, upsampled 2:1.
        scl: Scene classification, upsampled 2:1.
    """

    green: np.ndarray
    nir: np.ndarray
    swir16: np.ndarray
    scl: np.ndarray


def _checked_shape(name: str, array: np.ndarray, planned: PlannedWindow) -> None:
    if array.shape != planned.shape10:
        raise ValueError(
            f"{name} window shape {array.shape} != planned {planned.shape10}"
        )


def read_clear_inputs(
    scene: SceneItem, planned: PlannedWindow, reader: RasterReader
) -> ClearInputs:
    """Read the four inputs of the clear mask the way `read_stack` does.

    Red is never read, so a status run reads nothing it does not need for n.

    Args:
        scene: The scene whose assets are read.
        planned: The planned window.
        reader: Where the rasters are read from.

    Returns:
        Reflectance and SCL on the 10 m window.

    Raises:
        ValueError: If an array does not match the planned window shape.
    """
    green_spec = scene.bands["green"]
    nir_spec = scene.bands["nir"]
    swir_spec = scene.bands["swir16"]
    green = to_reflectance(reader.read(green_spec.href, planned.window10), green_spec)
    nir = to_reflectance(reader.read(nir_spec.href, planned.window10), nir_spec)
    swir16 = upsample_2x(
        to_reflectance(reader.read(swir_spec.href, planned.window20), swir_spec)
    )
    scl = upsample_2x(reader.read(scene.scl_href, planned.window20)).astype(np.uint8)
    for name, array in (
        ("green", green),
        ("nir", nir),
        ("swir16", swir16),
        ("scl", scl),
    ):
        _checked_shape(name, array, planned)
    return ClearInputs(green=green, nir=nir, swir16=swir16, scl=scl)


def count_setting(pixels: RowPixels, setting: Setting) -> Counts:
    """Count one setting against WO over the mutually clear pixels.

    Args:
        pixels: The arrays of one row.
        setting: The water setting to call wet pixels with.

    Returns:
        The counts n, a, b, the setting's wet pixels and WO's wet pixels.
    """
    water = water_pixels(setting.water_setting(), pixels.stack, pixels.clear)
    wo_wet = (pixels.wo & WO_WET) > 0
    mutually_clear = pixels.mutually_clear
    return Counts(
        n_mutually_clear=int(mutually_clear.sum()),
        a_pipeline_only=int((water & ~wo_wet & mutually_clear).sum()),
        b_wo_only=int((~water & wo_wet & mutually_clear).sum()),
        pipeline_wet=int((water & mutually_clear).sum()),
        wo_wet=int((wo_wet & mutually_clear).sum()),
    )


class Measurer(Protocol):
    """Reads scenes for the row test and counts settings on a kept row."""

    def probe(self, scene: SceneItem, *, keep_pixels: bool) -> ItemProbe:
        """Run the row test on one scene-tile."""
        ...

    def count(self, probe: ItemProbe, setting: Setting) -> Counts:
        """Count a setting on a probe that kept its pixels."""
        ...


def _dropped_probe(
    scene: SceneItem,
    reason: DropReason,
    *,
    wo_href: str | None = None,
    wo_epsg: int | None = None,
    n_mutually_clear: int | None = None,
) -> ItemProbe:
    return ItemProbe(
        item_id=scene.item_id,
        pass_date=scene.datetime.astimezone(UTC).date(),
        tile=scene.tile,
        drop_reason=reason,
        wo_href=wo_href,
        scene_epsg=scene.epsg,
        wo_epsg=wo_epsg,
        n_mutually_clear=n_mutually_clear,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class LiveMeasurer:
    """Reads Earth Search and DEA rasters to probe and count scene-tiles.

    Args:
        geometry: The polygon in the operation CRS.
        bbox_4326: The bounding box the WO lookup searches.
        scene_reader: Reader for the Sentinel-2 assets.
        wo_reader: Reader for the DEA WO asset.
        wo_lookup: Finds the WO asset of a scene.
        operation_epsg: The operation CRS the grids must have.
        min_clear_pixels: Mutually clear pixels a row needs.
    """

    geometry: BaseGeometry
    bbox_4326: tuple[float, float, float, float]
    scene_reader: RasterReader
    wo_reader: RasterReader
    wo_lookup: WoLookup
    operation_epsg: int
    min_clear_pixels: int

    def _guarded_grid(self, scene: SceneItem) -> Grid:
        # These are the raising guards of `process_scene`: a failure stops the
        # run and is never a dropped row.
        grid = self.scene_reader.open_grid(scene.bands["green"].href)
        if grid.epsg != self.operation_epsg or scene.epsg != self.operation_epsg:
            raise SceneGridError(
                f"{scene.item_id}: grid EPSG {grid.epsg}, item EPSG {scene.epsg}, "
                f"operation EPSG {self.operation_epsg}"
            )
        esa = parse_product_metadata(
            self.scene_reader.read_text(scene.product_metadata_href)
        )
        for band in scene.bands.values():
            check_band_scaling(band, esa)
        return grid

    def probe(self, scene: SceneItem, *, keep_pixels: bool) -> ItemProbe:
        """Run the row test: guards, window, WO item, grids, then n.

        No index is computed here, so a status run learns only whether an item
        is a row.

        Args:
            scene: The scene-tile to test.
            keep_pixels: Keep the arrays so `count` can be called. This reads
                the red band too, as `read_stack` does.

        Returns:
            A row probe, or a probe naming the drop reason.

        Raises:
            SceneGridError: If the scene or its grid is not in the operation
                CRS.
            ScalingMismatch: If a band's scale or offset disagrees with the ESA
                product XML.
        """
        grid = self._guarded_grid(scene)
        planned = plan_window(self.geometry, grid)
        if planned is None:
            return _dropped_probe(scene, DropReason.NO_WINDOW)
        wo_href = self.wo_lookup(scene, self.bbox_4326)
        if wo_href is None:
            return _dropped_probe(scene, DropReason.NO_WO_ITEM)
        wo_grid = self.wo_reader.open_grid(wo_href)
        if wo_grid.transform != grid.transform:
            return _dropped_probe(
                scene,
                DropReason.GRID_DIFFERS,
                wo_href=wo_href,
                wo_epsg=wo_grid.epsg,
            )
        stack: BandStack | None = None
        if keep_pixels:
            stack = read_stack(scene, planned, self.scene_reader)
            clear_inputs = ClearInputs(
                green=stack.green, nir=stack.nir, swir16=stack.swir16, scl=stack.scl
            )
        else:
            clear_inputs = read_clear_inputs(scene, planned, self.scene_reader)
        inside = rasterise(self.geometry, planned.transform10, planned.shape10)
        wo = self.wo_reader.read(wo_href, planned.window10)
        clear = (
            clear_mask(
                clear_inputs.scl,
                clear_inputs.green,
                clear_inputs.nir,
                clear_inputs.swir16,
            )
            & inside
        )
        mutually_clear = clear & ((wo & WO_EXCLUDE) == 0)
        n_mutually_clear = int(mutually_clear.sum())
        if n_mutually_clear < self.min_clear_pixels:
            return _dropped_probe(
                scene,
                DropReason.TOO_FEW,
                wo_href=wo_href,
                wo_epsg=wo_grid.epsg,
                n_mutually_clear=n_mutually_clear,
            )
        pixels = None
        if stack is not None:
            pixels = RowPixels(
                stack=stack, clear=clear, mutually_clear=mutually_clear, wo=wo
            )
        return ItemProbe(
            item_id=scene.item_id,
            pass_date=scene.datetime.astimezone(UTC).date(),
            tile=scene.tile,
            drop_reason=None,
            wo_href=wo_href,
            scene_epsg=scene.epsg,
            wo_epsg=wo_grid.epsg,
            n_mutually_clear=n_mutually_clear,
            pixels=pixels,
        )

    def count(self, probe: ItemProbe, setting: Setting) -> Counts:
        """Count a setting on a probe made with keep_pixels.

        Raises:
            ValueError: If the probe kept no pixels.
        """
        if probe.pixels is None:
            raise ValueError(
                f"LiveMeasurer.count: item {probe.item_id} was probed without pixels"
            )
        return count_setting(probe.pixels, setting)


@dataclass(frozen=True, slots=True, kw_only=True)
class LiveInputs:
    """Everything a run reads from the network, built once at the composition root.

    Args:
        recorded: The recorded seen rows.
        seen_scenes: The seen scenes `discover` returned, by item id.
        seen_rejected: The seen items `discover` rejected, with the reason.
        confirm_scenes: The confirmatory scenes `discover` returned.
        confirm_rejected: The confirmatory items `discover` rejected, with the
            reason.
        measurer: Reads the rasters.
    """

    recorded: tuple[RecordedSeen, ...]
    seen_scenes: Mapping[str, SceneItem]
    seen_rejected: Mapping[str, str]
    confirm_scenes: tuple[SceneItem, ...]
    confirm_rejected: tuple[tuple[str, str], ...]
    measurer: Measurer


@dataclass(frozen=True, slots=True)
class GateRun:
    """The reproduction gate with the probes of the rows it reproduced.

    Args:
        result: The gate result, one row per seen item.
        probes: Probes with pixels, by item id, for the reproduced rows only.
    """

    result: GateResult
    probes: Mapping[str, ItemProbe]


def _drop_text(probe: ItemProbe, reason: DropReason) -> str:
    if reason is DropReason.TOO_FEW:
        return f"{reason.value}: n_mutually_clear {probe.n_mutually_clear}"
    return reason.value


def run_gate(
    *,
    recorded: Sequence[RecordedSeen],
    seen_scenes: Mapping[str, SceneItem],
    seen_rejected: Mapping[str, str],
    measurer: Measurer,
) -> GateRun:
    """Read the seen rows at the global setting and compare them with the records.

    Args:
        recorded: The recorded seen rows.
        seen_scenes: The seen scenes `discover` returned, by item id.
        seen_rejected: The seen items `discover` rejected, with the reason.
        measurer: Reads the rasters.

    Returns:
        The gate result and the probes of the reproduced rows. A seen row
        without a WO item is left out and does not fail the gate.
    """
    rows: list[GateRow] = []
    probes: dict[str, ItemProbe] = {}
    for record in recorded:
        item_id = record.item_id
        if item_id in seen_rejected:
            rows.append(
                gate_failed(record, f"rejected by discover: {seen_rejected[item_id]}")
            )
            continue
        scene = seen_scenes.get(item_id)
        if scene is None:
            rows.append(gate_failed(record, "not returned by discover"))
            continue
        probe = measurer.probe(scene, keep_pixels=True)
        if probe.drop_reason is DropReason.NO_WO_ITEM:
            rows.append(gate_left_out(record, "no WO item"))
        elif probe.drop_reason is not None:
            rows.append(gate_failed(record, _drop_text(probe, probe.drop_reason)))
        else:
            row = compare_seen(record, measurer.count(probe, GLOBAL_SETTING))
            rows.append(row)
            if row.status is GateStatus.REPRODUCED:
                probes[item_id] = probe
    return GateRun(result=GateResult(rows=tuple(rows)), probes=probes)


@dataclass(frozen=True, slots=True, kw_only=True)
class SampleRun:
    """The confirmatory sample as probed without pixels.

    Args:
        entries: Every item in print order: probed items by date, items after
            the close, then rejected items.
        close: When the sample closes.
        row_scenes: The scenes that are rows, in date then id order.
        row_counts: The mutually clear pixels of each row, by item id.
    """

    entries: tuple[SampleEntry, ...]
    close: SampleClose
    row_scenes: tuple[SceneItem, ...]
    row_counts: Mapping[str, int]


def _row_values(probe: ItemProbe) -> tuple[str, int, int]:
    if probe.wo_href is None or probe.wo_epsg is None or probe.n_mutually_clear is None:
        raise ValueError(
            f"row values: row item {probe.item_id} lacks its WO href, WO EPSG or "
            "mutually clear pixel count"
        )
    return probe.wo_href, probe.wo_epsg, probe.n_mutually_clear


def _group_by_date(scenes: Iterable[SceneItem]) -> dict[date, list[SceneItem]]:
    first_day, last_day = WINDOW_START.date(), WINDOW_END.date()
    grouped: dict[date, list[SceneItem]] = {}
    seen_ids: set[str] = set()
    for scene in scenes:
        if scene.item_id in seen_ids:
            raise ValueError(f"probe_sample: duplicate item id {scene.item_id}")
        seen_ids.add(scene.item_id)
        pass_date = scene.datetime.astimezone(UTC).date()
        if not first_day <= pass_date <= last_day:
            raise ValueError(
                f"probe_sample: item {scene.item_id} is dated "
                f"{pass_date.isoformat()}, outside {first_day.isoformat()} to "
                f"{last_day.isoformat()}"
            )
        grouped.setdefault(pass_date, []).append(scene)
    return {
        pass_date: sorted(grouped[pass_date], key=lambda scene: scene.item_id)
        for pass_date in sorted(grouped)
    }


def probe_sample(
    *,
    scenes: Sequence[SceneItem],
    rejected: Sequence[tuple[str, str]],
    measurer: Measurer,
) -> SampleRun:
    """Probe the confirmatory scenes by date until the sample closes.

    Scenes are probed without pixels, so no index, share or gap is computed.
    Every scene of a date is probed before the close is tested, and a scene on
    a later date is listed as acquired after the close and never probed.

    Args:
        scenes: The scenes `discover` returned for the window.
        rejected: The (item id, reason) pairs `discover` rejected.
        measurer: Reads the rasters.

    Returns:
        The entries, the close and the row scenes.

    Raises:
        ValueError: If an item id repeats or a scene's UTC acquisition date is
            outside the window.
    """
    entries: list[SampleEntry] = []
    row_scenes: list[SceneItem] = []
    row_counts: dict[str, int] = {}
    row_dates: list[date] = []
    closed = False
    for pass_date, group in _group_by_date(scenes).items():
        for scene in group:
            if closed:
                entries.append(
                    SampleEntry(
                        item_id=scene.item_id,
                        pass_date=pass_date,
                        tile=scene.tile,
                        drop_reason=DropReason.AFTER_CLOSE,
                    )
                )
                continue
            probe = measurer.probe(scene, keep_pixels=False)
            entry = SampleEntry(
                item_id=scene.item_id,
                pass_date=pass_date,
                tile=scene.tile,
                drop_reason=probe.drop_reason,
            )
            logger.info("probed %s: %s", scene.item_id, entry.status_text)
            entries.append(entry)
            if probe.drop_reason is None:
                row_scenes.append(scene)
                row_counts[scene.item_id] = _row_values(probe)[2]
                row_dates.append(pass_date)
        if not closed:
            closed = find_close(row_dates) is not None
    entries.extend(
        SampleEntry(
            item_id=item_id,
            pass_date=date_from_item_id(item_id),
            tile=None,
            drop_reason=DropReason.REJECTED,
            detail=reason,
        )
        for item_id, reason in sorted(rejected)
    )
    return SampleRun(
        entries=tuple(entries),
        close=sample_close(row_dates),
        row_scenes=tuple(row_scenes),
        row_counts=row_counts,
    )


@dataclass(frozen=True, slots=True, kw_only=True)
class RunOutcome:
    """What a run prints, writes and returns.

    Args:
        text: The text printed to stdout.
        exit_code: The process exit code.
        rows: The rows to write to the CSV, empty unless a decision was made.
        report: The report to write, None unless a decision was made.
    """

    text: str
    exit_code: int
    rows: tuple[SettingRow, ...] = ()
    report: str | None = None


def _gate_failed_outcome(gate: GateResult, today: date) -> RunOutcome:
    text = format_status(gate=gate, entries=None, close=None, today=today)
    return RunOutcome(text=text, exit_code=EXIT_GATE_FAILED)


def _run_gate_of(inputs: LiveInputs) -> GateRun:
    return run_gate(
        recorded=inputs.recorded,
        seen_scenes=inputs.seen_scenes,
        seen_rejected=inputs.seen_rejected,
        measurer=inputs.measurer,
    )


def run_status(inputs: LiveInputs, *, today: date) -> RunOutcome:
    """Run the gate and list the confirmatory sample without computing a gap.

    Args:
        inputs: The network inputs.
        today: The UTC date of the run.

    Returns:
        The status text. Exit 3 when the gate failed, in which case no
        confirmatory scene is probed, otherwise exit 0.
    """
    gate_run = _run_gate_of(inputs)
    if not gate_run.result.passed:
        return _gate_failed_outcome(gate_run.result, today)
    sample = probe_sample(
        scenes=inputs.confirm_scenes,
        rejected=inputs.confirm_rejected,
        measurer=inputs.measurer,
    )
    text = format_status(
        gate=gate_run.result, entries=sample.entries, close=sample.close, today=today
    )
    return RunOutcome(text=text, exit_code=EXIT_OK)


def _refusal_line(close: SampleClose, today: date) -> str:
    if not is_closed(close, today):
        return "decision refused: the sample has not closed"
    return (
        "decision refused: too early, the earliest decision run is "
        f"{earliest_decision_date(close).isoformat()}"
    )


def _setting_rows(probe: ItemProbe, role: Role, measurer: Measurer) -> list[SettingRow]:
    wo_href, wo_epsg, _ = _row_values(probe)
    return [
        SettingRow(
            role=role,
            item_id=probe.item_id,
            pass_date=probe.pass_date,
            tile=probe.tile,
            setting=setting,
            wo_href=wo_href,
            scene_epsg=probe.scene_epsg,
            wo_epsg=wo_epsg,
            counts=measurer.count(probe, setting),
        )
        for setting in ALL_SETTINGS
    ]


def _reprobe_rows(sample: SampleRun, measurer: Measurer) -> list[ItemProbe]:
    probes = []
    for scene in sample.row_scenes:
        probe = measurer.probe(scene, keep_pixels=True)
        expected = sample.row_counts[scene.item_id]
        if probe.drop_reason is not None:
            raise RuntimeError(
                f"run_decision: item {scene.item_id} had n_mutually_clear "
                f"{expected} in the sample probe and is dropped "
                f"({probe.drop_reason.value}) on the re-probe"
            )
        if probe.n_mutually_clear != expected:
            raise RuntimeError(
                f"run_decision: item {scene.item_id} had n_mutually_clear "
                f"{expected} in the sample probe and {probe.n_mutually_clear} "
                "on the re-probe"
            )
        probes.append(probe)
    return probes


def run_decision(
    inputs: LiveInputs, *, today: date, last_status_text: str
) -> RunOutcome:
    """Run the decision, or refuse and print the status when it is too soon.

    Args:
        inputs: The network inputs.
        today: The UTC date of the run.
        last_status_text: The saved stdout of the last status run.

    Returns:
        Exit 3 with the status text when the gate failed. Exit 4 with the
        status text and a refusal line when the sample has not closed or the
        earliest decision date has not come, with no confirmatory pixel kept
        or counted. Otherwise exit 0 with the report and the rows.

    Raises:
        RuntimeError: If a row's re-probe is not a row or its n differs from
            the sample probe.
    """
    gate_run = _run_gate_of(inputs)
    if not gate_run.result.passed:
        return _gate_failed_outcome(gate_run.result, today)
    sample = probe_sample(
        scenes=inputs.confirm_scenes,
        rejected=inputs.confirm_rejected,
        measurer=inputs.measurer,
    )
    status_text = format_status(
        gate=gate_run.result, entries=sample.entries, close=sample.close, today=today
    )
    if not decision_allowed(sample.close, today):
        refusal = _refusal_line(sample.close, today)
        return RunOutcome(text=f"{status_text}{refusal}\n", exit_code=EXIT_NOT_ALLOWED)
    row_probes = _reprobe_rows(sample, inputs.measurer)
    seen_rows = [
        row
        for item_id in SEEN_ITEMS
        if item_id in gate_run.probes
        for row in _setting_rows(gate_run.probes[item_id], Role.SEEN, inputs.measurer)
    ]
    confirm_rows = [
        row
        for probe in row_probes
        for row in _setting_rows(probe, Role.CONFIRMATORY, inputs.measurer)
    ]
    decision = decide(confirm_rows, seen_rows)
    differences = compare_status(
        parse_status(last_status_text), parse_status(status_text)
    )
    report = build_report(
        today=today,
        gate=gate_run.result,
        entries=sample.entries,
        close=sample.close,
        confirm_rows=confirm_rows,
        seen_rows=seen_rows,
        decision=decision,
        status_differences=differences,
    )
    return RunOutcome(
        text=report,
        exit_code=EXIT_OK,
        rows=(*seen_rows, *confirm_rows),
        report=report,
    )


def check_config(config: PipelineConfig) -> None:
    """Check the repository config against the pre-registered values.

    Overrides are not checked, because only the global setting is measured.

    Args:
        config: The loaded pipeline config.

    Raises:
        ValueError: Naming the field, if a value differs from the constant.
    """
    expected: tuple[tuple[str, object, object], ...] = (
        ("stac.collection", config.stac.collection, COLLECTION),
        ("stac.cloud_cover_max", config.stac.cloud_cover_max, CLOUD_COVER_MAX),
        ("verify.min_clear_pixels", config.verify.min_clear_pixels, MIN_CLEAR_PIXELS),
        ("aoi.operation_epsg", config.aoi.operation_epsg, OPERATION_EPSG),
        ("water.method", config.water.method, GLOBAL_SETTING.method),
        ("water.threshold", config.water.threshold, GLOBAL_THRESHOLD),
        ("water.agreement_min", config.water.agreement_min, GLOBAL_AGREEMENT_MIN),
    )
    for name, found, wanted in expected:
        if found != wanted:
            raise ValueError(
                f"check_config: config field {name} is {found!r}, the "
                f"pre-registration fixes {wanted!r}"
            )


def _one_polygon(polygons: Sequence[AoiPolygon], ramsar_path: Path) -> AoiPolygon:
    chosen = [polygon for polygon in polygons if polygon.polygon_id == POLYGON]
    if len(chosen) != 1:
        raise ValueError(
            f"open_live_inputs: expected one {POLYGON} polygon in {ramsar_path}, "
            f"found {len(chosen)}"
        )
    return chosen[0]


def open_live_inputs(ramsar_path: Path) -> LiveInputs:
    """Build the live inputs. This is the composition root and the only network use.

    Args:
        ramsar_path: The Ramsar GeoJSON, which is only read.

    Returns:
        The recorded rows, the two `discover` results and the measurer.

    Raises:
        ValueError: If the config differs from the pre-registered values or
            the file does not hold exactly one ramsar-21 polygon.
    """
    config = load_config(REPO / "config" / "pipeline.toml")
    check_config(config)
    polygons = load_ramsar(
        ramsar_path,
        site_prefixes=config.aoi.site_prefixes,
        operation_epsg=config.aoi.operation_epsg,
    )
    polygon = _one_polygon(polygons, ramsar_path)
    bbox = union_bbox_4326(polygons)
    client = open_client(config.stac.endpoint)
    seen_found = discover(
        client,
        config.stac,
        bbox=bbox,
        polygons_4326=[polygon.geometry_4326],
        created_from=None,
        seen=set(),
        rejected_seen=frozenset(),
        retry_ids=(),
        datetime_range=(SEEN_RANGE_START, SEEN_RANGE_END),
    )
    confirm_found = discover(
        client,
        config.stac,
        bbox=bbox,
        polygons_4326=[polygon.geometry_4326],
        created_from=None,
        seen=set(),
        rejected_seen=frozenset(),
        retry_ids=(),
        datetime_range=(WINDOW_START, WINDOW_END),
    )
    measurer = LiveMeasurer(
        geometry=polygon.geometry,
        bbox_4326=bbox,
        scene_reader=RasterioReader(),
        wo_reader=dea_reader(),
        wo_lookup=find_wo_href,
        operation_epsg=OPERATION_EPSG,
        min_clear_pixels=MIN_CLEAR_PIXELS,
    )
    return LiveInputs(
        recorded=load_recorded_seen(),
        seen_scenes={
            scene.item_id: scene
            for scene in seen_found.scenes
            if scene.item_id in SEEN_ITEMS
        },
        seen_rejected={
            item_id: reason
            for item_id, reason in seen_found.rejected
            if item_id in SEEN_ITEMS
        },
        confirm_scenes=tuple(confirm_found.scenes),
        confirm_rejected=tuple(confirm_found.rejected),
        measurer=measurer,
    )


def utc_today() -> date:
    """The current UTC date."""
    return datetime.now(UTC).date()


def build_parser() -> argparse.ArgumentParser:
    """The command line: a required `status` or `decide` mode."""
    parser = argparse.ArgumentParser(
        description="ramsar-21 confirmatory sample (LEARNINGS.md st-b6bf)."
    )
    modes = parser.add_subparsers(dest="mode", required=True)
    status = modes.add_parser(
        "status", help="run the gate and list the sample, computing no gap"
    )
    status.add_argument("--ramsar", type=Path, required=True)
    decide_parser = modes.add_parser(
        "decide", help="apply R1 to R6 once the sample has closed"
    )
    decide_parser.add_argument("--ramsar", type=Path, required=True)
    decide_parser.add_argument("--last-status", type=Path, required=True)
    decide_parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    decide_parser.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    return parser


def main(
    argv: Sequence[str] | None = None, *, today: Callable[[], date] = utc_today
) -> int:
    """Run a mode and print its text.

    Args:
        argv: The arguments, defaulting to sys.argv.
        today: The clock, returning the UTC date.

    Returns:
        The exit code: 0, 3 when the gate failed, 4 when the decision run
        was refused or 5 when a decision run finds a result file already
        present. The CSV and the report are written only for a decision that
        ran, after it has finished. The decision runs once: exit 5 is
        returned before any network call, and nothing is written or
        overwritten.
    """
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    last_status_text = ""
    if args.mode == "decide":
        existing = [
            path
            for path in dict.fromkeys(
                (DEFAULT_OUT, DEFAULT_REPORT, args.out, args.report)
            )
            if path.exists()
        ]
        if existing:
            print(
                "decide runs once and results already exist: "
                + ", ".join(str(path) for path in existing)
            )
            return EXIT_RESULTS_EXIST
        last_status_text = args.last_status.read_text(encoding="utf-8")
    inputs = open_live_inputs(args.ramsar)
    if args.mode == "status":
        outcome = run_status(inputs, today=today())
    else:
        outcome = run_decision(inputs, today=today(), last_status_text=last_status_text)
        if outcome.exit_code == EXIT_OK and outcome.report is not None:
            write_rows(outcome.rows, args.out)
            args.report.write_text(outcome.report, encoding="utf-8")
    print(outcome.text, end="")
    return outcome.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
