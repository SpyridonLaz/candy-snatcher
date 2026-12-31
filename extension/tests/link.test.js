"use strict";

// link.js: the open line from the hub to the extension.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { loadBackground, plain } = require("./helpers.js");

const VERSION = require("../manifest.json").version;

async function connected(options) {
  const bg = loadBackground(options);
  await bg.settle();
  const [line] = bg.calls.sockets;
  line.open();
  return { bg, line };
}

const alarm = async (bg) => {
  for (const listener of bg.chrome.alarms.onAlarm.listeners) listener({ name: "line" });
  await bg.settle();
};

test("a paired browser connects and says who it is", async () => {
  const { bg, line } = await connected();
  assert.equal(bg.calls.sockets.length, 1);
  assert.equal(line.url, "ws://127.0.0.1:8765/ext/link");
  assert.deepEqual(line.sent, [{ token: "tok", version: VERSION }]);
});

test("an unpaired browser does not connect", async () => {
  const bg = loadBackground({ local: {} });
  await bg.settle();
  await alarm(bg);
  assert.equal(bg.calls.sockets.length, 0);
});

test("pairing connects at once", async () => {
  const bg = loadBackground({ local: {} });
  await bg.settle();
  await bg.send({ type: "pair", code: "123456" });
  await bg.settle();
  assert.equal(bg.calls.sockets.length, 1);
});

for (const [options, name] of [[{}, "Chrome"], [{ userAgent: "Chrome/140 Edg/140" }, "Edge"], [{ brave: true }, "Brave"]]) {
  test(`pairing names the browser ${name}`, async () => {
    const bg = loadBackground({ local: {}, ...options });
    await bg.send({ type: "pair", code: "123456" });
    assert.equal(bg.calls.requests.find((r) => r.route === "/ext/pair").body.name, name);
  });
}

test("the line is kept awake every 20 seconds until it closes", async () => {
  const { bg, line } = await connected();
  const [pulse] = [...bg.intervals.values()];
  assert.equal(pulse.ms, 20000);
  pulse.run();
  assert.deepEqual(line.sent.at(-1), {});
  line.close();
  assert.equal(bg.intervals.size, 0);
});

test("the alarm reconnects a closed line and leaves an open one", async () => {
  const { bg, line } = await connected();
  assert.ok(bg.calls.alarms.some(([name, info]) => name === "line" && info.periodInMinutes === 0.5));
  await alarm(bg);
  assert.equal(bg.calls.sockets.length, 1);
  line.close();
  await alarm(bg);
  assert.equal(bg.calls.sockets.length, 2);
  await alarm(bg);
  assert.equal(bg.calls.sockets.length, 2); // still connecting
});

test("nonsense and unknown orders are ignored", async () => {
  const { bg, line } = await connected();
  for (const data of ["not json", { do: "welcome" }, { do: "here" }, { do: "constructor" }, { do: "__proto__" }, {}]) line.receive(data);
  await bg.settle();
  assert.equal(bg.calls.requests.length, 0);
  assert.equal(bg.calls.reloads, 0);
});

test("the check order runs a check", async () => {
  const { bg, line } = await connected();
  line.receive({ do: "check" });
  await bg.settle();
  assert.equal(bg.calls.created.length, 1);
});

test("the import order opens the import tab, and stop tells it to stop", async () => {
  const { bg, line } = await connected();
  bg.options.stillImporting = true;
  line.receive({ do: "import" });
  await bg.settle();
  assert.equal(bg.calls.created.length, 1);
  line.receive({ do: "stop" });
  await bg.settle();
  assert.ok(bg.calls.messages.some(([, message]) => message.type === "stop-import"));
});

test("the login order lends only a login that was turned on", async () => {
  const cookies = [{ name: "sid", value: "s", domain: ".example.com", path: "/", secure: true }];
  const { bg, line } = await connected({ local: { token: "tok", logins: ["example.com"] }, cookies });
  line.receive({ do: "login", site: "example.org" });
  await bg.settle();
  assert.equal(bg.calls.requests.length, 0);
  line.receive({ do: "login", site: "example.com" });
  await bg.settle();
  assert.deepEqual(bg.calls.requests.map((r) => [r.route, r.body.site]), [["/ext/login", "example.com"]]);
});

test("the update order reloads once per version", async () => {
  const { bg, line } = await connected();
  line.receive({ do: "update", version: "9.0.0" });
  await bg.settle();
  line.receive({ do: "update", version: "9.0.0" });
  await bg.settle();
  assert.equal(bg.calls.reloads, 1);
  line.receive({ do: "update", version: "9.0.1" });
  await bg.settle();
  assert.equal(bg.calls.reloads, 2);
});

test("an update never interrupts an import, and happens afterwards", async () => {
  const { bg, line } = await connected({ session: { importTab: 7 } });
  bg.options.stillImporting = true;
  line.receive({ do: "update", version: "9.0.0" });
  await bg.settle();
  assert.equal(bg.calls.reloads, 0);
  assert.equal(bg.local.updatedTo, undefined);
  bg.options.stillImporting = false;
  delete bg.session.importTab;
  line.receive({ do: "update", version: "9.0.0" });
  await bg.settle();
  assert.equal(bg.calls.reloads, 1);
});

test("a login order that names a subdomain lends the login of its site, if turned on", async () => {
  const cookies = [{ name: "sid", value: "s", domain: ".example.com", path: "/", secure: true }];
  const on = await connected({ local: { token: "tok", logins: ["example.com"] }, cookies });
  on.line.receive({ do: "login", site: "video.example.com" });
  await on.bg.settle();
  assert.deepEqual(on.bg.calls.requests.map((r) => [r.route, r.body.site]), [["/ext/login", "example.com"]]);
  assert.deepEqual(on.bg.calls.cookieAsks, [{ domain: "example.com" }]);

  const off = await connected({ local: { token: "tok", logins: ["example.org"] }, cookies });
  off.line.receive({ do: "login", site: "video.example.com" });
  await off.bg.settle();
  assert.deepEqual([off.bg.calls.requests, off.bg.calls.cookieAsks], [[], []]);
});
