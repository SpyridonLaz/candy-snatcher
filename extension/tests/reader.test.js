"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { loadReader, plain } = require("./helpers.js");

const items = (from, count) => Array.from({ length: count }, (_, n) => ({ id: String(from + n), title: "t" }));
const imported = (tab) => tab.state.sent.filter((m) => m.type === "import-items");
const done = (tab) => tab.state.sent.filter((m) => m.type === "import-done");

test("readOnce waits until the number of items settles", async () => {
  const tab = loadReader({ collect: (s) => items(10000, Math.min(3, s.sleeps)) });
  const result = plain(await tab.reader.readOnce());
  assert.equal(result.status, "ok");
  assert.equal(result.items.length, 3);
});

test("readOnce gives up as empty after its time limit", async () => {
  const tab = loadReader();
  assert.equal((await tab.reader.readOnce()).status, "empty");
  assert.equal(tab.state.now, 20000);
});

for (const pathname of ["/login/", "/checkpoint/123", "/two_step_verification/x", "/two_factor"]) {
  test(`readOnce reports login on ${pathname}`, async () => {
    const tab = loadReader({ pathname, collect: () => items(10000, 2) });
    assert.equal((await tab.reader.readOnce()).status, "login");
  });
}

test("readOnce reports login when a password field is shown", async () => {
  const tab = loadReader({ html: '<body><input type="password"><div role="main"></div></body>' });
  assert.equal((await tab.reader.readOnce()).status, "login");
});

test("readOnce does not read pages other than Saved", async () => {
  const tab = loadReader({ pathname: "/savedstuff", collect: () => items(10000, 2) });
  assert.equal((await tab.reader.readOnce(3000)).status, "empty");
});

test("importAll finishes after six quiet rounds and sends each item once", async () => {
  const tab = loadReader({ collect: () => items(10000, 4) });
  const before = tab.document.body.children.length;
  await tab.reader.importAll();
  assert.equal(imported(tab).length, 1);
  assert.equal(tab.state.scrolls, 7);
  assert.deepEqual(done(tab), [{ type: "import-done", outcome: "done", found: 4, collections: 0, empty: [], unread: [] }]);
  assert.equal(tab.document.body.children.length, before, "banner is removed");
});

test("importAll sends more than 500 fresh items in batches without losing any", async () => {
  const tab = loadReader({ collect: () => items(10000, 1201) });
  await tab.reader.importAll();
  assert.deepEqual(imported(tab).map((m) => m.items.length), [500, 500, 201]);
  assert.equal(new Set(imported(tab).flatMap((m) => m.items.map((i) => i.id))).size, 1201);
  assert.equal(done(tab)[0].found, 1201);
});

test("importAll stops when Stop is pressed on the banner", async () => {
  const tab = loadReader({
    collect: (s) => items(10000, s.scrolls + 1),
    onSleep: (s) => { if (s.sleeps === 4) s.shadow.querySelector("button").click(); },
  });
  await tab.reader.importAll();
  assert.equal(done(tab)[0].outcome, "stopped");
});

test("importAll stops on a stop-import message", async () => {
  let tab;
  tab = loadReader({
    collect: (s) => items(10000, s.scrolls + 1),
    onSleep: (s) => { if (s.sleeps === 4) tab.message({ type: "stop-import" }); },
  });
  await tab.reader.importAll();
  assert.equal(done(tab)[0].outcome, "stopped");
});

test("importAll stops when a login page appears", async () => {
  const tab = loadReader({
    collect: (s) => items(10000, s.scrolls + 1),
    onSleep: (s, location) => { if (s.sleeps === 4) location.pathname = "/login"; },
  });
  await tab.reader.importAll();
  assert.equal(done(tab)[0].outcome, "login");
  assert.ok(tab.state.scrolls > 0, "the scroll loop was running");
});

test("importAll stops when the tab leaves the Saved page", async () => {
  const tab = loadReader({
    collect: (s) => items(10000, s.scrolls + 1),
    onSleep: (s, location) => { if (s.sleeps === 4) location.pathname = "/watch"; },
  });
  await tab.reader.importAll();
  assert.match(done(tab)[0].outcome, /left the Saved page/);
  assert.ok(tab.state.scrolls > 0, "the scroll loop was running");
});

test("importAll stops with the hub's error and does not count the refused items", async () => {
  const tab = loadReader({
    collect: () => items(10000, 3),
    send: (message) => (message.type === "import-items" ? { ok: false, error: "Hub says no" } : undefined),
  });
  await tab.reader.importAll();
  assert.deepEqual(done(tab), [{ type: "import-done", outcome: "Hub says no", found: 0, collections: 0, empty: [], unread: [] }]);
});

test("importAll waits while the tab is hidden", async () => {
  let readsWhileHidden = 0;
  const tab = loadReader({
    collect: (s) => {
      if (s.hidden && s.sleeps > 3) readsWhileHidden += 1;
      return items(10000, 2);
    },
    onSleep: (s) => { s.hidden = s.sleeps > 1 && s.sleeps < 40; },
  });
  await tab.reader.importAll();
  assert.equal(readsWhileHidden, 0);
  assert.equal(done(tab)[0].outcome, "done");
});

test("importAll ignores a second start while running", async () => {
  const tab = loadReader({ collect: () => items(10000, 2) });
  const first = tab.reader.importAll();
  assert.equal(tab.message({ type: "still-importing" }), true);
  await tab.reader.importAll();
  await first;
  assert.equal(done(tab).length, 1);
  assert.equal(tab.message({ type: "still-importing" }), false);
});

for (const pathname of ["/auth_platform/x", "/recover/initiate", "/consent/flow", "/privacy/consent/"]) {
  test(`readOnce reports login on ${pathname}`, async () => {
    const tab = loadReader({ pathname, collect: () => items(10000, 2) });
    assert.equal((await tab.reader.readOnce()).status, "login");
    assert.equal(tab.state.now, 0, "without waiting");
  });
}

test("readOnce treats staying away from Saved as needing a login", async () => {
  let reads = 0;
  const tab = loadReader({ pathname: "/", collect: () => { reads += 1; return items(10000, 2); } });
  assert.equal((await tab.reader.readOnce()).status, "login");
  assert.equal(tab.state.now, 3000);
  assert.equal(reads, 0);
});

test("readOnce puts up with three rounds away from Saved", async () => {
  const tab = loadReader({
    pathname: "/",
    collect: () => items(10000, 2),
    onSleep: (s, location) => { if (s.sleeps === 3) location.pathname = "/saved"; },
  });
  assert.equal((await tab.reader.readOnce()).status, "ok");
});

test("readOnce reads nothing when the page has no list", async () => {
  let reads = 0;
  const tab = loadReader({ html: "<body><a href='/reel/12345/'>x</a></body>", collect: () => { reads += 1; return items(10000, 2); } });
  assert.equal((await tab.reader.readOnce()).status, "empty");
  assert.equal(reads, 0);
});

test("importAll waits at least three seconds between scrolls", async () => {
  const tab = loadReader({ collect: (s) => items(10000, Math.min(20, s.scrolls + 1)) });
  await tab.reader.importAll();
  const gaps = tab.state.scrolledAt.slice(1).map((at, n) => at - tab.state.scrolledAt[n]);
  assert.ok(gaps.length >= 20);
  assert.ok(Math.min(...gaps) >= 3000, `shortest pause was ${Math.min(...gaps)} ms`);
});

test("importAll ends after four rounds without the list and never reads the rest of the page", async () => {
  const roots = [];
  let scrollsWhenGone;
  const tab = loadReader({
    collect: (s, root) => { roots.push(root.getAttribute("role")); return items(10000, s.scrolls + 1); },
    onSleep: (s) => {
      const list = tab.document.querySelector('[role="main"]');
      if (s.scrolls === 2 && list) {
        list.remove();
        scrollsWhenGone = s.scrolls;
      }
    },
  });
  await tab.reader.importAll();
  assert.match(done(tab)[0].outcome, /list disappeared/);
  assert.equal(tab.state.scrolls - scrollsWhenGone, 3);
  assert.deepEqual([...new Set(roots)], ["main"]);
});

test("importAll carries on when the list comes back in time", async () => {
  let list;
  const tab = loadReader({
    collect: (s) => items(10000, Math.min(8, s.scrolls + 1)),
    onSleep: (s) => {
      if (s.scrolls === 2 && !list) {
        list = tab.document.querySelector('[role="main"]');
        list.remove();
      }
      if (s.scrolls === 4) tab.document.body.append(list);
    },
  });
  await tab.reader.importAll();
  assert.equal(done(tab)[0].outcome, "done");
  assert.equal(done(tab)[0].found, 8);
});
