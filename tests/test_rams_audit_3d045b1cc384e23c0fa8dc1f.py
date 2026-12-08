"""Run the homepage's MUX-001 browser regression using the governed test path."""

from pathlib import Path
import subprocess
import unittest


# Keep the fixture in this file: the RAMS task authorizes only the homepage and
# this regression entry point. Node and ChromeDriver are already on the CI image.
BROWSER_FIXTURE = r"""
const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { readFile, readdir } = require('node:fs/promises');
const http = require('node:http');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');

const root = process.cwd();
const mime = {
  '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8', '.json': 'application/json', '.svg': 'image/svg+xml',
};

async function fixtures() {
  const entries = new Map([['/', path.join(root, 'index.html')]]);
  const assets = path.join(root, 'assets');
  for (const entry of await readdir(assets, { recursive: true, withFileTypes: true })) {
    if (!entry.isFile()) continue;
    const filename = path.join(entry.parentPath, entry.name);
    const url = '/' + path.relative(root, filename).split(path.sep).map(encodeURIComponent).join('/');
    entries.set(url, filename);
  }
  return entries;
}

async function until(probe, message) {
  const end = Date.now() + 5000;
  while (Date.now() < end) {
    const result = await probe();
    if (result) return result;
    await delay(50);
  }
  throw new Error(message);
}

async function run() {
  const files = await fixtures();
  const site = http.createServer(async (request, response) => {
    try {
      const file = files.get(request.url.split('?')[0]);
      if (!file || request.method !== 'GET') return response.writeHead(404).end();
      const data = await readFile(file);
      response.writeHead(200, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream' });
      response.end(data);
    } catch {
      response.writeHead(500).end();
    }
  });
  await new Promise((resolve, reject) => {
    site.once('error', reject);
    site.listen(0, '127.0.0.1', resolve);
  });

  let driver;
  let session;
  let origin;
  async function request(method, endpoint, body) {
    const response = await fetch(origin + endpoint, {
      method, headers: { 'Content-Type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(12000),
    });
    const { value } = await response.json();
    if (!response.ok) throw new Error(method + ' ' + endpoint + ': ' + JSON.stringify(value));
    return value;
  }
  const command = (endpoint, body) => request('POST', session + endpoint, body);
  const evaluate = script => command('/execute/sync', { script, args: [] });
  async function viewport(width, height) {
    await command('/goog/cdp/execute', { cmd: 'Emulation.setDeviceMetricsOverride',
      params: { width, height, deviceScaleFactor: 1, mobile: false } });
    assert.deepEqual(await evaluate('return [innerWidth, innerHeight]'), [width, height]);
  }
  async function revealHeader() {
    await evaluate(`const anchor = document.querySelector('[data-jh-header-reveal-anchor]');
      scrollTo(0, anchor.getBoundingClientRect().bottom + scrollY + 20);`);
    await until(() => evaluate("return !!document.querySelector('.jh-header.is-visible')"),
      'Homepage header was not revealed');
  }
  async function clickHamburger() {
    const element = await command('/element', { using: 'css selector', value: '.jh-hamburger' });
    await command('/element/' + element['element-6066-11e4-a52e-4f735466cecf'] + '/click', {});
  }
  async function expectMenu(open) {
    const expected = open ? ['true', 'false', 'false', false, false, true]
      : ['false', 'true', 'true', true, true, false];
    await until(async () => {
      const state = await evaluate(`
        const button = document.querySelector('.jh-hamburger');
        const nav = document.querySelector('#jh-mobile-nav');
        const overlay = document.querySelector('#jh-nav-overlay');
        if (!button || !nav || !overlay) return null;
        return [button.getAttribute('aria-expanded'), nav.getAttribute('aria-hidden'),
          overlay.getAttribute('aria-hidden'), nav.hasAttribute('hidden'),
          nav.hasAttribute('inert'), !!nav.getClientRects().length];`);
      return JSON.stringify(state) === JSON.stringify(expected);
    }, 'Menu did not become ' + (open ? 'open' : 'closed'));
  }
  async function clickAndCheck() {
    await clickHamburger();
    await expectMenu(true);
  }

  try {
    const driverPath = process.env.CHROMEWEBDRIVER
      ? path.join(process.env.CHROMEWEBDRIVER, 'chromedriver') : 'chromedriver';
    driver = spawn(driverPath, ['--port=0'], { stdio: ['ignore', 'pipe', 'pipe'] });
    let output = '';
    let driverError;
    driver.on('error', error => { driverError = error; });
    for (const stream of [driver.stdout, driver.stderr]) {
      stream.setEncoding('utf8').on('data', chunk => { output += chunk; });
    }
    const prefix = 'ChromeDriver was started successfully on port ';
    const port = await until(() => {
      if (driverError) throw driverError;
      if (driver.exitCode !== null) throw new Error(output);
      const line = output.split('\n').find(line => line.startsWith(prefix) && line.endsWith('.'));
      return line && Number(line.slice(prefix.length, -1));
    }, 'ChromeDriver did not start');
    origin = 'http://127.0.0.1:' + port;

    const options = { args: ['--headless', '--disable-dev-shm-usage', '--disable-background-networking',
      '--proxy-server=http://127.0.0.1:1'] };
    if (process.env.CHROME_BINARY) options.binary = process.env.CHROME_BINARY;
    const created = await request('POST', '/session', { capabilities: { alwaysMatch: {
      browserName: 'chrome', 'goog:chromeOptions': options,
    } } });
    session = '/session/' + created.sessionId;

    await viewport(320, 568);
    await command('/url', { url: 'http://127.0.0.1:' + site.address().port + '/' });
    await evaluate("document.documentElement.style.scrollBehavior = 'auto'");
    await revealHeader();
    await expectMenu(false);
    await clickAndCheck();

    const escape = '\uE00C';
    await command('/actions', { actions: [{ type: 'key', id: 'keyboard', actions: [
      { type: 'keyDown', value: escape }, { type: 'keyUp', value: escape },
    ] }] });
    await expectMenu(false);
    assert.ok(await evaluate("return document.activeElement.matches('.jh-hamburger')"));

    await clickAndCheck();
    const target = await evaluate(`
      const overlay = document.querySelector('#jh-nav-overlay');
      for (let y = innerHeight - 8; y >= 8; y -= 8) {
        for (let x = 8; x < innerWidth; x += 8) {
          if (document.elementFromPoint(x, y) === overlay) return {x, y};
        }
      }
      return null;`);
    assert.ok(target, 'No clickable overlay outside the menu at 320px');
    await command('/actions', { actions: [{
      type: 'pointer', id: 'mouse', parameters: { pointerType: 'mouse' }, actions: [
        { type: 'pointerMove', origin: 'viewport', duration: 0, ...target },
        { type: 'pointerDown', button: 0 }, { type: 'pointerUp', button: 0 },
      ],
    }] });
    await expectMenu(false);

    await clickAndCheck();
    await evaluate('scrollTo(0, 0)');
    await until(() => evaluate("return !document.querySelector('.jh-header.is-visible')"),
      'Header did not hide at the top of the hero');
    await expectMenu(false);
    await revealHeader();

    await clickAndCheck();
    await viewport(1200, 900);
    await expectMenu(false);
    assert.equal(await evaluate(`
      return [document.documentElement, document.body].some(
        element => element.classList.contains('jh-nav-open')
          || ['hidden', 'clip'].includes(getComputedStyle(element).overflowY));`), false);
  } finally {
    try {
      if (session) await request('DELETE', session);
    } finally {
      if (driver?.pid) driver.kill();
      site.close();
    }
  }
}

run().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
"""


class HamburgerNavigationTest(unittest.TestCase):
    def test_hamburger_navigation_mobile_320px(self):
        root = Path(__file__).resolve().parents[1]
        subprocess.run(["node", "-"], input=BROWSER_FIXTURE, text=True, cwd=root, check=True, timeout=65)
