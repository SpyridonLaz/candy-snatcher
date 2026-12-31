"use strict";

// importAll over a whole made-up Saved page: the All list, the menu and every collection.

const test = require("node:test");
const assert = require("node:assert/strict");
const { fakeSaved, range } = require("./fake-saved.js");
const { loadReader } = require("./helpers.js");

const A = { id: "700001", name: "Cooking", items: range(20000, 2) };
const B = { id: "700002", name: "Travel", items: range(30000, 2) };
const many = (count) => Array.from({ length: count }, (_, n) => ({ id: String(700001 + n), name: `List ${n}`, items: [String(40000 + n)] }));
const ref = ({ id, name }) => ({ id, name });

/** Nothing may be filed under a collection it is not in. */
function assertFiledRight(tab, ...collections) {
  for (const item of tab.items()) {
    if (!item.collection) continue;
    const list = collections.find((entry) => entry.id === item.collection.id);
    assert.ok(list.items.includes(item.id), `${item.id} was filed under ${list.name}`);
  }
}

test("importAll reads All, then each collection, and reports how many it read", async () => {
  const tab = fakeSaved({ all: range(10000, 25), collections: [A, B] });
  const done = await tab.run();
  assert.deepEqual(done, { type: "import-done", outcome: "done", found: 29, collections: 2, empty: [], unread: [] });
  assert.deepEqual(tab.filed(A.id), A.items);
  assert.deepEqual(tab.filed(B.id), B.items);
  assert.deepEqual(tab.items().find((item) => item.id === "20000").collection, ref(A));
  assert.deepEqual(tab.fake.clicks.map((click) => click.id), [A.id, B.id]);
});

test("items of the All list carry no collection unless their card names one", async () => {
  const tab = fakeSaved({ all: ["10000", { id: "20000", ref: A }], collections: [{ ...A, items: ["20000"] }] });
  await tab.run();
  const fromAll = tab.batches()[0];
  assert.equal("collection" in fromAll.find((item) => item.id === "10000"), false);
  assert.deepEqual(fromAll.find((item) => item.id === "20000").collection, ref(A));
});

test("an item already sent from All is sent again with its collection and counted once", async () => {
  const tab = fakeSaved({ all: range(10000, 3), collections: [{ ...A, items: range(10000, 2) }] });
  const done = await tab.run();
  assert.deepEqual(tab.filed(A.id), ["10000", "10001"]);
  assert.equal(tab.items().length, 5);
  assert.equal(done.found, 3);
});

test("an item in two collections is sent once for each", async () => {
  const tab = fakeSaved({ collections: [{ ...A, items: ["10000"] }, { ...B, items: ["10000"] }] });
  await tab.run();
  assert.deepEqual(tab.items().filter((item) => item.id === "10000").map((item) => item.collection?.id), [undefined, A.id, B.id]);
});

test("an empty collection counts as read and sends nothing", async () => {
  const tab = fakeSaved({ collections: [{ ...A, items: [] }, B] });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.collections, done.unread], ["done", 2, []]);
  assert.deepEqual(tab.filed(A.id), []);
  assert.deepEqual(tab.filed(B.id), B.items);
});

test("without any collection the import ends after All and presses nothing", async () => {
  const tab = fakeSaved();
  const done = await tab.run();
  assert.deepEqual(done, { type: "import-done", outcome: "done", found: 3, collections: 0, empty: [], unread: [] });
  assert.deepEqual([tab.fake.clicks.length, tab.fake.morePresses, tab.fake.createPresses], [0, 0, 0]);
});

for (const [count, moreStep, presses] of [[5, undefined, 0], [6, undefined, 1], [14, 3, 3], [14, 2, 5]]) {
  test(`with ${count} collections See more is pressed ${presses} times, every one is read and Create never pressed`, async () => {
    const tab = fakeSaved({ collections: many(count), moreStep });
    const done = await tab.run();
    assert.equal(done.collections, count);
    assert.equal(tab.fake.morePresses, presses);
    assert.equal(tab.fake.createPresses, 0);
  });
}

// pauses, the loading mark and stalled lists
test("importAll waits at least three seconds between scrolls in every list", async () => {
  const tab = fakeSaved({ all: range(10000, 40), collections: [{ ...A, items: range(20000, 30) }] });
  await tab.run();
  const gaps = tab.state.scrolledAt.slice(1).map((at, n) => at - tab.state.scrolledAt[n]);
  assert.ok(Math.min(...gaps) >= 3000, `shortest pause was ${Math.min(...gaps)} ms`);
});

test("a list is finished after six quiet rounds while the loading mark was never seen", async () => {
  const tab = fakeSaved({ all: range(10000, 3) });
  await tab.run();
  assert.equal(tab.state.scrolls, 7); // one round with the items, six without
});

test("once the loading mark was seen, three quiet rounds finish a list", async () => {
  const tab = fakeSaved({ all: range(10000, 15) });
  await tab.run();
  assert.equal(tab.state.scrolls, 5); // ten items, five items, three quiet
});

test("the loading mark seen in All also shortens the wait in later collections", async () => {
  const tab = fakeSaved({ all: range(10000, 15), collections: [A] });
  await tab.run();
  assert.equal(tab.state.scrolls, 5 + 4); // the round with the items, then three quiet
});

test("rounds with the loading mark and nothing new do not count as quiet", async () => {
  const tab = fakeSaved({ all: range(10000, 35), allLoadDelay: 20 });
  const done = await tab.run();
  assert.equal(done.found, 35);
  assert.deepEqual(done.unread, []);
});

test("a stalled All list is named in unread and the collections are still read", async () => {
  const tab = fakeSaved({ all: range(10000, 25), allStallAt: 10, collections: [A] });
  const done = await tab.run();
  assert.deepEqual(done, { type: "import-done", outcome: "done", found: 12, collections: 1, empty: [], unread: ["the full list"] });
});

test("a list is given up after thirty rounds with the loading mark and nothing new", async () => {
  const tab = fakeSaved({ all: range(10000, 25), allStallAt: 10 });
  await tab.run();
  assert.equal(tab.state.scrolls, 30); // the round with the items and 29 waiting ones; the 30th gives up
});

test("a stalled collection is named in unread, not counted, and the next one is read", async () => {
  const tab = fakeSaved({ collections: [{ ...A, items: range(20000, 25), stallAt: 10 }, B] });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.collections, done.unread], ["done", 1, ["“Cooking”"]]);
  assert.deepEqual(tab.filed(B.id), B.items);
});

test("collections named on cards but missing from the menu end up in unread", async () => {
  const hidden = { id: "700009", name: "Old list" };
  const tab = fakeSaved({ all: [{ id: "10000", ref: hidden }, { id: "10001", ref: hidden }], collections: [A] });
  const done = await tab.run();
  assert.deepEqual(done.unread, ["“Old list”"]);
});

// opening a collection
test("the old list staying for some seconds is never filed under the new collection", async () => {
  const tab = fakeSaved({ all: range(10000, 8), collections: [{ ...A, swapAfter: 7000 }, { ...B, swapAfter: 12000 }] });
  const done = await tab.run();
  assert.deepEqual(done.unread, []);
  assertFiledRight(tab, A, B);
  assert.deepEqual(tab.filed(A.id), A.items);
  assert.deepEqual(tab.filed(B.id), B.items);
});

test("a collection whose list never replaces the old one is given up after 20 seconds with nothing filed", async () => {
  const tab = fakeSaved({ collections: [{ ...A, swapAfter: Infinity }, B] });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.collections, done.unread], ["done", 0, ["“Cooking”", "“Travel”"]]);
  assert.deepEqual([tab.filed(A.id), tab.filed(B.id)], [[], []]);
  assert.equal(tab.fake.clicks.length, 1);
  assert.equal(tab.state.now - tab.fake.clicks[0].at, 20000);
});

test("a click that does not change the address files nothing under that collection", async () => {
  const tab = fakeSaved({ collections: [{ ...A, dead: true }, B] });
  const done = await tab.run();
  assert.deepEqual(done.unread, ["“Cooking”", "“Travel”"]);
  assert.deepEqual([tab.filed(A.id), tab.filed(B.id), tab.fake.clicks.length], [[], [], 1]);
});

test("the collection after an empty one is filed correctly although its list comes late", async () => {
  const empty = { ...A, items: [] };
  const tab = fakeSaved({ collections: [empty, { ...B, swapAfter: 5000 }] });
  await tab.run();
  assert.deepEqual(tab.filed(A.id), []);
  assert.deepEqual(tab.filed(B.id), B.items);
});

// leaving the page
test("an address that changes to another list ends the import", async () => {
  const tab = fakeSaved({
    collections: [{ ...A, items: range(20000, 40) }, B],
    hooks: { onSleep: (s, location) => { if (location.search.includes(A.id) && s.scrolls > 8) location.search = `?list_id=${B.id}`; } },
  });
  const done = await tab.run();
  assert.match(done.outcome, /left the Saved page/);
  assertFiledRight(tab, { ...A, items: range(20000, 40) }, B);
  assert.equal(tab.fake.clicks.length, 1);
});

test("opening a collection from All while reading All ends the import", async () => {
  const tab = fakeSaved({
    all: range(10000, 60),
    hooks: { onSleep: (s, location) => { if (s.scrolls === 2) location.search = `?list_id=${A.id}`; } },
  });
  assert.match((await tab.run()).outcome, /left the Saved page/);
});

test("a login page that appears while a collection is opened ends the import as login", async () => {
  const tab = fakeSaved({
    collections: [A, B],
    hooks: { onClick: (s, location) => { location.pathname = "/login"; location.search = ""; } },
  });
  assert.equal((await tab.run()).outcome, "login");
});

test("leaving the Saved page while a collection is opened ends the import and says so", async () => {
  const tab = fakeSaved({
    collections: [A, B],
    hooks: { onClick: (s, location) => { location.pathname = "/watch"; location.search = ""; } },
  });
  assert.match((await tab.run()).outcome, /left the Saved page/);
});

// hidden tab
test("a hidden tab gets one paused message, nothing is read or pressed, then the running text returns", async () => {
  let at;
  const tab = fakeSaved({
    collections: [A],
    hooks: {
      onSleep: (s) => {
        if (s.scrolls === 2 && at === undefined) at = s.sleeps;
        s.hidden = at !== undefined && s.sleeps < at + 100;
      },
    },
  });
  const done = await tab.run();
  const texts = tab.progress();
  const paused = texts.indexOf("Import paused. Open the Facebook tab to continue.");
  assert.equal(texts.filter((text) => text.startsWith("Import paused")).length, 1);
  assert.equal(texts[paused + 1], texts[paused - 1]);
  assert.equal(done.outcome, "done");
  assert.equal(tab.fake.clicks[0].hidden, false);
});

test("Stop works while the import is paused", async () => {
  let tab;
  tab = fakeSaved({
    collections: [A],
    hooks: {
      onSleep: (s) => {
        s.hidden = s.scrolls >= 2;
        if (s.sleeps === 10) tab.message({ type: "stop-import" });
      },
    },
  });
  assert.equal((await tab.run()).outcome, "stopped");
  assert.equal(tab.fake.clicks.length, 0);
});

test("Stop works while a collection is being opened", async () => {
  let tab;
  tab = fakeSaved({
    collections: [{ ...A, swapAfter: Infinity }, B],
    hooks: { onClick: () => tab.message({ type: "stop-import" }) },
  });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.collections, done.unread], ["stopped", 0, []]);
  assert.equal(tab.fake.clicks.length, 1);
  assert.deepEqual(tab.filed(A.id), []);
});

test("Stop works between two collections", async () => {
  let tab;
  // All and the first collection take seven scrolls each, so this is the pause after the first collection's last one.
  tab = fakeSaved({
    collections: [A, B],
    hooks: { onSleep: (s) => { if (s.scrolls === 14) tab.message({ type: "stop-import" }); } },
  });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.collections], ["stopped", 1]);
  assert.equal(tab.fake.clicks.length, 1);
});

test("Stop while the collections are being shown presses See more no further", async () => {
  let tab;
  tab = fakeSaved({ collections: many(14), moreStep: 3, hooks: { onMore: () => tab.message({ type: "stop-import" }) } });
  const done = await tab.run();
  assert.equal(done.outcome, "stopped");
  assert.equal(tab.fake.morePresses, 1);
  assert.equal(tab.fake.clicks.length, 0);
});

// messages and errors
test("progress names the collection and its place in the order", async () => {
  const tab = fakeSaved({ collections: [A, B] });
  await tab.run();
  assert.equal(tab.progress()[0], "Reading all saved items.");
  assert.ok(tab.progress().includes("Reading “Travel”, collection 2 of 2."));
});

test("a collection's items are sent in batches of at most 500", async () => {
  const roots = range(20000, 1201).map((id) => ({ id, title: "t" }));
  let location;
  const tab = loadReader({
    collect: () => (location.search ? roots : [{ id: "10000", title: "t" }]),
    collections: () => [{ id: A.id, name: A.name, link: { closest: () => ({}), click: () => { location.search = `?list_id=${A.id}`; tab.document.querySelector("a")?.remove(); } } }],
  });
  location = tab.location;
  await tab.reader.importAll();
  const sizes = tab.state.sent.filter((m) => m.type === "import-items").map((m) => m.items.length);
  assert.deepEqual(sizes, [1, 500, 500, 201]);
  assert.equal(tab.state.sent.at(-1).found, 1202);
});

test("the hub refusing a collection's items ends the import with its error", async () => {
  const tab = fakeSaved({
    collections: [A, B],
    send: (message) => (message.items?.[0].collection ? { ok: false, error: "Hub says no" } : { ok: true }),
  });
  const done = await tab.run();
  assert.deepEqual(done, { type: "import-done", outcome: "Hub says no", found: 3, collections: 0, empty: [], unread: [] });
  assert.equal(tab.fake.clicks.length, 1);
});

// slow and interrupted opening, and interruptions around See more
test("a tab hidden for longer than 20 seconds while a collection opens does not make it unread", async () => {
  let clicked;
  const tab = fakeSaved({
    collections: [{ ...A, swapAfter: 40000 }], // nothing loads before the tab has been shown again
    hooks: {
      onClick: (s) => { clicked = s.now; },
      onSleep: (s) => { s.hidden = clicked !== undefined && s.now < clicked + 30000; },
    },
  });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.collections, done.unread], ["done", 1, []]);
  assert.deepEqual(tab.filed(A.id), A.items);
  assert.ok(tab.progress().includes("Import paused. Open the Facebook tab to continue."));
});

test("Stop works while the tab is hidden during the opening of a collection", async () => {
  let tab;
  let clicked;
  tab = fakeSaved({
    collections: [{ ...A, swapAfter: Infinity }],
    hooks: {
      onClick: (s) => { clicked = s.sleeps; },
      onSleep: (s) => {
        s.hidden = clicked !== undefined;
        if (s.sleeps === clicked + 40) tab.message({ type: "stop-import" });
      },
    },
  });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.unread], ["stopped", []]);
});

test("a login page that appears some seconds into opening a collection ends the import as login", async () => {
  let clicked;
  const tab = fakeSaved({
    collections: [{ ...A, swapAfter: Infinity }, B],
    hooks: {
      onClick: (s) => { clicked = s.sleeps; },
      onSleep: (s, location) => { if (s.sleeps === clicked + 5) location.pathname = "/checkpoint/1"; },
    },
  });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.unread], ["login", []]);
  assert.equal(tab.fake.clicks.length, 1);
});

for (const [what, change, outcome] of [
  ["a login page", (location) => { location.pathname = "/login"; }, /^login$/],
  ["leaving the Saved page", (location) => { location.pathname = "/watch"; }, /left the Saved page/],
]) {
  test(`${what} right after See more ends the import before any collection is opened`, async () => {
    const tab = fakeSaved({ collections: many(14), moreStep: 3, hooks: { onMore: (s, location) => change(location) } });
    const done = await tab.run();
    assert.match(done.outcome, outcome);
    assert.deepEqual([tab.fake.morePresses, tab.fake.clicks.length, done.unread], [1, 0, []]);
  });

  test(`${what} before See more means it is not pressed`, async () => {
    // All takes seven scrolls, so this is the pause after its last one.
    const tab = fakeSaved({ collections: many(6), hooks: { onSleep: (s, location) => { if (s.scrolls === 7) change(location); } } });
    const done = await tab.run();
    assert.match(done.outcome, outcome);
    assert.deepEqual([tab.fake.morePresses, tab.fake.clicks.length], [0, 0]);
  });
}

test("Stop during the only See more press opens no collection", async () => {
  let tab;
  tab = fakeSaved({ collections: many(6), hooks: { onMore: () => tab.message({ type: "stop-import" }) } });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.collections, done.unread], ["stopped", 0, []]);
  assert.equal(tab.fake.clicks.length, 0);
});

test("See more is not pressed while the tab is hidden", async () => {
  const pressedHidden = [];
  let hiddenFrom;
  const tab = fakeSaved({
    collections: many(14),
    moreStep: 3,
    hooks: {
      onMore: (s) => {
        pressedHidden.push(s.hidden);
        hiddenFrom ??= s.sleeps;
      },
      onSleep: (s) => { s.hidden = hiddenFrom !== undefined && s.sleeps < hiddenFrom + 30; },
    },
  });
  const done = await tab.run();
  assert.deepEqual(pressedHidden, [false, false, false]);
  assert.deepEqual([done.outcome, done.collections], ["done", 14]);
});

// See more that is slow or silent (R-24)
const REST = "the rest of your collections";

for (const moreDelay of [3000, 8000, 19000]) {
  test(`collections that appear ${moreDelay / 1000} s after See more are all read`, async () => {
    const tab = fakeSaved({ collections: many(8), moreDelay });
    const done = await tab.run();
    assert.deepEqual([done.outcome, done.collections, done.unread, tab.fake.morePresses], ["done", 8, [], 1]);
  });
}

test("when See more brings nothing, the visible collections are read and the rest is named as unread", async () => {
  const tab = fakeSaved({ collections: many(8), moreDelay: Infinity });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.collections, done.unread], ["done", 5, [REST]]);
  assert.deepEqual([tab.fake.morePresses, tab.fake.createPresses], [1, 0]);
});

test("collections drawn a moment after the first new one are read too", async () => {
  const tab = fakeSaved({ collections: many(9), moreTrickle: 500 });
  const done = await tab.run();
  assert.deepEqual([done.collections, done.unread], [9, []]);
});

test("time with the tab hidden does not count while waiting for See more", async () => {
  let pressed;
  const tab = fakeSaved({
    collections: many(8),
    moreDelay: 35000,
    hooks: {
      onMore: (s) => { pressed = s.now; },
      onSleep: (s) => { s.hidden = pressed !== undefined && s.now < pressed + 30000; },
    },
  });
  const done = await tab.run();
  assert.deepEqual([done.collections, done.unread], [8, []]);
});

for (const [what, change, outcome] of [
  ["Stop", (tab) => tab.message({ type: "stop-import" }), /^stopped$/],
  ["a login page", (tab) => { tab.location.pathname = "/login"; }, /^login$/],
  ["leaving the Saved page", (tab) => { tab.location.pathname = "/watch"; }, /left the Saved page/],
]) {
  test(`${what} while waiting for See more ends the import at once`, async () => {
    let tab;
    let pressed;
    tab = fakeSaved({
      collections: many(8),
      moreDelay: Infinity,
      hooks: {
        onMore: (s) => { pressed = s.now; },
        onSleep: (s) => { if (s.now === pressed + 5000) change(tab); },
      },
    });
    const done = await tab.run();
    assert.match(done.outcome, outcome);
    assert.deepEqual([done.unread, tab.fake.clicks.length], [[], 0]);
    assert.ok(tab.state.now <= pressed + 6000);
  });
}

// A page that has no menu any more: nothing else would notice that the import has to end.
for (const [what, pathname, outcome] of [["a login page", "/login", /^login$/], ["another page", "/watch", /left the Saved page/]]) {
  test(`${what} without the menu, right after All, does not end as done`, async () => {
    const tab = fakeSaved({
      hooks: {
        onSleep: (s, location) => {
          if (s.scrolls !== 7) return;
          location.pathname = pathname;
          tab.document.querySelector('[role="navigation"]').remove();
        },
      },
    });
    assert.match((await tab.run()).outcome, outcome);
  });
}

// slow, empty and missing collections (R-26)
const EMPTY = { ...A, items: [] };

for (const [before, all] of [["seen", range(10000, 15)], ["never seen", range(10000, 3)]]) {
  for (const seconds of [8, 17]) {
    for (const [first, previous] of [["an empty", EMPTY], ["a non-empty", A]]) {
      test(`a list that takes ${seconds} s after ${first} collection is read (loading mark ${before})`, async () => {
        const tab = fakeSaved({ all, collections: [previous, { ...B, swapAfter: seconds * 1000 }] });
        const done = await tab.run();
        assert.deepEqual([done.collections, done.unread], [2, []]);
        assert.deepEqual(done.empty, previous === EMPTY ? ["“Cooking”"] : []);
        assert.deepEqual(tab.filed(A.id), previous.items);
        assert.deepEqual(tab.filed(B.id), B.items);
      });
    }
  }
}

for (const [before, all, scrolls] of [["seen", range(10000, 15), 5 + 7], ["never seen", range(10000, 3), 7 + 7]]) {
  test(`an empty collection is finished after seven quiet rounds (loading mark ${before})`, async () => {
    const tab = fakeSaved({ all, collections: [EMPTY] });
    const done = await tab.run();
    assert.equal(tab.state.scrolls, scrolls);
    assert.deepEqual([done.collections, done.empty, done.unread], [1, ["“Cooking”"], []]);
  });
}

test("an empty collection that an item in All names is unread, not empty", async () => {
  const tab = fakeSaved({ all: [{ id: "10000", ref: A }], collections: [EMPTY, B] });
  const done = await tab.run();
  assert.deepEqual([done.collections, done.empty, done.unread], [1, [], ["“Cooking”"]]);
  assert.deepEqual(tab.filed(B.id), B.items);
});

test("a collection named on a card in All and read from the menu is not unread", async () => {
  const tab = fakeSaved({ all: [{ id: "20000", ref: A }], collections: [A] });
  const done = await tab.run();
  assert.deepEqual([done.collections, done.unread], [1, []]);
});

test("a list that comes after 21.5 s is never filed, and no further collection is opened", async () => {
  const C = { id: "700003", name: "Music", items: range(50000, 2) };
  const tab = fakeSaved({ collections: [B, { ...A, swapAfter: 21500 }, C] });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.collections, done.unread], ["done", 1, ["“Cooking”", "“Music”"]]);
  assert.deepEqual(tab.fake.clicks.map((click) => click.id), [B.id, A.id]);
  assert.deepEqual([tab.filed(A.id), tab.filed(C.id)], [[], []]);
});

test("a collection whose link has gone from the menu is unread and the rest are still read", async () => {
  const C = { id: "700003", name: "Music", items: range(50000, 2) };
  const tab = fakeSaved({
    collections: [A, B, C],
    hooks: { onClick: () => tab.document.querySelector(`[role="navigation"] a[href*="${B.id}"]`)?.remove() },
  });
  const done = await tab.run();
  assert.deepEqual([done.collections, done.unread], [2, ["“Travel”"]]);
  assert.deepEqual(tab.filed(C.id), C.items);
});

// the loading mark
test("a loading mark outside main does not hold up the list", async () => {
  let added = false;
  const tab = fakeSaved({
    hooks: {
      onSleep: () => {
        if (added) return;
        added = true;
        tab.document.body.insertAdjacentHTML("beforeend", '<div data-visualcompletion="loading-state"></div>');
      },
    },
  });
  const done = await tab.run();
  assert.deepEqual([tab.state.scrolls, done.unread], [7, []]);
});

test("a loading mark that shows up after quiet rounds starts the count again", async () => {
  const tab = loadReader({
    collect: (s) => [{ id: "10000", title: "t" }, ...(s.scrolls >= 6 ? [{ id: "10001", title: "t" }] : [])],
    onSleep: (s) => {
      const main = tab.document.querySelector('[role="main"]');
      main.querySelector('[data-visualcompletion]')?.remove();
      // there during the fourth round only, after two quiet ones
      if (s.scrolls === 3) main.insertAdjacentHTML("beforeend", '<div data-visualcompletion="loading-state"></div>');
    },
  });
  await tab.reader.importAll();
  assert.equal(tab.state.sent.at(-1).found, 2);
});

test("an import after a stopped one runs to the end", async () => {
  let stop = true;
  const tab = fakeSaved({
    collections: [A],
    hooks: { onSleep: (s) => { if (stop && s.scrolls === 2) tab.message({ type: "stop-import" }); } },
  });
  await tab.reader.importAll();
  stop = false;
  await tab.reader.importAll();
  assert.deepEqual(tab.done().map((message) => message.outcome), ["stopped", "done"]);
});

// R-32, R-37
for (const moreTrickle of [1100, 2100]) {
  test(`the rest of the menu drawn ${moreTrickle / 1000} s after the first new collection is read too`, async () => {
    const tab = fakeSaved({ collections: many(9), moreTrickle });
    const done = await tab.run();
    assert.deepEqual([done.collections, done.unread], [9, []]);
  });
}

test("collections in a menu without the navigation role are read, the rest is named as unread and See more is left alone", async () => {
  const tab = fakeSaved({ collections: many(8) });
  tab.document.querySelector('[role="navigation"]').removeAttribute("role");
  const done = await tab.run();
  assert.deepEqual([done.collections, done.unread], [5, [REST]]);
  assert.deepEqual(tab.filed(many(8)[4].id), many(8)[4].items);
  assert.equal(tab.fake.morePresses, 0);
});

test("a click that does nothing after an empty collection does not count as opening the next one", async () => {
  const tab = fakeSaved({ collections: [{ ...A, items: [] }, { ...B, dead: true }] });
  const done = await tab.run();
  assert.deepEqual([done.outcome, done.empty, done.unread], ["done", ["“Cooking”"], ["“Travel”"]]);
  assert.equal(done.collections, 1);
});

// R-36
test("readOnce finds a content not available page with a Help link empty", async () => {
  const tab = loadReader({
    parse: true,
    html: '<body><div role="main"><div><span>This content is not available</span></div>' +
      '<div><a href="https://www.facebook.com/help/">Help Center</a></div></div></body>',
  });
  assert.deepEqual(JSON.parse(JSON.stringify(await tab.reader.readOnce())), { status: "empty", items: [] });
});
