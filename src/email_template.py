"""Clean, status-free email template for the delivered FlyerPulse Excel."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Dict, List, Optional

from config.settings import CI_EXCEL_COLUMNS, NO_EXPIRY_TEXT

_GOOD_STATUSES = {"OK", "COMPLETED", "SUCCESS", "DONE"}


def _site_reason(site: Dict[str, Any]) -> str:
    errors = site.get("errors") or []
    if not errors:
        return ""
    text = " ".join(str(errors[0]).split())
    return text[:180] + ("..." if len(text) > 180 else "")


def _coverage_sections(
    site_stats: List[Dict[str, Any]],
    site_counts: Dict[str, int],
) -> tuple[List[str], List[str]]:
    coverage: List[str] = []
    skipped: List[str] = []
    for site in site_stats:
        name = str(site.get("site") or "Unknown site")
        status = str(site.get("status") or "UNKNOWN").upper()
        count = site_counts.get(name)
        if count is None:
            try:
                count = int(site.get("records", 0) or 0)
            except (TypeError, ValueError):
                count = 0
        reason = _site_reason(site)
        line = f"- {name}: {status} - {count:,} offer(s)"
        if reason:
            line += f" - {reason}"
        coverage.append(line)
        if status not in _GOOD_STATUSES:
            skipped.append(f"- {name} ({status}): {reason or 'no reason recorded'}")
    return coverage, skipped


def build_subject(now: dt.datetime, session_label: str, rows: int) -> str:
    return f"FlyerPulse | {now:%d %b %Y}, {now:%H:%M} GST | {rows:,} offers"


def build_body(
    excel_path: Path,
    rows: int,
    now: dt.datetime,
    session_label: str,
    site_stats: Optional[List[Dict[str, Any]]] = None,
    site_counts: Optional[Dict[str, int]] = None,
) -> str:
    columns = ", ".join(CI_EXCEL_COLUMNS)
    coverage_lines, skipped_lines = _coverage_sections(
        site_stats or [], site_counts or {}
    )
    coverage_block = ""
    if coverage_lines:
        coverage_block = (
            "\nWebsite coverage\n"
            "----------------\n"
            + "\n".join(coverage_lines)
            + "\n"
        )
    skipped_block = ""
    if skipped_lines:
        skipped_block = (
            "\nSkipped / incomplete websites\n"
            "-----------------------------\n"
            + "\n".join(skipped_lines)
            + "\n"
        )
    return f"""Assalam-o-Alaikum,

FlyerPulse run finished. The Excel is attached.

Summary
-------
Run session   : {session_label}
Generated at  : {now:%d %b %Y}, {now:%H:%M} GST
Unique offers : {rows:,}
Workbook      : {excel_path.name}
Columns       : {len(CI_EXCEL_COLUMNS)} ({columns})

What is included
----------------
- Only currently active offers.
- Expired offers are removed.
- Offers without an expiry are kept and marked as "{NO_EXPIRY_TEXT}".
- The same offer found on more than one site appears once (offer-level dedupe).
{coverage_block}{skipped_block}
The workbook contains a single sheet: Master Catalog.

Regards,
FlyerPulse
"""
