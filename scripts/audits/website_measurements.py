"""Validate optional, aggregate-only website audit evidence from the private audits bucket."""

from datetime import date, datetime, timedelta
import json
import math
from zoneinfo import ZoneInfo


MAX_BYTES = 16 * 1024
ORIGIN = "https://jonathan-harris.online"
SCHEMA = "website-measurements/v1"
# None is a missing metric; zero is a valid measured count, never a substitute
# for missing data. Field data is explicitly a report of the 75th percentile.
METRICS = {
  "searchConsole": ("google-search-console", {"clicks": (int, 10**12), "impressions": (int, 10**12)}),
  "analytics": ("site-analytics", {"sessions": (int, 10**12), "conversionEvents": (int, 10**12)}),
  "fieldCoreWebVitals": ("crux-field-export", {"lcpMsP75": (float, 120000), "inpMsP75": (float, 120000), "clsP75": (float, 100)}),
}


def measurement_period(now=None):
  local = (now or datetime.now(ZoneInfo("Europe/London"))).astimezone(ZoneInfo("Europe/London"))
  end = date(local.year, local.month, 1) - timedelta(days=1)
  return {"month": end.strftime("%Y-%m"), "start": end.replace(day=1).isoformat(), "end": end.isoformat()}


def _empty(period, status):
  return {"schemaVersion": "website-measurement-evidence/v1", "period": period, "origin": ORIGIN, "sources": {kind: {"status": status} for kind in METRICS},
          "generativeCitations": {"status": "not_measured", "assessment": "citation_readiness_only"}}


def _validate(payload, period):
  if (not isinstance(payload, dict) or set(payload) != {"schemaVersion", "origin", "period", "sources"}
      or payload["schemaVersion"] != SCHEMA or payload["origin"] != ORIGIN or payload["period"] != period
      or not isinstance(payload["sources"], dict) or set(payload["sources"]) - (METRICS.keys() | {"sales"})):
    return _empty(period, "invalid")
  result = _empty(period, "missing")
  for kind, value in payload["sources"].items():
    if kind == "sales":
      continue  # Legacy input is deliberately excluded from website evidence.
    provider, limits = METRICS[kind]
    metrics = value.get("metrics") if isinstance(value, dict) else None
    valid = (isinstance(value, dict) and set(value) == {"provider", "metrics"} and value["provider"] == provider
             and isinstance(metrics, dict) and bool(metrics) and not (set(metrics) - limits.keys()))
    if valid:
      for key, raw in metrics.items():
        kind_type, maximum = limits[key]
        if type(raw) not in ({int} if kind_type is int else {int, float}) or not 0 <= raw <= maximum or not math.isfinite(raw):
          valid = False
          break
    if valid and kind == "searchConsole" and "clicks" in metrics and "impressions" in metrics:
      valid = metrics["clicks"] <= metrics["impressions"]
    if valid:
      result["sources"][kind] = {"status": "available" if metrics.keys() == limits.keys() else "partial",
                                 "provider": provider, "metrics": metrics}
    else:
      result["sources"][kind] = {"status": "invalid"}
  return result


def _strict_object(pairs):
  result = {}
  for key, value in pairs:
    if key in result:
      raise ValueError("duplicate JSON key")
    result[key] = value
  return result


def load_website_measurements(client_factory, bucket, base_url, *, now=None):
  period = measurement_period(now)
  if base_url.rstrip("/") != ORIGIN or not bucket:
    return _empty(period, "not_configured")
  key = f"audits/_measurement-inputs/website/{period['month']}.json"
  try:
    response = client_factory().get_object(Bucket=bucket, Key=key)
    body = response["Body"]
    try:
      raw = b"" if response.get("ContentLength", 0) > MAX_BYTES else body.read(MAX_BYTES + 1)
    finally:
      body.close()
  except Exception as error:
    detail = getattr(error, "response", {})
    code = detail.get("Error", {}).get("Code") if isinstance(detail, dict) else None
    # Do not log provider errors or raw input. Optional measurement evidence
    # cannot make a successful crawl fail, or silently claim measured results.
    return _empty(period, "missing" if code in {"NoSuchKey", "NotFound", "404"} else "unavailable")
  if not raw or len(raw) > MAX_BYTES:
    return _empty(period, "invalid")
  try:
    return _validate(json.loads(raw, object_pairs_hook=_strict_object), period)
  except (ValueError, RecursionError):
    return _empty(period, "invalid")


def legacy_measurement_flags(evidence):
  sources = evidence["sources"]
  return {name: sources[kind]["status"] == "available" for name, kind in (
    ("analyticsExportSupplied", "analytics"),
    ("searchConsoleExportSupplied", "searchConsole"), ("fieldCwvExportSupplied", "fieldCoreWebVitals"))}


def measurement_limitations(evidence):
  messages = [f"{kind}: {source['status']}; unavailable measurements remain unverified, not zero."
              for kind, source in evidence["sources"].items() if source["status"] != "available"]
  messages.append("GEO assesses citation readiness only; actual generative-engine citations are not measured.")
  return messages
