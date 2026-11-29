"""Fresh Excel exporter for CI runs, using the PM-approved exact column contract."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Dict, List, Tuple

import pandas as pd
from openpyxl import load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from config.settings import CI_EXCEL_COLUMNS


class CIExcelExporter:
    def __init__(self, columns: List[str] | None = None):
        self.columns = list(columns or CI_EXCEL_COLUMNS)

    @staticmethod
    def _dedupe(df: pd.DataFrame) -> pd.DataFrame:
        subset = [c for c in ("Source Site", "Product Name", "Price", "Link") if c in df.columns]
        if subset and not df.empty:
            return df.drop_duplicates(subset=subset, keep="first").reset_index(drop=True)
        return df

    def export(
        self,
        records: List[Dict[str, Any]],
        stats: List[Dict[str, Any]],
        output_path: Path,
        session_label: str,
    ) -> Tuple[Path, int]:
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        df = pd.DataFrame(records or [])
        for col in self.columns:
            if col not in df.columns:
                df[col] = ""
        df = self._dedupe(df[self.columns])

        log_rows = []
        for item in stats:
            log_rows.append({
                "Run Session": session_label,
                "Total Records": len(df),
                "Site": item.get("site", ""),
                "Shard": item.get("shard", "1/1"),
                "Status": item.get("status", "OK"),
                "Method": item.get("method", ""),
                "Listing Pages": item.get("listing_pages", 0),
                "Catalogs": item.get("catalogs", 0),
                "Images OCR'd": item.get("images", 0),
                "Cached Images": item.get("cached_images", 0),
                "Duplicate Skipped": item.get("duplicate_images", 0),
                "Records": item.get("records", 0),
                "Errors": " | ".join(str(e) for e in item.get("errors", []))[:800],
            })
        log_df = pd.DataFrame(
            log_rows,
            columns=[
                "Run Session", "Total Records", "Site", "Shard", "Status", "Method",
                "Listing Pages", "Catalogs", "Images OCR'd", "Cached Images",
                "Duplicate Skipped", "Records", "Errors",
            ],
        )

        with pd.ExcelWriter(output_path, engine="openpyxl") as writer:
            df.to_excel(writer, sheet_name="Master Catalog", index=False)
            log_df.to_excel(writer, sheet_name="Run Log", index=False)

        try:
            self._style(output_path)
        except KeyboardInterrupt:
            print(
                "[warn] Styling interrupted; workbook was already written successfully.",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] Styling skipped but workbook is valid: {exc}", flush=True)
        return output_path, len(df)

    def _style(self, path: Path) -> None:
        wb = load_workbook(path)
        header_fill = PatternFill("solid", fgColor="1F497D")
        header_font = Font(name="Arial", size=11, bold=True, color="FFFFFF")
        regular_font = Font(name="Arial", size=10)
        link_font = Font(name="Arial", size=10, color="0563C1", underline="single")
        thin = Side(style="thin", color="D9D9D9")
        border = Border(top=thin, left=thin, right=thin, bottom=thin)

        for ws in wb.worksheets:
            for cell in ws[1]:
                cell.fill = header_fill
                cell.font = header_font
                cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.row_dimensions[1].height = 28

            headers = {str(c.value or "").strip(): c.column for c in ws[1]}
            for row in ws.iter_rows(min_row=2):
                for cell in row:
                    cell.font = regular_font
                    cell.border = border
                    cell.alignment = Alignment(vertical="top")
                    name = headers.get(str(ws.cell(row=1, column=cell.column).value or "").strip(), "")
                    if name == "Price" and isinstance(cell.value, (int, float)):
                        cell.number_format = "#,##0.00"
                        cell.alignment = Alignment(horizontal="right", vertical="top")
                    if name == "Link" and str(cell.value or "").startswith(("http://", "https://")):
                        cell.hyperlink = str(cell.value)
                        cell.font = link_font

            for col_cells in ws.columns:
                longest = max((len(str(c.value or "")) for c in col_cells), default=0)
                letter = get_column_letter(col_cells[0].column)
                ws.column_dimensions[letter].width = min(max(longest + 3, 12), 55)
            ws.freeze_panes = "A2"

        wb.save(path)
