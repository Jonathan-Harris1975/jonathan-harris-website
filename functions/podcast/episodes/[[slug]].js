import { podcastEpisodeIdentity, podcastEpisodeKey, podcastTranscriptUrl } from "../../_shared/podcast.js";
import { ensureSharedChrome } from "../../_shared/chrome.js";
const DEFAULT_PODCAST_FEED_URL = "https://podcast-rss-feeds.jonathan-harris.online/turing-torch.xml";
function slugPartsFromParams(params) {
  const raw = Array.isArray(params?.slug) ? params.slug.join("/") : String(params?.slug || "");
  return raw.replace(/^\/+|\/+$/g, "").replace(/\.(html?|json|xml)$/i, "");
}
function cleanText(value = "") {
  return String(value || "")
    .replace(/<!\[CDATA\[|\]\]>/g, "")
    .replace(/<script[\s\S]*?<\/script>/gi, " ")
    .replace(/<style[\s\S]*?<\/style>/gi, " ")
    .replace(/<[^>]+>/g, " ")
    .replace(/&nbsp;/gi, " ")
    .replace(/&amp;/gi, "&")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&quot;/gi, '"')
    .replace(/&#39;/gi, "'")
    .replace(/&#x27;/gi, "'")
    .replace(/\s+/g, " ")
    .trim();
}
function stripPodcastTiming(value = "") {
  return cleanText(value)
    .replace(/\b\d+\s*(?:-|–|—)?\s*minutes?\b/gi, "")
    .replace(/\b\d+\s*mins?\b/gi, "")
    .replace(/\b\d{1,2}:\d{2}(?::\d{2})?\b/g, "")
    .replace(/\bthis\s+week(?:[’']s)?\b/gi, "")
    .replace(/\bweekly\s+(briefing|analysis|round-?up|update)\b/gi, "$1")
    .replace(/\s+([,.;:!?])/g, "$1")
    .replace(/\s{2,}/g, " ")
    .replace(/^[\s,;:–—-]+|[\s,;:–—-]+$/g, "");
}
function escapeHtml(value = "") {
  return String(value || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}
function escapeJsonForScript(value) {
  return JSON.stringify(value, null, 2).replace(/<\/script/gi, "<\\/script");
}
function stripTags(xml = "") {
  return cleanText(xml);
}
function tagValue(xml = "", tagName = "") {
  const escaped = tagName.replace(/[.*+?^${}()|[\]\\/\-:]/g, "\\$&");
  const re = new RegExp(`<${escaped}(?:\\s[^>]*)?>([\\s\\S]*?)<\\/${escaped}>`, "i");
  return stripTags(xml.match(re)?.[1] || "");
}
function attrValue(node = "", attr = "") {
  const re = new RegExp(`${attr}=["']([^"']+)["']`, "i");
  return cleanText(node.match(re)?.[1] || "");
}
function slugify(value = "") {
  return cleanText(value)
    .toLowerCase()
    .replace(/[’']/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 90);
}
function words(value = "") {
  return cleanText(value).split(/\s+/).filter(Boolean);
}
function clampWords(value = "", limit = 60) {
  const list = words(value);
  if (list.length <= limit) return cleanText(value);
  return list.slice(0, limit).join(" ").replace(/[\s,;:.]+$/, ".");
}
function normaliseUrl(value = "", request) {
  const raw = cleanText(value);
  if (!raw) return "";
  try {
    return new URL(raw, request.url).toString();
  } catch {
    return "";
  }
}
function youtubeVideoId(value = "") {
  const text = String(value || "");
  const patterns = [
    /(?:youtube\.com\/watch\?[^\s"'<>]*v=|youtu\.be\/|youtube\.com\/shorts\/|youtube\.com\/embed\/)([A-Za-z0-9_-]{6,})/i,
    /<yt:videoId[^>]*>([^<]+)<\/yt:videoId>/i,
  ];
  for (const pattern of patterns) {
    const match = text.match(pattern);
    if (match?.[1]) return match[1].trim();
  }
  return "";
}
function parseEpisodesFromFeed(xml = "", request) {
  const itemMatches = String(xml || "").match(/<item\b[\s\S]*?<\/item>/gi) || [];
  return itemMatches.map((item) => {
    const enclosureNode = item.match(/<enclosure\b[^>]*>/i)?.[0] || "";
    const transcriptNode = item.match(/<podcast:transcript\b[^>]*>/i)?.[0] || "";
    const title = tagValue(item, "title");
    const description = tagValue(item, "itunes:summary") || tagValue(item, "description");
    const link = normaliseUrl(tagValue(item, "link"), request);
    const guid = tagValue(item, "guid");
    const transcriptUrl = podcastTranscriptUrl(attrValue(transcriptNode, "url"), request);
    const audioUrl = normaliseUrl(attrValue(enclosureNode, "url"), request);
    const imageNode = item.match(/<itunes:image\b[^>]*>/i)?.[0] || "";
    const imageUrl = normaliseUrl(attrValue(imageNode, "href"), request);
    return {
      title,
      description,
      link,
      guid,
      pubDate: tagValue(item, "pubDate"),
      duration: tagValue(item, "itunes:duration"),
      transcriptUrl,
      audioUrl,
      imageUrl,
      youtubeVideoId: youtubeVideoId(item),
      ...podcastEpisodeIdentity({ guid, link, title }, request),
    };
  });
}
function detectTopics(text = "") {
  const haystack = cleanText(text).toLowerCase();
  const topics = [];
  const rules = [
    ["AI governance", /governance|regulation|accountability|policy|safety|ethics/],
    ["agentic AI", /agentic|agents?|autonomous/],
    ["AI models", /model|gpt|claude|gemini|llm|openai|anthropic/],
    ["workflow automation", /workflow|automation|productivity|work/],
    ["AI costs", /cost|infrastructure|compute|investment|energy/],
    ["data and security", /data|security|privacy|risk|control/],
    ["robotics", /robot|robotics/],
    ["AI in healthcare", /health|medical|care|clinical/],
  ];
  for (const [label, pattern] of rules) {
    if (pattern.test(haystack)) topics.push(label);
  }
  return [...new Set(topics)].slice(0, 8);
}
function detectEntities(text = "") {
  const matches = cleanText(text).match(/\b(?:OpenAI|Anthropic|Google|Microsoft|NVIDIA|Meta|Apple|Amazon|Gemini|Claude|GPT|LLM|AI governance|agentic AI|robotics|finance AI|healthcare AI)\b/gi) || [];
  return [...new Set(["Jonathan Harris", "Turing's Torch", "artificial intelligence", ...matches].map(cleanText).filter(Boolean))].slice(0, 12);
}
function deriveTakeaways(episode) {
  const title = episode.title || "this AI story";
  const summary = clampWords(stripPodcastTiming(episode.description || title), 38);
  return [
    `What changed: ${summary}`,
    "Why it matters: the episode separates useful deployment signals from vendor fireworks and vague future talk.",
    "What to watch: cost, governance, data quality, security, labour impact and whether the claim survives real-world use.",
    "Who should care: teams making adoption, purchasing, policy or workflow decisions can use the episode as a reality check.",
    "Where to go next: use the transcript, topic guides and related books to follow the practical thread.",
  ].slice(0, 5);
}
async function fetchFeed(context) {
  const configured = context.env?.PODCAST_RSS_FEED_URL || context.env?.R2_PUBLIC_BASE_URL_PODCAST_RSS || DEFAULT_PODCAST_FEED_URL;
  const feedUrl = String(configured || "").endsWith(".xml") ? configured : `${String(configured || "").replace(/\/$/, "")}/turing-torch.xml`;
  const attempts = Math.max(1, Number(context.env?.PODCAST_RSS_RETRY_ATTEMPTS || 4));
  let lastError = null;
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(feedUrl, { headers: { Accept: "application/rss+xml, application/xml, text/xml" }, signal: controller.signal });
      if (!response.ok) throw new Error(`Podcast feed fetch failed: ${response.status}`);
      const xml = await response.text();
      if (!/<item\b/i.test(xml)) throw new Error("Podcast feed returned no items");
      return { feedUrl, xml };
    } catch (error) {
      lastError = error;
      if (attempt < attempts) await new Promise((resolve) => setTimeout(resolve, 400 * (2 ** (attempt - 1))));
    } finally {
      clearTimeout(timer);
    }
  }
  throw lastError || new Error("Podcast feed fetch failed");
}
function matchEpisode(episodes, slug) {
  const key = podcastEpisodeKey(slug);
  if (key) return episodes.find(episode => podcastEpisodeKey(episode.guid) === key) || null;
  const cleanSlug = slugify(slug);
  // A shared legacy URL cannot identify the older instalment; keep it pointing
  // to the newest published match, regardless of RSS item order.
  const linked = episodes.filter(episode => episode.legacySlug === cleanSlug);
  const matches = linked.length ? linked : episodes.filter(episode => slugify(episode.title) === cleanSlug);
  return matches.sort((a, b) => (Date.parse(b.pubDate) || 0) - (Date.parse(a.pubDate) || 0))[0] || null;
}
function notFoundResponse() {
  return new Response("Podcast episode not found", {
    status: 404,
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=300",
      "X-Podcast-Episode-Source": "not-in-governed-rss",
    },
  });
}
async function relatedBooksMarkup(context, episode) {
  try {
    const url = new URL("/api/v1/books.json", context.request.url);
    const req = new Request(url.toString(), { headers: { Accept: "application/json" } });
    const response = context.env?.ASSETS?.fetch ? await context.env.ASSETS.fetch(req) : await fetch(req);
    if (!response.ok) return "";
    const payload = await response.json();
    const books = Array.isArray(payload) ? payload : (Array.isArray(payload?.books) ? payload.books : []);
    const stop = new Set(["this","that","with","from","into","about","artificial","intelligence","weekly","episode","turing","torch","jonathan","harri\
s","what","where","which","when","your","have","will","their"]);
    const tokens = new Set(cleanText(`${episode.title || ""} ${episode.description || ""}`).toLowerCase().split(/[^a-z0-9]+/).filter(x => x.length > 3 && !stop.has(x)));
    const ranked = books.map(book => {
      const hay = cleanText(`${book.title || ""} ${book.topic || ""} ${(book.tags || []).join(" ")} ${book.short || ""}`).toLowerCase();
      let score = 0; for (const token of tokens) if (hay.includes(token)) score += 1;
      return { book, score };
    }).filter(x => x.score > 0).sort((a,b) => b.score - a.score || String(a.book.title).localeCompare(String(b.book.title))).slice(0,3);
    if (!ranked.length) return "";
    const cards = ranked.map(({book}) => `<li><a href="/ebooks/${escapeHtml(book.slug)}/">${escapeHtml(book.title)}</a><span>${escapeHtml(book.short || `\
A related book on ${book.topic || "this topic"}.`)}</span></li>`).join("");
    return `<section class="podcast-related-books" aria-labelledby="related-books-heading"><h2 id="related-books-heading">Related books</h2><p>Chosen \
deterministically from the governed catalogue by overlap with this episode's title and summary.</p><ul class="link-list">${cards}</ul></section>`;
  } catch { return ""; }
}
function topicGuideMarkup(topics = []) {
  const guides = {
    "AI governance": ["/topics/ai-ethics/", "AI ethics and governance"],
    "agentic AI": ["/resources/ai-agent-risk-checklist/", "AI agent risk checklist"],
    "AI models": ["/topics/generative-ai/", "Generative AI guide"],
    "workflow automation": ["/topics/robotics-automation/", "Robotics and automation"],
    "AI costs": ["/topics/ai-in-business/", "AI in business"],
    "data and security": ["/catalogue/cyber-security/", "AI and cyber security"],
    "robotics": ["/topics/robotics-automation/", "Robotics and automation"],
    "AI in healthcare": ["/topics/ai-in-healthcare/", "AI in healthcare"],
  };
  const unique = [];
  for (const topic of topics) {
    const guide = guides[topic];
    if (!guide || unique.some((item) => item[0] === guide[0])) continue;
    unique.push(guide);
  }
  if (!unique.length) unique.push(["/topics/", "Browse all AI topic guides"]);
  const links = unique.slice(0, 4).map(([href, label]) => `<li><a href="${escapeHtml(href)}">${escapeHtml(label)}</a></li>`).join("");
  return `<section class="podcast-topic-guides" aria-labelledby="topic-guides-heading"><h2 id="topic-guides-heading">Related topic guides</h2><ul clas\
s="link-list">${links}</ul></section>`;
}
function renderEpisodePage(episode, request, feedUrl, relatedBooks = "") {
  const title = episode.title || "Turing's Torch AI Weekly";
  const summary = clampWords(stripPodcastTiming(episode.description || "Jonathan Harris cuts through artificial intelligence stories with practical ju\
dgement, scepticism and a working-person tolerance for less nonsense."), 60);
  const canonical = episode.episodeUrl;
  const topics = detectTopics(`${title} ${summary}`);
  const entities = detectEntities(`${title} ${summary}`);
  const takeaways = deriveTakeaways({ ...episode, description: summary });
  const imageUrl = episode.imageUrl || "https://podcast-coverart.jonathan-harris.online/cover-art-2026-11-13-3000.png";
  const transcriptUrl = episode.transcriptUrl;
  const transcriptJumpUrl = transcriptUrl ? new URL(transcriptUrl) : null;
  if (transcriptJumpUrl) transcriptJumpUrl.hash = "transcript-body";
  const description = clampWords(summary, 42);
  const transcriptPreview = clampWords(summary, 34);
  const topicGuides = topicGuideMarkup(topics);
  const takeawayItems = takeaways.map((item) => `<li>${escapeHtml(item)}</li>`).join("");
  const topicItems = topics.length
    ? topics.map((topic) => `<span class="podcast-topic-chip">${escapeHtml(topic)}</span>`).join("")
    : `<span class="podcast-topic-chip">Artificial intelligence</span>`;
  const entityItems = entities.map((entity) => `<span class="podcast-entity-chip">${escapeHtml(entity)}</span>`).join("");
  const faq = {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: [
      { "@type": "Question", name: `What does ${title} cover?`, acceptedAnswer: { "@type": "Answer", text: summary } },
      { "@type": "Question", name: "What is the main takeaway?", acceptedAnswer: { "@type": "Answer", text: takeaways[1] || summary } },
    ],
  };
  const podcastEpisode = {
    "@context": "https://schema.org",
    "@type": "PodcastEpisode",
    name: title,
    description: summary,
    url: canonical,
    datePublished: episode.pubDate ? new Date(episode.pubDate).toISOString() : undefined,
    transcript: transcriptUrl || undefined,
    subjectOf: transcriptUrl ? { "@type": "WebPage", name: `${title} transcript`, url: transcriptUrl } : undefined,
    image: imageUrl,
    associatedMedia: episode.audioUrl ? { "@type": "AudioObject", contentUrl: episode.audioUrl, encodingFormat: "audio/mpeg" } : undefined,
    partOfSeries: { "@type": "PodcastSeries", name: "Turing's Torch: AI Weekly", url: new URL("/podcast/", request.url).toString() },
    author: { "@id": new URL("/#person", request.url).toString() },
    about: entities.map((name) => ({ "@type": "Thing", name })),
  };
  const cleanJsonLd = (obj) => Object.fromEntries(Object.entries(obj).filter(([, value]) => value !== undefined && value !== ""));
  return `<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>${escapeHtml(title)} | Turing's Torch Podcast</title>
<meta name="description" content="${escapeHtml(description)}">
${episode.noindex ? '<meta name="robots" content="noindex,follow">' : '<meta name="robots" content="index,follow">'}
<link rel="canonical" href="${escapeHtml(canonical)}">
${transcriptUrl ? `<link rel="alternate" type="text/html" title="Transcript for ${escapeHtml(title)}" href="${escapeHtml(transcriptUrl)}">` : ""}
<meta property="og:type" content="article">
<meta property="og:title" content="${escapeHtml(title)}">
<meta property="og:description" content="${escapeHtml(description)}">
<meta property="og:image" content="${escapeHtml(imageUrl)}">
<link rel="stylesheet" href="/assets/css/site.css">
<script>document.documentElement.classList.add('js-enabled');</script>
<script type="application/ld+json">${escapeJsonForScript(cleanJsonLd(podcastEpisode))}</script>
<script type="application/ld+json">${escapeJsonForScript(faq)}</script>
</head>
<body class="page-podcast page-podcast-episode" data-page-type="podcast_episode" data-episode-slug="${escapeHtml(episode.slug || slugify(title))}">
<main id="main" class="main" role="main">
<section class="hero hero--podcast-episode">
<div class="wrap">
<p class="eyebrow">Turing's Torch podcast episode</p>
<h1>${escapeHtml(title)}</h1>
<p class="section-lead">${escapeHtml(summary)}</p>
<div class="actions">
${episode.audioUrl ? `<a class="button" href="${escapeHtml(episode.audioUrl)}" rel="noopener noreferrer">Listen to the episode</a>` : `<a class="butto\
n" href="/podcast/">Open podcast hub</a>`}
${transcriptUrl ? `<a class="button secondary" href="${escapeHtml(transcriptUrl)}">Read the transcript</a>` : ""}
<a class="button secondary" href="${escapeHtml(feedUrl || DEFAULT_PODCAST_FEED_URL)}" rel="noopener noreferrer">Subscribe via RSS</a>
<a class="button secondary" data-podcast-platform="spotify" data-placement="podcast_episode"
  href="https://open.spotify.com/show/4NluRPjuAIGK59vVf7GcoF" rel="noopener noreferrer"
  target="_blank">Follow on Spotify <span class="sr-only">(opens in new tab)</span></a>
<a class="button secondary" data-podcast-platform="apple" data-placement="podcast_episode"
  href="https://podcasts.apple.com/gb/podcast/turings-torch-ai-weekly/id1862839712" rel="noopener noreferrer"
  target="_blank">Follow on Apple Podcasts <span class="sr-only">(opens in new tab)</span></a>
</div>
${episode.audioUrl ? `<audio controls preload="none" data-podcast-audio data-episode-slug="${escapeHtml(episode.slug || slugify(title))}" data-placeme\
nt="podcast_episode" src="${escapeHtml(episode.audioUrl)}"></audio>` : ""}
</div>
</section>
<section class="section"><div class="wrap podcast-episode-layout">
<article class="card podcast-episode-summary" id="answer-first-summary" aria-labelledby="answer-first-heading">
<p class="eyebrow">Answer first</p>
<h2 id="answer-first-heading">What does this episode explain?</h2>
<p class="podcast-answer-first">${escapeHtml(summary)}</p>
</article>
<section class="card podcast-episode-takeaways" id="key-takeaways" aria-labelledby="key-takeaways-heading">
<h2 id="key-takeaways-heading">Key takeaways</h2>
<ol>${takeawayItems}</ol>
</section>
<section class="card podcast-episode-index" id="discussed-topics" aria-labelledby="discussed-topics-heading">
<h2 id="discussed-topics-heading">Topics and entities discussed</h2>
<h3>Topics</h3><div class="podcast-chip-list">${topicItems}</div>
<h3>Named entities</h3><div class="podcast-chip-list">${entityItems}</div>
</section>
<section class="card podcast-transcript-preview" id="transcript-preview" aria-labelledby="transcript-preview-heading">
<h2 id="transcript-preview-heading">Transcript preview</h2>
<p>${escapeHtml(transcriptPreview)}</p>
${transcriptUrl ? `<nav class="actions" aria-label="Transcript links">
<a class="button secondary" href="${escapeHtml(transcriptJumpUrl.toString())}">Jump to the transcript text</a>
<a class="button secondary" href="${escapeHtml(transcriptUrl)}">Open the transcript page</a>
</nav>` : "<p>Transcript unavailable for this episode.</p>"}
</section>
<section class="card podcast-related-reading" id="related-reading" aria-labelledby="related-reading-heading">
<h2 id="related-reading-heading">Continue exploring</h2>
${topicGuides}
${relatedBooks}
</section>
<nav class="card actions podcast-episode-actions" aria-label="Episode resources">
${transcriptUrl ? `<a class="button secondary" href="${escapeHtml(transcriptUrl)}">Read the full transcript</a>` : ""}
<a class="button secondary" href="/podcast/">More episodes</a>
<a class="button secondary" href="/newsletter/">Join AI Edge</a>
</nav>
${episode.youtubeVideoId ? `<section class="card podcast-episode-video" aria-labelledby="watch-episode-heading"><h2 id="watch-episode-heading">Watch t\
his episode</h2><div class="responsive-media"><iframe src="https://www.youtube-nocookie.com/embed/${escapeHtml(episode.youtubeVideoId)}" title="${escapeHtml(title)}\
 video" loading="lazy" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowfullscreen></i\
frame></div></section>` : ""}
</div></section>
</main>
<script defer src="/assets/js/funnel-events.min.js"></script>
<script defer src="/assets/js/site-ui.min.js"></script>
</body>
</html>`;
}
export async function onRequest(context) {
  const slug = slugPartsFromParams(context.params);
  if (!slug) return context.next();
  let feedUrl = DEFAULT_PODCAST_FEED_URL;
  let episode = null;
  try {
    const loaded = await fetchFeed(context);
    feedUrl = loaded.feedUrl;
    episode = matchEpisode(parseEpisodesFromFeed(loaded.xml, context.request), slug);
  } catch {}
  // Episode routes are governed exclusively by the live AIMS RSS feed.
  // Never manufacture a page for an arbitrary/future slug. If AIMS has not
  // published the episode into the feed, the episode does not exist publicly.
  if (!episode) return notFoundResponse();
  const requestedUrl = new URL(context.request.url);
  const canonicalUrl = new URL(episode.episodeUrl);
  if (podcastEpisodeKey(episode.guid) && requestedUrl.pathname !== canonicalUrl.pathname) {
    canonicalUrl.search = requestedUrl.search;
    return Response.redirect(canonicalUrl, 301);
  }
  const relatedBooks = await relatedBooksMarkup(context, episode);
  const pageHtml = await ensureSharedChrome(
    context,
    renderEpisodePage(episode, context.request, feedUrl, relatedBooks),
  );
  return new Response(pageHtml, {
    status: 200,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "public, max-age=1800, stale-while-revalidate=86400",
      "X-Podcast-Episode-Source": "aims-rss-feed",
    },
  });
}
