"""Merge parallel FlyerPulse shard workbooks into one final Excel file."""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from config.settings import CI_OUTPUT_DIR
from src.excel_exporter_ci import CIExcelExporter

GST = dt.timezone(dt.timedelta(hours=4))


def _split_errors(value: Any) -> List[str]:
    text = "" if pd.isna(value) else str(value)
    return [part for part in text.split(" | ") if part]


def merge(input_dir: Path, output_path: Path, session_label: str) -> tuple[Path, int]:
    files = sorted(input_dir.glob("*.xlsx"))
    if not files:
        raise FileNotFoundError(f"No shard workbooks found in {input_dir}")

    records: List[Dict[str, Any]] = []
    stats: List[Dict[str, Any]] = []

    for path in files:
        master = pd.read_excel(path, sheet_name="Master Catalog")
        records.extend(master.to_dict("records"))

        log = pd.read_excel(path, sheet_name="Run Log")
        for _, row in log.iterrows():
            stats.append({
                "site": row.get("Site", ""),
                "shard": row.get("Shard", "1/1"),
                "status": row.get("Status", "OK"),
                "method": row.get("Method", ""),
                "listing_pages": int(row.get("Listing Pages", 0) or 0),
                "catalogs": int(row.get("Catalogs", 0) or 0),
                "images": int(row.get("Images OCR'd", 0) or 0),
                "cached_images": int(row.get("Cached Images", 0) or 0),
                "duplicate_images": int(row.get("Duplicate Skipped", 0) or 0),
                "records": int(row.get("Records", 0) or 0),
                "errors": _split_errors(row.get("Errors", "")),
            })

    print(f"[merge] {len(files)} shard workbook(s), {len(records)} raw record(s)", flush=True)
    final_path, rows = CIExcelExporter().export(records, stats, output_path, session_label)
    print(f"[merge] wrote {final_path.name}: {rows} row(s)", flush=True)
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
