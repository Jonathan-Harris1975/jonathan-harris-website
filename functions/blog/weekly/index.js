import { renderPublication } from "../_utils/blog-publication.js";

export function onRequest(context) {
  return renderPublication(context, { weekly: true });
}
