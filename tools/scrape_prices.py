#!/usr/bin/env python3
"""Polite live-price scraper for RIGVERSE-Blood.

Fetches store search pages for Vedant Computers and PrimeABGB only,
extracts INR prices, sanity-gates them against the catalog price, and
(optionally) posts accepted records to the local RIGVERSE-Blood API:

    POST /api/v1/prices  {product_id, seller_id, price,
                          original_price, in_stock, url}

The API stamps scraped_at server-side, so accepted records become
LIVE/FRESH in the price-honesty tiers while seed estimates stay
labelled as estimates.

Politeness rules (non-negotiable):
  * robots.txt is honoured via urllib.robotparser before every fetch.
  * At most one request per 2.5 seconds, across all stores.
  * A store is stopped immediately on HTTP 403/429 or a captcha page.
    No evasion, no retries with different headers, no proxies.
  * MDComputers is Cloudflare-blocked and is skipped politely.
  * Amazon India / Flipkart are check-price-only (no scraped prices,
    per affiliate policy) and are skipped.
  * A price is accepted only if the product name tokens match the
    listing text (including the model token, e.g. 7600 / B650M) and
    the price is within 40%-160% of the catalog price.

Default mode is --dry-run: findings are printed, nothing is posted.
Use --apply to write accepted prices to the API.

Python 3 standard library only. No installs required.

Examples:
    python3 tools/scrape_prices.py                 # dry run, all
    python3 tools/scrape_prices.py --limit 5       # first 5 products
    python3 tools/scrape_prices.py --apply         # post to API
    python3 tools/scrape_prices.py --api http://127.0.0.1:4000 --store vedant
"""

from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from dataclasses import dataclass

USER_AGENT = "RIGVERSE-price-check/0.1 (+polite; respects robots.txt)"
MIN_REQUEST_INTERVAL_S = 2.5
REQUEST_TIMEOUT_S = 20
SANITY_LOW = 0.40   # accept >= 40% of catalog price
SANITY_HIGH = 1.60  # accept <= 160% of catalog price
NAME_MATCH_THRESHOLD = 0.6

STORES = {
    "vedant": {
        "name": "Vedant Computers",
        "origin": "https://vedantcomputers.com",
        # OpenCart search route.
        "search_url": "https://vedantcomputers.com/index.php?route=product/search&search={q}",
    },
    "primeabgb": {
        "name": "PrimeABGB",
        "origin": "https://www.primeabgb.com",
        # WooCommerce product search.
        "search_url": "https://www.primeabgb.com/?s={q}&post_type=product",
    },
}

SKIPPED_STORES = {
    "mdcomputers": "Cloudflare-blocked (HTTP 403); skipped politely, prices stay estimates",
    "amazon-in": "check-price only (affiliate policy); no scraped prices",
    "flipkart": "check-price only (affiliate policy); no scraped prices",
}

CAPTCHA_MARKERS = (
    "captcha",
    "are you a robot",
    "verify you are human",
    "attention required",
    "cf-challenge",
    "checking your browser",
)

OUT_OF_STOCK_MARKERS = ("out of stock", "sold out", "out-of-stock", "notify me")

STOPWORDS = {
    "the", "and", "for", "with", "gaming", "desktop", "series",
    "edition", "graphics", "card", "processor", "motherboard",
}


class StoreBlocked(Exception):
    """Raised when a store tells us to stop (403/429/captcha)."""


@dataclass
class Finding:
    product_id: str
    product_name: str
    seller_id: str
    price: int
    original_price: int
    in_stock: bool
    url: str
    match_score: float


# ---------------------------------------------------------------------------
# Price extraction
# ---------------------------------------------------------------------------

_PRICE_RE = re.compile(
    r"(?:₹|Rs\.?|INR)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)",
    re.IGNORECASE,
)


def parse_inr_amount(text: str) -> int:
    """Parse an INR amount string ('1,23,456.50') to whole rupees."""
    cleaned = text.replace(",", "").strip()
    if not cleaned:
        return 0
    try:
        value = float(cleaned)
    except ValueError:
        return 0
    # Round half up to whole rupees, matching the Blood core.
    return int(value + 0.5)


def extract_prices(page_html: str) -> list[int]:
    """All distinct INR prices on a page, in order of appearance."""
    prices: list[int] = []
    for match in _PRICE_RE.finditer(page_html):
        price = parse_inr_amount(match.group(1))
        if price >= 100 and price not in prices:
            prices.append(price)
    return prices


def strip_tags(page_html: str) -> str:
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", page_html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html_lib.unescape(text)).strip()


# ---------------------------------------------------------------------------
# Name matching + sanity gate
# ---------------------------------------------------------------------------

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def name_tokens(name: str) -> list[str]:
    tokens = []
    for token in _TOKEN_RE.findall(name.lower()):
        if token in STOPWORDS:
            continue
        if len(token) >= 2 or token.isdigit():
            tokens.append(token)
    return tokens


def model_tokens(name: str) -> list[str]:
    """Tokens containing a digit (7600, 4060, b650m, ddr5) — the parts
    of a name that distinguish one product from its siblings."""
    return [t for t in name_tokens(name) if any(ch.isdigit() for ch in t)]


def name_match_score(product_name: str, listing_text: str) -> float:
    """Fraction of the product's significant tokens present in the
    listing text. Returns 0.0 if any model token is missing, so a
    Ryzen 5 7600 never matches a Ryzen 7 7700 listing."""
    tokens = name_tokens(product_name)
    if not tokens:
        return 0.0
    present = set(_TOKEN_RE.findall(listing_text.lower()))
    for token in model_tokens(product_name):
        if token not in present:
            return 0.0
    hits = sum(1 for token in tokens if token in present)
    return hits / len(tokens)


def sanity_gate(price: int, catalog_price: int) -> bool:
    """Accept only prices within 40%-160% of the catalog price.
    Unknown catalog price (0) accepts nothing."""
    if price <= 0 or catalog_price <= 0:
        return False
    return SANITY_LOW * catalog_price <= price <= SANITY_HIGH * catalog_price


def detect_block(status: int, page_html: str) -> bool:
    if status in (403, 429):
        return True
    lowered = page_html.lower()
    return any(marker in lowered for marker in CAPTCHA_MARKERS)


def parse_search_results(
    page_html: str,
    product_name: str,
    catalog_price: int,
) -> tuple[int, int, bool, float] | None:
    """Find the best (price, original_price, in_stock, score) for a
    product on a search-results page, or None.

    Each price on the page is judged by the text window around it:
    the product name must match that window and the price must pass
    the sanity gate. Among accepted candidates the highest name
    score wins, then the price closest to the catalog price.
    """
    candidates = []
    for match in _PRICE_RE.finditer(page_html):
        price = parse_inr_amount(match.group(1))
        if price < 100 or not sanity_gate(price, catalog_price):
            continue
        start = max(0, match.start() - 1200)
        end = min(len(page_html), match.end() + 400)
        window = strip_tags(page_html[start:end])
        score = name_match_score(product_name, window)
        if score < NAME_MATCH_THRESHOLD:
            continue
        window_prices = [p for p in extract_prices(page_html[start:end])
                         if sanity_gate(p, catalog_price)]
        original = max([p for p in window_prices if p > price], default=0)
        in_stock = not any(m in window.lower() for m in OUT_OF_STOCK_MARKERS)
        candidates.append((score, -abs(price - catalog_price),
                           price, original, in_stock))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    score, _, price, original, in_stock = candidates[0]
    return price, original, in_stock, score


# ---------------------------------------------------------------------------
# Polite fetching
# ---------------------------------------------------------------------------

class RateLimiter:
    def __init__(self, min_interval: float = MIN_REQUEST_INTERVAL_S,
                 clock=time.monotonic, sleep=time.sleep):
        self.min_interval = min_interval
        self.clock = clock
        self.sleep = sleep
        self.last_request_at: float | None = None

    def wait(self) -> None:
        now = self.clock()
        if self.last_request_at is not None:
            remaining = self.min_interval - (now - self.last_request_at)
            if remaining > 0:
                self.sleep(remaining)
                now = self.clock()
        self.last_request_at = now


class PoliteFetcher:
    def __init__(self, limiter: RateLimiter | None = None):
        self.limiter = limiter or RateLimiter()
        self._robots: dict[str, urllib.robotparser.RobotFileParser] = {}

    def allowed_by_robots(self, url: str) -> bool:
        parsed = urllib.parse.urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        parser = self._robots.get(origin)
        if parser is None:
            parser = urllib.robotparser.RobotFileParser()
            parser.set_url(origin + "/robots.txt")
            self.limiter.wait()
            try:
                parser.read()
            except Exception:
                # Unreadable robots.txt: be conservative, do not fetch.
                return False
            self._robots[origin] = parser
        return parser.can_fetch(USER_AGENT, url)

    def fetch(self, url: str) -> str:
        """Fetch a page politely. Raises StoreBlocked on 403/429/
        captcha, PermissionError when robots.txt disallows."""
        if not self.allowed_by_robots(url):
            raise PermissionError(f"robots.txt disallows {url}")
        self.limiter.wait()
        request = urllib.request.Request(
            url, headers={"User-Agent": USER_AGENT,
                          "Accept": "text/html"})
        try:
            with urllib.request.urlopen(request,
                                        timeout=REQUEST_TIMEOUT_S) as resp:
                status = resp.status
                body = resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as err:
            if err.code in (403, 429):
                raise StoreBlocked(f"HTTP {err.code} from {url}") from err
            raise
        if detect_block(status, body):
            raise StoreBlocked(f"captcha/block page from {url}")
        return body


# ---------------------------------------------------------------------------
# API client
# ---------------------------------------------------------------------------

def api_get_json(url: str) -> dict:
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as resp:
        return json.loads(resp.read().decode("utf-8"))


def api_post_price(api_base: str, finding: Finding) -> dict:
    payload = {
        "product_id": finding.product_id,
        "seller_id": finding.seller_id,
        "price": finding.price,
        "original_price": finding.original_price,
        "in_stock": finding.in_stock,
        "url": finding.url,
    }
    request = urllib.request.Request(
        api_base.rstrip("/") + "/api/v1/prices",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_S) as resp:
        return json.loads(resp.read().decode("utf-8"))


# ---------------------------------------------------------------------------
# Main scrape loop
# ---------------------------------------------------------------------------

def scrape(api_base: str, limit: int | None, store_ids: list[str],
           apply: bool, fetcher: PoliteFetcher | None = None,
           log=print) -> list[Finding]:
    fetcher = fetcher or PoliteFetcher()
    catalog = api_get_json(api_base.rstrip("/") + "/api/v1/catalog")
    products = catalog.get("data", [])
    if limit is not None:
        products = products[:limit]
    log(f"catalog: {len(products)} products from {api_base}")
    for seller_id, note in SKIPPED_STORES.items():
        log(f"skip {seller_id}: {note}")

    findings: list[Finding] = []
    for seller_id in store_ids:
        store = STORES[seller_id]
        log(f"== {store['name']} ({seller_id}) ==")
        for product in products:
            query = urllib.parse.quote_plus(product["name"])
            url = store["search_url"].format(q=query)
            try:
                page = fetcher.fetch(url)
            except StoreBlocked as err:
                log(f"STOP {seller_id}: {err} — store halted, no evasion")
                break
            except PermissionError as err:
                log(f"skip {product['id']} @ {seller_id}: {err}")
                continue
            except Exception as err:  # network hiccup: note and move on
                log(f"error {product['id']} @ {seller_id}: {err}")
                continue
            result = parse_search_results(
                page, product["name"], int(product.get("price") or 0))
            if result is None:
                log(f"  no confident match: {product['name']}")
                continue
            price, original, in_stock, score = result
            finding = Finding(
                product_id=product["id"],
                product_name=product["name"],
                seller_id=seller_id,
                price=price,
                original_price=original,
                in_stock=in_stock,
                url=url,
                match_score=score,
            )
            findings.append(finding)
            stock = "in stock" if in_stock else "OUT OF STOCK"
            log(f"  {product['name']}: ₹{price:,} @ {store['name']} "
                f"({stock}, match {score:.0%})")
            if apply:
                try:
                    api_post_price(api_base, finding)
                    log("    posted to API")
                except Exception as err:
                    log(f"    POST failed: {err}")
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Polite RIGVERSE-Blood price scraper (Vedant + PrimeABGB).")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true",
                      help="print findings only (default)")
    mode.add_argument("--apply", action="store_true",
                      help="post accepted prices to the API")
    parser.add_argument("--limit", type=int, default=None,
                        help="only scrape the first N catalog products")
    parser.add_argument("--api", default="http://127.0.0.1:4000",
                        help="RIGVERSE-Blood API base URL")
    parser.add_argument("--store", choices=sorted(STORES), default=None,
                        help="only scrape this store")
    args = parser.parse_args(argv)

    store_ids = [args.store] if args.store else sorted(STORES)
    try:
        findings = scrape(args.api, args.limit, store_ids, apply=args.apply)
    except Exception as err:
        print(f"fatal: {err}", file=sys.stderr)
        print("Is the API running? blood run rigverse.app.main",
              file=sys.stderr)
        return 1
    verb = "posted" if args.apply else "found (dry run, nothing posted)"
    print(f"done: {len(findings)} prices {verb}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
