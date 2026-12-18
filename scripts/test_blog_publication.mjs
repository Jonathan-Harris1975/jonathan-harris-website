import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import { onRequest as hubRequest } from "../functions/blog/index.js";
import { onRequest as archiveRequest } from "../functions/blog/weekly/index.js";

const hub = readFileSync(new URL("../blog/index.html", import.meta.url), "utf8");
const archive = readFileSync(new URL("../blog/weekly/index.html", import.meta.url), "utf8");
const client = readFileSync(new URL("../assets/js/blog.bundle.min.js", import.meta.url), "utf8");
const base = "https://preview.example";
const item = (slug, day, extra = {}) => ({
  slug, title: slug, summary: "Analysis & evidence", published_at: `2026-12-${day}T17:00:00Z`, ...extra,
});

function context(html, path, init) {
  return { request: new Request(base + path), next: async () => new Response(html, init || {
    headers: {
      "content-type": "text/html; charset=utf-8", etag: '"old"', "last-modified": "old",
      "content-length": "16", "x-frame-options": "DENY",
    },
  }) };
}

function intercept(t, resolver) {
  t.mock.method(globalThis, "fetch", async (url, options) => {
    assert.equal(String(url), base + "/blog/posts.json");
    assert.equal(options.redirect, "error");
    assert.ok(options.signal instanceof AbortSignal);
    return resolver();
  });
}

function seededPaths(html, name) {
  return [...html.split(`<!-- ${name}_START -->`)[1].split(`<!-- ${name}_END -->`)[0]
    .matchAll(/href="(\/blog\/posts\/[^"]+)"/g)].map((match) => match[1]);
}

test("hub ships one latest clickable canonical post before JS, keeping other response headers", async (t) => {
  intercept(t, () => Response.json({ items: [
    item("older", "02"),
    item("latest", "09", { title: 'AI <2026> & evidence', url: "https://not-the-site.example/" }),
  ] }));
  const response = await hubRequest(context(hub, "/blog/"));
  const html = await response.text();
  assert.deepEqual(seededPaths(html, "BLOG_LATEST_SEED"), ["/blog/posts/latest/"]);
  assert.match(html, /AI &lt;2026&gt; &amp; evidence/);
  assert.match(html, /datetime="2026-12-09"/);
  assert.doesNotMatch(html, /not-the-site\.example/);
  assert.equal(response.headers.get("x-blog-hub-state"), "populated");
  assert.equal(response.headers.get("x-frame-options"), "DENY");
  assert.equal(response.headers.get("content-length"), null);
  assert.equal(response.headers.get("etag"), null);
});

test("archive ships four newest distinct dated links while retaining its canonical and controls", async (t) => {
  intercept(t, () => Response.json({ items: [
    item("first", "01"), item("second", "02"), item("second", "02"),
    item("../elsewhere", "16"), item("fourth", "05"), item("third", "04"),
    item("fifth", "06", { summary: '<img src=external>' }), item("unreleased", "05", { published_at:"" }),
  ] }));
  const response = await archiveRequest(context(archive, "/blog/weekly/"));
  const html = await response.text();
  assert.deepEqual(seededPaths(html, "BLOG_ARCHIVE_SEED"), ["fifth", "fourth", "third", "second"].map((slug) => `/blog/posts/${slug}/`));
  assert.match(html, /Showing 4 of 5 published weekly briefings/);
  assert.match(html, /&lt;img src=external&gt;/);
  assert.match(html, /content="index,follow" name="robots"/);
  assert.match(html, /<link[^>]*href="https:\/\/jonathan-harris\.online\/blog\/weekly\/"[^>]*rel="canonical"/);
  assert.match(html, /id="blogSearch" disabled/);
  assert.match(html, /id="blogLoadMore"/);
  assert.equal(response.headers.get("x-blog-archive-state"), "populated");
});

test("verified empty archive keeps its existing noindex rule and shows a truthful status", async (t) => {
  intercept(t, () => Response.json({ items: [] }));
  const response = await archiveRequest(context(archive, "/blog/weekly/"));
  const html = await response.text();
  assert.deepEqual(seededPaths(html, "BLOG_ARCHIVE_SEED"), []);
  assert.match(html, /content="noindex,follow" name="robots"/);
  assert.match(html, /No weekly briefings are published yet/);
  assert.equal(response.headers.get("x-blog-archive-state"), "empty");
});

for (const [label, resolver] of [
  ["server failure", () => Response.json({error: "unavailable"}, { status: 503 })],
  ["bad JSON", () => new Response("{", { headers: { "content-type": "application/json" } })],
  ["missing items", () => Response.json({ items: {} })],
  ["nonempty but unusable payload", () => Response.json({ items: [item("%2Felsewhere", "09")] })],
]) {
  test(label + " stays available to readers without a false empty count or cached failure", async (t) => {
    intercept(t, resolver);
    const response = await archiveRequest(context(archive, "/blog/weekly/"));
    const html = await response.text();
    assert.equal(response.status, 200);
    assert.equal(response.headers.get("cache-control"), "no-store");
    assert.equal(response.headers.get("x-blog-archive-state"), "unavailable");
    assert.match(html, /publication list is temporarily unavailable/);
    assert.match(html, /content="noindex,follow" name="robots"/);
    assert.doesNotMatch(html, /No weekly briefings are published yet/);
    assert.deepEqual(seededPaths(html, "BLOG_ARCHIVE_SEED"), []);
  });
}

test("non-HTML responses pass through untouched", async (t) => {
  const fetch = t.mock.method(globalThis, "fetch", () => Promise.reject("unexpected"));
  const response = await archiveRequest(context("not found", "/blog/weekly/", { status: 404 }));
  assert.equal(await response.text(), "not found");
  assert.equal(response.status, 404);
  assert.equal(fetch.mock.callCount(), 0);
});

test("failed client refresh keeps the server links usable", async () => {
  const hooks = {};
  const elements = {
    "#blogList": {
      innerHTML: "server-rendered items",
      querySelectorAll: () => [{ getAttribute: () => "/blog/posts/latest/" }],
    },
    "#blogStatus": {},
    "#blogSearch": { disabled: true, addEventListener: () => {} },
    "#blogLoadMore": { hidden: true, addEventListener: () => {} },
  };
  vm.runInNewContext(client, {
    window: {},
    document: {
      body: { dataset: { blogSurface: "weekly" } },
      querySelector: (selector) => elements[selector],
      addEventListener: (event, callback) => { hooks[event] = callback; },
    },
    fetch: async () => ({ ok: false }),
  });
  await hooks.DOMContentLoaded();
  assert.equal(elements["#blogList"].innerHTML, "server-rendered items");
  assert.equal(elements["#blogSearch"].disabled, true);
  assert.equal(elements["#blogLoadMore"].hidden, true);
  assert.match(elements["#blogStatus"].textContent, /Showing recent briefings/);
});
