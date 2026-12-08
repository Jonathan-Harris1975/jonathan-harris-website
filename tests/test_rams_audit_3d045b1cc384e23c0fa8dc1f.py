"""Governed unittest entry point for the MUX-001 Chromium regression."""

import subprocess
import unittest
from pathlib import Path


class HamburgerNavigationTest(unittest.TestCase):
    def test_hamburger_navigation_mobile_320px(self):
        fixture = Path(__file__).parent / "rams-browser" / "mobile-menu.cjs"
        subprocess.run(["node", str(fixture)], check=True, timeout=45)
