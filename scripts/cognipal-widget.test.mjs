import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import vm from "node:vm";

const script = readFileSync(new URL("../assets/js/cognipal-webchat.min.js", import.meta.url), "utf8");
const automation = { mode: "automation", takeoverRequested: false, humanConnected: false, closed: false, handoffAvailable: true, messages: [] };

function fixture(initial = automation) {
  const selectors = new Map();
  const calls = [];
  const responses = [];
  const element = () => ({
    children: [], listeners: {}, classList: { add() {}, toggle() {}, contains() { return false; } },
    appendChild(child) { this.children.push(child); },
    querySelector(name) { if (!selectors.has(name)) selectors.set(name, element()); return selectors.get(name); },
    addEventListener(name, fn) { this.listeners[name] = fn; },
    setAttribute() {}, focus() {}, hidden: false, disabled: false, value: "", textContent: "",
  });
  const body = element();
  const dom = { body, title: "Fixture", documentElement: { scrollHeight: 100 }, createElement: element, addEventListener() {}, hidden: false };
  let nextTimer = 0;
  const timers = new Map();
  const storage = new Map();
  const context = {
    document: dom, location: { pathname: "/", href: "https://fixture.invalid/" },
    localStorage: { getItem: key => storage.get(key), setItem: (key, value) => storage.set(key, value) },
    crypto: { randomUUID: () => "fixture-12345678" },
    window: { innerHeight: 100, scrollY: 0, addEventListener() {}, removeEventListener() {}, setTimeout: fn => { timers.set(++nextTimer, fn); return nextTimer; } },
    clearTimeout: id => timers.delete(id),
    fetch: async (path, init) => {
      calls.push({ path, payload: JSON.parse(init.body) });
      assert.ok(path === "/api/cognipal/sync" || path === "/api/cognipal/message");
      assert.ok(responses.length, "Unexpected fixture request");
      const response = responses.shift();
      if (response instanceof Promise) return response;
      return new Response(JSON.stringify(response));
    },
  };
  vm.runInNewContext(script, context);
  const get = name => selectors.get(".jh-cognipal__" + name);
  const settle = async () => { for (let n = 0; n < 3; n++) await new Promise(resolve => setImmediate(resolve)); };
  const poll = async result => {
    responses.push(result);
    assert.ok(timers.size);
    const [id, fn] = [...timers].at(-1);
    timers.delete(id);
    fn();
    await settle();
  };
  return {
    get, calls, responses, poll, settle,
    async open() { responses.push(initial); get("launcher").listeners.click(); await settle(); },
    async request(result, sync) { responses.push(result, sync); await get("human").listeners.click(); await settle(); },
    async send(result, sync) { responses.push(result, sync); get("input").value = "A fixture question"; await get("compose").listeners.submit({ preventDefault() {} }); await settle(); },
    labels() { return get("messages").children.map(row => row.children[0].children[1]?.textContent); },
  };
}

test("deferred handoff is not announced as queued, and can be retried", async () => {
  const f = fixture({ ...automation, handoffAvailable: false });
  await f.open();
  await f.request({ messageId: "deferred", takeoverRequested: false, handoffAvailable: false, contactFormUrl: "https://fixture.invalid/contact" }, { ...automation, handoffAvailable: false });
  assert.match(f.get("status").textContent, /Contact Me form/);
  assert.doesNotMatch(f.get("status").textContent, /has your message|will reply|has joined/);
  assert.equal(f.get("human").disabled, false);
  await f.poll(automation);
  assert.equal(f.get("human").disabled, false);
  assert.equal(f.get("status").textContent, "");
});

test("queued is not confirmed human presence; returning to automation restores request", async () => {
  const f = fixture();
  await f.open();
  await f.request({ messageId: "queued", takeoverRequested: true, handoffAvailable: true }, { ...automation, mode: "takeover_requested", takeoverRequested: true });
  assert.match(f.get("status").textContent, /requested/);
  assert.doesNotMatch(f.get("status").textContent, /has joined|has your message|will reply/);
  assert.equal(f.get("human").disabled, true);
  await f.poll({ ...automation, mode: "human", humanConnected: true });
  assert.match(f.get("status").textContent, /has joined/);
  assert.equal(f.get("human").disabled, true);
  await f.send({ messageId: "human-message" }, { ...automation, mode: "human", humanConnected: true });
  assert.equal(f.get("human").disabled, true);
  assert.equal(f.get("send").disabled, false);
  await f.poll(automation);
  assert.equal(f.get("human").disabled, false);
});

test("mixed transcript uses per-message mode, never the current session or raw actor name", async () => {
  const f = fixture({ ...automation, mode: "human", humanConnected: true, messages: [
    { id: "a", direction: "outbound", bodyText: "Generated reply", metadata: { mode: "automation" }, sender: "internal-a" },
    { id: "b", direction: "outbound", bodyText: "Human reply", metadata: { mode: "human" }, sender: "internal-b" },
    { id: "c", direction: "outbound", bodyText: "Handoff offer", metadata: { mode: "takeover_requested" } },
    { id: "d", direction: "outbound", bodyText: "Legacy unknown", sender: "private-operator-id" },
    { id: "e", direction: "inbound", bodyText: "Visitor", metadata: { mode: "human" } },
  ] });
  await f.open();
  assert.deepEqual(f.labels(), ["CogniPal", "CogniPal", "Jonathan", "CogniPal", "Reply", "You"]);
});

test("closed session remains disabled after pending request finishes", async () => {
  const f = fixture();
  await f.open();
  await f.request({ messageId: "queued", takeoverRequested: true }, { ...automation, mode: "closed", closed: true });
  assert.match(f.get("status").textContent, /closed/);
  for (const name of ["human", "send", "input"]) assert.equal(f.get(name).disabled, true);
});
test("closed session remains disabled after ordinary send finishes", async () => {
  const f = fixture();
  await f.open();
  await f.send({ messageId: "sent" }, { ...automation, mode: "closed", closed: true });
  assert.match(f.get("status").textContent, /closed/);
  for (const name of ["human", "send", "input"]) assert.equal(f.get(name).disabled, true);
});

test("a stale pre-request sync cannot undo confirmed handoff or unlock controls", async () => {
  const f = fixture();
  await f.open();
  let resolveOld;
  await f.poll(new Promise(resolve => { resolveOld = resolve; }));
  await f.request({ messageId: "queued", takeoverRequested: true }, { ...automation, mode: "takeover_requested", takeoverRequested: true });
  resolveOld(new Response(JSON.stringify(automation)));
  await f.settle();
  assert.match(f.get("status").textContent, /requested/);
  assert.equal(f.get("human").disabled, true);
});
