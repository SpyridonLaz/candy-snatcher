"use strict";

// reader.js on an Instagram-like list: it keeps only the rows near the window and loads more at the bottom.
const test = require("node:test");
const assert = require("node:assert/strict");
const { loadReader } = require("./helpers.js");

const ROW = 300; // px, three items in each
const HEIGHT = 900; // of the window

/** code(n) is the n-th saved item. near: rows kept above and below, about 50 items in all. */
function instagram({ total = 150, batch = 21, loadsAfter = 2, near = 7, gap = 0 } = {}) {
  const code = (n) => `ITEM_${String(n).padStart(4, "0")}`;
  const view = { y: 0, loaded: Math.min(batch, total), waited: 0, most: 0, jumps: [] };
  const top = (row) => row * ROW + (gap && row >= gap.after ? gap.px : 0);
  const height = () => top(Math.ceil(view.loaded / 3) - 1) + ROW;
  let list;
  const draw = () => {
    let cards = "";
    let shown = 0;
    for (let n = 0; n < view.loaded; n += 1) {
      const y = top(Math.floor(n / 3));
      if (y + ROW <= view.y - near * ROW || y >= view.y + HEIGHT + near * ROW) continue;
      shown += 1;
      cards += `<a href="/p/${code(n)}/"><img alt="item ${n}"></a>`;
    }
    view.most = Math.max(view.most, shown);
    list.innerHTML = cards + (view.loaded < total ? '<div data-visualcompletion="loading-state"></div>' : "");
  };
  const move = (dy) => {
    view.jumps.push(dy);
    view.y = Math.max(0, Math.min(view.y + dy, height() - HEIGHT));
    draw();
  };
  const tab = loadReader({
    html: '<body><nav><a href="/p/NOT_SAVED/">nav</a></nav><main></main></body>',
    pathname: "/me/saved/all-posts/",
    parse: "insta.js",
    sleepLimit: 2000,
    onSleep: () => {
      if (view.loaded >= total || view.y + HEIGHT < height() - ROW) return;
      view.waited += 1;
      if (view.waited < loadsAfter) return;
      view.waited = 0;
      view.loaded = Math.min(view.loaded + batch, total);
      draw();
    },
  });
  list = tab.document.querySelector("main");
  Object.defineProperty(tab.document.documentElement, "scrollHeight", { get: height });
  Object.assign(tab.context.window, {
    innerHeight: HEIGHT,
    scrollBy: (x, dy) => move(dy),
    scrollTo: (x, y) => move(y - view.y),
  });
  Object.defineProperty(tab.context.window, "scrollY", { get: () => view.y });
  draw();
  const sent = () => tab.state.sent.filter((m) => m.type === "import-items").flatMap((m) => m.items);
  const done = () => tab.state.sent.find((m) => m.type === "import-done");
  const all = Array.from({ length: total }, (_, n) => code(n));
  return { tab, view, sent, done, all };
}

test("every item of a list that drops far rows comes by once and in order", async () => {
  const page = instagram();
  await page.tab.reader.importAll();
  assert.deepEqual(page.sent().map((item) => item.id), page.all);
  assert.ok(page.view.most <= 60, `the fake page held ${page.view.most} items`);
  assert.deepEqual([page.done().outcome, page.done().found, page.done().collections, page.done().unread], ["done", 150, 0, []]);
});

test("each scroll step is less than one screen", async () => {
  const page = instagram({ total: 60 });
  await page.tab.reader.importAll();
  assert.ok(page.view.jumps.length > 0);
  assert.ok(page.view.jumps.every((dy) => dy === HEIGHT * 0.9), page.view.jumps.join());
});

test("a list that is slow to load is not finished while the loading mark is there", async () => {
  const page = instagram({ total: 63, loadsAfter: 15 });
  await page.tab.reader.importAll();
  assert.deepEqual(page.sent().map((item) => item.id), page.all);
});

test("a long stretch without new items does not end the list before the window is at the bottom", async () => {
  const page = instagram({ total: 42, batch: 42, gap: { after: 7, px: 20000 } });
  await page.tab.reader.importAll();
  assert.deepEqual(page.sent().map((item) => item.id), page.all);
});

test("no collections are read and every message carries only the list", async () => {
  const page = instagram({ total: 30 });
  await page.tab.reader.importAll();
  assert.ok(page.sent().every((item) => !("collection" in item)));
  const reads = page.tab.state.sent.filter((m) => m.type === "import-items").map((m) => Object.keys(m.read).sort());
  assert.ok(reads.every((keys) => keys.join() === "at,list"));
});

test("a dialog on the way stops the import as a sign-in", async () => {
  const page = instagram();
  const send = page.tab.context.chrome.runtime.sendMessage;
  page.tab.context.chrome.runtime.sendMessage = async (message) => {
    if (message.type === "import-items") page.tab.document.body.insertAdjacentHTML("beforeend", '<div role="dialog">Hi</div>');
    return send(message);
  };
  await page.tab.reader.importAll();
  assert.equal(page.done().outcome, "login");
  assert.equal(page.view.jumps.length, 1);
});

test("items already loaded far below the window are not jumped over", async () => {
  const page = instagram({ total: 150, batch: 150 });
  await page.tab.reader.importAll();
  assert.deepEqual(page.sent().map((item) => item.id), page.all);
});
