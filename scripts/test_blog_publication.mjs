import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";
import { onRequest as manifestRequest } from "../functions/blog/posts.json.js";
import { onRequest as hubRequest } from "../functions/blog/index.js";
import { onRequest as archiveRequest } from "../functions/blog/weekly/index.js";

const hub = readFileSync(new URL("../blog/index.html", import.meta.url), "utf8");
const archive = readFileSync(new URL("../blog/weekly/index.html", import.meta.url), "utf8");
const client = readFileSync(new URL("../assets/js/blog.bundle.min.js", import.meta.url), "utf8");
const base = "https://preview.example";
const item = (slug, day, extra = {}) => ({
  slug, title: slug, summary: "Analysis & evidence", published_at: `2026-12-${day}T17:00:00Z`, ...extra,
});

function context(html, path, env, init) {
  return { env, request: new Request(base + path), next: async () => new Response(html, init || {
    headers: {
      "content-type": "text/html; charset=utf-8", etag: '"old"', "last-modified": "old",
      "content-length": "16", "x-frame-options": "DENY",
    },
  }) };
}

function r2Object(content) {
  const bytes = new TextEncoder().encode(typeof content === "string" ? content : JSON.stringify(content));
  const body = new ReadableStream({
    start(controller) {
      // Match a real R2ObjectBody, including byte length and a streaming body.
      for (let at = 0; at < bytes.length; at += 7) controller.enqueue(bytes.slice(at, at + 7));
      controller.close();
    },
  });
  return { size: bytes.length, body };
}

function bucket(t, resolver) {
  // The production edge cannot re-enter the public JSON route from Pages.
  t.mock.method(globalThis, "fetch", async () => new Response(null, { status: 522 }));
  const get = t.mock.fn(async (key) => {
    assert.equal(key, "blog/posts.json");
    return resolver();
  });
  return { get };
}

function seededPaths(html, name) {
  return [...html.split(`<!-- ${name}_START -->`)[1].split(`<!-- ${name}_END -->`)[0]
    .matchAll(/href="(\/blog\/posts\/[^"]+)"/g)].map((match) => match[1]);
}

test("hub ships one latest clickable canonical post before JS, keeping other response headers", async (t) => {
  const binding = bucket(t, () => r2Object({ items: [
    item("older", "02"),
    item("latest", "09", { title: 'AI <2026> & evidence', url: "https://not-the-site.example/" }),
  ] }));
  const response = await hubRequest(context(hub, "/blog/", { BLOG_BUCKET: binding }));
  const html = await response.text();
  assert.deepEqual(seededPaths(html, "BLOG_LATEST_SEED"), ["/blog/posts/latest/"]);
  assert.match(html, /AI &lt;2026&gt; &amp; evidence/);
  assert.match(html, /datetime="2026-12-09"/);
  assert.doesNotMatch(html, /not-the-site\.example/);
  assert.equal(response.headers.get("x-blog-hub-state"), "populated");
  assert.equal(response.headers.get("x-frame-options"), "DENY");
  assert.equal(response.headers.get("content-length"), null);
  assert.equal(response.headers.get("etag"), null);
  assert.equal(binding.get.mock.callCount(), 1);
  assert.equal(globalThis.fetch.mock.callCount(), 0);
});

test("archive ships four newest distinct dated links while retaining its canonical and controls", async (t) => {
  const binding = bucket(t, () => r2Object({ items: [
    item("first", "01"), item("second", "02"), item("second", "02"),
    item("../elsewhere", "16"), item("fourth", "05"), item("third", "04"),
    item("fifth", "06", { summary: '<img src=external>' }), item("unreleased", "05", { published_at:"" }),
  ] }));
  const response = await archiveRequest(context(archive, "/blog/weekly/", { BLOG_BUCKET: binding }));
  const html = await response.text();
  assert.deepEqual(seededPaths(html, "BLOG_ARCHIVE_SEED"), ["fifth", "fourth", "third", "second"].map((slug) => `/blog/posts/${slug}/`));
  assert.match(html, /Showing 4 of 5 published weekly briefings/);
  assert.match(html, /&lt;img src=external&gt;/);
  assert.match(html, /content="index,follow" name="robots"/);
  assert.match(html, /<link[^>]*href="https:\/\/jonathan-harris\.online\/blog\/weekly\/"[^>]*rel="canonical"/);
  assert.match(html, /id="blogSearch" disabled/);
  assert.match(html, /id="blogLoadMore"/);
  assert.equal(response.headers.get("x-blog-archive-state"), "populated");
  assert.equal(binding.get.mock.callCount(), 1);
  assert.equal(globalThis.fetch.mock.callCount(), 0);
});

for (const [surface, handler, template, path, marker] of [
  ["hub", hubRequest, hub, "/blog/", "BLOG_LATEST_SEED"],
  ["archive", archiveRequest, archive, "/blog/weekly/", "BLOG_ARCHIVE_SEED"],
]) {
  test(surface + " reports a genuinely empty publication from the binding", async (t) => {
    const binding = bucket(t, () => r2Object({items: []}));
    const response = await handler(context(template, path, { BLOG_BUCKET: binding }));
    const html = await response.text();
    assert.deepEqual(seededPaths(html, marker), []);
    if (surface === "archive") assert.match(html, /content="noindex,follow" name="robots"/);
    assert.match(html, /No weekly briefings are published yet/);
    assert.equal(response.headers.get("x-blog-" + surface + "-state"), "empty");
    assert.equal(binding.get.mock.callCount(), 1);
    assert.equal(globalThis.fetch.mock.callCount(), 0);
  });

  for (const [label, resolver] of [
    ["missing binding", null],
    ["read failure", () => { throw new Error("storage failure details never leak"); }],
    ["missing object", () => null],
    ["bad JSON", () => r2Object("{")],
    ["missing items", () => r2Object({items: {}})],
    ["oversize object", () => ({ ...r2Object({ items: [] }), size: 8 * 1024 * 1024 + 1 })],
    ["nonempty but unusable payload", () => r2Object({items: [item("%2Felsewhere", "09")]})],
  ]) {
    test(surface + " " + label + " does not become a false empty count or cached failure", async (t) => {
      const binding = bucket(t, resolver);
      const env = resolver ? { BLOG_BUCKET: binding } : {};
      const response = await handler(context(template, path, env));
      const html = await response.text();
      assert.equal(response.status, 200);
      assert.equal(response.headers.get("cache-control"), "no-store");
      assert.equal(response.headers.get("x-blog-" + surface + "-state"), "unavailable");
      assert.match(html, /publication list is temporarily unavailable/);
      if (surface === "archive") assert.match(html, /content="noindex,follow" name="robots"/);
      assert.doesNotMatch(html, /No weekly briefings are published yet|storage failure details/);
      assert.deepEqual(seededPaths(html, marker), []);
      assert.equal(globalThis.fetch.mock.callCount(), 0);
    });
  }
}

test("public JSON route uses the same R2 reader and keeps normalised same-origin URLs", async (t) => {
  const binding = bucket(t, () => r2Object({ items: [
    item("latest", "09", { url: "https://other.example/" }),
  ] }));
  const response = await manifestRequest(context("", "/blog/posts.json", { BLOG_BUCKET: binding }));
  const manifest = await response.json();
  assert.equal(response.status, 200);
  assert.equal(response.headers.get("x-blog-manifest-source"), "r2");
  assert.equal(manifest.items[0].url, base + "/blog/posts/latest/");
  assert.equal(manifest.items[0].published_at, "2026-12-09T17:00:00Z");
  assert.equal(binding.get.mock.callCount(), 1);
  assert.equal(globalThis.fetch.mock.callCount(), 0);
});

test("public JSON route reports malformed publication data as unavailable, not zero posts", async (t) => {
  const binding = bucket(t, () => r2Object("{ broken"));
  const response = await manifestRequest(context("", "/blog/posts.json", { BLOG_BUCKET: binding }));
  assert.equal(response.status, 503);
  assert.equal(response.headers.get("cache-control"), "no-store");
  assert.equal(response.headers.get("x-blog-manifest-source"), "invalid-manifest");
  assert.deepEqual(await response.json(), { error: "blog manifest unavailable", reason: "invalid-manifest" });
  assert.equal(globalThis.fetch.mock.callCount(), 0);
});

test("non-HTML responses pass through without reading storage", async (t) => {
  const binding = bucket(t, () => { throw new Error("unexpected read"); });
  const response = await archiveRequest(context("not found", "/blog/weekly/", { BLOG_BUCKET: binding }, { status: 404 }));
  assert.equal(await response.text(), "not found");
  assert.equal(response.status, 404);
  assert.equal(binding.get.mock.callCount(), 0);
  assert.equal(globalThis.fetch.mock.callCount(), 0);
});

test("an unresponsive binding returns a bounded, retryable JSON failure", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const binding = bucket(t, () => new Promise(() => {}));
  const pending = manifestRequest(context("", "/blog/posts.json", { BLOG_BUCKET: binding }));
  t.mock.timers.tick(3500);
  const response = await pending;
  assert.equal(response.status, 503);
  assert.equal(response.headers.get("x-blog-manifest-source"), "read-timeout");
  assert.equal(binding.get.mock.callCount(), 1);
  assert.equal(globalThis.fetch.mock.callCount(), 0);
});

test("a stalled R2 stream is cancelled and does not replace the archive shell", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  let cancelled = 0;
  const body = new ReadableStream({ cancel() { cancelled += 1; } });
  const binding = bucket(t, () => ({ body }));
  const pending = archiveRequest(context(archive, "/blog/weekly/", { BLOG_BUCKET: binding }));
  // Let the static shell and bucket promise resolve before expiring its stream.
  await new Promise((resolve) => setImmediate(resolve));
  t.mock.timers.tick(3500);
  const response = await pending;
  const html = await response.text();
  assert.equal(cancelled, 1);
  assert.equal(response.headers.get("x-blog-archive-state"), "unavailable");
  assert.match(html, /The publication list is temporarily unavailable/);
  assert.equal(globalThis.fetch.mock.callCount(), 0);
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
