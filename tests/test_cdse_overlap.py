"""Offline tests of the CDSE overlap script, loaded by path.

The script file name starts with digits, so it cannot be imported by name.
Nothing here reads a raster or touches the network.
"""

import ast
import copy
import csv
import dataclasses
import importlib.util
import itertools
import json
import math
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin
from shapely.geometry import box

import wetland_change.cli
from tests.cdse_support import load_cdse_fixture, local_paths
from tests.conftest import FIXTURE_DIR, load_fixture_item
from wetland_change.aoi import AoiPolygon
from wetland_change.config import WaterConfig, WaterSetting, load_config
from wetland_change.ledger import entry_for, write_ledger
from wetland_change.mask import CLEAR_BANDS, clear_mask
from wetland_change.outputs.geoparquet import write_observations
from wetland_change.raster.read import BandStack, RasterioReader
from wetland_change.raster.scaling import ScalingMismatch
from wetland_change.sources.cdse.adapter import scene_from_cdse_item
from wetland_change.sources.cdse.scope import AcquisitionKey
from wetland_change.sources.cdse.settings import load_cdse_settings
from wetland_change.stats import ObservationRow, water_pixels
from wetland_change.store import OutputStore
from wetland_change.windows import Grid

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "docs" / "research" / "2026-12-04-cdse-overlap.py"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("research_cdse_overlap", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # needed before exec so dataclasses resolve
    spec.loader.exec_module(module)
    return module


overlap = _load_script()

KEY = AcquisitionKey(datetime(2022, 12, 27, 2, 13, 41, tzinfo=UTC), 60, "50HMK")


def _row(
    a: int = 0,
    b: int = 0,
    n: int = 1000,
    *,
    ndvi: tuple[float | None, float | None] = (0.5, 0.5),
    layer: str = "ramsar",
    tile: str = "50HMK",
    polygon_id: str = "ramsar-21",
) -> Any:
    return overlap.MatchedRow(
        key=KEY._replace(tile=tile),
        layer=layer,
        polygon_id=polygon_id,
        c1_item_id="c1",
        cdse_item_id="cdse",
        counts=overlap.PixelCounts(a, b, n, 0, 0, 0, 0),
        ndvi_c1=ndvi[0],
        ndvi_cdse=ndvi[1],
        valid_fraction_c1=0.9,
        valid_fraction_cdse=0.9,
    )


def _spread(n_rows: int, n_acquisitions: int, **row: Any) -> list[Any]:
    """n_rows rows from _row(**row) on n_acquisitions distinct acquisitions."""
    base = _row(**row)
    return [
        dataclasses.replace(
            base,
            key=base.key._replace(
                sensed=base.key.sensed + timedelta(days=i % n_acquisitions)
            ),
        )
        for i in range(n_rows)
    ]


def test_exactly_one_script_and_help_exits_zero(tmp_path: Path) -> None:
    scripts = sorted((REPO / "docs" / "research").glob("*-cdse-overlap.py"))
    assert scripts == [SCRIPT]
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    for option in (
        "--c1-root",
        "--cdse-root",
        "--cdse-cache",
        "--out-csv",
        "--out-json",
    ):
        assert option in result.stdout


REQUIRED = {
    "--c1-root": "c1",
    "--cdse-root": "cdse",
    "--cdse-cache": "cache",
    "--out-csv": "o.csv",
    "--out-json": "o.json",
}


def _argv(skip: str | None = None) -> list[str]:
    out: list[str] = []
    for option, value in REQUIRED.items():
        if option != skip:
            out += [option, value]
    return out


@pytest.mark.parametrize("missing", sorted(REQUIRED))
def test_parser_requires_the_five_paths(missing: str) -> None:
    with pytest.raises(SystemExit):
        overlap.build_parser().parse_args(_argv(skip=missing))


def test_parser_values_and_defaults() -> None:
    args = overlap.build_parser().parse_args(_argv())
    assert args.c1_root == "c1"
    assert args.cdse_root == "cdse"
    assert args.cdse_cache == "cache"
    assert args.out_csv == Path("o.csv")
    assert args.out_json == Path("o.json")
    assert args.config == Path("config/pipeline.toml")
    assert args.cdse_config == Path("config/cdse-overlap.toml")


def test_docstring_gives_the_run_command() -> None:
    text = SCRIPT.read_text(encoding="utf-8")
    doc = ast.get_docstring(ast.parse(text))
    assert doc is not None
    assert "uv run python -I docs/research/2026-12-04-cdse-overlap.py" in doc
    for option in (*REQUIRED, "--config", "--cdse-config"):
        assert option in doc
    assert "Pre-registered rules (CDSE overlap, 2026-12-04)" in doc
    assert "Amendment (2026-12-04): minimum-sample floor" in doc
    assert "no minimum sample size" not in doc
    assert chr(0x2014) not in text


def test_thresholds_are_exact_decimals() -> None:
    assert overlap.O1_AGREEMENT_MIN == Fraction(49, 50)
    assert overlap.O2_GAP_PP_MAX == 5
    assert overlap.O2_SHARE_MIN == Fraction(19, 20)
    assert overlap.O3_NDVI_DIFF_MAX == Fraction(1, 50)
    assert overlap.MIN_CLEAR_PIXELS == 100
    assert overlap.VALID_FRACTION_MIN == 0.8
    assert overlap.MIN_MATCHED_ROWS == 30
    assert overlap.MIN_MATCHED_ACQUISITIONS == 10


def test_agreement_and_gap_are_fractions() -> None:
    agreement = overlap.row_agreement(2, 1, 6)
    gap = overlap.row_gap_pp(2, 1, 6)
    assert agreement == Fraction(1, 2)
    assert gap == Fraction(50, 3)
    assert isinstance(agreement, Fraction)
    assert isinstance(gap, Fraction)
    assert _row(2, 1, 6).agreement == 1 - Fraction(3, 6)
    assert _row(2, 1, 6).gap_pp == Fraction(50, 3)
    assert _row(tile="50JML").tile == "50JML"


def test_zero_n_stops() -> None:
    with pytest.raises(ValueError, match="n = 0"):
        overlap.row_agreement(0, 0, 0)
    with pytest.raises(ValueError, match="n = 0"):
        overlap.row_gap_pp(0, 0, 0)
    with pytest.raises(ValueError):
        overlap.evaluate([_row(0, 0, 0)])


@pytest.mark.parametrize("counts", [(-1, 0, 10), (0, -1, 10), (0, 0, -1), (6, 5, 10)])
def test_inconsistent_counts_are_refused(counts: tuple[int, int, int]) -> None:
    with pytest.raises(ValueError):
        overlap.row_agreement(*counts)
    with pytest.raises(ValueError):
        overlap.row_gap_pp(*counts)


def test_acquisition_label() -> None:
    assert overlap.acquisition_label(KEY) == "2022-12-27T02:13:41Z R060 T50HMK"


def test_o1_boundaries() -> None:
    on_edge = overlap.evaluate([_row(1, 1, 100)]).o1
    assert on_edge.value == Fraction(49, 50)
    assert on_edge.holds
    below = overlap.evaluate([_row(2, 1, 100)]).o1
    assert below.value == Fraction(97, 100)
    assert not below.holds
    just_below = overlap.evaluate([_row(201, 0, 10000)]).o1
    assert just_below.value == Fraction(9799, 10000)
    assert not just_below.holds


def test_o1_pools_by_counts() -> None:
    result = overlap.evaluate([_row(10, 0, 100), _row(0, 0, 900)]).o1
    assert result.value == Fraction(99, 100)
    assert result.holds
    assert result.detail == {"n_rows": 2, "sum_a_plus_b": 10, "sum_n": 1000}


def test_o2_gap_boundaries() -> None:
    assert overlap.gap_within(Fraction(5))
    assert overlap.gap_within(Fraction(-5))
    assert not overlap.gap_within(Fraction(501, 100))
    result = overlap.evaluate([_row(5, 0, 100), _row(0, 5, 100), _row(6, 0, 100)]).o2
    assert result.detail["rows_within"] == 2
    assert result.detail["n_rows"] == 3
    assert result.detail["gap_pp_max"] == 5.0


def test_o2_share_boundaries() -> None:
    twenty = [_row(0, 0, 100)] * 19 + [_row(6, 0, 100)]
    on_edge = overlap.rule_o2(twenty)
    assert on_edge.value == Fraction(19, 20)
    assert on_edge.holds
    nineteen = [_row(0, 0, 100)] * 18 + [_row(6, 0, 100)]
    below = overlap.rule_o2(nineteen)
    assert below.value == Fraction(18, 19)
    assert not below.holds


def test_o3_boundaries() -> None:
    edge = overlap.o3_from_differences([Fraction(1, 50)], dropped=0)
    assert edge.value == Fraction(1, 50)
    assert edge.holds
    over = overlap.o3_from_differences(
        [Fraction(1, 50) + Fraction(1, 10**12)], dropped=0
    )
    assert not over.holds


def test_median() -> None:
    values = [Fraction(0), Fraction(1, 100), Fraction(3, 100), Fraction(1)]
    assert overlap.median(values) == Fraction(1, 50)
    assert overlap.median([Fraction(3), Fraction(1), Fraction(2)]) == 2
    with pytest.raises(ValueError):
        overlap.median([])


def test_exact_ndvi() -> None:
    assert overlap.exact_ndvi(None) is None
    assert overlap.exact_ndvi(math.nan) is None
    assert overlap.exact_ndvi(math.inf) is None
    assert overlap.exact_ndvi(-math.inf) is None
    assert overlap.exact_ndvi(0.25) == Fraction(1, 4)


def test_o3_is_exact_and_drops_non_finite_values() -> None:
    quarter = overlap.rule_o3([_row(ndvi=(0.25, 0.5))])
    assert quarter.value == Fraction(1, 4)
    tenth = overlap.rule_o3([_row(ndvi=(0.1, 0.12))])
    assert tenth.value == abs(Fraction(0.1) - Fraction(0.12))
    rows = [
        _row(ndvi=(0.25, 0.5)),
        _row(ndvi=(0.1, 0.12)),
        _row(ndvi=(math.nan, 0.5)),
        _row(ndvi=(0.5, None)),
        _row(ndvi=(math.inf, 0.5)),
    ]
    result = overlap.rule_o3(rows)
    assert result.detail["n_rows_dropped_non_finite"] == 3
    assert result.detail["n_rows_used"] == 2


def test_rules_that_cannot_be_computed_fail() -> None:
    empty = overlap.evaluate([])
    for rule in (empty.o1, empty.o2, empty.o3):
        assert rule.value is None
        assert not rule.holds
    assert empty.floor == overlap.SampleFloor(0, 0)
    assert empty.decision == "inconclusive"
    nan = math.nan
    result = overlap.evaluate(_spread(30, 10, ndvi=(nan, nan)))
    assert result.o1.holds
    assert result.o2.holds
    assert result.o3.value is None
    assert not result.o3.holds
    assert result.decision == "fail"


def test_sample_floor_counts_distinct_acquisitions() -> None:
    assert overlap.sample_floor(_spread(30, 10)) == overlap.SampleFloor(
        rows=30, acquisitions=10
    )
    same_key = [_row(polygon_id="ramsar-1"), _row(polygon_id="ramsar-2")]
    assert overlap.sample_floor(same_key) == overlap.SampleFloor(rows=2, acquisitions=1)
    assert overlap.sample_floor([]) == overlap.SampleFloor(0, 0)


@pytest.mark.parametrize(
    ("rows", "acquisitions", "met"),
    [(30, 10, True), (29, 10, False), (30, 9, False), (29, 9, False), (95, 95, True)],
)
def test_sample_floor_boundaries(rows: int, acquisitions: int, met: bool) -> None:
    assert overlap.SampleFloor(rows, acquisitions).met is met


def test_rules_decide_at_exactly_30_rows_from_10_acquisitions() -> None:
    passing = overlap.evaluate(_spread(30, 10))
    assert passing.floor.met
    assert passing.decision == "pass"
    failing = overlap.evaluate(_spread(30, 10, a=1, b=2, n=100))
    assert failing.floor.met
    assert not failing.o1.holds
    assert failing.o2.holds
    assert failing.o3.holds
    assert failing.decision == "fail"


@pytest.mark.parametrize(("n_rows", "n_acquisitions"), [(29, 10), (30, 9), (29, 9)])
@pytest.mark.parametrize(
    ("row_kwargs", "o1_holds"),
    [({}, True), ({"a": 1, "b": 2, "n": 100}, False)],
    ids=["all-hold", "o1-fails"],
)
def test_below_the_floor_is_inconclusive(
    n_rows: int, n_acquisitions: int, row_kwargs: dict[str, int], o1_holds: bool
) -> None:
    result = overlap.evaluate(_spread(n_rows, n_acquisitions, **row_kwargs))
    assert result.decision == "inconclusive"
    assert (result.floor.rows, result.floor.acquisitions) == (n_rows, n_acquisitions)
    assert result.o1.value is not None
    assert result.o2.value is not None
    assert result.o3.value is not None
    assert result.o1.holds is o1_holds


def test_all_rules_holding_passes() -> None:
    assert overlap.evaluate(_spread(30, 10)).decision == "pass"


@pytest.mark.parametrize(
    ("rows", "failing"),
    [
        (_spread(30, 10, a=1, b=2, n=100), {"o1"}),
        (_spread(2, 2, a=6, b=0, n=100) + _spread(28, 10, n=1000), {"o2"}),
        (_spread(30, 10, n=1000, ndvi=(0.5, 0.53)), {"o3"}),
    ],
    ids=["o1", "o2", "o3"],
)
def test_a_single_failure_fails_the_decision(
    rows: list[Any], failing: set[str]
) -> None:
    result = overlap.evaluate(rows)
    assert result.floor.met
    holds = {"o1": result.o1.holds, "o2": result.o2.holds, "o3": result.o3.holds}
    assert {name for name, ok in holds.items() if not ok} == failing
    assert result.decision == "fail"


def _rule(name: str, holds: bool) -> Any:
    return overlap.RuleResult(name, Fraction(1), Fraction(1), holds, {})


@pytest.mark.parametrize(
    "floor", [overlap.SampleFloor(30, 10), overlap.SampleFloor(29, 10)]
)
@pytest.mark.parametrize("holds", list(itertools.product([True, False], repeat=3)))
def test_decision_follows_the_floor_then_the_three_rules(
    floor: Any, holds: tuple[bool, ...]
) -> None:
    evaluation = overlap.Evaluation(
        floor, _rule("O1", holds[0]), _rule("O2", holds[1]), _rule("O3", holds[2])
    )
    if not floor.met:
        expected = "inconclusive"
    else:
        expected = "pass" if all(holds) else "fail"
    assert evaluation.decision == expected


def test_summary_line() -> None:
    assert overlap.summary_line(overlap.evaluate(_spread(30, 10))) == (
        "decision pass: floor met, 30 matched rows from 10 acquisitions "
        "(floor 30 from 10); O1 1.0000 (holds), O2 1.0000 (holds), O3 0.0000 (holds)"
    )
    below = overlap.summary_line(overlap.evaluate(_spread(29, 10)))
    assert below.startswith(
        "decision inconclusive: floor not met, 29 matched rows from 10 acquisitions "
        "(floor 30 from 10); "
    )
    assert below.endswith(", for context only")


# --- pixel counts -----------------------------------------------------------

TRANSFORM = from_origin(389300.0, 6442720.0, 10.0, 10.0)


def _stack(
    wet: Any,
    scl: Any,
    *,
    nan_green: Any = (),
    nan_red: Any = (),
) -> BandStack:
    wet = np.array(wet, bool)
    green = np.where(wet, 0.10, 0.05).astype(np.float32)
    swir16 = np.where(wet, 0.01, 0.20).astype(np.float32)
    nir = np.full(wet.shape, 0.30, np.float32)
    red = np.full(wet.shape, 0.05, np.float32)
    for rc in nan_green:
        green[rc] = np.nan
    for rc in nan_red:
        red[rc] = np.nan
    return BandStack(
        green=green,
        red=red,
        nir=nir,
        swir16=swir16,
        scl=np.array(scl, np.uint8),
        transform=TRANSFORM,
        epsg=32750,
    )


C1 = _stack(
    [[1, 1, 1, 0, 0], [1, 0, 0, 0, 1]],
    [[6, 4, 4, 4, 8], [6, 4, 4, 4, 4]],
    nan_green=[(1, 3)],
)
CDSE = _stack(
    [[1, 0, 0, 1, 0], [1, 0, 1, 0, 0]],
    [[6, 4, 4, 6, 4], [4, 4, 3, 4, 4]],
    nan_red=[(0, 1)],
)
INSIDE = np.array([[1, 1, 1, 1, 1], [1, 1, 1, 1, 0]], bool)
WATER = WaterConfig(method="mndwi", threshold=-0.1, agreement_min=0.91)


def test_counts_by_hand_for_a_synthetic_pair() -> None:
    # c1 is clear inside minus the cloud pixel (0,4) and the NaN green pixel
    # (1,3). CDSE is clear inside minus the shadow pixel (1,2); the NaN red at
    # (0,1) does not matter. Mutually clear: (0,0) (0,1) (0,2) (0,3) (1,0)
    # (1,1), so n = 6. Wet in c1 and dry in CDSE: (0,1) and (0,2), so a = 2.
    # Dry in c1 and wet in CDSE: (0,3), so b = 1. Class 6 in c1 over the
    # mutually clear pixels: (0,0) and (1,0); in CDSE: (0,0) and (0,3). So
    # scl6_c1 = 2, scl6_cdse = 2, scl6_a = 1 ((1,0)) and scl6_b = 1 ((0,3)).
    counts = overlap.pixel_counts(
        C1, CDSE, INSIDE, water=WATER, polygon_id="ramsar-900"
    )
    assert counts == overlap.PixelCounts(
        a=2, b=1, n=6, scl6_c1=2, scl6_cdse=2, scl6_a=1, scl6_b=1
    )
    assert all(type(v) is int for v in dataclasses.astuple(counts))
    row = _row(counts.a, counts.b, counts.n)
    assert isinstance(row.agreement, Fraction)
    assert isinstance(row.gap_pp, Fraction)
    assert row.agreement == Fraction(1, 2) == 1 - Fraction(2 + 1, 6)
    assert row.gap_pp == Fraction(50, 3) == Fraction(100 * (2 - 1), 6)


def test_clear_mask_ignores_red() -> None:
    counts = overlap.pixel_counts(
        C1, CDSE, INSIDE, water=WATER, polygon_id="ramsar-900"
    )
    assert counts.n == 6  # includes (0,1), whose CDSE red is NaN
    with_red = clear_mask(CDSE.scl, *(getattr(CDSE, b) for b in CLEAR_BANDS)) & INSIDE
    assert not with_red[0, 1]
    clear, _ = overlap.source_masks(CDSE, INSIDE, WATER.for_polygon("ramsar-900"))
    assert clear[0, 1]


def _random_stack(seed: int) -> BandStack:
    rng = np.random.default_rng(seed)
    shape = (30, 30)

    def band() -> np.ndarray:
        values = rng.uniform(0.0, 0.4, shape).astype(np.float32)
        values[rng.random(shape) < 0.05] = np.nan
        return values

    scl = rng.choice(np.array([0, 3, 4, 5, 6, 8]), shape).astype(np.uint8)
    return BandStack(
        green=band(),
        red=band(),
        nir=band(),
        swir16=band(),
        scl=scl,
        transform=TRANSFORM,
        epsg=32750,
    )


REAL_WATER = load_config(REPO / "config" / "pipeline.toml").water


@pytest.mark.parametrize(
    "polygon_id",
    ["ramsar-21", "ramsar-15", "ramsar-28", "ramsar-56", "ramsar-12", "dea-r3f8x2k1q"],
)
def test_wet_call_matches_water_pixels_for_the_configured_setting(
    polygon_id: str,
) -> None:
    c1, cdse = _random_stack(1), _random_stack(2)
    inside = np.random.default_rng(3).random((30, 30)) < 0.7
    setting = REAL_WATER.for_polygon(polygon_id)
    expected = []
    for s in (c1, cdse):
        clear = clear_mask(s.scl, s.green, s.nir, s.swir16) & inside
        wet = water_pixels(setting, s, clear)
        got_clear, got_wet = overlap.source_masks(s, inside, setting)
        assert np.array_equal(got_clear, clear)
        assert np.array_equal(got_wet, wet)
        expected.append((clear, wet))
    (clear1, wet1), (clear2, wet2) = expected
    both = clear1 & clear2
    counts = overlap.pixel_counts(
        c1, cdse, inside, water=REAL_WATER, polygon_id=polygon_id
    )
    assert counts.a == int((both & wet1 & ~wet2).sum())
    assert counts.b == int((both & ~wet1 & wet2).sum())
    assert counts.n == int(both.sum())


def test_ramsar_21_uses_whatever_setting_the_config_gives_it() -> None:
    c1 = _random_stack(4)
    inside = np.random.default_rng(5).random((30, 30)) < 0.7
    setting = REAL_WATER.for_polygon("ramsar-21")
    clear, wet = overlap.source_masks(c1, inside, setting)
    assert np.array_equal(wet, water_pixels(setting, c1, clear))


def test_override_changes_the_counts() -> None:
    water = WaterConfig(
        method="mndwi",
        threshold=-0.1,
        agreement_min=0.91,
        overrides={"ramsar-15": WaterSetting(method="scl6", agreement_min=0.94)},
    )
    plain = overlap.pixel_counts(C1, CDSE, INSIDE, water=water, polygon_id="ramsar-21")
    scl6 = overlap.pixel_counts(C1, CDSE, INSIDE, water=water, polygon_id="ramsar-15")
    assert (plain.a, plain.b) == (2, 1)
    assert (scl6.a, scl6.b) == (1, 1)


def test_grid_mismatch_raises() -> None:
    shifted = dataclasses.replace(
        CDSE, transform=from_origin(389310.0, 6442720.0, 10, 10)
    )
    with pytest.raises(overlap.GridMismatchError):
        overlap.pixel_counts(C1, shifted, INSIDE, water=WATER, polygon_id="ramsar-21")
    smaller = _stack([[1, 0, 0, 1]], [[6, 4, 4, 6]])
    with pytest.raises(overlap.GridMismatchError):
        overlap.pixel_counts(C1, smaller, INSIDE, water=WATER, polygon_id="ramsar-21")
    grid = Grid(transform=TRANSFORM, width=5, height=2, epsg=32750)
    overlap.require_same_grid(grid, grid, label="ok")
    other = dataclasses.replace(
        grid, transform=from_origin(389320.0, 6442720.0, 10, 10)
    )
    with pytest.raises(overlap.GridMismatchError, match="tile-x"):
        overlap.require_same_grid(grid, other, label="tile-x")


# --- CDSE cache and scenes ---------------------------------------------------

CDSE_SETTINGS = load_cdse_settings(REPO / "config" / "cdse-overlap.toml")
ASSET_KEYS = (
    "B03_10m",
    "B04_10m",
    "B08_10m",
    "B11_20m",
    "SCL_20m",
    "product_metadata",
)


def _href_name(item: dict[str, Any], key: str) -> str:
    return PurePosixPath(urlsplit(item["assets"][key]["href"]).path).name


def _touch_cache(item: dict[str, Any], cache: Path) -> dict[str, Path]:
    paths = {}
    for key in ASSET_KEYS:
        path = cache / item["id"] / _href_name(item, key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        paths[key] = path
    return paths


def test_cdse_local_paths_follow_the_cache_layout(tmp_path: Path) -> None:
    item = load_cdse_fixture("cdse_dec2022_c1held")
    expected = _touch_cache(item, tmp_path)
    paths = overlap.cdse_local_paths(item, CDSE_SETTINGS, tmp_path)
    assert paths == expected
    assert paths["B03_10m"].name == "T50HMK_20221227T021341_B03_10m.jp2"
    expected["B04_10m"].unlink()
    with pytest.raises(FileNotFoundError, match="B04_10m") as excinfo:
        overlap.cdse_local_paths(item, CDSE_SETTINGS, tmp_path)
    assert str(expected["B04_10m"]) in str(excinfo.value)


def test_cdse_local_paths_reject_a_missing_asset(tmp_path: Path) -> None:
    item = copy.deepcopy(load_cdse_fixture("cdse_dec2022_c1held"))
    _touch_cache(item, tmp_path)
    del item["assets"]["SCL_20m"]
    with pytest.raises(ValueError, match="SCL_20m"):
        overlap.cdse_local_paths(item, CDSE_SETTINGS, tmp_path)


def test_cdse_scene_builds_from_the_cache(tmp_path: Path) -> None:
    item = load_cdse_fixture("cdse_dec2022_c1held")
    _touch_cache(item, tmp_path)
    scene = overlap.cdse_scene(item, CDSE_SETTINGS, tmp_path)
    assert scene.collection == "sentinel-2-l2a"
    assert scene.tile == "50HMK"
    assert scene.epsg == 32750
    assert scene.bands["green"].href.startswith(str(tmp_path))
    assert scene.scl_href.startswith(str(tmp_path))


# --- tiny GeoTIFFs -----------------------------------------------------------


def _write_tif(path: Path, array: np.ndarray, res: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=array.shape[0],
        width=array.shape[1],
        count=1,
        dtype=array.dtype,
        crs="EPSG:32750",
        transform=from_origin(389300.0, 6442720.0, res, res),
        nodata=0,
    ) as dst:
        dst.write(array, 1)


def _band_arrays(
    wet10: np.ndarray, scl20: np.ndarray
) -> dict[str, tuple[np.ndarray, float]]:
    return {
        "green": (np.where(wet10, 2000, 1500).astype(np.uint16), 10),
        "red": (np.full(wet10.shape, 1500, np.uint16), 10),
        "nir": (np.full(wet10.shape, 4000, np.uint16), 10),
        "swir16": (np.where(wet10[::2, ::2], 1100, 3000).astype(np.uint16), 20),
        "scl": (scl20.astype(np.uint8), 20),
    }


def _c1_item(
    tmp_dir: Path,
    wet10: np.ndarray,
    scl20: np.ndarray,
    *,
    item_id: str,
    product_uri: str,
    datetime_str: str,
) -> dict[str, Any]:
    names = {
        "green": "B03.tif",
        "red": "B04.tif",
        "nir": "B08.tif",
        "swir16": "B11.tif",
        "scl": "SCL.tif",
    }
    item = copy.deepcopy(load_fixture_item(local=False))
    item["id"] = item_id
    props = item["properties"]
    props["s2:product_uri"] = product_uri
    props["grid:code"] = "MGRS-50HMK"
    props["datetime"] = datetime_str
    props["s2:processing_baseline"] = "05.09"
    for key, (array, res) in _band_arrays(wet10, scl20).items():
        path = tmp_dir / names[key]
        _write_tif(path, array, res)
        item["assets"][key]["href"] = str(path)
    item["assets"]["product_metadata"]["href"] = str(
        FIXTURE_DIR / "product_metadata.xml"
    )
    return item


def _cdse_cache(
    cache: Path, item: dict[str, Any], wet10: np.ndarray, scl20: np.ndarray
) -> None:
    keys = {
        "green": "B03_10m",
        "red": "B04_10m",
        "nir": "B08_10m",
        "swir16": "B11_20m",
        "scl": "SCL_20m",
    }
    for key, (array, res) in _band_arrays(wet10, scl20).items():
        asset = keys[key]
        _write_tif(cache / item["id"] / _href_name(item, asset), array, res)
    meta = cache / item["id"] / _href_name(item, "product_metadata")
    shutil.copy(FIXTURE_DIR / "product_metadata.xml", meta)


def test_polygon_counts_on_tiny_geotiffs(tmp_path: Path) -> None:
    c1_wet = np.zeros((40, 40), bool)
    c1_wet[0:4, 0:4] = True
    cdse_wet = np.zeros((40, 40), bool)
    cdse_wet[0:4, 2:8] = True
    scl20 = np.full((20, 20), 4, np.uint8)
    c1_item = _c1_item(
        tmp_path / "c1",
        c1_wet,
        scl20,
        item_id="S2A_T50HMK_20221227T021513_L2A",
        product_uri=(
            "S2A_MSIL2A_20221227T021341_N0509_R060_T50HMK_20221227T062901.SAFE"
        ),
        datetime_str="2022-12-27T02:26:35.330000Z",
    )
    cdse_item = load_cdse_fixture("cdse_dec2022_c1held")
    cache = tmp_path / "cache"
    _cdse_cache(cache, cdse_item, cdse_wet, scl20)
    config = load_config(REPO / "config" / "pipeline.toml")
    c1 = overlap.c1_scene(c1_item, config.stac)
    cdse = overlap.cdse_scene(cdse_item, CDSE_SETTINGS, cache)
    reader = RasterioReader()
    polygon = AoiPolygon(
        polygon_id="ramsar-901",
        site="test",
        layer="ramsar",
        geometry=box(389300, 6442520, 389500, 6442720),
        geometry_4326=box(115.8, -32.2, 115.81, -32.19),
    )
    counts = overlap.polygon_counts(
        c1,
        cdse,
        polygon,
        water=WATER,
        reader=reader,
        c1_grid=reader.open_grid(c1.bands["green"].href),
        cdse_grid=reader.open_grid(cdse.bands["green"].href),
    )
    # The polygon covers 20 x 20 = 400 pixels, all clear in both sources. c1 is
    # wet on rows 0-3, cols 0-3 and CDSE on rows 0-3, cols 2-7. c1 only: cols
    # 0-1, 4 rows, so a = 8. CDSE only: cols 4-7, 4 rows, so b = 16.
    assert (counts.a, counts.b, counts.n) == (8, 16, 400)


# --- staging roots and the run -----------------------------------------------

NOW = datetime(2026, 12, 4, tzinfo=UTC)
A_ID = "S2A_T50HMK_20221227T021513_L2A"
B_ID = "S2B_T50HMK_20230101T021512_L2A"
C_ID = "S2A_MSIL2A_20230106T021341_N0510_R060_T50HMK_20240807T115431"
GEOM_4326 = box(115.8, -32.2, 115.81, -32.19)

POLYGON_BOXES = {
    ("ramsar", "ramsar-901"): box(389300, 6442520, 389500, 6442720),
    ("ramsar", "ramsar-902"): box(389520, 6442610, 389610, 6442720),
    ("ramsar", "ramsar-903"): box(389520, 6442420, 389620, 6442520),
    ("ramsar", "ramsar-904"): box(389300, 6442400, 389400, 6442500),
    ("dea_waterbody", "dea-test1"): box(389400, 6442400, 389500, 6442500),
    ("ramsar", "ramsar-905"): box(389600, 6442300, 389700, 6442400),
}


def _obs(
    scene: Any,
    polygon_id: str,
    layer: str,
    *,
    valid_fraction: float = 0.9,
    ndvi: float = 0.5,
) -> Any:
    return ObservationRow(
        polygon_id=polygon_id,
        site="test",
        aoi_layer=layer,
        item_id=scene.item_id,
        product_uri=scene.product_uri,
        datetime=scene.datetime,
        tile=scene.tile,
        processing_baseline=scene.processing_baseline,
        scene_coverage=1.0,
        n_pixels=400,
        n_clear=360,
        valid_fraction=valid_fraction,
        cloud_fraction=0.0,
        water_ha_index=1.0,
        water_ha_scl=1.0,
        ndwi_median=0.1,
        mndwi_median=0.1,
        ndvi_median=ndvi,
        dea_wo_agreement=None,
        geometry_4326=GEOM_4326,
        run_id="r1",
    )


def _c1_stub(
    tmp_path: Path, *, item_id: str, product_uri: str, datetime_str: str
) -> dict[str, Any]:
    """A c1 item whose band files do not exist, so a read would fail."""
    item = copy.deepcopy(load_fixture_item(local=False))
    item["id"] = item_id
    props = item["properties"]
    props["s2:product_uri"] = product_uri
    props["grid:code"] = "MGRS-50HMK"
    props["datetime"] = datetime_str
    props["s2:processing_baseline"] = "05.09"
    for key in ("green", "red", "nir", "swir16", "scl"):
        item["assets"][key]["href"] = str(tmp_path / "missing" / f"{key}.tif")
    return item


def _write_root(root: Path, cfg: Any, entries: list[tuple[Any, list[Any]]]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    store = OutputStore(str(root))
    ledger = []
    for scene, rows in entries:
        path = write_observations(rows, store, water=cfg.water, operation_epsg=32750)
        ledger.append(
            entry_for(
                scene,
                status="succeeded",
                attempts=1,
                run_id="r1",
                processed_at=NOW,
                n_rows=len(rows),
                observation_path=path,
                run_kind="backfill",
            )
        )
    write_ledger(ledger, store, run_id="r1")


def _roots(
    tmp_path: Path,
) -> tuple[Path, Path, Path, Any, Any, list[AoiPolygon]]:
    cfg = load_config(REPO / "config" / "pipeline.toml").model_copy(
        update={
            "water": WaterConfig(method="mndwi", threshold=-0.1, agreement_min=0.91)
        }
    )
    settings = load_cdse_settings(REPO / "config" / "cdse-overlap.toml")
    scl20 = np.full((20, 20), 4, np.uint8)
    c1_wet = np.zeros((40, 40), bool)
    c1_wet[0:4, 0:4] = True
    cdse_wet = np.zeros((40, 40), bool)
    cdse_wet[0:4, 2:8] = True

    item_a = _c1_item(
        tmp_path / "c1files",
        c1_wet,
        scl20,
        item_id=A_ID,
        product_uri=(
            "S2A_MSIL2A_20221227T021341_N0509_R060_T50HMK_20221227T062901.SAFE"
        ),
        datetime_str="2022-12-27T02:26:35.330000Z",
    )
    item_b = _c1_stub(
        tmp_path,
        item_id=B_ID,
        product_uri=(
            "S2B_MSIL2A_20230101T021339_N0509_R060_T50HMK_20230101T040000.SAFE"
        ),
        datetime_str="2023-01-01T02:26:30Z",
    )
    cdse_a = load_cdse_fixture("cdse_dec2022_c1held")
    cache = tmp_path / "cache"
    _cdse_cache(cache, cdse_a, cdse_wet, scl20)
    cdse_c = copy.deepcopy(cdse_a)
    cdse_c["id"] = C_ID
    cdse_c["properties"]["datetime"] = "2023-01-06T02:13:41.024000Z"

    s_a = overlap.c1_scene(item_a, cfg.stac)
    s_b = overlap.c1_scene(item_b, cfg.stac)
    s_a2 = scene_from_cdse_item(cdse_a, local_paths(cdse_a, tmp_path / "d1"), settings)
    s_c = scene_from_cdse_item(cdse_c, local_paths(cdse_c, tmp_path / "d2"), settings)

    def pair(pid: str, layer: str, vf_c1: float, vf_cdse: float) -> tuple[Any, Any]:
        return (
            _obs(s_a, pid, layer, valid_fraction=vf_c1, ndvi=0.5),
            _obs(s_a2, pid, layer, valid_fraction=vf_cdse, ndvi=0.51),
        )

    pairs = [
        pair("ramsar-901", "ramsar", 0.9, 0.9),
        pair("ramsar-902", "ramsar", 0.9, 0.9),
        pair("ramsar-903", "ramsar", 0.9, 0.9),
        pair("ramsar-904", "ramsar", 0.8, 0.9),
        pair("dea-test1", "dea_waterbody", 0.9, 0.8),
    ]
    _write_root(
        tmp_path / "c1root",
        cfg,
        [
            (s_a, [p[0] for p in pairs]),
            (s_b, [_obs(s_b, "ramsar-901", "ramsar")]),
        ],
    )
    _write_root(
        tmp_path / "cdseroot",
        cfg,
        [
            (
                s_a2,
                [
                    *[p[1] for p in pairs],
                    _obs(s_a2, "ramsar-905", "ramsar", ndvi=0.51),
                ],
            ),
            (s_c, [_obs(s_c, "ramsar-901", "ramsar", ndvi=0.51)]),
        ],
    )
    polygons = [
        AoiPolygon(
            polygon_id=pid,
            site="test",
            layer=layer,
            geometry=geometry,
            geometry_4326=GEOM_4326,
        )
        for (layer, pid), geometry in POLYGON_BOXES.items()
    ]
    return tmp_path / "c1root", tmp_path / "cdseroot", cache, cfg, settings, polygons


def _run(tmp_path: Path) -> Any:
    c1_root, cdse_root, cache, cfg, settings, polygons = _roots(tmp_path)
    return overlap.run(
        c1_root,
        cdse_root,
        cache,
        cfg=cfg,
        settings=settings,
        polygons=polygons,
        reader=RasterioReader(),
    )


def _run_with(tmp_path: Path, cfg_update: dict[str, Any] | None = None) -> Any:
    c1_root, cdse_root, cache, cfg, settings, polygons = _roots(tmp_path)
    if cfg_update:
        cfg = cfg.model_copy(update=cfg_update)
    return overlap.run(
        c1_root,
        cdse_root,
        cache,
        cfg=cfg,
        settings=settings,
        polygons=polygons,
        reader=RasterioReader(),
    )


def test_run_refuses_a_grid_or_item_epsg_other_than_the_operation_epsg(
    tmp_path: Path,
) -> None:
    cfg = load_config(REPO / "config" / "pipeline.toml")
    aoi = cfg.aoi.model_copy(update={"operation_epsg": 32749})
    with pytest.raises(overlap.SceneCrsError, match="operation EPSG 32749"):
        _run_with(tmp_path, {"aoi": aoi})


def test_run_refuses_a_band_scale_that_disagrees_with_the_esa_xml(
    tmp_path: Path,
) -> None:
    c1_root, cdse_root, cache, cfg, settings, polygons = _roots(tmp_path)
    for meta in cache.rglob("*.xml"):
        text = meta.read_text(encoding="utf-8")
        assert "10000</BOA_QUANTIFICATION_VALUE>" in text
        meta.write_text(
            text.replace(
                "10000</BOA_QUANTIFICATION_VALUE>", "5000</BOA_QUANTIFICATION_VALUE>"
            ),
            encoding="utf-8",
        )
    with pytest.raises(ScalingMismatch, match="scale"):
        overlap.run(
            c1_root,
            cdse_root,
            cache,
            cfg=cfg,
            settings=settings,
            polygons=polygons,
            reader=RasterioReader(),
        )


def _outputs(tmp_path: Path) -> tuple[list[dict[str, str]], dict[str, Any]]:
    result = _run(tmp_path)
    out_csv = tmp_path / "out" / "o.csv"
    out_json = tmp_path / "out" / "o.json"
    overlap.write_outputs(
        result,
        out_csv=out_csv,
        out_json=out_json,
        inputs={"c1_root": "c1", "cdse_root": "cdse"},
    )
    with out_csv.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        assert reader.fieldnames == list(overlap.CSV_COLUMNS)
        rows = list(reader)
    return rows, json.loads(out_json.read_text(encoding="utf-8"))


def test_end_to_end_on_tiny_staging_roots(tmp_path: Path) -> None:
    rows, report = _outputs(tmp_path)
    assert [r["polygon_id"] for r in rows] == ["ramsar-901", "ramsar-903"]
    first, second = rows
    assert (first["a"], first["b"], first["n"]) == ("8", "16", "400")
    assert first["agreement_exact"] == "47/50"
    assert first["gap_pp_exact"] == "-2"
    assert (second["a"], second["b"], second["n"]) == ("0", "0", "100")
    # A matches A' although the ledger datetimes differ, since c1 is keyed by URI.
    assert first["c1_item_id"] == A_ID
    assert first["cdse_item_id"].startswith("S2A_MSIL2A_20221227T021341")
    assert first["relative_orbit"] == "60"
    assert first["tile"] == "50HMK"
    assert report["rules"]["O1"]["exact"] == "119/125"
    assert report["rules"]["O1"]["holds"] is False
    assert report["rules"]["O2"]["holds"] is True
    assert report["rules"]["O3"]["holds"] is True
    assert report["decision"] == "inconclusive"
    assert report["sample_floor"] == {
        "amendment": overlap.AMENDMENT,
        "matched_rows": 2,
        "acquisitions_with_matched_rows": 1,
        "min_matched_rows": 30,
        "min_acquisitions": 10,
        "met": False,
        "o1_to_o3": "reported for context only",
    }
    assert report["counts"]["matched_acquisitions"] == 1
    assert report["counts"]["matched_rows"] == 2


@pytest.mark.parametrize(
    ("rows_spec", "expected"),
    [
        ((30, 10, {}), "pass"),
        ((30, 10, {"a": 1, "b": 2, "n": 100}), "fail"),
        ((29, 10, {}), "inconclusive"),
        ((30, 9, {}), "inconclusive"),
    ],
    ids=["pass", "fail", "too-few-rows", "too-few-acquisitions"],
)
def test_report_follows_the_floor(
    tmp_path: Path, rows_spec: tuple[int, int, dict[str, int]], expected: str
) -> None:
    n_rows, n_acquisitions, row_kwargs = rows_spec
    rows = _spread(n_rows, n_acquisitions, **row_kwargs)
    result = _run(tmp_path)
    replaced = dataclasses.replace(result, rows=rows, evaluation=overlap.evaluate(rows))
    rep = overlap.report(replaced, inputs={})
    assert rep["decision"] == expected
    assert rep["sample_floor"]["matched_rows"] == n_rows
    assert rep["sample_floor"]["acquisitions_with_matched_rows"] == n_acquisitions
    assert rep["sample_floor"]["met"] is (expected != "inconclusive")
    json.dumps(rep, allow_nan=False)


def test_one_sided_acquisitions_appear_only_in_the_reported_breakdown(
    tmp_path: Path,
) -> None:
    rows, report = _outputs(tmp_path)
    # B has no readable files, so the run reaching here shows it was never read.
    assert {r["c1_item_id"] for r in rows} == {A_ID}
    assert all(C_ID != r["cdse_item_id"] for r in rows)
    one_sided = report["reported"]["one_sided"]
    assert [x["item_id"] for x in one_sided["acquisitions"]["c1_only"]] == [B_ID]
    assert [x["item_id"] for x in one_sided["acquisitions"]["cdse_only"]] == [C_ID]
    assert one_sided["acquisitions"]["c1_only"][0]["n_rows"] == 1
    cdse_rows = one_sided["rows"]["cdse_only"]
    assert [r["polygon_id"] for r in cdse_rows] == ["ramsar-905"]
    assert one_sided["rows"]["c1_only"] == []
    assert report["counts"]["c1_only_acquisitions"] == 1
    assert report["counts"]["cdse_only_acquisitions"] == 1


def test_valid_fraction_at_0_8_on_either_side_is_excluded(tmp_path: Path) -> None:
    rows, report = _outputs(tmp_path)
    excluded = report["reported"]["excluded_rows"]["valid_fraction"]
    assert {e["polygon_id"] for e in excluded} == {"ramsar-904", "dea-test1"}
    by_id = {e["polygon_id"]: e for e in excluded}
    assert by_id["ramsar-904"]["valid_fraction_c1"] == 0.8
    assert by_id["dea-test1"]["valid_fraction_cdse"] == 0.8
    assert not {"ramsar-904", "dea-test1"} & {r["polygon_id"] for r in rows}


def test_fewer_than_100_mutually_clear_pixels_is_excluded(tmp_path: Path) -> None:
    rows, report = _outputs(tmp_path)
    excluded = report["reported"]["excluded_rows"]["min_clear_pixels"]
    assert [(e["polygon_id"], e["n"]) for e in excluded] == [("ramsar-902", 99)]
    polygon_ids = [r["polygon_id"] for r in rows]
    assert "ramsar-902" not in polygon_ids
    assert "ramsar-903" in polygon_ids


def test_run_stops_on_a_candidate_row_with_n_0_instead_of_dropping_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # LEARNINGS.md: n = 0 cannot occur in a matched row; if one appears the
    # script stops with an error instead of dropping it. A candidate row has a
    # stored valid_fraction above 0.8 on both sides, so n = 0 there means the
    # pixel read is broken, and the min-clear exclusion must not absorb it.
    real_polygon_counts = overlap.polygon_counts

    def zero_counts_for_ramsar_903(*args: Any, **kwargs: Any) -> Any:
        counts = real_polygon_counts(*args, **kwargs)
        if args[2].polygon_id == "ramsar-903":
            return overlap.PixelCounts(0, 0, 0, 0, 0, 0, 0)
        return counts

    monkeypatch.setattr(overlap, "polygon_counts", zero_counts_for_ramsar_903)
    with pytest.raises(ValueError, match=r"n = 0.*ramsar-903"):
        _run(tmp_path)


def _side_item(sensed: datetime, orbit: int, tile: str, item_id: str) -> Any:
    key = AcquisitionKey(sensed, orbit, tile)
    return overlap.SideItem(key=key, item_id=item_id, item={"id": item_id})


def test_orbit_is_part_of_the_key_and_orbit_17_is_matched() -> None:
    t = datetime(2023, 1, 5, 2, 13, 41, tzinfo=UTC)
    c1 = overlap.index_by_key(
        [_side_item(t, 17, "50HMJ", "c1-j"), _side_item(t, 60, "50HMK", "c1-k")],
        name="c1",
    )
    cdse = overlap.index_by_key(
        [_side_item(t, 17, "50HMJ", "cd-j"), _side_item(t, 17, "50HMK", "cd-k")],
        name="cdse",
    )
    matched, c1_only, cdse_only = overlap.match_acquisitions(c1, cdse)
    assert [(a.item_id, b.item_id) for a, b in matched] == [("c1-j", "cd-j")]
    assert [x.item_id for x in c1_only] == ["c1-k"]
    assert [x.item_id for x in cdse_only] == ["cd-k"]


def test_duplicate_acquisition_key_raises() -> None:
    t = datetime(2023, 1, 5, 2, 13, 41, tzinfo=UTC)
    items = [
        _side_item(t, 60, "50HMK", "first-id"),
        _side_item(t, 60, "50HMK", "second-id"),
    ]
    with pytest.raises(ValueError, match="first-id") as excinfo:
        overlap.index_by_key(items, name="c1")
    assert "second-id" in str(excinfo.value)


def test_swapped_roots_raise(tmp_path: Path) -> None:
    c1_root, cdse_root, cache, cfg, settings, polygons = _roots(tmp_path)
    with pytest.raises(ValueError, match="collection"):
        overlap.run(
            cdse_root,
            c1_root,
            cache,
            cfg=cfg,
            settings=settings,
            polygons=polygons,
            reader=RasterioReader(),
        )


def test_out_of_window_item_is_counted_not_matched(tmp_path: Path) -> None:
    cfg = load_config(REPO / "config" / "pipeline.toml")
    item = _c1_stub(
        tmp_path,
        item_id="S2A_T50HMK_20230301T021513_L2A",
        product_uri=(
            "S2A_MSIL2A_20230301T021341_N0509_R060_T50HMK_20230301T062901.SAFE"
        ),
        datetime_str="2023-03-01T02:26:35Z",
    )
    scene = overlap.c1_scene(item, cfg.stac)
    root = tmp_path / "late"
    _write_root(root, cfg, [(scene, [_obs(scene, "ramsar-901", "ramsar")])])
    side = overlap.read_side(root, name="c1", collection=cfg.stac.collection)
    assert side.ledger_items == 1
    assert side.items == {}
    assert [x.item_id for x in side.outside_window] == [scene.item_id]


def _main_argv(tmp_path: Path, **overrides: str) -> list[str]:
    values = {
        "--c1-root": str(tmp_path),
        "--cdse-root": str(tmp_path),
        "--cdse-cache": str(tmp_path),
        "--out-csv": str(tmp_path / "o.csv"),
        "--out-json": str(tmp_path / "o.json"),
        "--config": str(tmp_path / "absent.toml"),
    }
    values.update(overrides)
    return [part for pair in values.items() for part in pair]


@pytest.mark.parametrize("option", ["--c1-root", "--cdse-root"])
def test_main_refuses_a_url_root(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], option: str
) -> None:
    with pytest.raises(SystemExit) as excinfo:
        overlap.main(_main_argv(tmp_path, **{option: "s3://bucket/x"}))
    assert excinfo.value.code == 2
    assert option in capsys.readouterr().err
    assert not (tmp_path / "o.csv").exists()
    assert not (tmp_path / "o.json").exists()


def test_main_writes_both_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    c1_root, cdse_root, cache, cfg, _settings, polygons = _roots(tmp_path)
    monkeypatch.setattr(overlap, "load_inputs", lambda path: (cfg, polygons))
    out_csv = tmp_path / "res" / "o.csv"
    out_json = tmp_path / "res" / "o.json"
    code = overlap.main(
        [
            "--c1-root",
            str(c1_root),
            "--cdse-root",
            str(cdse_root),
            "--cdse-cache",
            str(cache),
            "--out-csv",
            str(out_csv),
            "--out-json",
            str(out_json),
            "--cdse-config",
            str(REPO / "config" / "cdse-overlap.toml"),
        ]
    )
    assert code == 0
    assert out_csv.is_file()
    report = json.loads(out_json.read_text(encoding="utf-8"))
    assert report["decision"] == "inconclusive"
    assert report["inputs"]["c1_root"] == str(c1_root.resolve())
    out = capsys.readouterr().out
    assert (
        "decision inconclusive: floor not met, 2 matched rows from 1 acquisitions "
        "(floor 30 from 10); "
    ) in out
    assert "for context only" in out


def _reject_constant(value: str) -> Any:
    raise AssertionError(f"non-finite JSON constant {value}")


def test_json_is_strict_and_holds_the_reported_breakdowns(tmp_path: Path) -> None:
    _rows, _ = _outputs(tmp_path)
    text = (tmp_path / "out" / "o.json").read_text(encoding="utf-8")
    report = json.loads(text, parse_constant=_reject_constant)
    for name in ("O1", "O2", "O3"):
        rule = report["rules"][name]
        for key in ("value", "exact", "threshold", "threshold_exact", "holds"):
            assert key in rule
    assert report["rules"]["O1"]["comparison"] == "at least"
    assert report["rules"]["O3"]["comparison"] == "at most"
    assert report["decision"] == "inconclusive"
    assert report["sample_floor"]["met"] is False
    assert report["crs"] == {
        "source": {"c1": ["EPSG:32750"], "cdse": ["EPSG:32750"]},
        "operation": "EPSG:32750",
    }
    assert report["units"]
    assert report["counts"]["matched_rows"] == 2
    o3 = report["rules"]["O3"]
    assert o3["n_rows_used"] == 2
    assert o3["n_rows_dropped_non_finite"] == 0
    reported = report["reported"]
    assert reported["per_layer"]["ramsar"]["n_rows"] == 2
    assert reported["per_layer"]["ramsar"]["O1"]["exact"] == "119/125"
    assert reported["per_tile"]["50HMK"]["n_rows"] == 2
    assert reported["scl6_agreement"]["sum_n"] == 500
    assert reported["scl6_agreement"]["exact"] is not None
    diff = reported["valid_fraction_difference"]
    assert diff["matched_rows"]["count"] == 2
    assert diff["two_sided_rows"]["count"] == 5
    assert "one_sided" in reported
    assert "excluded_rows" in reported
    assert report["script"] == "docs/research/2026-12-04-cdse-overlap.py"
    assert len(report["script_sha256"]) == 64


def test_load_inputs_requires_both_layers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg = load_config(REPO / "config" / "pipeline.toml")
    ramsar_only = [
        AoiPolygon(
            polygon_id="ramsar-901",
            site="test",
            layer="ramsar",
            geometry=box(389300, 6442520, 389500, 6442720),
            geometry_4326=GEOM_4326,
        )
    ]
    monkeypatch.setattr(wetland_change.cli, "_load", lambda config: (cfg, ramsar_only))
    with pytest.raises(ValueError, match="dea_waterbody"):
        overlap.load_inputs(tmp_path / "pipeline.toml")
