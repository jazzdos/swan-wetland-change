"""Live CDSE discovery over the 2022 Collection 1 gap.

The fill was about 214 acquisitions on 2026-12-04; ADR 0018's 185 differs
because its design probe searched the Ramsar-only bbox, while the approved
scope rule uses the AOI as discover computes it (Ramsar plus DEA Waterbodies),
which adds relative-orbit-17 eastern edge passes touching only waterbodies.
Counts are printed, not asserted, because the catalogue changes.

Run with: uv run pytest -q -m live tests/test_live_cdse_discovery.py -s
"""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import pytest

from wetland_change.aoi import union_bbox_4326
from wetland_change.catalogue.item import parse_timestamp
from wetland_change.catalogue.search import open_client
from wetland_change.cli import _load
from wetland_change.sources.cdse.scope import (
    RefusalReason,
    ScopeResult,
    cdse_key,
    discover_cdse,
)
from wetland_change.sources.cdse.settings import load_cdse_settings

pytestmark = pytest.mark.live

WINDOW = (
    datetime(2022, 1, 1, 0, 0, 0, tzinfo=UTC),
    datetime(2022, 11, 30, 23, 59, 59, tzinfo=UTC),
)
ADMITTED_ORBITS = {17, 60}


@pytest.fixture(scope="module")
def scope_result() -> ScopeResult:
    cfg, polygons = _load(Path("config/pipeline.toml"))
    settings = load_cdse_settings(Path("config/cdse-backfill.toml"))
    result = discover_cdse(
        open_client(settings.stac_endpoint),
        open_client(cfg.stac.endpoint),
        settings,
        cfg.stac,
        bbox=union_bbox_4326(polygons),
        polygons_4326=[p.geometry_4326 for p in polygons],
        window=WINDOW,
    )
    keys = [cdse_key(item) for item in result.admitted]
    per_tile = Counter(k.tile for k in keys)
    per_tile_orbit = Counter((k.tile, k.orbit) for k in keys)
    per_reason = Counter(r.reason.value for r in result.refused)
    print(f"\nadmitted total: {len(result.admitted)}")
    print(f"admitted per tile: {dict(sorted(per_tile.items()))}")
    print(f"admitted per (tile, orbit): {dict(sorted(per_tile_orbit.items()))}")
    print(f"refused total: {len(result.refused)}")
    print(f"refused per reason: {dict(sorted(per_reason.items()))}")
    return result


def test_admitted_items_are_baseline_05_inside_window(
    scope_result: ScopeResult,
) -> None:
    assert scope_result.admitted
    for item in scope_result.admitted:
        props = item["properties"]
        assert str(props["processing:version"]).startswith("05.")
        sensed = parse_timestamp(props["datetime"])
        assert WINDOW[0] <= sensed <= WINDOW[1]


def test_refusals_carry_a_reason(scope_result: ScopeResult) -> None:
    for refusal in scope_result.refused:
        assert isinstance(refusal.reason, RefusalReason)


def test_admitted_acquisition_keys_are_unique(scope_result: ScopeResult) -> None:
    keys = [cdse_key(item) for item in scope_result.admitted]
    assert len(keys) == len(set(keys))


def test_admitted_relative_orbits_are_17_or_60(scope_result: ScopeResult) -> None:
    orbits = {cdse_key(item).orbit for item in scope_result.admitted}
    assert orbits <= ADMITTED_ORBITS, orbits
