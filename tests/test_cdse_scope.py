"""CDSE scope rules: window, cloud, AOI, baseline, c1 held, duplicates."""

import copy
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from shapely.geometry import box, shape
from shapely.geometry.base import BaseGeometry

from tests.cdse_support import REPO_ROOT, load_cdse_fixture
from wetland_change.config import StacConfig
from wetland_change.sources.cdse.scope import (
    AcquisitionKey,
    RefusalReason,
    c1_key,
    cdse_key,
    clip_window,
    discover_cdse,
    evaluate_scope,
    search_c1,
    search_cdse,
)
from wetland_change.sources.cdse.settings import CdseSettings, load_cdse_settings

BACKFILL = load_cdse_settings(REPO_ROOT / "config" / "cdse-backfill.toml")
OVERLAP = load_cdse_settings(REPO_ROOT / "config" / "cdse-overlap.toml")
CLOUD_MAX = 20.0
BBOX = (115.0, -33.0, 116.0, -31.0)

NEW = "cdse_50hmk_20220225_new"
OLD = "cdse_50hmk_20220225_old"
CLOUDY = "cdse_50jml_20220225_cloud"
HELD = "cdse_50jll_20220322_c1held"
DEC = "cdse_dec2022_c1held"
C1_HELD = "es_c1_50jll_20220322"
C1_DEC = "es_c1_dec2022"


def _aoi() -> list[BaseGeometry]:
    """A box covering the footprints of the three in-AOI fixtures."""
    minx, miny, maxx, maxy = 180.0, 90.0, -180.0, -90.0
    for name in (NEW, HELD, DEC):
        bx0, by0, bx1, by1 = shape(load_cdse_fixture(name)["geometry"]).bounds
        minx, miny = min(minx, bx0), min(miny, by0)
        maxx, maxy = max(maxx, bx1), max(maxy, by1)
    return [box(minx, miny, maxx, maxy)]


AOI = _aoi()
FAR = [box(0, 0, 1, 1)]
WINDOW = (BACKFILL.start, BACKFILL.end)


def _run(
    items: list[dict[str, Any]],
    c1: list[dict[str, Any]] | None = None,
    *,
    settings: CdseSettings = BACKFILL,
    polygons: list[BaseGeometry] | None = None,
    window: tuple[datetime, datetime] | None = None,
) -> Any:
    return evaluate_scope(
        items,
        c1 or [],
        settings=settings,
        cloud_cover_max=CLOUD_MAX,
        polygons_4326=AOI if polygons is None else polygons,
        window=window or (settings.start, settings.end),
    )


def _reasons(result: Any) -> dict[str, RefusalReason]:
    return {r.item_id: r.reason for r in result.refused}


def test_aoi_polygon_intersects_the_in_scope_footprints() -> None:
    for name in (NEW, HELD, DEC):
        footprint = shape(load_cdse_fixture(name)["geometry"])
        assert footprint.intersects(AOI[0])
    assert not shape(load_cdse_fixture(NEW)["geometry"]).intersects(FAR[0])


def test_new_item_is_admitted_under_backfill() -> None:
    item = load_cdse_fixture(NEW)
    result = _run([item])
    assert [i["id"] for i in result.admitted] == [item["id"]]
    assert result.refused == []


def test_december_item_is_out_of_window_under_backfill() -> None:
    item = load_cdse_fixture(DEC)
    result = _run([item])
    assert result.admitted == []
    assert _reasons(result) == {item["id"]: RefusalReason.OUT_OF_WINDOW}


def test_cloudy_item_is_refused() -> None:
    item = load_cdse_fixture(CLOUDY)
    result = _run([item])
    assert _reasons(result) == {item["id"]: RefusalReason.CLOUD}


def test_cloud_exactly_at_limit_is_refused_and_just_under_is_admitted() -> None:
    item = load_cdse_fixture(NEW)
    item["properties"]["eo:cloud_cover"] = 20.0
    assert _reasons(_run([item])) == {item["id"]: RefusalReason.CLOUD}
    item["properties"]["eo:cloud_cover"] = 19.99
    assert [i["id"] for i in _run([item]).admitted] == [item["id"]]


def test_missing_cloud_cover_is_refused() -> None:
    item = load_cdse_fixture(NEW)
    del item["properties"]["eo:cloud_cover"]
    assert _reasons(_run([item])) == {item["id"]: RefusalReason.CLOUD}


@pytest.mark.parametrize("value", [float("nan"), float("inf"), "nan", "lots"])
def test_non_finite_or_unreadable_cloud_cover_is_refused(value: Any) -> None:
    item = load_cdse_fixture(NEW)
    item["properties"]["eo:cloud_cover"] = value
    result = _run([item])
    assert result.admitted == []
    assert _reasons(result)[item["id"]] in (
        RefusalReason.CLOUD,
        RefusalReason.MALFORMED,
    )


def test_old_baseline_is_refused() -> None:
    item = load_cdse_fixture(NEW)
    item["properties"]["processing:version"] = "04.00"
    assert _reasons(_run([item])) == {item["id"]: RefusalReason.BASELINE}


def test_non_string_baseline_is_refused() -> None:
    item = load_cdse_fixture(NEW)
    item["properties"]["processing:version"] = 5.1
    assert _reasons(_run([item])) == {item["id"]: RefusalReason.BASELINE}


def test_outside_aoi_is_refused() -> None:
    item = load_cdse_fixture(NEW)
    result = _run([item], polygons=FAR)
    assert _reasons(result) == {item["id"]: RefusalReason.OUTSIDE_AOI}


def test_malformed_item_is_refused_not_raised() -> None:
    item = load_cdse_fixture(NEW)
    del item["properties"]["sat:relative_orbit"]
    assert _reasons(_run([item])) == {item["id"]: RefusalReason.MALFORMED}


def test_unknown_geometry_type_is_malformed() -> None:
    item = load_cdse_fixture(NEW)
    item["geometry"] = {"type": "Nope", "coordinates": []}
    assert _reasons(_run([item])) == {item["id"]: RefusalReason.MALFORMED}


def test_item_without_geometry_is_malformed() -> None:
    item = load_cdse_fixture(NEW)
    del item["geometry"]
    assert _reasons(_run([item])) == {item["id"]: RefusalReason.MALFORMED}


def test_first_matching_refusal_wins() -> None:
    item = load_cdse_fixture(DEC)
    item["properties"]["eo:cloud_cover"] = 90.0
    assert _reasons(_run([item], polygons=FAR)) == {
        item["id"]: RefusalReason.OUT_OF_WINDOW
    }


def test_c1_held_item_is_refused_under_backfill() -> None:
    item = load_cdse_fixture(HELD)
    result = _run([item], [load_cdse_fixture(C1_HELD)])
    assert result.admitted == []
    assert _reasons(result) == {item["id"]: RefusalReason.HELD_BY_C1}


def test_c1_item_for_another_acquisition_does_not_hold() -> None:
    item = load_cdse_fixture(HELD)
    result = _run([item], [load_cdse_fixture(C1_DEC)])
    assert [i["id"] for i in result.admitted] == [item["id"]]


def test_duplicate_keeps_greatest_processing_time() -> None:
    new = load_cdse_fixture(NEW)
    old = load_cdse_fixture(OLD)
    for items in ([old, new], [new, old]):
        result = _run(items)
        assert [i["id"] for i in result.admitted] == [new["id"]]
        assert _reasons(result) == {old["id"]: RefusalReason.SUPERSEDED}
        assert new["id"] in result.refused[0].detail


def test_duplicate_tie_breaks_on_greater_id() -> None:
    a = load_cdse_fixture(NEW)
    b = copy.deepcopy(a)
    b["id"] = a["id"].replace("S2B", "S2A")
    result = _run([a, b])
    assert [i["id"] for i in result.admitted] == [a["id"]]


def test_dedupe_runs_after_other_refusals() -> None:
    new = load_cdse_fixture(NEW)
    old = load_cdse_fixture(OLD)
    new["properties"]["eo:cloud_cover"] = 50.0
    result = _run([new, old])
    assert [i["id"] for i in result.admitted] == [old["id"]]
    assert _reasons(result) == {new["id"]: RefusalReason.CLOUD}


def test_admitted_are_sorted_by_sensed_tile_id() -> None:
    new = load_cdse_fixture(NEW)
    held = load_cdse_fixture(HELD)
    result = _run([held, new])
    assert [i["id"] for i in result.admitted] == [new["id"], held["id"]]


def test_refusals_and_summary_are_logged(caplog: pytest.LogCaptureFixture) -> None:
    item = load_cdse_fixture(CLOUDY)
    with caplog.at_level(logging.INFO, logger="wetland_change.sources.cdse.scope"):
        _run([item, load_cdse_fixture(NEW)])
    text = caplog.text
    assert item["id"] in text
    assert "cloud" in text
    assert "1 admitted" in text
    assert "1 refused" in text


def test_keys_agree_between_cdse_and_c1() -> None:
    cdse = load_cdse_fixture(HELD)
    c1 = load_cdse_fixture(C1_HELD)
    assert cdse_key(cdse) == c1_key(c1)
    assert cdse_key(cdse) == AcquisitionKey(
        datetime(2022, 3, 22, 2, 13, 51, tzinfo=UTC), 60, "50JLL"
    )
    c1["properties"]["s2:product_uri"] = c1["properties"]["s2:product_uri"].replace(
        "_R060_", "_R061_"
    )
    assert cdse_key(cdse) != c1_key(c1)


def test_c1_key_accepts_uri_without_safe_suffix() -> None:
    c1 = load_cdse_fixture(C1_HELD)
    c1["properties"]["s2:product_uri"] = c1["properties"][
        "s2:product_uri"
    ].removesuffix(".SAFE")
    assert c1_key(c1).tile == "50JLL"


def test_c1_key_rejects_bad_product_uri() -> None:
    c1 = load_cdse_fixture(C1_HELD)
    c1["properties"]["s2:product_uri"] = "not-a-product"
    with pytest.raises(ValueError):
        c1_key(c1)
    del c1["properties"]["s2:product_uri"]
    with pytest.raises(ValueError):
        c1_key(c1)


def test_cdse_key_rejects_missing_fields() -> None:
    for field in ("datetime", "sat:relative_orbit", "grid:code"):
        item = load_cdse_fixture(HELD)
        del item["properties"][field]
        with pytest.raises(ValueError):
            cdse_key(item)


def test_bad_c1_product_uri_fails_loudly_naming_the_item() -> None:
    bad = load_cdse_fixture(C1_HELD)
    bad["properties"]["s2:product_uri"] = "garbage"
    item = load_cdse_fixture(HELD)
    with pytest.raises(ValueError, match=bad["id"]):
        _run([item], [bad])


def test_bad_c1_product_uri_is_ignored_when_c1_is_not_consulted() -> None:
    bad = load_cdse_fixture(C1_DEC)
    bad["properties"]["s2:product_uri"] = "garbage"
    item = load_cdse_fixture(DEC)
    result = _run([item], [bad], settings=OVERLAP)
    assert [i["id"] for i in result.admitted] == [item["id"]]


def test_overlap_admits_and_backfill_refuses_the_december_pair() -> None:
    item = load_cdse_fixture(DEC)
    c1 = [load_cdse_fixture(C1_DEC)]
    overlap = _run([item], c1, settings=OVERLAP)
    assert [i["id"] for i in overlap.admitted] == [item["id"]]
    backfill = _run([item], c1, settings=BACKFILL)
    assert backfill.admitted == []
    assert _reasons(backfill) == {item["id"]: RefusalReason.OUT_OF_WINDOW}


def test_exclude_c1_held_flag_alone_decides_at_one_identical_window() -> None:
    update = {
        "start": datetime(2022, 3, 1, tzinfo=UTC),
        "end": datetime(2022, 3, 31, tzinfo=UTC),
    }
    held_on = BACKFILL.model_copy(update={**update, "exclude_c1_held": True})
    held_off = BACKFILL.model_copy(update={**update, "exclude_c1_held": False})
    item = load_cdse_fixture(HELD)
    c1 = [load_cdse_fixture(C1_HELD)]
    admitted = _run([item], c1, settings=held_off)
    assert [i["id"] for i in admitted.admitted] == [item["id"]]
    refused = _run([item], c1, settings=held_on)
    assert _reasons(refused) == {item["id"]: RefusalReason.HELD_BY_C1}


def test_clip_window_clips_wider_keeps_narrower() -> None:
    wide = (BACKFILL.start - timedelta(days=30), BACKFILL.end + timedelta(days=30))
    assert clip_window(BACKFILL, wide) == (BACKFILL.start, BACKFILL.end)
    narrow = (datetime(2022, 3, 1, tzinfo=UTC), datetime(2022, 3, 5, tzinfo=UTC))
    assert clip_window(BACKFILL, narrow) == narrow


def test_clip_window_rejects_disjoint_and_naive() -> None:
    disjoint = (datetime(2023, 1, 1, tzinfo=UTC), datetime(2023, 1, 5, tzinfo=UTC))
    with pytest.raises(ValueError):
        clip_window(BACKFILL, disjoint)
    with pytest.raises(ValueError):
        clip_window(BACKFILL, (datetime(2022, 3, 1), datetime(2022, 3, 5)))


class _FakeSearch:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self._items = items

    def items_as_dicts(self) -> Any:
        return iter(self._items)


class _FakeClient:
    def __init__(self, items: list[dict[str, Any]]) -> None:
        self.items = items
        self.calls: list[dict[str, Any]] = []

    def search(self, **kwargs: Any) -> _FakeSearch:
        self.calls.append(kwargs)
        return _FakeSearch(self.items)


STAC_CFG = StacConfig(
    endpoint="https://example.invalid/v1",
    collection="sentinel-2-c1-l2a",
    cloud_cover_max=CLOUD_MAX,
)


def test_search_cdse_sends_clipped_window_and_no_cloud_query() -> None:
    client = _FakeClient([load_cdse_fixture(NEW)])
    wide = (BACKFILL.start - timedelta(days=30), BACKFILL.end + timedelta(days=30))
    items = search_cdse(client, BACKFILL, bbox=BBOX, window=wide)
    assert len(items) == 1
    (call,) = client.calls
    assert call["collections"] == ["sentinel-2-l2a"]
    assert call["bbox"] == list(BBOX)
    assert call["datetime"] == "2022-01-01T00:00:00Z/2022-11-30T23:59:59Z"
    assert call["limit"] == 100
    assert "query" not in call


def test_search_c1_pads_one_day_each_side_and_has_no_filter() -> None:
    client = _FakeClient([load_cdse_fixture(C1_HELD)])
    window = (datetime(2022, 3, 1, tzinfo=UTC), datetime(2022, 3, 31, tzinfo=UTC))
    search_c1(client, STAC_CFG, bbox=BBOX, window=window)
    (call,) = client.calls
    assert call["collections"] == ["sentinel-2-c1-l2a"]
    assert call["bbox"] == list(BBOX)
    assert call["datetime"] == "2022-02-28T00:00:00Z/2022-04-01T00:00:00Z"
    assert "query" not in call
    assert "filter" not in call


def test_discover_cdse_backfill_uses_both_clients() -> None:
    cdse = _FakeClient([load_cdse_fixture(HELD), load_cdse_fixture(NEW)])
    c1 = _FakeClient([load_cdse_fixture(C1_HELD)])
    result = discover_cdse(
        cdse,
        c1,
        BACKFILL,
        STAC_CFG,
        bbox=BBOX,
        polygons_4326=AOI,
        window=WINDOW,
    )
    assert [i["id"] for i in result.admitted] == [load_cdse_fixture(NEW)["id"]]
    assert _reasons(result) == {load_cdse_fixture(HELD)["id"]: RefusalReason.HELD_BY_C1}
    assert len(cdse.calls) == 1
    assert len(c1.calls) == 1


def test_discover_cdse_overlap_never_calls_c1() -> None:
    cdse = _FakeClient([load_cdse_fixture(DEC)])
    c1 = _FakeClient([load_cdse_fixture(C1_DEC)])
    result = discover_cdse(
        cdse,
        c1,
        OVERLAP,
        STAC_CFG,
        bbox=BBOX,
        polygons_4326=AOI,
        window=(OVERLAP.start, OVERLAP.end),
    )
    assert [i["id"] for i in result.admitted] == [load_cdse_fixture(DEC)["id"]]
    assert c1.calls == []
    assert len(cdse.calls) == 1
