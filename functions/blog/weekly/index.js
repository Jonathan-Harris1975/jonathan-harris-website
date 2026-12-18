import { renderPublication } from "../_utils/blog-publication.js";

const MANIFEST_PATH = "/blog/posts.json";

export function onRequest(context) {
  return renderPublication(context, { weekly: true, manifestPath: MANIFEST_PATH });
}
