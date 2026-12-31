"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");
const { source, tick } = require("./helpers.js");

async function open(data) {
  const dom = new JSDOM(source("popup.html"));
  const sent = [];
  const chrome = { runtime: { sendMessage: async (message) => { sent.push(message.type); return { ok: true, data }; } } };
  const context = vm.createContext({ document: dom.window.document, chrome, setInterval: () => 0 });
  vm.runInContext(source("popup.js"), context);
  await tick();
  return { $: (id) => dom.window.document.getElementById(id), sent };
}

test("popup shows pairing for an unpaired browser", async () => {
  const { $ } = await open({ paired: false, busy: false, importing: false, blocked: false });
  assert.equal($("pairing").hidden, false);
  assert.equal($("actions").hidden, true);
  assert.equal($("last").textContent, "Not checked yet.");
});

test("popup shows Stop and counts during an import", async () => {
  const { $, sent } = await open({
    paired: true, busy: false, importing: true, blocked: false,
    counts: { done: 2, queued: 1, downloading: 1, failed: 0 },
  });
  assert.equal($("stop").hidden, false);
  assert.equal($("check").disabled, true);
  assert.equal($("counts").textContent, "2 saved, 2 waiting, 0 failed");
  $("stop").click();
  await tick();
  assert.ok(sent.includes("stop"));
});

const idle = { paired: true, busy: false, starting: false, importing: false, imported: false, blocked: false };

for (const imported of [false, true]) {
  test(`neither Import nor Check is highlighted (imported: ${imported}), Import comes first`, async () => {
    const { $ } = await open({ ...idle, imported });
    assert.ok($("import").compareDocumentPosition($("check")) & 4, "Import is above Check");
    assert.equal($("import").classList.contains("main"), false);
    assert.equal($("check").classList.contains("main"), false);
  });
}

test("popup says it is starting the import, not checking", async () => {
  const { $ } = await open({ ...idle, busy: true, starting: true });
  assert.equal($("import").textContent, "Starting import…");
  assert.equal($("import").disabled, true);
  assert.equal($("check").textContent, "Check for new saves");
  assert.equal($("check").disabled, true);
});
