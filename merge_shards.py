"""Merge parallel FlyerPulse shard workbooks into one clean final Excel file."""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from config.settings import CI_OUTPUT_DIR
from src.excel_exporter_ci import CIExcelExporter

GST = dt.timezone(dt.timedelta(hours=4))

_STATUS_RANK = {
    "FAILED": 60,
    "TIMEOUT": 50,
    "INTERRUPTED": 40,
    "DEGRADED": 30,
    "UNKNOWN": 20,
    "OK": 10,
    "COMPLETED": 10,
    "SUCCESS": 10,
    "DONE": 10,
}


def _status_rank(status: str) -> int:
    return _STATUS_RANK.get(status.upper(), 20)


def load_site_stats(input_dir: Path) -> List[Dict[str, Any]]:
    """Combine per-shard site-status JSON files into one site summary."""
    aggregated: Dict[str, Dict[str, Any]] = {}
    for path in sorted(input_dir.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] Could not read {path.name}: {exc}", flush=True)
            continue

        entries = payload.get("sites", []) if isinstance(payload, dict) else payload
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("site") or entry.get("site_id") or "Unknown site")
            item = aggregated.setdefault(name, {
                "site": name,
                "status": "",
                "records": 0,
                "catalogs": 0,
                "images": 0,
                "cached_images": 0,
                "duplicate_images": 0,
                "errors": [],
            })
            for key in ("records", "catalogs", "images", "cached_images", "duplicate_images"):
                try:
                    item[key] += int(entry.get(key, 0) or 0)
                except (TypeError, ValueError):
                    pass
            for error in entry.get("errors") or []:
                text = " ".join(str(error).split())
                if text and text not in item["errors"]:
                    item["errors"].append(text)
            status = str(entry.get("status") or "UNKNOWN").upper()
            if not item["status"] or _status_rank(status) > _status_rank(item["status"]):
                item["status"] = status

    for item in aggregated.values():
        if not item["status"]:
            item["status"] = "UNKNOWN"
    return sorted(aggregated.values(), key=lambda item: item["site"].lower())


def merge(input_dir: Path, output_path: Path, session_label: str) -> tuple[Path, int]:
    files = sorted(input_dir.glob("*.xlsx"))
    if not files:
        raise FileNotFoundError(f"No shard workbooks found in {input_dir}")

    records: List[Dict[str, Any]] = []
    for path in files:
        master = pd.read_excel(path, sheet_name="Master Catalog")
        records.extend(master.to_dict("records"))

    print(f"[merge] {len(files)} shard workbook(s), {len(records)} raw record(s)", flush=True)
    final_path, rows = CIExcelExporter().export(records, [], output_path, session_label)
    print(f"[merge] wrote {final_path.name}: {rows} unique offer(s)", flush=True)

    site_stats = load_site_stats(input_dir)
    if site_stats:
        stats_path = final_path.with_name(final_path.stem + "_SITE_STATS.json")
        stats_path.write_text(
            json.dumps(
                {
                    "generated_at": dt.datetime.now(GST).isoformat(),
                    "session_label": session_label,
                    "sites": site_stats,
                },
                indent=2,
                ensure_ascii=False,
                default=str,
            ),
            encoding="utf-8",
        )
        print(f"[merge] site stats: {stats_path.name}", flush=True)

    return final_path, rows


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-dir", default="data/shards")
    parser.add_argument("--output", default=None)
    parser.add_argument("--session-label", default=None)
    args = parser.parse_args()

    now = dt.datetime.now(GST)
    label = args.session_label or ("Morning Run" if now.hour < 12 else "Evening Run")
    output = Path(args.output) if args.output else (
        Path(CI_OUTPUT_DIR) / f"FlyerPulse_{now:%Y-%m-%d}_{now:%H%M}_FULL.xlsx"
    )
    merge(Path(args.input_dir), output, label)


if __name__ == "__main__":
    main()
