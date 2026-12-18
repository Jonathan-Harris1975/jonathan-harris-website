import { readBlogManifest } from "./blog-manifest.js";

const WEEKLY_ARCHIVE_URL = "https://jonathan-harris.online/blog/weekly/";

function tagged(value) {
  return String(value || "").replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[character]);
}

async function loadPublication(env) {
  try {
    const { manifest: payload, reason } = await readBlogManifest(env);
    if (reason) return { state: "unavailable", items: [] };

    // The bound R2 manifest is the publication source. Construct paths
    // only from a canonical slug and use no embedded URL, HTML or image data.
    const bySlug = new Map();
    for (const item of payload.items) {
      if (typeof item?.slug !== "string" || item.slug.length > 180 ||
          !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(item.slug) ||
          typeof item.title !== "string" || !item.title.trim()) continue;
      const time = typeof item.published_at === "string" ? Date.parse(item.published_at) : NaN;
      if (!Number.isFinite(time)) continue;
      const summary = [item.summary, item.excerpt].find((value) => typeof value === "string" && value.trim());
      const row = {
        slug: item.slug, title: item.title.trim().slice(0, 220),
        summary: summary?.trim().slice(0, 500) || "", time,
      };
      if (!bySlug.has(row.slug) || bySlug.get(row.slug).time < row.time) bySlug.set(row.slug, row);
    }
    const items = [...bySlug.values()].sort((a, b) => b.time - a.time || a.slug.localeCompare(b.slug, "en-GB"));
    if (payload.items.length && !items.length) return { state: "unavailable", items: [] };
    return { state: items.length ? "populated" : "empty", items };
  } catch {
    return { state: "unavailable", items: [] };
  }
}

function renderCard(item, weekly) {
  const href = "/blog/posts/" + item.slug + "/";
  const date = new Date(item.time);
  const dateLabel = new Intl.DateTimeFormat("en-GB", {
    day: "2-digit", month: "short", year: "numeric", timeZone: "UTC",
  }).format(date);
  const label = `<time datetime="${date.toISOString().slice(0, 10)}">${dateLabel}</time>`;
  const title = `<a href="${href}">${tagged(item.title)}</a>`;
  const summary = item.summary ? `<p>${tagged(item.summary)}</p>` : "";
  if (weekly) {
    return `<article class="card u-s05"><div class="u-s06"><div class="tag u-s07">${label}</div><h3 class="u-s08">${title}</h3>${summary}</div></article>`;
  }
  return `<article class="card jh-blog-card"><p class="jh-blog-card__meta">${label}</p><h3 class="jh-blog-card__title">${title}</h3>${summary}</article>`;
}

export async function renderPublication(context, { weekly = false } = {}) {
  const response = await context.next();
  // Do not transform partial, redirected, or non-document responses.
  if (response.status !== 200 || !response.headers.get("content-type")?.includes("text/html") ||
      !response.body) return response;
  const source = await response.text();
  const marker = weekly ? "BLOG_ARCHIVE_SEED" : "BLOG_LATEST_SEED";
  const seed = new RegExp(`(<!-- ${marker}_START -->)[\\s\\S]*?(<!-- ${marker}_END -->)`);
  const headers = new Headers(response.headers);
  const repack = (html) => {
    for (const name of ["content-length", "content-encoding", "content-range", "etag", "last-modified"]) {
      headers.delete(name);
    }
    return new Response(html, { status: response.status, statusText: response.statusText, headers });
  };
  if (!seed.test(source)) return repack(source);
  const { state, items } = await loadPublication(context.env);
  const visible = items.slice(0, weekly ? 4 : 1);
  const content = visible.length
    ? (weekly ? `<div class="grid">${visible.map((item) => renderCard(item, true)).join("")}</div>` : renderCard(visible[0], false))
    : '<p class="subtle">See the <a href="https://blog-rss.jonathan-harris.online/feed.xml">weekly briefings feed</a>.</p>';
  const status = state === "populated"
    ? (weekly ? `Showing ${visible.length} of ${items.length} published weekly briefings.` : "Showing the latest published weekly briefing.")
    : (state === "empty" ? "No weekly briefings are published yet." : "The publication list is temporarily unavailable.");
  let html = source.replace(seed, (_match, start, end) => `${start}\n${content}\n${end}`)
    .replace(/(<p\b[^>]*\bid="blogStatus"[^>]*>)[\s\S]*?(<\/p>)/i, (_match, start, end) => start + status + end);
  headers.set("Cache-Control", state === "unavailable" ? "no-store" : "public, max-age=60, s-maxage=60");
  headers.set(weekly ? "X-Blog-Archive-State" : "X-Blog-Hub-State", state);
  if (weekly) {
    // Preserve the archive index policy: only known populated content is indexable.
    const robots = `<meta content="${state === "populated" ? "index" : "noindex"},follow" name="robots"/>`;
    html = html.replace(/<meta[^>]+name="robots"[^>]*>/i, robots);
  }
  return repack(html);
}

export function getWeeklyArchiveUrl() {
  return WEEKLY_ARCHIVE_URL;
}
