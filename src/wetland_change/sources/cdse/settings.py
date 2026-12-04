"""Settings for the CDSE backfill, loaded from `config/cdse-*.toml`.

This is the only module that may name the `sentinel-2-l2a` collection: the
backfill reads Copernicus Data Space products for the 2022 Collection 1 gap
(docs/decisions/0018-cdse-baseline-0510-for-the-2022-gap.md). The AOI, cloud
limit and operation CRS come from `config/pipeline.toml`, not from here.

Every field is required and unknown keys are rejected, so a typo or a missing
key fails at load time.
"""

from __future__ import annotations

import tomllib
from datetime import datetime
from pathlib import Path
from typing import Self

from pydantic import BaseModel, ConfigDict, field_validator, model_validator

CDSE_COLLECTION = "sentinel-2-l2a"
DEFAULT_BACKFILL_CONFIG = Path("config/cdse-backfill.toml")
DEFAULT_OVERLAP_CONFIG = Path("config/cdse-overlap.toml")


def _non_empty(value: str) -> str:
    if not value:
        raise ValueError("must not be empty")
    return value


class BandAssets(BaseModel):
    """CDSE STAC asset keys for the four bands the indices need."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    green: str
    red: str
    nir: str
    swir16: str

    @field_validator("green", "red", "nir", "swir16")
    @classmethod
    def _asset_non_empty(cls, value: str) -> str:
        return _non_empty(value)


class CdseSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    stac_endpoint: str
    collection: str
    start: datetime
    end: datetime
    baseline_prefix: str
    expected_scale: float
    expected_offset: float
    s3_endpoint: str
    s3_region: str
    cache_dir: Path
    band_assets: BandAssets
    scl_asset: str
    metadata_asset: str
    exclude_c1_held: bool

    @field_validator("collection")
    @classmethod
    def _only_cdse_l2a(cls, value: str) -> str:
        if value != CDSE_COLLECTION:
            raise ValueError(f"collection must be {CDSE_COLLECTION!r}; got {value!r}")
        return value

    @field_validator("baseline_prefix", "scl_asset", "metadata_asset")
    @classmethod
    def _name_non_empty(cls, value: str) -> str:
        return _non_empty(value)

    @field_validator("start", "end")
    @classmethod
    def _timezone_aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("must be timezone-aware")
        return value

    @model_validator(mode="after")
    def _start_before_end(self) -> Self:
        if self.start >= self.end:
            raise ValueError("start must be before end")
        return self


def load_cdse_settings(path: Path) -> CdseSettings:
    """Parse and validate a CDSE settings TOML file."""
    with path.open("rb") as handle:
        raw = tomllib.load(handle)
    return CdseSettings.model_validate(raw)
