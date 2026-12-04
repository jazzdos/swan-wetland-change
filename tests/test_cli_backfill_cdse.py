"""The `backfill-cdse` command, offline, over synthetic CDSE products."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click
import pytest
from typer.testing import CliRunner

from tests.cdse_backfill_support import (
    FIXTURE,
    SECOND_DATETIME,
    SECOND_ID,
    StubS3,
    aoi_polygon,
    cdse_item,
    product_files,
    write_cdse_config,
)
from tests.cdse_support import load_cdse_fixture
from tests.test_pipeline import RecordingClient, _config
from wetland_change import cli
from wetland_change.cli import app
from wetland_change.ledger import read_ledger
from wetland_change.outputs.geoparquet import read_observations
from wetland_change.sources.cdse.settings import load_cdse_settings
from wetland_change.store import OutputStore

runner = CliRunner()
ACCESS = "CDSE_S3_ACCESS_KEY"
SECRET = "CDSE_S3_SECRET_KEY"


class Recorder:
    """Counts calls to a patched cli function and returns a canned value."""

    def __init__(self, result: Any) -> None:
        self.result = result
        self.calls: list[tuple[Any, ...]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(args)
        return self.result


class Recorders:
    def __init__(self, load: Recorder, open_client: Recorder, make_client: Recorder):
        self.load = load
        self.open_client = open_client
        self.make_client = make_client

    def untouched(self) -> bool:
        return not (self.load.calls or self.open_client.calls or self.make_client.calls)


def _invoke(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    cdse_items: list[dict[str, Any]],
    s3: StubS3,
    extra: tuple[str, ...] = (),
    now: str = "2026-12-04T00:00:00",
    output_root: str | None = None,
    delete_env: str | None = None,
) -> tuple[Any, Recorders]:
    monkeypatch.setenv(ACCESS, "test-access-key")
    monkeypatch.setenv(SECRET, "test-secret-value")
    if delete_env is not None:
        monkeypatch.delenv(delete_env)
        other = SECRET if delete_env == ACCESS else ACCESS
        monkeypatch.setenv(other, "dummy-value-not-to-print")
    cdse_toml = write_cdse_config(tmp_path)
    pipeline_toml = tmp_path / "pipeline.toml"
    pipeline_toml.write_text("# test\n")
    cfg = _config(tmp_path)
    stac_endpoint = load_cdse_settings(cdse_toml).stac_endpoint
    cdse_client = RecordingClient(cdse_items)
    c1_client = RecordingClient([])

    def _client_for(endpoint: str) -> RecordingClient:
        return cdse_client if endpoint == stac_endpoint else c1_client

    recorders = Recorders(
        Recorder((cfg, [aoi_polygon()])),
        Recorder(None),
        Recorder(s3),
    )
    monkeypatch.setattr(cli, "_load", recorders.load)

    def _open_client(endpoint: str) -> RecordingClient:
        recorders.open_client.calls.append((endpoint,))
        return _client_for(endpoint)

    monkeypatch.setattr(cli, "open_client", _open_client)
    monkeypatch.setattr(cli, "make_client", recorders.make_client)
    result = runner.invoke(
        app,
        [
            "backfill-cdse",
            "--start",
            "2022-02-01",
            "--end",
            "2022-03-31",
            "--output-root",
            str(output_root or tmp_path / "out"),
            "--config",
            str(pipeline_toml),
            "--cdse-config",
            str(cdse_toml),
            "--now",
            now,
            *extra,
        ],
    )
    return result, recorders


def _fixture_id() -> str:
    item_id = load_cdse_fixture(FIXTURE)["id"]
    assert isinstance(item_id, str)
    return item_id


def _one_run_id(out: Path) -> str:
    runs = sorted((out / "runs").glob("*.json"))
    assert len(runs) == 1
    return runs[0].stem


def _ledger_files(out: Path) -> list[str]:
    return sorted(
        str(p.relative_to(out)) for p in (out / "ledger").rglob("*") if p.is_file()
    )


def test_help_lists_every_option() -> None:
    result = runner.invoke(app, ["backfill-cdse", "--help"])
    assert result.exit_code == 0
    text = click.unstyle(result.output)
    for option in (
        "--start",
        "--end",
        "--output-root",
        "--config",
        "--cdse-config",
        "--keep-downloads",
        "--now",
    ):
        assert option in text


def test_end_to_end_then_rerun_is_a_no_op(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item, objects = cdse_item(product_files(tmp_path / "src"))
    s3 = StubS3(objects)
    result, _ = _invoke(tmp_path, monkeypatch, cdse_items=[item], s3=s3)
    assert result.exit_code == 0, (result.output, result.exception)
    out = tmp_path / "out"
    item_id = _fixture_id()
    observations = sorted((out / "observations").rglob("*.parquet"))
    expected = (
        out / "observations" / "year=2022" / "tile=50HMK" / f"obs_{item_id}.parquet"
    )
    assert observations == [expected]
    ledger = read_ledger(OutputStore(str(out)))
    assert ledger.num_rows == 1
    assert set(ledger["collection"].to_pylist()) == {"sentinel-2-l2a"}
    assert set(ledger["status"].to_pylist()) == {"succeeded"}
    frame = read_observations(OutputStore(str(out)))
    assert len(frame) > 0
    assert frame["dea_wo_agreement"].isna().all()
    run_id = _one_run_id(out)
    downloads = json.loads((out / "cdse" / f"downloads-{run_id}.json").read_text())
    files = [f for entry in downloads["items"] for f in entry["files"]]
    assert len(files) == 6
    assert all(f["verified"] is True for f in files)
    assert not (tmp_path / "cache" / item_id).exists()

    before_files = _ledger_files(out)
    before_ledger = ledger
    calls_before = len(s3.calls)
    again, _ = _invoke(
        tmp_path,
        monkeypatch,
        cdse_items=[item],
        s3=s3,
        now="2026-12-04T01:00:00",
    )
    assert again.exit_code == 0, (again.output, again.exception)
    assert _ledger_files(out) == before_files
    assert read_ledger(OutputStore(str(out))).equals(before_ledger)
    assert len(s3.calls) == calls_before


def test_keep_downloads_leaves_the_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item, objects = cdse_item(product_files(tmp_path / "src"))
    result, _ = _invoke(
        tmp_path,
        monkeypatch,
        cdse_items=[item],
        s3=StubS3(objects),
        extra=("--keep-downloads",),
    )
    assert result.exit_code == 0, (result.output, result.exception)
    cached = tmp_path / "cache" / _fixture_id()
    assert cached.is_dir()
    assert len([p for p in cached.rglob("*") if p.is_file()]) == 6


def test_scaling_mismatch_exits_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = product_files(tmp_path / "src", add_offset=-2000)
    item, objects = cdse_item(files)
    result, _ = _invoke(tmp_path, monkeypatch, cdse_items=[item], s3=StubS3(objects))
    assert result.exit_code == 2, (result.output, result.exception)
    ledger = read_ledger(OutputStore(str(tmp_path / "out")))
    assert ledger.num_rows == 1
    assert ledger["status"].to_pylist() == ["failed"]
    assert ledger["error"].to_pylist()[0].startswith("ScalingMismatch")


def test_access_refused_stops_the_run_with_exit_three(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = product_files(tmp_path / "src")
    first, first_objects = cdse_item(files)
    second, second_objects = cdse_item(files, item_id=SECOND_ID, sensed=SECOND_DATETIME)
    s3 = StubS3({**first_objects, **second_objects}, deny_from_call=7)
    result, _ = _invoke(tmp_path, monkeypatch, cdse_items=[first, second], s3=s3)
    assert result.exit_code == 3, (result.output, result.exception)
    assert "HTTP 403" in click.unstyle(result.output)
    out = tmp_path / "out"
    run_id = _one_run_id(out)
    assert json.loads((out / "runs" / f"{run_id}.json").read_text())["processed"] == 1
    assert _ledger_files(out)
    ledger = read_ledger(OutputStore(str(out)))
    assert ledger["item_id"].to_pylist() == [_fixture_id()]
    assert ledger["status"].to_pylist() == ["succeeded"]
    assert (out / "cdse" / f"downloads-{run_id}.json").is_file()


@pytest.mark.parametrize("root", ["s3://bucket/x", "file:///tmp/x"])
def test_url_output_root_is_refused_before_any_work(
    root: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item, objects = cdse_item(product_files(tmp_path / "src"))
    s3 = StubS3(objects)
    result, recorders = _invoke(
        tmp_path, monkeypatch, cdse_items=[item], s3=s3, output_root=root
    )
    assert result.exit_code != 0
    assert recorders.untouched()
    assert s3.calls == []


@pytest.mark.parametrize("missing", [ACCESS, SECRET])
def test_missing_credentials_exit_one_without_leaking(
    missing: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item, objects = cdse_item(product_files(tmp_path / "src"))
    s3 = StubS3(objects)
    result, recorders = _invoke(
        tmp_path, monkeypatch, cdse_items=[item], s3=s3, delete_env=missing
    )
    text = click.unstyle(result.output)
    assert result.exit_code != 0
    assert ACCESS in text
    assert SECRET in text
    assert "swan-wetland" in text
    assert "dummy-value-not-to-print" not in text
    assert recorders.untouched()
    assert s3.calls == []


def test_same_run_id_twice_exits_two(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    item, objects = cdse_item(product_files(tmp_path / "src"))
    s3 = StubS3(objects)
    first, _ = _invoke(tmp_path, monkeypatch, cdse_items=[item], s3=s3)
    assert first.exit_code == 0, (first.output, first.exception)
    second, _ = _invoke(tmp_path, monkeypatch, cdse_items=[item], s3=s3)
    assert second.exit_code == 2
    assert "already has" in click.unstyle(second.output)
