"use strict";

// Where each batch stands in its list, so the hub can keep the order the items were saved in.

const test = require("node:test");
const assert = require("node:assert/strict");
const { fakeSaved, range } = require("./fake-saved.js");
const { loadBackground, loadReader, source, ITEMS } = require("./helpers.js");

const A = { id: "700001", name: "Cooking", items: range(20000, 15) };
const B = { id: "700002", name: "Travel", items: range(30000, 2) };
const BEGAN = 1_700_000_000_000;
const keys = (message) => message.items.map((item) => item.id || item.url);

async function imported(options) {
  const tab = fakeSaved(options);
  tab.state.now = BEGAN;
  await tab.run();
  return tab.state.sent.filter((message) => message.type === "import-items");
}

test("each batch of the full list carries the list so far", async () => {
  const batches = await imported({ all: range(10000, 25) });
  assert.ok(batches.length > 1, "more than one batch is needed");
  const sent = [];
  for (const batch of batches) {
    sent.push(...keys(batch));
    assert.deepEqual(batch.read, { at: BEGAN, list: sent });
  }
  assert.deepEqual(sent, range(10000, 25));
});

test("a collection batch carries that collection so far, and that the full list was read whole", async () => {
  const batches = await imported({ all: range(10000, 25), collections: [A, B] });
  for (const { id, items } of [A, B]) {
    const sent = [];
    for (const batch of batches.filter((batch) => batch.read.collection && batch.items[0].collection.id === id)) {
      sent.push(...keys(batch));
      assert.deepEqual(batch.read, { at: BEGAN, list: sent, collection: true, whole: true });
    }
    assert.deepEqual(sent, items);
  }
  assert.ok(batches.filter((batch) => batch.read.collection).length > 2, "the long collection needs two batches");
});

test("a full list that stalled is not called whole", async () => {
  const batches = await imported({ all: range(10000, 25), allStallAt: 20, collections: [B] });
  const own = batches.filter((batch) => batch.read.collection);
  assert.deepEqual(own.map((batch) => batch.read.whole), [false]);
});

/** An import over stub pages: jsdom is too slow to parse thousands of cards, and the limit is the reader's. */
async function importedStub(count) {
  const items = (ids) => ids.map((id) => ({ id }));
  const all = items(range(10000, count));
  const own = items(B.items);
  const link = { click: () => { tab.location.search = `?list_id=${B.id}`; }, closest: () => ({}) };
  const tab = loadReader({
    collect: () => (tab.location.search ? own : all),
    collections: () => [{ id: B.id, name: B.name, link }],
  });
  await tab.reader.importAll();
  return tab.state.sent.filter((message) => message.type === "import-items");
}

for (const [count, whole] of [[3000, true], [3001, false], [3020, false]]) {
  test(`of ${count} saved items the last 3000 keys go along, and the list is ${whole ? "" : "not "}called whole`, async () => {
    const batches = await importedStub(count);
    const full = batches.filter((batch) => !batch.read.collection);
    assert.equal(full.flatMap(keys).length, count);
    assert.deepEqual(full.at(-1).read.list, range(10000 + count - 3000, 3000));
    assert.deepEqual(batches.filter((batch) => batch.read.collection).map((batch) => batch.read.whole), [whole]);
  });
}

test("check sends the moment it read the page and the list it saw", async () => {
  const bg = loadBackground();
  const before = Date.now();
  await bg.context.check(false);
  const { read } = bg.posted()[0];
  assert.deepEqual(Object.keys(read).sort(), ["at", "list"]);
  assert.deepEqual([...read.list], ITEMS.map((item) => item.id || item.url));
  assert.ok(read.at >= before && read.at <= Date.now());
});

test("an import batch reaches the hub with its reading", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  const read = { at: BEGAN, list: ["12345"], collection: true, whole: true };
  await bg.send({ type: "import-items", items: ITEMS, read }, { id: "me", tab: { id: 5 } });
  assert.deepEqual(bg.posted(), [{ site: "facebook", items: ITEMS, read }]);
});

test("the extension that sends the order is version 0.4.0", () => {
  assert.equal(JSON.parse(source("manifest.json")).version, "0.4.0");
});
