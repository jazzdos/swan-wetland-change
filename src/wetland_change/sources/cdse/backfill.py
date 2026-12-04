"""Fill the 2022 Sentinel-2 gap from Copernicus Data Space into a local root.

This is the logic behind `wetland-change backfill-cdse` (ADR 0018). It searches
CDSE, scopes the items with `scope.evaluate_scope`, downloads each admitted
item from eodata with `download.download_item`, builds the scene with
`adapter.scene_from_cdse_item` and processes it with the pipeline's own
`_process_one`. Nothing is re-implemented here.

The output root must be a local directory path. Rows reach the output store
only through ADR 0018's merge steps, so an s3:// URL or any other URL is
refused by `local_output_root`.

Per item: skip it when its id and `updated` are already succeeded or exhausted
in the ledger; otherwise download and verify the six product files, build the
scene, process it, and write a one-row ledger part. Refused items are ledgered
once per (id, updated, reason), the same rule the daily run uses, and are not
rewritten on a rerun. A failed download, a verification mismatch, a malformed
item or a scaling mismatch becomes a failed ledger row that is retried on
rerun up to the attempt cap. The ledger row of a succeeded item keeps the
unmodified CDSE item as `source_item`, because the overlap script parses it
again.

Eodata answering 401 or 403 stops the run: the items not yet reached are left
unprocessed, and the stop message is recorded in the downloads manifest and
returned. The downloaded files of each item are deleted once the item is
processed unless `keep_downloads` is set.

Two manifests are written. `runs/<run id>.json` is the ordinary run manifest.
`cdse/downloads-<run id>.json` lists the verified files of every downloaded
item, the CDSE config hash and the stop reason. Sizes are in bytes. Operation
CRS is `cfg.aoi.operation_epsg` (EPSG:32750). This module scores nothing and
builds no compaction or catalogue.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pyarrow as pa

from wetland_change import __version__
from wetland_change.aoi import AoiPolygon, union_bbox_4326
from wetland_change.catalogue.item import parse_timestamp
from wetland_change.catalogue.search import StacClient
from wetland_change.config import PipelineConfig
from wetland_change.ledger import (
    RUN_KIND_BACKFILL,
    LedgerEntry,
    attempts_so_far,
    exhausted_ids,
    exhausted_keys,
    ledger_with,
    read_ledger_parts,
    rejected_entry,
    rejected_keys,
    seen_keys,
    watermark,
    write_ledger,
)
from wetland_change.manifest import (
    RunManifest,
    config_sha256,
    new_run_id,
    write_manifest,
)
from wetland_change.pipeline import (
    RunIdReusedError,
    _process_one,
    _refuse_reused_run_id,
    _tally,
)
from wetland_change.raster.read import RasterioReader
from wetland_change.runtime import capture_environment
from wetland_change.sources.cdse.adapter import CdseItemError, scene_from_cdse_item
from wetland_change.sources.cdse.download import (
    CdseAuthError,
    S3Client,
    _unsafe_name,
    download_item,
)
from wetland_change.sources.cdse.scope import (
    clip_window,
    evaluate_scope,
    search_c1,
    search_cdse,
)
from wetland_change.sources.cdse.settings import CdseSettings
from wetland_change.store import OutputStore

logger = logging.getLogger(__name__)

_URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_GRID_CODE = re.compile(r"^MGRS-(\d{2}[A-Z]{3})$")


class OutputRootError(ValueError):
    """The output root is not a local directory path."""


def local_output_root(value: str) -> Path:
    """A resolved local directory path; never creates the directory."""
    if not value:
        raise OutputRootError("output root is empty; a local directory path is needed")
    if _URL_SCHEME.match(value):
        raise OutputRootError(
            f"output root {value!r} is a URL; a local directory path is needed"
        )
    path = Path(value).expanduser()
    if path.exists() and not path.is_dir():
        raise OutputRootError(
            f"output root {value!r} exists and is not a directory; "
            "a local directory path is needed"
        )
    return path.resolve()


def downloads_manifest_path(run_id: str) -> str:
    return f"cdse/downloads-{run_id}.json"


@dataclass(frozen=True)
class CdseBackfillResult:
    manifest: RunManifest
    downloads_path: str
    # The CdseAuthError message when eodata refused access, else None.
    stopped_by: str | None


def _time(item: dict[str, Any], key: str) -> datetime | None:
    props = item.get("properties")
    value = props.get(key) if isinstance(props, dict) else None
    if not isinstance(value, str):
        return None
    try:
        return parse_timestamp(value)
    except ValueError:
        return None


def _failed_entry(
    item: dict[str, Any],
    exc: Exception,
    *,
    settings: CdseSettings,
    ledger: pa.Table,
    run_id: str,
    now: datetime,
) -> LedgerEntry:
    """A failed ledger row built from the raw item, for faults before a scene."""
    item_id = str(item.get("id"))
    props = item.get("properties")
    props = props if isinstance(props, dict) else {}
    grid = props.get("grid:code")
    match = _GRID_CODE.match(grid) if isinstance(grid, str) else None
    cloud = props.get("eo:cloud_cover")
    return LedgerEntry(
        item_id=item_id,
        collection=settings.collection,
        datetime=_time(item, "datetime"),
        created=_time(item, "created"),
        updated=_time(item, "updated"),
        tile=match[1] if match else None,
        cloud_cover=(
            float(cloud)
            if isinstance(cloud, int | float) and not isinstance(cloud, bool)
            else None
        ),
        product_uri=f"{item_id}.SAFE",
        status="failed",
        attempts=attempts_so_far(ledger, item_id) + 1,
        error=f"{type(exc).__name__}: {exc}",
        run_id=run_id,
        processed_at=now,
        n_rows=0,
        observation_path=None,
        source_item=json.dumps(item, sort_keys=True),
        run_kind=RUN_KIND_BACKFILL,
    )


def backfill_cdse_once(
    cfg: PipelineConfig,
    settings: CdseSettings,
    *,
    start: datetime,
    end: datetime,
    output_root: Path,
    cdse_client: StacClient,
    c1_client: StacClient | None,
    s3_client: S3Client,
    polygons: list[AoiPolygon],
    now: datetime,
    config_path: Path,
    cdse_config_path: Path,
    keep_downloads: bool = False,
) -> CdseBackfillResult:
    """Backfill CDSE items acquired in [start, end], clipped to the settings window."""
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("backfill start and end must be timezone-aware")
    if start > end:
        raise ValueError(f"backfill start {start} is after end {end}")
    window = clip_window(settings, (start, end))
    if settings.exclude_c1_held and c1_client is None:
        raise ValueError(
            "exclude_c1_held is set, so a Collection 1 client is needed to search"
        )

    store = OutputStore(str(output_root))
    run_id = new_run_id(now)
    ledger, paths = read_ledger_parts(store)
    _refuse_reused_run_id(store, run_id, ledger=ledger, paths=paths)
    if store.exists(downloads_manifest_path(run_id)):
        raise RunIdReusedError(
            f"run id {run_id} already has a downloads manifest in the output "
            "root; rerun with a later --now so it is not overwritten"
        )

    bbox = union_bbox_4326(polygons)
    cdse_items = search_cdse(cdse_client, settings, bbox=bbox, window=window)
    c1_items = (
        search_c1(c1_client, cfg.stac, bbox=bbox, window=window)
        if settings.exclude_c1_held and c1_client is not None
        else []
    )
    scope = evaluate_scope(
        cdse_items,
        c1_items,
        settings=settings,
        cloud_cover_max=cfg.stac.cloud_cover_max,
        polygons_4326=[p.geometry_4326 for p in polygons],
        window=window,
    )

    updated_by_id = {str(i.get("id")): _time(i, "updated") for i in cdse_items}
    logged = rejected_keys(ledger)
    skipped = 0
    rejected: list[LedgerEntry] = []
    for refusal in scope.refused:
        reason = f"{refusal.reason.value}: {refusal.detail}"
        updated = updated_by_id.get(refusal.item_id)
        if updated is not None and (refusal.item_id, updated, reason) in logged:
            skipped += 1
            continue
        rejected.append(
            rejected_entry(
                refusal.item_id,
                reason,
                run_id=run_id,
                processed_at=now,
                run_kind=RUN_KIND_BACKFILL,
                updated=updated,
            )
        )

    done = seen_keys(ledger) | exhausted_keys(ledger)
    todo: list[dict[str, Any]] = []
    for item in scope.admitted:
        updated = _time(item, "updated")
        if updated is not None and (str(item.get("id")), updated) in done:
            skipped += 1
        else:
            todo.append(item)

    env = capture_environment()
    manifest = RunManifest(
        run_id=run_id,
        started_at=now,
        finished_at=None,
        package_version=__version__,
        config_sha256=config_sha256(config_path),
        endpoint=settings.stac_endpoint,
        collection=settings.collection,
        watermark_before=watermark(ledger),
        watermark_after=None,
        discovered=len(todo),
        rejected=len(rejected),
        skipped_seen=skipped,
        kind=RUN_KIND_BACKFILL,
        datetime_start=window[0],
        datetime_end=window[1],
        output_root_override=str(output_root),
        operation_epsg=cfg.aoi.operation_epsg,
        runtime=env.runtime,
        uv_lock_sha256=env.uv_lock_sha256,
        git_commit=env.git_commit,
    )
    new_entries: list[LedgerEntry] = []
    next_part = 0
    if rejected:
        manifest.ledger_files += write_ledger(
            rejected, store, run_id=run_id, part=next_part
        )
        new_entries += rejected
        next_part += 1

    reader = RasterioReader()
    asset_keys = (
        settings.band_assets.green,
        settings.band_assets.red,
        settings.band_assets.nir,
        settings.band_assets.swir16,
        settings.scl_asset,
        settings.metadata_asset,
    )
    downloads: list[dict[str, Any]] = []
    stopped_by: str | None = None
    for item in todo:
        item_id = str(item.get("id"))
        folder = None if _unsafe_name(item_id) else settings.cache_dir / item_id
        path: str | None = None
        try:
            try:
                records = download_item(
                    item,
                    client=s3_client,
                    cache_dir=settings.cache_dir,
                    asset_keys=asset_keys,
                )
            except CdseAuthError as exc:
                stopped_by = str(exc)
                logger.error("eodata refused access; run stopped: %s", exc)
                break
            except Exception as exc:
                logger.exception("download of %s failed", item_id)
                entry = _failed_entry(
                    item, exc, settings=settings, ledger=ledger, run_id=run_id, now=now
                )
            else:
                downloads.append(
                    {"item_id": item_id, "files": [r.as_manifest() for r in records]}
                )
                try:
                    scene = scene_from_cdse_item(
                        item, {r.asset_key: r.local_path for r in records}, settings
                    )
                except CdseItemError as exc:
                    entry = _failed_entry(
                        item,
                        exc,
                        settings=settings,
                        ledger=ledger,
                        run_id=run_id,
                        now=now,
                    )
                else:
                    entry, path = _process_one(
                        scene,
                        ledger=ledger,
                        cfg=cfg,
                        reader=reader,
                        store=store,
                        polygons=polygons,
                        run_id=run_id,
                        now=now,
                        run_kind=RUN_KIND_BACKFILL,
                        wo_lookup=None,
                    )
            _tally(manifest, entry, path)
            manifest.ledger_files += write_ledger(
                [entry], store, run_id=run_id, part=next_part
            )
            new_entries.append(entry)
            next_part += 1
            logger.info("CDSE item %s: %s", item_id, entry.status)
        finally:
            if not keep_downloads and folder is not None and folder.exists():
                shutil.rmtree(folder)

    final = ledger_with(ledger, new_entries)
    manifest.watermark_after = watermark(final)
    manifest.exhausted_items = exhausted_ids(final)
    manifest.exhausted = len(manifest.exhausted_items)
    manifest.finished_at = now
    payload: dict[str, Any] = {
        "run_id": run_id,
        "cdse_config": str(cdse_config_path),
        "cdse_config_sha256": config_sha256(cdse_config_path),
        "git_commit": env.git_commit,
        "collection": settings.collection,
        "stac_endpoint": settings.stac_endpoint,
        "s3_endpoint": settings.s3_endpoint,
        "cache_dir": str(settings.cache_dir),
        "keep_downloads": keep_downloads,
        "window_start": window[0].isoformat(),
        "window_end": window[1].isoformat(),
        "stopped_by": stopped_by,
        "items": downloads,
    }
    downloads_path = downloads_manifest_path(run_id)
    store.write_bytes(
        downloads_path, json.dumps(payload, indent=2, sort_keys=True).encode()
    )
    write_manifest(manifest, store)
    return CdseBackfillResult(
        manifest=manifest, downloads_path=downloads_path, stopped_by=stopped_by
    )
