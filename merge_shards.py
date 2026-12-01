"""Merge parallel FlyerPulse shard workbooks into one clean final Excel file."""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from config.settings import CI_OUTPUT_DIR
from src.excel_exporter_ci import CIExcelExporter

GST = dt.timezone(dt.timedelta(hours=4))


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
