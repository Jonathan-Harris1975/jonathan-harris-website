import { normaliseManifest } from "./_utils/blog-r2.js";

import { readBlogManifest } from "./_utils/blog-manifest.js";

function unavailable(reason) {
  return new Response(JSON.stringify({ error: "blog manifest unavailable", reason }), {
    status: 503,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      "Retry-After": "60",
      "X-Blog-Manifest-Source": reason,
    },
  });
}

export async function onRequest(context) {
  const { env, request } = context;
  const { manifest: payload, reason } = await readBlogManifest(env);
  if (reason) return unavailable(reason);
  const manifest = normaliseManifest(payload, request);

  return new Response(JSON.stringify(manifest, null, 2), {
    status: 200,
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "public, max-age=60, s-maxage=60, stale-while-revalidate=300",
      "X-Blog-Manifest-Source": "r2",
    },
  });
}
