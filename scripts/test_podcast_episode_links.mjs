import assert from "node:assert/strict";
import test from "node:test";
import { parsePodcastItems } from "../functions/_shared/podcast.js";
import { onRequest as episodePage } from "../functions/podcast/episodes/[[slug]].js";
import { onRequest as podcastPage } from "../functions/podcast/[[slug]].js";
import { onRequest as transcriptPage } from "../functions/transcripts/[[slug]].js";
import { onRequestGet as latest } from "../functions/api/podcast/latest.js";

const origin = "https://jonathan-harris.online";
const episodePath = date => `/podcast/episodes/tt-${date}/`;
const transcriptPath = date => `/transcripts/TT-${date}.html`;
const duplicatePath = "/podcast/episodes/repeated-title/";
const dates = ["2026-11-27", "2026-12-04", "2026-12-11"];
const feed = `<rss xmlns:podcast="http://podcastindex.org/namespace/1.0"><channel>${dates.map((date, i) => `
  <item><title>${i === 2 ? "Latest" : "Repeated title"}</title>
    <guid>TT-${date}</guid><link>${origin}${i === 2 ? "/podcast/episodes/latest/" : duplicatePath}</link>
    <pubDate>${date}T12:00:00Z</pubDate><description>Workplace AI reporting.</description>
    <enclosure url="https://media.example/${date}.mp3" />
    <podcast:transcript url="${origin}${transcriptPath(date)}" type="text/html"/>
  </item>`).join("")}
  <item><title>With no transcript</title><guid>TT-2026-12-18</guid>
    <podcast:transcript url="javascript:alert(1)" /></item></channel></rss>`;
const request = path => new Request(origin + path);
const ctx = (path, slug) => ({
  request: request(path), params: { slug }, env: {
    PODCAST_RSS_FEED_URL: "https://example.com/test-feed.xml", PODCAST_RSS_RETRY_ATTEMPTS: 1,
    ASSETS: { fetch: async () => new Response(null, { status: 404 }) },
    TRANSCRIPTS_BUCKET: { get: async key => ({ etag: '"fixture"', text: async () => `<html><body><main>${key}</main></body></html>` }) },
  },
  next: async () => new Response(null, { status: 404 }),
});

test("feed consumers use GUID links without changing the RSS identities, audio or transcripts", async t => {
  t.mock.method(globalThis, "fetch", async () => new Response(feed));
  const rows = parsePodcastItems(feed, request("/podcast/"));
  assert.deepEqual(rows.slice(0, 3).map(r => r.episode_url), dates.map(date => origin + episodePath(date)));
  assert.deepEqual(rows.slice(0, 3).map(r => [r.guid, r.audio_url, r.transcript_url]), dates.map(date => [
    `TT-${date}`, `https://media.example/${date}.mp3`, origin + transcriptPath(date),
  ]));
  const data = await (await latest(ctx("/api/podcast/latest"))).json();
  assert.deepEqual(data.episodes.map(r => r.episode_url), dates.map(date => origin + episodePath(date)));
});

test("same-title episodes render their own player, canonical and exact transcript links", async t => {
  // Cloudflare's HTMLRewriter is independent of the link routing under test.
  t.mock.method(globalThis, "fetch", async () => new Response(feed));
  const original = Object.getOwnPropertyDescriptor(globalThis, "HTMLRewriter");
  Object.defineProperty(globalThis, "HTMLRewriter", { configurable: true, value: class {
    on() { return this; }
    transform(response) { return response; }
  } });
  t.after(() => original ? Object.defineProperty(globalThis, "HTMLRewriter", original) : delete globalThis.HTMLRewriter);
  for (const date of dates) {
    const path = episodePath(date);
    const page = await episodePage(ctx(path, `tt-${date}`));
    assert.equal(page.status, 200);
    const html = await page.text();
    assert.ok(html.includes(`rel="canonical" href="${origin}${path}"`));
    assert.ok(html.includes(`href="${origin}${transcriptPath(date)}"`));
    assert.ok(html.includes(`href="${origin}${transcriptPath(date)}#transcript-body"`));
    assert.ok(html.includes(`https://media.example/${date}.mp3`));
    assert.ok(!html.includes("/transcripts/repeated-title/"));
    const transcript = await transcriptPage(ctx(transcriptPath(date), `TT-${date}.html`));
    assert.ok((await transcript.text()).includes(`href="${origin}${path}"`));
  }
});

test("legacy aliases keep working and unknown episodes do not become fabricated pages", async t => {
  t.mock.method(globalThis, "fetch", async () => new Response(feed));
  const shared = await episodePage(ctx(duplicatePath + "?utm_source=archive", "repeated-title"));
  assert.equal(shared.status, 301);
  assert.equal(shared.headers.get("location"), origin + episodePath("2026-12-04") + "?utm_source=archive");
  const oldDate = await podcastPage(ctx("/podcast/TT-2026-11-27", "TT-2026-11-27"));
  assert.equal(oldDate.headers.get("location"), origin + episodePath("2026-11-27"));
  assert.equal((await episodePage(ctx(episodePath("2027-01-01"), "tt-2027-01-01"))).status, 404);
  const unavailable = await episodePage(ctx(episodePath("2026-12-18"), "tt-2026-12-18"));
  assert.doesNotMatch(await unavailable.text(), /href="javascript:|Read the transcript/);
});
