# FlyerPulse (100% Local & Free)

An automated data pipeline that downloads PDF publications from target websites, archives raw files, extracts product and pricing data, and maintains a master Excel catalog.

**ZERO API Keys. ZERO Cloud Subscriptions. Runs 100% locally and offline on your computer.**

---

## Folder Structure

```
Working/
│
├── config/
│   ├── settings.py              # Directory paths, columns, and system settings
│   └── sites_config.json        # 5 target websites config (URLs, selectors, schedules)
│
├── data/
│   ├── raw/                     # Inbound raw PDFs ready for extraction (e.g., Sample.pdf)
│   ├── archive/                 # Historical archive organized by run session (YYYY-MM-DD_run/)
│   └── processed/               # Master Excel files (Master_Catalog.xlsx)
│
├── docs/
│   ├── audio/                   # Voice notes and requirements audio recordings (1.ogg, 2.ogg)
│   └── architecture_diagram.png # System architecture visual diagram
│
├── src/
│   ├── __init__.py
│   ├── downloader.py            # Automated web downloader (Playwright/Selenium)
│   ├── extractor.py             # 100% Local Hybrid PDF Extraction Engine (PyMuPDF + RapidOCR)
│   ├── excel_exporter.py        # Formatted Excel exporter & incremental appender
│   └── scheduler.py             # Pipeline orchestrator for morning & evening runs
│
├── run_extraction.py            # Quick entry-point script to test or execute extraction
├── requirements.txt             # Required Python libraries
└── README.md                    # Project documentation
```

---

## How It Works (100% Local)

1. **Digital Vector PDFs (from websites)**: Parsed instantly by `PyMuPDF` block coordinate analysis (takes ~0.5s, 0 cost).
2. **Scanned / Camera Flyers (like `Sample.pdf`)**: Parsed offline by `RapidOCR` using local ONNX neural networks running directly on your CPU.
3. **Master Excel Export (`src/excel_exporter.py`)**: Automatically formats and appends records into `data/processed/Master_Catalog.xlsx`.

---

## How to Run

### Run extraction:
```powershell
python run_extraction.py
```
Output will be generated in `data/processed/Master_Catalog.xlsx`.

---

## GitHub Actions CI flow (PM-approved)

The older local PDF-download pipeline is kept for reference. The CI flow follows the PM comment on the Design tab:

- Runs twice daily at **06:00 and 18:00 Asia/Dubai**
- GitHub cron is UTC, so the workflow uses `0 2,14 * * *`
- Includes a manual **Run workflow** trigger
- **Does not download publication PDFs**
- Reads catalog pages directly, OCRs their online page images in memory, keeps only active records, and writes a **fresh Excel file**
- Emails the Excel file through Gmail SMTP after a successful run

### Required GitHub secrets

Add these under **Settings → Secrets and variables → Actions**:

| Secret | Value |
|---|---|
| `SMTP_USER` | Gmail address |
| `SMTP_PASS` | Gmail App Password |
| `MAIL_TO` | recipient email address |

### Exact output columns

`Page`, `Product Name`, `Pack Size / Unit`, `Price`, `Currency`, `Promo Validity`, `Extraction Method`, `Source Site`, `Extracted At`, `Emirates`, `Link`

Records with no expiry are kept and marked: `No expiry available for this product`.

### Local CI dry run

```powershell
python run_ci.py --no-email --max-catalogs 1 --max-pages 2
```

This generates the same Excel file without sending email.
