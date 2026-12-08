#!/usr/bin/env python3
"""RAMS MUX-001: exercise the real homepage navigation at 320px."""

import functools
import http.server
import threading
import unittest
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


class _StaticHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_args):
        pass


class HamburgerNavigationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = functools.partial(_StaticHandler, directory=Path(__file__).resolve().parents[1])
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.addClassCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join, 5)
        cls.addClassCleanup(server.shutdown)
        cls.origin = f"http://127.0.0.1:{server.server_port}"

    def test_hamburger_navigation_mobile_320px(self):
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            try:
                page = browser.new_page(viewport={"width": 320, "height": 568}, reduced_motion="reduce")
                page.route("**/*", lambda route: (
                    route.continue_() if route.request.url.startswith(self.origin + "/") else route.abort()
                ))
                response = page.goto(self.origin + "/", wait_until="load")
                self.assertIsNotNone(response)
                self.assertTrue(response.ok)

                anchor = page.locator("[data-jh-header-reveal-anchor]")
                revealed_header = page.locator(".jh-header").first.and_(page.locator(".is-visible"))

                def reveal_header():
                    anchor.evaluate(
                        "(element) => window.scrollTo(0, element.getBoundingClientRect().bottom + scrollY + 20)"
                    )
                    revealed_header.wait_for(state="attached", timeout=5000)

                reveal_header()
                hamburger = page.locator(".jh-hamburger").first
                nav = page.locator("#jh-mobile-nav")
                overlay = page.locator("#jh-nav-overlay")
                expect(hamburger).to_be_visible()

                def expect_menu(*, opened):
                    expect(hamburger).to_have_attribute("aria-expanded", str(opened).lower())
                    expect(nav).to_have_attribute("aria-hidden", str(not opened).lower())
                    expect(overlay).to_have_attribute("aria-hidden", str(not opened).lower())
                    self.assertEqual(nav.get_attribute("hidden") is None, opened)
                    self.assertEqual(nav.get_attribute("inert") is None, opened)
                    if opened:
                        expect(nav).to_be_visible()
                    else:
                        expect(nav).to_be_hidden()

                expect_menu(opened=False)
                hamburger.click()
                expect_menu(opened=True)

                page.keyboard.press("Escape")
                expect_menu(opened=False)
                expect(hamburger).to_be_focused()

                hamburger.click()
                expect_menu(opened=True)
                # Use a real in-viewport pointer target outside the menu.
                outside = overlay.evaluate("""element => {
                    for (let y = innerHeight - 8; y >= 8; y -= 8) {
                        for (let x = 8; x < innerWidth; x += 8) {
                            if (document.elementFromPoint(x, y) === element) return {x, y};
                        }
                    }
                    return null;
                }""")
                self.assertIsNotNone(outside, "No clickable overlay outside the menu at 320px")
                page.mouse.click(outside["x"], outside["y"])
                expect_menu(opened=False)

                hamburger.click()
                expect_menu(opened=True)
                # The hero-aware header must close the live button, not a detached copy.
                page.evaluate("window.scrollTo(0, 0)")
                revealed_header.wait_for(state="detached", timeout=5000)
                expect_menu(opened=False)
                reveal_header()

                hamburger.click()
                expect_menu(opened=True)
                page.set_viewport_size({"width": 1200, "height": 900})
                expect_menu(opened=False)
                self.assertFalse(page.evaluate("""() => [document.documentElement, document.body].some(
                    element => element.classList.contains('jh-nav-open')
                        || ['hidden', 'clip'].includes(getComputedStyle(element).overflowY)
                )"""))
            finally:
                browser.close()
