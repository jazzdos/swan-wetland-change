"""Catalogue credit for CDSE-sourced observations (ADR 0018); all offline.

A ledger row whose collection is `sentinel-2-l2a` is credited to ESA as
producer and to the Copernicus Data Space Ecosystem as host, never to Element
84. Collection 1 output stays identical to a c1-only catalogue.
"""

from __future__ import annotations

import json
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pystac
import pystac.validation
import pytest

from tests.cdse_support import load_cdse_fixture
from wetland_change.catalogue.item import SceneItem, parse_timestamp
from wetland_change.ledger import (
    RUN_KIND_BACKFILL,
    LedgerEntry,
    entries_to_table,
    entry_for,
    write_ledger,
)
from wetland_change.outputs.geoparquet import observation_path
from wetland_change.sources.cdse.settings import CDSE_COLLECTION
from wetland_change.stac import StoreStacIO, build_and_write, build_catalogue
from wetland_change.stac.catalogue import COLLECTION_ID, PROVIDERS
from wetland_change.store import OutputStore

BASE_URL = "https://catalogue.test.invalid/wetlands"
PROCESSED_AT = datetime(2026, 12, 1, 3, 0, tzinfo=UTC)
CDSE_FIXTURE = "cdse_50hmk_20220225_new"
C1_DESCRIPTION = (
    "Sentinel-2 Collection 1 NDWI and NDVI wetland observations for Swan "
    "Coastal Plain Ramsar sites, one GeoParquet file per source scene."
)
ESA_NAME = "European Space Agency (ESA)"
CDSE_HOST_NAME = "Copernicus Data Space Ecosystem"


def _c1_entry(scene: SceneItem) -> LedgerEntry:
    return entry_for(
        scene,
        status="succeeded",
        attempts=1,
        run_id="r1",
        processed_at=PROCESSED_AT,
        n_rows=2,
        observation_path=observation_path(scene.year, scene.tile, scene.item_id),
    )


def _cdse_entry(item: dict[str, Any]) -> LedgerEntry:
    props = item["properties"]
    return LedgerEntry(
        item_id=item["id"],
        collection=CDSE_COLLECTION,
        datetime=parse_timestamp(props["datetime"]),
        created=parse_timestamp(props["created"]),
        updated=parse_timestamp(props["updated"]),
        tile="50HMK",
        cloud_cover=props["eo:cloud_cover"],
        product_uri=f"{item['id']}.SAFE",
        status="succeeded",
        attempts=1,
        error=None,
        run_id="r2",
        processed_at=PROCESSED_AT,
        n_rows=2,
        observation_path=observation_path(2022, "50HMK", item["id"]),
        source_item=json.dumps(item, sort_keys=True),
        run_kind=RUN_KIND_BACKFILL,
    )


def _item_dict(catalog: pystac.Catalog, item_id: str) -> dict[str, Any]:
    item = catalog.get_item(item_id, recursive=True)
    assert item is not None
    return item.to_dict(include_self_link=True, transform_hrefs=False)


def _collection_dict(catalog: pystac.Catalog) -> dict[str, Any]:
    collection = catalog.get_child(COLLECTION_ID)
    assert collection is not None
    return collection.to_dict(include_self_link=True, transform_hrefs=False)


@pytest.fixture
def cdse_item() -> dict[str, Any]:
    return load_cdse_fixture(CDSE_FIXTURE)


@pytest.fixture
def c1_only(fixture_scene: SceneItem) -> pystac.Catalog:
    return build_catalogue(
        entries_to_table([_c1_entry(fixture_scene)]), base_url=BASE_URL
    )


@pytest.fixture
def mixed_entries(
    fixture_scene: SceneItem, cdse_item: dict[str, Any]
) -> list[LedgerEntry]:
    return [_c1_entry(fixture_scene), _cdse_entry(cdse_item)]


@pytest.fixture
def mixed(mixed_entries: list[LedgerEntry]) -> pystac.Catalog:
    return build_catalogue(entries_to_table(mixed_entries), base_url=BASE_URL)


def _source_self_href(item: dict[str, Any]) -> str:
    return next(
        link["href"]
        for link in item["links"]
        if link["rel"] == "self" and link["href"].startswith("https://")
    )


def test_cdse_item_derived_from_is_the_cdse_self_link(
    mixed: pystac.Catalog, cdse_item: dict[str, Any]
) -> None:
    built = _item_dict(mixed, cdse_item["id"])
    derived = [link["href"] for link in built["links"] if link["rel"] == "derived_from"]
    assert derived == [_source_self_href(cdse_item)]


def test_cdse_item_providers_credit_esa_and_cdse_not_element_84(
    mixed: pystac.Catalog, cdse_item: dict[str, Any]
) -> None:
    providers = _item_dict(mixed, cdse_item["id"])["properties"]["providers"]
    by_name = {provider["name"]: provider for provider in providers}
    assert {"producer", "processor"} <= set(by_name[ESA_NAME]["roles"])
    assert by_name[CDSE_HOST_NAME]["roles"] == ["host"]
    assert any("DBCA" in name for name in by_name)
    assert any("Geoscience Australia" in name for name in by_name)
    assert not any("Element 84" in name for name in by_name)


def test_cdse_item_records_processing_version_without_c1_baseline_key(
    mixed: pystac.Catalog, cdse_item: dict[str, Any]
) -> None:
    properties = _item_dict(mixed, cdse_item["id"])["properties"]
    assert properties["processing:version"] == "05.10"
    assert "s2:processing_baseline" not in properties


def test_c1_item_is_identical_with_and_without_a_cdse_row(
    mixed: pystac.Catalog,
    c1_only: pystac.Catalog,
    fixture_scene: SceneItem,
) -> None:
    alone = _item_dict(c1_only, fixture_scene.item_id)
    beside = _item_dict(mixed, fixture_scene.item_id)
    assert beside == alone
    assert "providers" not in beside["properties"]
    assert "processing:version" not in beside["properties"]


def test_c1_only_collection_keeps_providers_and_description(
    c1_only: pystac.Catalog,
) -> None:
    collection = _collection_dict(c1_only)
    assert collection["providers"] == [
        {"name": name, "roles": [str(role) for role in roles], "url": url}
        for name, roles, url in PROVIDERS
    ]
    assert collection["description"] == C1_DESCRIPTION


def test_mixed_collection_adds_cdse_host_and_describes_the_backfill(
    mixed: pystac.Catalog,
) -> None:
    collection = _collection_dict(mixed)
    names = [provider["name"] for provider in collection["providers"]]
    assert any("Element 84" in name for name in names)
    assert CDSE_HOST_NAME in names
    assert collection["description"].startswith(C1_DESCRIPTION)
    assert CDSE_HOST_NAME in collection["description"]
    assert "05.10" in collection["description"]


def test_mixed_ledger_credits_cdse_keeps_c1_identical_and_validates(
    fixture_scene: SceneItem,
    cdse_item: dict[str, Any],
    mixed_entries: list[LedgerEntry],
    c1_only: pystac.Catalog,
    tmp_path: Path,
) -> None:
    store = OutputStore(str(tmp_path / "out"))
    write_ledger(mixed_entries, store, run_id="r2")
    build_and_write(store, base_url=BASE_URL)
    io = StoreStacIO(store, BASE_URL)
    catalog = pystac.Catalog.from_file(f"{BASE_URL}/stac/catalog.json", stac_io=io)
    assert pystac.validation.validate_all(catalog, stac_io=io) is None
    assert len(list(catalog.get_items(recursive=True))) == 2

    cdse_built = _item_dict(catalog, cdse_item["id"])
    derived = [
        link["href"] for link in cdse_built["links"] if link["rel"] == "derived_from"
    ]
    assert derived == [_source_self_href(cdse_item)]
    names = [p["name"] for p in cdse_built["properties"]["providers"]]
    assert ESA_NAME in names
    assert CDSE_HOST_NAME in names
    assert not any("Element 84" in name for name in names)

    c1_built = _item_dict(catalog, fixture_scene.item_id)
    c1_alone = _item_dict(c1_only, fixture_scene.item_id)
    assert c1_built == c1_alone

    parquet = store.read_bytes(f"stac/{COLLECTION_ID}/items.parquet")
    with tempfile.TemporaryDirectory() as scratch:
        path = Path(scratch) / "items.parquet"
        path.write_bytes(parquet)
        rows = duckdb.sql(f"select id from read_parquet('{path}')").fetchall()
    assert {row[0] for row in rows} == {fixture_scene.item_id, cdse_item["id"]}
