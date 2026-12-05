"""Check the CDSE 2022 staging root. Prints plain lines; exits 1 on any violation."""

import glob
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

import pyarrow.parquet as pq

LO = datetime(2022, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
HI = datetime(2022, 11, 30, 23, 59, 59, tzinfo=timezone.utc)
violations: list[str] = []


def fail(msg: str) -> None:
    violations.append(msg)
    print(f"VIOLATION: {msg}")


def main(root: Path) -> int:
    print(f"root: {root}")

    # 1. observations
    print("== observations ==")
    subdirs = sorted(p.name for p in (root / "observations").iterdir() if p.is_dir())
    print(f"observations subdirectories: {subdirs}")
    for name in subdirs:
        if name != "year=2022":
            fail(f"observations subdirectory {name} is not year=2022")
    obs_files = sorted(glob.glob(str(root / "observations" / "*" / "*" / "*.parquet")))
    obs_rows = 0
    outside = 0
    for f in obs_files:
        t = pq.read_table(f, columns=["datetime", "item_id"])
        obs_rows += t.num_rows
        for dt in t.column("datetime").to_pylist():
            if dt is None or dt < LO or dt > HI:
                outside += 1
    if outside:
        fail(f"{outside} observation rows have datetime outside {LO.isoformat()} to {HI.isoformat()}")
    print(f"observation files: {len(obs_files)}")
    print(f"observation rows: {obs_rows}")

    # 2. ledger
    print("== ledger ==")
    parts = sorted(glob.glob(str(root / "ledger" / "year=*" / "ledger_*.parquet")))
    if not parts:
        fail("no ledger parts")
    print(f"ledger parts: {len(parts)}")
    rows: list[dict] = []
    for f in parts:
        rows.extend(pq.read_table(f).to_pylist())
    first_run: dict[str, str] = {}
    latest: dict[str, dict] = {}
    for r in rows:
        k = r["item_id"]
        if k not in latest or r["processed_at"] > latest[k]["processed_at"]:
            latest[k] = r
        if k not in first_run or r["run_id"] < first_run[k]:
            first_run[k] = r["run_id"]
    status = Counter(r["status"] for r in latest.values())
    print(f"ledger rows: {len(rows)}; distinct items: {len(latest)}")
    for s in ("succeeded", "failed", "rejected"):
        print(f"{s}: {status.get(s, 0)}")
    other = {s: n for s, n in status.items() if s not in ("succeeded", "failed", "rejected")}
    if other:
        print(f"other statuses: {other}")
    rejected = [r for r in latest.values() if r["status"] == "rejected"]
    # rejected ledger rows carry no tile; fall back to the _T<tile>_ token of item_id
    for r in rejected:
        if r["tile"] is None:
            m = re.search(r"_T(\d{2}[A-Z]{3})_", r["item_id"])
            r["tile"] = m.group(1) if m else "unknown"
    by_reason = Counter((r["error"] or "").split(":", 1)[0] for r in rejected)
    by_tile = Counter(r["tile"] for r in rejected)
    print("rejected by reason:")
    for k, n in sorted(by_reason.items()):
        print(f"  {k} | {n}")
    print("rejected by tile:")
    for k, n in sorted(by_tile.items()):
        print(f"  {k} | {n}")
    cross: dict[str, Counter] = defaultdict(Counter)
    for r in rejected:
        cross[(r["error"] or "").split(":", 1)[0]][r["tile"]] += 1
    tiles = sorted(by_tile)
    print("rejected reason-by-tile:")
    print("  reason | " + " | ".join(tiles) + " | total")
    for reason in sorted(cross):
        cells = [str(cross[reason].get(t, 0)) for t in tiles]
        print(f"  {reason} | " + " | ".join(cells) + f" | {by_reason[reason]}")
    print("failed items:")
    failed = [r for r in latest.values() if r["status"] == "failed"]
    for r in sorted(failed, key=lambda r: r["item_id"]):
        print(f"{r['item_id']} | {r['tile']} | {r['attempts']} | {r['error']}")
    if not failed:
        print("  none")
    admitted = status.get("succeeded", 0) + status.get("failed", 0)
    print(f"admitted (succeeded + failed): {admitted}")

    # 3. run manifests
    print("== runs ==")
    run_files = sorted(glob.glob(str(root / "runs" / "*.json")))
    runs = [json.load(open(f)) for f in run_files]
    if not runs:
        fail("zero run manifests")
    for r in runs:
        print(
            f"run_id={r.get('run_id')} started_at={r.get('started_at')} "
            f"finished_at={r.get('finished_at')} discovered={r.get('discovered')} "
            f"processed={r.get('processed')} failed={r.get('failed')} "
            f"rejected={r.get('rejected')} skipped_seen={r.get('skipped_seen')} "
            f"git_commit={r.get('git_commit')}"
        )
    dl_files = sorted(glob.glob(str(root / "cdse" / "downloads-*.json")))
    print(f"run manifests: {len(runs)}; downloads manifests: {len(dl_files)}")
    if len(dl_files) != len(runs):
        fail(f"downloads manifests ({len(dl_files)}) differ from run manifests ({len(runs)})")
    if runs:
        ordered = sorted(runs, key=lambda r: r.get("started_at") or "")
        earliest = ordered[0]
        earliest_id = earliest.get("run_id")
        later_new = sum(
            1
            for k, r in latest.items()
            if r["status"] in ("succeeded", "failed") and first_run[k] != earliest_id
        )
        print(
            f"admitted: {admitted}; earliest-run discovered {earliest.get('discovered')} "
            f"+ later-run admitted items not seen in the earliest run {later_new} = "
            f"{(earliest.get('discovered') or 0) + later_new}"
        )

    # 4. downloads
    print("== downloads ==")
    tot_items = tot_files = tot_bytes = 0
    for f in dl_files:
        d = json.load(open(f))
        items = d.get("items", [])
        nfiles = sum(len(i.get("files", [])) for i in items)
        size = sum(x.get("size", 0) for i in items for x in i.get("files", []))
        bad = sum(1 for i in items for x in i.get("files", []) if x.get("verified") is not True)
        if bad:
            fail(f"{Path(f).name}: {bad} file entries have verified != true")
        print(f"{Path(f).name}: items={len(items)} files={nfiles} bytes={size} GB={size / 1e9:.3f}")
        tot_items += len(items)
        tot_files += nfiles
        tot_bytes += size
    print(f"total: items={tot_items} files={tot_files} bytes={tot_bytes} GB={tot_bytes / 1e9:.3f}")

    print(f"violations: {len(violations)}")
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
