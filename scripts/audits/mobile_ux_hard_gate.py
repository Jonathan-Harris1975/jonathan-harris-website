#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import traceback
import time
from collections import Counter
from html import escape
from pathlib import Path
from statistics import mean
from typing import Any
from urllib.parse import urljoin

CURRENT_FILE = Path(__file__).resolve()
REPO_ROOT = CURRENT_FILE.parents[2]
if str(REPO_ROOT) not in sys.path:
  sys.path.insert(0, str(REPO_ROOT))

from scripts.audits.common import (
  DEFAULT_EXCLUDES,
  REPO_ROOT,
  WorkbookInfo,
  build_r2_client,
  ensure_dir,
  extract_meta,
  fetch_html,
  find_workbook,
  html_report_shell,
  load_workbook_info,
  normalise_route,
  parse_html,
  post_callback,
  repo_html_routes,
  route_to_url,
  should_exclude,
  upload_directory_to_r2,
  utc_now,
  validate_public_json_artifacts,
  write_json,
  write_text,
)

HARD_GATE_MESSAGE = (
  "MOBILE UX HARD GATE FAILED - RENDERED BROWSER AUTOMATION AND SCREENSHOT CAPTURE ARE REQUIRED FOR THIS AUDIT. "
  "HALTING BEFORE SCORING OR VERDICT."
)
STORAGE_GATE_MESSAGE = (
  "MOBILE UX AUDIT STORAGE GATE FAILED - AUDIT ARTEFACT STORAGE OR CALLBACK PUBLICATION FAILED. "
  "HALTING BEFORE SCORING OR VERDICT."
)
STAGE_3_INCOMPLETE_MESSAGE = "STAGE 3 INCOMPLETE - REQUIRED MOBILE UX EXECUTION NOT FINISHED - HALTING BEFORE REPORT."
MANDATORY_COMPLETION_ARTEFACTS = [
  "report.html",
  "report.json",
  "summary.json",
  "coverage.json",
  "execution.json",
  "evidence.json",
  "preflight.json",
  "screenshot-manifest.json",
  "focused-page-appendix.json",
  "repository-issue-appendix.json",
  "mandatory-mobile-scorecard.json",
  "responsive-fix-appendix.json",
  "accessibility-appendix.json",
]
LIVE_404_ROUTE = "/__mobile-ux-live-404__"
VIEWPORTS = [320, 375, 390, 414, 768, 1024, 1280, 1440]
DEFAULT_MAX_RUNTIME_SECONDS = int(os.environ.get("MOBILE_UX_MAX_RUNTIME_SECONDS", "2400"))
MAX_WORKBOOK_FOCUS_ROUTES = int(os.environ.get("MOBILE_UX_MAX_WORKBOOK_FOCUS_ROUTES", "8"))
MAX_WORKBOOK_FOCUS_ROUTES_PER_FAMILY = int(os.environ.get("MOBILE_UX_MAX_WORKBOOK_FOCUS_ROUTES_PER_FAMILY", "2"))
CALLBACK_MARKER_FILENAME = ".mobile-ux-callback-posted.json"
NAV_TOGGLE = ".jh-hamburger"
MOBILE_NAV = "#jh-mobile-nav"
MOBILE_NAV_BREAKPOINT = 1100
PRIMARY_CTA_SELECTORS = [
  "main .hero a.button[href]",
  "main a.button[href='/book-finder/']",
  "main a.button[href^='/ebooks/']:not([href$='/buy-now'])",
  "main a[href^='/ebooks/']",
  "main a[href^='/newsletter']",
  "main a[href^='/contact']",
  "main a[href*='amazon.']",
  "main button[type='submit']",
  "main input[type='submit']",
  ".jh-mobile-nav__cta",
  ".jh-topnav__cta",
]
INTERACTIVE_SELECTORS = "a, button, input, textarea, select, summary, [role='button'], [tabindex='0']"
TEXT_SELECTORS = "p, li, h1, h2, h3, h4, label, a, button, small, figcaption"
CRITICAL_ROUTES = {"/", "/ebooks", "/newsletter", "/contact", "/compare", LIVE_404_ROUTE}
PASS_SCREENSHOT_ROUTES = {"/", "/ebooks", "/newsletter", "/contact", "/compare", LIVE_404_ROUTE}

SEVERITY_ORDER = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
CHECK_GROUP_TITLES = {
  "viewportCorrectness": "Shared viewport metadata/runtime viewport defect",
  "responsiveCoverage": "Shared responsive coverage defect",
  "overflow": "Shared horizontal overflow defect",
  "hamburgerNavigation": "Shared mobile navigation/hamburger behaviour defect",
  "touchTargetUsability": "Shared touch-target usability defect",
  "dynamicResizeReflow": "Shared dynamic resize/reflow defect",
  "ctaContinuity": "Shared CTA continuity defect",
  "typographyReadability": "Shared typography/readability defect",
  "formUsability": "Shared form usability defect",
  "imageResponsiveness": "Shared image responsiveness defect",
  "tableComparisonHandling": "Shared table/comparison handling defect",
  "live404Verification": "Live rendered 404 shell defect",
  "accessibilityCompliance": "Accessibility and WCAG AA usability defect",
}
CHECK_TO_TECHNICAL_AREA = {
  "viewportCorrectness": "HTML head / shared partial",
  "responsiveCoverage": "CSS responsive rules",
  "overflow": "CSS layout / component sizing",
  "hamburgerNavigation": "Header navigation JavaScript and CSS",
  "touchTargetUsability": "CSS controls and interactive spacing",
  "dynamicResizeReflow": "Responsive CSS and navigation state reset",
  "ctaContinuity": "CTA markup, routing and overlay behaviour",
  "typographyReadability": "Responsive typography CSS",
  "formUsability": "Form markup and CSS",
  "imageResponsiveness": "Image/CSS asset responsiveness",
  "tableComparisonHandling": "Comparison/table layout CSS",
  "live404Verification": "404 route shell and shared layout",
  "accessibilityCompliance": "Accessible names, alt text, labels, headings, keyboard/focus contract",
}

EXECUTIVE_THEME_LIMIT = 12
TECHNICAL_GROUP_PREVIEW_LIMIT = 24
RESPONSIVE_FIX_PREVIEW_LIMIT = 24
EXECUTIVE_THEME_DEFINITIONS = {
  "navigation": {
    "title": "Shared mobile navigation and menu reliability",
    "checks": {"hamburgerNavigation", "dynamicResizeReflow"},
    "programme": "Stabilise the shared header, hamburger button, mobile drawer, overlay, focus state, and resize reset behaviour across every route family.",
  },
  "conversion": {
    "title": "Conversion journey and CTA continuity",
    "checks": {"ctaContinuity", "touchTargetUsability", "formUsability"},
    "programme": "Protect the primary conversion path by keeping CTAs visible, tappable, correctly routed, and usable in every mobile layout state.",
  },
  "accessibility": {
    "title": "Accessibility and inclusive mobile operation",
    "checks": {"accessibilityCompliance"},
    "programme": "Remove WCAG AA blockers such as missing accessible names, weak form labelling, missing alt text, heading jumps, generic link text, and keyboard/focus ambiguity.",
  },
  "layout": {
    "title": "Responsive layout, overflow, and breakpoint control",
    "checks": {"overflow", "responsiveCoverage", "viewportCorrectness"},
    "programme": "Remove fixed-width and breakpoint defects by tightening shared CSS, grid constraints, max-width rules, and viewport metadata/runtime behaviour.",
  },
  "readability": {
    "title": "Mobile readability and content density",
    "checks": {"typographyReadability"},
    "programme": "Rebalance responsive type scale, line length, spacing, and wrapping so the pages read cleanly at mobile and tablet widths.",
  },
  "media": {
    "title": "Image, artwork, and visual asset responsiveness",
    "checks": {"imageResponsiveness"},
    "programme": "Constrain images, book covers, artwork, logos, and embedded media so they scale without clipping, distortion, or layout breakage.",
  },
  "tables": {
    "title": "Tables, comparisons, and wide-content handling",
    "checks": {"tableComparisonHandling"},
    "programme": "Give comparison/table content a deliberate mobile pattern: scroll container, stacked cards, or wrapped rows rather than clipped wide content.",
  },
  "routing": {
    "title": "Live route shell and error-state resilience",
    "checks": {"live404Verification"},
    "programme": "Make the rendered 404 shell and destination states behave like governed product pages, with working layout, navigation, and CTA recovery paths.",
  },
}
CHECK_TO_EXECUTIVE_THEME = {
  check: key
  for key, definition in EXECUTIVE_THEME_DEFINITIONS.items()
  for check in definition["checks"]
}
NOT_ASSESSED_STATUS = "NOT ASSESSED"
EVIDENCE_CAPTURED_STATUS = "EVIDENCE CAPTURED"


class HardGateCapabilityError(RuntimeError):
  """Raised when rendered browser automation, screenshots, or mobile emulation cannot be proven."""

  def __init__(self, message: str, blocks: list[dict[str, str]] | None = None):
    super().__init__(message)
    self.blocks = blocks or []


def parse_args() -> argparse.Namespace:
  parser = argparse.ArgumentParser(description="Run the rendered mobile UX hard-gate audit")
  parser.add_argument("--base-url", required=True)
  parser.add_argument("--session-id", required=True)
  parser.add_argument("--report-prefix", required=True)
  parser.add_argument("--callback-url")
  parser.add_argument("--callback-token")
  parser.add_argument("--analysis-url", default="", help="Accepted for workflow compatibility; mobile UX reporting is deterministic")
  parser.add_argument("--output-dir", default="artifacts/mobile-ux")
  parser.add_argument("--exclude-prefixes", default=",".join(DEFAULT_EXCLUDES))
  parser.add_argument("--audit-bucket", default="")
  parser.add_argument("--audit-public-base-url", default="")
  parser.add_argument(
    "--max-runtime-seconds",
    type=int,
    default=DEFAULT_MAX_RUNTIME_SECONDS,
    help="Maximum Stage 3 rendered execution runtime before returning a controlled incomplete result",
  )
  args = parser.parse_args()
  resolve_runtime_callback_config(args)
  if args.audit_bucket:
    os.environ["R2_BUCKET_AUDITS"] = args.audit_bucket.strip()
  if args.audit_public_base_url:
    os.environ["R2_PUBLIC_BASE_URL_AUDITS"] = args.audit_public_base_url.strip().rstrip("/")
  return args


def first_env(*names: str) -> str | None:
  for name in names:
    value = os.environ.get(name)
    if value and str(value).strip():
      return str(value).strip()
  return None


def normalise_callback_base(value: str | None) -> str | None:
  if not value:
    return None
  value = str(value).strip().rstrip("/")
  if value.endswith("/audits/mobile-ux/callback"):
    return value
  if value.endswith("/audits/mobile-ux"):
    return f"{value}/callback"
  if value.endswith("/audits"):
    return f"{value}/mobile-ux/callback"
  return f"{value}/audits/mobile-ux/callback"


def resolve_runtime_callback_config(args: argparse.Namespace) -> argparse.Namespace:
  if not getattr(args, "callback_url", None):
    args.callback_url = first_env("AI_SUITE_AUDIT_CALLBACK_URL") or normalise_callback_base(first_env("AUDIT_CALLBACK_BASE_URL", "APP_URL"))
  if args.callback_url:
    args.callback_url = args.callback_url.rstrip("/")
  if not getattr(args, "callback_token", None):
    args.callback_token = first_env("AUDIT_CALLBACK_TOKEN", "AI_SUITE_AUDIT_CALLBACK_TOKEN")
  return args


def callback_config_missing_reason(callback_url: str | None, callback_token: str | None) -> str | None:
  missing = []
  if not callback_url:
    missing.append("callback_url")
  if not callback_token:
    missing.append("callback_token")
  return f"missing {', '.join(missing)}" if missing else None


def try_load_playwright() -> tuple[Any | None, Any | None, str | None]:
  try:
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    from playwright.sync_api import sync_playwright
    return sync_playwright, PlaywrightTimeoutError, None
  except Exception as exc:  # pragma: no cover - depends on runner packages
    return None, None, str(exc)


def missing_r2_upload_config() -> list[str]:
  required = [
    "R2_ENDPOINT",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "R2_BUCKET_AUDITS",
    "R2_PUBLIC_BASE_URL_AUDITS",
  ]
  return [name for name in required if not os.environ.get(name, "").strip()]


def r2_upload_configured() -> bool:
  return not missing_r2_upload_config()


def make_public_url(relative_path: str) -> str | None:
  public_base = os.environ.get("R2_PUBLIC_BASE_URL_AUDITS", "").strip().rstrip("/")
  if not public_base:
    return None
  key = f"{os.environ.get('CURRENT_REPORT_PREFIX', '').strip().rstrip('/')}/{relative_path.strip('/')}".strip("/")
  if not key:
    return None
  return f"{public_base}/{key}"


def upload_artifacts_if_configured(report_prefix: str, output_dir: Path, *, require: bool = False) -> dict[str, str]:
  missing = missing_r2_upload_config()
  if missing:
    if require:
      raise RuntimeError(f"R2 audit upload configuration is incomplete: missing {', '.join(missing)}")
    return {}
  client = build_r2_client()
  return upload_directory_to_r2(
    client,
    os.environ["R2_BUCKET_AUDITS"],
    report_prefix,
    output_dir,
    os.environ["R2_PUBLIC_BASE_URL_AUDITS"],
  )


def callback_marker_path(output_dir: Path) -> Path:
  return output_dir / CALLBACK_MARKER_FILENAME


def write_callback_marker(output_dir: Path, payload: dict[str, Any], *, workflow_failure: bool = False) -> None:
  marker_payload = {
    "postedAt": utc_now(),
    "auditType": payload.get("auditType", "mobile-ux"),
    "sessionId": payload.get("sessionId"),
    "status": payload.get("status"),
    "message": payload.get("message"),
    "reportPrefix": payload.get("reportPrefix"),
    "workflowFailure": bool(workflow_failure),
    "hasReportUrl": bool(payload.get("reportUrl")),
    "hasReportJsonUrl": bool(payload.get("reportJsonUrl")),
    "storageUploadError": payload.get("storageUploadError"),
  }
  write_json(callback_marker_path(output_dir), marker_payload)


def post_mobile_callback(args: argparse.Namespace, output_dir: Path, payload: dict[str, Any], *, workflow_failure: bool = False) -> None:
  if not getattr(args, "callback_url", None):
    print(f"[mobile-ux] callback not configured; status={payload.get('status')}", flush=True)
    return
  post_callback(args.callback_url, args.callback_token, {k: v for k, v in payload.items() if v is not None})
  write_callback_marker(output_dir, payload, workflow_failure=workflow_failure)
  print(f"[mobile-ux] callback posted status={payload.get('status')} workflowFailure={bool(workflow_failure)}", flush=True)


def screenshot_ref(relative_path: str) -> dict[str, str | None]:
  return {"relativePath": relative_path, "publicUrl": make_public_url(relative_path)}


def screenshot_name(route: str, width: int, label: str) -> str:
  route_for_name = "live-404" if route == LIVE_404_ROUTE else route
  cleaned = route_for_name.strip("/").replace("/", "-") or "home"
  cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", cleaned)
  return f"{cleaned}-{width}-{label}.png"


def first_visible_locator(page: Any, selectors: list[str]) -> Any | None:
  for selector in selectors:
    locator = page.locator(selector)
    try:
      if locator.count() and locator.first.is_visible():
        return locator.first
    except Exception:
      continue
  return None


def read_text_preview(path: Path, limit: int = 500) -> str:
  try:
    return path.read_text(encoding="utf-8", errors="replace")[:limit]
  except FileNotFoundError:
    return "FILE NOT FOUND"


def repo_file_count(repo_root: Path) -> int:
  return sum(1 for item in repo_root.rglob("*") if item.is_file() and ".git" not in item.parts)


def find_public_partials(repo_root: Path) -> list[str]:
  keywords = re.compile(r"(head|template|layout|header|footer|nav|navigation)", re.I)
  candidates = []
  for file_path in repo_root.rglob("*.html"):
    relative = file_path.relative_to(repo_root).as_posix()
    if keywords.search(relative) or relative.startswith("assets/partials/"):
      candidates.append(relative)
  return sorted(set(candidates))[:120]


def find_ui_js_files(repo_root: Path) -> list[str]:
  keywords = re.compile(r"(nav|hamburger|resize|accordion|drawer|tab|modal|table|form|responsive|jotform|compare|contact|newsletter|glossary|site-ui)", re.I)
  files = []
  for file_path in (repo_root / "assets/js").glob("*.js"):
    relative = file_path.relative_to(repo_root).as_posix()
    text = read_text_preview(file_path, 5000)
    if keywords.search(relative) or keywords.search(text):
      files.append(relative)
  return sorted(set(files))


def viewport_inventory(repo_root: Path) -> list[dict[str, str]]:
  inventory = []
  paths = list(repo_root.glob("assets/partials/*.html")) + list(repo_root.glob("*.html")) + list(repo_root.glob("*/index.html"))
  for file_path in sorted(set(paths))[:160]:
    relative = file_path.relative_to(repo_root).as_posix()
    text = read_text_preview(file_path, 4000)
    match = re.search(r"<meta[^>]+name=[\"']viewport[\"'][^>]*>", text, re.I)
    inventory.append({"path": relative, "viewportTag": match.group(0) if match else f"NO VIEWPORT META FOUND IN {relative}"})
  return inventory


def css_rule_inventory(site_css: str) -> dict[str, Any]:
  lines = site_css.splitlines()
  fixed_width_risks = []
  responsive_rules = []
  selectors = ("image", "img", "table", "card", "grid", "flex", "form", "button", "nav", "drawer", "font", "input")
  for number, line in enumerate(lines, start=1):
    stripped = line.strip()
    if re.search(r"(?:^|[;\s])(width|min-width)\s*:\s*(?:[4-9]\d{2,}|\d{3,})px", stripped):
      fixed_width_risks.append({"line": number, "rule": stripped[:220]})
    if any(token in stripped.lower() for token in selectors):
      responsive_rules.append({"line": number, "rule": stripped[:220]})
  return {
    "fixedWidthMinWidthRisks": fixed_width_risks[:80],
    "responsiveRuleInventory": responsive_rules[:160],
  }


def nav_logic_inventory(repo_root: Path) -> dict[str, Any]:
  file_path = repo_root / "assets/js/site-ui.min.js"
  text = read_text_preview(file_path, 12000)
  probes = {
    "hamburgerOpenLogic": ["aria-expanded", "hidden", "jh-hamburger"],
    "hamburgerCloseLogic": ["Escape", "click", "hidden"],
    "escapeToCloseLogic": ["Escape"],
    "resizeOrientationLogic": ["resize", "orientationchange", "matchMedia"],
    "breakpointCloseResetLogic": ["innerWidth", "matchMedia", "1024"],
    "bodyScrollLockLogic": ["overflow", "scroll", "body"],
    "focusManagementLogic": ["focus", "activeElement", "tabindex"],
  }
  result = {}
  for name, needles in probes.items():
    hits = []
    for needle in needles:
      index = text.find(needle)
      if index >= 0:
        hits.append(text[max(0, index - 90): index + 180])
    result[name] = hits or ["No explicit match found in assets/js/site-ui.min.js"]
  return result


def inspect_touch_targets(page: Any) -> tuple[str, list[dict[str, Any]]]:
  targets = page.locator(INTERACTIVE_SELECTORS)
  count = min(targets.count(), 30)
  failures = []
  viewport = page.viewport_size or {}
  viewport_width = float(viewport.get("width") or 0)
  viewport_height = float(viewport.get("height") or 0)
  for index in range(count):
    item = targets.nth(index)
    try:
      if not item.is_visible():
        continue
      box = item.bounding_box()
      if not box:
        continue
      # Playwright considers off-canvas controls (for example the unfocused
      # skip link) visible when they still have a non-zero box. Touch-target
      # checks should measure controls a user can actually reach in the
      # current viewport, not accessibility controls parked off screen.
      if viewport_width and viewport_height:
        if (
          box["x"] + box["width"] <= 0
          or box["y"] + box["height"] <= 0
          or box["x"] >= viewport_width
          or box["y"] >= viewport_height
        ):
          continue
      if box["width"] < 44 or box["height"] < 44:
        failures.append({
          "selector": item.evaluate("el => el.tagName.toLowerCase() + (el.className ? '.' + String(el.className).trim().replace(/\\s+/g,'.') : '')"),
          "width": round(box["width"], 1),
          "height": round(box["height"], 1),
        })
    except Exception:
      continue
  return ("PASS" if not failures else "FAIL", failures)


def inspect_readability(page: Any) -> tuple[str, list[dict[str, Any]]]:
  result = page.evaluate(
    """
    (selector) => {
      const items = Array.from(document.querySelectorAll(selector)).slice(0, 80);
      const issues = [];
      for (const el of items) {
        const style = window.getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        const hidden = el.hidden || el.getAttribute('aria-hidden') === 'true'
          || style.display === 'none' || style.visibility === 'hidden'
          || parseFloat(style.opacity || '1') === 0
          || rect.width <= 0 || rect.height <= 0
          || rect.bottom < 0 || rect.top > window.innerHeight;
        if (hidden) continue;
        const fontSize = parseFloat(style.fontSize || '0');
        const clipped = el.scrollHeight - el.clientHeight > 6 && ['hidden', 'clip'].includes(style.overflowY || style.overflow);
        const overlapRisk = rect.width > window.innerWidth + 2;
        if (fontSize && fontSize < 14) {
          issues.push({ type: 'font-size', text: (el.textContent || '').trim().slice(0, 60), fontSize });
        }
        if (clipped || overlapRisk) {
          issues.push({ type: clipped ? 'clipped' : 'overlap-width', text: (el.textContent || '').trim().slice(0, 60), fontSize });
        }
      }
      return issues;
    }
    """,
    TEXT_SELECTORS,
  )
  return ("PASS" if not result else "FAIL", result)


def inspect_form_usability(page: Any) -> tuple[str, list[dict[str, Any]] | str]:
  forms = page.locator("form, input, textarea, select, iframe[src*='jotform']")
  if forms.count() == 0:
    return "N/A", "No form fields detected"
  issues = page.evaluate(
    """
    () => {
      const fields = Array.from(document.querySelectorAll('input, textarea, select')).filter((el) => {
        const style = window.getComputedStyle(el);
        return style.display !== 'none' && style.visibility !== 'hidden';
      });
      return fields
        .map((el) => ({
          tag: el.tagName.toLowerCase(),
          name: el.getAttribute('name') || '',
          fontSize: parseFloat(window.getComputedStyle(el).fontSize || '0'),
          label: el.getAttribute('aria-label') || el.getAttribute('placeholder') || ''
        }))
        .filter((item) => item.fontSize > 0 && item.fontSize < 16);
    }
    """
  )
  return ("PASS" if not issues else "FAIL", issues)


def inspect_accessibility(page: Any) -> tuple[str, dict[str, Any]]:
  details = page.evaluate(
    r"""
    () => {
      const visible = (el) => {
        const style = window.getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
      };
      const text = (el) => (el?.textContent || '').replace(/\s+/g, ' ').trim();
      const accessibleName = (el) => (
        (el.getAttribute('aria-labelledby') || '').split(/\s+/).map(id => text(document.getElementById(id))).join(' ').trim() ||
        el.getAttribute('aria-label') ||
        Array.from(el.labels || []).map(text).filter(Boolean).join(' ') ||
        el.getAttribute('title') ||
        el.getAttribute('alt') ||
        text(el)
      ).replace(/\s+/g, ' ').trim();

      const issues = [];
      const lang = document.documentElement.getAttribute('lang') || '';
      if (!lang) issues.push({ type: 'language', wcag: '3.1.1', selector: 'html', message: 'Page language attribute is missing.' });
      if (!document.title || document.title.trim().length < 8) issues.push({ type: 'title', wcag: '2.4.2', selector: 'title', message: 'Page title is missing or too thin.' });

      for (const img of Array.from(document.images).slice(0, 80)) {
        if (!visible(img)) continue;
        if (img.getAttribute('aria-hidden') === 'true' || img.getAttribute('role') === 'presentation') continue;
        if (!img.hasAttribute('alt')) {
          issues.push({ type: 'image-alt', wcag: '1.1.1', selector: img.id ? `#${img.id}` : 'img', message: 'Visible image is missing alt text.' });
        }
      }

      for (const el of Array.from(document.querySelectorAll('button, a[href], [role="button"], input, textarea, select')).slice(0, 120)) {
        if (!visible(el)) continue;
        const name = accessibleName(el);
        const selector = el.id ? `#${el.id}` : el.className ? `${el.tagName.toLowerCase()}.${String(el.className).trim().replace(/\s+/g, '.')}` : el.tagName.toLowerCase();
        if (!name) issues.push({ type: 'accessible-name', wcag: '4.1.2', selector, message: 'Interactive element has no accessible name.' });
        if (el.tagName.toLowerCase() === 'a' && /^(click here|read more|learn more|more)$/i.test(name)) {
          issues.push({ type: 'link-purpose', wcag: '2.4.4', selector, message: `Generic link text: ${name}` });
        }
      }

      for (const field of Array.from(document.querySelectorAll('input:not([type="hidden"]), textarea, select')).slice(0, 80)) {
        if (!visible(field)) continue;
        const id = field.id || '';
        const labelled = Boolean(
          field.getAttribute('aria-label') ||
          field.getAttribute('aria-labelledby') ||
          (id && document.querySelector(`label[for="${CSS.escape(id)}"]`)) ||
          field.closest('label')
        );
        if (!labelled) issues.push({ type: 'form-label', wcag: '3.3.2', selector: id ? `#${id}` : field.tagName.toLowerCase(), message: 'Visible form field has no associated label.' });
      }

      let previous = 0;
      for (const heading of Array.from(document.querySelectorAll('h1,h2,h3,h4,h5,h6')).slice(0, 80)) {
        if (!visible(heading)) continue;
        const level = Number(heading.tagName.slice(1));
        if (previous && level > previous + 1) {
          issues.push({ type: 'heading-order', wcag: '1.3.1', selector: heading.tagName.toLowerCase(), message: `Heading level jumps from h${previous} to h${level}.` });
        }
        previous = level;
      }

      const focusStyle = window.getComputedStyle(document.body);
      return {
        standard: 'WCAG 2.2 AA evidence sweep',
        legalMapping: ['WCAG 2.1/2.2 AA', 'ADA', 'EAA', 'Section 508', 'AODA'],
        issueCount: issues.length,
        issues: issues.slice(0, 30),
        note: 'Rendered deterministic sweep; manual screen-reader verification is still represented as report guidance, not fabricated as a pass/fail claim.',
        bodyOutlineStyle: focusStyle.outlineStyle || '',
      };
    }
    """
  )
  return ("PASS" if not details.get("issues") else "FAIL", details)


def inspect_images(page: Any) -> tuple[str, list[dict[str, Any]] | str]:
  images = page.locator("img")
  if images.count() == 0:
    return "N/A", "No images detected"
  issues = page.evaluate(
    """
    () => Array.from(document.images)
      .filter((img) => {
        const style = window.getComputedStyle(img);
        const rect = img.getBoundingClientRect();
        const hidden = img.hidden || img.getAttribute('aria-hidden') === 'true'
          || style.display === 'none' || style.visibility === 'hidden'
          || rect.width <= 0 || rect.height <= 0;
        if (hidden) return false;
        return rect.left < -2 || rect.right > window.innerWidth + 2 || rect.width > window.innerWidth + 2;
      })
      .slice(0, 25)
      .map((img) => {
        const rect = img.getBoundingClientRect();
        return {
          src: img.currentSrc || img.src || '',
          left: Math.round(rect.left),
          right: Math.round(rect.right),
          width: Math.round(rect.width),
          viewport: window.innerWidth,
          complete: img.complete,
          naturalWidth: img.naturalWidth
        };
      })
    """
  )
  return ("PASS" if not issues else "FAIL", issues)


def inspect_tables(page: Any) -> tuple[str, str, list[dict[str, Any]] | str]:
  tables = page.locator("table, [role='table'], .compare-table, .comparison-table")
  if tables.count() == 0:
    return "N/A", "N/A", "No tables detected"
  evaluation = page.evaluate(
    """
    () => {
      const tables = Array.from(document.querySelectorAll('table, [role="table"], .compare-table, .comparison-table'));
      const issues = [];
      let pattern = 'wrap';
      for (const table of tables) {
        const parent = table.parentElement;
        const parentStyle = parent ? window.getComputedStyle(parent) : null;
        const overflowX = parentStyle ? parentStyle.overflowX : '';
        if (table.scrollWidth > window.innerWidth + 2) {
          if (overflowX === 'auto' || overflowX === 'scroll') {
            pattern = 'scroll-container';
          } else {
            issues.push({ width: table.scrollWidth, viewport: window.innerWidth, text: (table.textContent || '').trim().slice(0, 80) });
          }
        }
      }
      return { pattern, issues };
    }
    """
  )
  return ("PASS" if not evaluation["issues"] else "FAIL", evaluation["pattern"], evaluation["issues"])


def inspect_overflow(page: Any) -> tuple[str, list[dict[str, Any]]]:
  issues = page.evaluate(
    """
    () => {
      const offenders = [];
      const viewport = window.innerWidth;
      const nodes = Array.from(document.querySelectorAll('body *')).slice(0, 700);
      for (const el of nodes) {
        const rect = el.getBoundingClientRect();
        const style = window.getComputedStyle(el);
        const hidden = el.hidden || el.getAttribute('aria-hidden') === 'true'
          || style.display === 'none' || style.visibility === 'hidden'
          || parseFloat(style.opacity || '1') === 0
          || rect.width <= 0 || rect.height <= 0
          || rect.bottom < 0 || rect.top > window.innerHeight;
        if (hidden) continue;
        if (rect.right <= -2 || rect.left >= viewport + 2) continue;

        let intentionalScroller = false;
        for (let parent = el.parentElement; parent && parent !== document.body; parent = parent.parentElement) {
          const parentStyle = window.getComputedStyle(parent);
          if (['auto', 'scroll'].includes(parentStyle.overflowX) && parent.scrollWidth > parent.clientWidth + 2) {
            intentionalScroller = true;
            break;
          }
        }
        if (intentionalScroller) continue;

        if (rect.left < -2 || rect.width > viewport + 2 || rect.right > viewport + 2) {
          offenders.push({
            tag: el.tagName.toLowerCase(),
            className: (el.className || '').toString().trim(),
            id: el.id || '',
            width: Math.round(rect.width),
            right: Math.round(rect.right),
          });
          if (offenders.length >= 20) break;
        }
      }
      return offenders;
    }
    """
  )
  return ("PASS" if not issues else "FAIL", issues)


def reveal_conditional_header(page: Any) -> dict[str, Any]:
  """Reveal a hero-mode header before testing controls that are intentionally deferred.

  The site contract hides the compact header until the page's reveal anchor leaves
  the viewport. Auditing it at scroll position zero tests the wrong UI state.
  """
  details: dict[str, Any] = {"conditionalReveal": False, "revealAttempted": False, "revealed": False}
  header = page.locator(".jh-header").first
  if header.count() == 0:
    details["reason"] = "Shared header not found"
    return details

  class_name = header.get_attribute("class") or ""
  details["conditionalReveal"] = "jh-header--hero-mode" in class_name
  toggle = page.locator(NAV_TOGGLE).first
  if toggle.count() > 0 and toggle.is_visible():
    details["revealed"] = True
    return details

  anchor = page.locator("[data-jh-header-reveal-anchor]").first
  if anchor.count() == 0 and not details["conditionalReveal"]:
    details["reason"] = "Header is not conditional and the toggle is not visible"
    return details

  details["revealAttempted"] = True
  result = page.evaluate(
    """
    () => {
      const anchor = document.querySelector('[data-jh-header-reveal-anchor]') || document.querySelector('.hero');
      const current = window.scrollY || window.pageYOffset || 0;
      let target = current + Math.max(window.innerHeight * 0.75, 420);
      if (anchor) {
        const rect = anchor.getBoundingClientRect();
        target = Math.max(target, current + rect.bottom + 12);
      }
      const maxScroll = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
      target = Math.min(target, maxScroll);
      window.scrollTo(0, target);
      return { target, maxScroll, anchorFound: Boolean(anchor) };
    }
    """
  )
  details.update(result or {})
  page.wait_for_timeout(320)
  details["revealed"] = toggle.count() > 0 and toggle.is_visible()
  details["headerClassAfterReveal"] = header.get_attribute("class") or ""
  return details


def inspect_hamburger(page: Any, width: int) -> tuple[str, dict[str, Any] | str]:
  if width > MOBILE_NAV_BREAKPOINT:
    return "N/A", "Desktop viewport"

  reveal_details = reveal_conditional_header(page)
  toggle = page.locator(NAV_TOGGLE)
  if toggle.count() == 0 or not toggle.first.is_visible():
    return "FAIL", {"reason": "Hamburger toggle not visible after the intentional header reveal point", "selector": NAV_TOGGLE, **reveal_details}

  nav = page.locator(MOBILE_NAV)
  details: dict[str, Any] = {"selector": NAV_TOGGLE, "navSelector": MOBILE_NAV, **reveal_details}
  try:
    def nav_is_open() -> bool:
      return nav.count() > 0 and nav.get_attribute("hidden") is None and toggle.first.get_attribute("aria-expanded") == "true"

    def nav_is_closed() -> bool:
      return nav.count() > 0 and nav.get_attribute("hidden") is not None and toggle.first.get_attribute("aria-expanded") == "false"

    toggle.first.click(timeout=5000)
    page.wait_for_timeout(250)
    open_state = nav_is_open()
    details["open"] = open_state

    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    closed_state = nav_is_closed()
    details["escapeClose"] = closed_state

    toggle.first.click(timeout=5000)
    page.wait_for_timeout(200)
    details["reopen"] = nav_is_open()
    overlay = page.locator("#jh-nav-overlay")
    if overlay.count() > 0 and overlay.first.is_visible():
      box = overlay.first.bounding_box()
      if box:
        page.mouse.click(box["x"] + max(2, box["width"] - 8), box["y"] + max(2, box["height"] - 8))
      else:
        overlay.first.click(position={"x": 4, "y": 4}, timeout=3000)
    else:
      page.mouse.click(max(1, width - 8), 900)
    page.wait_for_timeout(200)
    outside_close = nav_is_closed()
    details["outsideClose"] = outside_close

    if nav_is_open():
      page.keyboard.press("Escape")
      page.wait_for_timeout(100)

    required_checks = ("revealed", "open", "escapeClose", "reopen", "outsideClose")
    if all(bool(details.get(key)) for key in required_checks):
      return "PASS", details
    return "FAIL", details
  except Exception as exc:
    return "FAIL", {"reason": str(exc), **details}


def inspect_cta(page: Any, base_url: str) -> tuple[str, dict[str, Any] | str]:
  nav = page.locator(MOBILE_NAV)
  if nav.count() > 0 and nav.get_attribute("hidden") is None:
    page.keyboard.press("Escape")
    page.wait_for_timeout(100)
  locator = first_visible_locator(page, PRIMARY_CTA_SELECTORS)
  if locator is None:
    return "FAIL", "No visible primary CTA detected"

  href = locator.get_attribute("href") or ""
  label = ""
  try:
    label = locator.inner_text(timeout=1000).strip()
  except Exception:
    label = locator.get_attribute("aria-label") or ""

  if href.startswith("/"):
    target = route_to_url(base_url, href)
    try:
      locator.click(timeout=5000)
      page.wait_for_load_state("domcontentloaded", timeout=8000)
      clicked_url = page.url
      ok = clicked_url.startswith(target) or normalise_route(clicked_url, None) == normalise_route(href)
      page.go_back(wait_until="domcontentloaded", timeout=8000)
      page.wait_for_timeout(150)
      return ("PASS" if ok else "FAIL", {"label": label, "href": href, "expectedTarget": target, "clickedUrl": clicked_url})
    except Exception as exc:
      return "FAIL", {"label": label, "href": href, "reason": str(exc)}

  if href or locator.evaluate("el => el.tagName.toLowerCase()") == "button":
    return "PASS", {"label": label, "href": href or "button"}
  return "FAIL", {"label": label, "href": href}


def inspect_viewport_markup(page: Any) -> tuple[str, str]:
  try:
    content = page.locator("meta[name='viewport']").get_attribute("content") or ""
  except Exception:
    content = ""
  lower = content.lower()
  bad = "user-scalable=no" in lower or "maximum-scale=1" in lower or "maximum-scale=1.0" in lower
  good = "width=device-width" in lower
  return ("PASS" if good and not bad else "FAIL", content or "Viewport meta missing")


def inspect_dynamic_resize(page: Any, width: int) -> tuple[str, dict[str, Any] | str]:
  original = {"width": width, "height": 920}
  sequence = [390, 768, MOBILE_NAV_BREAKPOINT, MOBILE_NAV_BREAKPOINT + 1, width]
  try:
    # Start from an open mobile menu so the desktop breakpoint proves that it
    # clears every transient state, not merely that a closed menu stays closed.
    page.set_viewport_size({"width": 390, "height": 920})
    page.wait_for_timeout(120)
    reveal_conditional_header(page)
    toggle = page.locator(NAV_TOGGLE).first
    nav = page.locator(MOBILE_NAV).first
    overlay = page.locator("#jh-nav-overlay").first
    if toggle.count() > 0 and toggle.is_visible() and toggle.get_attribute("aria-expanded") != "true":
      toggle.evaluate("el => el.click()")
      page.wait_for_timeout(180)
    opened_before_resize = (
      nav.count() > 0
      and nav.get_attribute("hidden") is None
      and toggle.count() > 0
      and toggle.get_attribute("aria-expanded") == "true"
    )

    stuck_states = []
    for next_width in sequence:
      page.set_viewport_size({"width": next_width, "height": 920})
      page.wait_for_timeout(160)
      body_state = page.evaluate(
        """
        () => ({
          innerWidth: window.innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          scrollLocked: document.documentElement.classList.contains('jh-nav-open')
            || document.body.classList.contains('jh-nav-open')
            || ['hidden', 'clip'].includes(getComputedStyle(document.documentElement).overflowY)
            || ['hidden', 'clip'].includes(getComputedStyle(document.body).overflowY)
        })
        """
      )
      desktop = body_state["innerWidth"] > MOBILE_NAV_BREAKPOINT
      stuck_states.append({
        "width": next_width,
        "innerWidth": body_state["innerWidth"],
        "mobileNavVisibleOnDesktop": desktop and nav.count() > 0 and nav.get_attribute("hidden") is None,
        "ariaExpandedOnDesktop": desktop and toggle.count() > 0 and toggle.get_attribute("aria-expanded") == "true",
        "overlayVisibleOnDesktop": desktop and overlay.count() > 0 and overlay.is_visible(),
        "scrollLockedOnDesktop": desktop and bool(body_state["scrollLocked"]),
        "horizontalOverflow": body_state["scrollWidth"] > body_state["innerWidth"] + 2,
        "bodyScrollWidth": body_state["scrollWidth"],
      })
    page.set_viewport_size(original)
    page.wait_for_timeout(120)
    reset_at_original = (
      not opened_before_resize
      or (
        nav.count() > 0
        and nav.get_attribute("hidden") is not None
        and toggle.count() > 0
        and toggle.get_attribute("aria-expanded") == "false"
        and (overlay.count() == 0 or not overlay.is_visible())
        and not page.evaluate("() => document.documentElement.classList.contains('jh-nav-open') || document.body.classList.contains('jh-nav-open')")
      )
    )
    failed = any(
      item["mobileNavVisibleOnDesktop"]
      or item["ariaExpandedOnDesktop"]
      or item["overlayVisibleOnDesktop"]
      or item["scrollLockedOnDesktop"]
      or item["horizontalOverflow"]
      for item in stuck_states
    ) or not reset_at_original
    return ("FAIL" if failed else "PASS", {
      "openedBeforeResize": opened_before_resize,
      "resetAtOriginalWidth": reset_at_original,
      "resizeSequence": stuck_states,
    })
  except Exception as exc:
    return "FAIL", {"reason": str(exc)}


def inspect_live_404(page: Any, response_status: int | None) -> tuple[str, dict[str, Any]]:
  if response_status not in {404, 410}:
    return "FAIL", {"responseStatus": response_status, "reason": "Live missing route did not return a 404/410 status"}
  header = page.locator("header, .jh-header")
  footer = page.locator("footer, .jh-footer")
  cta = first_visible_locator(page, ["main a[href='/']", "main a[href^='/ebooks']", "main a[href^='/contact']", "main a"])
  details = {
    "responseStatus": response_status,
    "headerRendered": header.count() > 0,
    "footerRendered": footer.count() > 0,
    "ctaRendered": cta is not None,
  }
  return ("PASS" if all(details.values()) else "FAIL", details)


def detect_template_family(route: str) -> str:
  if route in {"/", ""}:
    return "homepage"
  if route == LIVE_404_ROUTE or route.startswith("/404"):
    return "live-404"
  if route.startswith("/ebooks/") and route.count("/") > 1:
    return "ebook-detail"
  if route.startswith("/ebooks"):
    return "ebook-index"
  if route.startswith("/catalogue"):
    return "catalogue"
  if route.startswith("/topics"):
    return "topics"
  if route.startswith("/newsletter"):
    return "conversion-newsletter"
  if route.startswith("/contact"):
    return "conversion-contact"
  if route.startswith("/compare"):
    return "comparison"
  if route.startswith("/glossary"):
    return "glossary"
  if route.startswith("/bio"):
    return "bio"
  return "site-page"


def first_route_with_prefix(routes: list[str], prefix: str, fallback: str | None = None) -> str | None:
  for route in routes:
    if route == prefix or route.startswith(f"{prefix}/"):
      return route
  return fallback


def representative_ebook_routes(routes: list[str], repo_root: Path, max_variants: int = 3) -> list[str]:
  candidates = sorted(route for route in routes if route.startswith("/ebooks/") and route != "/ebooks")
  variants: dict[str, str] = {}
  for route in candidates:
    file_path = repo_root / route.strip("/") / "index.html"
    text = read_text_preview(file_path, 12000)
    class_matches = re.findall(r"class=[\"']([^\"']*(?:ebook|book|cta|hero|compare)[^\"']*)[\"']", text, re.I)
    signature = "|".join(sorted(set(class_matches))[:12])
    signature = signature or "ebook-detail-default"
    variants.setdefault(signature, route)
    if len(variants) >= max_variants:
      break
  return list(variants.values()) or ([candidates[0]] if candidates else [])


def workbook_mobile_risk_routes(workbook_info: WorkbookInfo, excludes: list[str]) -> list[str]:
  """Return workbook routes that deserve exception-sweep tracking without making all of them rendered Stage 3 targets."""
  risk_keywords = ("compare", "contact", "newsletter", "catalogue", "topic", "table", "form", "glossary")
  routes: list[str] = []
  seen = set()
  for raw in workbook_info.urls:
    route = normalise_route(raw, None)
    if should_exclude(route, excludes):
      continue
    if not any(keyword in route.lower() for keyword in risk_keywords):
      continue
    if route in seen:
      continue
    seen.add(route)
    routes.append(route)
  return routes


def select_workbook_focus_routes(
  workbook_routes: list[str],
  already_required: set[str],
  max_total: int = MAX_WORKBOOK_FOCUS_ROUTES,
  max_per_family: int = MAX_WORKBOOK_FOCUS_ROUTES_PER_FAMILY,
) -> list[str]:
  """Choose a deterministic, bounded rendered sample from the workbook exception sweep.

  The workbook can contain dozens of catalogue/topic URLs. Rendering every one across
  eight viewports leaves the workflow parked at request.json until the job times out.
  Stage 3 still covers each route family through representatives; the full workbook
  risk inventory remains visible as the exception sweep count.
  """
  selected: list[str] = []
  family_counts: Counter[str] = Counter()
  for route in workbook_routes:
    if route in already_required:
      continue
    family = detect_template_family(route)
    if family_counts[family] >= max_per_family:
      continue
    selected.append(route)
    family_counts[family] += 1
    if len(selected) >= max_total:
      break
  return selected


def detect_required_routes(repo_root: Path, workbook_info: WorkbookInfo, excludes: list[str]) -> tuple[list[str], list[dict[str, str]], list[dict[str, str]]]:
  routes = repo_html_routes(repo_root, excludes)
  route_set = set(routes)
  required: list[dict[str, str]] = [
    {"route": "/", "reason": "homepage"},
    {"route": "/ebooks", "reason": "ebook index"},
    {"route": "/newsletter", "reason": "newsletter conversion page"},
    {"route": "/contact", "reason": "contact conversion page"},
    {"route": "/bio", "reason": "bio/about page"},
    {"route": "/compare", "reason": "comparison page"},
    {"route": LIVE_404_ROUTE, "reason": "live rendered missing route 404"},
  ]

  for route in representative_ebook_routes(routes, repo_root):
    required.append({"route": route, "reason": "representative ebook detail template variant"})

  catalogue = first_route_with_prefix(routes, "/catalogue")
  topics = first_route_with_prefix(routes, "/topics")
  glossary = first_route_with_prefix(routes, "/glossary")
  for route, reason in [(catalogue, "catalogue/topic-style page"), (topics, "topics page"), (glossary, "unique JS/layout behaviour")]:
    if route:
      required.append({"route": route, "reason": reason})

  preselected = {normalise_route(item["route"]) if item["route"] != LIVE_404_ROUTE else LIVE_404_ROUTE for item in required}
  workbook_risk_routes = workbook_mobile_risk_routes(workbook_info, excludes)
  for route in select_workbook_focus_routes(workbook_risk_routes, preselected):
    required.append({"route": route, "reason": "bounded workbook mobile-risk representative; full set tracked in exception sweep"})

  deduped_required: list[dict[str, str]] = []
  seen = set()
  for item in required:
    route = normalise_route(item["route"])
    if item["route"] == LIVE_404_ROUTE:
      route = LIVE_404_ROUTE
    if route in seen:
      continue
    seen.add(route)
    deduped_required.append({"route": route, "reason": item["reason"]})

  blocked = []
  executable = []
  for item in deduped_required:
    route = item["route"]
    if route == LIVE_404_ROUTE:
      executable.append(route)
    elif route in route_set:
      executable.append(route)
    else:
      blocked.append({"route": route, "reason": item["reason"], "blocker": "required route is absent from repository route inventory"})
  return executable, blocked, deduped_required

def preflight(base_url: str, repo_root: Path, workbook_info: WorkbookInfo, capabilities: dict[str, Any]) -> dict[str, Any]:
  homepage = fetch_html(base_url)
  soup = parse_html(homepage.get("text", "")) if homepage.get("text") else parse_html("")
  meta = extract_meta(soup)
  site_css_path = repo_root / "assets/css/site.css"
  site_css = read_text_preview(site_css_path, 1_000_000)
  media_queries = re.findall(r"@media\s+([^\{]+)\{", site_css)
  container_queries = re.findall(r"@container\s+([^\{]+)\{", site_css)
  css_inventory = css_rule_inventory(site_css)
  viewport_tags = viewport_inventory(repo_root)
  repo_viewports = [item for item in viewport_tags if not item["viewportTag"].startswith("NO VIEWPORT")]
  served_viewport = meta.get("viewport") or "HOMEPAGE VIEWPORT META NOT FOUND"
  repo_home_viewport = next((item["viewportTag"] for item in viewport_tags if item["path"] == "index.html"), "NO VIEWPORT META FOUND IN index.html")
  viewport_match = "VIEWPORT MATCH CONFIRMED" if served_viewport and served_viewport in repo_home_viewport else f"VIEWPORT MISMATCH - served={served_viewport}; repository={repo_home_viewport}"

  return {
    "workbook": {
      "filename": Path(workbook_info.path).name,
      "sheetNames": workbook_info.sheet_names,
      "primarySheet": workbook_info.primary_sheet,
      "headerRow": workbook_info.header_row,
      "urlCount": workbook_info.url_count,
      "firstRows": workbook_info.first_rows,
    },
    "liveHomepage": {
      "status": homepage.get("status", 0),
      "first300": homepage.get("text", "")[:300],
      "viewport": served_viewport,
      "canonical": meta.get("canonical", ""),
      "title": meta.get("title", ""),
      "metaDescription": meta.get("metaDescription", ""),
    },
    "repository": {
      "topLevel": sorted([p.name for p in repo_root.iterdir()]),
      "totalFiles": repo_file_count(repo_root),
      "siteCssPreview": site_css[:500],
      "sharedPartialsLayoutHeadHeaderFooterNavigationFiles": find_public_partials(repo_root),
      "uiScripts": find_ui_js_files(repo_root),
      "viewportInventory": viewport_tags,
      "repositoryViewportInventoryCount": len(repo_viewports),
      "viewportComparison": viewport_match,
      "mediaQueries": media_queries,
      "containerQueries": container_queries,
      "mediaQueryCount": len(media_queries),
      "containerQueryCount": len(container_queries),
      "fixedWidthMinWidthRisks": css_inventory["fixedWidthMinWidthRisks"],
      "responsiveRuleInventory": css_inventory["responsiveRuleInventory"],
      "navLogicInventory": nav_logic_inventory(repo_root),
    },
    "capabilities": capabilities,
  }


def checkpoint(stage: str, completed: list[str], blocked: list[Any] | None = None, may_continue: bool = True) -> dict[str, Any]:
  return {
    "stage": stage,
    "completedItems": completed,
    "blockedItems": blocked or [],
    "mayContinue": may_continue,
    "checkedAt": utc_now(),
  }


def _dedupe_blocks(blocks: list[dict[str, str]]) -> list[dict[str, str]]:
  seen = set()
  deduped = []
  for block in blocks:
    capability = str(block.get("capability") or "mobileUxExecution")
    reason = str(block.get("reason") or block.get("blocker") or "blocked")
    key = (capability, reason)
    if key in seen:
      continue
    seen.add(key)
    deduped.append({**block, "capability": capability, "reason": reason})
  return deduped


def probe_rendered_mobile_runtime(sync_playwright: Any | None, probe_dir: Path) -> list[dict[str, str]]:
  """Prove Chromium launch, screenshot capture, and mobile viewport emulation before scoring."""
  if sync_playwright is None:
    reason = "Playwright sync runtime is unavailable"
    return [
      {"capability": "renderedBrowserAutomation", "reason": reason},
      {"capability": "screenshotCapture", "reason": reason},
      {"capability": "mobileViewportEmulation", "reason": reason},
    ]

  ensure_dir(probe_dir)
  browser = None
  context = None
  blocks: list[dict[str, str]] = []
  try:
    with sync_playwright() as playwright:
      try:
        browser = playwright.chromium.launch(headless=True)
      except Exception as exc:
        reason = f"Chromium launch failed: {exc}"
        return [
          {"capability": "renderedBrowserAutomation", "reason": reason},
          {"capability": "screenshotCapture", "reason": reason},
          {"capability": "mobileViewportEmulation", "reason": reason},
        ]

      try:
        context = browser.new_context(
          viewport={"width": 390, "height": 844},
          is_mobile=True,
          has_touch=True,
          device_scale_factor=1,
        )
        page = context.new_page()
        page.set_content(
          "<html><head><meta name='viewport' content='width=device-width, initial-scale=1'></head>"
          "<body><button style='width:44px;height:44px'>Probe</button></body></html>",
          wait_until="domcontentloaded",
        )
        viewport_width = page.evaluate("() => window.innerWidth")
        touch_points = page.evaluate("() => navigator.maxTouchPoints || 0")
        if int(viewport_width) != 390 or int(touch_points) < 1:
          blocks.append({
            "capability": "mobileViewportEmulation",
            "reason": f"probe returned innerWidth={viewport_width}, maxTouchPoints={touch_points}",
          })
        try:
          page.screenshot(path=str(probe_dir / "capability-probe.png"), full_page=True)
        except Exception as exc:
          blocks.append({"capability": "screenshotCapture", "reason": f"probe screenshot failed: {exc}"})
      except Exception as exc:
        reason = f"rendered mobile probe failed: {exc}"
        blocks.extend([
          {"capability": "renderedBrowserAutomation", "reason": reason},
          {"capability": "mobileViewportEmulation", "reason": reason},
        ])
      finally:
        if context is not None:
          context.close()
        if browser is not None:
          browser.close()
  except Exception as exc:
    reason = f"Playwright runtime probe failed: {exc}"
    return [
      {"capability": "renderedBrowserAutomation", "reason": reason},
      {"capability": "screenshotCapture", "reason": reason},
      {"capability": "mobileViewportEmulation", "reason": reason},
    ]

  return _dedupe_blocks(blocks)


def build_capabilities(playwright_error: str | None = None, install_outcome: str | None = None, runtime_blocks: list[dict[str, str]] | None = None) -> dict[str, Any]:
  blocked: list[dict[str, str]] = []
  if playwright_error:
    blocked.append({"capability": "renderedBrowserAutomation", "reason": playwright_error})
    blocked.append({"capability": "screenshotCapture", "reason": playwright_error})
    blocked.append({"capability": "mobileViewportEmulation", "reason": playwright_error})
  if install_outcome and install_outcome not in {"", "success", "skipped"}:
    reason = f"Playwright Chromium install outcome: {install_outcome}"
    blocked.append({"capability": "renderedBrowserAutomation", "reason": reason})
    blocked.append({"capability": "screenshotCapture", "reason": reason})
    blocked.append({"capability": "mobileViewportEmulation", "reason": reason})
    blocked.append({"capability": "playwrightChromiumInstall", "reason": reason})
  blocked.extend(runtime_blocks or [])
  blocked = _dedupe_blocks(blocked)
  unavailable = {item["capability"] for item in blocked}
  return {
    "staticFileInspection": True,
    "fetchSourceInspection": True,
    "renderedBrowserAutomation": "renderedBrowserAutomation" not in unavailable,
    "screenshotCapture": "screenshotCapture" not in unavailable,
    "mobileViewportEmulation": "mobileViewportEmulation" not in unavailable,
    "blockedTests": blocked,
  }


def status_from_exception(exc: Exception) -> dict[str, str]:
  return {"reason": str(exc), "trace": traceback.format_exc(limit=4)}


def read_json_if_present(path: Path, fallback: Any) -> Any:
  try:
    return json.loads(path.read_text(encoding="utf-8"))
  except Exception:
    return fallback


def failure_blocks_from_extra(extra: dict[str, Any] | None) -> list[Any]:
  if not isinstance(extra, dict):
    return []
  for key in ("stage3Blocks", "blockedTests", "runtimeBlocks"):
    value = extra.get(key)
    if isinstance(value, list):
      return value
    if value:
      return [value]
  if extra.get("error"):
    return [{"capability": "mobileUxExecution", "reason": str(extra.get("error"))}]
  return []


def ensure_failure_artifacts(args: argparse.Namespace, output_dir: Path, message: str, preflight_data: dict[str, Any] | None = None, extra: dict[str, Any] | None = None) -> dict[str, Any]:
  now = utc_now()
  blocks = failure_blocks_from_extra(extra)

  coverage_path = output_dir / "coverage.json"
  if coverage_path.exists():
    coverage = read_json_if_present(coverage_path, {})
  else:
    coverage = {
      "complete": False,
      "auditType": "mobile-ux",
      "sessionId": args.session_id,
      "status": "failed",
      "reportPrefix": args.report_prefix,
      "message": message,
      "stage3Blocks": blocks,
      "skippedRequiredTasksCount": len(blocks),
      "generatedAt": now,
    }
    write_json(coverage_path, coverage)

  evidence_path = output_dir / "evidence.json"
  if evidence_path.exists():
    evidence = read_json_if_present(evidence_path, {})
  else:
    evidence = {
      "preflight": preflight_data,
      "coverage": coverage,
      "records": [],
      "failure": {
        "message": message,
        "blocks": blocks,
        "extra": extra or {},
        "generatedAt": now,
      },
    }
    write_json(evidence_path, evidence)

  return {"coverage": coverage, "evidence": evidence, "blocks": blocks}


def failure_report_html(summary: dict[str, Any], failure_artifacts: dict[str, Any]) -> str:
  blocks = failure_artifacts.get("blocks") or []
  block_rows = "".join(
    f"<tr><td>{escape(str(item.get('capability') or item.get('route') or item.get('stage') or 'mobile UX execution'))}</td>"
    f"<td>{escape(str(item.get('reason') or item.get('blocker') or item))}</td></tr>"
    if isinstance(item, dict)
    else f"<tr><td>mobile UX execution</td><td>{escape(str(item))}</td></tr>"
    for item in blocks
  ) or "<tr><td>mobile UX execution</td><td>No detailed blocker payload was supplied.</td></tr>"

  capability_rows = ""
  capabilities = summary.get("preflight", {}).get("capabilities", {}) if isinstance(summary.get("preflight"), dict) else {}
  if isinstance(capabilities, dict):
    capability_rows = "".join(
      f"<tr><td>{escape(str(key))}</td><td>{escape(str(value))}</td></tr>"
      for key, value in capabilities.items()
      if key != "blockedTests"
    )

  body = f"""
  <section>
    <h2>Audit status</h2>
    <p><span class="badge fail">FAILED</span></p>
    <p>{escape(str(summary.get('message') or 'Mobile UX audit did not complete.'))}</p>
    <p class="section-note">This is a failure report, not a placeholder success report. No Lighthouse, Core Web Vitals, or browser-rendered scores are fabricated.</p>
  </section>
  <section>
    <h2>Run details</h2>
    <table class="tight"><tbody>
      <tr><th>Audit type</th><td>{escape(str(summary.get('auditType')))}</td></tr>
      <tr><th>Session ID</th><td>{escape(str(summary.get('sessionId')))}</td></tr>
      <tr><th>Report prefix</th><td>{escape(str(summary.get('reportPrefix')))}</td></tr>
      <tr><th>Finished at</th><td>{escape(str(summary.get('finishedAt')))}</td></tr>
    </tbody></table>
  </section>
  <section>
    <h2>Blocking evidence</h2>
    <table class="tight"><thead><tr><th>Area</th><th>Evidence</th></tr></thead><tbody>{block_rows}</tbody></table>
  </section>
  <section>
    <h2>Capability declaration</h2>
    <table class="tight"><thead><tr><th>Capability</th><th>Status</th></tr></thead><tbody>{capability_rows}</tbody></table>
  </section>
  <section>
    <h2>Artefacts written</h2>
    <ul>
      <li><code>summary.json</code></li>
      <li><code>coverage.json</code></li>
      <li><code>evidence.json</code></li>
      <li><code>preflight.json</code> when preflight reached that stage</li>
      <li><code>report.html</code></li>
    </ul>
  </section>
  """
  return html_report_shell("Mobile UX audit failure report", body)


def route_target(base_url: str, route: str, session_id: str) -> str:
  if route == LIVE_404_ROUTE:
    return f"{base_url}/__mobile-ux-404-probe__{session_id}"
  return route_to_url(base_url, route)


def run_single_record(page: Any, base_url: str, route: str, width: int, target: str, response_status: int | None) -> dict[str, Any]:
  checks: dict[str, str] = {}
  details: dict[str, Any] = {"responseStatus": response_status}

  checks["viewportCorrectness"], details["viewport"] = inspect_viewport_markup(page)
  checks["overflow"], details["overflow"] = inspect_overflow(page)
  checks["hamburgerNavigation"], details["hamburger"] = inspect_hamburger(page, width)
  checks["touchTargetUsability"], details["touchTargets"] = inspect_touch_targets(page)
  checks["dynamicResizeReflow"], details["dynamicResize"] = inspect_dynamic_resize(page, width)
  checks["responsiveCoverage"] = "PASS" if checks.get("overflow") == "PASS" and checks.get("dynamicResizeReflow") == "PASS" else "FAIL"
  details["responsiveCoverage"] = {
    "derivedFrom": ["overflow", "dynamicResizeReflow"],
    "status": checks["responsiveCoverage"],
  }
  checks["ctaContinuity"], details["cta"] = inspect_cta(page, base_url)
  checks["typographyReadability"], details["readability"] = inspect_readability(page)
  checks["formUsability"], details["form"] = inspect_form_usability(page)
  checks["accessibilityCompliance"], details["accessibility"] = inspect_accessibility(page)
  checks["imageResponsiveness"], details["images"] = inspect_images(page)
  table_status, pattern, table_details = inspect_tables(page)
  checks["tableComparisonHandling"] = table_status
  details["tables"] = {"pattern": pattern, "details": table_details}
  if route == LIVE_404_ROUTE:
    checks["live404Verification"], details["live404"] = inspect_live_404(page, response_status)

  failed_checks = [name for name, status in checks.items() if status == "FAIL"]
  return {
    "route": route,
    "url": target,
    "templateFamily": detect_template_family(route),
    "viewport": width,
    "checks": checks,
    "details": details,
    "screenshotRefs": [],
    "defectSummary": "PASS" if not failed_checks else "; ".join(failed_checks),
    "selectorComponentCodeAnchor": best_anchor(details),
  }


def best_anchor(details: dict[str, Any]) -> str:
  for key in ("overflow", "hamburger", "cta", "accessibility", "form", "tables"):
    value = details.get(key)
    if isinstance(value, dict):
      if value.get("selector"):
        return str(value["selector"])
      if value.get("navSelector"):
        return str(value["navSelector"])
      nested = value.get("details")
      if isinstance(nested, list) and nested:
        return str(nested[0])[:180]
    if isinstance(value, list) and value:
      return str(value[0])[:180]
  return "Best available rendered component anchor recorded in details"


def should_capture_pass(route: str, width: int, template_family: str) -> bool:
  if width not in {320, 390}:
    return False
  return route in PASS_SCREENSHOT_ROUTES or template_family in {"catalogue", "topics", "ebook-detail"}


def missing_required_completion_artefacts(uploaded: dict[str, str]) -> list[str]:
  return [name for name in MANDATORY_COMPLETION_ARTEFACTS if not uploaded.get(name)]



def capture_required_screenshot(page: Any, file_path: Path, relative_path: str) -> dict[str, str | None]:
  try:
    page.screenshot(path=str(file_path), full_page=True)
  except Exception as exc:
    raise HardGateCapabilityError(
      HARD_GATE_MESSAGE,
      [{"capability": "screenshotCapture", "reason": f"required screenshot failed for {relative_path}: {exc}"}],
    ) from exc
  return screenshot_ref(relative_path)


def run_rendered_execution(
  sync_playwright: Any,
  base_url: str,
  session_id: str,
  routes: list[str],
  screenshots_dir: Path,
  max_runtime_seconds: int = DEFAULT_MAX_RUNTIME_SECONDS,
) -> tuple[list[dict[str, Any]], list[dict[str, str]], list[dict[str, str]]]:
  records: list[dict[str, Any]] = []
  executed: list[dict[str, str]] = []
  runtime_blocks: list[dict[str, str]] = []
  deadline = time.monotonic() + max(30, int(max_runtime_seconds or DEFAULT_MAX_RUNTIME_SECONDS))
  with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)
    try:
      for route in routes:
        for width in VIEWPORTS:
          if time.monotonic() >= deadline:
            runtime_blocks.append({"stage": "Stage 3 rendered execution", "route": route, "viewport": str(width), "blocker": f"Stage 3 runtime budget exceeded after {max_runtime_seconds} seconds"})
            return records, executed, runtime_blocks
          target = route_target(base_url, route, session_id)
          context = browser.new_context(
            viewport={"width": width, "height": 920},
            is_mobile=width < 768,
            has_touch=width < 1024,
            device_scale_factor=1,
          )
          page = context.new_page()
          page.set_default_timeout(8000)
          page.set_default_navigation_timeout(15000)
          response_status: int | None = None
          try:
            response = page.goto(target, wait_until="domcontentloaded", timeout=15000)
            response_status = response.status if response else None
            page.wait_for_timeout(350)
            record = run_single_record(page, base_url, route, width, target, response_status)
            failed = any(status == "FAIL" for status in record["checks"].values())
            if failed or should_capture_pass(route, width, record["templateFamily"]):
              label = "fail" if failed else "pass"
              name = screenshot_name(route, width, label)
              file_path = screenshots_dir / name
              record["screenshotRefs"].append(capture_required_screenshot(page, file_path, f"screenshots/{name}"))
            records.append(record)
            executed.append({"route": route, "viewport": str(width)})
            print(f"[mobile-ux] rendered {route} at {width}px; checks={record['checks']}", flush=True)
          except Exception as exc:
            runtime_blocks.append({"route": route, "viewport": str(width), "blocker": str(exc)})
            fail_name = screenshot_name(route, width, "runtime-blocked")
            fail_path = screenshots_dir / fail_name
            refs = []
            screenshot_error = ""
            try:
              refs.append(capture_required_screenshot(page, fail_path, f"screenshots/{fail_name}"))
            except Exception as screenshot_exc:
              screenshot_error = str(screenshot_exc)
            records.append({
              "route": route,
              "url": target,
              "templateFamily": detect_template_family(route),
              "viewport": width,
              "runtimeBlockedScreenshotError": screenshot_error,
              "checks": {
                "viewportCorrectness": "FAIL",
                "overflow": "FAIL",
                "responsiveCoverage": "FAIL",
                "hamburgerNavigation": "FAIL" if width < 1024 else "N/A",
                "touchTargetUsability": "FAIL",
                "dynamicResizeReflow": "FAIL",
                "ctaContinuity": "FAIL",
                "typographyReadability": "FAIL",
                "formUsability": "N/A",
                "imageResponsiveness": "N/A",
                "tableComparisonHandling": "N/A",
              },
              "details": {"runtimeBlocker": status_from_exception(exc), "responseStatus": response_status},
              "screenshotRefs": refs,
              "defectSummary": f"Rendered execution failed before checks completed: {exc}",
              "selectorComponentCodeAnchor": "rendered browser execution",
            })
          finally:
            context.close()
    finally:
      browser.close()
  return records, executed, runtime_blocks


def check_stage3_coverage(routes: list[str], records: list[dict[str, Any]], route_blocks: list[dict[str, str]], runtime_blocks: list[dict[str, str]]) -> list[dict[str, str]]:
  blocks = list(route_blocks)
  executed_pairs = {(record["route"], int(record["viewport"])) for record in records}
  for route in routes:
    for width in VIEWPORTS:
      if (route, width) not in executed_pairs:
        blocks.append({"route": route, "viewport": str(width), "blocker": "required viewport run was not recorded"})
  blocks.extend(runtime_blocks)
  return blocks


def record_failures(records: list[dict[str, Any]]) -> int:
  return sum(1 for record in records if any(status == "FAIL" for status in record.get("checks", {}).values()))


def pass_fail_totals(records: list[dict[str, Any]]) -> dict[str, int]:
  totals = Counter()
  for record in records:
    for status in record.get("checks", {}).values():
      totals[status] += 1
  return {"PASS": totals["PASS"], "FAIL": totals["FAIL"], "N/A": totals["N/A"]}


def mobile_quality_score(records: list[dict[str, Any]], stage3_complete: bool) -> float | None:
  if not stage3_complete:
    return None
  totals = pass_fail_totals(records)
  denominator = totals["PASS"] + totals["FAIL"]
  if denominator == 0:
    return None
  return round((totals["PASS"] / denominator) * 100, 1)


def remediation_for_check(check: str, record: dict[str, Any]) -> str:
  anchor = record.get("selectorComponentCodeAnchor") or "the affected rendered component"
  route = record.get("route") or "the affected route"
  viewport = record.get("viewport") or "the failing viewport"
  guidance = {
    "viewportCorrectness": (
      "Use the shared head/partial viewport declaration `width=device-width, initial-scale=1, viewport-fit=cover` and "
      "verify the live rendered page reports the expected viewport width."
    ),
    "overflow": (
                    f"Trace the overflowing element from `{anchor}` on `{route}` at {viewport}px. Replace fixed/min-width layout "
                    f"with max-width:100%, wrapping, grid minmax(), or an intentional overflow-x container for genuinely wide "
                    f"content."
                ),
    "hamburgerNavigation": (
      "Verify `.jh-hamburger` and `#jh-mobile-nav` open, close, reopen, close on Escape/outside click, and reset on "
      "desktop breakpoint without body-scroll or overlay lock defects."
    ),
    "touchTargetUsability": "Increase crowded controls to a reliable 44px minimum target box with adequate gap, preserving CTA hierarchy and keyboard/focus affordances.",
    "dynamicResizeReflow": "Fix responsive breakpoint/reflow handling so header, nav, cards, forms, grids, drawers, and sticky elements reset cleanly during mobile-tablet-desktop resize.",
    "ctaContinuity": "Keep the primary CTA visible, tappable, and routed to the intended destination in the rendered mobile state without overlay, clipping, or dead-end interactions.",
    "typographyReadability": "Adjust responsive type scale, line length, spacing, and wrapping so headings, body text, labels, buttons, and nav items do not clip, crush, or overlap.",
    "formUsability": "Set visible input/control font size to at least 16px, keep labels and helper text associated, and preserve tappable submit flow at narrow widths.",
    "accessibilityCompliance": (
      "Resolve WCAG AA mobile accessibility defects: add accessible names, meaningful alt text, associated form labels, "
      "logical heading order, meaningful link text, and visible keyboard/focus affordances."
    ),
    "imageResponsiveness": "Constrain images and artwork with responsive sizing/object-fit rules so they scale without distortion, clipping, overflow, or layout breakage.",
    "tableComparisonHandling": (
      "Use a deliberate table strategy: scroll container, stacked mobile cards, wrapping columns, or transformed comparison "
      "rows; do not allow inaccessible clipped wide content."
    ),
    "live404Verification": "Fix the rendered 404 route shell so header, footer, CTA path, viewport behaviour, and mobile layout all pass the same Stage 3 checks as normal pages.",
  }
  return guidance.get(check, "Fix the affected responsive component, then rerun the same route and viewport in the mobile hard-gate workflow.")



def normalise_anchor(anchor: str | None) -> str:
  value = str(anchor or "").strip()
  if not value or value == "Best available rendered component anchor recorded in details":
    return "unmapped-rendered-component"
  return re.sub(r"\s+", " ", value[:180])


def severity_for_check(check: str, route: str, viewport: int | str) -> str:
  width = int(viewport)
  if check in {"viewportCorrectness", "live404Verification"}:
    return "P0"
  if route in CRITICAL_ROUTES and check in {"ctaContinuity", "hamburgerNavigation", "overflow"} and width <= 768:
    return "P0"
  if check == "accessibilityCompliance" and route in CRITICAL_ROUTES and width <= 768:
    return "P1"
  p1_checks = {
    "touchTargetUsability",
    "dynamicResizeReflow",
    "formUsability",
    "accessibilityCompliance",
    "imageResponsiveness",
    "tableComparisonHandling",
    "typographyReadability",
    "responsiveCoverage",
  }
  if check in p1_checks:
    return "P1"
  return "P2"


def worse_severity(left: str, right: str) -> str:
  return left if SEVERITY_ORDER.get(left, 99) <= SEVERITY_ORDER.get(right, 99) else right


def route_source_path(route: str, repo_root: Path = REPO_ROOT) -> str:
  if route == LIVE_404_ROUTE:
    candidate = repo_root / "404.html"
    return "404.html" if candidate.exists() else "live route only - no static 404.html anchor found"
  if route in {"", "/"}:
    return "index.html"
  candidate = repo_root / route.strip("/") / "index.html"
  if candidate.exists():
    return candidate.relative_to(repo_root).as_posix()
  html_candidate = repo_root / f"{route.strip('/')}.html"
  if html_candidate.exists():
    return html_candidate.relative_to(repo_root).as_posix()
  return f"{route.strip('/') or 'index'}/index.html (not found in repository snapshot)"


def source_anchor_candidates(anchor: str | None) -> list[str]:
  raw = str(anchor or "").strip()
  if not raw:
    return []
  candidates = [raw]
  if raw.startswith("."):
    token = raw[1:].split()[0].split(":")[0]
    candidates.extend([f".{token}", token, f'class="{token}', f"class='{token}"])
  elif raw.startswith("#"):
    token = raw[1:].split()[0].split(":")[0]
    candidates.extend([f"#{token}", f'id="{token}"', f"id='{token}'"])
  return [item for item in dict.fromkeys(candidates) if item]


def snippet_around(text: str, needle: str, radius: int = 420) -> str | None:
  pos = text.find(needle)
  if pos < 0:
    return None
  start = max(0, pos - radius)
  end = min(len(text), pos + len(needle) + radius)
  snippet = text[start:end].strip()
  return snippet[:1200]


def source_snippet_for_anchor(route: str, anchor: str | None, repo_root: Path = REPO_ROOT, check: str | None = None) -> dict[str, Any]:
  route_path = route_source_path(route, repo_root)
  route_candidates = [] if "not found" in route_path or "live route only" in route_path else [route_path]
  shared_candidates = [
    "assets/partials/header.html",
    "assets/css/site.css",
    "assets/js/site.js",
    "assets/js/main.js",
    "assets/partials/head.html",
    "assets/partials/footer.html",
  ]
  if check in {"hamburgerNavigation", "dynamicResizeReflow"}:
    candidate_paths = ["assets/partials/header.html", "assets/js/site.js", "assets/css/site.css", *route_candidates]
  elif check in {"overflow", "responsiveCoverage", "touchTargetUsability", "typographyReadability", "imageResponsiveness", "tableComparisonHandling", "formUsability", "accessibilityCompliance"}:
    candidate_paths = [*route_candidates, "assets/partials/header.html", "assets/partials/footer.html", "assets/css/site.css", "assets/js/site.js"]
  elif check == "ctaContinuity":
    candidate_paths = [*route_candidates, "assets/partials/header.html", "assets/css/site.css", "assets/js/site.js"]
  elif check == "live404Verification":
    candidate_paths = ["404.html", *route_candidates, "assets/css/site.css", "assets/partials/header.html"]
  else:
    candidate_paths = [*route_candidates, *shared_candidates]
  needles = source_anchor_candidates(anchor)
  for relative in dict.fromkeys(candidate_paths):
    path = repo_root / relative
    if not path.exists() or path.is_dir():
      continue
    content = read_text_preview(path, 250_000)
    if not needles:
      return {
        "available": True,
        "filePath": relative,
        "snippet": content[:1000],
        "matchType": "route-source-preview",
      }
    for needle in needles:
      snippet = snippet_around(content, needle)
      if snippet:
        return {
          "available": True,
          "filePath": relative,
          "snippet": snippet,
          "matchType": f"anchor match: {needle}",
        }
  return {
    "available": False,
    "filePath": route_path,
    "reasonExactReplacementUnavailable": (
      "The rendered browser evidence did not map deterministically to an exact stable source snippet in this repository "
      "snapshot. No line number or replacement code has been invented."
    ),
  }


def group_key_for_issue(issue: dict[str, Any]) -> tuple[str, str, str]:
  anchor = normalise_anchor(issue.get("bestAvailableCodeAnchor") or issue.get("selectorComponentCodeAnchor"))
  check = str(issue.get("check") or "mobileUx")
  template = str(issue.get("templateFamily") or detect_template_family(issue.get("route") or "/"))
  shared_component_checks = {
    "hamburgerNavigation",
    "ctaContinuity",
    "overflow",
    "typographyReadability",
    "imageResponsiveness",
    "touchTargetUsability",
    "dynamicResizeReflow",
    "accessibilityCompliance",
  }
  if check in shared_component_checks and anchor != "unmapped-rendered-component":
    template = "shared-component"
  return (check, template, anchor)


def build_issues(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
  pending: list[dict[str, Any]] = []
  for record in records:
    failed = [name for name, status in record.get("checks", {}).items() if status == "FAIL"]
    for check in failed:
      route = record["route"]
      severity = severity_for_check(check, route, record["viewport"])
      remediation = remediation_for_check(check, record)
      pending.append({
        "issueId": f"MUX-{len(pending) + 1:03d}",
        "groupId": None,
        "exactUrlOrFilePath": record["url"],
        "route": route,
        "viewport": record["viewport"],
        "templateFamily": record.get("templateFamily") or detect_template_family(route),
        "check": check,
        "defectDescription": f"{check} failed during rendered mobile execution.",
        "evidenceLabel": "Observed Live (mobile)",
        "severity": severity,
        "consequence": "Mobile users may hit layout, navigation, readability, or conversion friction.",
        "exactRemediation": remediation,
        "ownerClass": "Website frontend / static site implementation",
        "acceptanceCriteria": f"{check} returns PASS for {route} at {record['viewport']}px and any failure screenshot is superseded by a passing screenshot.",
        "verificationMethod": "Rerun POST /audits/mobile-ux/run and confirm execution.json plus mandatory-mobile-scorecard.json show PASS for the affected route, viewport, and check.",
        "screenshotRefs": record.get("screenshotRefs", []),
        "bestAvailableCodeAnchor": record.get("selectorComponentCodeAnchor") or "Best available rendered component anchor recorded in execution details",
        "selectorComponentCodeAnchor": record.get("selectorComponentCodeAnchor"),
        "affectedFilePath": route_source_path(route),
      })

  key_to_group: dict[tuple[str, str, str], str] = {}
  for issue in pending:
    key = group_key_for_issue(issue)
    if key not in key_to_group:
      key_to_group[key] = f"MUX-G{len(key_to_group) + 1:03d}"
    issue["groupId"] = key_to_group[key]
  return pending


def root_cause_groups_document(issues: list[dict[str, Any]], records: list[dict[str, Any]] | None = None, summary: dict[str, Any] | None = None) -> dict[str, Any]:
  grouped: dict[str, list[dict[str, Any]]] = {}
  for issue in issues:
    grouped.setdefault(str(issue.get("groupId") or "MUX-G000"), []).append(issue)

  groups = []
  for group_id in sorted(grouped):
    group_issues = grouped[group_id]
    checks = sorted({str(issue.get("check")) for issue in group_issues if issue.get("check")})
    routes = sorted({str(issue.get("route")) for issue in group_issues if issue.get("route")})
    route_families = sorted({str(issue.get("templateFamily")) for issue in group_issues if issue.get("templateFamily")})
    viewports = sorted({int(issue.get("viewport")) for issue in group_issues if str(issue.get("viewport", "")).isdigit()})
    severity = "P3"
    for issue in group_issues:
      severity = worse_severity(str(issue.get("severity") or "P3"), severity)
    screenshots = []
    seen_screens = set()
    for issue in group_issues:
      for ref in issue.get("screenshotRefs", []):
        key = ref.get("relativePath") or ref.get("publicUrl")
        if key and key not in seen_screens:
          seen_screens.add(key)
          screenshots.append(ref)
    first = group_issues[0]
    anchor = first.get("bestAvailableCodeAnchor") or first.get("selectorComponentCodeAnchor") or "Best available rendered component anchor recorded in details"
    source = source_snippet_for_anchor(str(first.get("route") or "/"), str(anchor), check=checks[0] if checks else None)
    groups.append({
      "groupId": group_id,
      "title": CHECK_GROUP_TITLES.get(checks[0], "Shared mobile UX defect") if len(checks) == 1 else "Shared mobile UX defect cluster",
      "affectedRouteFamilies": route_families,
      "affectedRoutes": routes,
      "affectedUrlCount": len(routes),
      "affectedViewportRange": f"{min(viewports)}-{max(viewports)}px" if viewports else "not recorded",
      "failedMetricTypes": checks,
      "severity": severity,
      "evidenceLabel": "Observed Live (mobile)",
      "representativeScreenshots": screenshots[:6],
      "bestAvailableCodeAnchor": anchor,
      "bestAvailableSource": source,
      "consequence": first.get("consequence"),
      "exactRemediation": first.get("exactRemediation"),
      "acceptanceCriteria": f"All linked issues in {group_id} return PASS in mandatory-mobile-scorecard.json across affected routes and viewport bands.",
      "verificationMethod": "Rerun the Mobile UX hard-gate workflow and compare execution.json, screenshot-manifest.json, and mandatory-mobile-scorecard.json for the linked group issue IDs.",
      "linkedIssueIds": [issue.get("issueId") for issue in group_issues],
      "detailedAppendixReference": "repository-issue-appendix.json",
    })
  return {
    "auditType": "mobile-ux",
    "sessionId": summary.get("sessionId") if summary else None,
    "reportPrefix": summary.get("reportPrefix") if summary else None,
    "groupCount": len(groups),
    "groups": groups,
    "groupingPolicy": (
                          "Deterministic grouping by failed metric, template/shared-component family, and best available rendered "
                          "selector/component anchor. Raw per-viewport records remain in execution.json and "
                          "mandatory-mobile-scorecard.json."
                      ),
    "generatedAt": utc_now(),
  }


def executive_theme_key_for_group(group: dict[str, Any]) -> str:
  checks = group.get("failedMetricTypes") or []
  for check in checks:
    key = CHECK_TO_EXECUTIVE_THEME.get(str(check))
    if key:
      return key
  return "layout"


def executive_themes_document(root_groups_doc: dict[str, Any], summary: dict[str, Any] | None = None) -> dict[str, Any]:
  buckets: dict[str, list[dict[str, Any]]] = {}
  for group in root_groups_doc.get("groups", []):
    buckets.setdefault(executive_theme_key_for_group(group), []).append(group)

  themes = []
  for key, groups in buckets.items():
    definition = EXECUTIVE_THEME_DEFINITIONS.get(key, EXECUTIVE_THEME_DEFINITIONS["layout"])
    severities = [str(group.get("severity") or "P3") for group in groups]
    severity = "P3"
    for item in severities:
      severity = worse_severity(item, severity)
    route_families = sorted({family for group in groups for family in (group.get("affectedRouteFamilies") or [])})
    routes = sorted({route for group in groups for route in (group.get("affectedRoutes") or [])})
    viewports = []
    for group in groups:
      match = re.findall(r"\d+", str(group.get("affectedViewportRange") or ""))
      viewports.extend(int(item) for item in match)
    metrics = sorted({metric for group in groups for metric in (group.get("failedMetricTypes") or [])})
    screenshots = []
    seen = set()
    for group in sorted(groups, key=lambda item: (SEVERITY_ORDER.get(str(item.get("severity") or "P3"), 9), -int(item.get("affectedUrlCount") or 0), str(item.get("groupId")))):
      for ref in group.get("representativeScreenshots", []):
        keyref = ref.get("relativePath") or ref.get("publicUrl")
        if keyref and keyref not in seen:
          seen.add(keyref)
          screenshots.append(ref)
    primary_groups = sorted(groups, key=lambda item: (SEVERITY_ORDER.get(str(item.get("severity") or "P3"), 9), -int(item.get("affectedUrlCount") or 0), str(item.get("groupId"))))[:8]
    themes.append({
      "themeId": f"MUX-T{len(themes) + 1:02d}",
      "themeKey": key,
      "title": definition["title"],
      "severity": severity,
      "affectedRouteFamilies": route_families,
      "affectedUrlCount": len(routes),
      "affectedViewportRange": f"{min(viewports)}-{max(viewports)}px" if viewports else "not recorded",
      "failedMetricTypes": metrics,
      "technicalGroupCount": len(groups),
      "linkedGroupIds": [group.get("groupId") for group in groups],
      "primaryGroupIds": [group.get("groupId") for group in primary_groups],
      "representativeScreenshots": screenshots[:5],
      "executiveConsequence": executive_consequence_for_theme(key, severity, len(routes)),
      "remediationProgramme": definition["programme"],
      "acceptanceCriteria": f"All linked technical groups for {definition['title']} return PASS across their affected routes and viewport ranges; no active P0/P1 issues remain for this theme.",
      "verificationMethod": "Rerun Mobile UX hard-gate and compare execution.json, mandatory-mobile-scorecard.json, screenshot-manifest.json, and responsive-fix-appendix.json for the linked groups.",
      "detailedAppendixReference": "repository-issue-appendix.json and responsive-fix-appendix.json",
    })
  themes.sort(key=lambda item: (SEVERITY_ORDER.get(item["severity"], 9), -int(item["affectedUrlCount"]), item["title"]))
  return {
    "auditType": "mobile-ux",
    "sessionId": summary.get("sessionId") if summary else None,
    "reportPrefix": summary.get("reportPrefix") if summary else None,
    "themeCount": len(themes),
    "themes": themes[:EXECUTIVE_THEME_LIMIT],
    "allThemeCountBeforeLimit": len(themes),
    "policy": "Executive themes aggregate deterministic technical root-cause groups into board-level remediation programmes. Technical groups and raw viewport records remain in JSON appendices.",
    "generatedAt": utc_now(),
  }


def executive_consequence_for_theme(theme_key: str, severity: str, affected_url_count: int) -> str:
  prefix = "Blocks credible mobile release" if severity == "P0" else "Creates material mobile remediation risk" if severity == "P1" else "Creates follow-up mobile quality risk"
  detail = {
    "navigation": "because users may be unable to open, close, or recover the core mobile menu reliably.",
    "conversion": "because mobile users may lose the buy, newsletter, contact, or next-step path.",
    "layout": "because layout overflow or breakpoint failure undermines trust and usability on rendered pages.",
    "readability": "because content becomes harder to scan, understand, or act on at mobile widths.",
    "media": "because visual assets and book imagery can damage perceived quality when clipped or distorted.",
    "tables": "because wide comparison content can become inaccessible or clipped on mobile.",
    "routing": "because error/recovery states can lose navigation or conversion continuity.",
  }.get(theme_key, "because repeated rendered evidence shows shared mobile implementation risk.")
  return f"{prefix} across {affected_url_count} affected rendered URL(s) {detail}"


def screenshot_manifest_document(records: list[dict[str, Any]], summary: dict[str, Any] | None = None) -> dict[str, Any]:
  entries = []
  seen = set()
  for record in records:
    failed = any(status == "FAIL" for status in record.get("checks", {}).values())
    for ref in record.get("screenshotRefs", []):
      relative = ref.get("relativePath")
      if not relative or relative in seen:
        continue
      seen.add(relative)
      entries.append({
        "relativePath": relative,
        "publicUrl": ref.get("publicUrl"),
        "route": record.get("route"),
        "url": record.get("url"),
        "viewport": record.get("viewport"),
        "templateFamily": record.get("templateFamily"),
        "evidenceType": "rendered FAIL" if failed else "rendered PASS confirmation",
      })
  return {
    "auditType": "mobile-ux",
    "sessionId": summary.get("sessionId") if summary else None,
    "reportPrefix": summary.get("reportPrefix") if summary else None,
    "totalScreenshots": len(entries),
    "screenshots": entries,
    "policy": "Screenshots are required for every rendered FAIL and for key rendered PASS confirmations at mobile widths.",
    "generatedAt": utc_now(),
  }


def responsive_coverage_status(record: dict[str, Any]) -> str:
  checks = record.get("checks", {})
  if checks.get("overflow") == "PASS" and checks.get("dynamicResizeReflow") == "PASS":
    return "PASS"
  return "FAIL"


def mandatory_mobile_scorecard_document(records: list[dict[str, Any]], summary: dict[str, Any]) -> dict[str, Any]:
  rows = []
  for record in records:
    checks = record.get("checks", {})
    rows.append({
      "url": record.get("url"),
      "route": record.get("route"),
      "templateFamily": record.get("templateFamily"),
      "viewport": record.get("viewport"),
      "viewportCorrectness": checks.get("viewportCorrectness"),
      "responsiveCoverage": checks.get("responsiveCoverage") or responsive_coverage_status(record),
      "overflow": checks.get("overflow"),
      "touchTargetUsability": checks.get("touchTargetUsability"),
      "hamburgerNavigation": checks.get("hamburgerNavigation"),
      "dynamicResizeReflow": checks.get("dynamicResizeReflow"),
      "ctaContinuity": checks.get("ctaContinuity"),
      "typographyReadability": checks.get("typographyReadability"),
      "imageResponsiveness": checks.get("imageResponsiveness"),
      "formUsability": checks.get("formUsability"),
      "accessibilityCompliance": checks.get("accessibilityCompliance"),
      "tableComparisonHandling": checks.get("tableComparisonHandling"),
      "screenshotRefs": record.get("screenshotRefs", []),
      "defectSummary": record.get("defectSummary", ""),
      "selectorComponentCodeAnchor": record.get("selectorComponentCodeAnchor"),
    })
  return {
    "auditType": "mobile-ux",
    "sessionId": summary.get("sessionId"),
    "reportPrefix": summary.get("reportPrefix"),
    "requiredViewports": VIEWPORTS,
    "summaryTotals": pass_fail_totals(records),
    "mobileQualityScore": summary.get("mobileQualityScore"),
    "mobileFailCount": summary.get("mobileFailureCount"),
    "mobileScreenshotCount": summary.get("screenshotCount"),
    "rows": rows,
    "generatedAt": utc_now(),
  }


def focused_page_appendix_document(summary: dict[str, Any], records: list[dict[str, Any]], issues: list[dict[str, Any]]) -> dict[str, Any]:
  by_route = []
  for route in sorted({record.get("route") for record in records}):
    route_records = [record for record in records if record.get("route") == route]
    route_issues = [issue for issue in issues if issue.get("route") == route]
    screenshots = [ref for record in route_records for ref in record.get("screenshotRefs", [])]
    by_route.append({
      "route": route,
      "url": route_records[0].get("url") if route_records else "",
      "templateFamily": route_records[0].get("templateFamily") if route_records else detect_template_family(route or "/"),
      "viewportRuns": len(route_records),
      "viewports": sorted(record.get("viewport") for record in route_records),
      "failures": sum(1 for record in route_records if any(status == "FAIL" for status in record.get("checks", {}).values())),
      "issueIds": [issue.get("issueId") for issue in route_issues],
      "groupIds": sorted({str(issue.get("groupId")) for issue in route_issues if issue.get("groupId")}),
      "screenshotRefs": screenshots,
    })
  return {
    "auditType": "mobile-ux",
    "sessionId": summary.get("sessionId"),
    "reportPrefix": summary.get("reportPrefix"),
    "focusedPagesAudited": summary.get("focusedPagesAudited"),
    "routes": by_route,
    "generatedAt": utc_now(),
  }


def repository_issue_appendix_document(summary: dict[str, Any], issues: list[dict[str, Any]]) -> dict[str, Any]:
  return {
    "auditType": "mobile-ux",
    "sessionId": summary.get("sessionId"),
    "reportPrefix": summary.get("reportPrefix"),
    "issueCount": len(issues),
    "groupCount": len({issue.get("groupId") for issue in issues if issue.get("groupId")}),
    "issues": issues,
    "generatedAt": utc_now(),
  }


def responsive_fix_appendix_document(summary: dict[str, Any], issues: list[dict[str, Any]], records: list[dict[str, Any]] | None = None) -> dict[str, Any]:
  groups = root_cause_groups_document(issues, records or [], summary)["groups"]
  root_doc = {"groups": groups}
  theme_doc = executive_themes_document(root_doc, summary)
  group_to_theme = {
    group_id: theme
    for theme in theme_doc.get("themes", [])
    for group_id in theme.get("linkedGroupIds", [])
  }
  rows = []
  for group in groups:
    if group.get("severity") not in {"P0", "P1"}:
      continue
    source = group.get("bestAvailableSource") if isinstance(group.get("bestAvailableSource"), dict) else {}
    snippets_available = bool(source.get("available"))
    current = source.get("snippet") if snippets_available else source.get("reasonExactReplacementUnavailable")
    first_issue = next((issue for issue in issues if issue.get("issueId") in group.get("linkedIssueIds", [])), {})
    theme = group_to_theme.get(group.get("groupId"), {})
    patch_instruction = group.get("exactRemediation") or "Fix the affected responsive component and verify the same route/viewport passes."
    rows.append({
      "fixId": f"FIX-{group.get('groupId')}",
      "linkedThemeId": theme.get("themeId"),
      "linkedThemeTitle": theme.get("title"),
      "linkedGroupId": group.get("groupId"),
      "linkedIssueIds": group.get("linkedIssueIds", []),
      "severity": group.get("severity"),
      "affectedFilePath": source.get("filePath") or first_issue.get("affectedFilePath") or first_issue.get("exactUrlOrFilePath"),
      "bestAvailableCodeAnchor": group.get("bestAvailableCodeAnchor"),
      "currentCodeOrClosestRelevantSnippet": current,
      "proposedReplacementCodeOrPatchInstruction": (
        "Exact replacement code is unavailable because the rendered failure cannot be deterministically mapped to a single stable source block. "
        f"Best available manual patch instruction: {patch_instruction}"
      ) if not snippets_available else (
        f"Patch the shown source block using the smallest CSS/HTML/JS change that satisfies this rendered acceptance contract: {patch_instruction}"
      ),
      "cssJsTemplateAreaAffected": CHECK_TO_TECHNICAL_AREA.get((group.get("failedMetricTypes") or [""])[0], "Website frontend"),
      "effortEstimate": "M (2-8 hrs)" if group.get("severity") == "P0" else "S (<2 hrs)",
      "riskLevel": "High" if group.get("severity") == "P0" else "Medium",
      "acceptanceCriteria": group.get("acceptanceCriteria"),
      "viewportRetestSteps": [
        f"Rerun Mobile UX audit and filter mandatory-mobile-scorecard.json for linked group {group.get('groupId')}.",
        f"Retest affected viewport band {group.get('affectedViewportRange')} on affected route families: {', '.join(group.get('affectedRouteFamilies') or [])}.",
        f"Confirm failed metric(s) {', '.join(group.get('failedMetricTypes') or [])} return PASS for every linked issue ID.",
        "Confirm screenshot-manifest.json contains fresh passing evidence or the old failure screenshots are no longer linked from active failures.",
      ],
      "screenshotReferences": group.get("representativeScreenshots", []),
      "manualRemediationReason": None if snippets_available else source.get("reasonExactReplacementUnavailable"),
      "verificationMethod": group.get("verificationMethod"),
    })
  rows.sort(key=lambda row: (SEVERITY_ORDER.get(str(row.get("severity") or "P3"), 9), str(row.get("linkedThemeTitle") or ""), str(row.get("linkedGroupId") or "")))
  return {
    "auditType": "mobile-ux",
    "sessionId": summary.get("sessionId"),
    "reportPrefix": summary.get("reportPrefix"),
    "rows": rows,
    "rowPolicy": "Every verified P0/P1 technical root-cause group gets an actionable remediation contract. HTML previews are capped for readability; this JSON contains the complete list.",
    "generatedAt": utc_now(),
  }


def accessibility_appendix_document(summary: dict[str, Any], records: list[dict[str, Any]], issues: list[dict[str, Any]]) -> dict[str, Any]:
  rows = []
  for record in records:
    accessibility = (record.get("details") or {}).get("accessibility")
    if not isinstance(accessibility, dict):
      continue
    rows.append({
      "route": record.get("route"),
      "url": record.get("url"),
      "viewport": record.get("viewport"),
      "status": (record.get("checks") or {}).get("accessibilityCompliance"),
      "issueCount": accessibility.get("issueCount", 0),
      "issues": accessibility.get("issues", []),
      "standard": accessibility.get("standard", "WCAG 2.2 AA evidence sweep"),
      "legalMapping": accessibility.get("legalMapping", []),
    })
  issue_refs = [issue for issue in issues if issue.get("check") == "accessibilityCompliance"]
  return {
    "auditType": "mobile-ux",
    "phase": "5C",
    "skill": "accessibility-audit",
    "standard": "WCAG 2.2 AA with WCAG 2.1 AA compatibility mapping",
    "legalStandards": ["WCAG 2.1/2.2 AA", "ADA", "EAA", "Section 508", "AODA"],
    "automationMode": "rendered evidence/report-first; safe remediation remains PR-gated",
    "sessionId": summary.get("sessionId"),
    "reportPrefix": summary.get("reportPrefix"),
    "routeViewportRows": rows,
    "failingRows": [row for row in rows if row.get("status") == "FAIL"],
    "issueRefs": issue_refs,
    "hardBlockers": [
      "interactive element without accessible name",
      "visible image without alt decision",
      "visible form field without associated label",
      "generic link text on primary journey",
      "heading-order jumps that harm structure",
    ],
    "generatedAt": utc_now(),
  }


def report_json_document(
  summary: dict[str, Any],
  records: list[dict[str, Any]],
  issues: list[dict[str, Any]],
  coverage: dict[str, Any],
  reconciliation: dict[str, Any],
  artefacts: dict[str, str] | None = None,
) -> dict[str, Any]:
  root_groups = root_cause_groups_document(issues, records, summary)
  executive_themes = executive_themes_document(root_groups, summary)
  return {
    "auditType": "mobile-ux",
    "schemaVersion": "mobile-ux-hard-gate-v5.1-executive-synthesis",
    "status": summary.get("status"),
    "auditCompletionState": summary.get("auditCompletionState"),
    "hardGateBlocked": bool(summary.get("hardGateBlocked")),
    "sessionId": summary.get("sessionId"),
    "reportPrefix": summary.get("reportPrefix"),
    "releaseVerdict": summary.get("releaseVerdict"),
    "mobileQualityScore": summary.get("mobileQualityScore"),
    "confidenceModel": summary.get("confidenceModel"),
    "summary": summary,
    "coverage": coverage,
    "reconciliation": reconciliation,
    "executiveThemes": executive_themes,
    "rootCauseGroups": root_groups,
    "issueSummaries": [
      {
        "issueId": issue.get("issueId"),
        "groupId": issue.get("groupId"),
        "severity": issue.get("severity"),
        "route": issue.get("route"),
        "viewport": issue.get("viewport"),
        "check": issue.get("check"),
        "evidenceLabel": issue.get("evidenceLabel"),
        "bestAvailableCodeAnchor": issue.get("bestAvailableCodeAnchor"),
      }
      for issue in issues
    ],
    "execution": {
      "records": records,
      "rawRecordsPolicy": "Full raw per-route and per-viewport Mobile Execution Records are intentionally kept in report.json/execution.json and summarised, not dumped, in report.html.",
    },
    "issues": issues,
    "appendixLinks": artefacts or summary.get("artefactUrls") or {},
    "appendices": {
      "screenshotManifest": screenshot_manifest_document(records, summary),
      "focusedPageAppendix": focused_page_appendix_document(summary, records, issues),
      "repositoryIssueAppendix": repository_issue_appendix_document(summary, issues),
      "mandatoryMobileScorecard": mandatory_mobile_scorecard_document(records, summary),
      "responsiveFixAppendix": responsive_fix_appendix_document(summary, issues, records),
      "accessibilityAppendix": accessibility_appendix_document(summary, records, issues),
    },
    "evidencePolicy": {
      "allowedLabels": [
        "Observed Live",
        "Observed Live (mobile)",
        "Observed in Markup",
        "Observed in Repository",
        "Cross-Source Mismatch",
        "Reasoned Inference",
      ],
      "scoringRule": "No score or release verdict is emitted unless Stage 3 rendered mobile execution is complete.",
      "unsupportedClaimRule": "Visual design, cover-art, brand, and tone claims are not marked FAIL unless deterministic evidence directly supports the exact claim.",
    },
    "generatedAt": utc_now(),
  }

def coverage_document(routes: list[str], records: list[dict[str, Any]], stage3_blocks: list[dict[str, str]], required_routes: list[dict[str, str]]) -> dict[str, Any]:
  by_route = []
  for route in routes:
    route_records = [record for record in records if record["route"] == route]
    by_route.append({
      "route": route,
      "templateFamily": detect_template_family(route),
      "requiredReason": next((item["reason"] for item in required_routes if item["route"] == route), "required mobile UX route"),
      "viewportRuns": len(route_records),
      "viewports": sorted(record["viewport"] for record in route_records),
      "failures": sum(1 for record in route_records if any(status == "FAIL" for status in record.get("checks", {}).values())),
    })
  return {
    "stage": "Stage 3 Mandatory Rendered Mobile UX Execution",
    "requiredViewports": VIEWPORTS,
    "requiredRoutes": required_routes,
    "routesExecuted": by_route,
    "stage3Blocks": stage3_blocks,
    "skippedRequiredTasksCount": len(stage3_blocks),
    "complete": len(stage3_blocks) == 0,
    "generatedAt": utc_now(),
  }


def reconciliation_document(preflight_data: dict[str, Any]) -> dict[str, Any]:
  mismatch = preflight_data["repository"].get("viewportComparison", "")
  mismatches = [] if mismatch == "VIEWPORT MATCH CONFIRMED" else [{
    "mismatchId": "MUX-MISMATCH-001",
    "intendedState": "Workbook and repository pages should be served with usable mobile viewport metadata.",
    "implementedState": preflight_data["repository"].get("viewportComparison"),
    "liveState": preflight_data["liveHomepage"].get("viewport"),
    "riskOwner": "Website frontend",
    "remediationOwner": "Website repository",
  }]
  return {
    "sourceOfTruthHierarchy": ["Workbook", "Repository", "Live site", "Benchmark/reference pages", "Prompt process discipline"],
    "crossSourceMismatches": mismatches,
    "crossSourceMismatchCount": len(mismatches),
    "generatedAt": utc_now(),
  }


def html_badge(status: str) -> str:
  css = "pass" if status == "PASS" else "fail" if status in {"FAIL", "BLOCKED"} else "warn"
  return f"<span class='badge {css}'>{escape(status)}</span>"


def html_list(items: list[Any]) -> str:
  if not items:
    return "<p class='muted'>None recorded.</p>"
  return "<ul>" + "".join(f"<li>{escape(str(item))}</li>" for item in items[:40]) + "</ul>"


def link_for_ref(ref: dict[str, str | None]) -> str:
  rel = escape(str(ref.get("relativePath") or ""))
  public = ref.get("publicUrl")
  if public:
    return f"<a href='{escape(str(public))}'>{rel}</a>"
  return rel or "—"



def status_text(value: Any) -> str:
  if isinstance(value, dict):
    return str(value.get("status") or "BLOCKED")
  return str(value)


def status_evidence(value: Any) -> str:
  if isinstance(value, dict):
    return str(value.get("evidence") or value.get("source") or "")
  return ""


def report_html(summary: dict[str, Any], records: list[dict[str, Any]], artefacts: dict[str, str], issues: list[dict[str, Any]], coverage: dict[str, Any], reconciliation: dict[str, Any]) -> str:
  totals = pass_fail_totals(records)
  score = summary.get("mobileQualityScore")
  verdict = summary.get("releaseVerdict")
  root_groups_doc = root_cause_groups_document(issues, records, summary)
  root_groups = root_groups_doc["groups"]
  executive_themes_doc = executive_themes_document(root_groups_doc, summary)
  executive_themes = executive_themes_doc["themes"]
  critical_groups = [group for group in root_groups if group.get("severity") == "P0"]
  p1_groups = [group for group in root_groups if group.get("severity") == "P1"]
  confidence = summary.get("confidenceModel") or {}

  score_rows = "".join(
    f"<tr><td>{escape(name)}</td><td>{weight}</td><td>{escape(str(value))}</td><td>{escape(note)}</td></tr>"
    for name, weight, value, note in summary["weightedScorecard"]
  )

  confidence_rows = "".join(
    f"<tr><td>{escape(str(key))}</td><td>{escape(str(value.get('status') if isinstance(value, dict) else value))}</td>"
    f"<td>{escape(str(value.get('evidence') if isinstance(value, dict) else ''))}</td></tr>"
    for key, value in confidence.items()
  ) or "<tr><td colspan='3'>Confidence model was not supplied.</td></tr>"

  accessibility_doc = accessibility_appendix_document(summary, records, issues)
  accessibility_rows = "".join(
    f"<tr><td>{escape(str(row.get('route')))}</td><td>{escape(str(row.get('viewport')))}px</td>"
    f"<td>{html_badge(str(row.get('status') or 'N/A'))}</td><td>{escape(str(row.get('issueCount') or 0))}</td>"
    f"<td>{escape('; '.join(str(issue.get('message')) for issue in (row.get('issues') or [])[:3]))}</td></tr>"
    for row in accessibility_doc.get('routeViewportRows', [])[:40]
  ) or "<tr><td colspan='5'>No accessibility rows recorded.</td></tr>"

  theme_rows = []
  for theme in executive_themes:
    screenshots = "<br>".join(link_for_ref(ref) for ref in theme.get("representativeScreenshots", [])) or "—"
    theme_rows.append(
      f"<tr><td><code>{escape(str(theme['themeId']))}</code></td><td>{escape(str(theme['title']))}</td>"
      f"<td>{escape(str(theme['severity']))}</td><td>{escape(str(theme.get('technicalGroupCount')))}</td>"
      f"<td>{escape(str(theme.get('affectedUrlCount')))}</td><td>{escape(str(theme.get('affectedViewportRange')))}</td>"
      f"<td>{escape(', '.join(theme.get('failedMetricTypes') or []))}</td>"
      f"<td>{escape(str(theme.get('executiveConsequence')))}</td>"
      f"<td>{escape(str(theme.get('remediationProgramme')))}</td>"
      f"<td>{escape(', '.join(str(item) for item in theme.get('primaryGroupIds') or []))}</td>"
      f"<td>{screenshots}</td></tr>"
    )

  technical_group_rows = []
  sorted_groups = sorted(
    root_groups,
    key=lambda item: (SEVERITY_ORDER.get(str(item.get("severity") or "P3"), 9), -int(item.get("affectedUrlCount") or 0), str(item.get("groupId") or "")),
  )
  for group in sorted_groups[:TECHNICAL_GROUP_PREVIEW_LIMIT]:
    source = group.get("bestAvailableSource") if isinstance(group.get("bestAvailableSource"), dict) else {}
    source_label = source.get("filePath") or group.get("bestAvailableCodeAnchor") or "—"
    technical_group_rows.append(
      f"<tr><td><code>{escape(str(group['groupId']))}</code></td><td>{escape(str(group['title']))}</td>"
      f"<td>{escape(str(group['severity']))}</td><td>{escape(', '.join(group.get('affectedRouteFamilies') or []))}</td>"
      f"<td>{escape(str(group.get('affectedUrlCount')))}</td><td>{escape(str(group.get('affectedViewportRange')))}</td>"
      f"<td>{escape(', '.join(group.get('failedMetricTypes') or []))}</td><td>{escape(str(source_label))}</td>"
      f"<td>{escape(str(group.get('exactRemediation')))}</td></tr>"
    )


  capability_rows = "".join(
    f"<tr><td>{escape(key)}</td><td>{escape(str(value))}</td></tr>"
    for key, value in summary["preflight"]["capabilities"].items()
  )
  blocked_tests = summary["preflight"].get("capabilities", {}).get("blockedTests", [])
  blocked_rows = "".join(
    f"<tr><td>{escape(str(item.get('capability') or item.get('stage') or item.get('route') or 'mobile UX task'))}</td><td>{escape(str(item.get('reason') or item.get('blocker') or item))}</td></tr>"
    if isinstance(item, dict)
    else f"<tr><td>mobile UX task</td><td>{escape(str(item))}</td></tr>"
    for item in blocked_tests
  ) or "<tr><td colspan='2'>No blocked tests declared after capability probe.</td></tr>"
  mismatch_rows = "".join(
    f"<tr><td>{escape(item['mismatchId'])}</td><td>{escape(item['intendedState'])}</td>"
    f"<td>{escape(str(item['implementedState']))}</td><td>{escape(str(item['liveState']))}</td>"
    f"<td>{escape(item['remediationOwner'])}</td></tr>"
    for item in reconciliation["crossSourceMismatches"]
  ) or "<tr><td colspan='5'>No material cross-source mismatch recorded during preflight.</td></tr>"

  verification = summary["verificationMatrix"]
  verification_rows = "".join(
    f"<tr><td>{escape(name)}</td><td>{html_badge(status_text(value))}</td><td>{escape(status_evidence(value))}</td></tr>"
    for name, value in verification.items()
  )
  report_control = summary["reportControlBlock"]
  control_rows = "".join(f"<tr><td>{escape(key)}</td><td>{escape(str(value))}</td></tr>" for key, value in report_control.items())

  screenshot_manifest = screenshot_manifest_document(records, summary)
  screenshot_rows = "".join(
    f"<tr><td><code>{escape(str(item.get('relativePath')))}</code></td><td>{escape(str(item.get('route')))}</td>"
    f"<td>{escape(str(item.get('viewport')))}px</td><td>{escape(str(item.get('evidenceType')))}</td>"
    f"<td>{link_for_ref({'relativePath': item.get('relativePath'), 'publicUrl': item.get('publicUrl')})}</td></tr>"
    for item in screenshot_manifest["screenshots"][:80]
  ) or "<tr><td colspan='5'>No screenshot references were recorded.</td></tr>"

  focused_appendix = focused_page_appendix_document(summary, records, issues)
  focused_rows = "".join(
    f"<tr><td><code>{escape(str(row.get('route')))}</code></td><td>{escape(str(row.get('templateFamily')))}</td>"
    f"<td>{escape(str(row.get('viewportRuns')))}</td><td>{escape(str(row.get('failures')))}</td>"
    f"<td>{escape(', '.join(str(item) for item in row.get('groupIds') or []))}</td></tr>"
    for row in focused_appendix["routes"][:80]
  ) or "<tr><td colspan='5'>No focused page records were generated.</td></tr>"

  mandatory_scorecard = mandatory_mobile_scorecard_document(records, summary)
  family_counter: dict[tuple[str, str], dict[str, int]] = {}
  for row in mandatory_scorecard["rows"]:
    key = (str(row.get("templateFamily")), str(row.get("viewport")))
    family_counter.setdefault(key, {"runs": 0, "failRows": 0})
    family_counter[key]["runs"] += 1
    scorecard_checks = [
      "viewportCorrectness",
      "responsiveCoverage",
      "overflow",
      "touchTargetUsability",
      "hamburgerNavigation",
      "dynamicResizeReflow",
      "ctaContinuity",
      "typographyReadability",
      "imageResponsiveness",
      "formUsability",
      "tableComparisonHandling",
    ]
    if any(row.get(check) == "FAIL" for check in scorecard_checks):
      family_counter[key]["failRows"] += 1
  scorecard_rows = "".join(
    f"<tr><td>{escape(template)}</td><td>{escape(viewport)}px</td><td>{counts['runs']}</td><td>{counts['failRows']}</td></tr>"
    for (template, viewport), counts in sorted(family_counter.items())
  ) or "<tr><td colspan='4'>No rendered scorecard rows were recorded.</td></tr>"

  fix_appendix = responsive_fix_appendix_document(summary, issues, records)
  fix_rows = "".join(
    f"<tr><td><code>{escape(str(row.get('fixId')))}</code><br><small>{escape(str(row.get('linkedThemeId') or ''))}</small></td><td>{escape(str(row.get('severity')))}</td>"
    f"<td>{escape(str(row.get('linkedGroupId')))}<br><small>{escape(str(row.get('linkedThemeTitle') or ''))}</small></td>"
    f"<td>{escape(str(row.get('affectedFilePath')))}<br><small>{escape(str(row.get('cssJsTemplateAreaAffected') or ''))}</small></td>"
    f"<td>{escape(str(row.get('bestAvailableCodeAnchor')))}</td><td>{escape(str(row.get('proposedReplacementCodeOrPatchInstruction')))}"
    f"<br><small>{escape(str(row.get('manualRemediationReason') or 'Source snippet available where shown in JSON appendix.'))}</small></td>"
    f"<td>{escape(str(row.get('effortEstimate')))}<br><small>Risk: {escape(str(row.get('riskLevel')))}</small></td>"
    f"<td>{escape(' | '.join(str(step) for step in row.get('viewportRetestSteps') or []))}</td></tr>"
    for row in fix_appendix["rows"][:RESPONSIVE_FIX_PREVIEW_LIMIT]
  ) or "<tr><td colspan='8'>No P0/P1 responsive fixes were generated.</td></tr>"


  issue_preview_rows = "".join(
    f"<tr><td><code>{escape(str(issue.get('issueId')))}</code></td><td><code>{escape(str(issue.get('groupId')))}</code></td>"
    f"<td>{escape(str(issue.get('severity')))}</td><td>{escape(str(issue.get('route')))}<br><small>{escape(str(issue.get('viewport')))}px</small></td>"
    f"<td>{escape(str(issue.get('check')))}</td><td>{escape(str(issue.get('bestAvailableCodeAnchor')))}</td></tr>"
    for issue in issues[:50]
  ) or "<tr><td colspan='6'>No material repository issue recorded.</td></tr>"

  artefact_items = "".join(
    f"<li><a href=\"{escape(str(artefacts.get(name, '#')))}\">{escape(name)}</a></li>"
    for name in [
      "report.html",
      "report.json",
      "summary.json",
      "execution.json",
      "evidence.json",
      "preflight.json",
      "coverage.json",
      "screenshot-manifest.json",
      "focused-page-appendix.json",
      "repository-issue-appendix.json",
      "mandatory-mobile-scorecard.json",
      "responsive-fix-appendix.json",
    ]
  )

  body = (
             f"""
  <section class="cover">
    <h1>Jonathan Harris Mobile UX Hard-Gate Audit</h1>
    <p """
             f"""class="lead">Executive-grade rendered mobile UX report for """
             f"""<strong>{escape(summary['sessionId'])}</strong>.</p>
    <p>{html_badge(verdict)} <strong>Mobile quality """
             f"""score:</strong> {escape(str(score))}</p>
    <p class="section-note">The executive layer groups repeated """
             f"""viewport failures into root-cause findings. Raw per-viewport records remain in execution.json and the """
             f"""structured appendices.</p>
  </section>

  <section id="executive-summary">
    <h2>Executive summary</h2>
   """
             f""" <p>Stage 3 rendered mobile execution completed across {summary['renderedPages']} rendered URL(s) and """
             f"""{summary['viewportRuns']} viewport run(s). The run recorded {summary['mobileFailureCount']} failing viewport """
             f"""record(s), synthesised into {executive_themes_doc['themeCount']} executive theme(s) and """
             f"""{root_groups_doc['groupCount']} technical root-cause group(s).</p>
    <p><strong>Commercial """
             f"""decision:</strong> {escape(str(verdict))}. P0 technical groups: {len(critical_groups)}. P1 technical groups: """
             f"""{len(p1_groups)}. Screenshots retained: {summary['screenshotCount']}.</p>
  </section>

  <section """
             f"""id="scope-summary">
    <h2>Scope summary</h2>
    <table class="tight"><tbody>
      <tr><th>Workbook URL """
             f"""inventory</th><td>{escape(str(report_control.get('workbook URL inventory count')))}</td></tr>
      """
             f"""<tr><th>Primary URL count</th><td>{escape(str(report_control.get('primary URL count')))}</td></tr>
      """
             f"""<tr><th>Rendered mobile URLs """
             f"""checked</th><td>{escape(str(report_control.get('rendered mobile URLs checked')))}</td></tr>
      """
             f"""<tr><th>Focused pages audited</th><td>{escape(str(report_control.get('focused pages audited')))}</td></tr>
   """
             f"""   <tr><th>Exception sweep URLs """
             f"""checked</th><td>{escape(str(report_control.get('exception sweep URLs checked')))}</td></tr>
    """
             f"""</tbody></table>
  </section>

  <section id="preflight">
    <h2>Preflight evidence summary</h2>
    <p>Live """
             f"""homepage status: {escape(str(summary['preflight']['liveHomepage'].get('status')))}. Repository files """
             f"""reviewed: {escape(str(summary['preflight']['repository'].get('totalFiles')))}. Media queries: """
             f"""{escape(str(summary['preflight']['repository'].get('mediaQueryCount')))}. Container queries: """
             f"""{escape(str(summary['preflight']['repository'].get('containerQueryCount')))}.</p>
  </section>

  <section """
             f"""id="capabilities">
    <h2>Capability table</h2>
    <table><tbody>{capability_rows}</tbody></table>
  """
             f"""</section>

  <section id="blocked-tests">
    <h2>Blocked-tests list</h2>
    <table """
             f"""class="tight"><thead><tr><th>Capability/task</th><th>Evidence</th></tr></thead><tbody>{blocked_rows}</tbody></table>
"""
             f"""  </section>

  <section id="source-inventory">
    <h2>Source inventory</h2>
    <p>Workbook: """
             f"""{escape(summary['preflight']['workbook']['filename'])}; primary sheet: """
             f"""{escape(str(summary['preflight']['workbook'].get('primarySheet')))}; header row: """
             f"""{escape(str(summary['preflight']['workbook'].get('headerRow')))}.</p>
  </section>

  <section """
             f"""id="variance-register">
    <h2>Source-of-truth variance / mismatch register</h2>
    <table """
             f"""class="tight"><thead><tr><th>ID</th><th>Intended state</th><th>Repository state</th><th>Live """
             f"""state</th><th>Owner</th></tr></thead><tbody>{mismatch_rows}</tbody></table>
  </section>

  <section """
             f"""id="scorecard">
    <h2>Weighted scorecard</h2>
    """
             f"""<table><thead><tr><th>Dimension</th><th>Weight</th><th>Score</th><th>Evidence """
             f"""note</th></tr></thead><tbody>{score_rows}</tbody></table>
  </section>

  <section id="confidence">
    """
             f"""<h2>Confidence model</h2>
    <p>The model separates coverage, finding quality, scoring confidence, and """
             f"""release confidence so a blocked report cannot sit beside a cheerful unexplained 100.</p>
    """
             f"""<table><thead><tr><th>Confidence """
             f"""field</th><th>Status</th><th>Evidence</th></tr></thead><tbody>{confidence_rows}</tbody></table>
  </section>

"""
             f"""  <section id="accessibility-phase-5c">
    <h2>Phase 5C accessibility evidence</h2>
    <p>Accessibility is """
             f"""now checked inside the rendered Mobile UX hard gate against WCAG 2.2 AA with WCAG 2.1 AA compatibility """
             f"""mapping for ADA, EAA, Section 508 and AODA. This is deterministic evidence/report-first; safe remediation """
             f"""remains PR-gated.</p>
    <table """
             f"""class="tight"><thead><tr><th>Route</th><th>Viewport</th><th>Status</th><th>Issues</th><th>Example """
             f"""evidence</th></tr></thead><tbody>{accessibility_rows}</tbody></table>
  </section>

  <section """
             f"""id="evidence-labels">
    <h2>Evidence labels and claim control</h2>
    <p>Allowed evidence labels: Observed """
             f"""Live, Observed Live (mobile), Observed in Markup, Observed in Repository, Cross-Source Mismatch, and Reasoned """
             f"""Inference.</p>
    <p>Visual design, cover-art quality, brand quality, and content tone are not marked FAIL """
             f"""unless the rendered evidence directly supports that exact claim.</p>
  </section>

  <section """
             f"""id="release-verdict">
    <h2>Release verdict</h2>
    <p>{html_badge(verdict)}</p>
    """
             f"""<p>{escape(str(summary.get('releaseRationale') or 'Release verdict is determined from completed rendered Stage 3 mobile evidence and severity bands.'))}</p>
"""
             f"""  </section>

  <section id="critical-blockers">
    <h2>Executive blocker themes</h2>
    <p>Executive """
             f"""synthesis: {executive_themes_doc['themeCount']} board-level remediation theme(s) above """
             f"""{root_groups_doc['groupCount']} technical root-cause group(s). P0 technical groups: {len(critical_groups)}. """
             f"""P1 technical groups: {len(p1_groups)}.</p>
    <p class="section-note">This table is intentionally capped at """
             f"""systemic themes. Full technical root-cause groups and raw viewport evidence remain in JSON appendices.</p>
   """
             f""" <table><thead><tr><th>Theme</th><th>Title</th><th>Severity</th><th>Technical """
             f"""groups</th><th>URLs</th><th>Viewport range</th><th>Metrics</th><th>Executive consequence</th><th>Remediation """
             f"""programme</th><th>Primary group """
             f"""IDs</th><th>Screenshots</th></tr></thead><tbody>{''.join(theme_rows) or '<tr><td colspan="11">No executive blocker theme recorded.</td></tr>'}</tbody></table>
"""
             f"""  </section>

  <section id="root-cause-findings">
    <h2>Technical root-cause grouped findings</h2>
    """
             f"""<p>Grouping policy: {escape(root_groups_doc['groupingPolicy'])}</p>
    <p>Previewing top """
             f"""{TECHNICAL_GROUP_PREVIEW_LIMIT} technical groups by severity and blast radius. Full linked issue rows remain """
             f"""in repository-issue-appendix.json; full execution rows remain in execution.json.</p>
    <table """
             f"""class="tight"><thead><tr><th>Group</th><th>Title</th><th>Severity</th><th>Route """
             f"""families</th><th>URLs</th><th>Viewport """
             f"""range</th><th>Metrics</th><th>Anchor/source</th><th>Remediation</th></tr></thead><tbody>"""
             f"""{''.join(technical_group_rows) or '<tr><td colspan="9">No rendered mobile root-cause group recorded.</td></tr>'}"""
             f"""</tbody></table>
"""
             f"""  </section>

  <section id="systemic-findings">
    <h2>Systemic findings</h2>
    <p>Observed in """
             f"""Repository: fixed-width/min-width risk count """
             f"""{len(summary['preflight']['repository']['fixedWidthMinWidthRisks'])}; responsive rule inventory count """
             f"""{len(summary['preflight']['repository']['responsiveRuleInventory'])}.</p>
    <p>Reasoned Inference: repeated """
             f"""rendered failures across route families indicate shared CSS, shared partials, shared JavaScript, or """
             f"""template-family defects until proved page-specific.</p>
  </section>

  <section id="stage-3">
    <h2>Stage """
             f"""3 rendered Mobile UX execution summary</h2>
    <p>Required viewport set: """
             f"""{', '.join(str(width) for width in VIEWPORTS)}. Totals: PASS {totals['PASS']}, FAIL {totals['FAIL']}, N/A """
             f"""{totals['N/A']}.</p>
  </section>

  <section id="mobile-execution-records">
    <h2>Mobile Execution Records """
             f"""summary</h2>
    <p>This section intentionally summarises the records. The full raw Mobile Execution Records """
             f"""are preserved in execution.json.</p>
    <table class="tight"><thead><tr><th>Template """
             f"""family</th><th>Viewport</th><th>Runs</th><th>Failing """
             f"""rows</th></tr></thead><tbody>{scorecard_rows}</tbody></table>
  </section>

  <section id="focused-pages">
   """
             f""" <h2>Focused page findings</h2>
    <p>Focused pages audited: {summary['focusedPagesAudited']}. Exceptions """
             f"""escalated: {summary['exceptionsEscalated']}.</p>
    <table """
             f"""class="tight"><thead><tr><th>Route</th><th>Template family</th><th>Viewport """
             f"""runs</th><th>Failures</th><th>Group IDs</th></tr></thead><tbody>{focused_rows}</tbody></table>
  </section>

 """
             f""" <section id="exception-sweep">
    <h2>Exception sweep summary</h2>
    <p>Exception sweep URLs checked: """
             f"""{escape(str(report_control.get('exception sweep URLs checked')))}. Exceptions escalated: """
             f"""{summary['exceptionsEscalated']}.</p>
  </section>

  <section id="verification-matrix">
    <h2>Verification """
             f"""matrix</h2>
    <table><thead><tr><th>Claim</th><th>Status</th><th>Evidence / appendix """
             f"""reference</th></tr></thead><tbody>{verification_rows}</tbody></table>
  </section>

  <section """
             f"""id="remediation">
    <h2>Remediation programme</h2>
    <ol>
      <li>Fix P0 root-cause groups first, """
             f"""especially viewport correctness, live 404 shell, hamburger, overflow, and mobile CTA continuity defects.</li>
"""
             f"""      <li>Fix P1 groups by shared component or template family, not one viewport row at a time.</li>
      """
             f"""<li>Rerun the same hard-gate workflow and compare execution.json, rootCauseGroups, screenshot-manifest.json, """
             f"""and mandatory-mobile-scorecard.json.</li>
    </ol>
  </section>

  <section id="roadmap">
    """
             f"""<h2>Roadmap</h2>
    <p>Release path: P0 clear → P1 clear or formally accepted → refreshed screenshots → """
             f"""callback metadata verified in AIMS latest/job state → release readiness rechecked.</p>
  </section>

  """
             f"""<section id="screenshot-manifest">
    <h2>Screenshot manifest section</h2>
    <p>Screenshot references are """
             f"""mandatory evidence for rendered FAIL records and key rendered PASS confirmations. Showing first 80 here; full """
             f"""list is in screenshot-manifest.json.</p>
    <table """
             f"""class="tight"><thead><tr><th>Path</th><th>Route</th><th>Viewport</th><th>Evidence """
             f"""type</th><th>Link</th></tr></thead><tbody>{screenshot_rows}</tbody></table>
  </section>

  <section """
             f"""id="focused-page-appendix">
    <h2>Focused Page Appendix section</h2>
    <p>Full structured focused-page """
             f"""data is preserved in focused-page-appendix.json.</p>
  </section>

  <section id="repository-issue-appendix">
"""
             f"""    <h2>Repository Issue Appendix section</h2>
    <p>Previewing first 50 issue rows to protect executive """
             f"""readability. Full issue schema and every raw duplicate viewport failure remain in """
             f"""repository-issue-appendix.json.</p>
    <table """
             f"""class="tight"><thead><tr><th>Issue</th><th>Group</th><th>Severity</th><th>Route</th><th>Metric</th><th>Best """
             f"""anchor</th></tr></thead><tbody>{issue_preview_rows}</tbody></table>
  </section>

  <section """
             f"""id="mandatory-mobile-scorecard">
    <h2>Mandatory Mobile UX Scorecard section</h2>
    <p>PASS / FAIL values """
             f"""are drawn from rendered Stage 3 execution records. Full rows are in mandatory-mobile-scorecard.json.</p>
  """
             f"""</section>

  <section id="responsive-fix-appendix">
    <h2>Responsive Fix Appendix section</h2>
    <p>For """
             f"""verified P0/P1 groups, the audit records the best rendered anchor, closest source snippet where available, """
             f"""manual remediation contract, and viewport retest steps. Previewing top {RESPONSIVE_FIX_PREVIEW_LIMIT}; the """
             f"""full contract is in responsive-fix-appendix.json.</p>
    <table """
             f"""class="tight"><thead><tr><th>Fix/theme</th><th>Severity</th><th>Group</th><th>File/source</th><th>Anchor</th><th>Patch """
             f"""instruction and """
             f"""source-note</th><th>Effort/risk</th><th>Retest</th></tr></thead><tbody>{fix_rows}</tbody></table>
  """
             f"""</section>

  <section id="artefacts">
    <h2>Links to all structured artefacts</h2>
    """
             f"""<ul>{artefact_items}</ul>
  </section>

  <section id="control">
    <h2>Report control block</h2>
    """
             f"""<table><tbody>{control_rows}</tbody></table>
  </section>

  <section id="final-verdict">
    <h2>Final """
             f"""verdict and definition of done</h2>
    <p><strong>Verdict:</strong> {html_badge(verdict)}</p>
    """
             f"""<p>Definition of done: all required routes and viewports execute, skipped required tasks count is 0, """
             f"""screenshots exist for all rendered FAIL records and key rendered PASS examples, callback artefact URLs """
             f"""resolve under R2_PUBLIC_BASE_URL_AUDITS, and P0/P1 mobile groups are cleared.</p>
  </section>
  """
         )
  return html_report_shell("Jonathan Harris Mobile UX Hard-Gate Audit", body)


def matrix_entry(status: str, evidence: str, appendix: str = "execution.json") -> dict[str, str]:
  return {"status": status, "evidence": evidence, "appendixReference": appendix}


def status_for_check(records: list[dict[str, Any]], check: str, *, route: str | None = None, applicable_only: bool = True) -> dict[str, str]:
  scoped = [record for record in records if route is None or record.get("route") == route]
  values = [record.get("checks", {}).get(check) for record in scoped]
  if applicable_only:
    values = [value for value in values if value in {"PASS", "FAIL"}]
  if not values:
    return matrix_entry(
      NOT_ASSESSED_STATUS,
      f"No applicable rendered {check} PASS/FAIL evidence was recorded by this mobile hard-gate; no unsupported claim is made.",
      "mandatory-mobile-scorecard.json",
    )
  if any(value == "FAIL" for value in values):
    return matrix_entry("FAIL", f"Rendered Stage 3 recorded {check} failure(s).", "mandatory-mobile-scorecard.json")
  return matrix_entry("PASS", f"Rendered Stage 3 recorded {check} PASS for applicable row(s).", "mandatory-mobile-scorecard.json")


def build_verification_matrix(records: list[dict[str, Any]], issues: list[dict[str, Any]]) -> dict[str, dict[str, str]]:
  failed_checks = {check for record in records for check, status in record.get("checks", {}).items() if status == "FAIL"}
  any_p0_or_p1 = any(issue["severity"] in {"P0", "P1"} for issue in issues)
  return {
    "homepage CTA clarity": status_for_check(records, "ctaContinuity", route="/"),
    "conversion-path continuity": status_for_check(records, "ctaContinuity"),
    "buy-now route correctness": matrix_entry(
      "PASS" if "ctaContinuity" not in failed_checks else "FAIL",
      "Verified only through rendered CTA continuity checks; no unsupported manual route claim is made.",
      "mandatory-mobile-scorecard.json",
    ),
    "navigation consistency": status_for_check(records, "hamburgerNavigation"),
    "viewport correctness": status_for_check(records, "viewportCorrectness"),
    "responsive coverage across layout states": status_for_check(records, "responsiveCoverage"),
    "horizontal overflow status": status_for_check(records, "overflow"),
    "touch-target status": status_for_check(records, "touchTargetUsability"),
    "font scaling": status_for_check(records, "typographyReadability"),
    "hamburger status": status_for_check(records, "hamburgerNavigation"),
    "dynamic resize status": status_for_check(records, "dynamicResizeReflow"),
    "CTA continuity on mobile": status_for_check(records, "ctaContinuity"),
    "image responsiveness": status_for_check(records, "imageResponsiveness"),
    "form usability where relevant": status_for_check(records, "formUsability"),
    "table/comparison handling where relevant": status_for_check(records, "tableComparisonHandling"),
    "visual design consistency": matrix_entry(
      EVIDENCE_CAPTURED_STATUS,
      (
        "Screenshots capture rendered visual state, but this deterministic mobile audit does not issue subjective "
        "brand/design PASS or FAIL without a specific rendered layout defect."
      ),
      "screenshot-manifest.json",
    ),
    "cover art quality": matrix_entry(
      NOT_ASSESSED_STATUS,
      (
        "Subjective cover-art quality is outside this mobile hard-gate. Image responsiveness is assessed separately and "
        "must not be converted into a cover-art quality judgement."
      ),
      "mandatory-mobile-scorecard.json",
    ),
    "cover art and image presentation responsiveness": status_for_check(records, "imageResponsiveness"),
    "metadata consistency": matrix_entry(
      EVIDENCE_CAPTURED_STATUS,
      "Preflight captured live homepage metadata and repository viewport inventory; detailed SEO scoring belongs to the SEO/AEO/GEO audit.",
      "preflight.json",
    ),
    "schema correctness": matrix_entry(NOT_ASSESSED_STATUS, "Schema correctness is outside this mobile-only audit unless rendered evidence exposes a deterministic mobile defect.", "preflight.json"),
    "redirects": matrix_entry(
      EVIDENCE_CAPTURED_STATUS,
      "Mobile rendered CTA/live-route checks captured route behaviour relevant to this audit, but a full redirect-chain audit is outside this report.",
      "execution.json",
    ),
    "live rendered 404 behaviour": status_for_check(records, "live404Verification", route=LIVE_404_ROUTE),
    "release readiness": matrix_entry("FAIL" if any_p0_or_p1 else "PASS", "Release readiness follows completed Stage 3 evidence and P0/P1 severity bands.", "report.json"),
  }


def confidence_model(records: list[dict[str, Any]], issues: list[dict[str, Any]], coverage: dict[str, Any], screenshot_count: int, verdict: str) -> dict[str, dict[str, Any]]:
  stage3_complete = bool(coverage.get("complete"))
  failure_count = record_failures(records)
  failed_records_with_screenshot = sum(
    1 for record in records
    if any(status == "FAIL" for status in record.get("checks", {}).values()) and record.get("screenshotRefs")
  )
  screenshot_coverage = 100 if failure_count == 0 else round((failed_records_with_screenshot / failure_count) * 100, 1)
  return {
    "executionCoverageConfidence": {
      "status": "HIGH" if stage3_complete else "BLOCKED",
      "value": 100 if stage3_complete else 0,
      "evidence": f"Stage 3 complete={stage3_complete}; skipped required tasks={coverage.get('skippedRequiredTasksCount')}; viewport records={len(records)}.",
    },
    "findingConfidence": {
      "status": "HIGH" if stage3_complete and screenshot_coverage >= 95 else "MEDIUM" if stage3_complete else "BLOCKED",
      "value": screenshot_coverage if stage3_complete else 0,
      "evidence": f"{failed_records_with_screenshot}/{failure_count} failing rendered record(s) have screenshot evidence; issue count={len(issues)}.",
    },
    "scoringConfidence": {
      "status": "HIGH" if stage3_complete else "BLOCKED",
      "value": 100 if stage3_complete else 0,
      "evidence": "Scoring uses only completed rendered Stage 3 records; static-only scoring is not allowed.",
    },
    "releaseConfidence": {
      "status": "BLOCKED" if verdict == "BLOCKED" else "CONDITIONAL" if verdict == "CONDITIONAL PASS" else "HIGH",
      "value": 0 if verdict == "BLOCKED" else 70 if verdict == "CONDITIONAL PASS" else 100,
      "evidence": f"Release verdict is {verdict}; P0/P1 severity rules override numeric mobile scores.",
    },
  }


def weighted_scorecard(score: float | None, issues: list[dict[str, Any]]) -> list[tuple[str, int, str, str]]:
  if score is None:
    return [("Stage 3 incomplete", 100, "Not scored", "Hard-gate prevented scoring")]
  p0 = any(issue["severity"] == "P0" for issue in issues)
  p1 = any(issue["severity"] == "P1" for issue in issues)
  mobile_cap = min(score, 94 if p1 else 100)
  if p0:
    mobile_cap = min(mobile_cap, 74)
  conversion_cap = min(score, 94 if p1 else 100)
  return [
    ("Enterprise readiness and commercial launch risk", 12, "BLOCKED" if p0 else round(score, 1), "Observed Live (mobile); P0 overrides numeric score"),
    ("Conversion journey readiness", 12, round(conversion_cap, 1), "CTA continuity and touch targets only"),
    ("UX, UI, accessibility, and mobile responsiveness", 14, round(mobile_cap, 1), "Rendered mobile evidence first"),
    ("Visual design, brand coherence, and graphic quality", 8, "Evidence captured", "No subjective brand/cover-art FAIL without direct evidence"),
    ("Content quality, messaging, and tone fidelity", 8, "Not rescored by mobile hard-gate", "Outside deterministic mobile checks"),
    ("Technical SEO, metadata, and indexation readiness", 10, "Not rescored by mobile hard-gate", "Preflight metadata evidence only"),
    ("Technical implementation quality", 10, round(mobile_cap, 1), "Repository plus rendered behaviour"),
    ("Code quality, maintainability, and source-of-truth governance", 8, "Evidence captured", "Workbook/repository/live reconciliation"),
    ("Routing, redirect, and destination integrity", 8, round(conversion_cap, 1), "CTA and live 404 coverage"),
    ("Performance, resilience, and asset efficiency", 5, "Not rescored by mobile hard-gate", "No synthetic performance budget in this workflow"),
    ("Release, build, and deployment hygiene", 5, "PASS" if not p0 else "BLOCKED", "Workflow completed and callback posted only after required artefact URLs exist"),
  ]


def build_summary(
  args: argparse.Namespace,
  preflight_data: dict[str, Any],
  routes: list[str],
  records: list[dict[str, Any]],
  issues: list[dict[str, Any]],
  coverage: dict[str, Any],
  reconciliation: dict[str, Any],
  started_at: str,
) -> dict[str, Any]:
  failure_count = record_failures(records)
  screenshot_count = len({ref.get("relativePath") for record in records for ref in record.get("screenshotRefs", []) if ref.get("relativePath")})
  score = mobile_quality_score(records, coverage["complete"])
  p0 = any(issue["severity"] == "P0" for issue in issues)
  p1 = any(issue["severity"] == "P1" for issue in issues)
  verdict = "BLOCKED" if p0 else "CONDITIONAL PASS" if p1 else "PASS"
  verification = build_verification_matrix(records, issues)
  confidence = confidence_model(records, issues, coverage, screenshot_count, verdict)
  workbook_url_count = preflight_data["workbook"].get("urlCount")
  rendered_mobile_urls_checked = len(routes)
  exception_sweep_urls_checked = int((preflight_data.get("exceptionSweep") or {}).get("urlCount") or len(routes))
  report_control = {
    "audit source": "Mobile UX hard-gate deterministic service",
    "repository source": "jonathan-harris-website-main attached repository",
    "workbook source": preflight_data["workbook"]["filename"],
    "capability constraints declared": json.dumps(preflight_data["capabilities"], ensure_ascii=False),
    "primary sheet": preflight_data["workbook"].get("primarySheet"),
    "header row": preflight_data["workbook"].get("headerRow"),
    "workbook URL inventory count": workbook_url_count,
    "primary URL count": workbook_url_count,
    "total URLs checked": rendered_mobile_urls_checked,
    "rendered mobile URLs checked": rendered_mobile_urls_checked,
    "focused pages audited": len(routes),
    "exception sweep URLs checked": exception_sweep_urls_checked,
    "exceptions escalated": failure_count,
    "material repository files reviewed": preflight_data["repository"].get("totalFiles"),
    "cross-source mismatches count": reconciliation["crossSourceMismatchCount"],
    "rendered mobile pages executed count": len(routes),
    "total viewport runs completed": len(records),
    "screenshot count": screenshot_count,
    "mobile failures count": failure_count,
    "rendered homepage viewport confirmed": "Y" if any(record["route"] == "/" and record["checks"].get("viewportCorrectness") == "PASS" for record in records) else "N",
    "rendered 404 verified": "Y" if any(record["route"] == LIVE_404_ROUTE and record["checks"].get("live404Verification") == "PASS" for record in records) else "N",
    "media query count": preflight_data["repository"].get("mediaQueryCount"),
    "container query count": preflight_data["repository"].get("containerQueryCount"),
    "mobile quality score": score,
    "stage checkpoints completed": "Stage 1, Stage 2, Stage 3, Stage 4, Stage 5",
    "coverage summary": f"{len(records)} viewport records across {len(routes)} rendered mobile URLs; focused pages={len(routes)}; exception sweep inventory URLs={exception_sweep_urls_checked}",
    "skipped required tasks count": coverage["skippedRequiredTasksCount"],
  }
  release_rationale = (
    "BLOCKED because at least one verified P0 mobile issue exists." if p0
    else "CONDITIONAL PASS because at least one verified P1 mobile issue remains." if p1
    else "PASS because completed Stage 3 rendered evidence found no P0/P1 mobile blockers."
  )
  root_groups_doc = root_cause_groups_document(issues, records)
  executive_themes_doc = executive_themes_document(root_groups_doc, {"sessionId": args.session_id, "reportPrefix": args.report_prefix})
  return {
    "ok": True,
    "auditType": "mobile-ux",
    "sessionId": args.session_id,
    "status": "completed",
    "auditCompletionState": "Complete",
    "hardGateBlocked": verdict == "BLOCKED",
    "reportPrefix": args.report_prefix,
    "renderedPages": len(routes),
    "viewportRuns": len(records),
    "screenshotCount": screenshot_count,
    "mobileFailureCount": failure_count,
    "mobileQualityScore": score,
    "confidenceModel": confidence,
    "releaseVerdict": verdict,
    "releaseRationale": release_rationale,
    "focusedPagesAudited": len(routes),
    "exceptionSweepUrlsChecked": exception_sweep_urls_checked,
    "exceptionsEscalated": failure_count,
    "issueCount": len(issues),
    "rootCauseGroupCount": root_groups_doc.get("groupCount"),
    "executiveThemeCount": executive_themes_doc.get("themeCount"),
    "preflight": preflight_data,
    "coverage": coverage,
    "reconciliation": reconciliation,
    "issues": issues,
    "executiveThemes": executive_themes_doc,
    "rootCauseGroups": root_groups_doc,
    "verificationMatrix": verification,
    "weightedScorecard": weighted_scorecard(score, issues),
    "reportControlBlock": report_control,
    "startedAt": started_at,
    "finishedAt": utc_now(),
  }

def write_failure_payload(
  args: argparse.Namespace,
  output_dir: Path,
  message: str,
  preflight_data: dict[str, Any] | None = None,
  extra: dict[str, Any] | None = None,
  *,
  allow_upload: bool = True,
) -> dict[str, Any]:
  now = utc_now()
  failure_artifacts = ensure_failure_artifacts(args, output_dir, message, preflight_data, extra)
  hard_gate_blocked = message == HARD_GATE_MESSAGE
  storage_upload_error = str((extra or {}).get("storageUploadError") or "").strip() or None
  summary = {
    "ok": False,
    "auditType": "mobile-ux",
    "sessionId": args.session_id,
    "status": "failed",
    "auditCompletionState": "Incomplete",
    "blocked": True,
    "hardGateBlocked": hard_gate_blocked,
    "reportPrefix": args.report_prefix,
    "message": message,
    "storageUploadError": storage_upload_error,
    "preflight": preflight_data,
    "capabilities": preflight_data.get("capabilities") if isinstance(preflight_data, dict) else None,
    "coverage": failure_artifacts.get("coverage"),
    "mobileQualityScore": None,
    "releaseVerdict": None,
    "finishedAt": now,
    **(extra or {}),
  }
  write_json(output_dir / "summary.json", summary)
  write_json(output_dir / "report.json", {
    "auditType": "mobile-ux",
    "schemaVersion": "mobile-ux-hard-gate-v4.5",
    "status": "failed",
    "auditCompletionState": "Incomplete",
    "message": message,
    "mobileQualityScore": None,
    "releaseVerdict": None,
    "summary": summary,
    "coverage": failure_artifacts.get("coverage"),
    "evidence": failure_artifacts.get("evidence"),
    "generatedAt": now,
  })
  write_text(output_dir / "halt.txt", message)
  write_text(output_dir / "report.html", failure_report_html(summary, failure_artifacts))
  uploaded: dict[str, str] = {}
  if allow_upload:
    try:
      uploaded = upload_artifacts_if_configured(args.report_prefix, output_dir)
    except Exception as exc:  # pragma: no cover - depends on live R2 credentials
      storage_upload_error = f"R2 upload failed: {exc}"
      summary["storageUploadError"] = storage_upload_error
      write_json(output_dir / "summary.json", summary)
  payload = {
    "auditType": "mobile-ux",
    "sessionId": args.session_id,
    "status": "failed",
    "auditCompletionState": "Incomplete",
    "reportPrefix": args.report_prefix,
    "reportUrl": uploaded.get("report.html"),
    "reportJsonUrl": uploaded.get("report.json"),
    "summaryUrl": uploaded.get("summary.json"),
    "preflightUrl": uploaded.get("preflight.json"),
    "evidenceUrl": uploaded.get("evidence.json"),
    "coverageUrl": uploaded.get("coverage.json"),
    "message": message,
    "storageUploadError": storage_upload_error,
    "blocked": True,
    "hardGateBlocked": hard_gate_blocked,
    "blockedTests": failure_blocks_from_extra(extra),
    "capabilities": preflight_data.get("capabilities") if isinstance(preflight_data, dict) else None,
    "screenshotCount": 0,
    "mobileFailureCount": 0,
    "artefacts": uploaded,
    "finishedAt": now,
    "workflowRunUrl": os.environ.get("WORKFLOW_RUN_URL", ""),
  }
  workflow_failure = bool((extra or {}).get("workflowFailure"))
  print(f"[mobile-ux] controlled failure: {message}", flush=True)
  for block in failure_blocks_from_extra(extra)[:8]:
    print(f"[mobile-ux] blocker: {block}", flush=True)
  post_mobile_callback(args, output_dir, payload, workflow_failure=workflow_failure)
  return payload


def main() -> int:
  args = parse_args()
  os.environ["CURRENT_REPORT_PREFIX"] = args.report_prefix
  started_at = utc_now()
  base_url = args.base_url.rstrip("/")
  excludes = [item.strip() for item in args.exclude_prefixes.split(",") if item.strip()]
  output_dir = ensure_dir(Path(args.output_dir))
  screenshots_dir = ensure_dir(output_dir / "screenshots")
  print(f"[mobile-ux] starting session={args.session_id} prefix={args.report_prefix} outputDir={output_dir}", flush=True)

  sync_playwright, _playwright_timeout, playwright_error = try_load_playwright()
  install_outcome = os.environ.get("PLAYWRIGHT_INSTALL_OUTCOME", "").strip()
  initial_capabilities = build_capabilities(playwright_error, install_outcome)
  runtime_probe_blocks = []
  if initial_capabilities["renderedBrowserAutomation"] and initial_capabilities["screenshotCapture"] and initial_capabilities["mobileViewportEmulation"]:
    runtime_probe_blocks = probe_rendered_mobile_runtime(sync_playwright, output_dir / "capability-probe")
  capabilities = build_capabilities(playwright_error, install_outcome, runtime_probe_blocks)
  print(
    "[mobile-ux] capabilities "
    f"rendered={capabilities['renderedBrowserAutomation']} "
    f"screenshots={capabilities['screenshotCapture']} "
    f"mobileViewport={capabilities['mobileViewportEmulation']} "
    f"blocked={len(capabilities['blockedTests'])}",
    flush=True,
  )

  workbook_path = find_workbook(REPO_ROOT)
  workbook_info = load_workbook_info(workbook_path)
  preflight_data = preflight(base_url, REPO_ROOT, workbook_info, capabilities)
  preflight_data["checkpoints"] = [
    checkpoint(
      "STAGE 1 CHECKPOINT",
      ["workbook inspection", "repository inspection", "live homepage fetch", "mobile implementation inventory", "capability declaration"],
      capabilities["blockedTests"],
      not capabilities["blockedTests"],
    )
  ]
  write_json(output_dir / "preflight.json", preflight_data)

  if not capabilities["renderedBrowserAutomation"] or not capabilities["screenshotCapture"] or not capabilities["mobileViewportEmulation"] or sync_playwright is None:
    write_json(output_dir / "coverage.json", {"complete": False, "stage3Blocks": capabilities["blockedTests"], "skippedRequiredTasksCount": len(capabilities["blockedTests"])})
    return 0 if write_failure_payload(args, output_dir, HARD_GATE_MESSAGE, preflight_data, {"blockedTests": capabilities["blockedTests"]}) else 1

  missing_r2 = missing_r2_upload_config()
  if missing_r2:
    block = {
      "stage": "R2 audit storage preflight",
      "blocker": f"missing {', '.join(missing_r2)}",
      "reason": "The GitHub workflow must publish report.html, report.json, summary.json, coverage.json, execution.json, evidence.json, screenshots, and appendices to the audits bucket.",
    }
    preflight_data["storage"] = {"r2UploadConfigured": False, "missing": missing_r2}
    preflight_data["checkpoints"].append(checkpoint("AUDIT STORAGE CHECKPOINT", [], [block], False))
    write_json(output_dir / "preflight.json", preflight_data)
    write_json(output_dir / "coverage.json", {"complete": False, "stage3Blocks": [block], "skippedRequiredTasksCount": 1})
    write_failure_payload(
      args,
      output_dir,
      STORAGE_GATE_MESSAGE,
      preflight_data,
      {"stage3Blocks": [block], "storageUploadError": block["blocker"], "workflowFailure": True},
      allow_upload=False,
    )
    return 1

  exception_sweep_routes = workbook_mobile_risk_routes(workbook_info, excludes)
  routes, route_blocks, required_routes = detect_required_routes(REPO_ROOT, workbook_info, excludes)
  preflight_data["exceptionSweep"] = {
    "mode": "bounded rendered representatives plus workbook route-family exception inventory",
    "urlCount": len(exception_sweep_routes),
    "routes": exception_sweep_routes,
    "renderedRepresentativeCount": len([route for route in routes if route in set(exception_sweep_routes)]),
  }
  preflight_data["requiredMobileRoutes"] = required_routes
  preflight_data["routeBlocksBeforeStage3"] = route_blocks
  print(
    f"[mobile-ux] routes rendered={len(routes)} viewportRunsPlanned={len(routes) * len(VIEWPORTS)} "
    f"exceptionSweepInventory={len(exception_sweep_routes)} routeBlocks={len(route_blocks)}",
    flush=True,
  )
  preflight_data["checkpoints"].append(checkpoint(
    "STAGE 2 CHECKPOINT",
    ["repository template families", "shared CSS/JS/navigation", "page-family mobile risk register"],
    route_blocks,
    not route_blocks,
  ))
  write_json(output_dir / "preflight.json", preflight_data)

  if route_blocks:
    coverage = coverage_document(routes, [], route_blocks, required_routes)
    write_json(output_dir / "coverage.json", coverage)
    write_json(output_dir / "evidence.json", {"preflight": preflight_data, "coverage": coverage, "records": []})
    return 0 if write_failure_payload(args, output_dir, STAGE_3_INCOMPLETE_MESSAGE, preflight_data, {"stage3Blocks": route_blocks}) else 1

  try:
    records, _executed, runtime_blocks = run_rendered_execution(sync_playwright, base_url, args.session_id, routes, screenshots_dir, args.max_runtime_seconds)
  except HardGateCapabilityError as exc:  # pragma: no cover - runtime environment gate
    blocks = exc.blocks or [{"capability": "renderedBrowserAutomation", "reason": str(exc)}]
    preflight_data["capabilities"]["blockedTests"].extend(blocks)
    preflight_data["capabilities"] = build_capabilities(None, "", preflight_data["capabilities"]["blockedTests"])
    write_json(output_dir / "preflight.json", preflight_data)
    return 0 if write_failure_payload(args, output_dir, HARD_GATE_MESSAGE, preflight_data, {"blockedTests": blocks, "error": str(exc), "trace": traceback.format_exc()}) else 1
  except Exception as exc:  # pragma: no cover - runtime environment gate
    blocks = [
      {"capability": "renderedBrowserAutomation", "reason": str(exc)},
      {"capability": "screenshotCapture", "reason": str(exc)},
      {"capability": "mobileViewportEmulation", "reason": str(exc)},
    ]
    preflight_data["capabilities"]["blockedTests"].extend(blocks)
    preflight_data["capabilities"] = build_capabilities(None, "", preflight_data["capabilities"]["blockedTests"])
    write_json(output_dir / "preflight.json", preflight_data)
    return 0 if write_failure_payload(args, output_dir, HARD_GATE_MESSAGE, preflight_data, {"blockedTests": blocks, "error": str(exc), "trace": traceback.format_exc()}) else 1

  stage3_blocks = check_stage3_coverage(routes, records, route_blocks, runtime_blocks)
  coverage = coverage_document(routes, records, stage3_blocks, required_routes)
  write_json(output_dir / "coverage.json", coverage)
  execution = {"records": records, "stage3Blocks": stage3_blocks, "generatedAt": utc_now()}
  write_json(output_dir / "execution.json", execution)
  write_json(output_dir / "evidence.json", {"preflight": preflight_data, "execution": execution, "coverage": coverage})

  if stage3_blocks:
    return 0 if write_failure_payload(args, output_dir, STAGE_3_INCOMPLETE_MESSAGE, preflight_data, {"stage3Blocks": stage3_blocks}) else 1

  issues = build_issues(records)
  reconciliation = reconciliation_document(preflight_data)
  write_json(output_dir / "reconciliation.json", reconciliation)
  summary = build_summary(args, preflight_data, routes, records, issues, coverage, reconciliation, started_at)
  write_json(output_dir / "summary.json", summary)
  write_json(output_dir / "report.json", report_json_document(summary, records, issues, coverage, reconciliation))
  write_json(output_dir / "screenshot-manifest.json", screenshot_manifest_document(records, summary))
  write_json(output_dir / "focused-page-appendix.json", focused_page_appendix_document(summary, records, issues))
  write_json(output_dir / "repository-issue-appendix.json", repository_issue_appendix_document(summary, issues))
  write_json(output_dir / "mandatory-mobile-scorecard.json", mandatory_mobile_scorecard_document(records, summary))
  write_json(output_dir / "responsive-fix-appendix.json", responsive_fix_appendix_document(summary, issues, records))
  write_json(output_dir / "accessibility-appendix.json", accessibility_appendix_document(summary, records, issues))
  html = report_html(summary, records, {}, issues, coverage, reconciliation)
  write_text(output_dir / "report.html", html)

  try:
    uploaded = upload_artifacts_if_configured(args.report_prefix, output_dir, require=True)
    missing = missing_required_completion_artefacts(uploaded)
    if missing:
      raise RuntimeError(f"R2 completion upload missing required artefact(s): {', '.join(missing)}")
    summary["artefactUrls"] = {name: uploaded.get(name) for name in MANDATORY_COMPLETION_ARTEFACTS if uploaded.get(name)}
    write_json(output_dir / "summary.json", summary)
    html = report_html(summary, records, uploaded, issues, coverage, reconciliation)
    write_text(output_dir / "report.html", html)
    write_json(output_dir / "report.json", report_json_document(summary, records, issues, coverage, reconciliation, uploaded))
    uploaded = upload_artifacts_if_configured(args.report_prefix, output_dir, require=True)
    missing = missing_required_completion_artefacts(uploaded)
    if missing:
      raise RuntimeError(f"R2 completion upload missing required artefact(s) after linked-report rewrite: {', '.join(missing)}")
    summary["publicJsonValidation"] = validate_public_json_artifacts(
      uploaded,
      [name for name in MANDATORY_COMPLETION_ARTEFACTS if name.endswith(".json")],
    )
    write_json(output_dir / "summary.json", summary)
    write_json(output_dir / "report.json", report_json_document(summary, records, issues, coverage, reconciliation, uploaded))
    uploaded = upload_artifacts_if_configured(args.report_prefix, output_dir, require=True)
  except Exception as exc:  # pragma: no cover - depends on live R2 credentials
    block = {"stage": "R2 audit upload", "blocker": str(exc), "reason": "Completed Mobile UX audit cannot be published to the required audits bucket."}
    write_failure_payload(
      args,
      output_dir,
      STORAGE_GATE_MESSAGE,
      preflight_data,
      {"stage3Blocks": [block], "storageUploadError": str(exc), "workflowFailure": True},
      allow_upload=False,
    )
    return 1

  callback_payload = {
    "auditType": "mobile-ux",
    "sessionId": args.session_id,
    "status": "completed",
    "auditCompletionState": "Complete",
    "hardGateBlocked": summary["releaseVerdict"] == "BLOCKED",
    "reportPrefix": args.report_prefix,
    "reportUrl": uploaded.get("report.html"),
    "reportJsonUrl": uploaded.get("report.json"),
    "summaryUrl": uploaded.get("summary.json"),
    "executionUrl": uploaded.get("execution.json"),
    "evidenceUrl": uploaded.get("evidence.json"),
    "preflightUrl": uploaded.get("preflight.json"),
    "coverageUrl": uploaded.get("coverage.json"),
    "reconciliationUrl": uploaded.get("reconciliation.json"),
    "screenshotManifestUrl": uploaded.get("screenshot-manifest.json"),
    "focusedPageAppendixUrl": uploaded.get("focused-page-appendix.json"),
    "repositoryIssueAppendixUrl": uploaded.get("repository-issue-appendix.json"),
    "mandatoryMobileScorecardUrl": uploaded.get("mandatory-mobile-scorecard.json"),
    "responsiveFixAppendixUrl": uploaded.get("responsive-fix-appendix.json"),
    "accessibilityAppendixUrl": uploaded.get("accessibility-appendix.json"),
    "screenshotCount": summary["screenshotCount"],
    "mobileFailureCount": summary["mobileFailureCount"],
    "mobileQualityScore": summary["mobileQualityScore"],
    "releaseVerdict": summary["releaseVerdict"],
    "issueCount": summary["issueCount"],
    "rootCauseGroupCount": summary.get("rootCauseGroupCount"),
    "confidenceModel": summary.get("confidenceModel"),
    "artefacts": uploaded,
    "finishedAt": summary["finishedAt"],
    "workflowRunUrl": os.environ.get("WORKFLOW_RUN_URL", ""),
  }
  post_mobile_callback(args, output_dir, callback_payload, workflow_failure=False)
  return 0


if __name__ == "__main__":
  raise SystemExit(main())
