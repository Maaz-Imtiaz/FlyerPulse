# FlyerPulse

Automated twice-daily extraction of active offers from six Abu Dhabi websites. The pipeline runs in GitHub Actions, generates a fresh Excel workbook, and emails it through Gmail SMTP.

## Folder structure

```text
FlyerPulse/
├── .github/
│   └── workflows/
│       └── flyerpulse.yml          # Cron + manual trigger, email, artifact upload
├── config/
│   ├── settings.py                 # Active CI constants + exact column contract
│   └── website_links.json          # The 6 target websites
├── docs/
│   └── reference/
│       ├── architecture_diagram.png
│       └── requirements_audio/     # Original PM voice notes
├── src/
│   ├── __init__.py
│   ├── web_scraper.py              # Direct page/catalog scraping + in-memory OCR
│   ├── excel_exporter_ci.py        # Fresh Excel with exact PM columns
│   └── notifier.py                 # Gmail SMTP sender
├── legacy/
│   └── local_pdf_pipeline/         # Archived PDF-download/OCR version
│       ├── config/
│       ├── samples/
│       ├── src/
│       └── run_extraction.py
├── run_ci.py                       # CI entry point
├── requirements.txt
├── .gitignore
└── README.md
```

## Schedule

GitHub cron is UTC:

```yaml
cron: '0 2,14 * * *'
```

That equals **06:00 and 18:00 Asia/Dubai**. A manual **Run workflow** button is also enabled.

## Required GitHub secrets

Add these under **Settings → Secrets and variables → Actions**:

| Secret | Value |
|---|---|
| `SMTP_USER` | Gmail address |
| `SMTP_PASS` | Gmail App Password |
| `MAIL_TO` | Recipient email address |

## Flow

1. Scheduler triggers the workflow at 06:00 / 18:00 GST.
2. Runner installs Python dependencies and Playwright Chromium.
3. `run_ci.py` loads the 6 URLs from `config/website_links.json`.
4. `src/web_scraper.py` discovers catalog/offer pages and OCRs their online page images in memory.
5. Expired records are eliminated. Records with no expiry are kept and marked.
6. `src/excel_exporter_ci.py` writes a fresh workbook.
7. The workbook is uploaded as an artifact and emailed via `src/notifier.py`.

No publication PDF is downloaded or archived.

## Exact output columns

```text
Page
Product Name
Pack Size / Unit
Price
Currency
Promo Validity
Extraction Method
Source Site
Extracted At
Emirates
Link
```

Missing expiry text: `No expiry available for this product`

## Local dry run

```powershell
python run_ci.py --no-email --max-catalogs 1 --max-pages 2
```

This writes the same Excel format without sending email.

## Legacy pipeline

The original local PDF-download/archive/OCR implementation is preserved under `legacy/local_pdf_pipeline/`. It is not used by the GitHub Actions workflow.
