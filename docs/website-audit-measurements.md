# Optional measured inputs for the website audit

Digital Growth can read one aggregate file from the existing **private audits R2 bucket**. This is an opt-in evidence input, not an API integration or a change to the website. The read-only key is `audits/_measurement-inputs/website/YYYY-MM.json`, where `YYYY-MM` is the last complete Europe/London calendar month. The file is not written, moved, or deleted by either audit, and must not be placed inside an audit session's temporary prefix. Do not put raw exports, visitor identifiers, query strings, credentials, or account/customer/order records into this file. Intended audiences should be allowed to see the supplied totals: validated aggregate metrics appear in the report and audit analysis.

Example shape only; use real totals for the exact dates and production property, not example numbers. Omit any missing metric or source.

~~~json
{
  "schemaVersion": "website-measurements/v1",
  "origin": "https://jonathan-harris.online",
  "period": {"month":"2026-01","start":"2026-01-01","end":"2026-01-31"},
  "sources": {
    "searchConsole": {"provider":"google-search-console","metrics":{"clicks":100,"impressions":5000}},
    "analytics": {"provider":"site-analytics","metrics":{"sessions":250,"conversionEvents":12}},
    "fieldCoreWebVitals": {"provider":"crux-field-export","metrics":{"lcpMsP75":2400,"inpMsP75":180,"clsP75":0.07}}
  }
}
~~~

Counts must be non-negative integers. Field data is origin-level 75th-percentile, not Lighthouse or lab data. If the provider's observation window is not the named window, omit that source rather than relabel it; don't average percentiles. Specify the same conversion-event definitions across months outside the export, and don't treat click-through paths or analytics events as proof of sales. These are supplied measurements, not independent API verification or causal attribution. KDP publication, pricing, sales, revenue and order data are outside this audit. A legacy sales source is ignored and never forwarded.

The Digital Growth stage publishes validated `measuredEvidence` in its report. Source statuses distinguish available, partial, missing, invalid, unavailable, and not configured. A real zero remains zero, but a missing metric must be left unscored. Optional data does not control crawl completion. The SEO/AEO/GEO crawl still audits technical and citation readiness, not observed answer-engine citations.
