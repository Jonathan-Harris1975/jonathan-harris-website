import argparse
import json
import os
import tempfile
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

from scripts.audits import seo_aeo_geo_forensic as audit


class SeoAeoGeoForensicWorkflowTests(unittest.TestCase):
  def test_derives_analysis_url_only_from_expected_callback_route(self):
    self.assertEqual(
      audit.derive_analysis_url("https://zeroth-kara-jonathanharris-3296ed37.koyeb.app/audits/seo-aeo-geo/callback"),
      "https://zeroth-kara-jonathanharris-3296ed37.koyeb.app/audits/seo-aeo-geo/analysis",
    )

  def test_rejects_non_matching_callback_route(self):
    self.assertIsNone(
      audit.derive_analysis_url("https://zeroth-kara-jonathanharris-3296ed37.koyeb.app/audits/mobile-ux/callback")
    )

  def test_override_is_respected_for_manual_dispatches(self):
    self.assertEqual(
      audit.derive_analysis_url(
        "https://zeroth-kara-jonathanharris-3296ed37.koyeb.app/audits/seo-aeo-geo/callback",
        "https://internal.example/audits/seo-aeo-geo/analysis/",
      ),
      "https://internal.example/audits/seo-aeo-geo/analysis",
    )

  def test_runtime_callback_config_uses_env_fallbacks(self):
    old_url = os.environ.get("APP_URL")
    old_token = os.environ.get("AI_SUITE_AUDIT_CALLBACK_TOKEN")
    try:
      os.environ["APP_URL"] = "https://zeroth-kara-jonathanharris-3296ed37.koyeb.app"
      os.environ["AI_SUITE_AUDIT_CALLBACK_TOKEN"] = "token-from-env"
      args = argparse.Namespace(callback_url=None, callback_token=None)
      audit.resolve_runtime_callback_config(args)
      self.assertEqual(args.callback_url, "https://zeroth-kara-jonathanharris-3296ed37.koyeb.app/audits/seo-aeo-geo/callback")
      self.assertEqual(args.callback_token, "token-from-env")
    finally:
      if old_url is None:
        os.environ.pop("APP_URL", None)
      else:
        os.environ["APP_URL"] = old_url
      if old_token is None:
        os.environ.pop("AI_SUITE_AUDIT_CALLBACK_TOKEN", None)
      else:
        os.environ["AI_SUITE_AUDIT_CALLBACK_TOKEN"] = old_token

  def test_callback_missing_reason_identifies_exact_field(self):
    self.assertEqual(audit.callback_config_missing_reason(None, "token"), "missing callback_url")
    self.assertEqual(audit.callback_config_missing_reason("https://example.com/callback", None), "missing callback_token")

  def test_safe_detail_masks_tokens(self):
    detail = audit._safe_detail("HTTP 500 Bearer secret-token sk-or-secret-value github_pat_secret")
    self.assertNotIn("secret-token", detail)
    self.assertNotIn("sk-or-secret-value", detail)
    self.assertNotIn("github_pat_secret", detail)
    self.assertIn("Bearer [masked]", detail)

  def test_extract_analysis_from_async_job_response(self):
    analysis = {"executiveSummary": {"overallVerdict": "ok"}}
    payload = {"job": {"result": {"analysis": analysis}}}
    self.assertEqual(audit._extract_analysis_payload(payload), analysis)

  def test_relative_status_url_uses_analysis_endpoint_origin(self):
    self.assertEqual(
      audit._resolve_status_url(
        "https://app.example.com/audits/seo-aeo-geo/analysis",
        "/audits/seo-aeo-geo/analysis/abc123",
      ),
      "https://app.example.com/audits/seo-aeo-geo/analysis/abc123",
    )

  def test_priority_page_serialisation_removes_runtime_only_objects(self):
    page = {
      "url": "https://jonathan-harris.online/",
      "status": 200,
      "pageType": "homepage",
      "coverageState": "Analysed",
      "meta": {
        "title": "Home",
        "metaDescription": "Description",
        "canonical": "https://jonathan-harris.online/",
        "h1": "Jonathan Harris",
        "og": {"og:title": "Home"},
        "schemaCount": 1,
      },
      "indexability": "Indexable",
      "wordCount": 500,
      "internalLinkCount": 12,
      "questionHeadings": [],
      "hasFaqSchema": False,
      "scores": {"technicalSeo": 90},
      "total": 90,
      "grade": "A",
      "riskFlag": "Low",
      "introText": "Intro text",
      "sources": {"repo", "workbook"},
      "soup": BeautifulSoup("<main><h2>Evidence</h2></main>", "html.parser"),
    }

    serialised = audit.serialise_page_for_analysis(page, is_priority=True)
    encoded = json.dumps({"priorityPages": [serialised]})

    self.assertIn('"priorityPages"', encoded)
    self.assertNotIn("soup", serialised)
    self.assertNotIn("sources", serialised)
    self.assertEqual(serialised["h2Headings"], ["Evidence"])

  def test_dynamic_feed_or_sitemap_route_is_not_workbook_only(self):
    self.assertFalse(audit.is_workbook_only_entry({"sources": {"workbook", "feed"}}))
    self.assertFalse(audit.is_workbook_only_entry({"sources": {"workbook", "sitemap"}}))
    self.assertFalse(audit.is_workbook_only_entry({"sources": {"workbook", "podcast-manifest"}}))
    self.assertTrue(audit.is_workbook_only_entry({"sources": {"workbook"}}))

  def test_source_mismatch_does_not_flag_feed_governed_podcast_routes(self):
    discovered = {
      "episode": {"path": "/podcast/episodes/example", "sources": {"workbook", "feed", "sitemap"}},
    }
    mismatches = audit.build_source_mismatches(discovered, [], type("Workbook", (), {})(), {})
    self.assertNotIn("SRC-005", {item["id"] for item in mismatches})

  def test_heading_detector_does_not_mistake_tag_count_for_truncation(self):
    self.assertIsNone(audit.ebook_heading_slice_limit("tags = book.get('tags', [])[:5]"))
    self.assertEqual(audit.ebook_heading_slice_limit("heading = heading[:70]"), 70)

  def test_generated_governance_and_noindex_utility_are_not_missing_workbook_routes(self):
    found = {
      "bundle": {"path": "/bundles/example", "sources": {"repo", "dynamic-route-manifest"}},
      "entry": {"path": "/example", "sources": {"repo", "repo-sitemap"}},
      "thanks": {"path": "/contact/thanks", "sources": {"repo"}},
      "missing": {"path": "/ungoverned", "sources": {"repo", "live-sitemap"}},
    }
    pages = [{"path": "/contact/thanks", "status": 200, "indexability": "noindex"}]
    mismatches = audit.build_source_mismatches(found, pages, type("Workbook", (), {})(), {})
    evidence = next(row["evidence"] for row in mismatches if row["id"] == "SRC-006")
    self.assertIn("1 ungoverned repository URLs", evidence)
    self.assertIn("/ungoverned", evidence)
    self.assertNotIn("/contact/thanks", evidence)

  def test_alias_coverage_separates_verified_target_rate_limit_and_missing_target(self):
    base = "https://example.test"
    def url(path):
      return base + path
    pages = [
      {"url": url("/podcast/episodes/current/"), "coverageState": "Fully analysed"},
      {"url": url("/podcast/old"), "pageType": "podcast episode", "finalUrl": url("/podcast/episodes/current/"),
       "coverageState": "Excluded as redirected/canonicalised", "status": 200},
      {"url": url("/podcast/broken"), "pageType": "podcast episode", "finalUrl": url("/podcast/episodes/unknown/"),
       "coverageState": "Excluded as redirected/canonicalised", "status": 404},
      {"url": url("/ebooks/book/buy-now"), "pageType": "book buy-now path",
       "coverageState": "Excluded as redirected to external destination", "status": 429},
    ]
    result = audit.redirect_coverage_evidence(pages, base)
    self.assertEqual(result["podcastAliasesWithAnalysedTarget"], 1)
    self.assertEqual(result["podcastAliasesWithoutAnalysedTarget"], 1)
    self.assertEqual(result["bookPurchaseRedirectsObserved"], 1)
    self.assertEqual(result["bookPurchaseDestinationsUnverified"], 1)
    self.assertEqual(result["bookPurchaseDestinationsHttpFailure"], 0)

  def test_shared_json_writer_serialises_sets_deterministically(self):
    with tempfile.TemporaryDirectory() as tmp:
      path = audit.write_json(Path(tmp) / "report.json", {"sources": {"workbook", "repo"}})
      payload = json.loads(path.read_text(encoding="utf-8"))
      self.assertEqual(payload["sources"], ["repo", "workbook"])


if __name__ == "__main__":
  unittest.main()
