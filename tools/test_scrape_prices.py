#!/usr/bin/env python3
"""Unit tests for tools/scrape_prices.py. No network access.

Run: python3 -m unittest tools.test_scrape_prices
 or: python3 tools/test_scrape_prices.py
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import scrape_prices as sp

VEDANT_FIXTURE = """
<html><body>
<div class="product-layout">
  <div class="caption">
    <h4><a href="/amd-ryzen-5-7600">AMD Ryzen 5 7600 Desktop Processor</a></h4>
    <p class="price">₹17,499 <span class="price-old">₹22,000</span></p>
    <p class="stock">In Stock</p>
  </div>
</div>
<div class="product-layout">
  <div class="caption">
    <h4><a href="/amd-ryzen-7-7700">AMD Ryzen 7 7700 Desktop Processor</a></h4>
    <p class="price">₹28,999</p>
  </div>
</div>
</body></html>
"""

PRIMEABGB_FIXTURE = """
<html><body>
<ul class="products">
  <li class="product">
    <h2>NVIDIA GeForce RTX 4060 8GB Graphics Card</h2>
    <span class="price"><del>₹38,000</del> <ins>₹31,750.00</ins></span>
    <span class="stock">Out of stock</span>
  </li>
  <li class="product">
    <h2>Some Random Cable</h2>
    <span class="price">Rs. 499</span>
  </li>
</ul>
</body></html>
"""

CAPTCHA_FIXTURE = "<html><title>Attention Required</title>Please complete the captcha</html>"


class PriceExtractionTests(unittest.TestCase):
    def test_indian_grouping(self):
        self.assertEqual(sp.extract_prices("Price ₹1,23,456 only"), [123456])

    def test_paise_rounds_half_up(self):
        self.assertEqual(sp.extract_prices("₹31,750.50"), [31751])
        self.assertEqual(sp.parse_inr_amount("17,499.49"), 17499)

    def test_rs_and_inr_prefixes(self):
        self.assertEqual(sp.extract_prices("Rs. 499 and INR 1,000"), [499, 1000])

    def test_dedupes_and_ignores_tiny_amounts(self):
        self.assertEqual(sp.extract_prices("₹500 ₹500 ₹50"), [500])

    def test_no_prices(self):
        self.assertEqual(sp.extract_prices("<p>call for price</p>"), [])


class NameMatchingTests(unittest.TestCase):
    def test_exact_product_matches(self):
        score = sp.name_match_score(
            "AMD Ryzen 5 7600",
            "AMD Ryzen 5 7600 Desktop Processor In Stock")
        self.assertGreaterEqual(score, sp.NAME_MATCH_THRESHOLD)

    def test_sibling_model_never_matches(self):
        # 7600 vs 7700: model token missing -> hard zero.
        score = sp.name_match_score(
            "AMD Ryzen 5 7600",
            "AMD Ryzen 7 7700 Desktop Processor")
        self.assertEqual(score, 0.0)

    def test_motherboard_model_token(self):
        self.assertEqual(
            sp.name_match_score("MSI B650M Gaming Plus WiFi",
                                "Gigabyte B760M DS3H motherboard"),
            0.0)
        self.assertGreaterEqual(
            sp.name_match_score("MSI B650M Gaming Plus WiFi",
                                "MSI B650M Gaming Plus WiFi AM5 DDR5"),
            sp.NAME_MATCH_THRESHOLD)


class SanityGateTests(unittest.TestCase):
    def test_boundaries_inclusive(self):
        self.assertTrue(sp.sanity_gate(4000, 10000))    # exactly 40%
        self.assertTrue(sp.sanity_gate(16000, 10000))   # exactly 160%

    def test_outside_gate_rejected(self):
        self.assertFalse(sp.sanity_gate(3999, 10000))
        self.assertFalse(sp.sanity_gate(16001, 10000))
        self.assertFalse(sp.sanity_gate(500, 18000))    # accessory price

    def test_unknown_catalog_price_rejects(self):
        self.assertFalse(sp.sanity_gate(10000, 0))
        self.assertFalse(sp.sanity_gate(0, 10000))


class ParseSearchResultsTests(unittest.TestCase):
    def test_vedant_fixture_picks_7600_not_7700(self):
        result = sp.parse_search_results(VEDANT_FIXTURE, "AMD Ryzen 5 7600", 18000)
        self.assertIsNotNone(result)
        price, original, in_stock, score = result
        self.assertEqual(price, 17499)
        self.assertEqual(original, 22000)
        self.assertTrue(in_stock)
        self.assertGreaterEqual(score, sp.NAME_MATCH_THRESHOLD)

    def test_primeabgb_fixture_out_of_stock(self):
        result = sp.parse_search_results(
            PRIMEABGB_FIXTURE, "NVIDIA GeForce RTX 4060 8GB", 32000)
        self.assertIsNotNone(result)
        price, original, in_stock, _ = result
        self.assertEqual(price, 31750)
        self.assertEqual(original, 38000)
        self.assertFalse(in_stock)

    def test_no_match_returns_none(self):
        self.assertIsNone(
            sp.parse_search_results(VEDANT_FIXTURE, "Intel Core i5-12400F", 11500))

    def test_price_outside_gate_returns_none(self):
        # Catalog says 18000; a ₹3,000 listing is not this CPU.
        page = "<h4>AMD Ryzen 5 7600</h4><p>₹3,000</p>"
        self.assertIsNone(sp.parse_search_results(page, "AMD Ryzen 5 7600", 18000))


class BlockDetectionTests(unittest.TestCase):
    def test_403_and_429_block(self):
        self.assertTrue(sp.detect_block(403, ""))
        self.assertTrue(sp.detect_block(429, ""))

    def test_captcha_page_blocks(self):
        self.assertTrue(sp.detect_block(200, CAPTCHA_FIXTURE))

    def test_normal_page_passes(self):
        self.assertFalse(sp.detect_block(200, VEDANT_FIXTURE))


class RateLimiterTests(unittest.TestCase):
    def test_waits_between_requests(self):
        now = [100.0]
        sleeps = []

        def clock():
            return now[0]

        def sleep(seconds):
            sleeps.append(seconds)
            now[0] += seconds

        limiter = sp.RateLimiter(min_interval=2.5, clock=clock, sleep=sleep)
        limiter.wait()          # first request: no wait
        now[0] += 1.0          # 1s later
        limiter.wait()          # must wait the remaining 1.5s
        self.assertEqual(sleeps, [1.5])
        now[0] += 10.0
        limiter.wait()          # long gap: no wait
        self.assertEqual(sleeps, [1.5])


if __name__ == "__main__":
    unittest.main()
