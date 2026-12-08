import io
import json
from datetime import datetime, timezone
import unittest

from scripts.audits import website_measurements as evidence


NOW = datetime(2026, 2, 1, 12, tzinfo=timezone.utc)
PERIOD = {"month": "2026-01", "start": "2026-01-01", "end": "2026-01-31"}


class Missing(Exception):
  response = {"Error": {"Code": "NoSuchKey"}}


class Client:
  def __init__(self, data):
    self.data = data
    self.calls = []

  def get_object(self, **kwargs):
    self.calls.append(kwargs)
    if isinstance(self.data, Exception):
      raise self.data
    return {"Body": io.BytesIO(self.data), "ContentLength": len(self.data)}


class WebsiteMeasurementsTests(unittest.TestCase):
  def run_input(self, payload):
    if isinstance(payload, dict):
      payload = json.dumps(payload).encode()
    client = Client(payload)
    value = evidence.load_website_measurements(lambda: client, "audits", evidence.ORIGIN, now=NOW)
    self.assertEqual(client.calls, [{"Bucket": "audits", "Key": "audits/_measurement-inputs/website/2026-01.json"}])
    return value

  def doc(self, sources):
    return {"schemaVersion": evidence.SCHEMA, "origin": evidence.ORIGIN, "period": PERIOD, "sources": sources}

  def test_availability_zero_partial_and_unmeasured_citations_remain_distinct(self):
    value = self.run_input(self.doc({
      "searchConsole": {"provider": "google-search-console", "metrics": {"clicks": 0, "impressions": 42}},
      "analytics": {"provider": "site-analytics", "metrics": {"sessions": 42}},
      "fieldCoreWebVitals": {"provider": "crux-field-export", "metrics": {"lcpMsP75": 900, "inpMsP75": 120, "clsP75": .02}},
    }))
    self.assertEqual(value["sources"]["searchConsole"]["metrics"]["clicks"], 0)
    self.assertEqual(value["sources"]["analytics"]["status"], "partial")
    self.assertNotIn("sales", value["sources"])
    self.assertNotIn("salesDataSupplied", evidence.legacy_measurement_flags(value))
    self.assertEqual(value["sources"]["fieldCoreWebVitals"]["status"], "available")
    self.assertEqual(value["generativeCitations"]["status"], "not_measured")
    self.assertFalse(evidence.legacy_measurement_flags(value)["analyticsExportSupplied"])

  def test_bad_provider_scope_dates_and_untrusted_data_are_not_forwarded(self):
    invalid = self.doc({
      "searchConsole": {"provider": "google-search-console", "metrics": {"clicks": 30, "impressions": 12}},
      "analytics": {"provider": "untrusted", "metrics": {"sessions": 100}},
      "sales": {"provider": "sales-export", "metrics": {"orders": True}},
      "fieldCoreWebVitals": {"provider": "crux-field-export", "metrics": {"clsP75": float("nan")}},
    })
    self.assertTrue(all(row == {"status": "invalid"} for row in self.run_input(invalid)["sources"].values()))
    for malformed in [{**self.doc({}), "origin": "https://another.example"},
                      {**self.doc({}), "period": {**PERIOD, "start": "2025-01-01"}},
                      self.doc({"rawRows": [{"private": "must not be forwarded"}]})]:
      self.assertTrue(all(row == {"status": "invalid"} for row in self.run_input(malformed)["sources"].values()))

  def test_legacy_sales_input_is_not_forwarded_or_scored(self):
    value = self.run_input(self.doc({
      "sales": {"provider": "sales-export", "metrics": {"orders": 123}},
      "analytics": {"provider": "site-analytics", "metrics": {"sessions": 42, "conversionEvents": 1}},
    }))
    self.assertNotIn("sales", value["sources"])
    self.assertEqual(value["sources"]["analytics"]["status"], "available")

  def test_missing_invalid_unavailable_and_nonproduction(self):
    for data, expected in [(Missing(), "missing"), (OSError(), "unavailable"), (b"{" * 17000, "invalid"),
                           (b'{"origin":"a","origin":"b"}', "invalid")]:
      self.assertTrue(all(row == {"status": expected} for row in self.run_input(data)["sources"].values()))
    value = evidence.load_website_measurements(lambda: self.fail("R2 accessed for nonproduction"), "audits", "https://example.test", now=NOW)
    self.assertTrue(all(row == {"status": "not_configured"} for row in value["sources"].values()))

  def test_london_month_boundary_in_summer_and_january_rollover(self):
    self.assertEqual(evidence.measurement_period(datetime(2026, 7, 31, 23, 5, tzinfo=timezone.utc))["month"], "2026-07")
    self.assertEqual(evidence.measurement_period(datetime(2027, 1, 1, 0, 0, tzinfo=timezone.utc))["month"], "2026-12")


if __name__ == "__main__":
  unittest.main()
