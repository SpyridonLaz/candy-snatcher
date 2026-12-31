"use strict";

// "Open Candy Snatcher": the popup button and the request that brings up the window on this PC.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");
const { loadBackground, source, tick } = require("./helpers.js");

async function popup(data, answers = {}) {
  const dom = new JSDOM(source("popup.html"));
  const sent = [];
  const chrome = {
    runtime: {
      sendMessage: async (message) => {
        sent.push(message.type);
        return answers[message.type] || { ok: true, data };
      },
    },
  };
  const context = vm.createContext({ document: dom.window.document, chrome, setInterval: () => 0 });
  vm.runInContext(source("popup.js"), context);
  await tick();
  return { $: (id) => dom.window.document.getElementById(id), sent };
}

const state = { paired: true, busy: false, starting: false, importing: false, imported: false, blocked: false };
const paired = { local: { token: "tok" } };
const shows = (worker) => worker.calls.requests.filter((r) => r.route === "/ext/show");

test("popup hides Open Candy Snatcher until the browser is paired", async () => {
  const { $ } = await popup({ ...state, paired: false });
  assert.equal($("library").hidden, true);
});

test("popup shows Open Candy Snatcher for a paired browser", async () => {
  const { $ } = await popup(state);
  assert.equal($("library").hidden, false);
  assert.equal($("library").textContent, "Open app");
  assert.equal($("library").title, "Open Candy Snatcher");
});

test("pressing Open Candy Snatcher asks the background to open the window", async () => {
  const { $, sent } = await popup(state);
  $("library").click();
  await tick();
  assert.equal(sent.filter((type) => type === "library").length, 1);
  assert.equal($("library").disabled, false);
});

test("popup shows why the window could not be opened", async () => {
  const { $ } = await popup(state, { library: { ok: false, error: "The hub is not running." } });
  $("library").click();
  await tick();
  await tick();
  assert.equal($("problem").hidden, false);
  assert.equal($("problem").textContent, "The hub is not running.");
});

test("pairing text sends the user to the window on this PC", () => {
  const text = new JSDOM(source("popup.html")).window.document.getElementById("pairing").textContent;
  assert.match(text, /Open Candy Snatcher on this PC, go to Settings, press “Connect a browser”/);
});

test("opening the window posts /ext/show with the token and opens no tab", async () => {
  const worker = loadBackground(paired);
  const answer = await worker.send({ type: "library" });
  assert.equal(answer.ok, true);
  assert.equal(shows(worker).length, 1);
  assert.equal(shows(worker)[0].method, "POST");
  assert.equal(shows(worker)[0].headers.Authorization, "Bearer tok");
  assert.equal(shows(worker)[0].url, "http://127.0.0.1:8765/ext/show");
  assert.deepEqual(worker.calls.created, []);
});

test("an unpaired browser is told to pair and nothing is sent", async () => {
  const worker = loadBackground({ local: {} });
  const answer = await worker.send({ type: "library" });
  assert.deepEqual(answer, { ok: false, error: "Pair this browser with the hub first." });
  assert.deepEqual(worker.calls.requests, []);
});

test("opening the window says when the hub is not running", async () => {
  const worker = loadBackground({ ...paired, down: true });
  const answer = await worker.send({ type: "library" });
  assert.deepEqual(answer, { ok: false, error: "The hub is not running. Start Candy Snatcher on this PC." });
});

test("a refused token is forgotten when opening the window", async () => {
  const worker = loadBackground({ ...paired, hub: { "/ext/show": [401, {}] } });
  const answer = await worker.send({ type: "library" });
  assert.deepEqual(answer, { ok: false, error: "This browser is no longer paired. Pair it again." });
  assert.equal(worker.local.token, undefined);
});

test("a page in a tab cannot open the window", async () => {
  const worker = loadBackground(paired);
  const answer = await worker.send({ type: "library" }, { id: "me", tab: { id: 5 } });
  assert.equal(answer, undefined);
  assert.deepEqual(shows(worker), []);
});
