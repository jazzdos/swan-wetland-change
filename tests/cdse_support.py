"""Shared helpers for the CDSE tests."""

import json
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES = REPO_ROOT / "tests" / "fixtures" / "cdse"
ASSET_KEYS = (
    "B03_10m",
    "B04_10m",
    "B08_10m",
    "B11_20m",
    "SCL_20m",
    "product_metadata",
)


def load_cdse_fixture(name: str) -> dict[str, Any]:
    """Load a trimmed CDSE item from tests/fixtures/cdse."""
    path = FIXTURES / (name if name.endswith(".json") else f"{name}.json")
    with path.open(encoding="utf-8") as handle:
        item: dict[str, Any] = json.load(handle)
    return item


def local_paths(item: dict[str, Any], tmp_path: Path) -> dict[str, Path]:
    """Map every asset key the adapter reads to a file under tmp_path."""
    paths: dict[str, Path] = {}
    for key in ASSET_KEYS:
        path = tmp_path / item["id"] / f"{key}.dat"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        paths[key] = path
    return paths
