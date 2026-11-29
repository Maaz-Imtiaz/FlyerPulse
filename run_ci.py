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
from concurrent.futures import ThreadPoolExecutor, as_completed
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
    rows_written: int,
    interrupted: bool = False,
) -> str:
    total_errors = sum(len(s.get("errors", [])) for s in stats)
    title = "FlyerPulse run stopped by user" if interrupted else "FlyerPulse run completed"
    lines = [
        f"{title}: {session_label}",
        f"Mode: {mode}",
        f"Run time (Asia/Dubai): {now_gst:%Y-%m-%d %H:%M:%S}",
        f"Records extracted: {len(records)}",
        f"Rows written to Excel: {rows_written}",
        f"Excel file: {output_path.name}",
        "",
        "Site summary:",
    ]
    for s in stats:
        lines.append(
            f"- {s.get('site')} [{s.get('status', 'OK')}]: "
            f"{s.get('records', 0)} record(s), "
            f"{s.get('listing_pages', 0)} listing page(s), "
            f"{s.get('catalogs', 0)} catalog(s), "
            f"{s.get('images', 0)} image(s), "
            f"{s.get('cached_images', 0)} cached, "
            f"{s.get('duplicate_images', 0)} duplicate skipped, "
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
    parser.add_argument("--workers", type=int, default=None, help="OCR worker processes")
    parser.add_argument("--fetch-workers", type=int, default=None, help="Image fetch threads per site")
    parser.add_argument("--site-workers", type=int, default=None, help="Sites scraped in parallel")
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
        max_listing_pages = (
            args.max_listing_pages
            if args.max_listing_pages is not None
            else _int_env("MAX_LISTING_PAGES", DEFAULT_MAX_LISTING_PAGES)
        )
    else:
        max_catalogs = args.max_catalogs or _int_env("MAX_CATALOGS", 3)
        max_pages = args.max_pages or _int_env("MAX_PAGES_PER_CATALOG", 5)
        max_listing_pages = 1

    sites = load_sites()
    ocr_workers = args.workers if args.workers is not None else _int_env("OCR_WORKERS", 4)
    fetch_workers = (
        args.fetch_workers
        if args.fetch_workers is not None
        else _int_env("FETCH_WORKERS", 8)
    )
    site_workers = (
        args.site_workers
        if args.site_workers is not None
        else _int_env("SITE_WORKERS", 6)
    )
    site_workers = max(1, min(site_workers, len(sites) or 1))
    print(
        f"[main] parallel: sites={site_workers}, ocr_workers={ocr_workers}, "
        f"fetch_workers={fetch_workers}",
        flush=True,
    )

    scraper = WebScraper(
        max_catalogs=max_catalogs,
        max_pages_per_catalog=max_pages,
        max_listing_pages=max_listing_pages,
        ocr_workers=ocr_workers,
        fetch_workers=fetch_workers,
    )

    all_records: List[Dict[str, Any]] = []
    all_stats: List[Dict[str, Any]] = []
    interrupted = False
    site_pool = ThreadPoolExecutor(max_workers=site_workers)
    futures: Dict[Any, Dict[str, Any]] = {}

    try:
        for site in sites:
            futures[site_pool.submit(scraper.scrape_site, site)] = site
        for future in as_completed(futures):
            site = futures[future]
            try:
                records, stats = future.result()
            except KeyboardInterrupt:  # pragma: no cover - safety net
                interrupted = True
                records, stats = [], {
                    "site": site.get("name"),
                    "status": "INTERRUPTED",
                    "errors": ["interrupted by user"],
                }
            except Exception as exc:  # noqa: BLE001
                records, stats = [], {
                    "site": site.get("name"),
                    "status": "FAILED",
                    "errors": [str(exc)],
                }
            all_records.extend(records)
            all_stats.append(stats)
            if stats.get("status") == "INTERRUPTED":
                interrupted = True
    except KeyboardInterrupt:  # pragma: no cover - main-thread Ctrl+C
        interrupted = True
        print("[main] interrupted; cancelling remaining sites", flush=True)
        for future in futures:
            future.cancel()
    finally:
        site_pool.shutdown(wait=False, cancel_futures=True)
        scraper.save_cache()
        scraper.close()

    exporter = CIExcelExporter()
    try:
        output_path, rows_written = exporter.export(
            all_records, all_stats, output_path, session_label
        )
    except KeyboardInterrupt:  # pragma: no cover - second Ctrl+C
        print(
            "[warn] Interrupted during Excel write; keeping any file already created.",
            flush=True,
        )
        output_path, rows_written = output_path, 0

    effective_mode = f"{mode} (interrupted)" if interrupted else mode
    summary = build_summary(
        session_label, now_gst, all_records, all_stats, output_path,
        effective_mode, rows_written, interrupted,
    )
    print(summary, flush=True)
    print(
        "SUMMARY_JSON=" + json.dumps({
            "records": len(all_records),
            "rows_written": rows_written,
            "sites": len(all_stats),
            "errors": sum(len(s.get("errors", [])) for s in all_stats),
            "mode": effective_mode,
            "interrupted": interrupted,
            "excel": str(output_path),
        }),
        flush=True,
    )

    if not args.no_email:
        try:
            send_email(
                subject=(
                    f"FlyerPulse {session_label} ({effective_mode}) - "
                    f"{now_gst:%Y-%m-%d %H:%M} GST"
                ),
                body=summary,
                attachment_path=output_path,
            )
            print("Email sent successfully.", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] Email failed but Excel was written: {exc}", flush=True)


if __name__ == "__main__":
    main()
