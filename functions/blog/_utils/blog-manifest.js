const MANIFEST_KEY = "blog/posts.json";
const MAX_MANIFEST_BYTES = 8 * 1024 * 1024;
const MANIFEST_TIMEOUT_MS = 3500;

async function decodeManifest(object, signal) {
  const reader = object.body?.getReader();
  if (!reader) throw new Error("Missing blog manifest body");
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let bytes = 0;
  let json = "";
  const cancelRead = () => { void reader.cancel().catch(() => {}); };
  signal.addEventListener("abort", cancelRead, { once: true });
  try {
    signal.throwIfAborted();
    if (object.size > MAX_MANIFEST_BYTES) throw new Error("Blog manifest exceeds its read budget");
    while (true) {
      const { done, value } = await reader.read();
      signal.throwIfAborted();
      if (done) break;
      bytes += value.byteLength;
      if (bytes > MAX_MANIFEST_BYTES) throw new Error("Blog manifest exceeds its read budget");
      json += decoder.decode(value, { stream: true });
    }
    return JSON.parse(json + decoder.decode());
  } catch (error) {
    cancelRead();
    throw error;
  } finally {
    signal.removeEventListener("abort", cancelRead);
    reader.releaseLock();
  }
}

export async function readBlogManifest(env) {
  const bucket = env?.BLOG_BUCKET;
  if (typeof bucket?.get !== "function") return { reason: "binding-missing" };

  const abort = new AbortController();
  let timer;
  const timeout = new Promise((resolve) => {
    timer = setTimeout(() => {
      abort.abort();
      resolve({ reason: "read-timeout" });
    }, MANIFEST_TIMEOUT_MS);
  });
  const read = async () => {
    let object;
    try {
      object = await bucket.get(MANIFEST_KEY);
    } catch {
      return { reason: "read-failed" };
    }
    if (!object) return { reason: "object-missing" };
    try {
      const manifest = await decodeManifest(object, abort.signal);
      return Array.isArray(manifest?.items) ? { manifest } : { reason: "invalid-manifest" };
    } catch {
      return { reason: "invalid-manifest" };
    }
  };
  try {
    return await Promise.race([read(), timeout]);
  } finally {
    clearTimeout(timer);
  }
}
