import assert from "node:assert/strict";
import { aimsEndpoint, signedAimsRequest } from "../functions/_shared/cognipal.js";

assert.equal(aimsEndpoint("https://aims.example", "/comms-hub/intake/chat"), "https://aims.example/comms-hub/intake/chat");
assert.equal(aimsEndpoint("https://aims.example/comms-hub", "/comms-hub/intake/chat"), "https://aims.example/comms-hub/intake/chat");
assert.equal(aimsEndpoint("https://aims.example/comms-hub/health", "/comms-hub/intake/chat/sync"), "https://aims.example/comms-hub/intake/chat/sync");
assert.equal(aimsEndpoint("https://aims.example/comms-hub/intake/chat", "/comms-hub/intake/chat/sync"), "https://aims.example/comms-hub/intake/chat/sync");

const originalFetch = globalThis.fetch;
try {
  let calls = 0;
  globalThis.fetch = async (url) => {
    calls += 1;
    if (calls === 1) return new Response(JSON.stringify({ error: "route_not_found" }), { status: 404, headers: { "content-type": "application/json" } });
    return new Response(JSON.stringify({ ok: true, exists: false }), { status: 200, headers: { "content-type": "application/json" } });
  };
  const response = await signedAimsRequest({ env: { AIMS_COMMS_HUB_BASE_URL: "https://aims.example/some-stale-path", COGNIPAL_WEBHOOK_SECRET: "secret" } }, "/comms-hub/intake/chat/sync", { sessionId: "session-123", visitorId: "visitor-123" });
  assert.equal(response.status, 200);
  assert.equal(calls, 2);

  globalThis.fetch = async () => new Response(JSON.stringify({ ok: false, error: "chat_channel_disabled", message: "Website chat is temporarily unavailable." }), { status: 404, headers: { "content-type": "application/json" } });
  const disabled = await signedAimsRequest({ env: { AIMS_COMMS_HUB_BASE_URL: "https://aims.example", COGNIPAL_WEBHOOK_SECRET: "secret" } }, "/comms-hub/intake/chat/sync", { sessionId: "session-123", visitorId: "visitor-123" });
  assert.equal(disabled.status, 503);
  const body = await disabled.json();
  assert.equal(body.error, "webchat_channel_disabled");
  const sageBase = 'https://sage.jonathan-harris.online/v1/ingress/aims';
  let sageCalls = 0;
  globalThis.fetch = async (url, init) => {
    sageCalls++;
    assert.equal(url, sageBase + '/comms-hub/intake/chat/sync');
    assert.equal(init.redirect, 'manual');
    assert.ok(init.headers['x-coginpal-signature']);
    return new Response(JSON.stringify({ error: 'route_not_found' }), { status: 404 });
  };
  const sage = await signedAimsRequest({ env: { AIMS_COMMS_HUB_BASE_URL: sageBase, AIMS_SAGE_INGRESS_REQUIRED: 'true', COGNIPAL_WEBHOOK_SECRET: 'secret' } }, '/comms-hub/intake/chat/sync', { sessionId: 'session-123', visitorId: 'visitor-123' });
  assert.equal(sage.status, 502);
  assert.equal(sageCalls, 1); // no root-relative retry or legacy fallback
  const misconfigured = await signedAimsRequest({ env: { AIMS_COMMS_HUB_BASE_URL: 'https://aims.example', AIMS_SAGE_INGRESS_REQUIRED: 'true', COGNIPAL_WEBHOOK_SECRET: 'secret' } }, '/comms-hub/intake/chat/sync', {});
  assert.equal(misconfigured.status, 503);
  assert.equal(sageCalls, 1);
  let legacyCalls = 0;
  globalThis.fetch = async () => { legacyCalls += 1; return new Response("{}"); };
  const legacyOnly = await signedAimsRequest({ env: {
    AIMS_COMMS_HUB_BASE_URL: "https://aims.example", COMMS_HUB_COGINPAL_WEBHOOK_SECRET: "obsolete-secret",
  } }, "/comms-hub/intake/chat/sync", { sessionId: "session-123", visitorId: "visitor-123" });
  assert.equal(legacyOnly.status, 503);
  assert.equal(legacyCalls, 0);
} finally {
  globalThis.fetch = originalFetch;
}
console.log("CogniPal gateway regression checks passed");
