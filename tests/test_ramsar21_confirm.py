"""Tests for the ramsar-21 confirmatory script (st-b6bf).

The script is a dated research file, so it is loaded by path. Every value here
is synthetic apart from the two committed seen-evidence files. No raster is
read and nothing touches the network.
"""

import builtins
import csv
import importlib.util
import logging
import socket
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta, timezone
from fractions import Fraction
from pathlib import Path
from types import ModuleType
from typing import Any, NamedTuple

import numpy as np
import pytest
from affine import Affine
from rasterio.windows import Window
from shapely.geometry import box

from tests.conftest import REQUIRED_ASSETS, load_fixture_item
from tests.test_ramsar21_preregistration import SEEN_ITEMS
from wetland_change.catalogue.item import parse_item
from wetland_change.config import WaterSetting, load_config
from wetland_change.pipeline import SceneGridError
from wetland_change.raster.scaling import ScalingMismatch
from wetland_change.windows import Grid

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "docs" / "research" / "2026-11-12-ramsar-21-confirm.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ramsar21_confirm", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["ramsar21_confirm"] = module
    spec.loader.exec_module(module)
    return module


confirm = _load()

RECORDED = confirm.load_recorded_seen()
SEEN_CSV_RECORDS = RECORDED[:6]
SEEN_CSV_IDS = [record.item_id for record in SEEN_CSV_RECORDS]
LABELS = ["-0.10", "-0.05", "+0.00", "+0.05", "+0.10", "+0.15", "+0.20", "scl6"]
CLOSING_DATE = date(2026, 12, 1)
FIRST_DAY = date(2026, 11, 12)


def _counts(n_mutually_clear: int, signed_difference: int) -> Any:
    """Counts whose a minus b is signed_difference, with the other side zero."""
    pipeline_only = max(signed_difference, 0)
    wo_only = max(-signed_difference, 0)
    return confirm.Counts(
        n_mutually_clear=n_mutually_clear,
        a_pipeline_only=pipeline_only,
        b_wo_only=wo_only,
        pipeline_wet=pipeline_only,
        wo_wet=wo_only,
    )


def _recorded(n_mutually_clear: int, gap_pp: float) -> Any:
    return confirm.RecordedSeen(
        item_id="S2B_T50HLJ_20260912T022111_L2A",
        pass_date=date(2026, 9, 12),
        n_mutually_clear=n_mutually_clear,
        gap_pp=gap_pp,
        source="synthetic",
    )


# Constants


def test_constants_equal_the_pre_registration() -> None:
    assert confirm.POLYGON == "ramsar-21"
    assert confirm.CANDIDATE_THRESHOLDS == (-0.05, 0.0, 0.05, 0.10, 0.15, 0.20)
    assert confirm.GLOBAL_THRESHOLD == -0.10
    assert confirm.GLOBAL_AGREEMENT_MIN == 0.91
    assert confirm.WINDOW_START.isoformat() == "2026-11-12T00:00:00+00:00"
    assert confirm.WINDOW_END.isoformat() == "2026-12-31T23:59:59+00:00"
    assert (confirm.MIN_ROWS, confirm.MIN_DATES) == (6, 3)
    assert confirm.MIN_CLEAR_PIXELS == 100
    assert confirm.LIMIT_PP == Fraction(5)
    assert confirm.MIN_POOLED_GAIN == Fraction(1, 200)
    assert confirm.MIN_WIN_SHARE == Fraction(2, 3)
    assert confirm.MAX_MEAN_SIGNED_PP == Fraction(2)
    assert confirm.AGREEMENT_MARGIN == Fraction(2, 100)
    assert confirm.AGREEMENT_MIN_FLOOR == Fraction(91, 100)
    assert confirm.GATE_TOLERANCE_PP == Fraction(1, 100)
    assert confirm.DECISION_DELAY_DAYS == 2
    assert confirm.RULES == ("R1", "R2", "R3", "R4", "R5", "R6")


def test_constants_equal_the_repository_config() -> None:
    config = load_config(confirm.REPO / "config" / "pipeline.toml")
    assert confirm.COLLECTION == config.stac.collection
    assert config.stac.cloud_cover_max == 20.0
    assert confirm.CLOUD_COVER_MAX == config.stac.cloud_cover_max
    assert confirm.MIN_CLEAR_PIXELS == config.verify.min_clear_pixels
    assert confirm.OPERATION_EPSG == config.aoi.operation_epsg == 32750
    assert config.water.method == "mndwi"
    assert config.water.threshold == confirm.GLOBAL_THRESHOLD == -0.1
    assert config.water.agreement_min == confirm.GLOBAL_AGREEMENT_MIN == 0.91


def test_seen_items_match_the_pinned_pre_registration() -> None:
    assert confirm.SEEN_ITEMS == SEEN_ITEMS


# Settings


def test_setting_labels_and_order_are_fixed() -> None:
    assert [setting.label for setting in confirm.ALL_SETTINGS] == LABELS


@pytest.mark.parametrize("label", LABELS)
def test_setting_from_label_round_trips_every_label(label: str) -> None:
    assert confirm.setting_from_label(label).label == label


def test_setting_from_label_rejects_an_unknown_label() -> None:
    with pytest.raises(ValueError, match="'x'"):
        confirm.setting_from_label("x")


@pytest.mark.parametrize(
    ("method", "threshold"),
    [("scl6", 0.0), ("mndwi", None)],
    ids=["scl6-with-threshold", "mndwi-without-threshold"],
)
def test_setting_rejects_a_threshold_that_does_not_match_the_method(
    method: str, threshold: float | None
) -> None:
    with pytest.raises(ValueError, match=method):
        confirm.Setting(method, threshold)


@pytest.mark.parametrize("setting", confirm.ALL_SETTINGS, ids=LABELS)
def test_water_setting_builds_a_valid_config_setting(setting: Any) -> None:
    built = setting.water_setting()
    assert built.method == setting.method
    assert built.threshold == setting.threshold
    assert built.agreement_min == confirm.GLOBAL_AGREEMENT_MIN


# Counts and rows


@pytest.mark.parametrize(
    "kwargs",
    [
        {
            "n_mutually_clear": 100,
            "a_pipeline_only": 5,
            "b_wo_only": 0,
            "pipeline_wet": 50,
            "wo_wet": 50,
        },
        {
            "n_mutually_clear": 100,
            "a_pipeline_only": 6,
            "b_wo_only": 0,
            "pipeline_wet": 5,
            "wo_wet": 0,
        },
        {
            "n_mutually_clear": 0,
            "a_pipeline_only": 0,
            "b_wo_only": 0,
            "pipeline_wet": 0,
            "wo_wet": 0,
        },
        {
            "n_mutually_clear": 100,
            "a_pipeline_only": 0,
            "b_wo_only": 0,
            "pipeline_wet": 101,
            "wo_wet": 101,
        },
        {
            "n_mutually_clear": 100,
            "a_pipeline_only": 0,
            "b_wo_only": -1,
            "pipeline_wet": 0,
            "wo_wet": 1,
        },
    ],
    ids=[
        "difference-mismatch",
        "pipeline-only-above-wet",
        "no-pixels",
        "wet-above-n",
        "negative-count",
    ],
)
def test_counts_reject_inconsistent_values(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError, match="Counts"):
        confirm.Counts(**kwargs)


def test_counts_gap_and_agreement_are_exact_fractions() -> None:
    counts = _counts(3299, 476)
    assert counts.gap_pp == Fraction(47600, 3299)
    assert counts.agreement == 1 - Fraction(476, 3299)


def test_counts_agreement_adds_both_disagreement_directions() -> None:
    counts = confirm.Counts(
        n_mutually_clear=200,
        a_pipeline_only=10,
        b_wo_only=4,
        pipeline_wet=30,
        wo_wet=24,
    )
    assert counts.gap_pp == Fraction(3)
    assert counts.agreement == Fraction(93, 100)


def test_setting_row_delegates_gap_and_agreement_to_counts() -> None:
    row = confirm.SettingRow(
        role=confirm.Role.CONFIRMATORY,
        item_id="S2B_T50HLJ_20261120T022009_L2A",
        pass_date=date(2026, 11, 20),
        tile="50HLJ",
        setting=confirm.GLOBAL_SETTING,
        wo_href="https://example.invalid/wo.tif",
        scene_epsg=32750,
        wo_epsg=32750,
        counts=_counts(1000, -20),
    )
    assert row.gap_pp == Fraction(-2)
    assert row.agreement == Fraction(98, 100)


@pytest.mark.parametrize(
    ("item_id", "expected"),
    [
        ("S2B_T50HLJ_20261111T022009_L2A", date(2026, 11, 11)),
        ("S2C_T50HLK_20261231T000000_L2A", date(2026, 12, 31)),
        ("not-an-item", None),
        ("S2B_T50HLJ_20261311T022009_L2A", None),
    ],
    ids=["november", "year-end", "no-match", "impossible-date"],
)
def test_date_from_item_id_parses_the_acquisition_date(
    item_id: str, expected: date | None
) -> None:
    assert confirm.date_from_item_id(item_id) == expected


# Recorded seen rows

EXPECTED_SEEN = [
    (5885, 2.1240441801189447, date(2026, 9, 12)),
    (5827, 1.6818259824952775, date(2026, 9, 17)),
    (5859, 2.270011947431305, date(2026, 10, 2)),
    (5871, 2.452733776188043, date(2026, 10, 12)),
    (5756, 2.432244614315493, date(2026, 10, 27)),
    (5868, 2.0790729379686512, date(2026, 10, 29)),
    (3299, 14.42861473173689, date(2026, 11, 11)),
]


def test_load_recorded_seen_returns_the_seven_records_in_order() -> None:
    assert [record.item_id for record in RECORDED] == list(SEEN_ITEMS)
    assert [
        (record.n_mutually_clear, record.gap_pp, record.pass_date)
        for record in RECORDED
    ] == EXPECTED_SEEN


def test_load_recorded_seen_names_the_source_file_of_each_record() -> None:
    assert [record.source for record in RECORDED] == [
        "2026-11-05-wet-area-gap.csv",
        "2026-11-05-wet-area-gap.csv",
        "2026-11-05-wet-area-gap.csv",
        "2026-11-05-wet-area-gap.csv",
        "2026-11-05-wet-area-gap.csv",
        "2026-11-05-wet-area-gap.csv",
        "2026-11-12-issue-2-repro-20261111.json",
    ]


type CsvRows = list[dict[str, str]]


def _damage_gap_csv(path: Path, change: Callable[[CsvRows], CsvRows]) -> Path:
    with confirm.SEEN_GAP_CSV.open(newline="") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames is not None
        fieldnames = list(reader.fieldnames)
        rows = list(reader)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(change(rows))
    return path


def _is_seen_global_row(row: dict[str, str], item_id: str) -> bool:
    return (
        row["polygon_id"] == "ramsar-21"
        and row["method"] == "mndwi"
        and row["item_id"] == item_id
    )


def test_load_recorded_seen_names_the_id_of_a_missing_row(tmp_path: Path) -> None:
    missing = SEEN_ITEMS[2]
    damaged = _damage_gap_csv(
        tmp_path / "gap.csv",
        lambda rows: [row for row in rows if not _is_seen_global_row(row, missing)],
    )
    with pytest.raises(ValueError, match=missing):
        confirm.load_recorded_seen(gap_csv=damaged)


def test_load_recorded_seen_names_the_id_of_a_repeated_row(tmp_path: Path) -> None:
    repeated = SEEN_ITEMS[3]
    damaged = _damage_gap_csv(
        tmp_path / "gap.csv",
        lambda rows: [
            *rows,
            *[row for row in rows if _is_seen_global_row(row, repeated)],
        ],
    )
    with pytest.raises(ValueError, match=repeated):
        confirm.load_recorded_seen(gap_csv=damaged)


def test_load_recorded_seen_names_an_id_outside_the_seen_list(tmp_path: Path) -> None:
    stranger_id = "S2B_T50HLJ_20250101T022009_L2A"

    def add_stranger(rows: CsvRows) -> CsvRows:
        template = next(row for row in rows if _is_seen_global_row(row, SEEN_ITEMS[0]))
        return [*rows, {**template, "item_id": stranger_id}]

    damaged = _damage_gap_csv(tmp_path / "gap.csv", add_stranger)
    with pytest.raises(ValueError, match=stranger_id):
        confirm.load_recorded_seen(gap_csv=damaged)


# compare_seen


@pytest.mark.parametrize(
    ("n_mutually_clear", "signed_difference", "status", "reason"),
    [
        (10000, 201, "reproduced", ""),
        (
            10000,
            202,
            "failed",
            "gap_pp +2.0200 differs from recorded +2.0000 by more than 0.01 pp",
        ),
        (9999, 200, "failed", "n_mutually_clear 9999 differs from recorded 10000"),
    ],
    ids=["within-tolerance", "beyond-tolerance", "n-differs"],
)
def test_compare_seen_applies_n_and_tolerance(
    n_mutually_clear: int, signed_difference: int, status: str, reason: str
) -> None:
    gate_row = confirm.compare_seen(
        _recorded(10000, 2.0), _counts(n_mutually_clear, signed_difference)
    )
    assert (gate_row.status.value, gate_row.reason) == (status, reason)


def test_compare_seen_reproduces_the_failing_2026_11_11_row() -> None:
    gate_row = confirm.compare_seen(RECORDED[6], _counts(3299, 476))
    assert gate_row.status is confirm.GateStatus.REPRODUCED
    assert gate_row.counts == _counts(3299, 476)


def _rounded_difference(record: Any) -> int:
    return round(record.gap_pp * record.n_mutually_clear / 100)


@pytest.mark.parametrize("record", SEEN_CSV_RECORDS, ids=SEEN_CSV_IDS)
def test_compare_seen_reproduces_each_csv_record_from_its_integer_counts(
    record: Any,
) -> None:
    counts = _counts(record.n_mutually_clear, _rounded_difference(record))
    assert confirm.compare_seen(record, counts).status is confirm.GateStatus.REPRODUCED


@pytest.mark.parametrize("record", SEEN_CSV_RECORDS, ids=SEEN_CSV_IDS)
def test_compare_seen_fails_each_csv_record_off_by_one_pixel(record: Any) -> None:
    counts = _counts(record.n_mutually_clear, _rounded_difference(record) + 1)
    assert confirm.compare_seen(record, counts).status is confirm.GateStatus.FAILED


# GateResult


def _gate_rows() -> dict[str, Any]:
    return {
        "reproduced": confirm.compare_seen(RECORDED[6], _counts(3299, 476)),
        "left_out": confirm.gate_left_out(RECORDED[0], "no WO item"),
        "failed": confirm.gate_failed(RECORDED[1], "grid differs"),
    }


@pytest.mark.parametrize(
    ("names", "passed"),
    [
        (("reproduced",), True),
        (("reproduced", "left_out"), True),
        (("left_out",), True),
        (("reproduced", "failed"), False),
        (("failed", "left_out"), False),
    ],
)
def test_gate_result_passes_unless_a_row_failed(
    names: tuple[str, ...], passed: bool
) -> None:
    rows = _gate_rows()
    result = confirm.GateResult(rows=tuple(rows[name] for name in names))
    assert result.passed is passed


def test_gate_row_constructors_set_status_reason_and_no_counts() -> None:
    left_out = confirm.gate_left_out(RECORDED[0], "no WO item")
    failed = confirm.gate_failed(RECORDED[1], "grid differs")
    assert (left_out.status, left_out.reason, left_out.counts) == (
        confirm.GateStatus.LEFT_OUT,
        "no WO item",
        None,
    )
    assert (failed.status, failed.reason, failed.counts) == (
        confirm.GateStatus.FAILED,
        "grid differs",
        None,
    )


def test_gate_result_reproduced_ids_keep_order() -> None:
    reproduced = [
        confirm.compare_seen(
            record, _counts(record.n_mutually_clear, _rounded_difference(record))
        )
        for record in (RECORDED[4], RECORDED[2], RECORDED[3])
    ]
    result = confirm.GateResult(
        rows=(reproduced[0], confirm.gate_left_out(RECORDED[0], "x"), *reproduced[1:])
    )
    assert result.reproduced_ids == (
        RECORDED[4].item_id,
        RECORDED[2].item_id,
        RECORDED[3].item_id,
    )


# find_close


def _dates(*counts_per_day: int) -> list[date]:
    return [
        FIRST_DAY + timedelta(days=offset)
        for offset, count in enumerate(counts_per_day)
        for _ in range(count)
    ]


@pytest.mark.parametrize("reverse", [False, True], ids=["sorted", "reversed"])
@pytest.mark.parametrize(
    ("counts_per_day", "closing_offset"),
    [
        ((1, 1, 1, 1, 1, 1, 1), 5),
        ((2, 2, 2, 2), 2),
        ((1, 1, 1, 1, 1, 2), 5),
        ((3, 3, 1), 2),
        ((1, 1, 1, 1, 1), None),
        ((3, 3), None),
        ((), None),
    ],
    ids=[
        "one-per-date",
        "two-per-date",
        "two-on-the-sixth",
        "three-and-three-then-one",
        "five-rows",
        "six-rows-on-two-dates",
        "no-rows",
    ],
)
def test_find_close_returns_the_first_date_meeting_both_minimums(
    counts_per_day: tuple[int, ...], closing_offset: int | None, reverse: bool
) -> None:
    row_dates = _dates(*counts_per_day)
    if reverse:
        row_dates.reverse()
    expected = (
        None if closing_offset is None else FIRST_DAY + timedelta(days=closing_offset)
    )
    assert confirm.find_close(row_dates) == expected


# Close, closed and decision dates


@pytest.mark.parametrize(
    ("days_after_close", "closed", "allowed"),
    [(0, False, False), (1, True, False), (2, True, True)],
)
def test_minimum_met_close_gates_the_decision_run(
    days_after_close: int, closed: bool, allowed: bool
) -> None:
    close = confirm.SampleClose(close_date=CLOSING_DATE, minimum_met=True)
    today = CLOSING_DATE + timedelta(days=days_after_close)
    assert confirm.is_closed(close, today) is closed
    assert confirm.decision_allowed(close, today) is allowed


def test_earliest_decision_date_is_two_days_after_the_close() -> None:
    close = confirm.SampleClose(close_date=CLOSING_DATE, minimum_met=True)
    assert confirm.earliest_decision_date(close) == date(2026, 12, 3)


def test_sample_close_uses_the_date_find_close_found() -> None:
    close = confirm.sample_close(_dates(1, 1, 1, 1, 1, 1))
    assert close == confirm.SampleClose(close_date=date(2026, 11, 17), minimum_met=True)


def test_sample_close_without_the_minimum_closes_at_the_window_end() -> None:
    close = confirm.sample_close(_dates(1, 1))
    assert close == confirm.SampleClose(
        close_date=date(2026, 12, 31), minimum_met=False
    )
    assert confirm.is_closed(close, date(2026, 12, 31)) is False
    assert confirm.is_closed(close, date(2027, 1, 1)) is True
    assert confirm.decision_allowed(close, date(2027, 1, 1)) is False
    assert confirm.decision_allowed(close, date(2027, 1, 2)) is True


# SampleEntry


@pytest.mark.parametrize(
    ("reason", "detail", "expected"),
    [
        (None, "", "row"),
        (confirm.DropReason.NO_WO_ITEM, "", "dropped: no WO item"),
        (
            confirm.DropReason.REJECTED,
            "ItemGuardError: x",
            "dropped: rejected by discover: ItemGuardError: x",
        ),
    ],
    ids=["row", "dropped", "dropped-with-detail"],
)
def test_sample_entry_status_text_names_the_row_or_the_drop(
    reason: Any, detail: str, expected: str
) -> None:
    entry = confirm.SampleEntry(
        item_id="S2B_T50HLJ_20261120T022009_L2A",
        pass_date=date(2026, 11, 20),
        tile="50HLJ",
        drop_reason=reason,
        detail=detail,
    )
    assert entry.status_text == expected


def test_drop_reason_values_match_the_pre_registration() -> None:
    assert [reason.value for reason in confirm.DropReason] == [
        "rejected by discover",
        "no window for ramsar-21",
        "no WO item",
        "grid differs",
        "fewer than 100 mutually clear pixels",
        "acquired after the close",
    ]


# format_status, parse_status and compare_status


def _passing_gate() -> Any:
    return confirm.GateResult(
        rows=(
            confirm.gate_left_out(RECORDED[0], "no WO item"),
            confirm.compare_seen(RECORDED[6], _counts(3299, 476)),
        )
    )


def _entries() -> list[Any]:
    return [
        confirm.SampleEntry(
            item_id="S2B_T50HLJ_20261120T022009_L2A",
            pass_date=date(2026, 11, 20),
            tile="50HLJ",
            drop_reason=None,
        ),
        confirm.SampleEntry(
            item_id="S2C_T50HLJ_20261125T022033_L2A",
            pass_date=date(2026, 11, 25),
            tile="50HLJ",
            drop_reason=confirm.DropReason.NO_WO_ITEM,
        ),
        confirm.SampleEntry(
            item_id="S2A_T50HLJ_20261128T021516_L2A",
            pass_date=date(2026, 11, 28),
            tile="50HLJ",
            drop_reason=None,
        ),
        confirm.SampleEntry(
            item_id="S2B_T50HLJ_BROKEN",
            pass_date=None,
            tile=None,
            drop_reason=confirm.DropReason.REJECTED,
            detail="ItemGuardError: x",
        ),
    ]


OPEN_SAMPLE = confirm.SampleClose(close_date=date(2026, 12, 31), minimum_met=False)


def _status(*, today: date, close: Any = OPEN_SAMPLE) -> str:
    return confirm.format_status(
        gate=_passing_gate(), entries=_entries(), close=close, today=today
    )


def test_format_status_prints_the_gate_and_item_lines_exactly() -> None:
    assert _status(today=date(2026, 12, 2)).splitlines() == [
        "ramsar-21 sample status (LEARNINGS.md st-b6bf pre-registration)",
        "today (UTC): 2026-12-02",
        "",
        "== Reproduction gate: seen rows at MNDWI above -0.10 ==",
        "gate S2B_T50HLJ_20260912T022111_L2A 2026-09-12 left out: no WO item",
        "gate S2B_T50HLJ_20261111T022009_L2A 2026-11-11 reproduced: "
        "n_mutually_clear 3299 (recorded 3299), "
        "gap_pp +14.4286 (recorded +14.4286)",
        "gate: pass",
        "",
        "== Confirmatory items acquired 2026-11-12 to 2026-12-31 ==",
        "item S2B_T50HLJ_20261120T022009_L2A 2026-11-20 row",
        "item S2C_T50HLJ_20261125T022033_L2A 2026-11-25 dropped: no WO item",
        "item S2A_T50HLJ_20261128T021516_L2A 2026-11-28 row",
        "item S2B_T50HLJ_BROKEN - dropped: rejected by discover: ItemGuardError: x",
        "rows: 2 on 2 dates (need at least 6 on at least 3 dates)",
        "closed: no",
        "closing date: none",
        "earliest decision run: none",
        "decision run allowed today: no",
    ]


def test_format_status_ends_with_a_single_newline() -> None:
    text = _status(today=date(2026, 12, 2))
    assert text.endswith("decision run allowed today: no\n")


@pytest.mark.parametrize("word", ["gap", "agreement", "wet"])
def test_format_status_item_lines_carry_no_measurement(word: str) -> None:
    item_lines = [
        line
        for line in _status(today=date(2026, 12, 2)).splitlines()
        if line.startswith("item ")
    ]
    assert len(item_lines) == 4
    assert [line for line in item_lines if word in line] == []


@pytest.mark.parametrize(
    ("today", "closed", "allowed"),
    [
        (date(2026, 12, 1), "no", "no"),
        (date(2026, 12, 2), "yes", "no"),
        (date(2026, 12, 3), "yes", "yes"),
    ],
)
def test_format_status_for_a_minimum_met_close_names_the_closing_date(
    today: date, closed: str, allowed: str
) -> None:
    close = confirm.SampleClose(close_date=CLOSING_DATE, minimum_met=True)
    lines = _status(today=today, close=close).splitlines()
    assert lines[-4:] == [
        f"closed: {closed}",
        "closing date: 2026-12-01 (minimum met)",
        "earliest decision run: 2026-12-03",
        f"decision run allowed today: {allowed}",
    ]


def test_format_status_for_a_window_end_close_says_window_end() -> None:
    lines = _status(today=date(2027, 1, 2)).splitlines()
    assert lines[-4:] == [
        "closed: yes",
        "closing date: 2026-12-31 (window end)",
        "earliest decision run: 2027-01-02",
        "decision run allowed today: yes",
    ]


def test_format_status_for_a_failed_gate_reads_no_confirmatory_item() -> None:
    gate = confirm.GateResult(rows=(confirm.gate_failed(RECORDED[6], "gap differs"),))
    text = confirm.format_status(
        gate=gate, entries=None, close=None, today=date(2026, 12, 2)
    )
    assert text.splitlines()[3:] == [
        "== Reproduction gate: seen rows at MNDWI above -0.10 ==",
        "gate S2B_T50HLJ_20261111T022009_L2A 2026-11-11 failed: gap differs",
        "gate: fail",
        "confirmatory items: not read because the reproduction gate failed",
    ]


def test_format_status_requires_a_close_when_entries_are_given() -> None:
    with pytest.raises(ValueError, match="format_status"):
        confirm.format_status(
            gate=_passing_gate(),
            entries=_entries(),
            close=None,
            today=date(2026, 12, 2),
        )


def test_parse_status_recovers_items_and_closing_date() -> None:
    close = confirm.SampleClose(close_date=CLOSING_DATE, minimum_met=True)
    snapshot = confirm.parse_status(_status(today=date(2026, 12, 3), close=close))
    assert snapshot == confirm.StatusSnapshot(
        items={
            "S2B_T50HLJ_20261120T022009_L2A": "2026-11-20 row",
            "S2C_T50HLJ_20261125T022033_L2A": "2026-11-25 dropped: no WO item",
            "S2A_T50HLJ_20261128T021516_L2A": "2026-11-28 row",
            "S2B_T50HLJ_BROKEN": ("- dropped: rejected by discover: ItemGuardError: x"),
        },
        closing_date="2026-12-01",
    )


def test_parse_status_of_text_without_items_is_empty() -> None:
    assert confirm.parse_status("gate: pass\n") == confirm.StatusSnapshot(
        items={}, closing_date="none"
    )


def test_compare_status_of_identical_snapshots_is_empty() -> None:
    snapshot = confirm.parse_status(_status(today=date(2026, 12, 2)))
    assert confirm.compare_status(snapshot, snapshot) == ()


def test_compare_status_reports_added_removed_changed_and_closing_date() -> None:
    previous = confirm.StatusSnapshot(
        items={
            "A": "2026-11-20 row",
            "B": "2026-11-25 row",
            "D": "2026-11-26 row",
        },
        closing_date="none",
    )
    current = confirm.StatusSnapshot(
        items={
            "B": "2026-11-25 dropped: no WO item",
            "C": "2026-11-28 row",
            "D": "2026-11-26 row",
        },
        closing_date="2026-12-01",
    )
    assert confirm.compare_status(previous, current) == (
        "closing date: none -> 2026-12-01",
        "removed A: 2026-11-20 row",
        "changed B: 2026-11-25 row -> 2026-11-25 dropped: no WO item",
        "added C: 2026-11-28 row",
    )


def test_compare_status_without_a_closing_date_change_starts_with_items() -> None:
    previous = confirm.StatusSnapshot(
        items={"A": "2026-11-20 row"}, closing_date="none"
    )
    current = confirm.StatusSnapshot(items={}, closing_date="none")
    assert confirm.compare_status(previous, current) == ("removed A: 2026-11-20 row",)


# Part 2: aggregates, rules and the decision
#
# Every item is built from a mapping of setting label to (a, b), with n 1000
# and wo_wet 500 unless stated, so pipeline_wet is wo_wet + a - b.

Pairs = Mapping[str, tuple[int, int]]

GOOD_PAIRS: Pairs = {
    "-0.10": (60, 0),
    "-0.05": (40, 0),
    "+0.00": (20, 0),
    "+0.05": (10, 5),
    "+0.10": (5, 20),
    "+0.15": (0, 40),
    "+0.20": (0, 60),
    "scl6": (100, 0),
}
CONFIRM_DATES = (
    date(2026, 11, 16),
    date(2026, 11, 21),
    date(2026, 11, 26),
    date(2026, 12, 1),
    date(2026, 12, 6),
    date(2026, 12, 11),
)
SEEN_BASELINE = (
    ("S2B_T50HLJ_20260912T022111_L2A", date(2026, 9, 12)),
    ("S2B_T50HLJ_20261111T022009_L2A", date(2026, 11, 11)),
)


class Sample(NamedTuple):
    confirm: list[Any]
    seen: list[Any]


def _item_rows(
    item_id: str,
    pass_date: date,
    role: Any,
    pairs: Pairs,
    *,
    n: int = 1000,
    wo_wet: int = 500,
) -> list[Any]:
    return [
        confirm.SettingRow(
            role=role,
            item_id=item_id,
            pass_date=pass_date,
            tile="50HLJ",
            setting=confirm.setting_from_label(label),
            wo_href=f"https://example.test/wo/{item_id}.tif",
            scene_epsg=32750,
            wo_epsg=32750,
            counts=confirm.Counts(
                n_mutually_clear=n,
                a_pipeline_only=a,
                b_wo_only=b,
                pipeline_wet=wo_wet + a - b,
                wo_wet=wo_wet,
            ),
        )
        for label, (a, b) in pairs.items()
    ]


def _confirm_id(index: int, pass_date: date) -> str:
    return f"S2C_T50HLJ_{pass_date:%Y%m%d}T{index:02d}0000_L2A"


def _confirm_rows(
    base: Pairs = GOOD_PAIRS,
    *,
    changes: Mapping[int, Pairs] | None = None,
    dates: Sequence[date] = CONFIRM_DATES,
) -> list[Any]:
    changes = changes or {}
    rows: list[Any] = []
    for index, pass_date in enumerate(dates):
        pairs = {**base, **changes.get(index, {})}
        rows += _item_rows(
            _confirm_id(index, pass_date),
            pass_date,
            confirm.Role.CONFIRMATORY,
            pairs,
        )
    return rows


def _seen_rows(
    base: Pairs = GOOD_PAIRS, *, changes: Mapping[int, Pairs] | None = None
) -> list[Any]:
    changes = changes or {}
    rows: list[Any] = []
    for index, (item_id, pass_date) in enumerate(SEEN_BASELINE):
        pairs = {**base, **changes.get(index, {})}
        rows += _item_rows(item_id, pass_date, confirm.Role.SEEN, pairs)
    return rows


def _baseline() -> Sample:
    return Sample(_confirm_rows(), _seen_rows())


R5_PAIRS: Pairs = {
    "-0.10": (100, 0),
    "-0.05": (80, 0),
    "+0.00": (60, 0),
    "+0.05": (40, 10),
    "+0.10": (50, 15),
    "+0.15": (45, 5),
    "+0.20": (40, 0),
    "scl6": (100, 0),
}
R6_PAIRS: Pairs = {
    "-0.10": (150, 0),
    "-0.05": (120, 0),
    "+0.00": (100, 0),
    "+0.05": (40, 40),
    "+0.10": (0, 100),
    "+0.15": (0, 150),
    "+0.20": (0, 200),
    "scl6": (100, 0),
}


def _failing_r2() -> Sample:
    return Sample(_confirm_rows(changes={0: {"+0.05": (55, 0)}}), _seen_rows())


def _failing_r3() -> Sample:
    flat = {
        "-0.10": (11, 5),
        "-0.05": (11, 5),
        "+0.00": (12, 4),
        "+0.05": (10, 5),
    }
    return Sample(_confirm_rows({**GOOD_PAIRS, **flat}), _seen_rows())


def _failing_r4() -> Sample:
    drier_global = {0: {"-0.10": (5, 0)}, 1: {"-0.10": (5, 0)}, 2: {"-0.10": (5, 0)}}
    return Sample(_confirm_rows(changes=drier_global), _seen_rows())


def _failing_r5() -> Sample:
    return Sample(_confirm_rows(R5_PAIRS), _seen_rows(R5_PAIRS))


def _failing_r6() -> Sample:
    return Sample(_confirm_rows(R6_PAIRS), _seen_rows(R6_PAIRS))


FAILING_VARIANTS = {
    "R2": _failing_r2,
    "R3": _failing_r3,
    "R4": _failing_r4,
    "R5": _failing_r5,
    "R6": _failing_r6,
}


def _selected_values(decision: Any) -> Any:
    return next(
        values for values in decision.candidates if values.setting == decision.selected
    )


# rows_at and the exact aggregates


def test_rows_at_matches_rows_by_setting_label() -> None:
    rows = _confirm_rows()
    chosen = confirm.rows_at(rows, confirm.setting_from_label("+0.05"))
    assert [row.item_id for row in chosen] == [
        _confirm_id(index, pass_date) for index, pass_date in enumerate(CONFIRM_DATES)
    ]
    assert {row.setting.label for row in chosen} == {"+0.05"}


def test_pooled_agreement_is_one_minus_summed_disagreement_over_summed_n() -> None:
    rows = _item_rows(
        "S2C_T50HLJ_20261116T000000_L2A",
        date(2026, 11, 16),
        confirm.Role.CONFIRMATORY,
        {"+0.05": (10, 5)},
        n=1000,
    ) + _item_rows(
        "S2C_T50HLJ_20261121T010000_L2A",
        date(2026, 11, 21),
        confirm.Role.CONFIRMATORY,
        {"+0.05": (3, 2)},
        n=500,
        wo_wet=250,
    )
    assert confirm.pooled_agreement(rows) == 1 - Fraction(20, 1500)


def test_mean_gaps_are_exact_means_of_the_gap_fractions() -> None:
    rows = _item_rows(
        "S2C_T50HLJ_20261116T000000_L2A",
        date(2026, 11, 16),
        confirm.Role.CONFIRMATORY,
        {"+0.05": (0, 10)},
        n=1000,
    ) + _item_rows(
        "S2C_T50HLJ_20261121T010000_L2A",
        date(2026, 11, 21),
        confirm.Role.CONFIRMATORY,
        {"+0.05": (3, 0)},
        n=9,
        wo_wet=0,
    )
    assert confirm.mean_abs_gap_pp(rows) == (Fraction(1) + Fraction(100, 3)) / 2
    assert confirm.mean_signed_gap_pp(rows) == (Fraction(-1) + Fraction(100, 3)) / 2


@pytest.mark.parametrize(
    "aggregate",
    [confirm.pooled_agreement, confirm.mean_abs_gap_pp, confirm.mean_signed_gap_pp],
    ids=["pooled_agreement", "mean_abs_gap_pp", "mean_signed_gap_pp"],
)
def test_aggregates_reject_an_empty_sequence(aggregate: Callable[[Any], Any]) -> None:
    with pytest.raises(ValueError, match=aggregate.__name__):
        aggregate([])


@pytest.mark.parametrize(
    ("disagreeing", "expected"),
    [
        (368, Fraction(94, 100)),
        (400, Fraction(94, 100)),
        (401, Fraction(93, 100)),
        (699, Fraction(91, 100)),
        (700, Fraction(91, 100)),
        (701, Fraction(90, 100)),
    ],
)
def test_agreement_floor_floors_to_the_hundredth_exactly(
    disagreeing: int, expected: Fraction
) -> None:
    assert confirm.agreement_floor(disagreeing, 10000) == expected


# select_threshold


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({}, "+0.05"),
        ({"-0.10": (0, 0)}, "+0.05"),
        ({"-0.05": (1, 0)}, "-0.05"),
        ({"+0.00": (2, 0)}, "+0.00"),
        ({"+0.10": (0, 2)}, "+0.10"),
        ({"+0.15": (1, 0)}, "+0.15"),
        ({"+0.20": (0, 1)}, "+0.20"),
    ],
)
def test_select_threshold_picks_the_lowest_exact_mean_absolute_gap(
    change: Pairs, expected: str
) -> None:
    rows = _confirm_rows({**GOOD_PAIRS, **change})
    assert confirm.select_threshold(rows).label == expected


def test_select_threshold_sends_an_exact_tie_to_the_lower_threshold() -> None:
    # Float means would put +0.00 lower (33.33333333333333 against
    # 33.333333333333336); the exact means are both 100/3.
    base = {label: (6, 0) for label in LABELS}
    rows = _item_rows(
        "S2C_T50HLJ_20261116T000000_L2A",
        date(2026, 11, 16),
        confirm.Role.CONFIRMATORY,
        {**base, "-0.05": (3, 0), "+0.00": (2, 0)},
        n=9,
        wo_wet=0,
    ) + _item_rows(
        "S2C_T50HLJ_20261121T010000_L2A",
        date(2026, 11, 21),
        confirm.Role.CONFIRMATORY,
        {**base, "-0.05": (3, 0), "+0.00": (4, 0)},
        n=9,
        wo_wet=0,
    )
    assert confirm.select_threshold(rows).label == "-0.05"


def test_select_threshold_rejects_no_rows() -> None:
    with pytest.raises(ValueError, match="select_threshold"):
        confirm.select_threshold([])


# decide: the baseline and each rule alone


def test_decide_on_the_baseline_adopts_an_override_at_plus_0_05() -> None:
    sample = _baseline()
    decision = confirm.decide(sample.confirm, sample.seen)
    assert decision.selected.label == "+0.05"
    assert decision.outcome == "override"
    assert decision.failed == ()
    assert decision.inconclusive is False
    assert decision.agreement_min == Fraction(96, 100)
    assert (decision.n_rows, decision.n_dates) == (6, 6)
    assert [values.setting for values in decision.candidates] == list(
        confirm.CANDIDATE_SETTINGS
    )


def test_rule_values_for_the_baseline_candidate_are_exact() -> None:
    sample = _baseline()
    values = confirm.evaluate_candidate(
        confirm.setting_from_label("+0.05"), sample.confirm, sample.seen
    )
    assert values.n_rows == 6
    assert values.max_abs_gap_pp == Fraction(1, 2)
    assert values.mean_abs_gap_pp == Fraction(1, 2)
    assert values.mean_signed_gap_pp == Fraction(1, 2)
    assert values.pooled_agreement == Fraction(985, 1000)
    assert values.pooled_agreement_global == Fraction(94, 100)
    assert values.pooled_gain == Fraction(45, 1000)
    assert (values.win_count, values.win_share) == (6, Fraction(1))
    assert values.agreement_min == Fraction(96, 100)
    assert values.n_pooled_rows == 8
    assert values.n_below_agreement_min == 0
    assert values.seen_rows_failing == ()
    assert values.failed == ()


@pytest.mark.parametrize("rule", FAILING_VARIANTS)
def test_decide_fails_each_rule_alone(rule: str) -> None:
    sample = FAILING_VARIANTS[rule]()
    decision = confirm.decide(sample.confirm, sample.seen)
    assert decision.selected.label == "+0.05"
    assert decision.failed == (rule,)
    assert decision.outcome == "keep-global"
    assert decision.inconclusive is False
    assert decision.agreement_min is None


def test_decide_r5_variant_has_a_mean_signed_gap_of_three_and_floor_0_93() -> None:
    sample = _failing_r5()
    values = confirm.evaluate_candidate(
        confirm.setting_from_label("+0.05"), sample.confirm, sample.seen
    )
    assert values.mean_signed_gap_pp == Fraction(3)
    assert values.agreement_min == Fraction(93, 100)


def test_decide_r6_variant_has_a_floor_of_0_90() -> None:
    sample = _failing_r6()
    values = confirm.evaluate_candidate(
        confirm.setting_from_label("+0.05"), sample.confirm, sample.seen
    )
    assert values.agreement_min == Fraction(90, 100)


def test_decide_r3_variant_has_a_pooled_gain_of_one_thousandth() -> None:
    sample = _failing_r3()
    values = confirm.evaluate_candidate(
        confirm.setting_from_label("+0.05"), sample.confirm, sample.seen
    )
    assert values.pooled_gain == Fraction(1, 1000)


# decide: every boundary passes


def _boundary_r2() -> Sample:
    return Sample(_confirm_rows(changes={0: {"+0.05": (50, 0)}}), _seen_rows())


def _boundary_r3() -> Sample:
    flat = {
        "-0.10": (15, 5),
        "-0.05": (15, 5),
        "+0.00": (12, 4),
        "+0.05": (10, 5),
    }
    return Sample(_confirm_rows({**GOOD_PAIRS, **flat}), _seen_rows())


def _boundary_r4() -> Sample:
    drier_global = {0: {"-0.10": (5, 0)}, 1: {"-0.10": (5, 0)}}
    return Sample(_confirm_rows(changes=drier_global), _seen_rows())


def _boundary_r5() -> Sample:
    pairs = {
        "-0.10": (100, 0),
        "-0.05": (80, 0),
        "+0.00": (60, 0),
        "+0.05": (20, 0),
        "+0.10": (0, 40),
        "+0.15": (0, 60),
        "+0.20": (0, 80),
        "scl6": (100, 0),
    }
    return Sample(_confirm_rows(pairs), _seen_rows())


def _boundary_r6() -> Sample:
    pairs = {**R6_PAIRS, "+0.05": (35, 35)}
    return Sample(_confirm_rows(pairs), _seen_rows(pairs))


@pytest.mark.parametrize(
    "build",
    [_boundary_r2, _boundary_r3, _boundary_r4, _boundary_r5, _boundary_r6],
    ids=["R2", "R3", "R4", "R5", "R6"],
)
def test_decide_passes_each_rule_exactly_at_its_limit(
    build: Callable[[], Sample],
) -> None:
    sample = build()
    decision = confirm.decide(sample.confirm, sample.seen)
    assert decision.selected.label == "+0.05"
    assert decision.failed == ()
    assert decision.outcome == "override"


def test_boundary_values_sit_exactly_on_the_limits() -> None:
    def values_of(build: Callable[[], Sample]) -> Any:
        sample = build()
        return confirm.evaluate_candidate(
            confirm.setting_from_label("+0.05"), sample.confirm, sample.seen
        )

    assert values_of(_boundary_r2).max_abs_gap_pp == confirm.LIMIT_PP
    assert values_of(_boundary_r3).pooled_gain == confirm.MIN_POOLED_GAIN
    assert values_of(_boundary_r4).win_share == confirm.MIN_WIN_SHARE
    assert values_of(_boundary_r5).mean_signed_gap_pp == confirm.MAX_MEAN_SIGNED_PP
    boundary_r6 = values_of(_boundary_r6)
    assert boundary_r6.pooled_agreement == Fraction(93, 100)
    assert boundary_r6.agreement_min == confirm.AGREEMENT_MIN_FLOOR


def test_r4_counts_only_strict_wins() -> None:
    equal_agreement = {"-0.10": (10, 5)}
    rows = _confirm_rows(
        changes={0: equal_agreement, 1: equal_agreement, 2: equal_agreement}
    )
    decision = confirm.decide(rows, _seen_rows())
    values = _selected_values(decision)
    assert decision.selected.label == "+0.05"
    assert values.win_count == 3
    assert decision.failed == ("R4",)


# decide: R1


def test_decide_with_five_rows_is_inconclusive_with_context() -> None:
    decision = confirm.decide(_confirm_rows(dates=CONFIRM_DATES[:5]), _seen_rows())
    assert decision.selected.label == "+0.05"
    assert decision.outcome == "keep-global"
    assert decision.inconclusive is True
    assert decision.failed == ("R1",)
    assert (decision.n_rows, decision.n_dates) == (5, 5)
    assert len(decision.candidates) == 6
    assert decision.agreement_min is None


def test_decide_with_six_rows_on_two_dates_is_inconclusive() -> None:
    dates = (CONFIRM_DATES[0],) * 3 + (CONFIRM_DATES[1],) * 3
    decision = confirm.decide(_confirm_rows(dates=dates), _seen_rows())
    assert decision.selected.label == "+0.05"
    assert decision.inconclusive is True
    assert decision.failed == ("R1",)
    assert (decision.n_rows, decision.n_dates) == (6, 2)


def test_decide_with_six_rows_on_three_dates_meets_r1() -> None:
    dates = (CONFIRM_DATES[0],) * 2 + (CONFIRM_DATES[1],) * 2 + (CONFIRM_DATES[2],) * 2
    decision = confirm.decide(_confirm_rows(dates=dates), _seen_rows())
    assert decision.inconclusive is False
    assert (decision.n_rows, decision.n_dates) == (6, 3)
    assert decision.failed == ()


def test_decide_with_no_confirmatory_row_is_inconclusive_and_empty() -> None:
    decision = confirm.decide([], _seen_rows())
    assert decision == confirm.Decision(
        outcome="keep-global",
        inconclusive=True,
        failed=("R1",),
        selected=None,
        n_rows=0,
        n_dates=0,
        candidates=(),
        agreement_min=None,
    )


# decide: R6 pools only the seen rows given, and the reported values


def test_r6_pools_only_the_seen_rows_that_are_given() -> None:
    confirmatory = _confirm_rows()
    bad_seen = _seen_rows(changes={0: {"+0.05": (200, 200)}, 1: {"+0.05": (200, 200)}})
    with_bad_seen = confirm.decide(confirmatory, bad_seen)
    assert with_bad_seen.selected.label == "+0.05"
    assert with_bad_seen.failed == ("R6",)
    without_seen = confirm.decide(confirmatory, [])
    assert without_seen.selected.label == "+0.05"
    assert without_seen.failed == ()
    assert without_seen.outcome == "override"
    assert without_seen.agreement_min == Fraction(96, 100)


@pytest.mark.parametrize("pairs", [(45, 0), (0, 45)])
def test_n_below_agreement_min_counts_the_pooled_rows_below_the_floor(
    pairs: tuple[int, int],
) -> None:
    confirmatory = _confirm_rows(changes={0: {"+0.05": pairs}})
    decision = confirm.decide(confirmatory, _seen_rows())
    values = _selected_values(decision)
    assert decision.selected.label == "+0.05"
    assert values.agreement_min == Fraction(96, 100)
    assert values.n_pooled_rows == 8
    assert values.n_below_agreement_min == 1


def test_seen_rows_failing_lists_a_seen_row_in_the_clause_period() -> None:
    seen = _seen_rows(changes={0: {"+0.05": (45, 0)}})
    decision = confirm.decide(_confirm_rows(), seen)
    values = _selected_values(decision)
    assert decision.selected.label == "+0.05"
    assert values.seen_rows_failing == ("S2B_T50HLJ_20260912T022111_L2A",)


def test_seen_rows_failing_leaves_out_the_2026_11_11_row() -> None:
    seen = _seen_rows(changes={1: {"+0.05": (45, 0)}})
    decision = confirm.decide(_confirm_rows(), seen)
    values = _selected_values(decision)
    assert decision.selected.label == "+0.05"
    assert values.n_below_agreement_min == 1
    assert values.seen_rows_failing == ()


# check_rows


def _role_mismatch_confirm() -> Sample:
    return Sample(
        [replace(row, role=confirm.Role.SEEN) for row in _confirm_rows()[:8]],
        _seen_rows(),
    )


def _role_mismatch_seen() -> Sample:
    return Sample(
        _confirm_rows(),
        [replace(row, role=confirm.Role.CONFIRMATORY) for row in _seen_rows()[:8]],
    )


def _seen_id_as_confirmatory() -> Sample:
    rows = _item_rows(
        confirm.SEEN_ITEMS[0],
        date(2026, 11, 16),
        confirm.Role.CONFIRMATORY,
        GOOD_PAIRS,
    )
    return Sample(rows, [])


def _confirmatory_on_date(pass_date: date) -> Sample:
    rows = _item_rows(
        "S2C_T50HLJ_20261116T000000_L2A",
        pass_date,
        confirm.Role.CONFIRMATORY,
        GOOD_PAIRS,
    )
    return Sample(rows, [])


def _seen_with_unknown_id() -> Sample:
    rows = _item_rows(
        "S2C_T50HLJ_20260801T000000_L2A",
        date(2026, 8, 1),
        confirm.Role.SEEN,
        GOOD_PAIRS,
    )
    return Sample([], rows)


def _item_without_scl6() -> Sample:
    pairs = {label: pair for label, pair in GOOD_PAIRS.items() if label != "scl6"}
    rows = _item_rows(
        "S2C_T50HLJ_20261116T000000_L2A",
        date(2026, 11, 16),
        confirm.Role.CONFIRMATORY,
        pairs,
    )
    return Sample(rows, [])


def _item_with_two_n_values() -> Sample:
    rows = _confirm_rows(dates=CONFIRM_DATES[:1])
    odd = rows[3]
    rows[3] = replace(
        odd,
        counts=confirm.Counts(
            n_mutually_clear=1001,
            a_pipeline_only=odd.counts.a_pipeline_only,
            b_wo_only=odd.counts.b_wo_only,
            pipeline_wet=odd.counts.pipeline_wet,
            wo_wet=odd.counts.wo_wet,
        ),
    )
    return Sample(rows, [])


def _item_with_a_repeated_setting() -> Sample:
    rows = _confirm_rows(dates=CONFIRM_DATES[:1])
    return Sample(rows + rows[:1], [])


@pytest.mark.parametrize(
    ("build", "message"),
    [
        (_role_mismatch_confirm, "S2C_T50HLJ_20261116T000000_L2A"),
        (_role_mismatch_seen, "S2B_T50HLJ_20260912T022111_L2A"),
        (_seen_id_as_confirmatory, "S2B_T50HLJ_20260912T022111_L2A"),
        (lambda: _confirmatory_on_date(date(2026, 11, 11)), "2026-11-11"),
        (lambda: _confirmatory_on_date(date(2027, 1, 1)), "2027-01-01"),
        (_seen_with_unknown_id, "S2C_T50HLJ_20260801T000000_L2A"),
        (_item_without_scl6, "scl6"),
        (_item_with_two_n_values, "n_mutually_clear"),
        (_item_with_a_repeated_setting, "-0.10"),
    ],
    ids=[
        "confirmatory-row-with-seen-role",
        "seen-row-with-confirmatory-role",
        "confirmatory-row-with-seen-id",
        "confirmatory-dated-2026-11-11",
        "confirmatory-dated-2027-01-01",
        "seen-row-with-unknown-id",
        "item-missing-scl6",
        "item-with-two-n-values",
        "item-with-a-repeated-setting",
    ],
)
def test_check_rows_rejects_a_malformed_sample(
    build: Callable[[], Sample], message: str
) -> None:
    sample = build()
    with pytest.raises(ValueError, match=message):
        confirm.check_rows(sample.confirm, sample.seen)


def test_check_rows_accepts_the_baseline_and_window_edges() -> None:
    sample = _baseline()
    assert confirm.check_rows(sample.confirm, sample.seen) is None
    edges = _confirm_rows(dates=(date(2026, 11, 12), date(2026, 12, 31)))
    assert confirm.check_rows(edges, []) is None


def test_decide_checks_the_rows_first() -> None:
    sample = _item_without_scl6()
    with pytest.raises(ValueError, match="scl6"):
        confirm.decide(sample.confirm, sample.seen)


# outcome_lines and override_toml


def _decision_with(**changes: Any) -> Any:
    fields: dict[str, Any] = {
        "outcome": "keep-global",
        "inconclusive": False,
        "failed": ("R2", "R5"),
        "selected": confirm.setting_from_label("+0.05"),
        "n_rows": 6,
        "n_dates": 6,
        "candidates": (),
        "agreement_min": None,
    }
    fields.update(changes)
    return confirm.Decision(**fields)


def _override_decision(threshold: float) -> Any:
    return _decision_with(
        outcome="override",
        failed=(),
        selected=confirm.Setting("mndwi", threshold),
        agreement_min=Fraction(96, 100),
    )


def test_outcome_lines_for_an_override_are_exact() -> None:
    sample = _baseline()
    decision = confirm.decide(sample.confirm, sample.seen)
    assert confirm.outcome_lines(decision) == (
        "ramsar-21 water setting: override",
        "Failed rules: none",
        "ramsar-21 override: mndwi above 0.05, agreement_min 0.96",
    )


def test_outcome_lines_for_an_override_at_zero_print_two_decimals() -> None:
    assert confirm.outcome_lines(_override_decision(0.0))[2] == (
        "ramsar-21 override: mndwi above 0.00, agreement_min 0.96"
    )


def test_outcome_lines_for_keep_global_name_the_failed_rules() -> None:
    assert confirm.outcome_lines(_decision_with()) == (
        "ramsar-21 water setting: keep-global",
        "Failed rules: R2, R5",
    )


def test_outcome_lines_for_an_inconclusive_sample_name_r1() -> None:
    decision = confirm.decide(_confirm_rows(dates=CONFIRM_DATES[:5]), _seen_rows())
    assert confirm.outcome_lines(decision) == (
        "ramsar-21 water setting: keep-global",
        "Failed rules: R1",
    )


def test_override_toml_is_the_exact_table() -> None:
    assert confirm.override_toml(_override_decision(0.05)) == (
        "[water.overrides.ramsar-21]\n"
        'method = "mndwi"\n'
        "threshold = 0.05\n"
        "agreement_min = 0.96\n"
    )


def test_override_toml_rejects_keep_global() -> None:
    with pytest.raises(ValueError, match="override_toml"):
        confirm.override_toml(_decision_with())


@pytest.mark.parametrize("threshold", [0.05, 0.0, -0.05])
def test_override_toml_loads_through_the_pipeline_config(
    tmp_path: Path, threshold: float
) -> None:
    config_path = tmp_path / "pipeline.toml"
    original = (REPO / "config" / "pipeline.toml").read_text(encoding="utf-8")
    config_path.write_text(
        original + "\n" + confirm.override_toml(_override_decision(threshold)),
        encoding="utf-8",
    )
    config = load_config(config_path)
    assert config.water.overrides["ramsar-21"] == WaterSetting(
        method="mndwi", threshold=threshold, agreement_min=0.96
    )


# CSV


def _all_rows() -> list[Any]:
    return _seen_rows() + _confirm_rows()


def _write(tmp_path: Path, rows: Sequence[Any]) -> Path:
    path = tmp_path / "rows.csv"
    confirm.write_rows(rows, path)
    return path


def test_write_rows_then_load_rows_round_trips_in_sorted_order(
    tmp_path: Path,
) -> None:
    path = _write(tmp_path, list(reversed(_all_rows())))
    assert confirm.load_rows(path) == _seen_rows() + _confirm_rows()


def test_write_rows_uses_unix_line_endings_and_the_exact_header(
    tmp_path: Path,
) -> None:
    path = _write(tmp_path, _all_rows())
    assert b"\r" not in path.read_bytes()
    assert path.read_text(encoding="utf-8").splitlines()[0] == (
        "role,item_id,pass_date,tile,setting,method,threshold,wo_href,scene_epsg,"
        "wo_epsg,operation_epsg,n_mutually_clear,a_pipeline_only,b_wo_only,"
        "pipeline_wet,wo_wet,pipeline_wet_share,wo_wet_share,gap_pp,agreement"
    )
    assert confirm.COLUMNS[0] == "role"
    assert len(confirm.COLUMNS) == 20


def test_write_rows_writes_exact_lines_for_mndwi_and_scl6(tmp_path: Path) -> None:
    lines = _write(tmp_path, _all_rows()).read_text(encoding="utf-8").splitlines()
    item = "S2B_T50HLJ_20260912T022111_L2A"
    wo_href = f"https://example.test/wo/{item}.tif"
    assert lines[1] == (
        f"seen,{item},2026-09-12,50HLJ,-0.10,mndwi,-0.10,{wo_href},32750,32750,"
        "32750,1000,60,0,560,500,0.56,0.5,6.0,0.94"
    )
    assert lines[8] == (
        f"seen,{item},2026-09-12,50HLJ,scl6,scl6,,{wo_href},32750,32750,"
        "32750,1000,100,0,600,500,0.6,0.5,10.0,0.9"
    )


def test_write_rows_sorts_seen_before_confirmatory_then_date_and_setting(
    tmp_path: Path,
) -> None:
    path = _write(tmp_path, list(reversed(_all_rows())))
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert [row["role"] for row in rows] == ["seen"] * 16 + ["confirmatory"] * 48
    item_ids = [row["item_id"] for row in rows[::8]]
    assert item_ids == [item for item, _ in SEEN_BASELINE] + [
        _confirm_id(index, pass_date) for index, pass_date in enumerate(CONFIRM_DATES)
    ]
    assert [row["setting"] for row in rows[:8]] == LABELS


def test_decide_on_loaded_rows_equals_decide_on_the_originals(
    tmp_path: Path,
) -> None:
    sample = _failing_r2()
    path = _write(tmp_path, sample.confirm + sample.seen)
    by_role = confirm.split_roles(confirm.load_rows(path))
    assert confirm.decide(by_role.confirmatory, by_role.seen) == confirm.decide(
        sample.confirm, sample.seen
    )


def test_split_roles_separates_confirmatory_from_seen_rows() -> None:
    by_role = confirm.split_roles(_all_rows())
    assert by_role.seen == tuple(_seen_rows())
    assert by_role.confirmatory == tuple(_confirm_rows())


def _edit_first_row(path: Path, column: str, value: str) -> None:
    with path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    rows[0][column] = value
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=confirm.COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


@pytest.mark.parametrize(
    ("edited", "value", "named"),
    [
        ("gap_pp", "6.5", "gap_pp"),
        ("agreement", "0.5", "agreement"),
        ("pipeline_wet_share", "0.9", "pipeline_wet_share"),
        ("wo_wet_share", "0.1", "wo_wet_share"),
        ("operation_epsg", "32751", "operation_epsg"),
        ("method", "scl6", "method"),
        ("threshold", "-0.05", "threshold"),
        ("setting", "+0.05", "threshold"),
        ("n_mutually_clear", "2000", "pipeline_wet_share"),
    ],
)
def test_load_rows_rejects_a_hand_edited_cell(
    tmp_path: Path, edited: str, value: str, named: str
) -> None:
    path = _write(tmp_path, _all_rows())
    _edit_first_row(path, edited, value)
    with pytest.raises(ValueError, match=f"column {named}"):
        confirm.load_rows(path)


def test_load_rows_error_names_the_item_and_setting(tmp_path: Path) -> None:
    path = _write(tmp_path, _all_rows())
    _edit_first_row(path, "gap_pp", "6.5")
    with pytest.raises(ValueError, match="S2B_T50HLJ_20260912T022111_L2A.*-0.10"):
        confirm.load_rows(path)


# build_report

REPORT_TODAY = date(2026, 12, 14)
REPORT_CLOSE = confirm.SampleClose(close_date=date(2026, 12, 11), minimum_met=True)
DROPPED_ITEM = "S2C_T50HLJ_20261125T031500_L2A"


def _report_entries(confirm_rows: Sequence[Any]) -> list[Any]:
    seen_ids: dict[str, Any] = {}
    for row in confirm_rows:
        seen_ids.setdefault(row.item_id, row)
    entries = [
        confirm.SampleEntry(
            item_id=item_id,
            pass_date=row.pass_date,
            tile=row.tile,
            drop_reason=None,
        )
        for item_id, row in seen_ids.items()
    ]
    entries.append(
        confirm.SampleEntry(
            item_id=DROPPED_ITEM,
            pass_date=date(2026, 11, 25),
            tile="50HLJ",
            drop_reason=confirm.DropReason.NO_WO_ITEM,
        )
    )
    return entries


def _report(
    sample: Sample,
    *,
    today: date = REPORT_TODAY,
    differences: Sequence[str] = (),
) -> tuple[Any, str]:
    reproduced = RECORDED[6].item_id
    seen_rows = [row for row in sample.seen if row.item_id == reproduced]
    decision = confirm.decide(sample.confirm, seen_rows)
    text = confirm.build_report(
        today=today,
        gate=_passing_gate(),
        entries=_report_entries(sample.confirm),
        close=REPORT_CLOSE,
        confirm_rows=sample.confirm,
        seen_rows=seen_rows,
        decision=decision,
        status_differences=differences,
    )
    return decision, text


def _section(lines: list[str], heading: str) -> list[str]:
    start = lines.index(heading) + 1
    end = next(
        (index for index in range(start, len(lines)) if lines[index].startswith("== ")),
        len(lines),
    )
    return lines[start:end]


def test_report_for_an_override_ends_with_the_outcome_lines() -> None:
    decision, text = _report(_baseline())
    lines = text.splitlines()
    assert text.endswith("\n")
    assert tuple(lines[-3:]) == confirm.outcome_lines(decision)
    assert lines[-4] == "Inconclusive: no"
    assert "== Override table for config/pipeline.toml ==" in lines
    table = _section(lines, "== Override table for config/pipeline.toml ==")
    assert table[:4] == confirm.override_toml(decision).splitlines()
    assert table[4:] == ["", "Inconclusive: no", *confirm.outcome_lines(decision)]


def test_report_for_keep_global_ends_with_inconclusive_no_and_the_outcome() -> None:
    decision, text = _report(_failing_r2())
    lines = text.splitlines()
    assert tuple(lines[-2:]) == confirm.outcome_lines(decision)
    assert lines[-3] == "Inconclusive: no"
    assert "== Override table for config/pipeline.toml ==" not in lines
    assert lines[-1] == "Failed rules: R2"


def test_report_for_an_inconclusive_sample_marks_r2_to_r6_as_context_only() -> None:
    sample = Sample(_confirm_rows(dates=CONFIRM_DATES[:5]), _seen_rows())
    _, text = _report(sample)
    lines = text.splitlines()
    assert "Inconclusive: yes" in lines
    assert lines[-1] == "Failed rules: R1"
    for rule in confirm.RULES[1:]:
        (line,) = [line for line in lines if line.startswith(f"{rule} ")]
        assert line.endswith("(context only)")
    (r1_line,) = [line for line in lines if line.startswith("R1 ")]
    assert not r1_line.endswith("(context only)")


def test_report_decision_section_has_one_line_per_rule_with_values_and_verdict() -> (
    None
):
    _, text = _report(_failing_r2())
    lines = text.splitlines()
    decision_lines = _section(lines, "== Decision ==")
    assert decision_lines[0] == "Selected T: +0.05"
    for rule in confirm.RULES:
        found = [line for line in decision_lines if line.startswith(f"{rule} ")]
        assert len(found) == 1
        assert not found[0].endswith("(context only)")
        verdict = "fail" if rule == "R2" else "pass"
        assert verdict in found[0]
    assert (
        "rows below agreement_min 0.95 at T: 1 of 7 (seen plus confirmatory)"
        in decision_lines
    )
    assert (
        "seen rows 2026-09-12 to 2026-10-29 failing agreement_min or the 5.0 pp "
        "clause at T: none"
    ) in decision_lines


def test_report_with_no_confirmatory_rows_says_so_and_evaluates_nothing() -> None:
    sample = Sample([], _seen_rows())
    decision, text = _report(sample)
    lines = text.splitlines()
    assert decision.selected is None
    assert "Selected T: none (no confirmatory rows)" in lines
    for rule in confirm.RULES[1:]:
        assert f"{rule} not evaluated (no confirmatory rows)" in lines
    assert "Inconclusive: yes" in lines
    assert lines[-1] == "Failed rules: R1"


def test_report_lists_each_item_with_all_eight_settings_in_order() -> None:
    sample = _baseline()
    _, text = _report(sample)
    lines = text.splitlines()
    row_lines = _section(lines, "== Rows ==")
    headers = [line for line in row_lines if line and not line.startswith(" ")]
    reproduced = RECORDED[6].item_id
    assert [header.split(" ")[1] for header in headers] == [reproduced] + [
        _confirm_id(index, pass_date) for index, pass_date in enumerate(CONFIRM_DATES)
    ]
    assert headers[0] == (
        f"seen {reproduced} 2026-11-11 50HLJ n=1000 "
        f"wo=https://example.test/wo/{reproduced}.tif"
    )
    for position, header in enumerate(headers):
        start = row_lines.index(header) + 1
        following = row_lines[start : start + 8]
        assert [line.split(":")[0].strip() for line in following] == LABELS
        assert all(line.startswith("  ") for line in following), position
    assert row_lines[1] == (
        "  -0.10: pipeline_wet_share=0.5600 wo_wet_share=0.5000 gap_pp=+6.0000 "
        "agreement=0.9400 a=60 b=0"
    )


def test_report_states_the_crs_units_and_dropped_items() -> None:
    _, text = _report(_baseline())
    lines = text.splitlines()
    assert "operation CRS: EPSG:32750" in lines
    assert (
        "source CRS: Sentinel-2 scene grid EPSG:32750, DEA WO grid EPSG:32750" in lines
    )
    assert any(line.startswith("units: ") for line in lines)
    assert f"item {DROPPED_ITEM} 2026-11-25 dropped: no WO item" in lines
    assert "rows: 6 on 6 dates" in lines
    assert "decision run date (UTC): 2026-12-14" in lines
    assert "closing date: 2026-12-11 (minimum met)" in lines
    assert "earliest decision run: 2026-12-13" in lines
    assert lines[0] == (
        "ramsar-21 confirmatory sample (LEARNINGS.md st-b6bf pre-registration)"
    )
    assert lines[-1] == "ramsar-21 override: mndwi above 0.05, agreement_min 0.96"


def test_report_lists_a_left_out_seen_row_under_its_heading() -> None:
    _, text = _report(_baseline())
    lines = text.splitlines()
    assert _section(lines, "== Seen rows left out ==") == [
        "gate S2B_T50HLJ_20260912T022111_L2A 2026-09-12 left out: no WO item",
        "",
    ]
    gate_lines = _section(lines, "== Reproduction gate ==")
    assert gate_lines[-2] == "gate: pass"


@pytest.mark.parametrize(
    "differences",
    [(), ("added X: 2026-11-20 row", "closing date: none -> 2026-12-01")],
    ids=["none", "given"],
)
def test_report_prints_the_status_differences_or_none(
    differences: tuple[str, ...],
) -> None:
    _, text = _report(_baseline(), differences=differences)
    section = _section(text.splitlines(), "== Differences from the last status run ==")
    assert [line for line in section if line] == (list(differences) or ["none"])


def test_report_depends_on_the_date_only_through_the_decision_run_line() -> None:
    _, first = _report(_baseline(), today=date(2026, 12, 14))
    _, second = _report(_baseline(), today=date(2026, 12, 20))
    assert first != second
    differing = [
        (one, two)
        for one, two in zip(first.splitlines(), second.splitlines(), strict=True)
        if one != two
    ]
    assert differing == [
        ("decision run date (UTC): 2026-12-14", "decision run date (UTC): 2026-12-20")
    ]


def test_report_lists_per_setting_and_per_candidate_numbers() -> None:
    _, text = _report(_baseline())
    lines = text.splitlines()
    per_setting = _section(lines, "== Per setting over the confirmatory rows ==")
    labelled = [line for line in per_setting if line]
    assert [line.split(":")[0] for line in labelled] == LABELS
    assert labelled[-1].endswith("(context only)")
    assert all("(context only)" not in line for line in labelled[:-1])
    per_candidate = [
        line for line in _section(lines, "== R2 to R6 for every candidate ==") if line
    ]
    assert [line.split(":")[0] for line in per_candidate] == LABELS[1:7]
    (selected_line,) = [line for line in per_candidate if line.startswith("+0.05:")]
    assert selected_line.endswith("failed: none")
    assert per_candidate[0].endswith("failed: R5")


# Part 3: live reading, orchestration and the command line
#
# The synthetic scene is item metadata only; its hrefs are served by fake
# readers. Arrays are built from blocks so every expected integer below follows
# from the block sizes. Full-grid coordinates are 10 m pixels. The polygon
# covers rows 10 to 53 and columns 10 to 53, which is 44 by 44 = 1936 pixels.
#
#   SCL 6 on columns 0 to 31 and SCL 4 on columns 32 to 63.
#   SCL 9 (cloud) on rows 16 to 23, columns 40 to 47: 64 pixels, inside.
#   WO 128 on columns 8 to 23, WO 0 elsewhere.
#   WO 2 (flag) on rows 30 to 37, columns 12 to 19: 64 pixels, inside.
#   Water-like green and swir16 on columns 16 to 39, land-like elsewhere, so
#   MNDWI is +0.667 on columns 16 to 39 and -0.6 elsewhere: every setting
#   from -0.10 to +0.20 calls columns 16 to 39 wet.
#
# n = 1936 - 64 (cloud) - 64 (flag) = 1808.
# At -0.10: pipeline wet 24 * 44 - 32 (flag, columns 16 to 19) = 1024; WO wet
# 14 * 44 - 64 = 552; both wet 8 * 44 - 32 = 320; a = 1024 - 320 = 704 and
# b = 552 - 320 = 232.
# At scl6: wet 22 * 44 - 64 = 904; all of WO wet lies inside it, so a = 904 - 552
# = 352 and b = 0.

GRID = Grid(
    transform=Affine(10, 0, 389300, 0, -10, 6442720), width=64, height=64, epsg=32750
)
POLYGON_GEOMETRY = box(389400, 6442180, 389840, 6442620)
FAR_GEOMETRY = box(400000, 6500000, 400100, 6500100)
BBOX_4326 = (115.7, -32.7, 115.9, -32.5)
WO_HREF = "https://example.test/wo/water.tif"
ESA_XML = (
    "<root><BOA_QUANTIFICATION_VALUE>10000</BOA_QUANTIFICATION_VALUE>"
    "<BOA_ADD_OFFSET>-1000</BOA_ADD_OFFSET></root>"
)
SCENE = replace(
    parse_item(
        load_fixture_item(local=False),
        collection="sentinel-2-c1-l2a",
        required_assets=REQUIRED_ASSETS,
    ),
    tile="50HLJ",
)
SCENE_N = 1808


def _scene_arrays() -> dict[str, np.ndarray]:
    green = np.full((64, 64), 1500, dtype=np.uint16)
    green[:, 16:40] = 2000
    red = np.full((64, 64), 2000, dtype=np.uint16)
    nir = np.full((64, 64), 2500, dtype=np.uint16)
    swir16 = np.full((32, 32), 3000, dtype=np.uint16)
    swir16[:, 8:20] = 1200
    scl = np.full((32, 32), 4, dtype=np.uint8)
    scl[:, :16] = 6
    scl[8:12, 20:24] = 9
    return {"green": green, "red": red, "nir": nir, "swir16": swir16, "scl": scl}


def _wo_array() -> np.ndarray:
    wo = np.zeros((64, 64), dtype=np.uint8)
    wo[:, 8:24] = 128
    wo[30:38, 12:20] = 2
    return wo


def _slice(array: np.ndarray, window: Window) -> np.ndarray:
    row0, col0 = int(window.row_off), int(window.col_off)
    return array[row0 : row0 + int(window.height), col0 : col0 + int(window.width)]


class FakeSceneReader:
    """Serves full-grid arrays by href and records each href read."""

    def __init__(
        self,
        arrays: Mapping[str, np.ndarray] | None = None,
        *,
        grid: Grid = GRID,
        text: str = ESA_XML,
    ) -> None:
        served = _scene_arrays() if arrays is None else arrays
        self.arrays = {
            (SCENE.scl_href if key == "scl" else SCENE.bands[key].href): array
            for key, array in served.items()
        }
        self.grid = grid
        self.text = text
        self.read_hrefs: list[str] = []

    def open_grid(self, href: str) -> Grid:
        return self.grid

    def read(self, href: str, window: Window) -> np.ndarray:
        self.read_hrefs.append(href)
        return _slice(self.arrays[href], window)

    def read_overview(self, href: str, factor: int) -> np.ndarray:
        raise AssertionError("the script must not read overviews")

    def read_text(self, href: str) -> str:
        return self.text


class FakeWoReader:
    """Serves one WO array and its grid."""

    def __init__(self, array: np.ndarray | None = None, *, grid: Grid = GRID) -> None:
        self.array = _wo_array() if array is None else array
        self.grid = grid
        self.read_hrefs: list[str] = []

    def open_grid(self, href: str) -> Grid:
        return self.grid

    def read(self, href: str, window: Window) -> np.ndarray:
        self.read_hrefs.append(href)
        return _slice(self.array, window)

    def read_overview(self, href: str, factor: int) -> np.ndarray:
        raise AssertionError("the script must not read overviews")

    def read_text(self, href: str) -> str:
        raise AssertionError("the WO reader has no text to read")


class LookupRecorder:
    """A WoLookup that returns a fixed href and records its calls."""

    def __init__(self, href: str | None = WO_HREF) -> None:
        self.href = href
        self.calls: list[tuple[str, tuple[float, float, float, float]]] = []

    def __call__(
        self, scene: Any, bbox_4326: tuple[float, float, float, float]
    ) -> str | None:
        self.calls.append((scene.item_id, bbox_4326))
        return self.href


class LiveSetup(NamedTuple):
    measurer: Any
    scene_reader: FakeSceneReader
    wo_reader: FakeWoReader
    lookup: LookupRecorder


def _live(
    *,
    scene_reader: FakeSceneReader | None = None,
    wo_reader: FakeWoReader | None = None,
    lookup: LookupRecorder | None = None,
    geometry: Any = POLYGON_GEOMETRY,
) -> LiveSetup:
    scene_reader = scene_reader or FakeSceneReader()
    wo_reader = wo_reader or FakeWoReader()
    lookup = lookup or LookupRecorder()
    measurer = confirm.LiveMeasurer(
        geometry=geometry,
        bbox_4326=BBOX_4326,
        scene_reader=scene_reader,
        wo_reader=wo_reader,
        wo_lookup=lookup,
        operation_epsg=32750,
        min_clear_pixels=100,
    )
    return LiveSetup(measurer, scene_reader, wo_reader, lookup)


def _forbid_water_pixels(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("an index or a count was computed in a probe")

    monkeypatch.setattr(confirm, "water_pixels", refuse)
    monkeypatch.setattr(confirm, "count_setting", refuse)
    monkeypatch.setattr("wetland_change.stats.water_pixels", refuse)


# LiveMeasurer.probe


def test_probe_without_pixels_gives_the_hand_counted_n_and_reads_no_red(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _forbid_water_pixels(monkeypatch)
    live = _live()
    probe = live.measurer.probe(SCENE, keep_pixels=False)
    assert probe.drop_reason is None
    assert probe.n_mutually_clear == SCENE_N
    assert probe.pixels is None
    assert probe.item_id == SCENE.item_id
    assert probe.pass_date == date(2026, 10, 27)
    assert probe.tile == "50HLJ"
    assert probe.wo_href == WO_HREF
    assert (probe.scene_epsg, probe.wo_epsg) == (32750, 32750)
    assert SCENE.bands["red"].href not in live.scene_reader.read_hrefs
    assert sorted(live.scene_reader.read_hrefs) == sorted(
        [
            SCENE.bands["green"].href,
            SCENE.bands["nir"].href,
            SCENE.bands["swir16"].href,
            SCENE.scl_href,
        ]
    )
    assert live.wo_reader.read_hrefs == [WO_HREF]
    assert live.lookup.calls == [(SCENE.item_id, BBOX_4326)]


def test_probe_with_pixels_gives_the_same_n_and_keeps_the_pixels() -> None:
    live = _live()
    probe = live.measurer.probe(SCENE, keep_pixels=True)
    assert probe.drop_reason is None
    assert probe.n_mutually_clear == SCENE_N
    assert probe.pixels is not None
    assert SCENE.bands["red"].href in live.scene_reader.read_hrefs
    assert int(probe.pixels.mutually_clear.sum()) == SCENE_N
    assert int(probe.pixels.clear.sum()) == 1872
    assert probe.pixels.stack.red.shape == (48, 48)
    assert probe.pixels.wo.shape == (48, 48)
    assert probe.pixels.wo.dtype == np.uint8


def test_probe_reads_the_scene_clear_inputs_through_the_planned_window() -> None:
    live = _live()
    live.measurer.probe(SCENE, keep_pixels=True)
    assert len(live.scene_reader.read_hrefs) == 5
    assert len(live.wo_reader.read_hrefs) == 1


def test_item_probe_hides_its_pixels_from_repr_and_equality() -> None:
    live = _live()
    kept = live.measurer.probe(SCENE, keep_pixels=True)
    bare = live.measurer.probe(SCENE, keep_pixels=False)
    assert "pixels" not in repr(kept)
    assert kept == bare


def test_probe_pass_date_is_the_utc_acquisition_date() -> None:
    scene = replace(
        SCENE,
        datetime=datetime(2026, 10, 27, 5, 0, tzinfo=timezone(timedelta(hours=8))),
    )
    probe = _live().measurer.probe(scene, keep_pixels=False)
    assert probe.pass_date == date(2026, 10, 26)


def test_probe_drops_an_item_without_a_wo_item_before_reading_pixels() -> None:
    live = _live(lookup=LookupRecorder(None))
    probe = live.measurer.probe(SCENE, keep_pixels=True)
    assert probe.drop_reason is confirm.DropReason.NO_WO_ITEM
    assert (probe.wo_href, probe.wo_epsg, probe.n_mutually_clear) == (None, None, None)
    assert probe.pixels is None
    assert live.scene_reader.read_hrefs == []
    assert live.wo_reader.read_hrefs == []


def test_probe_drops_an_item_whose_wo_grid_differs_before_reading_pixels() -> None:
    shifted = Grid(
        transform=GRID.transform @ Affine.translation(5, 0),
        width=64,
        height=64,
        epsg=32750,
    )
    live = _live(wo_reader=FakeWoReader(grid=shifted))
    probe = live.measurer.probe(SCENE, keep_pixels=True)
    assert probe.drop_reason is confirm.DropReason.GRID_DIFFERS
    assert probe.wo_href == WO_HREF
    assert probe.wo_epsg == 32750
    assert probe.n_mutually_clear is None
    assert live.scene_reader.read_hrefs == []
    assert live.wo_reader.read_hrefs == []


def test_probe_drops_an_item_whose_wo_is_flagged_everywhere_with_n_zero() -> None:
    wo = np.full((64, 64), 2, dtype=np.uint8)
    probe = _live(wo_reader=FakeWoReader(wo)).measurer.probe(SCENE, keep_pixels=True)
    assert probe.drop_reason is confirm.DropReason.TOO_FEW
    assert probe.n_mutually_clear == 0
    assert probe.pixels is None
    assert probe.wo_href == WO_HREF


@pytest.mark.parametrize("keep_pixels", [False, True])
def test_probe_drops_an_item_with_49_mutually_clear_pixels(keep_pixels: bool) -> None:
    wo = np.full((64, 64), 2, dtype=np.uint8)
    wo[20:27, 20:27] = 0
    live = _live(wo_reader=FakeWoReader(wo))
    probe = live.measurer.probe(SCENE, keep_pixels=keep_pixels)
    assert probe.drop_reason is confirm.DropReason.TOO_FEW
    assert probe.n_mutually_clear == 49
    assert probe.pixels is None


def test_probe_keeps_an_item_at_exactly_the_minimum_clear_pixels() -> None:
    wo = np.full((64, 64), 2, dtype=np.uint8)
    wo[20:30, 20:30] = 0
    probe = _live(wo_reader=FakeWoReader(wo)).measurer.probe(SCENE, keep_pixels=False)
    assert probe.drop_reason is None
    assert probe.n_mutually_clear == 100


def test_probe_drops_a_polygon_outside_the_grid_with_no_window() -> None:
    live = _live(geometry=FAR_GEOMETRY)
    probe = live.measurer.probe(SCENE, keep_pixels=True)
    assert probe.drop_reason is confirm.DropReason.NO_WINDOW
    assert probe.n_mutually_clear is None
    assert live.scene_reader.read_hrefs == []
    assert live.lookup.calls == []


def test_probe_raises_before_any_read_when_the_item_epsg_is_wrong() -> None:
    live = _live()
    with pytest.raises(SceneGridError, match=f"{SCENE.item_id}.*item EPSG 32751"):
        live.measurer.probe(replace(SCENE, epsg=32751), keep_pixels=True)
    assert live.scene_reader.read_hrefs == []
    assert live.wo_reader.read_hrefs == []
    assert live.lookup.calls == []


def test_probe_raises_before_any_read_when_the_grid_epsg_is_wrong() -> None:
    grid = replace(GRID, epsg=32751)
    live = _live(scene_reader=FakeSceneReader(grid=grid))
    with pytest.raises(SceneGridError, match="grid EPSG 32751"):
        live.measurer.probe(SCENE, keep_pixels=False)
    assert live.scene_reader.read_hrefs == []


def test_probe_raises_before_any_read_when_the_scaling_disagrees_with_esa() -> None:
    text = ESA_XML.replace(">10000<", ">1000<")
    live = _live(scene_reader=FakeSceneReader(text=text))
    with pytest.raises(ScalingMismatch):
        live.measurer.probe(SCENE, keep_pixels=True)
    assert live.scene_reader.read_hrefs == []
    assert live.lookup.calls == []


# read_clear_inputs and count_setting


def _planned() -> Any:
    from wetland_change.windows import plan_window

    planned = plan_window(POLYGON_GEOMETRY, GRID)
    assert planned is not None
    return planned


def test_read_clear_inputs_reads_exactly_four_hrefs_with_the_stack_values() -> None:
    reader = FakeSceneReader()
    inputs = confirm.read_clear_inputs(SCENE, _planned(), reader)
    assert SCENE.bands["red"].href not in reader.read_hrefs
    assert len(reader.read_hrefs) == 4
    assert inputs.scl.dtype == np.uint8
    for array in (inputs.green, inputs.nir, inputs.swir16, inputs.scl):
        assert array.shape == (48, 48)
    # The window starts at full-grid row 8, column 8.
    assert inputs.scl[0, 0] == 6
    assert inputs.scl[0, 40] == 4
    assert inputs.scl[10, 34] == 9
    assert inputs.green.dtype == np.float32
    assert float(inputs.green[0, 0]) == pytest.approx(0.05)
    assert float(inputs.green[10, 10]) == pytest.approx(0.10)
    assert float(inputs.swir16[0, 0]) == pytest.approx(0.20)
    assert float(inputs.swir16[10, 10]) == pytest.approx(0.02)


@pytest.mark.parametrize("band", ["green", "nir", "swir16", "scl"])
def test_read_clear_inputs_rejects_an_array_of_the_wrong_shape(band: str) -> None:
    arrays = _scene_arrays()
    arrays[band] = arrays[band][:20, :20]
    with pytest.raises(ValueError, match=f"{band} window shape"):
        confirm.read_clear_inputs(SCENE, _planned(), FakeSceneReader(arrays))


def _pixels() -> Any:
    probe = _live().measurer.probe(SCENE, keep_pixels=True)
    assert probe.pixels is not None
    return probe.pixels


def test_count_setting_at_the_global_setting_matches_the_hand_counts() -> None:
    counts = confirm.count_setting(_pixels(), confirm.GLOBAL_SETTING)
    assert counts == confirm.Counts(
        n_mutually_clear=1808,
        a_pipeline_only=704,
        b_wo_only=232,
        pipeline_wet=1024,
        wo_wet=552,
    )


@pytest.mark.parametrize(
    "label", ["-0.10", "-0.05", "+0.00", "+0.05", "+0.10", "+0.15", "+0.20"]
)
def test_count_setting_gives_the_same_counts_at_every_mndwi_threshold(
    label: str,
) -> None:
    counts = confirm.count_setting(_pixels(), confirm.setting_from_label(label))
    assert (counts.pipeline_wet, counts.a_pipeline_only, counts.b_wo_only) == (
        1024,
        704,
        232,
    )


def test_count_setting_at_scl6_counts_the_clear_water_class_pixels() -> None:
    counts = confirm.count_setting(_pixels(), confirm.SCL6_SETTING)
    assert counts.n_mutually_clear == 1808
    assert counts.pipeline_wet == 904
    assert counts.wo_wet == 552
    assert counts.a_pipeline_only == 352
    assert counts.b_wo_only == 0


def test_count_setting_with_no_wo_wet_pixels_has_a_equal_to_pipeline_wet() -> None:
    pixels = replace(_pixels(), wo=np.zeros((48, 48), dtype=np.uint8))
    counts = confirm.count_setting(pixels, confirm.GLOBAL_SETTING)
    assert counts.n_mutually_clear == 1808
    assert counts.b_wo_only == 0
    assert counts.wo_wet == 0
    assert counts.pipeline_wet == 1024
    assert counts.a_pipeline_only == 1024


def test_count_setting_with_all_wo_wet_pixels_has_b_equal_to_the_dry_remainder() -> (
    None
):
    pixels = replace(_pixels(), wo=np.full((48, 48), 128, dtype=np.uint8))
    counts = confirm.count_setting(pixels, confirm.GLOBAL_SETTING)
    assert counts.a_pipeline_only == 0
    assert counts.wo_wet == 1808
    assert counts.b_wo_only == 1808 - 1024


def test_live_measurer_count_returns_the_count_of_the_probe_pixels() -> None:
    live = _live()
    probe = live.measurer.probe(SCENE, keep_pixels=True)
    counts = live.measurer.count(probe, confirm.GLOBAL_SETTING)
    assert counts == confirm.count_setting(probe.pixels, confirm.GLOBAL_SETTING)
    assert counts.n_mutually_clear == probe.n_mutually_clear


def test_live_measurer_count_rejects_a_probe_without_pixels() -> None:
    live = _live()
    probe = live.measurer.probe(SCENE, keep_pixels=False)
    with pytest.raises(ValueError, match=SCENE.item_id):
        live.measurer.count(probe, confirm.GLOBAL_SETTING)


# Fakes for the orchestration tests


def _scene_from_id(item_id: str) -> Any:
    day = confirm.date_from_item_id(item_id)
    assert day is not None
    return replace(
        SCENE,
        item_id=item_id,
        datetime=datetime(day.year, day.month, day.day, 2, 20, tzinfo=UTC),
    )


def _row_probe(item_id: str, *, n: int = 1000) -> Any:
    day = confirm.date_from_item_id(item_id)
    return confirm.ItemProbe(
        item_id=item_id,
        pass_date=day,
        tile="50HLJ",
        drop_reason=None,
        wo_href=f"https://example.test/wo/{item_id}.tif",
        scene_epsg=32750,
        wo_epsg=32750,
        n_mutually_clear=n,
    )


def _dropped_probe(item_id: str, reason: Any, *, n: int | None = None) -> Any:
    return confirm.ItemProbe(
        item_id=item_id,
        pass_date=confirm.date_from_item_id(item_id),
        tile="50HLJ",
        drop_reason=reason,
        wo_href=None,
        wo_epsg=None,
        scene_epsg=32750,
        n_mutually_clear=n,
    )


def _fake_counts(item_ids: Sequence[str]) -> dict[tuple[str, str], Any]:
    return {
        (item_id, label): confirm.Counts(
            n_mutually_clear=1000,
            a_pipeline_only=a,
            b_wo_only=b,
            pipeline_wet=500 + a - b,
            wo_wet=500,
        )
        for item_id in item_ids
        for label, (a, b) in GOOD_PAIRS.items()
    }


def _seen_record(item_id: str) -> Any:
    return confirm.RecordedSeen(
        item_id=item_id,
        pass_date=confirm.date_from_item_id(item_id),
        n_mutually_clear=1000,
        gap_pp=6.0,
        source="synthetic",
    )


class FakeMeasurer:
    """Returns canned probes and counts, and records every call."""

    def __init__(
        self,
        probes: Mapping[str, Any],
        counts: Mapping[tuple[str, str], Any],
        *,
        kept_probes: Mapping[str, Any] | None = None,
    ) -> None:
        self.probes = dict(probes)
        self.counts = dict(counts)
        self.kept_probes = dict(kept_probes or {})
        self.probe_calls: list[tuple[str, bool]] = []
        self.count_calls: list[tuple[str, str]] = []

    def probe(self, scene: Any, *, keep_pixels: bool) -> Any:
        self.probe_calls.append((scene.item_id, keep_pixels))
        if keep_pixels and scene.item_id in self.kept_probes:
            return self.kept_probes[scene.item_id]
        return self.probes[scene.item_id]

    def count(self, probe: Any, setting: Any) -> Any:
        self.count_calls.append((probe.item_id, setting.label))
        return self.counts[(probe.item_id, setting.label)]


SEEN_PAIR = (SEEN_ITEMS[0], SEEN_ITEMS[6])
DROPPED_ID = "S2C_T50HLJ_20261125T031500_L2A"
REJECTED_ID = "S2B_T50HLJ_20261130T022009_L2A"
REJECTED_REASON = "ItemGuardError: missing asset"


class Scenario(NamedTuple):
    inputs: Any
    measurer: FakeMeasurer
    confirm_ids: list[str]


def _scenario(
    *, dates: Sequence[date] = CONFIRM_DATES, extras: bool = False
) -> Scenario:
    seen_ids = list(SEEN_PAIR)
    confirm_ids = [
        _confirm_id(index, pass_date) for index, pass_date in enumerate(dates)
    ]
    probes = {item_id: _row_probe(item_id) for item_id in [*seen_ids, *confirm_ids]}
    scenes = [_scene_from_id(item_id) for item_id in confirm_ids]
    rejected: tuple[tuple[str, str], ...] = ()
    if extras:
        probes[DROPPED_ID] = _dropped_probe(DROPPED_ID, confirm.DropReason.NO_WO_ITEM)
        scenes.append(_scene_from_id(DROPPED_ID))
        rejected = ((REJECTED_ID, REJECTED_REASON),)
    measurer = FakeMeasurer(probes, _fake_counts([*seen_ids, *confirm_ids]))
    inputs = confirm.LiveInputs(
        recorded=tuple(_seen_record(item_id) for item_id in seen_ids),
        seen_scenes={item_id: _scene_from_id(item_id) for item_id in seen_ids},
        seen_rejected={},
        confirm_scenes=tuple(scenes),
        confirm_rejected=rejected,
        measurer=measurer,
    )
    return Scenario(inputs, measurer, confirm_ids)


# run_gate


def _gate(scenario: Scenario) -> Any:
    inputs = scenario.inputs
    return confirm.run_gate(
        recorded=inputs.recorded,
        seen_scenes=inputs.seen_scenes,
        seen_rejected=inputs.seen_rejected,
        measurer=inputs.measurer,
    )


def test_run_gate_reproduces_both_seen_rows_and_keeps_their_probes() -> None:
    scenario = _scenario()
    gate = _gate(scenario)
    assert gate.result.passed
    assert gate.result.reproduced_ids == SEEN_PAIR
    assert list(gate.probes) == list(SEEN_PAIR)
    assert gate.probes[SEEN_ITEMS[0]] is scenario.measurer.probes[SEEN_ITEMS[0]]
    assert scenario.measurer.probe_calls == [(item_id, True) for item_id in SEEN_PAIR]
    assert scenario.measurer.count_calls == [
        (item_id, "-0.10") for item_id in SEEN_PAIR
    ]


def test_run_gate_leaves_out_a_seen_row_without_a_wo_item_and_still_passes() -> None:
    scenario = _scenario()
    scenario.measurer.probes[SEEN_ITEMS[0]] = _dropped_probe(
        SEEN_ITEMS[0], confirm.DropReason.NO_WO_ITEM
    )
    gate = _gate(scenario)
    assert gate.result.passed
    first, second = gate.result.rows
    assert (first.status, first.reason) == (confirm.GateStatus.LEFT_OUT, "no WO item")
    assert second.status is confirm.GateStatus.REPRODUCED
    assert list(gate.probes) == [SEEN_ITEMS[6]]
    assert scenario.measurer.count_calls == [(SEEN_ITEMS[6], "-0.10")]


def test_run_gate_fails_a_seen_row_the_scenes_do_not_return() -> None:
    scenario = _scenario()
    seen_scenes = dict(scenario.inputs.seen_scenes)
    del seen_scenes[SEEN_ITEMS[6]]
    gate = confirm.run_gate(
        recorded=scenario.inputs.recorded,
        seen_scenes=seen_scenes,
        seen_rejected={},
        measurer=scenario.measurer,
    )
    assert not gate.result.passed
    failed = gate.result.rows[1]
    assert failed.status is confirm.GateStatus.FAILED
    assert failed.reason == "not returned by discover"
    assert scenario.measurer.probe_calls == [(SEEN_ITEMS[0], True)]


def test_run_gate_fails_a_seen_row_that_discover_rejected() -> None:
    scenario = _scenario()
    gate = confirm.run_gate(
        recorded=scenario.inputs.recorded,
        seen_scenes=scenario.inputs.seen_scenes,
        seen_rejected={SEEN_ITEMS[0]: "ItemGuardError: x"},
        measurer=scenario.measurer,
    )
    assert not gate.result.passed
    failed = gate.result.rows[0]
    assert failed.status is confirm.GateStatus.FAILED
    assert failed.reason == "rejected by discover: ItemGuardError: x"
    assert (SEEN_ITEMS[0], True) not in scenario.measurer.probe_calls


@pytest.mark.parametrize(
    ("probe", "reason"),
    [
        (
            _dropped_probe(SEEN_ITEMS[6], confirm.DropReason.GRID_DIFFERS),
            "grid differs",
        ),
        (
            _dropped_probe(SEEN_ITEMS[6], confirm.DropReason.NO_WINDOW),
            "no window for ramsar-21",
        ),
        (
            _dropped_probe(SEEN_ITEMS[6], confirm.DropReason.TOO_FEW, n=49),
            "fewer than 100 mutually clear pixels: n_mutually_clear 49",
        ),
    ],
    ids=["grid-differs", "no-window", "too-few"],
)
def test_run_gate_fails_a_seen_row_dropped_for_any_reason_but_no_wo_item(
    probe: Any, reason: str
) -> None:
    scenario = _scenario()
    scenario.measurer.probes[SEEN_ITEMS[6]] = probe
    gate = _gate(scenario)
    assert not gate.result.passed
    failed = gate.result.rows[1]
    assert (failed.status, failed.reason) == (confirm.GateStatus.FAILED, reason)
    assert list(gate.probes) == [SEEN_ITEMS[0]]


def test_run_gate_fails_a_seen_row_whose_n_differs_from_the_record() -> None:
    scenario = _scenario()
    scenario.measurer.probes[SEEN_ITEMS[6]] = _row_probe(SEEN_ITEMS[6], n=999)
    scenario.measurer.counts[(SEEN_ITEMS[6], "-0.10")] = confirm.Counts(
        n_mutually_clear=999,
        a_pipeline_only=60,
        b_wo_only=0,
        pipeline_wet=560,
        wo_wet=500,
    )
    gate = _gate(scenario)
    assert not gate.result.passed
    failed = gate.result.rows[1]
    assert failed.status is confirm.GateStatus.FAILED
    assert failed.reason == "n_mutually_clear 999 differs from recorded 1000"
    assert list(gate.probes) == [SEEN_ITEMS[0]]
    assert {label for _, label in scenario.measurer.count_calls} == {"-0.10"}


# probe_sample


def _probe_sample(scenario: Scenario) -> Any:
    inputs = scenario.inputs
    return confirm.probe_sample(
        scenes=inputs.confirm_scenes,
        rejected=inputs.confirm_rejected,
        measurer=scenario.measurer,
    )


def _seven_day_scenario() -> Scenario:
    dates = [*CONFIRM_DATES, date(2026, 12, 16)]
    return _scenario(dates=dates)


def test_probe_sample_closes_on_the_sixth_date_and_never_probes_the_seventh() -> None:
    scenario = _seven_day_scenario()
    sample = _probe_sample(scenario)
    seventh = scenario.confirm_ids[6]
    assert sample.close == confirm.SampleClose(CONFIRM_DATES[5], True)
    assert [entry.item_id for entry in sample.entries] == scenario.confirm_ids
    assert [entry.drop_reason for entry in sample.entries] == [None] * 6 + [
        confirm.DropReason.AFTER_CLOSE
    ]
    assert sample.entries[6].pass_date == date(2026, 12, 16)
    assert sample.entries[6].tile == "50HLJ"
    assert seventh not in [item_id for item_id, _ in scenario.measurer.probe_calls]
    assert [scene.item_id for scene in sample.row_scenes] == scenario.confirm_ids[:6]
    assert dict(sample.row_counts) == dict.fromkeys(scenario.confirm_ids[:6], 1000)


def test_probe_sample_probes_every_scene_on_the_closing_date_in_id_order() -> None:
    days = [date(2026, 11, 16), date(2026, 11, 21), date(2026, 11, 26)]
    ids = {
        days[0]: ["S2A_T50HLJ_20261116T022000_L2A", "S2B_T50HLJ_20261116T032000_L2A"],
        days[1]: ["S2A_T50HLJ_20261121T022000_L2A", "S2B_T50HLJ_20261121T032000_L2A"],
        days[2]: [
            "S2A_T50HLJ_20261126T022000_L2A",
            "S2B_T50HLJ_20261126T032000_L2A",
            "S2C_T50HLJ_20261126T042000_L2A",
        ],
    }
    later = "S2A_T50HLJ_20261201T022000_L2A"
    every = [item_id for items in ids.values() for item_id in items]
    probes = {item_id: _row_probe(item_id) for item_id in every}
    measurer = FakeMeasurer(probes, {})
    scenes = [_scene_from_id(item_id) for item_id in [later, *reversed(every)]]
    sample = confirm.probe_sample(scenes=scenes, rejected=(), measurer=measurer)
    assert sample.close == confirm.SampleClose(days[2], True)
    assert measurer.probe_calls == [(item_id, False) for item_id in every]
    assert [entry.item_id for entry in sample.entries] == [*every, later]
    assert sample.entries[-1].drop_reason is confirm.DropReason.AFTER_CLOSE
    assert len(sample.row_scenes) == 7


def test_probe_sample_lists_every_dropped_item_with_its_reason_and_no_count() -> None:
    scenario = _scenario(extras=True)
    sample = _probe_sample(scenario)
    dropped = [entry for entry in sample.entries if entry.item_id == DROPPED_ID]
    assert len(dropped) == 1
    assert dropped[0].drop_reason is confirm.DropReason.NO_WO_ITEM
    assert dropped[0].pass_date == date(2026, 11, 25)
    assert dropped[0].detail == ""
    assert DROPPED_ID not in sample.row_counts
    assert sample.close == confirm.SampleClose(CONFIRM_DATES[5], True)


def test_probe_sample_records_a_too_few_item_without_its_count() -> None:
    item_id = "S2A_T50HLJ_20261118T022000_L2A"
    probes = {item_id: _dropped_probe(item_id, confirm.DropReason.TOO_FEW, n=49)}
    sample = confirm.probe_sample(
        scenes=[_scene_from_id(item_id)],
        rejected=(),
        measurer=FakeMeasurer(probes, {}),
    )
    (entry,) = sample.entries
    assert entry.drop_reason is confirm.DropReason.TOO_FEW
    assert entry.status_text == "dropped: fewer than 100 mutually clear pixels"
    assert sample.close == confirm.SampleClose(date(2026, 12, 31), False)
    assert sample.row_scenes == ()


def test_probe_sample_lists_rejected_items_after_the_probed_ones_sorted_by_id() -> None:
    scenario = _scenario(dates=CONFIRM_DATES[:2])
    rejected = (
        (REJECTED_ID, REJECTED_REASON),
        ("S2B_T50HLJ_20261118T022009_L2A", "ItemGuardError: a"),
        ("S2B_T50HLJ_BROKEN", "ItemGuardError: b"),
    )
    sample = confirm.probe_sample(
        scenes=scenario.inputs.confirm_scenes,
        rejected=rejected,
        measurer=scenario.measurer,
    )
    listed = [
        (entry.item_id, entry.pass_date, entry.tile, entry.drop_reason, entry.detail)
        for entry in sample.entries[2:]
    ]
    rejection = confirm.DropReason.REJECTED
    assert listed == [
        (
            "S2B_T50HLJ_20261118T022009_L2A",
            date(2026, 11, 18),
            None,
            rejection,
            "ItemGuardError: a",
        ),
        (REJECTED_ID, date(2026, 11, 30), None, rejection, REJECTED_REASON),
        ("S2B_T50HLJ_BROKEN", None, None, rejection, "ItemGuardError: b"),
    ]
    assert sample.close == confirm.SampleClose(date(2026, 12, 31), False)


def test_probe_sample_rejects_a_scene_dated_before_the_window() -> None:
    item_id = "S2B_T50HLJ_20261111T022009_L2A"
    with pytest.raises(ValueError, match=item_id):
        confirm.probe_sample(
            scenes=[_scene_from_id(item_id)],
            rejected=(),
            measurer=FakeMeasurer({}, {}),
        )


def test_probe_sample_rejects_a_scene_dated_after_the_window() -> None:
    item_id = "S2B_T50HLJ_20270101T022009_L2A"
    with pytest.raises(ValueError, match=item_id):
        confirm.probe_sample(
            scenes=[_scene_from_id(item_id)],
            rejected=(),
            measurer=FakeMeasurer({}, {}),
        )


def test_probe_sample_dates_a_scene_by_its_utc_acquisition_date() -> None:
    item_id = "S2B_T50HLJ_20261112T022009_L2A"
    scene = replace(
        _scene_from_id(item_id),
        datetime=datetime(2026, 11, 12, 5, 0, tzinfo=timezone(timedelta(hours=8))),
    )
    with pytest.raises(ValueError, match=item_id):
        confirm.probe_sample(scenes=[scene], rejected=(), measurer=FakeMeasurer({}, {}))


def test_probe_sample_rejects_a_duplicate_item_id() -> None:
    item_id = "S2B_T50HLJ_20261120T022009_L2A"
    scene = _scene_from_id(item_id)
    with pytest.raises(ValueError, match=f"duplicate.*{item_id}"):
        confirm.probe_sample(
            scenes=[scene, scene],
            rejected=(),
            measurer=FakeMeasurer({item_id: _row_probe(item_id)}, {}),
        )


def test_probe_sample_probes_without_pixels_only() -> None:
    scenario = _scenario(extras=True)
    _probe_sample(scenario)
    assert scenario.measurer.probe_calls
    assert all(not keep for _, keep in scenario.measurer.probe_calls)
    assert scenario.measurer.count_calls == []


def test_probe_sample_rejects_a_row_probe_without_its_values() -> None:
    item_id = "S2B_T50HLJ_20261120T022009_L2A"
    broken = replace(_row_probe(item_id), n_mutually_clear=None)
    with pytest.raises(ValueError, match=item_id):
        confirm.probe_sample(
            scenes=[_scene_from_id(item_id)],
            rejected=(),
            measurer=FakeMeasurer({item_id: broken}, {}),
        )


def test_probe_sample_logs_only_the_item_and_its_status(
    caplog: pytest.LogCaptureFixture,
) -> None:
    scenario = _scenario(dates=CONFIRM_DATES[:1], extras=True)
    with caplog.at_level(logging.INFO):
        _probe_sample(scenario)
    messages = [record.getMessage() for record in caplog.records]
    assert messages == [
        f"probed {scenario.confirm_ids[0]}: row",
        f"probed {DROPPED_ID}: dropped: no WO item",
    ]


# run_status


def test_run_status_prints_the_gate_and_the_sample_with_exit_zero() -> None:
    scenario = _scenario(dates=CONFIRM_DATES[:5], extras=True)
    outcome = confirm.run_status(scenario.inputs, today=date(2026, 12, 8))
    gate = confirm.GateResult(
        rows=tuple(
            confirm.compare_seen(
                _seen_record(item_id), scenario.measurer.counts[(item_id, "-0.10")]
            )
            for item_id in SEEN_PAIR
        )
    )
    entries = [
        confirm.SampleEntry(
            item_id=item_id,
            pass_date=pass_date,
            tile="50HLJ",
            drop_reason=None,
        )
        for item_id, pass_date in zip(scenario.confirm_ids, CONFIRM_DATES, strict=False)
    ]
    entries.insert(
        2,
        confirm.SampleEntry(
            item_id=DROPPED_ID,
            pass_date=date(2026, 11, 25),
            tile="50HLJ",
            drop_reason=confirm.DropReason.NO_WO_ITEM,
        ),
    )
    entries.append(
        confirm.SampleEntry(
            item_id=REJECTED_ID,
            pass_date=date(2026, 11, 30),
            tile=None,
            drop_reason=confirm.DropReason.REJECTED,
            detail=REJECTED_REASON,
        )
    )
    expected = confirm.format_status(
        gate=gate,
        entries=entries,
        close=confirm.SampleClose(date(2026, 12, 31), False),
        today=date(2026, 12, 8),
    )
    assert outcome.exit_code == confirm.EXIT_OK == 0
    assert outcome.text == expected
    assert outcome.rows == ()
    assert outcome.report is None


def test_run_status_never_counts_or_keeps_pixels_for_a_confirmatory_item() -> None:
    scenario = _scenario(extras=True)
    confirm.run_status(scenario.inputs, today=date(2026, 12, 20))
    confirmatory = {*scenario.confirm_ids, DROPPED_ID}
    assert {item_id for item_id, _ in scenario.measurer.count_calls} <= set(SEEN_PAIR)
    assert all(
        not keep
        for item_id, keep in scenario.measurer.probe_calls
        if item_id in confirmatory
    )
    assert {item_id for item_id, _ in scenario.measurer.probe_calls} >= confirmatory


def _failing_gate_scenario() -> Scenario:
    scenario = _scenario(extras=True)
    scenario.measurer.probes[SEEN_ITEMS[6]] = _dropped_probe(
        SEEN_ITEMS[6], confirm.DropReason.GRID_DIFFERS
    )
    return scenario


def test_run_status_with_a_failing_gate_exits_three_and_reads_no_sample() -> None:
    scenario = _failing_gate_scenario()
    outcome = confirm.run_status(scenario.inputs, today=date(2026, 12, 8))
    assert outcome.exit_code == confirm.EXIT_GATE_FAILED == 3
    assert "gate: fail" in outcome.text.splitlines()
    assert outcome.text.splitlines()[-1] == confirm.GATE_FAILED_LINE
    assert "item " not in outcome.text
    probed = {item_id for item_id, _ in scenario.measurer.probe_calls}
    assert probed == set(SEEN_PAIR)
    assert outcome.rows == ()
    assert outcome.report is None


# run_decision


def _decide(scenario: Scenario, *, today: date, last_status_text: str = "") -> Any:
    return confirm.run_decision(
        scenario.inputs, today=today, last_status_text=last_status_text
    )


def _confirmatory_ids(scenario: Scenario) -> set[str]:
    return {*scenario.confirm_ids, DROPPED_ID, REJECTED_ID}


@pytest.mark.parametrize(
    ("dates", "today", "refusal"),
    [
        (
            CONFIRM_DATES[:5],
            date(2026, 12, 13),
            "decision refused: the sample has not closed",
        ),
        (
            CONFIRM_DATES,
            date(2026, 12, 12),
            "decision refused: too early, the earliest decision run is 2026-12-13",
        ),
    ],
    ids=["not-closed", "closed-but-too-early"],
)
def test_run_decision_refuses_before_the_closing_date_plus_two_days(
    dates: Sequence[date], today: date, refusal: str
) -> None:
    scenario = _scenario(dates=dates, extras=True)
    outcome = _decide(scenario, today=today)
    assert outcome.exit_code == confirm.EXIT_NOT_ALLOWED == 4
    assert outcome.rows == ()
    assert outcome.report is None
    assert outcome.text.endswith(f"{refusal}\n")
    assert outcome.text.startswith(confirm.STATUS_TITLE)
    assert "decision run allowed today: no" in outcome.text.splitlines()
    assert {item_id for item_id, _ in scenario.measurer.count_calls} <= set(SEEN_PAIR)
    assert all(
        not keep
        for item_id, keep in scenario.measurer.probe_calls
        if item_id in _confirmatory_ids(scenario)
    )


def test_run_decision_with_a_failing_gate_exits_three_and_reads_no_sample() -> None:
    scenario = _failing_gate_scenario()
    outcome = _decide(scenario, today=date(2026, 12, 20))
    assert outcome.exit_code == confirm.EXIT_GATE_FAILED
    assert outcome.rows == ()
    assert outcome.report is None
    assert outcome.text.splitlines()[-1] == confirm.GATE_FAILED_LINE
    assert {item_id for item_id, _ in scenario.measurer.probe_calls} == set(SEEN_PAIR)


def _allowed_scenario() -> Scenario:
    scenario = _scenario(extras=True)
    scenario.measurer.probes[SEEN_ITEMS[0]] = _dropped_probe(
        SEEN_ITEMS[0], confirm.DropReason.NO_WO_ITEM
    )
    return scenario


ALLOWED_TODAY = date(2026, 12, 13)


def test_run_decision_counts_every_row_at_all_eight_settings() -> None:
    scenario = _allowed_scenario()
    outcome = _decide(scenario, today=ALLOWED_TODAY)
    assert outcome.exit_code == confirm.EXIT_OK
    counted = {*scenario.confirm_ids, SEEN_ITEMS[6]}
    expected = {(item_id, label) for item_id in counted for label in LABELS}
    assert set(scenario.measurer.count_calls) == expected
    assert len(scenario.measurer.count_calls) == len(expected) + 1
    assert not any(
        item_id == SEEN_ITEMS[0] for item_id, _ in scenario.measurer.count_calls
    )
    assert DROPPED_ID not in {item_id for item_id, _ in scenario.measurer.count_calls}


def test_run_decision_reprobes_each_row_scene_with_pixels_exactly_once() -> None:
    scenario = _allowed_scenario()
    _decide(scenario, today=ALLOWED_TODAY)
    kept = [item_id for item_id, keep in scenario.measurer.probe_calls if keep]
    assert sorted(kept) == sorted([*SEEN_PAIR, *scenario.confirm_ids])
    unkept = [item_id for item_id, keep in scenario.measurer.probe_calls if not keep]
    assert sorted(unkept) == sorted([*scenario.confirm_ids, DROPPED_ID])


def test_run_decision_rows_hold_eight_settings_per_item_with_the_probe_sources() -> (
    None
):
    scenario = _allowed_scenario()
    outcome = _decide(scenario, today=ALLOWED_TODAY)
    assert len(outcome.rows) == 8 * 7
    seen_rows = outcome.rows[:8]
    assert {row.role for row in seen_rows} == {confirm.Role.SEEN}
    assert {row.item_id for row in seen_rows} == {SEEN_ITEMS[6]}
    assert [row.setting.label for row in seen_rows] == LABELS
    confirmatory = outcome.rows[8:]
    assert {row.role for row in confirmatory} == {confirm.Role.CONFIRMATORY}
    assert [row.item_id for row in confirmatory[::8]] == scenario.confirm_ids
    first = confirmatory[0]
    assert first.pass_date == CONFIRM_DATES[0]
    assert first.tile == "50HLJ"
    assert first.wo_href == f"https://example.test/wo/{scenario.confirm_ids[0]}.tif"
    assert (first.scene_epsg, first.wo_epsg) == (32750, 32750)
    assert first.counts == scenario.measurer.counts[(scenario.confirm_ids[0], "-0.10")]


def test_run_decision_report_ends_with_the_outcome_lines_of_decide() -> None:
    scenario = _allowed_scenario()
    outcome = _decide(scenario, today=ALLOWED_TODAY)
    by_role = confirm.split_roles(outcome.rows)
    decision = confirm.decide(by_role.confirmatory, by_role.seen)
    assert outcome.text == outcome.report
    lines = outcome.report.splitlines()
    assert tuple(lines[-3:]) == confirm.outcome_lines(decision)
    assert lines[-3] == "ramsar-21 water setting: override"
    assert lines[-1] == "ramsar-21 override: mndwi above 0.05, agreement_min 0.96"
    assert "decision run date (UTC): 2026-12-13" in lines
    assert "closing date: 2026-12-11 (minimum met)" in lines
    assert f"item {DROPPED_ID} 2026-11-25 dropped: no WO item" in lines
    assert (
        f"item {REJECTED_ID} 2026-11-30 dropped: rejected by discover: "
        f"{REJECTED_REASON}" in lines
    )
    assert (
        "gate S2B_T50HLJ_20260912T022111_L2A 2026-09-12 left out: no WO item" in lines
    )


def test_run_decision_without_a_status_difference_prints_none() -> None:
    previous = confirm.run_status(
        _scenario(extras=True).inputs, today=date(2026, 12, 12)
    )
    scenario = _allowed_scenario()
    outcome = _decide(scenario, today=ALLOWED_TODAY, last_status_text=previous.text)
    lines = outcome.report.splitlines()
    start = lines.index("== Differences from the last status run ==") + 1
    assert lines[start : start + 2] == ["none", ""]


def test_run_decision_reports_an_item_missing_from_the_last_status_as_added() -> None:
    previous = confirm.run_status(
        _scenario(extras=True).inputs, today=date(2026, 12, 12)
    )
    scenario = _allowed_scenario()
    added = scenario.confirm_ids[2]
    trimmed = "".join(
        line
        for line in previous.text.splitlines(keepends=True)
        if not line.startswith(f"item {added} ")
    )
    outcome = _decide(scenario, today=ALLOWED_TODAY, last_status_text=trimmed)
    lines = outcome.report.splitlines()
    assert f"added {added}: 2026-11-26 row" in lines


@pytest.mark.parametrize(
    "replacement",
    [
        _row_probe("S2C_T50HLJ_20261116T000000_L2A", n=999),
        _dropped_probe("S2C_T50HLJ_20261116T000000_L2A", confirm.DropReason.NO_WO_ITEM),
    ],
    ids=["different-n", "not-a-row"],
)
def test_run_decision_raises_when_the_reprobe_differs_from_the_status_probe(
    replacement: Any,
) -> None:
    scenario = _allowed_scenario()
    scenario.measurer.kept_probes[scenario.confirm_ids[0]] = replacement
    with pytest.raises(RuntimeError, match=scenario.confirm_ids[0]) as error:
        _decide(scenario, today=ALLOWED_TODAY)
    assert "1000" in str(error.value)


def test_run_decision_with_five_rows_after_the_window_end_is_inconclusive() -> None:
    scenario = _scenario(dates=CONFIRM_DATES[:5])
    outcome = _decide(scenario, today=date(2027, 1, 2))
    assert outcome.exit_code == confirm.EXIT_OK
    lines = outcome.report.splitlines()
    assert "Inconclusive: yes" in lines
    assert lines[-1] == "Failed rules: R1"
    assert "closing date: 2026-12-31 (window end)" in lines


# check_config


def test_check_config_accepts_the_repository_config() -> None:
    confirm.check_config(load_config(confirm.REPO / "config" / "pipeline.toml"))


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ("threshold = -0.1\n", "threshold = -0.05\n", "water.threshold"),
        ("cloud_cover_max = 20.0", "cloud_cover_max = 30.0", "stac.cloud_cover_max"),
        ("min_clear_pixels = 100", "min_clear_pixels = 50", "verify.min_clear_pixels"),
        ('[water]\nmethod = "mndwi"', '[water]\nmethod = "ndwi"', "water.method"),
        (
            "agreement_min = 0.91\nmin_valid",
            "agreement_min = 0.90\nmin_valid",
            "water.agreement_min",
        ),
    ],
)
def test_check_config_rejects_a_changed_pre_registered_value(
    tmp_path: Path, old: str, new: str, field: str
) -> None:
    text = (confirm.REPO / "config" / "pipeline.toml").read_text(encoding="utf-8")
    assert text.count(old) == 1
    path = tmp_path / "pipeline.toml"
    path.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(ValueError, match=field):
        confirm.check_config(load_config(path))


@pytest.mark.parametrize(
    ("section", "update", "field"),
    [
        ("stac", {"collection": "sentinel-2-l2a"}, "stac.collection"),
        ("aoi", {"operation_epsg": 32749}, "aoi.operation_epsg"),
    ],
)
def test_check_config_rejects_a_changed_collection_or_operation_epsg(
    section: str, update: dict[str, Any], field: str
) -> None:
    config = load_config(confirm.REPO / "config" / "pipeline.toml")
    changed = config.model_copy(
        update={section: getattr(config, section).model_copy(update=update)}
    )
    with pytest.raises(ValueError, match=field):
        confirm.check_config(changed)


def test_check_config_ignores_the_overrides() -> None:
    config = load_config(confirm.REPO / "config" / "pipeline.toml")
    water = config.water.model_copy(update={"overrides": {}})
    confirm.check_config(config.model_copy(update={"water": water}))


# build_parser and main


def test_build_parser_requires_ramsar_for_status() -> None:
    with pytest.raises(SystemExit):
        confirm.build_parser().parse_args(["status"])


def test_build_parser_requires_a_mode() -> None:
    with pytest.raises(SystemExit):
        confirm.build_parser().parse_args([])


def test_build_parser_requires_last_status_for_decide() -> None:
    with pytest.raises(SystemExit):
        confirm.build_parser().parse_args(["decide", "--ramsar", "a.geojson"])


def test_build_parser_gives_decide_the_default_output_paths() -> None:
    args = confirm.build_parser().parse_args(
        ["decide", "--ramsar", "a.geojson", "--last-status", "status.txt"]
    )
    assert args.mode == "decide"
    assert args.ramsar == Path("a.geojson")
    assert args.last_status == Path("status.txt")
    assert args.out == confirm.DEFAULT_OUT
    assert args.report == confirm.DEFAULT_REPORT
    assert args.out.name == "2026-11-12-ramsar-21-confirm.csv"
    assert args.report.name == "2026-11-12-ramsar-21-confirm.txt"


def test_build_parser_status_takes_only_the_ramsar_path() -> None:
    args = confirm.build_parser().parse_args(["status", "--ramsar", "a.geojson"])
    assert args.mode == "status"
    assert args.ramsar == Path("a.geojson")
    assert not hasattr(args, "out")


def _patch_inputs(monkeypatch: pytest.MonkeyPatch, scenario: Scenario) -> list[Path]:
    opened: list[Path] = []

    def fake_open(ramsar_path: Path) -> Any:
        opened.append(ramsar_path)
        return scenario.inputs

    monkeypatch.setattr(confirm, "open_live_inputs", fake_open)
    return opened


def _decide_argv(tmp_path: Path, last_status: Path) -> list[str]:
    return [
        "decide",
        "--ramsar",
        str(tmp_path / "ramsar.geojson"),
        "--last-status",
        str(last_status),
        "--out",
        str(tmp_path / "out.csv"),
        "--report",
        str(tmp_path / "report.txt"),
    ]


def _last_status_file(tmp_path: Path) -> Path:
    previous = confirm.run_status(
        _scenario(extras=True).inputs, today=date(2026, 12, 12)
    )
    path = tmp_path / "last-status.txt"
    path.write_text(previous.text, encoding="utf-8")
    return path


def test_main_decide_when_allowed_writes_the_csv_and_the_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    last_status = _last_status_file(tmp_path)
    opened = _patch_inputs(monkeypatch, _allowed_scenario())
    code = confirm.main(
        _decide_argv(tmp_path, last_status), today=lambda: ALLOWED_TODAY
    )
    expected = _decide(
        _allowed_scenario(),
        today=ALLOWED_TODAY,
        last_status_text=last_status.read_text(encoding="utf-8"),
    )
    assert code == 0
    assert opened == [tmp_path / "ramsar.geojson"]
    assert (tmp_path / "report.txt").read_text(encoding="utf-8") == expected.report
    rows = confirm.load_rows(tmp_path / "out.csv")
    assert len(rows) == 56
    assert {(row.role, row.item_id, row.setting.label) for row in rows} == {
        (row.role, row.item_id, row.setting.label) for row in expected.rows
    }
    assert capsys.readouterr().out == expected.text


def test_main_decide_when_refused_returns_four_and_writes_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    last_status = _last_status_file(tmp_path)
    _patch_inputs(monkeypatch, _scenario(extras=True))
    code = confirm.main(
        _decide_argv(tmp_path, last_status), today=lambda: date(2026, 12, 12)
    )
    assert code == 4
    assert sorted(path.name for path in tmp_path.iterdir()) == [last_status.name]
    assert capsys.readouterr().out.endswith(
        "decision refused: too early, the earliest decision run is 2026-12-13\n"
    )


def test_main_decide_with_a_failing_gate_returns_three_and_writes_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    last_status = _last_status_file(tmp_path)
    _patch_inputs(monkeypatch, _failing_gate_scenario())
    code = confirm.main(
        _decide_argv(tmp_path, last_status), today=lambda: ALLOWED_TODAY
    )
    assert code == 3
    assert sorted(path.name for path in tmp_path.iterdir()) == [last_status.name]


def test_main_status_prints_the_status_and_writes_no_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    opened = _patch_inputs(monkeypatch, _scenario(dates=CONFIRM_DATES[:5], extras=True))
    code = confirm.main(
        ["status", "--ramsar", str(tmp_path / "ramsar.geojson")],
        today=lambda: date(2026, 12, 8),
    )
    expected = confirm.run_status(
        _scenario(dates=CONFIRM_DATES[:5], extras=True).inputs, today=date(2026, 12, 8)
    )
    assert code == 0
    assert opened == [tmp_path / "ramsar.geojson"]
    assert list(tmp_path.iterdir()) == []
    assert capsys.readouterr().out == expected.text


def test_main_decide_reads_the_last_status_before_any_network_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = _patch_inputs(monkeypatch, _allowed_scenario())
    with pytest.raises(FileNotFoundError):
        confirm.main(
            _decide_argv(tmp_path, tmp_path / "missing.txt"),
            today=lambda: ALLOWED_TODAY,
        )
    assert opened == []


def test_main_writes_nothing_when_a_decision_run_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    last_status = _last_status_file(tmp_path)
    scenario = _allowed_scenario()
    scenario.measurer.kept_probes[scenario.confirm_ids[0]] = _row_probe(
        scenario.confirm_ids[0], n=999
    )
    _patch_inputs(monkeypatch, scenario)
    with pytest.raises(RuntimeError):
        confirm.main(_decide_argv(tmp_path, last_status), today=lambda: ALLOWED_TODAY)
    assert sorted(path.name for path in tmp_path.iterdir()) == [last_status.name]


@pytest.mark.parametrize("existing", ["out.csv", "report.txt"])
def test_main_decide_refuses_when_a_result_file_exists(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    existing: str,
) -> None:
    last_status = _last_status_file(tmp_path)
    opened = _patch_inputs(monkeypatch, _allowed_scenario())
    (tmp_path / existing).write_text("first decision", encoding="utf-8")
    code = confirm.main(
        _decide_argv(tmp_path, last_status), today=lambda: ALLOWED_TODAY
    )
    assert code == confirm.EXIT_RESULTS_EXIST == 5
    assert opened == []
    assert (tmp_path / existing).read_text(encoding="utf-8") == "first decision"
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(
        [last_status.name, existing]
    )
    assert str(tmp_path / existing) in capsys.readouterr().out


@pytest.mark.parametrize("default", ["DEFAULT_OUT", "DEFAULT_REPORT"])
def test_main_decide_refuses_when_a_default_result_file_exists(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    default: str,
) -> None:
    last_status = _last_status_file(tmp_path)
    opened = _patch_inputs(monkeypatch, _allowed_scenario())
    prior = tmp_path / "prior"
    prior.write_text("first decision", encoding="utf-8")
    monkeypatch.setattr(confirm, default, prior)
    code = confirm.main(
        _decide_argv(tmp_path, last_status), today=lambda: ALLOWED_TODAY
    )
    assert code == confirm.EXIT_RESULTS_EXIST
    assert opened == []
    assert prior.read_text(encoding="utf-8") == "first decision"
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(
        [last_status.name, "prior"]
    )
    assert str(prior) in capsys.readouterr().out


def test_main_status_ignores_existing_result_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_inputs(monkeypatch, _scenario(dates=CONFIRM_DATES[:5], extras=True))
    (tmp_path / "out.csv").write_text("x", encoding="utf-8")
    code = confirm.main(
        ["status", "--ramsar", str(tmp_path / "ramsar.geojson")],
        today=lambda: date(2026, 12, 8),
    )
    assert code == 0


def test_exit_codes_are_distinct() -> None:
    assert (
        confirm.EXIT_OK,
        confirm.EXIT_GATE_FAILED,
        confirm.EXIT_NOT_ALLOWED,
        confirm.EXIT_RESULTS_EXIST,
    ) == (0, 3, 4, 5)


def test_utc_today_is_a_date_in_utc() -> None:
    assert abs((confirm.utc_today() - datetime.now(UTC).date()).days) <= 1


# Import hygiene


def test_importing_the_script_does_no_network_or_file_io(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("I/O at import time")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(builtins, "open", refuse)
    monkeypatch.setattr(Path, "open", refuse)
    monkeypatch.setattr(Path, "read_text", refuse)
    monkeypatch.setattr(Path, "read_bytes", refuse)
    spec = importlib.util.spec_from_file_location("ramsar21_import_check", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["ramsar21_import_check"] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop("ramsar21_import_check", None)
    assert module.CANDIDATE_THRESHOLDS == (-0.05, 0.0, 0.05, 0.10, 0.15, 0.20)
    assert module.DEFAULT_OUT.name == "2026-11-12-ramsar-21-confirm.csv"
