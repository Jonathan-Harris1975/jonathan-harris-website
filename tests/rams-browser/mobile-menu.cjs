// Real Chromium regression for audit finding MUX-001. All requests are local fixtures.
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const path = require('node:path');
const { chromium, expect } = require('@playwright/test');

const origin = 'https://website-rams.test';
const root = path.resolve(__dirname, '../..');

async function loadPublicFixtures() {
  const fixtures = new Map([['/', path.join(root, 'index.html')]]);
  const assets = path.join(root, 'assets');
  for (const entry of await fs.readdir(assets, { recursive: true, withFileTypes: true })) {
    if (!entry.isFile()) continue;
    const file = path.join(entry.parentPath, entry.name);
    const urlPath = '/' + path.relative(root, file).split(path.sep).join('/');
    fixtures.set(urlPath, file);
  }
  return fixtures;
}

async function run() {
  const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH || undefined;
  const browser = await chromium.launch({ headless: true, executablePath });
  try {
    const page = await browser.newPage({
      viewport: { width: 320, height: 568 }, reducedMotion: 'reduce', serviceWorkers: 'block',
    });
    const fixtures = await loadPublicFixtures();
    await page.route('**/*', route => {
      const url = new URL(route.request().url());
      if (url.origin !== origin || route.request().method() !== 'GET') return route.abort();
      const file = fixtures.get(decodeURIComponent(url.pathname));
      return file ? route.fulfill({ path: file }) : route.fulfill({ status: 404, body: '' });
    });
    const response = await page.goto(origin + '/', { waitUntil: 'load' });
    assert.ok(response?.ok());
    const anchor = page.locator('[data-jh-header-reveal-anchor]');
    const revealedHeader = page.locator('.jh-header').first().and(page.locator('.is-visible'));
    async function revealHeader() {
      await anchor.evaluate(element => scrollTo(0, element.getBoundingClientRect().bottom + scrollY + 20));
      await revealedHeader.waitFor({ state: 'attached', timeout: 5000 });
    }
    await revealHeader();
    const hamburger = page.locator('.jh-hamburger').first();
    const nav = page.locator('#jh-mobile-nav');
    const overlay = page.locator('#jh-nav-overlay');
    await expect(hamburger).toBeVisible();

    async function expectMenu(open) {
      await expect(hamburger).toHaveAttribute('aria-expanded', String(open));
      await expect(nav).toHaveAttribute('aria-hidden', String(!open));
      await expect(overlay).toHaveAttribute('aria-hidden', String(!open));
      assert.equal((await nav.getAttribute('hidden')) === null, open);
      assert.equal((await nav.getAttribute('inert')) === null, open);
      if (open) await expect(nav).toBeVisible();
      else await expect(nav).toBeHidden();
    }
    await expectMenu(false);
    await hamburger.click();
    await expectMenu(true);
    await page.keyboard.press('Escape');
    await expectMenu(false);
    await expect(hamburger).toBeFocused();

    await hamburger.click();
    await expectMenu(true);
    const outside = await overlay.evaluate(element => {
      for (let y = innerHeight - 8; y >= 8; y -= 8) {
        for (let x = 8; x < innerWidth; x += 8) {
          if (document.elementFromPoint(x, y) === element) return { x, y };
        }
      }
      return null;
    });
    assert.ok(outside, 'No clickable overlay outside the menu at 320px');
    await page.mouse.click(outside.x, outside.y);
    await expectMenu(false);
    await hamburger.click();
    await expectMenu(true);
    // The hero-aware header must close the live button, not a detached copy.
    await page.evaluate(() => scrollTo(0, 0));
    await revealedHeader.waitFor({ state: 'detached', timeout: 5000 });
    await expectMenu(false);
    await revealHeader();

    await hamburger.click();
    await expectMenu(true);
    await page.setViewportSize({ width: 1200, height: 900 });
    await expectMenu(false);
    assert.equal(await page.evaluate(() => [document.documentElement, document.body].some(
      element => element.classList.contains('jh-nav-open')
        || ['hidden', 'clip'].includes(getComputedStyle(element).overflowY),
    )), false);
  } finally {
    await browser.close();
  }
}

run().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
