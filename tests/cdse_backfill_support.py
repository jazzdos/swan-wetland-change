"""Synthetic CDSE products and stubs for the CDSE backfill tests.

Not a test file. Every band is a small lossless JPEG 2000 written in a temp
directory at test time, so no fixture file is added.
"""

from __future__ import annotations

import copy
import hashlib
import io
from pathlib import Path
from typing import Any

import botocore.exceptions
import numpy as np
import pyproj
import rasterio
from numpy.typing import NDArray
from rasterio.transform import from_origin
from shapely.geometry import box
from shapely.ops import transform as shapely_transform

from tests.cdse_support import REPO_ROOT, load_cdse_fixture
from wetland_change.aoi import AoiPolygon

FIXTURE = "cdse_50hmk_20220225_new"
SECOND_ID = "S2B_MSIL2A_20220307T021339_N0510_R060_T50HMK_20240530T002218"
SECOND_DATETIME = "2022-03-07T02:13:39.024000Z"
ORIGIN = (450000.0, 6460000.0)
POLYGON_BOX = (450100, 6459500, 450500, 6459900)
_TO_4326 = pyproj.Transformer.from_crs(32750, 4326, always_xy=True).transform


def write_jp2(path: Path, array: NDArray[Any], res: int) -> None:
    """Write one lossless single-band JPEG 2000 on the EPSG:32750 test grid."""
    height, width = array.shape
    with rasterio.open(
        path,
        "w",
        driver="JP2OpenJPEG",
        width=width,
        height=height,
        count=1,
        dtype=array.dtype,
        crs="EPSG:32750",
        transform=from_origin(*ORIGIN, res, res),
        QUALITY="100",
        REVERSIBLE="YES",
    ) as dst:
        dst.write(array, 1)


def metadata_xml(add_offset: int = -1000) -> bytes:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<n1:Level-2A_User_Product xmlns:n1="https://psd-14.sentinel2.eo.esa.int'
        '/PSD/User_Product_Level-2A.xsd"><n1:General_Info>'
        "<Product_Image_Characteristics><QUANTIFICATION_VALUES_LIST>"
        '<BOA_QUANTIFICATION_VALUE unit="none">10000</BOA_QUANTIFICATION_VALUE>'
        "</QUANTIFICATION_VALUES_LIST><BOA_ADD_OFFSET_VALUES_LIST>"
        f'<BOA_ADD_OFFSET band_id="0">{add_offset}</BOA_ADD_OFFSET>'
        f'<BOA_ADD_OFFSET band_id="1">{add_offset}</BOA_ADD_OFFSET>'
        "</BOA_ADD_OFFSET_VALUES_LIST></Product_Image_Characteristics>"
        "</n1:General_Info></n1:Level-2A_User_Product>"
    ).encode()


def product_files(work_dir: Path, *, add_offset: int = -1000) -> dict[str, bytes]:
    """The six product files by CDSE asset key; a 20x20 block of water top left."""
    work_dir.mkdir(parents=True, exist_ok=True)
    wet = np.zeros((64, 64), dtype=bool)
    wet[:20, :20] = True
    arrays: dict[str, tuple[NDArray[Any], int]] = {
        "B03_10m": (np.where(wet, 2000, 1500).astype(np.uint16), 10),
        "B04_10m": (np.full((64, 64), 1500, dtype=np.uint16), 10),
        "B08_10m": (np.full((64, 64), 4000, dtype=np.uint16), 10),
        "B11_20m": (np.where(wet[::2, ::2], 1100, 3000).astype(np.uint16), 20),
        "SCL_20m": (np.full((32, 32), 4, dtype=np.uint8), 20),
    }
    files: dict[str, bytes] = {}
    for key, (array, res) in arrays.items():
        path = work_dir / f"{key}.jp2"
        write_jp2(path, array, res)
        files[key] = path.read_bytes()
    files["product_metadata"] = metadata_xml(add_offset)
    return files


def sha3_multihash(data: bytes) -> str:
    return "1620" + hashlib.sha3_256(data).hexdigest()


def cdse_item(
    files: dict[str, bytes],
    *,
    item_id: str | None = None,
    sensed: str | None = None,
) -> tuple[dict[str, Any], dict[str, bytes]]:
    """The fixture item with sizes and checksums of `files`, and the S3 key map."""
    item: dict[str, Any] = copy.deepcopy(load_cdse_fixture(FIXTURE))
    if item_id is not None:
        old = item["id"]
        item["id"] = item_id
        for asset in item["assets"].values():
            asset["href"] = asset["href"].replace(old, item_id)
    if sensed is not None:
        item["properties"]["datetime"] = sensed
    objects: dict[str, bytes] = {}
    for key, data in files.items():
        asset = item["assets"][key]
        asset["file:size"] = len(data)
        asset["file:checksum"] = sha3_multihash(data)
        objects[asset["href"].removeprefix("s3://eodata/")] = data
    return item, objects


class StubS3:
    """An S3 client over an in-memory key map; optionally denies from call N."""

    def __init__(
        self,
        objects: dict[str, bytes],
        *,
        deny_from_call: int | None = None,
        status: int = 403,
    ) -> None:
        self.objects = objects
        self.deny_from_call = deny_from_call
        self.status = status
        self.calls: list[dict[str, str]] = []

    def get_object(self, *, Bucket: str, Key: str) -> Any:  # noqa: N803
        self.calls.append({"Bucket": Bucket, "Key": Key})
        if self.deny_from_call is not None and len(self.calls) >= self.deny_from_call:
            raise botocore.exceptions.ClientError(
                {
                    "Error": {"Code": "AccessDenied", "Message": "denied"},
                    "ResponseMetadata": {"HTTPStatusCode": self.status},
                },
                "GetObject",
            )
        return {"Body": io.BytesIO(self.objects[Key])}


def aoi_polygon() -> AoiPolygon:
    geometry = box(*POLYGON_BOX)
    return AoiPolygon(
        "ramsar-901",
        "Test",
        "ramsar",
        geometry,
        shapely_transform(_TO_4326, geometry),
    )


def write_cdse_config(tmp_path: Path, *, exclude_c1_held: bool = True) -> Path:
    """The repo's CDSE config with its cache under tmp_path."""
    text = (REPO_ROOT / "config" / "cdse-backfill.toml").read_text()
    old = 'cache_dir = "scratch/cdse-cache"'
    assert text.count(old) == 1
    text = text.replace(old, f'cache_dir = "{tmp_path / "cache"}"')
    flag = "exclude_c1_held = " + ("true" if exclude_c1_held else "false")
    assert text.count("exclude_c1_held = true") == 1
    text = text.replace("exclude_c1_held = true", flag)
    path = tmp_path / "cdse-backfill.toml"
    path.write_text(text)
    return path
