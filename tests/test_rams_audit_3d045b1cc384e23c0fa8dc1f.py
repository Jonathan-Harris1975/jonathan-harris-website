#!/usr/bin/env python3
"""
Regression test for RAMS audit 3d045b1cc384e23c0fa8dc1f - Hamburger navigation on mobile homepage.

This test verifies that the hamburger navigation works correctly at 320px viewport:
- Opens when clicked
- Closes on Escape key
- Reopens when clicked again
- Closes on outside click (overlay)
- Resets on desktop breakpoint (>1100px) without body-scroll or overlay lock defects
"""

import asyncio
import http.server
import socketserver
import threading
import time
import unittest
from pathlib import Path

from playwright.async_api import async_playwright


class HamburgerNavigationTest(unittest.TestCase):
    """Test hamburger navigation behavior at mobile viewport."""

    PORT = 8765
    BASE_URL = f"http://localhost:{PORT}"
    SERVER_DIR = Path(__file__).parents[1]  # Repository root

    @classmethod
    def setUpClass(cls):
        """Start HTTP server in background thread."""
        cls.server = socketserver.TCPServer(("", cls.PORT), http.server.SimpleHTTPRequestHandler)
        cls.server_thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.server_thread.start()
        # Wait for server to be ready
        time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        """Stop HTTP server."""
        cls.server.shutdown()
        cls.server.server_close()
        cls.server_thread.join(timeout=1)

    async def _test_hamburger_navigation(self):
        """Core test logic using Playwright."""
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            try:
                context = await browser.new_context(
                    viewport={"width": 320, "height": 568},
                    user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15"
                )
                page = await context.new_page()

                # Navigate to homepage
                await page.goto(self.BASE_URL + "/", wait_until="domcontentloaded")

                # Wait for site-ui.js to initialize
                await page.wait_for_timeout(500)

                # Reveal conditional header (scroll past hero)
                # The header has jh-header--hero-mode class and is hidden until hero scrolls out
                hero = page.locator('[data-jh-header-reveal-anchor]').first
                if await hero.count() > 0:
                    # Scroll past the hero to reveal the compact header
                    await page.evaluate("""
                        () => {
                            const anchor = document.querySelector('[data-jh-header-reveal-anchor]');
                            if (anchor) {
                                const rect = anchor.getBoundingClientRect();
                                window.scrollTo(0, rect.bottom + window.scrollY + 20);
                            }
                        }
                    """)
                    await page.wait_for_timeout(300)

                # Verify hamburger toggle is visible
                hamburger = page.locator('.jh-hamburger').first
                await self._wait_for_visible(hamburger, "Hamburger toggle should be visible after header reveal")

                # Verify mobile nav is initially closed
                mobile_nav = page.locator('#jh-mobile-nav').first
                self.assertTrue(await mobile_nav.get_attribute("hidden") is not None,
                                "Mobile nav should be initially closed (hidden attribute present)")
                self.assertEqual(await hamburger.get_attribute("aria-expanded"), "false",
                                 "Hamburger should have aria-expanded=false initially")

                # Test 1: Open mobile nav by clicking hamburger
                await hamburger.click()
                await page.wait_for_timeout(250)

                self.assertIsNone(await mobile_nav.get_attribute("hidden"),
                                  "Mobile nav should be open (no hidden attribute)")
                self.assertEqual(await hamburger.get_attribute("aria-expanded"), "true",
                                 "Hamburger should have aria-expanded=true when open")
                self.assertTrue(await mobile_nav.evaluate("el => el.classList.contains('is-open')"),
                                "Mobile nav should have is-open class")

                # Test 2: Close on Escape key
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(200)

                self.assertIsNotNone(await mobile_nav.get_attribute("hidden"),
                                     "Mobile nav should be closed after Escape key")
                self.assertEqual(await hamburger.get_attribute("aria-expanded"), "false",
                                 "Hamburger should have aria-expanded=false after Escape")

                # Test 3: Reopen by clicking hamburger again
                await hamburger.click()
                await page.wait_for_timeout(200)

                self.assertIsNone(await mobile_nav.get_attribute("hidden"),
                                  "Mobile nav should be open again after re-click")
                self.assertEqual(await hamburger.get_attribute("aria-expanded"), "true",
                                 "Hamburger should have aria-expanded=true when reopened")

                # Test 4: Close on outside click (overlay)
                overlay = page.locator('#jh-nav-overlay').first
                if await overlay.count() > 0 and await overlay.is_visible():
                    # Click on overlay (near edge to avoid nav links)
                    box = await overlay.bounding_box()
                    if box:
                        await page.mouse.click(box["x"] + max(2, box["width"] - 10),
                                               box["y"] + max(2, box["height"] - 10))
                    else:
                        await overlay.click(position={"x": 4, "y": 4})
                else:
                    # Fallback: click outside nav area
                    await page.mouse.click(max(1, 320 - 10), 900)
                await page.wait_for_timeout(200)

                self.assertIsNotNone(await mobile_nav.get_attribute("hidden"),
                                     "Mobile nav should be closed after outside click")
                self.assertEqual(await hamburger.get_attribute("aria-expanded"), "false",
                                 "Hamburger should have aria-expanded=false after outside click")

                # Test 5: Desktop breakpoint reset - resize to >1100px
                # First reopen the menu
                await hamburger.click()
                await page.wait_for_timeout(200)
                self.assertIsNone(await mobile_nav.get_attribute("hidden"),
                                  "Mobile nav should be open before resize test")

                # Resize to desktop breakpoint
                await page.set_viewport_size({"width": 1200, "height": 900})
                await page.wait_for_timeout(300)

                # Verify mobile nav is closed on desktop
                self.assertIsNotNone(await mobile_nav.get_attribute("hidden"),
                                     "Mobile nav should be closed after resize to desktop breakpoint")
                self.assertEqual(await hamburger.get_attribute("aria-expanded"), "false",
                                 "Hamburger should have aria-expanded=false on desktop")

                # Verify no body scroll lock on desktop
                body_scroll_locked = await page.evaluate("""
                    () => {
                        return document.documentElement.classList.contains('jh-nav-open')
                            || document.body.classList.contains('jh-nav-open')
                            || ['hidden', 'clip'].includes(getComputedStyle(document.documentElement).overflowY)
                            || ['hidden', 'clip'].includes(getComputedStyle(document.body).overflowY);
                    }
                """)
                self.assertFalse(body_scroll_locked,
                                 "Body should not be scroll-locked on desktop breakpoint")

                # Verify overlay is not visible on desktop
                overlay_visible = await page.evaluate("() => document.getElementById('jh-nav-overlay')?.classList.contains('is-active') === true")
                self.assertFalse(overlay_visible, "Overlay should not be visible on desktop breakpoint")

            finally:
                await browser.close()

    async def _wait_for_visible(self, locator, message, timeout=5000):
        """Wait for element to be visible."""
        try:
            await locator.wait_for(state="visible", timeout=timeout)
        except Exception as e:
            # Get debug info
            count = await locator.count()
            is_visible = False
            if count > 0:
                is_visible = await locator.first.is_visible()
            raise AssertionError(f"{message} (count={count}, visible={is_visible}): {e}")

    def test_hamburger_navigation_mobile_320px(self):
        """Test hamburger navigation at 320px viewport."""
        asyncio.run(self._test_hamburger_navigation())


if __name__ == "__main__":
    unittest.main()
