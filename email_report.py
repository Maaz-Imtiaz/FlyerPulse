"""Send the final FlyerPulse Excel with the clean summary template."""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path

import pandas as pd

from src.email_template import build_body, build_subject
from src.notifier import send_email

GST = dt.timezone(dt.timedelta(hours=4))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--excel", required=True)
    parser.add_argument("--session-label", default=None)
    args = parser.parse_args()

    path = Path(args.excel)
    if not path.exists():
        raise FileNotFoundError(path)

    book = pd.ExcelFile(path)
    sheet = "Master Catalog" if "Master Catalog" in book.sheet_names else book.sheet_names[0]
    frame = pd.read_excel(path, sheet_name=sheet, usecols=[0])
    rows = len(frame)

    now = dt.datetime.now(GST)
    label = args.session_label or ("Morning Run" if now.hour < 12 else "Evening Run")

    send_email(
        subject=build_subject(now, label, rows),
        body=build_body(path, rows, now, label),
        attachment_path=path,
    )
    print(f"Email sent: {path.name} ({rows} offers)", flush=True)


if __name__ == "__main__":
    main()
