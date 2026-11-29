"""
FlyerPulse CI entry point.

Used by .github/workflows/flyerpulse.yml for the 06:00 / 18:00 Asia/Dubai runs.
Flow: scrape configured websites -> eliminate expired records -> write fresh Excel
-> email the workbook via Gmail SMTP.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
from typing import Any, Dict, List

from config.settings import CI_OUTPUT_DIR, DEFAULT_MAX_LISTING_PAGES
from src.excel_exporter_ci import CIExcelExporter
from src.notifier import send_email
from src.web_scraper import WebScraper, load_sites


GST = dt.timezone(dt.timedelta(hours=4))


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def build_summary(
    session_label: str,
    now_gst: dt.datetime,
    records: List[Dict[str, Any]],
    stats: List[Dict[str, Any]],
    output_path: Path,
    mode: str,
) -> str:
    total_errors = sum(len(s.get("errors", [])) for s in stats)
    lines = [
        f"FlyerPulse run completed: {session_label}",
        f"Mode: {mode}",
        f"Run time (Asia/Dubai): {now_gst:%Y-%m-%d %H:%M:%S}",
        f"Active records written: {len(records)}",
        f"Excel file: {output_path.name}",
        "",
        "Site summary:",
    ]
    for s in stats:
        lines.append(
            f"- {s.get('site')}: {s.get('records', 0)} record(s), "
            f"{s.get('listing_pages', 0)} listing page(s), "
            f"{s.get('catalogs', 0)} catalog(s), "
            f"{s.get('images', 0)} page image(s), "
            f"{len(s.get('errors', []))} error(s)"
        )
    lines.append("")
    lines.append(f"Total errors: {total_errors}")
    lines.append("Expired records were eliminated. Records without expiry were kept and marked in Promo Validity.")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-email", action="store_true", help="Skip SMTP email (useful for local testing)")
    parser.add_argument("--full", action="store_true", help="Full active coverage: all pagination, catalogs and page images")
    parser.add_argument("--max-catalogs", type=int, default=None)
    parser.add_argument("--max-pages", type=int, default=None)
    parser.add_argument("--max-listing-pages", type=int, default=None)
    args = parser.parse_args()

    now_gst = dt.datetime.now(GST)
    session_label = "Morning Run" if now_gst.hour < 12 else "Evening Run"
    mode = "Full active coverage" if args.full else "Quick sample"
    suffix = "_FULL" if args.full else ""
    output_name = f"FlyerPulse_{now_gst:%Y-%m-%d}_{now_gst:%H%M}{suffix}.xlsx"
    output_path = Path(CI_OUTPUT_DIR) / output_name

    if args.full:
        max_catalogs = 0
        max_pages = 0
        max_listing_pages = args.max_listing_pages or _int_env(
            "MAX_LISTING_PAGES", DEFAULT_MAX_LISTING_PAGES
        )
    else:
        max_catalogs = args.max_catalogs or _int_env("MAX_CATALOGS", 3)
        max_pages = args.max_pages or _int_env("MAX_PAGES_PER_CATALOG", 5)
        max_listing_pages = 1

    sites = load_sites()
    scraper = WebScraper(
        max_catalogs=max_catalogs,
        max_pages_per_catalog=max_pages,
        max_listing_pages=max_listing_pages,
    )

    all_records: List[Dict[str, Any]] = []
    all_stats: List[Dict[str, Any]] = []

    for site in sites:
        try:
            records, stats = scraper.scrape_site(site)
        except Exception as exc:  # noqa: BLE001
            records, stats = [], {"site": site.get("name"), "errors": [str(exc)]}
        all_records.extend(records)
        all_stats.append(stats)
    scraper.save_cache()

    exporter = CIExcelExporter()
    exporter.export(all_records, all_stats, output_path, session_label)

    summary = build_summary(session_label, now_gst, all_records, all_stats, output_path, mode)
    print(summary, flush=True)
    print(
        "SUMMARY_JSON=" + json.dumps({
            "records": len(all_records),
            "sites": len(all_stats),
            "errors": sum(len(s.get("errors", [])) for s in all_stats),
            "mode": mode,
            "excel": str(output_path),
        }),
        flush=True,
    )

    if not args.no_email:
        send_email(
            subject=f"FlyerPulse {session_label} ({mode}) - {now_gst:%Y-%m-%d %H:%M} GST",
            body=summary,
            attachment_path=output_path,
        )
        print("Email sent successfully.", flush=True)


if __name__ == "__main__":
    main()
