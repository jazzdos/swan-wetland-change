"""Live CDSE eodata download of one 2022-12 product's SCL and product XML.

Run (keys come from 1Password and are never printed):

    env -u AWS_PROFILE -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY \
        -u AWS_SESSION_TOKEN \
        CDSE_S3_ACCESS_KEY="$(op item get swan-wetland --vault luminosity \
            --fields label=credential --reveal)" \
        CDSE_S3_SECRET_KEY="$(op item get swan-wetland --vault luminosity \
            --fields label=password --reveal)" \
        uv run pytest -m live tests/test_cdse_download_live.py -q

Skips when either CDSE_S3_ACCESS_KEY or CDSE_S3_SECRET_KEY is unset.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from wetland_change.catalogue.search import open_client
from wetland_change.sources.cdse.download import (
    ACCESS_KEY_ENV,
    SECRET_KEY_ENV,
    credentials_from_env,
    download_item,
    make_client,
)
from wetland_change.sources.cdse.settings import load_cdse_settings

pytestmark = pytest.mark.live

ITEM_ID = "S2A_MSIL2A_20221227T021341_N0510_R060_T50JML_20240807T115431"


def fetch_item(endpoint: str, collection: str) -> dict[str, Any]:
    search = open_client(endpoint).search(collections=[collection], ids=[ITEM_ID])
    items = list(search.items_as_dicts())
    if len(items) != 1:
        pytest.fail(f"expected one CDSE STAC item {ITEM_ID}, found {len(items)}")
    return items[0]


def test_download_scl_and_metadata_verified(tmp_path: Path) -> None:
    if not os.environ.get(ACCESS_KEY_ENV) or not os.environ.get(SECRET_KEY_ENV):
        pytest.skip(f"set {ACCESS_KEY_ENV} and {SECRET_KEY_ENV} to run this test")
    settings = load_cdse_settings(Path("config/cdse-backfill.toml"))
    item = fetch_item(settings.stac_endpoint, settings.collection)
    client = make_client(
        settings.s3_endpoint, settings.s3_region, credentials_from_env()
    )

    records = download_item(
        item,
        client=client,
        cache_dir=tmp_path,
        asset_keys=(settings.scl_asset, settings.metadata_asset),
    )

    assert [r.asset_key for r in records] == [
        settings.scl_asset,
        settings.metadata_asset,
    ]
    for record in records:
        assert record.verified is True
        expected = item["assets"][record.asset_key]["file:size"]
        assert record.local_path.is_file()
        assert record.local_path.stat().st_size == expected
    scl, metadata = records
    assert scl.algorithm == "sha3-256"
    assert metadata.algorithm == "sha3-256"
    print(f"product_metadata algorithm: {metadata.algorithm}")
