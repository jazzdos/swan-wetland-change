"""Offline tests of the CDSE gap checks script, loaded by path.

The script file name starts with digits, so it cannot be imported by name.
Nothing here reads a raster or touches the network, and the DEA series come from
stubbed loaders.
"""

import copy
import csv
import importlib.util
import json
import subprocess
import sys
from collections.abc import Callable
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
from wetland_change.aoi import AoiPolygon, union_bbox_4326
from wetland_change.config import (
    WaterbodiesVerifyConfig,
    WaterConfig,
    load_config,
)
from wetland_change.ledger import entry_for, write_ledger
from wetland_change.outputs.geoparquet import write_observations
from wetland_change.raster.read import BandStack
from wetland_change.sources.cdse.adapter import scene_from_cdse_item
from wetland_change.sources.cdse.download import (
    CdseAuthError,
    CdseDownloadError,
    CdseVerificationError,
)
from wetland_change.sources.cdse.settings import load_cdse_settings
from wetland_change.stats import ObservationRow
from wetland_change.store import OutputStore
from wetland_change.verify import ndvi as ndvi_verify
from wetland_change.verify.checks import Check
from wetland_change.verify.ndvi import NbartItem
from wetland_change.verify.waterbodies import parse_timeseries
from wetland_change.windows import Grid

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "docs" / "research" / "2026-12-04-cdse-gap-checks.py"
EXCERPT = REPO / "tests" / "fixtures" / "waterbodies" / "qd635epws_v3_excerpt.csv"


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("research_cdse_gap_checks", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # needed before exec so dataclasses resolve
    spec.loader.exec_module(module)
    return module


gap = _load_script()

NOW = datetime(2026, 12, 4, tzinfo=UTC)
LAKE_ID = "dea-qd635epws_v3"
LAKE_UID = "qd635epws_v3"
GEOM_4326 = box(115.8, -32.2, 115.81, -32.19)
LAKE_BOX = box(389000, 6442000, 390000, 6443000)  # 1000 m x 1000 m, 100 ha
RAMSAR_BOX = box(389000, 6443000, 390000, 6444000)
CDSE_FIXTURE = "cdse_50hmk_20220225_new"
STUB_SERIES = "date,pc_wet,px_wet\n2026-10-10T02:05:30Z,50.0,100\n"

SeriesLoader = Callable[[str], pd.DataFrame]


def test_exactly_one_script_and_help_exits_zero(tmp_path: Path) -> None:
    scripts = sorted((REPO / "docs" / "research").glob("*-cdse-gap-checks.py"))
    assert scripts == [SCRIPT]
    result = subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    for option in ("--staging-root", "--out-csv", "--out-json"):
        assert option in result.stdout


def test_constants_match_verify_config() -> None:
    defaults = WaterbodiesVerifyConfig()
    assert gap.TOLERANCE_PP == defaults.tolerance_pp
    assert gap.MAX_DAY_GAP == defaults.max_day_gap


def _cfg() -> Any:
    return load_config(REPO / "config" / "pipeline.toml").model_copy(
        update={
            "water": WaterConfig(method="mndwi", threshold=-0.1, agreement_min=0.91)
        }
    )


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
            (LAKE_ID, "dea_waterbody", LAKE_BOX),
            ("ramsar-901", "ramsar", RAMSAR_BOX),
            ("dea-not-a-lake", "dea_waterbody", LAKE_BOX),
        )
    ]


def _observation(
    scene: Any,
    when: datetime,
    *,
    polygon_id: str = LAKE_ID,
    layer: str = "dea_waterbody",
    water_ha_index: float = 85.0,
    valid_fraction: float = 0.9,
    scene_coverage: float = 1.0,
    ndvi_median: float = 0.5,
) -> ObservationRow:
    return ObservationRow(
        polygon_id=polygon_id,
        site="test",
        aoi_layer=layer,
        item_id=scene.item_id,
        product_uri=scene.product_uri,
        datetime=when,
        tile=scene.tile,
        processing_baseline=scene.processing_baseline,
        scene_coverage=scene_coverage,
        n_pixels=400,
        n_clear=360,
        valid_fraction=valid_fraction,
        cloud_fraction=0.0,
        water_ha_index=water_ha_index,
        water_ha_scl=1.0,
        ndwi_median=0.1,
        mndwi_median=0.1,
        ndvi_median=ndvi_median,
        dea_wo_agreement=None,
        geometry_4326=GEOM_4326,
        run_id="r1",
    )


def _write_root(
    root: Path,
    tmp_path: Path,
    specs: list[dict[str, Any]],
    *,
    collection: str | None = None,
) -> None:
    """Write a staging root with one succeeded CDSE scene per spec.

    Each spec holds `when` (the scene and row datetime) and the keyword
    arguments of `_observation` for its one lake row. A true `ramsar` adds a
    second row on the Ramsar polygon.
    """
    cfg = _cfg()
    settings = load_cdse_settings(REPO / "config" / "cdse-backfill.toml")
    store = OutputStore(str(root))
    root.mkdir(parents=True, exist_ok=True)
    ledger = []
    for index, spec in enumerate(specs):
        options = dict(spec)
        when = options.pop("when")
        ramsar = options.pop("ramsar", False)
        item = copy.deepcopy(load_cdse_fixture(CDSE_FIXTURE))
        item["id"] = f"{item['id']}_{index}"
        item["properties"]["datetime"] = when.strftime("%Y-%m-%dT%H:%M:%S.000000Z")
        scene = scene_from_cdse_item(
            item, local_paths(item, tmp_path / f"dl{index}"), settings
        )
        if collection is not None:
            scene = copy.copy(scene)
            object.__setattr__(scene, "collection", collection)
        rows = [_observation(scene, when, **options)]
        if ramsar:
            rows.append(
                _observation(
                    scene,
                    when,
                    polygon_id="ramsar-901",
                    layer="ramsar",
                    ndvi_median=options.get("ndvi_median", 0.5),
                )
            )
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


def _loader(text: str, calls: list[str] | None = None) -> SeriesLoader:
    series = parse_timeseries(text)

    def load(uid: str) -> pd.DataFrame:
        if calls is not None:
            calls.append(uid)
        return series

    return load


def _dea_loader(calls: list[str] | None = None) -> SeriesLoader:
    return _loader(EXCERPT.read_text(encoding="utf-8"), calls)


def _rows(
    tmp_path: Path,
    specs: list[dict[str, Any]],
    loader: SeriesLoader,
    *,
    polygons: list[AoiPolygon] | None = None,
) -> list[Any]:
    root = tmp_path / "staging"
    _write_root(root, tmp_path, specs)
    scenes = gap.read_staging(root, collection="sentinel-2-l2a")
    return list(
        gap.waterbody_rows(
            scenes,
            _polygons() if polygons is None else polygons,
            cfg=_cfg(),
            series_loader=loader,
        )
    )


def _at(day: int) -> datetime:
    return datetime(2026, 10, day, 2, 5, 30, tzinfo=UTC)


def test_pass_two_days_from_dea_is_compared(tmp_path: Path) -> None:
    (row,) = _rows(tmp_path, [{"when": _at(12)}], _dea_loader())
    assert row.day_gap == 2
    assert row.value_reference == pytest.approx(90.41)
    assert row.value_pipeline == pytest.approx(85.0)
    assert row.difference == pytest.approx(5.41)
    assert row.within_tolerance is True
    assert row.skip_reason == ""
    assert row.lake == "Thomsons Lake"
    assert row.polygon_id == LAKE_ID
    assert row.layer == "dea_waterbody"
    assert row.tile == "50HMK"
    assert row.dea_date.startswith("2026-10-10")


def test_pass_three_days_away_is_compared(tmp_path: Path) -> None:
    (row,) = _rows(tmp_path, [{"when": _at(13)}], _dea_loader())
    assert row.day_gap == 3
    assert row.within_tolerance is not None
    assert row.skip_reason == ""


def test_pass_four_days_away_is_skipped(tmp_path: Path) -> None:
    (row,) = _rows(tmp_path, [{"when": _at(14)}], _dea_loader())
    assert row.within_tolerance is None
    assert row.skip_reason == "no DEA Waterbodies observation within 3 days"
    assert row.value_pipeline is None
    assert row.value_reference is None
    assert row.difference is None
    assert row.lake == "Thomsons Lake"


def test_tolerance_boundary_is_inclusive(tmp_path: Path) -> None:
    # In floating point 60.0 gives 9.999999999999998 pp and 60.1 gives
    # 10.099999999999998 pp, so the first is inside and the second outside.
    loader = _loader(STUB_SERIES)
    (inside,) = _rows(
        tmp_path / "a", [{"when": _at(10), "water_ha_index": 60.0}], loader
    )
    (outside,) = _rows(
        tmp_path / "b", [{"when": _at(10), "water_ha_index": 60.1}], loader
    )
    assert inside.difference == pytest.approx(10.0)
    assert inside.within_tolerance is True
    assert outside.difference == pytest.approx(10.1)
    assert outside.within_tolerance is False


@pytest.mark.parametrize(
    ("spec", "prefix"),
    [
        ({"scene_coverage": 0.5}, "scene_coverage"),
        ({"valid_fraction": 0.5}, "valid_fraction"),
    ],
)
def test_verify_skip_reasons_are_carried(
    tmp_path: Path, spec: dict[str, Any], prefix: str
) -> None:
    (row,) = _rows(tmp_path, [{"when": _at(12), **spec}], _dea_loader())
    assert row.within_tolerance is None
    assert row.skip_reason.startswith(prefix)
    assert row.value_pipeline is None
    assert row.value_reference == pytest.approx(90.41)
    assert row.day_gap == 2


def test_failing_series_loader_skips_every_row_of_the_lake(tmp_path: Path) -> None:
    calls: list[str] = []

    def broken(uid: str) -> pd.DataFrame:
        calls.append(uid)
        raise RuntimeError("503 from DEA")

    rows = _rows(tmp_path, [{"when": _at(12)}, {"when": _at(20)}], broken)
    assert len(rows) == 2
    assert {r.skip_reason for r in rows} == {"series unavailable: RuntimeError"}
    assert all(r.within_tolerance is None for r in rows)
    assert calls == [LAKE_UID]


def test_series_is_loaded_once_per_lake(tmp_path: Path) -> None:
    calls: list[str] = []
    rows = _rows(
        tmp_path,
        [{"when": _at(12)}, {"when": _at(20)}, {"when": _at(25)}],
        _dea_loader(calls),
    )
    assert len(rows) == 3
    assert calls == [LAKE_UID]


def test_ramsar_rows_are_not_compared(tmp_path: Path) -> None:
    rows = _rows(tmp_path, [{"when": _at(12), "ramsar": True}], _dea_loader())
    assert [r.polygon_id for r in rows] == [LAKE_ID]


def test_dea_polygon_outside_lakes_is_skipped_without_a_fetch(tmp_path: Path) -> None:
    calls: list[str] = []
    (row,) = _rows(
        tmp_path,
        [{"when": _at(12), "polygon_id": "dea-not-a-lake"}],
        _dea_loader(calls),
    )
    assert row.skip_reason == "polygon is not a DEA Waterbodies lake in LAKES"
    assert row.within_tolerance is None
    assert calls == []


def test_row_without_a_polygon_raises(tmp_path: Path) -> None:
    only_ramsar = [p for p in _polygons() if p.layer == "ramsar"]
    with pytest.raises(ValueError, match=LAKE_ID):
        _rows(tmp_path, [{"when": _at(12)}], _dea_loader(), polygons=only_ramsar)


def test_read_staging_returns_sorted_scenes_with_rows(tmp_path: Path) -> None:
    root = tmp_path / "staging"
    _write_root(root, tmp_path, [{"when": _at(20), "ramsar": True}, {"when": _at(12)}])
    scenes = gap.read_staging(root, collection="sentinel-2-l2a")
    assert [s.rows[0].datetime for s in scenes] == [
        pd.Timestamp(_at(12)),
        pd.Timestamp(_at(20)),
    ]
    assert [(r.layer, r.polygon_id) for r in scenes[1].rows] == [
        ("dea_waterbody", LAKE_ID),
        ("ramsar", "ramsar-901"),
    ]
    assert scenes[0].tile == "50HMK"
    assert scenes[0].item["id"] == scenes[0].item_id
    assert scenes[0].rows[0].ndvi_median == pytest.approx(0.5)


def test_read_staging_empty_ledger_gives_no_scenes(tmp_path: Path) -> None:
    root = tmp_path / "staging"
    root.mkdir()
    assert gap.read_staging(root, collection="sentinel-2-l2a") == []


def test_read_staging_rejects_a_different_collection(tmp_path: Path) -> None:
    root = tmp_path / "staging"
    _write_root(root, tmp_path, [{"when": _at(12)}], collection="sentinel-2-c1-l2a")
    with pytest.raises(ValueError, match="root may be wrong"):
        gap.read_staging(root, collection="sentinel-2-l2a")


def test_local_root_refuses_a_url_and_a_missing_directory(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="--staging-root"):
        gap.local_root("s3://bucket/staging", option="--staging-root")
    with pytest.raises(ValueError, match="--staging-root"):
        gap.local_root(str(tmp_path / "absent"), option="--staging-root")
    assert gap.local_root(str(tmp_path), option="--staging-root") == tmp_path.resolve()


def test_waterbody_rows_refuse_a_changed_verify_config() -> None:
    cfg = _cfg()
    changed = cfg.model_copy(
        update={
            "verify": cfg.verify.model_copy(
                update={
                    "waterbodies": cfg.verify.waterbodies.model_copy(
                        update={"tolerance_pp": 5.0}
                    )
                }
            )
        }
    )
    with pytest.raises(ValueError, match="verify.waterbodies"):
        gap.waterbody_rows([], _polygons(), cfg=changed)


# ---- NDVI comparison -------------------------------------------------------

# A grid that covers both test polygons, on the 20 m lattice plan_window needs.
SCENE_GRID = Grid(Affine(10.0, 0, 388000.0, 0, -10.0, 6446000.0), 400, 600, 32750)
FAR_GRID = Grid(Affine(10.0, 0, 500000.0, 0, -10.0, 6446000.0), 400, 600, 32750)
NBART = NbartItem(
    item_id="dea-item-1",
    collection="ga_s2bm_ard_3",
    maturity="final",
    product_name="S2B_MSIL1C_20220225T021339_N0400_R060_T50HMK_20220225T050000",
    epsg=32750,
    red_href="red.tif",
    nir_href="nir.tif",
)
NOT_CACHED = "CDSE files not in the download cache"


class FakeReader:
    """A scene reader that only answers open_grid; pixels come from stubs."""

    def __init__(self, grid: Grid = SCENE_GRID, xml: str | None = None) -> None:
        self.grid = grid
        # The fixture bands say scale 0.0001 and offset -0.1; this XML agrees.
        self.xml = metadata_xml().decode() if xml is None else xml

    def open_grid(self, href: str) -> Grid:
        return self.grid

    def read(self, href: str, window: Window) -> np.ndarray:
        raise AssertionError("pixel reads are stubbed")

    def read_overview(self, href: str, factor: int) -> np.ndarray:
        raise AssertionError("unused")

    def read_text(self, href: str) -> str:
        return self.xml


def _settings() -> Any:
    return load_cdse_settings(REPO / "config" / "cdse-backfill.toml")


def _asset_files(item: dict[str, Any], cache: Path) -> list[Path]:
    """The cache files the script needs for one item: <cache>/<id>/<file name>."""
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
        cache
        / item["id"]
        / PurePosixPath(urlsplit(item["assets"][key]["href"]).path).name
        for key in keys
    ]


def _cache_item(item: dict[str, Any], cache: Path) -> None:
    for path in _asset_files(item, cache):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


def _staged(
    tmp_path: Path, specs: list[dict[str, Any]], *, cached: bool = True
) -> tuple[list[Any], Path]:
    """Staged scenes for `specs` and a cache that holds (or lacks) their files."""
    root = tmp_path / "staging"
    _write_root(root, tmp_path, specs)
    scenes = gap.read_staging(root, collection="sentinel-2-l2a")
    cache = tmp_path / "cache"
    cache.mkdir(exist_ok=True)
    if cached:
        for scene in scenes:
            _cache_item(scene.item, cache)
    return scenes, cache


def _stack(shape: tuple[int, int] = (2, 2), *, value: float = 0.1) -> BandStack:
    band = np.full(shape, value, np.float32)
    return BandStack(
        green=band,
        red=band,
        nir=band,
        swir16=band,
        scl=np.full(shape, 4, np.uint8),
        transform=Affine(10.0, 0, 389000.0, 0, -10.0, 6443000.0),
        epsg=32750,
    )


class Recorder:
    """Records the stubs' calls so a test can assert on what the script passed."""

    def __init__(self) -> None:
        self.find: list[tuple[Any, tuple[float, float, float, float]]] = []
        self.check: list[dict[str, Any]] = []


def _stub_verify(
    monkeypatch: pytest.MonkeyPatch,
    *,
    nbart: NbartItem | None = NBART,
    checks: list[Check] | None = None,
    error: Exception | None = None,
) -> Recorder:
    """Replace verify's DEA lookup and scene check; the pixel read is stubbed too."""
    recorder = Recorder()
    queue = list(checks or [])

    def find(scene: Any, bbox: Any) -> NbartItem | None:
        recorder.find.append((scene, bbox))
        return nbart

    def scene_check(
        scene: Any, stack: Any, planned: Any, inside: Any, **kwargs: Any
    ) -> Check:
        recorder.check.append({"scene": scene, **kwargs})
        if error is not None:
            raise error
        return queue.pop(0) if len(queue) > 1 else queue[0]

    monkeypatch.setattr(ndvi_verify, "find_nbart_item", find)
    monkeypatch.setattr(ndvi_verify, "ndvi_scene_check", scene_check)
    monkeypatch.setattr(gap, "read_stack", lambda scene, planned, reader: _stack())
    return recorder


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


def _ndvi_rows(
    scenes: list[Any],
    cache: Path,
    *,
    polygons: list[AoiPolygon] | None = None,
    reader: Any = None,
    **kwargs: Any,
) -> list[Any]:
    return list(
        gap.ndvi_rows(
            scenes,
            _polygons() if polygons is None else polygons,
            cfg=_cfg(),
            settings=_settings(),
            cache=cache,
            reader=FakeReader() if reader is None else reader,
            nbart_reader_factory=lambda: FakeReader(),
            **kwargs,
        )
    )


@pytest.mark.parametrize(
    ("passed", "measured", "within"), [(True, 0.01, True), (False, 0.06, False)]
)
def test_ndvi_rows_pass_the_scene_and_stored_median_to_verify(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    passed: bool,
    measured: float,
    within: bool,
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12), "ndvi_median": 0.42}])
    recorder = _stub_verify(monkeypatch, checks=[_check(passed, measured)])
    (row,) = _ndvi_rows(scenes, cache)
    ((found_scene, bbox),) = recorder.find
    assert found_scene.item_id == scenes[0].item_id
    assert bbox == union_bbox_4326(_polygons())
    (call,) = recorder.check
    assert call["scene"].item_id == scenes[0].item_id
    assert call["measured_median"] == pytest.approx(0.42)
    assert call["nbart"] is NBART
    assert call["expected_epsg"] == 32750
    assert call["min_pixels"] == 100
    assert call["scene_grid"] == SCENE_GRID
    assert row.within_tolerance is within
    assert row.difference == pytest.approx(measured)
    assert row.value_pipeline == pytest.approx(0.42)
    assert row.value_reference == pytest.approx(0.51)
    assert (row.dea_item, row.dea_maturity, row.n_compared) == (
        "dea-item-1",
        "final",
        250,
    )
    assert row.skip_reason == ""
    assert (row.item_id, row.tile, row.polygon_id, row.layer) == (
        scenes[0].item_id,
        "50HMK",
        LAKE_ID,
        "dea_waterbody",
    )


def test_ndvi_rows_cover_every_layer_of_a_scene(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12), "ramsar": True}])
    recorder = _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    rows = _ndvi_rows(scenes, cache)
    assert [r.layer for r in rows] == ["dea_waterbody", "ramsar"]
    assert len(recorder.find) == 1
    assert len(recorder.check) == 2


def test_ndvi_rows_skip_a_scene_without_a_dea_item(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12), "ramsar": True}])
    recorder = _stub_verify(monkeypatch, nbart=None, checks=[_check(True, 0.01)])
    rows = _ndvi_rows(scenes, cache)
    assert len(rows) == 2
    assert {r.skip_reason for r in rows} == {"no DEA ARD item for this acquisition"}
    assert all(r.within_tolerance is None for r in rows)
    assert recorder.check == []


def test_ndvi_rows_skip_when_the_dea_lookup_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}])
    _stub_verify(monkeypatch, checks=[_check(True, 0.01)])

    def broken(scene: Any, bbox: Any) -> NbartItem:
        raise ConnectionError("down")

    monkeypatch.setattr(ndvi_verify, "find_nbart_item", broken)
    (row,) = _ndvi_rows(scenes, cache)
    assert row.skip_reason == "find_nbart_item error: ConnectionError"
    assert row.within_tolerance is None


def test_ndvi_rows_run_the_real_chain_through_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12), "ndvi_median": 0.52}])
    monkeypatch.setattr(ndvi_verify, "find_nbart_item", lambda scene, bbox: NBART)
    shape = (100, 100)
    monkeypatch.setattr(
        gap, "read_stack", lambda scene, planned, reader: _stack(shape, value=0.2)
    )

    class DeaReader(FakeReader):
        def read(self, href: str, window: Window) -> np.ndarray:
            return np.full(shape, 1000 if href == "red.tif" else 3000, np.int16)

    calls: list[str] = []
    real_median_check = ndvi_verify.ndvi_median_check
    real_dea_median = ndvi_verify.dea_ndvi_median

    def median_check(*args: Any, **kwargs: Any) -> Check:
        calls.append("ndvi_median_check")
        return real_median_check(*args, **kwargs)

    def dea_median(*args: Any, **kwargs: Any) -> Any:
        calls.append("dea_ndvi_median")
        return real_dea_median(*args, **kwargs)

    monkeypatch.setattr(ndvi_verify, "ndvi_median_check", median_check)
    monkeypatch.setattr(ndvi_verify, "dea_ndvi_median", dea_median)
    (row,) = list(
        gap.ndvi_rows(
            scenes,
            _polygons(),
            cfg=_cfg(),
            settings=_settings(),
            cache=cache,
            reader=FakeReader(),
            nbart_reader_factory=lambda: DeaReader(),
        )
    )
    assert "ndvi_median_check" in calls and "dea_ndvi_median" in calls
    assert row.skip_reason == ""
    # DEA red 0.1 and nir 0.3 give NDVI 0.5; the stored median is 0.52.
    assert row.value_reference == pytest.approx(0.5, abs=1e-5)
    assert row.difference == pytest.approx(0.02, abs=1e-5)
    assert row.within_tolerance is True
    assert row.n_compared == 10000
    assert row.dea_item == "dea-item-1"


def test_ndvi_rows_skip_a_scene_with_no_cached_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}], cached=False)
    recorder = _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    (row,) = _ndvi_rows(scenes, cache)
    assert row.skip_reason == NOT_CACHED
    assert row.within_tolerance is None
    assert recorder.find == []


def test_ndvi_rows_report_a_scene_check_refusal_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}])
    _stub_verify(monkeypatch, checks=[_check(False, None, reason="crs differs")])
    (row,) = _ndvi_rows(scenes, cache)
    assert row.skip_reason == "crs differs"
    assert row.within_tolerance is None
    assert row.difference is None


def test_ndvi_rows_use_a_default_reason_when_a_skip_gives_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}])
    _stub_verify(monkeypatch, checks=[_check(None, None)])
    (row,) = _ndvi_rows(scenes, cache)
    assert row.skip_reason == "no measurement"


def test_ndvi_rows_skip_when_the_scene_check_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}])
    _stub_verify(monkeypatch, error=ValueError("shapes differ"))
    (row,) = _ndvi_rows(scenes, cache)
    assert row.skip_reason == "ndvi_scene_check error: ValueError"
    assert row.within_tolerance is None


def test_ndvi_rows_check_band_scaling_against_the_product_xml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12), "ramsar": True}])
    recorder = _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    seen: list[str] = []

    class Reading(FakeReader):
        def read_text(self, href: str) -> str:
            seen.append(href)
            return super().read_text(href)

    rows = _ndvi_rows(scenes, cache, reader=Reading())
    assert len(seen) == 1
    assert seen[0].endswith("MTD_MSIL2A.xml")
    assert {r.skip_reason for r in rows} == {""}
    assert len(recorder.check) == 2


def test_ndvi_rows_skip_a_scene_whose_scale_disagrees_with_the_product_xml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12), "ramsar": True}])
    recorder = _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    xml = metadata_xml().decode().replace(">10000<", ">5000<")
    rows = _ndvi_rows(scenes, cache, reader=FakeReader(xml=xml))
    assert len(rows) == 2
    for row in rows:
        assert row.skip_reason.startswith("reflectance scaling mismatch:")
        assert "scale" in row.skip_reason
        assert row.within_tolerance is None
    assert recorder.find == []
    assert recorder.check == []


def test_ndvi_rows_skip_a_scene_whose_product_xml_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}])
    recorder = _stub_verify(monkeypatch, checks=[_check(True, 0.01)])

    class Unreadable(FakeReader):
        def read_text(self, href: str) -> str:
            raise OSError("gone")

    (row,) = _ndvi_rows(scenes, cache, reader=Unreadable())
    assert row.skip_reason == "product XML not checked: OSError"
    assert recorder.find == []


def test_ndvi_rows_skip_a_row_with_no_stored_median(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12), "ndvi_median": float("nan")}])
    recorder = _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    (row,) = _ndvi_rows(scenes, cache)
    assert row.skip_reason == "stored ndvi_median is not finite"
    assert recorder.check == []


def test_ndvi_rows_skip_a_polygon_outside_the_scene(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}])
    recorder = _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    (row,) = _ndvi_rows(scenes, cache, reader=FakeReader(FAR_GRID))
    assert row.skip_reason == "polygon does not intersect the scene"
    assert recorder.check == []


def test_ndvi_rows_raise_for_a_row_without_a_polygon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}])
    _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    only_ramsar = [p for p in _polygons() if p.layer == "ramsar"]
    with pytest.raises(ValueError, match=LAKE_ID):
        _ndvi_rows(scenes, cache, polygons=only_ramsar)


# ---- Summaries and writers -------------------------------------------------


def _wb_row(lake: str, tile: str, within: bool | None, reason: str = "") -> Any:
    return gap.WaterbodyRow(
        item_id="i",
        tile=tile,
        layer="dea_waterbody",
        polygon_id="p",
        lake=lake,
        datetime="2022-02-25T02:13:39+00:00",
        value_pipeline=None if within is None else 50.0,
        value_reference=None if within is None else 52.0,
        difference=None if within is None else 2.0,
        within_tolerance=within,
        skip_reason=reason,
        dea_date=None,
        day_gap=None,
    )


def test_summarise_counts_per_lake_and_collapses_numeric_reasons() -> None:
    rows = [
        _wb_row("Thomsons Lake", "50HMK", True),
        _wb_row("Thomsons Lake", "50HMK", False),
        _wb_row("Thomsons Lake", "50HMK", None, "scene_coverage 0.5 below 0.9"),
        _wb_row("Thomsons Lake", "50HLK", None, "scene_coverage 0.25 below 0.9"),
        _wb_row("Lake Joondalup", "50HLK", None, "no DEA Waterbodies observation"),
    ]
    by_lake = gap.summarise(rows, key=lambda r: r.lake)
    assert by_lake["Thomsons Lake"] == {
        "rows": 4,
        "compared": 2,
        "within_tolerance": 1,
        "outside_tolerance": 1,
        "skipped": 2,
        "skips_by_reason": {"scene_coverage N below N": 2},
    }
    assert by_lake["Lake Joondalup"]["skips_by_reason"] == {
        "no DEA Waterbodies observation": 1
    }
    by_tile = gap.summarise(rows, key=lambda r: r.tile)
    assert by_tile["50HMK"]["rows"] == 3
    assert by_tile["50HLK"]["skipped"] == 2
    total = gap.count_rows(rows)
    assert total["rows"] == 5 and total["compared"] == 2 and total["skipped"] == 3
    assert total["skips_by_reason"]["scene_coverage N below N"] == 2


def test_count_rows_of_nothing_is_all_zero() -> None:
    assert gap.count_rows([]) == {
        "rows": 0,
        "compared": 0,
        "within_tolerance": 0,
        "outside_tolerance": 0,
        "skipped": 0,
        "skips_by_reason": {},
    }


def test_csv_paths_derive_from_the_out_csv_stem(tmp_path: Path) -> None:
    waterbodies, ndvi = gap.csv_paths(tmp_path / "out" / "2026-12-04-gap.csv")
    assert waterbodies == tmp_path / "out" / "2026-12-04-gap-waterbodies.csv"
    assert ndvi == tmp_path / "out" / "2026-12-04-gap-ndvi.csv"


def _run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    specs: list[dict[str, Any]],
    **kwargs: Any,
) -> Any:
    scenes, cache = _staged(tmp_path, specs)
    assert scenes
    _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    return gap.run(
        tmp_path / "staging",
        cache,
        cfg=_cfg(),
        settings=_settings(),
        polygons=_polygons(),
        series_loader=_dea_loader(),
        reader=FakeReader(),
        nbart_reader_factory=lambda: FakeReader(),
        **kwargs,
    )


def test_run_and_write_outputs_make_two_csvs_and_a_strict_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(
        tmp_path, monkeypatch, [{"when": _at(12)}, {"when": _at(20), "ramsar": True}]
    )
    out_csv = tmp_path / "reports" / "gap.csv"
    out_json = tmp_path / "reports" / "gap.json"
    gap.write_outputs(
        result,
        cfg=_cfg(),
        out_csv=out_csv,
        out_json=out_json,
        inputs={"staging_root": "root"},
    )
    waterbodies_csv = tmp_path / "reports" / "gap-waterbodies.csv"
    ndvi_csv = tmp_path / "reports" / "gap-ndvi.csv"
    with waterbodies_csv.open(newline="", encoding="utf-8") as handle:
        wb = list(csv.DictReader(handle))
    with ndvi_csv.open(newline="", encoding="utf-8") as handle:
        nd = list(csv.DictReader(handle))
    assert list(wb[0]) == [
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
    ]
    assert list(nd[0]) == [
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
    ]
    assert len(wb) == 2  # two lake rows; the Ramsar row is not a lake comparison
    assert len(nd) == 3  # one row per stored row
    assert {r["within_tolerance"] for r in nd} == {"true"}
    assert nd[0]["ndvi_dea"] == "0.51"
    assert nd[0]["skip_reason"] == ""
    # The pass 10 days from DEA is skipped, so its cell is empty.
    assert {r["within_tolerance"] for r in wb} == {"true", ""}
    document = json.loads(out_json.read_text(encoding="utf-8"))
    assert document["script"] == "docs/research/2026-12-04-cdse-gap-checks.py"
    assert document["crs"]["operation"] == "EPSG:32750"
    assert document["tolerances"] == {
        "ndvi_median_tolerance": 0.05,
        "waterbodies_max_day_gap": 3,
        "waterbodies_tolerance_pp": 10.0,
    }
    assert document["outputs"]["waterbodies_csv"] == str(waterbodies_csv)
    assert document["outputs"]["ndvi_csv"] == str(ndvi_csv)
    assert document["waterbodies"]["total"]["rows"] == 2
    assert "Thomsons Lake" in document["waterbodies"]["per_lake"]
    assert "50HMK" in document["waterbodies"]["per_tile"]
    assert document["ndvi"]["total"]["within_tolerance"] == 3
    assert set(document["ndvi"]["per_layer"]) == {"dea_waterbody", "ramsar"}
    assert "50HMK" in document["ndvi"]["per_tile"]
    assert document["downloads"] == {
        "enabled": False,
        "keep_downloads": False,
        "downloaded": 0,
        "deleted": 0,
        "refused": False,
    }
    assert document["crs"]["source_epsg"] == ["EPSG:32750"]
    assert document["units"] == {
        "difference_pp": "percentage points",
        "n_compared": "10 m pixels",
        "ndvi": "unitless",
        "wet_pct": "percent of polygon area",
    }
    assert "pre_registration" in document


def test_write_outputs_writes_nothing_when_a_value_cannot_be_serialised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = _run(tmp_path, monkeypatch, [{"when": _at(12)}])
    out_csv = tmp_path / "out" / "gap.csv"
    out_json = tmp_path / "out" / "gap.json"
    with pytest.raises(ValueError, match="not JSON compliant"):
        gap.write_outputs(
            result,
            cfg=_cfg(),
            out_csv=out_csv,
            out_json=out_json,
            inputs={"bad": float("nan")},
        )
    assert not (tmp_path / "out").exists()


def test_main_refuses_a_url_staging_root_and_help_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    common = [
        "--out-csv",
        str(tmp_path / "a.csv"),
        "--out-json",
        str(tmp_path / "a.json"),
    ]
    with pytest.raises(SystemExit) as refused:
        gap.main(["--staging-root", "https://example.com/x", *common])
    assert refused.value.code == 2
    with pytest.raises(SystemExit) as helped:
        gap.main(["--help"])
    assert helped.value.code == 0
    help_text = capsys.readouterr().out
    for fragment in ("--download", "--keep-downloads", "X-waterbodies.csv"):
        assert fragment in help_text


# ---- On-demand download ----------------------------------------------------


class Fetcher:
    """A stub downloader that writes the empty asset files into the cache."""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[str] = []
        self.error = error

    def __call__(self, item: dict[str, Any], cache: Path) -> object:
        self.calls.append(item["id"])
        if self.error is not None:
            raise self.error
        _cache_item(item, cache)
        return None


def test_download_fetches_an_uncached_scene_then_deletes_its_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}], cached=False)
    _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    fetcher = Fetcher()
    tally = gap.RunTally()
    (row,) = _ndvi_rows(scenes, cache, fetch_product=fetcher, tally=tally)
    assert row.within_tolerance is True
    assert fetcher.calls == [scenes[0].item_id]
    assert not (cache / scenes[0].item_id).exists()
    assert (tally.downloaded, tally.deleted) == (1, 1)


def test_download_keeps_the_folder_with_keep_downloads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}], cached=False)
    _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    tally = gap.RunTally()
    _ndvi_rows(scenes, cache, fetch_product=Fetcher(), keep_downloads=True, tally=tally)
    assert (cache / scenes[0].item_id).is_dir()
    assert (tally.downloaded, tally.deleted) == (1, 0)


def test_download_leaves_a_preexisting_folder_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}])
    _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    fetcher = Fetcher()
    tally = gap.RunTally()
    (row,) = _ndvi_rows(scenes, cache, fetch_product=fetcher, tally=tally)
    assert row.within_tolerance is True
    assert fetcher.calls == []
    assert (cache / scenes[0].item_id).is_dir()
    assert (tally.downloaded, tally.deleted) == (0, 0)


def test_download_never_deletes_a_folder_that_existed_before_a_partial_fetch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(tmp_path, [{"when": _at(12)}], cached=False)
    (cache / scenes[0].item_id).mkdir()
    _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    fetcher = Fetcher()
    _ndvi_rows(scenes, cache, fetch_product=fetcher)
    assert fetcher.calls == [scenes[0].item_id]
    assert (cache / scenes[0].item_id).is_dir()


def test_auth_refusal_skips_that_scene_and_every_later_uncached_scene(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenes, cache = _staged(
        tmp_path,
        [{"when": _at(12)}, {"when": _at(14)}, {"when": _at(16)}],
        cached=False,
    )
    _cache_item(scenes[2].item, cache)  # a cached scene is still compared
    _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    fetcher = Fetcher(error=CdseAuthError("eodata returned HTTP 403"))
    tally = gap.RunTally()
    rows = _ndvi_rows(scenes, cache, fetch_product=fetcher, tally=tally)
    assert [r.skip_reason for r in rows] == [
        "eodata refused access",
        "eodata refused access",
        "",
    ]
    assert fetcher.calls == [scenes[0].item_id]
    assert tally.refused is True
    assert not (cache / scenes[0].item_id).exists()
    assert (cache / scenes[2].item_id).is_dir()


@pytest.mark.parametrize(
    "error", [CdseDownloadError("x"), CdseVerificationError("checksum")]
)
def test_other_download_failures_skip_only_that_scene(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    scenes, cache = _staged(
        tmp_path, [{"when": _at(12)}, {"when": _at(14)}], cached=False
    )
    _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    failing = Fetcher(error=error)
    good = Fetcher()

    def fetch(item: dict[str, Any], target: Path) -> object:
        return (failing if item["id"] == scenes[0].item_id else good)(item, target)

    tally = gap.RunTally()
    rows = _ndvi_rows(scenes, cache, fetch_product=fetch, tally=tally)
    assert rows[0].skip_reason == f"download failed: {type(error).__name__}"
    assert rows[1].within_tolerance is True
    assert tally.refused is False


def _main_args(tmp_path: Path, *extra: str) -> list[str]:
    return [
        "--staging-root",
        str(tmp_path / "staging"),
        "--out-csv",
        str(tmp_path / "out" / "gap.csv"),
        "--out-json",
        str(tmp_path / "out" / "gap.json"),
        "--config",
        str(REPO / "config" / "pipeline.toml"),
        "--cdse-config",
        str(REPO / "config" / "cdse-backfill.toml"),
        "--cdse-cache",
        str(tmp_path / "cache"),
        *extra,
    ]


def _wire_main(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    specs: list[dict[str, Any]],
    *,
    fetcher: Fetcher | None = None,
) -> list[str]:
    """Stage a root and replace every collaborator `main` wires to the network."""
    _write_root(tmp_path / "staging", tmp_path, specs)
    (tmp_path / "cache").mkdir()
    calls: list[str] = []
    stub_fetcher = fetcher or Fetcher()

    def series(uid: str) -> pd.DataFrame:
        calls.append("series")
        return _dea_loader()(uid)

    def client(*args: Any) -> str:
        calls.append("client")
        return "client"

    monkeypatch.setattr(gap, "load_inputs", lambda config: (_cfg(), _polygons()))
    monkeypatch.setattr(gap, "fetch_series", series)
    monkeypatch.setattr(gap, "RasterioReader", FakeReader)
    monkeypatch.setattr(gap, "dea_reader", lambda: FakeReader())
    monkeypatch.setattr(gap, "make_client", client)
    monkeypatch.setattr(
        gap,
        "download_item",
        lambda item, **kwargs: stub_fetcher(item, kwargs["cache_dir"]),
    )
    _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    return calls


def test_main_download_without_keys_returns_one_and_calls_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls = _wire_main(tmp_path, monkeypatch, [{"when": _at(12)}])
    monkeypatch.delenv("CDSE_S3_ACCESS_KEY", raising=False)
    monkeypatch.delenv("CDSE_S3_SECRET_KEY", raising=False)
    assert gap.main(_main_args(tmp_path, "--download")) == 1
    err = capsys.readouterr().err
    assert "CDSE_S3_ACCESS_KEY" in err and "CDSE_S3_SECRET_KEY" in err
    assert calls == []
    assert not (tmp_path / "out").exists()


def test_main_returns_three_after_writing_outputs_when_eodata_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetcher = Fetcher(error=CdseAuthError("eodata returned HTTP 401"))
    _wire_main(tmp_path, monkeypatch, [{"when": _at(12)}], fetcher=fetcher)
    monkeypatch.setenv("CDSE_S3_ACCESS_KEY", "key-id-not-real")
    monkeypatch.setenv("CDSE_S3_SECRET_KEY", "secret-not-real")
    assert gap.main(_main_args(tmp_path, "--download")) == 3
    out = tmp_path / "out"
    assert (out / "gap-waterbodies.csv").is_file()
    assert "eodata refused access" in (out / "gap-ndvi.csv").read_text("utf-8")
    text = (out / "gap.json").read_text(encoding="utf-8")
    document = json.loads(text)
    assert document["downloads"]["refused"] is True
    assert document["downloads"]["enabled"] is True
    assert "secret-not-real" not in text and "key-id-not-real" not in text


def test_main_without_download_exits_zero_and_prints_one_summary_line(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    scenes_root = tmp_path / "staging"
    calls = _wire_main(tmp_path, monkeypatch, [{"when": _at(12)}])
    for scene in gap.read_staging(scenes_root, collection="sentinel-2-l2a"):
        _cache_item(scene.item, tmp_path / "cache")
    assert gap.main(_main_args(tmp_path)) == 0
    assert "client" not in calls
    printed = capsys.readouterr().out.strip().splitlines()
    assert len(printed) == 1
    assert (tmp_path / "out" / "gap-ndvi.csv").is_file()


def test_source_epsg_comes_from_the_staged_items_without_any_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "staging"
    _write_root(root, tmp_path, [{"when": _at(12)}])
    cache = tmp_path / "empty-cache"
    cache.mkdir()
    _stub_verify(monkeypatch, checks=[_check(True, 0.01)])
    result = gap.run(
        root,
        cache,
        cfg=_cfg(),
        settings=_settings(),
        polygons=_polygons(),
        series_loader=_dea_loader(),
        reader=FakeReader(),
        nbart_reader_factory=lambda: FakeReader(),
    )
    assert {r.skip_reason for r in result.ndvi} == {NOT_CACHED}
    document = gap.report(result, cfg=_cfg(), inputs={}, outputs={})
    assert document["crs"] == {"operation": "EPSG:32750", "source_epsg": ["EPSG:32750"]}
