"""
Direct website extraction for FlyerPulse CI.

PM rule: publication download is not required. This module discovers catalog/offer
pages from the Website Links, reads their online page images in memory, and uses
local RapidOCR to extract product rows. No PDF is downloaded or archived.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import re
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import numpy as np
import requests
from lxml import html
from PIL import Image
from rapidocr_onnxruntime import RapidOCR

from config.settings import (
    CI_CACHE_PATH,
    CI_EXCEL_COLUMNS,
    DEFAULT_CURRENCY,
    DEFAULT_EMIRATE,
    DEFAULT_MAX_LISTING_PAGES,
    DEFAULT_PAGE,
    NO_EXPIRY_TEXT,
    WEBSITE_LINKS_PATH,
)


GST = dt.timezone(dt.timedelta(hours=4))

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
    "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

CATALOG_KEYWORDS = ("catalog", "offer", "flyer", "promotion", "promo", "deal", "browse")
IMAGE_SKIP_WORDS = (
    "logo", "icon", "flag", "arrow", "avatar", "button", "spinner",
    "placeholder", "blank", "social", "facebook", "twitter", "instagram",
)


def load_sites(path: Path = WEBSITE_LINKS_PATH) -> List[Dict[str, Any]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return data.get("sites", [])


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _month_number(token: str) -> Optional[int]:
    key = token.strip().lower().replace(".", "")
    return MONTHS.get(key)


def _end_date_from_match(day: int, month_token: str, year: Optional[str], today: dt.date) -> Optional[dt.date]:
    month = _month_number(month_token)
    if not month:
        return None
    y = int(year) if year and year.isdigit() else today.year
    try:
        return dt.date(y, month, day)
    except ValueError:
        return None


def _end_date_from_month_first(month_token: str, day: int, year: Optional[str], today: dt.date) -> Optional[dt.date]:
    month = _month_number(month_token)
    if not month:
        return None
    y = int(year) if year and year.isdigit() else today.year
    try:
        return dt.date(y, month, day)
    except ValueError:
        return None


class WebScraper:
    def __init__(
        self,
        timeout: int = 30,
        max_catalogs: int = 3,
        max_pages_per_catalog: int = 5,
        max_listing_pages: int = 1,
        cache_path: Path = CI_CACHE_PATH,
        use_cache: bool = True,
    ):
        self.timeout = timeout
        # A value of 0 means unlimited (full mode).
        self.max_catalogs = max_catalogs
        self.max_pages_per_catalog = max_pages_per_catalog
        self.max_listing_pages = max(1, max_listing_pages)
        self.cache_path = Path(cache_path)
        self.cache: Dict[str, List[Dict[str, Any]]] = {}
        self._cache_new_count = 0
        if use_cache and self.cache_path.exists():
            try:
                self.cache = json.loads(self.cache_path.read_text(encoding="utf-8"))
            except Exception:
                self.cache = {}
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept-Language": "en-US,en;q=0.9",
        })
        self._ocr: Optional[RapidOCR] = None

    @property
    def ocr(self) -> RapidOCR:
        if self._ocr is None:
            self._ocr = RapidOCR()
        return self._ocr

    def save_cache(self) -> None:
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.cache_path.write_text(
                json.dumps(self.cache, ensure_ascii=False), encoding="utf-8"
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[warn] Could not save OCR cache: {exc}", flush=True)

    @staticmethod
    def _dedupe_urls(urls: Iterable[str]) -> List[str]:
        seen = set()
        ordered = []
        for url in urls:
            key = url.split("#", 1)[0]
            if key in seen:
                continue
            seen.add(key)
            ordered.append(key)
        return ordered

    @staticmethod
    def _cap(items: List[str], limit: int) -> List[str]:
        return items if limit <= 0 else items[:limit]

    # ------------------------------------------------------------------
    # Fetching
    # ------------------------------------------------------------------
    def fetch(self, url: str) -> Tuple[str, str]:
        """Return (html, method). Falls back to Playwright when requests is blocked/empty."""
        last_error: Optional[Exception] = None
        try:
            resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
            if resp.status_code == 200 and len(resp.text.strip()) > 1000:
                return resp.text, "web_scraper_requests"
            last_error = RuntimeError(f"HTTP {resp.status_code}, body length {len(resp.text)}")
        except Exception as exc:  # noqa: BLE001
            last_error = exc

        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as p:
                browser = p.chromium.launch(headless=True)
                page = browser.new_page(
                    user_agent=self.session.headers["User-Agent"],
                    locale="en-US",
                )
                page.goto(url, wait_until="domcontentloaded", timeout=self.timeout * 1000)
                page.wait_for_timeout(1500)
                content = page.content()
                browser.close()
            if len(content.strip()) > 1000:
                return content, "web_scraper_playwright"
        except Exception as exc:  # noqa: BLE001
            last_error = exc

        raise RuntimeError(f"Failed to fetch {url}: {last_error}")

    def fetch_bytes(self, url: str) -> bytes:
        resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
        resp.raise_for_status()
        return resp.content

    # ------------------------------------------------------------------
    # Discovery
    # ------------------------------------------------------------------
    def discover_catalog_links(self, page_html: str, base_url: str, limit: Optional[int] = None) -> List[str]:
        try:
            doc = html.fromstring(page_html)
        except Exception:
            return []

        candidates: List[str] = []
        for anchor in doc.xpath("//a[@href]"):
            href = _clean_text(anchor.get("href"))
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            anchor_text = _clean_text(anchor.text_content()).lower()
            href_lower = href.lower()
            if any(k in href_lower for k in CATALOG_KEYWORDS) or any(
                k in anchor_text for k in ("view details", "browse", "catalog", "offer", "flyer")
            ):
                candidates.append(urljoin(base_url, href))

        ordered: List[str] = []
        for url in candidates:
            parsed = urlparse(url)
            if parsed.scheme not in {"http", "https"}:
                continue
            ordered.append(url)

        return self._cap(self._dedupe_urls(ordered), self.max_catalogs if limit is None else limit)

    def discover_pagination_links(self, page_html: str, base_url: str) -> List[str]:
        """Find listing-page links (page=2, /page/2, rel=next, numeric page links)."""
        try:
            doc = html.fromstring(page_html)
        except Exception:
            return []

        base_host = urlparse(base_url).netloc
        candidates: List[str] = []
        for anchor in doc.xpath("//a[@href]"):
            href = _clean_text(anchor.get("href"))
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            full = urljoin(base_url, href)
            if urlparse(full).netloc != base_host:
                continue
            text = _clean_text(anchor.text_content()).lower()
            rel = _clean_text(anchor.get("rel")).lower()
            href_lower = full.lower()
            if (
                "next" in rel
                or text in {"next", "»", "›"}
                or "next page" in text
                or re.search(r"(?:[?&](?:page|p|pg)=\d+)", href_lower)
                or re.search(r"/page/\d+", href_lower)
                or re.fullmatch(r"\d{1,3}", text)
            ):
                candidates.append(full)

        return self._cap(self._dedupe_urls(candidates), self.max_listing_pages)

    def extract_image_urls(self, page_html: str, page_url: str) -> List[str]:
        try:
            doc = html.fromstring(page_html)
        except Exception:
            return []

        raw: List[str] = []
        for attr_expr in (
            "//img/@src", "//img/@data-src", "//img/@data-original",
            "//img/@data-lazy-src", "//source/@srcset", "//img/@srcset",
        ):
            for value in doc.xpath(attr_expr):
                for part in str(value).split(","):
                    candidate = part.strip().split(" ")[0]
                    if candidate:
                        raw.append(candidate)

        urls: List[str] = []
        seen = set()
        for value in raw:
            if value.startswith("data:"):
                continue
            full = urljoin(page_url, value)
            lower = full.lower()
            if any(skip in lower for skip in IMAGE_SKIP_WORDS):
                continue
            looks_like_catalog_image = any(
                key in lower for key in ("upload", "catalog", "cover", "page", "flyer", "offer")
            ) or lower.split("?", 1)[0].endswith((".jpg", ".jpeg", ".png", ".webp"))
            if not looks_like_catalog_image:
                continue
            if full in seen:
                continue
            seen.add(full)
            urls.append(full)

        return self._cap(urls, self.max_pages_per_catalog)

    # ------------------------------------------------------------------
    # OCR and parsing
    # ------------------------------------------------------------------
    def ocr_image(self, image_bytes: bytes) -> List[Dict[str, Any]]:
        """OCR an image, reusing cached results for identical image bytes."""
        key = hashlib.sha256(image_bytes).hexdigest()
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        lines = self._ocr_image_uncached(image_bytes)
        self.cache[key] = lines
        self._cache_new_count += 1
        if self._cache_new_count % 25 == 0:
            self.save_cache()
        return lines

    def _ocr_image_uncached(self, image_bytes: bytes) -> List[Dict[str, Any]]:
        im = Image.open(io.BytesIO(image_bytes)).convert("RGB")
        if im.width > 1800:
            ratio = 1800 / im.width
            im = im.resize((1800, int(im.height * ratio)), Image.Resampling.LANCZOS)

        result, _ = self.ocr(np.array(im))
        lines: List[Dict[str, Any]] = []
        for item in result or []:
            if isinstance(item, dict):
                text = _clean_text(item.get("text"))
                box = item.get("box") or [[0, 0], [0, 0]]
                score = item.get("score", 1.0)
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                text = _clean_text(item[1])
                box = item[0] if item[0] is not None else [[0, 0], [0, 0]]
                score = item[2] if len(item) > 2 else 1.0
            else:
                continue
            if not text:
                continue
            try:
                y = float(box[0][1])
                x = float(box[0][0])
            except Exception:
                y, x = 0.0, 0.0
            lines.append({"text": text, "x": x, "y": y, "score": float(score)})

        lines.sort(key=lambda d: (round(d["y"], 1), d["x"]))
        return lines

    @staticmethod
    def parse_price(text: str) -> Optional[float]:
        clean = _clean_text(text).replace(",", "")
        if not clean:
            return None
        lower = clean.lower()
        if any(k in lower for k in ("tabby", "tamara", "points", "%", "emi", "off", "valid")):
            return None
        if re.search(r"\b(kg|g|gm|ml|ltr|l|pcs|gb|tb)\b", lower) and not re.search(
            r"(aed|dhs|sar|usd|\$|d\s*\d|#\d|đ\d)", lower
        ):
            return None
        match = re.search(
            r"(?:(?:AED|DHS|SAR|USD|\$|D|Đ|#)\s*)?(\d{1,5}(?:\.\d{1,2})?)",
            clean,
            re.IGNORECASE,
        )
        if not match:
            return None

        number_text = match.group(1)
        has_decimal = "." in number_text
        has_marker = bool(re.search(r"(?:AED|DHS|SAR|USD|\$|D|Đ|#)", clean, re.IGNORECASE))
        # Page numbers, years and OCR codes should not become prices unless they
        # carry a currency marker or a decimal badge.
        if not has_decimal and not has_marker:
            return None

        try:
            value = float(number_text)
        except ValueError:
            return None
        if not has_decimal and value < 5:
            return None
        if 0.5 <= value <= 99999:
            return value
        return None

    @staticmethod
    def parse_pack(text: str) -> str:
        match = re.search(
            r"\b\d+(?:\.\d+)?(?:\s*[xX*×]\s*\d+(?:\.\d+)?)?\s*"
            r"(?:kg|g|gm|gms|mg|ltr|ltrs|l|ml|pcs|pc|pack|packs|tin|tins|can|cans|gb|tb)\b",
            text,
            re.IGNORECASE,
        )
        return _clean_text(match.group(0)) if match else ""

    @staticmethod
    def parse_validity(lines: Iterable[Dict[str, Any]], today: dt.date) -> Tuple[str, Optional[dt.date]]:
        text = " ".join(line["text"] for line in lines)

        match = re.search(
            r"From\s+(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})\s+Till\s+(\d{1,2}\s+[A-Za-z]{3,9}\s+\d{4})",
            text,
            re.IGNORECASE,
        )
        if match:
            raw = _clean_text(match.group(0))
            end_parts = match.group(2).split()
            end = _end_date_from_match(int(end_parts[0]), end_parts[1], end_parts[2], today)
            if end is not None:
                return raw, end

        match = re.search(
            r"Valid\s+(?:Till|Until|From)\s*[:\-]?\s*([A-Za-z]{3,9}\s+\d{1,2}(?:,?\s+\d{4})?)",
            text,
            re.IGNORECASE,
        )
        if match:
            raw = _clean_text(match.group(0))
            parts = match.group(1).replace(",", " ").split()
            end = _end_date_from_month_first(
                parts[0], int(parts[1]), parts[2] if len(parts) > 2 else None, today
            )
            if end is not None:
                return raw, end

        match = re.search(
            r"Valid\s+(?:Till|Until|From)\s*[:\-]?\s*(\d{1,2}\s+[A-Za-z]{3,9}(?:\s+\d{4})?)",
            text,
            re.IGNORECASE,
        )
        if match:
            raw = _clean_text(match.group(0))
            parts = match.group(1).split()
            end = _end_date_from_match(int(parts[0]), parts[1], parts[2] if len(parts) > 2 else None, today)
            if end is not None:
                return raw, end

        match = re.search(
            r"\b(\d{1,2})\s*[-–]\s*(\d{1,2})\s+([A-Za-z]{3,9})(?:\s+(\d{4}))?\b",
            text,
            re.IGNORECASE,
        )
        if match:
            raw = _clean_text(match.group(0))
            end = _end_date_from_match(int(match.group(2)), match.group(3), match.group(4), today)
            if end is not None:
                return raw, end

        match = re.search(
            r"\b([A-Za-z]{3,9})\s+(\d{1,2})\s*[-–]\s*(\d{1,2})(?:,?\s*(\d{4}))?\b",
            text,
            re.IGNORECASE,
        )
        if match:
            raw = _clean_text(match.group(0))
            end = _end_date_from_match(int(match.group(3)), match.group(1), match.group(4), today)
            if end is not None:
                return raw, end

        return NO_EXPIRY_TEXT, None

    @staticmethod
    def _is_noise(text: str) -> bool:
        lower = text.lower()
        return any(
            key in lower
            for key in (
                "www.", "http", ".com", ".ae", "terms", "t&c", "valid", "voucher",
                "discount", "app", "download", "follow", "like", "share", "page",
                "offer", "sale", "promo", "aed", "dhs", "free", "gift", "win",
                "%", "off", "hyper", "market", "supermarket", "centre", "center",
                "pay", "co-operative", "coop", "celebrat", "eid", "national day",
                "opening", "grand", "browse", "view details", "days only",
                "price", "plus", "alus", "spar", "aed price", "new price",
            )
        )

    def records_from_ocr(
        self,
        lines: List[Dict[str, Any]],
        site: Dict[str, Any],
        catalog_url: str,
        image_url: str,
        method: str,
        page_no: int,
        today: dt.date,
    ) -> List[Dict[str, Any]]:
        validity_text, validity_end = self.parse_validity(lines, today)
        if validity_end and validity_end < today:
            return []

        records: List[Dict[str, Any]] = []
        for index, line in enumerate(lines):
            price = self.parse_price(line["text"])
            if price is None:
                continue

            product_name = ""
            for back in range(1, min(6, index + 1)):
                candidate = _clean_text(lines[index - back]["text"])
                if len(candidate) < 4 or self.parse_price(candidate) is not None:
                    continue
                if sum(ch.isalpha() for ch in candidate) < 3:
                    continue
                if self._is_noise(candidate):
                    continue
                product_name = candidate
                break

            if not product_name:
                continue

            pack = self.parse_pack(product_name)
            for back in range(1, min(4, index + 1)):
                if pack:
                    break
                pack = self.parse_pack(lines[index - back]["text"])

            records.append({
                "Page": str(page_no),
                "Product Name": product_name[:250],
                "Pack Size / Unit": pack,
                "Price": price,
                "Currency": DEFAULT_CURRENCY,
                "Promo Validity": validity_text,
                "Extraction Method": f"{method}_ocr",
                "Source Site": site.get("name", "Unknown"),
                "Extracted At": dt.datetime.now(GST).strftime("%Y-%m-%d %H:%M:%S"),
                "Emirates": site.get("emirate") or DEFAULT_EMIRATE,
                "Link": catalog_url,
                "_debug_image": image_url,
            })

        return [r for r in records if any(r.get(col) not in (None, "") for col in CI_EXCEL_COLUMNS)]

    # ------------------------------------------------------------------
    # Orchestration
    # ------------------------------------------------------------------
    def scrape_site(self, site: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        stats: Dict[str, Any] = {
            "site": site.get("name"),
            "listing_pages": 0,
            "catalogs": 0,
            "images": 0,
            "records": 0,
            "method": "",
            "errors": [],
        }
        records: List[Dict[str, Any]] = []
        today = dt.date.today()
        fetched_pages: Dict[str, Tuple[str, str]] = {}

        try:
            pending = [site["url"]]
            visited = set()
            catalog_links: List[str] = []

            while pending and len(visited) < self.max_listing_pages:
                page_url = pending.pop(0)
                if page_url in visited:
                    continue
                visited.add(page_url)
                page_html, page_method = self.fetch(page_url)
                fetched_pages[page_url] = (page_html, page_method)
                if not stats["method"]:
                    stats["method"] = page_method
                stats["listing_pages"] += 1

                catalog_links.extend(self.discover_catalog_links(page_html, page_url, limit=0))
                if self.max_listing_pages > 1:
                    for next_url in self.discover_pagination_links(page_html, page_url):
                        if next_url not in visited and next_url not in pending:
                            pending.append(next_url)

            catalog_links = self._dedupe_urls(catalog_links)
            if not catalog_links:
                catalog_links = [site["url"]]
            catalog_links = self._cap(catalog_links, self.max_catalogs)

            for catalog_url in catalog_links:
                try:
                    if catalog_url in fetched_pages:
                        page_html, page_method = fetched_pages[catalog_url]
                    else:
                        page_html, page_method = self.fetch(catalog_url)
                        fetched_pages[catalog_url] = (page_html, page_method)

                    image_urls = self.extract_image_urls(page_html, catalog_url)
                    stats["catalogs"] += 1
                    for page_no, image_url in enumerate(image_urls, start=1):
                        try:
                            image_bytes = self.fetch_bytes(image_url)
                            lines = self.ocr_image(image_bytes)
                            page_records = self.records_from_ocr(
                                lines, site, catalog_url, image_url, page_method, page_no, today
                            )
                            records.extend(page_records)
                            stats["images"] += 1
                        except Exception as exc:  # noqa: BLE001
                            stats["errors"].append(f"image {image_url}: {exc}")
                        time.sleep(0.15)
                except Exception as exc:  # noqa: BLE001
                    stats["errors"].append(f"catalog {catalog_url}: {exc}")
        except Exception as exc:  # noqa: BLE001
            stats["errors"].append(f"site: {exc}")

        stats["records"] = len(records)
        self.save_cache()
        return records, stats
