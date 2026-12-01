"""Clean, status-free email template for the delivered FlyerPulse Excel."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from config.settings import CI_EXCEL_COLUMNS, NO_EXPIRY_TEXT


def build_subject(now: dt.datetime, session_label: str, rows: int) -> str:
    return f"FlyerPulse | {now:%d %b %Y}, {now:%H:%M} GST | {rows:,} offers"


def build_body(
    excel_path: Path,
    rows: int,
    now: dt.datetime,
    session_label: str,
) -> str:
    columns = ", ".join(CI_EXCEL_COLUMNS)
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

The workbook contains a single sheet: Master Catalog.

Regards,
FlyerPulse
"""
