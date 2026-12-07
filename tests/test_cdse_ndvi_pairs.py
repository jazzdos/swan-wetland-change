"""Offline tests of the c1 versus CDSE NDVI pairing script, loaded by path.

The script file name starts with digits, so it cannot be imported by name.
Nothing here reads a raster or touches the network. The staging roots are
synthetic and the checked gap script is loaded as it is.
"""

import copy
import csv
import dataclasses
import hashlib
import importlib.util
import json
import math
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

import numpy as np
import pandas as pd
import pytest
from affine import Affine
from rasterio.windows import Window
from shapely.geometry import box

from tests.cdse_backfill_support import metadata_xml
from tests.cdse_support import load_cdse_fixture, local_paths
from tests.conftest import FIXTURE_DIR, REQUIRED_ASSETS, load_fixture_item
from wetland_change.aoi import AoiPolygon
from wetland_change.catalogue.item import parse_item
from wetland_change.config import WaterConfig, load_config
from wetland_change.ledger import entry_for, write_ledger
from wetland_change.outputs.geoparquet import write_observations
from wetland_change.raster.read import BandStack
from wetland_change.sources.cdse.adapter import scene_from_cdse_item
from wetland_change.sources.cdse.download import CdseAuthError, DownloadRecord
from wetland_change.sources.cdse.scope import AcquisitionKey, c1_key, cdse_key
from wetland_change.sources.cdse.settings import load_cdse_settings
from wetland_change.stats import ObservationRow
from wetland_change.store import OutputStore
from wetland_change.verify import ndvi as ndvi_verify
from wetland_change.verify.checks import Check
from wetland_change.verify.ndvi import NbartItem
from wetland_change.windows import Grid

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "docs" / "research" / "2026-12-07-cdse-c1-ndvi-pairs.py"
OVERLAP_SCRIPT = REPO / "docs" / "research" / "2026-12-04-cdse-overlap.py"
GAP_RUN_MD = REPO / "docs" / "research" / "2026-12-05-cdse-gap-run.md"


def _load_module(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # needed before exec so dataclasses resolve
    spec.loader.exec_module(module)
    return module


pairs = _load_module(SCRIPT, "research_cdse_ndvi_pairs")
gap = pairs.gap

NOW = datetime(2026, 12, 7, tzinfo=UTC)
KEY = AcquisitionKey(datetime(2022, 12, 27, 2, 13, 41, tzinfo=UTC), 60, "50HMK")
C1_ID = "S2A_T50HMK_20221227T021513_L2A"
C1_URI = "S2A_MSIL2A_20221227T021341_N0509_R060_T50HMK_20221227T062901.SAFE"
GEOM_4326 = box(115.8, -32.2, 115.81, -32.19)


def _cfg() -> Any:
    return load_config(REPO / "config" / "pipeline.toml").model_copy(
        update={
            "water": WaterConfig(method="mndwi", threshold=-0.1, agreement_min=0.91)
        }
    )


def _c1_scene(
    *,
    item_id: str = C1_ID,
    product_uri: str = C1_URI,
    datetime_str: str = "2022-12-27T02:26:35.330000Z",
) -> Any:
    item = copy.deepcopy(load_fixture_item(local=False))
    item["id"] = item_id
    props = item["properties"]
    props["s2:product_uri"] = product_uri
    props["grid:code"] = "MGRS-50HMK"
    props["datetime"] = datetime_str
    props["s2:processing_baseline"] = "05.09"
    return parse_item(
        item, collection="sentinel-2-c1-l2a", required_assets=REQUIRED_ASSETS
    )


def _cdse_scene(tmp_path: Path) -> Any:
    item = load_cdse_fixture("cdse_dec2022_c1held")
    return scene_from_cdse_item(
        item,
        local_paths(item, tmp_path / "dl"),
        load_cdse_settings(REPO / "config" / "cdse-overlap.toml"),
    )


def _observation(
    scene: Any,
    *,
    polygon_id: str = "dea-lake-a",
    layer: str = "dea_waterbody",
    ndvi_median: float = 0.5,
) -> ObservationRow:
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
        valid_fraction=0.9,
        cloud_fraction=0.0,
        water_ha_index=85.0,
        water_ha_scl=1.0,
        ndwi_median=0.1,
        mndwi_median=0.1,
        ndvi_median=ndvi_median,
        dea_wo_agreement=None,
        geometry_4326=GEOM_4326,
        run_id="r1",
    )


def _write_root(root: Path, entries: list[tuple[Any, list[Any]]]) -> None:
    root.mkdir(parents=True, exist_ok=True)
    store = OutputStore(str(root))
    water = _cfg().water
    ledger = []
    for scene, rows in entries:
        path = write_observations(rows, store, water=water, operation_epsg=32750)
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


def _c1_root(tmp_path: Path) -> tuple[Path, Any]:
    scene = _c1_scene()
    root = tmp_path / "c1"
    rows = [
        _observation(scene, polygon_id="ramsar-21", layer="ramsar", ndvi_median=0.4),
        _observation(scene, polygon_id="dea-lake-b", ndvi_median=float("nan")),
        _observation(scene, polygon_id="dea-lake-a", ndvi_median=0.5),
    ]
    _write_root(root, [(scene, rows)])
    return root, scene


def _read_c1(root: Path) -> Any:
    return pairs.read_side(
        root,
        name="c1",
        collection="sentinel-2-c1-l2a",
        key_of=c1_key,
    )


# Synthetic gap objects for the pairing tests.


def _stored(
    polygon_id: str,
    *,
    layer: str = "dea_waterbody",
    ndvi: float | None = 0.5,
    item_id: str = "item",
) -> Any:
    return gap.StoredRow(
        layer=layer,
        polygon_id=polygon_id,
        item_id=item_id,
        tile="50HMK",
        datetime=pd.Timestamp("2022-12-27T02:26:35Z"),
        scene_coverage=float("nan"),
        valid_fraction=float("nan"),
        water_ha_index=float("nan"),
        ndvi_median=ndvi,
    )


def _staged(item_id: str, rows: list[Any]) -> Any:
    return gap.StagedScene(
        item_id=item_id,
        datetime=pd.Timestamp("2022-12-27T02:26:35Z"),
        item={},
        tile="50HMK",
        rows=rows,
        source_epsgs=(32750,),
    )


def _result(
    polygon_id: str,
    *,
    layer: str = "dea_waterbody",
    within: bool | None = True,
    dea: float | None = 0.45,
    difference: float | None = 0.05,
    skip: str = "",
    n_compared: int | None = 500,
) -> Any:
    return gap.NdviRow(
        item_id="item",
        tile="50HMK",
        layer=layer,
        polygon_id=polygon_id,
        datetime="2022-12-27T02:26:35+00:00",
        value_pipeline=None if within is None else 0.5,
        value_reference=dea,
        difference=difference,
        within_tolerance=within,
        skip_reason=skip,
        dea_item="dea-1",
        dea_maturity="final",
        n_compared=n_compared,
    )


def _pair(
    key: AcquisitionKey = KEY,
    *,
    layer: str = "dea_waterbody",
    polygon_id: str = "p1",
    c1_within: bool | None = True,
    cdse_within: bool | None = True,
    cdse_dea_item: str | None = "dea-1",
    c1_skip: str = "",
    cdse_skip: str = "",
) -> Any:
    def side(within: bool | None, dea_item: str | None, skip: str) -> Any:
        return pairs.SideValue(
            item_id="item",
            stored_ndvi=0.5,
            ndvi_dea=0.4,
            abs_difference=0.1,
            within_tolerance=within,
            skip_reason=skip,
            dea_item=dea_item,
            dea_maturity="final",
            n_compared=100,
        )

    return pairs.PairedRow(
        key=key,
        layer=layer,
        polygon_id=polygon_id,
        c1=side(c1_within, "dea-1", c1_skip),
        cdse=side(cdse_within, cdse_dea_item, cdse_skip),
    )


# The reused gap script.


def test_gap_script_is_the_pinned_file() -> None:
    expected = REPO / "docs" / "research" / "2026-12-04-cdse-gap-checks.py"
    assert Path(gap.__file__).resolve() == expected
    assert pairs.GAP_SCRIPT == expected
    assert hashlib.sha256(expected.read_bytes()).hexdigest() == pairs.GAP_SCRIPT_SHA256


def test_load_gap_checks_refuses_a_changed_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    changed = tmp_path / "gap.py"
    changed.write_bytes(pairs.GAP_SCRIPT.read_bytes() + b"\n")
    name = "research_cdse_gap_checks_for_ndvi_pairs"
    monkeypatch.delitem(sys.modules, name)
    with pytest.raises(ValueError, match=pairs.GAP_SCRIPT_SHA256):
        pairs.load_gap_checks(changed)
    assert name not in sys.modules


def test_load_gap_checks_loads_a_matching_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    same = tmp_path / "gap.py"
    shutil.copyfile(pairs.GAP_SCRIPT, same)
    monkeypatch.delitem(sys.modules, "research_cdse_gap_checks_for_ndvi_pairs")
    module = pairs.load_gap_checks(same)
    assert Path(module.__file__) == same
    assert module.MEDIAN_TOLERANCE == 0.05


# The recorded checksums of the gap run outputs.

GAP_RUN_ROW = re.compile(
    r"^\| (docs/research/2026-12-05-cdse-gap-checks[^ |]*) \| (\d+) \| "
    r"([0-9a-f]{64}) \|$",
    re.MULTILINE,
)


def test_gap_run_outputs_match_the_recorded_checksums() -> None:
    found = GAP_RUN_ROW.findall(GAP_RUN_MD.read_text(encoding="utf-8"))
    assert sorted(name for name, _, _ in found) == [
        "docs/research/2026-12-05-cdse-gap-checks-ndvi.csv",
        "docs/research/2026-12-05-cdse-gap-checks-waterbodies.csv",
        "docs/research/2026-12-05-cdse-gap-checks.json",
    ]
    for name, size, digest in found:
        data = (REPO / name).read_bytes()
        assert len(data) == int(size), name
        assert hashlib.sha256(data).hexdigest() == digest, name
    recorded = {name: digest for name, _, digest in found}
    assert recorded[pairs.GAP_NDVI_CSV_RELPATH] == pairs.GAP_NDVI_CSV_SHA256


# Reading staged observations and one side.


def test_read_staged_observations_returns_only_the_staged_columns(
    tmp_path: Path,
) -> None:
    root, scene = _c1_root(tmp_path)
    store = OutputStore(str(root))
    frame = pairs.read_staged_observations(store, {scene.item_id})
    assert list(frame.columns) == list(pairs.STAGED_COLUMNS)
    assert len(frame) == 3
    other = pairs.read_staged_observations(store, {"other"})
    assert other.empty
    assert list(other.columns) == list(pairs.STAGED_COLUMNS)


def test_read_side_carries_ndvi_and_never_reads_the_water_fields(
    tmp_path: Path,
) -> None:
    root, scene = _c1_root(tmp_path)
    side = _read_c1(root)
    assert side.name == "c1"
    assert side.succeeded == 1
    assert side.outside_window == []
    assert list(side.scenes) == [KEY]
    staged = side.scenes[KEY]
    assert staged.item_id == C1_ID
    assert staged.tile == "50HMK"
    assert staged.datetime == pd.Timestamp(scene.datetime).tz_convert("UTC")
    assert [(r.layer, r.polygon_id) for r in staged.rows] == [
        ("dea_waterbody", "dea-lake-a"),
        ("dea_waterbody", "dea-lake-b"),
        ("ramsar", "ramsar-21"),
    ]
    assert [r.ndvi_median for r in staged.rows] == [0.5, None, 0.4]
    for row in staged.rows:
        assert math.isnan(row.water_ha_index)
        assert math.isnan(row.valid_fraction)
        assert math.isnan(row.scene_coverage)
        assert row.item_id == C1_ID
        assert row.tile == "50HMK"
        assert row.datetime.tzinfo is not None
    assert 32750 in staged.source_epsgs
    assert side.source_epsgs == staged.source_epsgs


def test_source_epsgs_adds_item_level_codes() -> None:
    item = {
        "assets": {"band": {"proj:code": "EPSG:32750"}},
        "properties": {"proj:epsg": 32749, "proj:code": "EPSG:32751"},
    }
    assert pairs.source_epsgs(item) == (32749, 32750, 32751)
    assert pairs.source_epsgs({"assets": {}, "properties": {}}) == ()


def test_read_side_reads_a_cdse_root(tmp_path: Path) -> None:
    scene = _cdse_scene(tmp_path)
    root = tmp_path / "cdse"
    _write_root(root, [(scene, [_observation(scene, ndvi_median=0.41)])])
    side = pairs.read_side(
        root,
        name="cdse",
        collection="sentinel-2-l2a",
        key_of=cdse_key,
    )
    assert list(side.scenes) == [KEY]
    assert side.scenes[KEY].rows[0].ndvi_median == 0.41


# read_side refusals and the window.


def test_read_side_routes_an_out_of_window_item_aside(tmp_path: Path) -> None:
    inside = _c1_scene()
    outside = _c1_scene(
        item_id="S2A_T50HMK_20230301T021513_L2A",
        product_uri=C1_URI.replace("20221227T021341", "20230301T021341"),
        datetime_str="2023-03-01T02:26:35.330000Z",
    )
    root = tmp_path / "c1"
    _write_root(
        root,
        [(inside, [_observation(inside)]), (outside, [_observation(outside)])],
    )
    side = _read_c1(root)
    assert side.succeeded == 2
    assert side.outside_window == ["S2A_T50HMK_20230301T021513_L2A"]
    assert list(side.scenes) == [KEY]


def test_read_side_refuses_another_collection_naming_the_root(
    tmp_path: Path,
) -> None:
    root, _ = _c1_root(tmp_path)
    with pytest.raises(ValueError, match=re.escape(str(root))):
        pairs.read_side(root, name="c1", collection="sentinel-2-l2a", key_of=c1_key)


def test_read_side_refuses_two_items_with_one_key(tmp_path: Path) -> None:
    first = _c1_scene()
    second = _c1_scene(item_id="S2A_T50HMK_20221227T021514_L2A")
    root = tmp_path / "c1"
    _write_root(
        root, [(first, [_observation(first)]), (second, [_observation(second)])]
    )
    with pytest.raises(ValueError, match="S2A_T50HMK_20221227T021514_L2A"):
        _read_c1(root)


def test_read_side_refuses_a_duplicate_polygon_row(tmp_path: Path) -> None:
    scene = _c1_scene()
    root = tmp_path / "c1"
    rows = [_observation(scene, ndvi_median=0.1), _observation(scene)]
    _write_root(root, [(scene, rows)])
    with pytest.raises(ValueError, match="dea-lake-a"):
        _read_c1(root)


def test_read_side_of_an_empty_root_is_empty(tmp_path: Path) -> None:
    root = tmp_path / "empty"
    root.mkdir()
    side = _read_c1(root)
    assert side.succeeded == 0
    assert side.scenes == {}
    assert side.outside_window == []
    assert side.source_epsgs == ()


def test_in_window_includes_both_ends() -> None:
    assert pairs.in_window(KEY)
    assert pairs.in_window(KEY._replace(sensed=pairs.WINDOW_START))
    assert pairs.in_window(KEY._replace(sensed=pairs.WINDOW_END))
    after = datetime(2023, 3, 1, 2, 13, 41, tzinfo=UTC)
    assert not pairs.in_window(KEY._replace(sensed=after))


# Matching acquisitions.


def _side(*keys: AcquisitionKey) -> Any:
    return pairs.Side(
        name="side",
        succeeded=len(keys),
        scenes={key: _staged(f"item-{index}", []) for index, key in enumerate(keys)},
        outside_window=[],
        source_epsgs=(),
    )


def test_match_acquisitions_returns_three_sorted_lists() -> None:
    first, second, third, fourth = (
        KEY._replace(sensed=datetime(2022, 12, day, tzinfo=UTC))
        for day in (5, 10, 15, 20)
    )
    matched, c1_only, cdse_only = pairs.match_acquisitions(
        _side(fourth, first, third), _side(second, third, first)
    )
    assert matched == [first, third]
    assert c1_only == [fourth]
    assert cdse_only == [second]


# Pairing rows.


def test_pair_rows_pairs_the_values_of_both_sides() -> None:
    c1 = _staged("c1-item", [_stored("p1", ndvi=0.5, item_id="c1-item")])
    cdse = _staged("cdse-item", [_stored("p1", ndvi=0.62, item_id="cdse-item")])
    rows = pairs.pair_rows(
        KEY,
        c1,
        cdse,
        [_result("p1", dea=0.45, difference=0.05, within=True, n_compared=500)],
        [_result("p1", dea=0.45, difference=0.17, within=False, n_compared=490)],
    )
    assert len(rows) == 1
    row = rows[0]
    assert (row.key, row.layer, row.polygon_id, row.tile) == (
        KEY,
        "dea_waterbody",
        "p1",
        "50HMK",
    )
    assert row.c1 == pairs.SideValue(
        item_id="c1-item",
        stored_ndvi=0.5,
        ndvi_dea=0.45,
        abs_difference=0.05,
        within_tolerance=True,
        skip_reason="",
        dea_item="dea-1",
        dea_maturity="final",
        n_compared=500,
    )
    assert row.cdse.item_id == "cdse-item"
    assert row.cdse.stored_ndvi == 0.62
    assert row.cdse.within_tolerance is False
    assert row.cdse.abs_difference == 0.17
    assert row.cdse.n_compared == 490


def test_pair_rows_keeps_the_stored_value_of_a_skipped_side() -> None:
    c1 = _staged("c1-item", [_stored("p1", ndvi=0.5)])
    cdse = _staged("cdse-item", [_stored("p1", ndvi=0.6)])
    skipped = _result(
        "p1",
        within=None,
        dea=None,
        difference=None,
        skip="fewer than 100 compared pixels",
        n_compared=53,
    )
    rows = pairs.pair_rows(KEY, c1, cdse, [skipped], [_result("p1")])
    assert rows[0].c1.stored_ndvi == 0.5
    assert rows[0].c1.within_tolerance is None
    assert rows[0].c1.ndvi_dea is None
    assert rows[0].c1.skip_reason == "fewer than 100 compared pixels"
    assert rows[0].c1.n_compared == 53
    assert rows[0].cdse.stored_ndvi == 0.6


def test_pair_rows_marks_a_polygon_missing_on_one_side() -> None:
    c1 = _staged("c1-item", [_stored("p1"), _stored("p2", layer="ramsar")])
    cdse = _staged("cdse-item", [_stored("p1")])
    rows = pairs.pair_rows(
        KEY, c1, cdse, [_result("p1"), _result("p2", layer="ramsar")], [_result("p1")]
    )
    by_polygon = {row.polygon_id: row for row in rows}
    assert by_polygon["p2"].cdse == pairs.SideValue(
        item_id="cdse-item",
        stored_ndvi=None,
        ndvi_dea=None,
        abs_difference=None,
        within_tolerance=None,
        skip_reason=pairs.NO_STORED_ROW,
        dea_item=None,
        dea_maturity=None,
        n_compared=None,
    )
    assert by_polygon["p2"].c1.within_tolerance is True
    assert by_polygon["p2"].layer == "ramsar"


def test_pair_rows_refuses_a_layer_mismatch() -> None:
    c1 = _staged("c1-item", [_stored("p1", layer="ramsar")])
    cdse = _staged("cdse-item", [_stored("p1", layer="dea_waterbody")])
    with pytest.raises(ValueError, match="p1"):
        pairs.pair_rows(KEY, c1, cdse, [], [])


def test_pair_rows_refuses_a_result_without_a_stored_row() -> None:
    c1 = _staged("c1-item", [_stored("p1")])
    cdse = _staged("cdse-item", [_stored("p1")])
    with pytest.raises(ValueError, match="p9"):
        pairs.pair_rows(KEY, c1, cdse, [_result("p1"), _result("p9")], [])


def test_pair_rows_refuses_two_results_for_one_polygon() -> None:
    c1 = _staged("c1-item", [_stored("p1")])
    cdse = _staged("cdse-item", [_stored("p1")])
    with pytest.raises(ValueError, match="p1"):
        pairs.pair_rows(KEY, c1, cdse, [], [_result("p1"), _result("p1")])


def test_pair_rows_orders_by_layer_then_polygon() -> None:
    c1 = _staged("c1-item", [_stored("b"), _stored("a", layer="ramsar"), _stored("c")])
    cdse = _staged("cdse-item", [_stored("a", layer="ramsar"), _stored("d")])
    rows = pairs.pair_rows(KEY, c1, cdse, [], [])
    assert [(row.layer, row.polygon_id) for row in rows] == [
        ("dea_waterbody", "b"),
        ("dea_waterbody", "c"),
        ("dea_waterbody", "d"),
        ("ramsar", "a"),
    ]


def test_sort_pairs_orders_across_acquisitions() -> None:
    early = KEY._replace(sensed=datetime(2022, 12, 5, 2, 0, 0, tzinfo=UTC))
    other_tile = KEY._replace(tile="50HLJ")
    other_orbit = KEY._replace(orbit=61)
    rows = [
        _pair(KEY, layer="ramsar", polygon_id="a"),
        _pair(other_orbit, polygon_id="a"),
        _pair(KEY, polygon_id="z"),
        _pair(other_tile, polygon_id="a"),
        _pair(KEY, polygon_id="b"),
        _pair(early, polygon_id="a"),
    ]
    ordered = pairs.sort_pairs(rows)
    assert [
        (row.key.sensed, row.key.tile, row.key.orbit, row.layer, row.polygon_id)
        for row in ordered
    ] == [
        (early.sensed, "50HMK", 60, "dea_waterbody", "a"),
        (KEY.sensed, "50HLJ", 60, "dea_waterbody", "a"),
        (KEY.sensed, "50HMK", 60, "dea_waterbody", "b"),
        (KEY.sensed, "50HMK", 60, "dea_waterbody", "z"),
        (KEY.sensed, "50HMK", 60, "ramsar", "a"),
        (KEY.sensed, "50HMK", 61, "dea_waterbody", "a"),
    ]


# Rows with both sides compared.


def test_both_sides_drops_a_row_skipped_on_either_side() -> None:
    rows = [
        _pair(polygon_id="both"),
        _pair(polygon_id="outside-on-one-side", cdse_within=False),
        _pair(polygon_id="c1-skipped", c1_within=None),
        _pair(polygon_id="cdse-skipped", cdse_within=None),
    ]
    kept = pairs.both_sides(rows)
    assert [row.polygon_id for row in kept] == ["both", "outside-on-one-side"]


def test_both_stored_count_excludes_rows_missing_on_a_side() -> None:
    rows = [
        _pair(polygon_id="a"),
        _pair(polygon_id="b", c1_within=None, c1_skip=pairs.NO_STORED_ROW),
        _pair(polygon_id="c", cdse_within=None, cdse_skip=pairs.NO_STORED_ROW),
        _pair(polygon_id="d", c1_within=None, c1_skip="fewer than 100 compared pixels"),
    ]
    assert pairs.both_stored_count(rows) == 2


# Paired counts.


def test_paired_counts_on_four_compared_and_two_skipped_rows() -> None:
    rows = [
        _pair(polygon_id="ff", c1_within=False, cdse_within=False),
        _pair(polygon_id="tf", c1_within=True, cdse_within=False),
        _pair(polygon_id="ft", c1_within=False, cdse_within=True),
        _pair(polygon_id="tt", c1_within=True, cdse_within=True),
        _pair(polygon_id="s1", c1_within=None),
        _pair(polygon_id="s2", cdse_within=None),
    ]
    counts = pairs.paired_counts(rows)
    assert counts["rows"] == 4
    assert counts["c1_outside"] == 2
    assert counts["cdse_outside"] == 2
    assert counts["outside_both"] == 1
    assert counts["outside_cdse_only"] == 1
    assert counts["outside_c1_only"] == 1
    assert counts["outside_neither"] == 1
    assert counts["c1_outside_share"] == 0.5
    assert counts["cdse_outside_share"] == 0.5
    assert counts["difference_pp"] == 0.0
    assert counts["dea_item_differs"] == 0


def test_paired_counts_difference_is_cdse_minus_c1_in_percentage_points() -> None:
    rows = [
        _pair(polygon_id="a", c1_within=True, cdse_within=False),
        _pair(polygon_id="b", c1_within=True, cdse_within=False),
        _pair(polygon_id="c", c1_within=True, cdse_within=True),
    ]
    counts = pairs.paired_counts(rows)
    assert counts["c1_outside"] == 0
    assert counts["cdse_outside"] == 2
    assert counts["difference_pp"] == pytest.approx(200 / 3, rel=1e-9)
    assert counts["difference_pp"] > 0
    assert counts["cdse_outside_share"] == pytest.approx(2 / 3)


def test_paired_counts_of_no_rows_has_no_shares() -> None:
    counts = pairs.paired_counts([])
    assert counts["rows"] == 0
    assert counts["c1_outside"] == 0
    assert counts["cdse_outside"] == 0
    assert counts["c1_outside_share"] is None
    assert counts["cdse_outside_share"] is None
    assert counts["difference_pp"] is None
    assert counts["outside_both"] == 0
    assert counts["dea_item_differs"] == 0


def test_paired_counts_counts_differing_dea_items_on_compared_rows() -> None:
    rows = [
        _pair(polygon_id="same"),
        _pair(polygon_id="differs", cdse_dea_item="dea-2"),
        _pair(polygon_id="skipped", cdse_dea_item="dea-2", cdse_within=None),
    ]
    assert pairs.paired_counts(rows)["dea_item_differs"] == 1


def test_grouped_counts_by_layer_and_by_tile_have_sorted_keys() -> None:
    rows = [
        _pair(polygon_id="a", layer="ramsar", cdse_within=False),
        _pair(polygon_id="b", layer="dea_waterbody"),
        _pair(KEY._replace(tile="50HLJ"), polygon_id="c", layer="dea_waterbody"),
    ]
    by_layer = pairs.grouped_counts(rows, lambda row: row.layer)
    assert list(by_layer) == ["dea_waterbody", "ramsar"]
    assert by_layer["dea_waterbody"]["rows"] == 2
    assert by_layer["ramsar"]["rows"] == 1
    assert by_layer["ramsar"]["cdse_outside"] == 1
    by_tile = pairs.grouped_counts(rows, lambda row: row.tile)
    assert list(by_tile) == ["50HLJ", "50HMK"]
    assert by_tile["50HLJ"]["rows"] == 1
    assert by_tile["50HMK"]["rows"] == 2


# The committed gap CSV breakdown.

GAP_HEADER = (
    "scene,tile,polygon_id,layer,pass_datetime,ndvi_pipeline,ndvi_dea,"
    "abs_difference,within_tolerance,dea_item,dea_maturity,n_compared,skip_reason"
)


def _gap_line(month: str, layer: str, within: str, skip: str = "") -> str:
    return (
        f"s,50HMK,p,{layer},{month}-05T02:13:51+00:00,0.5,0.4,0.1,{within},"
        f"d,final,100,{skip}"
    )


def test_gap_csv_breakdown_counts_a_small_text() -> None:
    text = "\n".join(
        [
            GAP_HEADER,
            _gap_line("2022-01", "ramsar", "true"),
            _gap_line("2022-01", "ramsar", "false"),
            _gap_line("2022-01", "dea_waterbody", "", "fewer than 100 pixels"),
            _gap_line("2022-02", "dea_waterbody", "true"),
            _gap_line("2022-02", "dea_waterbody", "false"),
            _gap_line("2022-02", "dea_waterbody", "false"),
            _gap_line("2022-03", "dea_waterbody", "", "no DEA ARD item"),
            "",
        ]
    )
    result = pairs.gap_csv_breakdown(text)
    assert result["total"] == {
        "rows": 7,
        "compared": 5,
        "within_tolerance": 2,
        "outside_tolerance": 3,
        "skipped": 2,
        "outside_share": 0.6,
    }
    assert list(result["by_month"]) == ["2022-01", "2022-02", "2022-03"]
    assert result["by_month"]["2022-01"] == {
        "rows": 3,
        "compared": 2,
        "within_tolerance": 1,
        "outside_tolerance": 1,
        "skipped": 1,
        "outside_share": 0.5,
    }
    assert result["by_month"]["2022-02"]["outside_share"] == pytest.approx(2 / 3)
    assert result["by_month"]["2022-03"]["compared"] == 0
    assert result["by_month"]["2022-03"]["outside_share"] is None
    assert list(result["by_layer"]) == ["dea_waterbody", "ramsar"]
    assert result["by_layer"]["ramsar"]["rows"] == 2
    assert result["by_layer"]["dea_waterbody"]["rows"] == 5


def test_gap_csv_breakdown_reproduces_the_gap_run_figures() -> None:
    text = pairs.read_gap_ndvi_csv(REPO / pairs.GAP_NDVI_CSV_RELPATH)
    result = pairs.gap_csv_breakdown(text)
    fields = ("rows", "compared", "within_tolerance", "outside_tolerance", "skipped")

    def figures(counts: dict[str, Any]) -> tuple[int, ...]:
        return tuple(counts[field] for field in fields)

    assert figures(result["total"]) == (62895, 26972, 14554, 12418, 35923)
    assert figures(result["by_layer"]["dea_waterbody"]) == (
        61529,
        25662,
        13696,
        11966,
        35867,
    )
    assert figures(result["by_layer"]["ramsar"]) == (1366, 1310, 858, 452, 56)
    assert set(result["by_month"]) <= set(pairs.GAP_MONTHS)
    monthly = [figures(counts) for counts in result["by_month"].values()]
    assert tuple(sum(column) for column in zip(*monthly, strict=True)) == figures(
        result["total"]
    )
    assert result["total"]["outside_share"] == pytest.approx(12418 / 26972)


def test_read_gap_ndvi_csv_refuses_a_modified_copy(tmp_path: Path) -> None:
    changed = tmp_path / "ndvi.csv"
    changed.write_bytes((REPO / pairs.GAP_NDVI_CSV_RELPATH).read_bytes() + b"\n")
    with pytest.raises(ValueError, match=pairs.GAP_NDVI_CSV_SHA256):
        pairs.read_gap_ndvi_csv(changed)


# The window.


def test_window_months_and_months_not_covered() -> None:
    assert pairs.window_months() == ["2022-12", "2023-01", "2023-02"]
    assert pairs.months_not_covered() == list(pairs.GAP_MONTHS)
    assert len(pairs.GAP_MONTHS) == 11


def test_window_matches_the_overlap_config() -> None:
    settings = load_cdse_settings(REPO / "config" / "cdse-overlap.toml")
    assert pairs.WINDOW_START == settings.start
    assert pairs.WINDOW_END == settings.end


# Labels and hashes.


def test_acquisition_label_matches_the_overlap_script() -> None:
    overlap = _load_module(OVERLAP_SCRIPT, "research_cdse_overlap_for_pairs_test")
    assert pairs.acquisition_label(KEY) == overlap.acquisition_label(KEY)
    assert pairs.acquisition_label(KEY) == "2022-12-27T02:13:41Z R060 T50HMK"
    assert pairs.sensed_text(KEY) == "2022-12-27T02:13:41Z"


def test_file_sha256_matches_hashlib(tmp_path: Path) -> None:
    path = tmp_path / "file.txt"
    path.write_bytes(b"abc")
    assert pairs.file_sha256(path) == hashlib.sha256(b"abc").hexdigest()


# ---- Running the NDVI check on both sides -----------------------------------

LAKE_ID = "dea-qd635epws_v3"
RAMSAR_ID = "ramsar-901"
SCENE_GRID = Grid(Affine(10.0, 0, 388000.0, 0, -10.0, 6446000.0), 400, 600, 32750)
NBART = NbartItem(
    item_id="dea-item-1",
    collection="ga_s2am_ard_3",
    maturity="final",
    product_name="S2A_MSIL1C_20221227T021341_N0509_R060_T50HMK_20221227T040000",
    epsg=32750,
    red_href="red.tif",
    nir_href="nir.tif",
)
C1_XML = (FIXTURE_DIR / "product_metadata.xml").read_text()
CDSE_XML = metadata_xml().decode()
FAKE_ACCESS = "FAKE-ACCESS-123"
FAKE_SECRET = "FAKE-SECRET-456"
OTHER_KEY = AcquisitionKey(datetime(2023, 1, 6, 2, 13, 41, tzinfo=UTC), 60, "50HMK")


class FakeReader:
    """Answers open_grid and read_text; pixels come from stubs.

    The c1 product XML is for the https hrefs of Earth Search items and the CDSE
    XML for the local paths of a CDSE download cache.
    """

    def __init__(
        self,
        *,
        c1_xml: str = C1_XML,
        grid_error: Exception | None = None,
        text_error: Exception | None = None,
    ) -> None:
        self.c1_xml = c1_xml
        self.grid_error = grid_error
        self.text_error = text_error

    def open_grid(self, href: str) -> Grid:
        if self.grid_error is not None:
            raise self.grid_error
        return SCENE_GRID

    def read(self, href: str, window: Window) -> np.ndarray:
        raise AssertionError("pixel reads are stubbed")

    def read_overview(self, href: str, factor: int) -> np.ndarray:
        raise AssertionError("unused")

    def read_text(self, href: str) -> str:
        if self.text_error is not None:
            raise self.text_error
        return self.c1_xml if href.startswith("https://") else CDSE_XML


def _polygons() -> list[AoiPolygon]:
    return [
        AoiPolygon(
            polygon_id=pid,
            site="test",
            layer=layer,
            geometry=geometry,
            geometry_4326=GEOM_4326,
        )
        for pid, layer, geometry in (
            (LAKE_ID, "dea_waterbody", box(389000, 6442000, 390000, 6443000)),
            (RAMSAR_ID, "ramsar", box(389000, 6443000, 390000, 6444000)),
        )
    ]


def _settings() -> Any:
    return load_cdse_settings(REPO / "config" / "cdse-overlap.toml")


def _stack() -> BandStack:
    band = np.full((2, 2), 0.1, np.float32)
    return BandStack(
        green=band,
        red=band,
        nir=band,
        swir16=band,
        scl=np.full((2, 2), 4, np.uint8),
        transform=Affine(10.0, 0, 389000.0, 0, -10.0, 6443000.0),
        epsg=32750,
    )


class Recorder:
    """Records what the verify stubs were given."""

    def __init__(self) -> None:
        self.find: list[Any] = []
        self.check: list[dict[str, Any]] = []


def _check(passed: bool | None, measured: float | None, **detail: Any) -> Check:
    return Check(
        ndvi_verify.CHECK_NAME,
        passed,
        measured,
        0.05,
        "DEA STAC",
        {
            "dea_item": "dea-item-1",
            "dea_maturity": "final",
            "dea_ndvi_median": 0.51,
            "n_compared": 250,
            **detail,
        },
    )


def _stub_verify(
    monkeypatch: pytest.MonkeyPatch,
    *,
    nbart: NbartItem | None = NBART,
    check: Check | None = None,
    find_error: Exception | None = None,
) -> Recorder:
    recorder = Recorder()
    result = _check(True, 0.01) if check is None else check

    def find(scene: Any, bbox: Any) -> NbartItem | None:
        recorder.find.append((scene, bbox))
        if find_error is not None:
            raise find_error
        return nbart

    def scene_check(
        scene: Any, stack: Any, planned: Any, inside: Any, **kwargs: Any
    ) -> Check:
        recorder.check.append({"scene": scene, **kwargs})
        return result

    monkeypatch.setattr(ndvi_verify, "find_nbart_item", find)
    monkeypatch.setattr(ndvi_verify, "ndvi_scene_check", scene_check)
    monkeypatch.setattr(
        pairs.gap, "read_stack", lambda scene, planned, reader: _stack()
    )
    return recorder


def _asset_files(item: dict[str, Any], cache: Path) -> list[tuple[str, str, Path]]:
    settings = _settings()
    keys = (
        settings.band_assets.green,
        settings.band_assets.red,
        settings.band_assets.nir,
        settings.band_assets.swir16,
        settings.scl_asset,
        settings.metadata_asset,
    )
    return [
        (
            key,
            item["assets"][key]["href"],
            cache
            / item["id"]
            / PurePosixPath(urlsplit(item["assets"][key]["href"]).path).name,
        )
        for key in keys
    ]


def _cache_item(item: dict[str, Any], cache: Path) -> None:
    for _, _, path in _asset_files(item, cache):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


class FakeFetcher:
    """A stub downloader that writes empty asset files and returns six records."""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[str] = []
        self.error = error

    def __call__(self, item: dict[str, Any], cache: Path) -> object:
        self.calls.append(item["id"])
        if self.error is not None:
            raise self.error
        records = []
        for key, href, path in _asset_files(item, cache):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            records.append(
                DownloadRecord(
                    key,
                    href,
                    path,
                    size=10,
                    checksum="x",
                    algorithm="sha3-256",
                    verified=True,
                )
            )
        return records


def _cdse_other_scene(tmp_path: Path) -> Any:
    text = json.dumps(load_cdse_fixture("cdse_dec2022_c1held"))
    text = text.replace("20221227", "20230106").replace("2022-12-27", "2023-01-06")
    item = json.loads(text)
    return scene_from_cdse_item(item, local_paths(item, tmp_path / "dl2"), _settings())


def _c1_entry(scene: Any) -> tuple[Any, list[Any]]:
    return scene, [
        _observation(scene, polygon_id=LAKE_ID, ndvi_median=0.5),
        _observation(scene, polygon_id=RAMSAR_ID, layer="ramsar", ndvi_median=0.4),
    ]


def _run_roots(tmp_path: Path) -> tuple[Path, Path, Path, Any]:
    """A c1 root and a CDSE root that share KEY, and an empty cache.

    c1 stores both polygons of KEY. CDSE stores the lake only, and holds a second
    acquisition that c1 lacks.
    """
    c1_root = tmp_path / "c1"
    _write_root(c1_root, [_c1_entry(_c1_scene())])
    cdse_scene = _cdse_scene(tmp_path)
    other = _cdse_other_scene(tmp_path)
    cdse_root = tmp_path / "cdse"
    _write_root(
        cdse_root,
        [
            (
                cdse_scene,
                [_observation(cdse_scene, polygon_id=LAKE_ID, ndvi_median=0.45)],
            ),
            (other, [_observation(other, polygon_id=LAKE_ID, ndvi_median=0.45)]),
        ],
    )
    cache = tmp_path / "cache"
    cache.mkdir()
    return c1_root, cdse_root, cache, cdse_scene


def _run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    fetch: Any = None,
    precache: bool = False,
) -> tuple[Any, Path, Any]:
    c1_root, cdse_root, cache, cdse_scene = _run_roots(tmp_path)
    if precache:
        _cache_item(cdse_scene.raw, cache)
    _stub_verify(monkeypatch)
    result = pairs.run(
        c1_root,
        cdse_root,
        cache,
        cfg=_cfg(),
        settings=_settings(),
        polygons=_polygons(),
        reader=FakeReader(),
        nbart_reader_factory=lambda: FakeReader(),
        fetch_product=fetch,
    )
    return result, cache, cdse_scene


def _c1_staged(tmp_path: Path) -> Any:
    root = tmp_path / "c1-only"
    _write_root(root, [_c1_entry(_c1_scene())])
    return _read_c1(root).scenes[KEY]


def _c1_rows(staged: Any, *, reader: Any = None, polygons: Any = None) -> list[Any]:
    by_id = {p.polygon_id: p for p in (_polygons() if polygons is None else polygons)}
    return list(
        pairs.c1_scene_rows(
            staged,
            by_id,
            (115.8, -32.2, 115.81, -32.19),
            cfg=_cfg(),
            reader=FakeReader() if reader is None else reader,
            nbart_reader_factory=lambda: FakeReader(),
        )
    )


def test_c1_scene_rows_pass_the_c1_scene_and_stored_median_to_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    recorder = _stub_verify(monkeypatch, check=_check(False, 0.06))
    rows = _c1_rows(_c1_staged(tmp_path))
    assert [r.polygon_id for r in rows] == [LAKE_ID, RAMSAR_ID]
    first = recorder.check[0]
    assert first["scene"].collection == "sentinel-2-c1-l2a"
    assert first["measured_median"] == 0.5
    assert first["expected_epsg"] == 32750
    assert first["min_pixels"] == 100
    assert first["scene_grid"] == SCENE_GRID
    assert first["nbart"] is NBART
    assert [c["measured_median"] for c in recorder.check] == [0.5, 0.4]
    row = rows[0]
    assert row.within_tolerance is False
    assert row.difference == 0.06
    assert row.value_reference == 0.51
    assert row.dea_item == "dea-item-1"
    assert row.dea_maturity == "final"
    assert row.n_compared == 250
    assert row.skip_reason == ""


@pytest.mark.parametrize(
    ("setup", "expected"),
    [
        ("no_dea", gap.NO_DEA_ITEM),
        ("find_raises", "find_nbart_item error: RuntimeError"),
        ("scaling", "reflectance scaling mismatch"),
        ("xml_unreadable", "product XML not checked: OSError"),
        ("no_scl", "scene build error: ItemGuardError"),
        ("grid_raises", "scene grid error: OSError"),
    ],
)
def test_c1_scene_rows_skip_every_row_with_the_gap_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, setup: str, expected: str
) -> None:
    kwargs: dict[str, Any] = {}
    reader = FakeReader()
    if setup == "no_dea":
        kwargs["nbart"] = None
    elif setup == "find_raises":
        kwargs["find_error"] = RuntimeError("boom")
    elif setup == "scaling":
        reader = FakeReader(c1_xml=C1_XML.replace(">10000<", ">9999<"))
    elif setup == "xml_unreadable":
        reader = FakeReader(text_error=OSError("gone"))
    elif setup == "grid_raises":
        reader = FakeReader(grid_error=OSError("gone"))
    recorder = _stub_verify(monkeypatch, **kwargs)
    staged = _c1_staged(tmp_path)
    if setup == "no_scl":
        item = copy.deepcopy(staged.item)
        del item["assets"]["scl"]
        staged = dataclasses.replace(staged, item=item)
    rows = _c1_rows(staged, reader=reader)
    assert [r.polygon_id for r in rows] == [LAKE_ID, RAMSAR_ID]
    assert all(r.skip_reason.startswith(expected) for r in rows)
    assert all(r.within_tolerance is None for r in rows)
    assert recorder.check == []


def test_c1_scene_rows_raise_for_a_row_without_a_polygon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stub_verify(monkeypatch)
    staged = _c1_staged(tmp_path)
    with pytest.raises(ValueError, match=RAMSAR_ID):
        _c1_rows(staged, polygons=_polygons()[:1])


# Download counting.


def _records(*, verified: bool = True, size: int = 10, count: int = 2) -> list[Any]:
    return [
        DownloadRecord(
            f"k{n}",
            f"s3://x/{n}",
            Path(f"/x/{n}"),
            size=size,
            checksum="x",
            algorithm="sha3-256",
            verified=verified,
        )
        for n in range(count)
    ]


def test_counting_fetcher_counts_files_bytes_and_verified_products() -> None:
    counts = pairs.DownloadCounts()
    returned = _records()
    fetch = pairs.counting_fetcher(lambda item, cache: returned, counts)
    assert fetch({}, Path("c")) is returned
    assert (counts.verified, counts.files, counts.bytes) == (1, 2, 20)
    pairs.counting_fetcher(lambda item, cache: _records(count=3), counts)({}, Path("c"))
    assert (counts.verified, counts.files, counts.bytes) == (2, 5, 50)


def test_counting_fetcher_does_not_verify_an_unverified_or_empty_product() -> None:
    counts = pairs.DownloadCounts()
    pairs.counting_fetcher(lambda i, c: _records(verified=False), counts)({}, Path("c"))
    pairs.counting_fetcher(lambda i, c: [], counts)({}, Path("c"))
    pairs.counting_fetcher(lambda i, c: [object()], counts)({}, Path("c"))
    assert counts.verified == 0


def test_counting_fetcher_ignores_a_non_list_return_and_propagates_errors() -> None:
    counts = pairs.DownloadCounts()
    assert pairs.counting_fetcher(lambda i, c: None, counts)({}, Path("c")) is None
    assert (counts.verified, counts.files, counts.bytes) == (0, 0, 0)

    def refuse(item: dict[str, Any], cache: Path) -> object:
        raise CdseAuthError("denied")

    with pytest.raises(CdseAuthError):
        pairs.counting_fetcher(refuse, counts)({}, Path("c"))


# run().


def test_run_pairs_a_matched_acquisition_and_fetches_only_that_product(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetcher = FakeFetcher()
    result, cache, cdse_scene = _run(tmp_path, monkeypatch, fetch=fetcher)
    assert result.matched == [KEY]
    assert result.c1_only == []
    assert result.cdse_only == [OTHER_KEY]
    assert [(r.key, r.polygon_id) for r in result.rows] == [
        (KEY, LAKE_ID),
        (KEY, RAMSAR_ID),
    ]
    lake, ramsar = result.rows
    assert lake.c1.stored_ndvi == 0.5
    assert lake.cdse.stored_ndvi == 0.45
    assert lake.c1.within_tolerance is True
    assert lake.cdse.within_tolerance is True
    assert ramsar.c1.within_tolerance is True
    assert ramsar.cdse.skip_reason == pairs.NO_STORED_ROW
    assert ramsar.cdse.within_tolerance is None
    assert fetcher.calls == [cdse_scene.item_id]
    assert [r.polygon_id for r in result.c1_results] == [LAKE_ID, RAMSAR_ID]
    assert [r.polygon_id for r in result.cdse_results] == [LAKE_ID]
    assert result.download_enabled is True
    tally = result.tally
    assert (tally.downloaded, tally.deleted, tally.refused) == (1, 1, False)
    downloads = result.downloads
    assert (downloads.verified, downloads.files, downloads.bytes) == (1, 6, 60)
    assert not (cache / cdse_scene.item_id).exists()


def test_run_never_checks_a_one_sided_acquisition(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetcher = FakeFetcher()
    result, _, _ = _run(tmp_path, monkeypatch, fetch=fetcher)
    assert len(fetcher.calls) == 1
    assert {r.key for r in result.rows} == {KEY}
    assert result.cdse.scenes[OTHER_KEY].item_id not in fetcher.calls


def test_run_without_a_fetcher_skips_an_uncached_product(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, _, _ = _run(tmp_path, monkeypatch)
    assert result.download_enabled is False
    lake = result.rows[0]
    assert lake.c1.within_tolerance is True
    assert lake.cdse.skip_reason == gap.NOT_CACHED
    assert result.downloads == pairs.DownloadCounts()


def test_run_keeps_a_product_folder_that_was_already_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetcher = FakeFetcher()
    result, cache, cdse_scene = _run(
        tmp_path, monkeypatch, fetch=fetcher, precache=True
    )
    assert fetcher.calls == []
    assert (cache / cdse_scene.item_id).is_dir()
    assert (result.tally.downloaded, result.tally.deleted) == (0, 0)
    assert result.downloads == pairs.DownloadCounts()
    assert result.rows[0].cdse.within_tolerance is True


def test_run_records_an_eodata_refusal_and_skips_the_cdse_side(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetcher = FakeFetcher(CdseAuthError("denied"))
    result, _, _ = _run(tmp_path, monkeypatch, fetch=fetcher)
    assert result.tally.refused is True
    lake = result.rows[0]
    assert lake.cdse.skip_reason == gap.EODATA_REFUSED
    assert lake.c1.within_tolerance is True
    assert result.downloads == pairs.DownloadCounts()


def _run_args(tmp_path: Path, c1: Path, cdse: Path, cfg: Any) -> dict[str, Any]:
    return {
        "c1_root": c1,
        "cdse_root": cdse,
        "cache": tmp_path / "cache",
        "cfg": cfg,
        "settings": _settings(),
        "polygons": _polygons(),
        "reader": FakeReader(),
    }


def test_run_refuses_identical_roots(tmp_path: Path) -> None:
    root = tmp_path / "root"
    root.mkdir()
    with pytest.raises(ValueError, match="same"):
        pairs.run(**_run_args(tmp_path, root, root, _cfg()))


@pytest.mark.parametrize("which", ["c1", "cdse"])
def test_run_refuses_a_root_inside_the_output_store(tmp_path: Path, which: str) -> None:
    store = tmp_path / "store"
    store.mkdir()
    cfg = _cfg()
    cfg = cfg.model_copy(
        update={"output": cfg.output.model_copy(update={"root": str(store)})}
    )
    inside = store / "inner"
    outside = tmp_path / "outside"
    inside.mkdir()
    outside.mkdir()
    c1, cdse = (inside, outside) if which == "c1" else (outside, inside)
    with pytest.raises(ValueError, match="output"):
        pairs.run(**_run_args(tmp_path, c1, cdse, cfg))
    with pytest.raises(ValueError, match="output"):
        pairs.run(**_run_args(tmp_path, store, outside, cfg))


# Outputs.


def _document(result: Any, tmp_path: Path) -> dict[str, Any]:
    breakdown = pairs.gap_csv_breakdown(
        pairs.read_gap_ndvi_csv(REPO / pairs.GAP_NDVI_CSV_RELPATH)
    )
    return pairs.report(
        result,
        cfg=_cfg(),
        settings=_settings(),
        inputs={"c1_root": "c1", "cdse_root": "cdse"},
        outputs={"csv": str(tmp_path / "o.csv"), "json": str(tmp_path / "o.json")},
        gap_breakdown=breakdown,
        started_at="2026-12-07T00:00:00+00:00",
        finished_at="2026-12-07T00:01:00+00:00",
    )


def _keys(value: Any) -> list[str]:
    if isinstance(value, dict):
        found: list[str] = []
        for key, inner in value.items():
            found.append(key)
            found.extend(_keys(inner))
        return found
    if isinstance(value, list):
        return [key for inner in value for key in _keys(inner)]
    return []


def test_pair_columns_are_the_specified_order() -> None:
    assert pairs.PAIR_COLUMNS == (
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


def test_pairs_csv_text_writes_true_false_and_empty_cells() -> None:
    row = _pair(c1_within=True, cdse_within=False, cdse_dea_item=None)
    lines = pairs.pairs_csv_text([row]).splitlines()
    assert lines[0].split(",") == list(pairs.PAIR_COLUMNS)
    cells = dict(zip(pairs.PAIR_COLUMNS, next(csv.reader([lines[1]])), strict=True))
    assert cells["acquisition"] == "2022-12-27T02:13:41Z R060 T50HMK"
    assert cells["sensed"] == "2022-12-27T02:13:41Z"
    assert cells["relative_orbit"] == "60"
    assert cells["tile"] == "50HMK"
    assert cells["within_tolerance_c1"] == "true"
    assert cells["within_tolerance_cdse"] == "false"
    assert cells["skip_reason_c1"] == ""
    assert cells["dea_item_cdse"] == ""
    assert cells["n_compared_c1"] == "100"
    assert cells["ndvi_dea_c1"] == "0.4"


def test_report_holds_the_specified_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, _, _ = _run(tmp_path, monkeypatch, fetch=FakeFetcher())
    document = _document(result, tmp_path)
    assert set(document) == {
        "script",
        "script_sha256",
        "git_commit",
        "gap_script",
        "gap_script_sha256",
        "pre_registration",
        "started_at",
        "finished_at",
        "tolerance",
        "window",
        "crs",
        "units",
        "inputs",
        "outputs",
        "acquisitions",
        "downloads",
        "sides",
        "both_sides",
        "gap_2022",
    }
    assert document["script"] == pairs.SCRIPT_RELPATH
    assert document["script_sha256"] == pairs.file_sha256(SCRIPT)
    assert document["gap_script_sha256"] == pairs.GAP_SCRIPT_SHA256
    assert document["tolerance"] == {
        "ndvi_median_tolerance": 0.05,
        "min_clear_pixels": 100,
    }
    assert document["window"]["months"] == ["2022-12", "2023-01", "2023-02"]
    assert document["crs"]["operation"] == "EPSG:32750"
    assert document["crs"]["source"]["c1"] == ["EPSG:32750"]
    acquisitions = document["acquisitions"]
    assert acquisitions["matched"] == 1
    assert acquisitions["c1_in_window"] == 1
    assert acquisitions["cdse_in_window"] == 2
    assert acquisitions["c1_succeeded"] == 1
    assert acquisitions["cdse_outside_window"] == 0
    assert acquisitions["cdse_only"] == [
        {
            "acquisition": pairs.acquisition_label(OTHER_KEY),
            "item_id": result.cdse.scenes[OTHER_KEY].item_id,
        }
    ]
    assert document["downloads"] == {
        "enabled": True,
        "downloaded": 1,
        "verified": 1,
        "files": 6,
        "bytes": 60,
        "deleted": 1,
        "refused": False,
    }
    assert document["sides"]["c1"]["total"]["rows"] == 2
    assert document["sides"]["cdse"]["total"]["rows"] == 1
    assert document["both_sides"]["both_stored_rows"] == 1
    assert document["both_sides"]["total"]["rows"] == 1
    assert document["gap_2022"]["months_not_covered"][0] == "2022-01"
    assert document["gap_2022"]["csv_sha256"] == pairs.GAP_NDVI_CSV_SHA256


def test_write_outputs_writes_a_csv_and_a_strict_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, _, _ = _run(tmp_path, monkeypatch, fetch=FakeFetcher())
    document = _document(result, tmp_path)
    out_csv = tmp_path / "out" / "pairs.csv"
    out_json = tmp_path / "out" / "pairs.json"
    pairs.write_outputs(result, out_csv=out_csv, out_json=out_json, document=document)
    assert out_csv.read_text().splitlines()[0].split(",") == list(pairs.PAIR_COLUMNS)
    text = out_json.read_text()
    assert text.endswith("}\n")
    assert json.loads(text) == document
    # dea_waterbody is a layer name that appears as a data key, not a field name.
    names = [k for k in _keys(document) if k != "dea_waterbody"]
    for name in [*names, *pairs.PAIR_COLUMNS]:
        assert "water" not in name
        assert "wet" not in name
        assert name not in ("rho", "z", "agreement", "valid_fraction")


def test_write_outputs_writes_nothing_when_the_document_holds_nan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result, _, _ = _run(tmp_path, monkeypatch, fetch=FakeFetcher())
    document = _document(result, tmp_path)
    document["bad"] = float("nan")
    out_csv = tmp_path / "out" / "pairs.csv"
    out_json = tmp_path / "out" / "pairs.json"
    with pytest.raises(ValueError, match="Out of range"):
        pairs.write_outputs(
            result, out_csv=out_csv, out_json=out_json, document=document
        )
    assert not (tmp_path / "out").exists()


# main().


def test_help_lists_the_options_and_exits_zero(tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    for option in ("--c1-root", "--cdse-root", "--out-csv", "--out-json", "--download"):
        assert option in done.stdout


def _main_args(tmp_path: Path, *extra: str, c1: str | None = None) -> list[str]:
    c1_dir = tmp_path / "c1-arg"
    cdse_dir = tmp_path / "cdse-arg"
    c1_dir.mkdir(exist_ok=True)
    cdse_dir.mkdir(exist_ok=True)
    return [
        "--c1-root",
        str(c1_dir) if c1 is None else c1,
        "--cdse-root",
        str(cdse_dir),
        "--out-csv",
        str(tmp_path / "out" / "pairs.csv"),
        "--out-json",
        str(tmp_path / "out" / "pairs.json"),
        *extra,
    ]


def test_main_refuses_a_url_root_with_exit_two(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as raised:
        pairs.main(_main_args(tmp_path, c1="s3://bucket/staging"))
    assert raised.value.code == 2


def test_main_download_without_keys_returns_one_before_loading_anything(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("CDSE_S3_ACCESS_KEY", raising=False)
    monkeypatch.delenv("CDSE_S3_SECRET_KEY", raising=False)
    calls: list[Path] = []

    def load_inputs(config: Path) -> tuple[Any, list[AoiPolygon]]:
        calls.append(config)
        return _cfg(), _polygons()

    monkeypatch.setattr(pairs.gap, "load_inputs", load_inputs)
    assert pairs.main(_main_args(tmp_path, "--download")) == 1
    assert calls == []
    assert not (tmp_path / "out").exists()


def _patch_main(monkeypatch: pytest.MonkeyPatch, fetcher: FakeFetcher) -> None:
    monkeypatch.setenv("CDSE_S3_ACCESS_KEY", FAKE_ACCESS)
    monkeypatch.setenv("CDSE_S3_SECRET_KEY", FAKE_SECRET)
    monkeypatch.setattr(pairs.gap, "load_inputs", lambda config: (_cfg(), _polygons()))
    monkeypatch.setattr(pairs, "RasterioReader", lambda: FakeReader())
    monkeypatch.setattr(pairs, "dea_reader", lambda: FakeReader())
    monkeypatch.setattr(
        pairs.gap, "make_fetcher", lambda settings, credentials: fetcher
    )
    _stub_verify(monkeypatch)


def _main_run(tmp_path: Path) -> tuple[int, Path, Path]:
    c1_root, cdse_root, cache, _ = _run_roots(tmp_path)
    out_csv = tmp_path / "out" / "pairs.csv"
    out_json = tmp_path / "out" / "pairs.json"
    code = pairs.main(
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
            "--config",
            str(REPO / "config" / "pipeline.toml"),
            "--cdse-config",
            str(REPO / "config" / "cdse-overlap.toml"),
            "--download",
        ]
    )
    return code, out_csv, out_json


def test_main_download_writes_both_outputs_and_keeps_the_keys_out(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch_main(monkeypatch, FakeFetcher())
    code, out_csv, out_json = _main_run(tmp_path)
    assert code == 0
    captured = capsys.readouterr()
    lines = [line for line in captured.out.splitlines() if line]
    assert len(lines) == 1
    assert lines[0].startswith("both sides:")
    assert lines[0].endswith("downloaded 1, verified 1, deleted 1")
    document = json.loads(out_json.read_text())
    assert document["downloads"] == {
        "enabled": True,
        "downloaded": 1,
        "verified": 1,
        "files": 6,
        "bytes": 60,
        "deleted": 1,
        "refused": False,
    }
    assert document["inputs"]["config_sha256"] == pairs.file_sha256(
        REPO / "config" / "pipeline.toml"
    )
    for text in (captured.out, captured.err, out_csv.read_text(), out_json.read_text()):
        assert FAKE_ACCESS not in text
        assert FAKE_SECRET not in text


def _main_roots_args(tmp_path: Path, c1_root: Path, cdse_root: Path) -> list[str]:
    return [
        "--c1-root",
        str(c1_root),
        "--cdse-root",
        str(cdse_root),
        "--cdse-cache",
        str(tmp_path / "cache"),
        "--out-csv",
        str(tmp_path / "out" / "pairs.csv"),
        "--out-json",
        str(tmp_path / "out" / "pairs.json"),
        "--config",
        str(REPO / "config" / "pipeline.toml"),
        "--cdse-config",
        str(REPO / "config" / "cdse-overlap.toml"),
    ]


def test_main_exits_two_when_the_roots_are_the_same_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_main(monkeypatch, FakeFetcher())
    c1_root, _, _, _ = _run_roots(tmp_path)
    with pytest.raises(SystemExit) as raised:
        pairs.main(_main_roots_args(tmp_path, c1_root, c1_root))
    assert raised.value.code == 2
    assert not (tmp_path / "out").exists()


def test_main_exits_two_when_a_root_holds_the_wrong_collection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _patch_main(monkeypatch, FakeFetcher())
    c1_root, cdse_root, _, _ = _run_roots(tmp_path)
    with pytest.raises(SystemExit) as raised:
        pairs.main(_main_roots_args(tmp_path, cdse_root, c1_root))
    assert raised.value.code == 2
    assert not (tmp_path / "out").exists()


def test_main_returns_three_when_eodata_refuses_and_still_writes_outputs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _patch_main(monkeypatch, FakeFetcher(CdseAuthError("denied")))
    code, out_csv, out_json = _main_run(tmp_path)
    assert code == 3
    assert out_csv.is_file()
    assert json.loads(out_json.read_text())["downloads"]["refused"] is True
    assert capsys.readouterr().out.rstrip().endswith("; eodata refused access")


def _result_of(rows: list[Any], *, refused: bool = False) -> Any:
    side = pairs.Side("x", 0, {}, [], ())
    return pairs.PairResult(
        rows=rows,
        c1=side,
        cdse=side,
        matched=[],
        c1_only=[],
        cdse_only=[],
        c1_results=[],
        cdse_results=[],
        tally=gap.RunTally(refused=refused),
        downloads=pairs.DownloadCounts(),
        download_enabled=False,
    )


def test_summary_line_reports_shares_and_counts() -> None:
    rows = [
        _pair(polygon_id="a", c1_within=False, cdse_within=False),
        _pair(polygon_id="b", c1_within=True, cdse_within=False),
        _pair(polygon_id="c", c1_within=True, cdse_within=True),
        _pair(polygon_id="d", c1_within=True, cdse_within=True),
    ]
    assert pairs.summary_line(_result_of(rows)) == (
        "both sides: 4 rows compared; c1 outside 1 (25.0%), cdse outside 2 (50.0%), "
        "difference 25.0 pp; outside both 1, cdse only 1, c1 only 0, neither 2; "
        "downloaded 0, verified 0, deleted 0"
    )


def test_summary_line_of_no_rows_says_not_available() -> None:
    line = pairs.summary_line(_result_of([], refused=True))
    assert line.startswith("both sides: 0 rows compared; c1 outside 0 (n/a)")
    assert "difference n/a pp" in line
    assert line.endswith("; eodata refused access")


# Pins on the committed 2026-12-07 run outputs, the report and the SOURCES row.
RUN_CSV = REPO / "docs" / "research" / "2026-12-07-cdse-c1-ndvi-pairs.csv"
RUN_JSON = REPO / "docs" / "research" / "2026-12-07-cdse-c1-ndvi-pairs.json"
RUN_REPORT = REPO / "docs" / "research" / "2026-12-07-cdse-c1-ndvi-pairs.md"
SOURCES_MD = REPO / "data" / "SOURCES.md"
RUN_COMMIT = "e71260fe79d1462e7d53a55ef35bfe258c9887ee"
RUN_ROW_NAME = (
    "c1 and CDSE NDVI pairs against DEA NBART on the overlap acquisitions (st-e700)"
)


def _tri_state(cell: str) -> bool | None:
    return {"true": True, "false": False, "": None}[cell]


def _committed_pairs() -> list[Any]:
    rows: list[Any] = []
    with RUN_CSV.open(newline="", encoding="utf-8") as handle:
        for record in csv.DictReader(handle):
            key = AcquisitionKey(
                datetime.strptime(record["sensed"], "%Y-%m-%dT%H:%M:%SZ").replace(
                    tzinfo=UTC
                ),
                int(record["relative_orbit"]),
                record["tile"],
            )
            sides = {
                name: pairs.SideValue(
                    item_id=record[f"{name}_item_id"],
                    stored_ndvi=None,
                    ndvi_dea=None,
                    abs_difference=None,
                    within_tolerance=_tri_state(record[f"within_tolerance_{name}"]),
                    skip_reason=record[f"skip_reason_{name}"],
                    dea_item=record[f"dea_item_{name}"] or None,
                    dea_maturity=None,
                    n_compared=None,
                )
                for name in ("c1", "cdse")
            }
            rows.append(
                pairs.PairedRow(
                    key=key,
                    layer=record["layer"],
                    polygon_id=record["polygon_id"],
                    c1=sides["c1"],
                    cdse=sides["cdse"],
                )
            )
    return rows


def test_committed_csv_reproduces_the_json_counts() -> None:
    document = json.loads(RUN_JSON.read_text(encoding="utf-8"))
    rows = _committed_pairs()
    assert len(rows) == document["sides"]["c1"]["total"]["rows"]
    assert pairs.paired_counts(rows) == document["both_sides"]["total"]
    assert (
        pairs.grouped_counts(rows, key=lambda r: r.layer)
        == document["both_sides"]["per_layer"]
    )
    assert (
        pairs.grouped_counts(rows, key=lambda r: r.tile)
        == document["both_sides"]["per_tile"]
    )
    assert pairs.both_stored_count(rows) == document["both_sides"]["both_stored_rows"]


def test_committed_gap_csv_reproduces_the_json_gap_block() -> None:
    document = json.loads(RUN_JSON.read_text(encoding="utf-8"))
    text = pairs.read_gap_ndvi_csv(REPO / pairs.GAP_NDVI_CSV_RELPATH)
    breakdown = pairs.gap_csv_breakdown(text)
    gap_block = document["gap_2022"]
    for name in ("total", "by_month", "by_layer"):
        assert gap_block[name] == breakdown[name]
    assert gap_block["csv_sha256"] == pairs.GAP_NDVI_CSV_SHA256
    assert gap_block["months_not_covered"] == pairs.months_not_covered()


def test_committed_json_pins_the_downloads() -> None:
    downloads = json.loads(RUN_JSON.read_text(encoding="utf-8"))["downloads"]
    assert downloads["downloaded"] == downloads["verified"] == downloads["deleted"]
    assert downloads["downloaded"] == 95
    assert downloads["refused"] is False


def test_report_states_the_headline_figures_and_code_identity() -> None:
    document = json.loads(RUN_JSON.read_text(encoding="utf-8"))
    counts = document["both_sides"]["total"]
    total = counts["rows"]
    report = RUN_REPORT.read_text(encoding="utf-8")
    headline = (
        f"{total} rows, c1 has {counts['c1_outside']} outside the 0.05 tolerance "
        f"({pairs._share(counts['c1_outside'], total)}) and CDSE has "
        f"{counts['cdse_outside']} outside "
        f"({pairs._share(counts['cdse_outside'], total)}). The difference, CDSE "
        f"minus c1, is {counts['difference_pp']:.1f} percentage points."
    )
    assert headline in report
    paired = (
        f"| {counts['outside_both']} | {counts['outside_cdse_only']} | "
        f"{counts['outside_c1_only']} | {counts['outside_neither']} |"
    )
    assert paired in report
    assert document["script_sha256"] == pairs.file_sha256(SCRIPT)
    assert document["script_sha256"] in report
    assert document["git_commit"] == RUN_COMMIT
    assert RUN_COMMIT in report
    assert "—" not in report


def test_sources_row_holds_the_committed_output_hashes() -> None:
    rows = [
        line
        for line in SOURCES_MD.read_text(encoding="utf-8").splitlines()
        if line.startswith(f"| {RUN_ROW_NAME} |")
    ]
    assert len(rows) == 1
    cells = [cell.strip() for cell in rows[0].strip().strip("|").split(" | ")]
    assert len(cells) == 7
    for path in (RUN_CSV, RUN_JSON):
        assert f"{pairs.file_sha256(path)} (docs/research/{path.name})" in cells[4]
    assert cells[3] == "2026-12-07"
    assert cells[6] == "true"
