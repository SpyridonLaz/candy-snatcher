"use strict";

// background.js: starting and ending an import, and tabs that disappear.

const test = require("node:test");
const assert = require("node:assert/strict");
const { loadBackground, ITEMS } = require("./helpers.js");

const importer = (tabId) => ({ id: "me", tab: { id: tabId } });
const running = (options) => loadBackground({ ...options, session: { importTab: 5 } });
const done = (bg, fields) =>
  bg.send({ type: "import-done", outcome: "done", found: 3, collections: 2, unread: [], ...fields }, importer(5));

test("startImport records that it is starting before the tab opens", async () => {
  const bg = loadBackground();
  const create = bg.chrome.tabs.create;
  let before;
  bg.chrome.tabs.create = async (properties) => {
    before = bg.local.last?.text;
    return create(properties);
  };
  await bg.send({ type: "import" });
  assert.match(before, /^Import starting/);
});

test("status says starting only while an import is being started", async () => {
  const bg = loadBackground();
  const create = bg.chrome.tabs.create;
  let during;
  bg.chrome.tabs.create = async (properties) => {
    during = (await bg.send({ type: "status" })).data;
    return create(properties);
  };
  await bg.send({ type: "import" });
  assert.deepEqual([during.starting, during.busy, during.importing], [true, true, false]);
  bg.options.stillImporting = true;
  assert.equal((await bg.send({ type: "status" })).data.starting, false);
});

test("status says imported only after a complete import", async () => {
  assert.equal((await loadBackground().send({ type: "status" })).data.imported, false);
  assert.equal((await loadBackground({ local: { token: "tok", imported: true } }).send({ type: "status" })).data.imported, true);
});

test("a complete import is noted, remembered and its tab closed", async () => {
  const bg = running();
  await done(bg);
  assert.equal(bg.local.imported, true);
  assert.deepEqual(bg.calls.removed, [5]);
  assert.deepEqual(bg.reports(), [{ kind: "import", text: "Import finished: 3 saved items read, 2 collections." }]);
});

test("one collection is reported in the singular", async () => {
  const bg = running();
  await done(bg, { collections: 1 });
  assert.match(bg.reports()[0].text, /1 collection\.$/);
});

test("an import with unread lists is a problem that names them and is not remembered as complete", async () => {
  const bg = running();
  await done(bg, { unread: ["the full list", "“Travel”"] });
  const [report] = bg.reports();
  assert.equal(report.kind, "problem");
  assert.equal(report.text, "Import not complete. Run it again later to get the rest. 3 saved items read, 2 collections. Not read to the end: the full list, “Travel”.");
  assert.ok(!bg.local.imported);
  assert.equal(bg.session.importTab, undefined);
});

test("a stopped import is not remembered as complete", async () => {
  const bg = running();
  await done(bg, { outcome: "stopped" });
  assert.ok(!bg.local.imported);
  assert.match(bg.reports()[0].text, /^Import stopped: 3 saved items read/);
});

test("a later incomplete import does not forget an earlier complete one", async () => {
  const bg = running({ local: { token: "tok", imported: true } });
  await done(bg, { unread: ["“Travel”"] });
  assert.equal(bg.local.imported, true);
});

test("a failed import is not remembered as complete", async () => {
  const bg = running();
  await done(bg, { outcome: "Hub says no" });
  assert.ok(!bg.local.imported);
  assert.deepEqual(bg.reports(), [{ kind: "problem", text: "Import stopped after 3 items: Hub says no" }]);
});

test("progress is noted as import only from the import's own tab", async () => {
  const bg = running();
  assert.equal((await bg.send({ type: "import-progress", text: "other" }, importer(6))).ok, false);
  assert.deepEqual(bg.reports(), []);
  await bg.send({ type: "import-progress", text: "Reading all saved items." }, importer(5));
  assert.deepEqual(bg.reports(), [{ kind: "import", text: "Reading all saved items." }]);
  assert.equal(bg.local.last.text, "Reading all saved items.");
});

test("items keep their collection on the way to the hub", async () => {
  const bg = running();
  const items = [{ id: "11111", title: "a", collection: { id: "700001", name: "Cooking" } }];
  await bg.send({ type: "import-items", items }, importer(5));
  assert.deepEqual(bg.posted(), [{ site: "facebook", items }]);
});

test("the check summary points to Import everything until an import was complete", async () => {
  const before = loadBackground();
  await before.context.check(false);
  assert.match(before.reports()[0].text, /^Checked the newest items.*not read yet\. Use Import everything\.$/);
  const after = loadBackground({ local: { token: "tok", imported: true } });
  await after.context.check(false);
  assert.equal(after.reports()[0].text, "Checked the newest items in Facebook Saved: 1 new video.");
});

test("after a complete import a check of only new items warns that older ones may be missing", async () => {
  const items = Array.from({ length: 8 }, (_, n) => ({ id: String(10000 + n) }));
  const bg = loadBackground({
    local: { token: "tok", imported: true },
    pages: [{ status: "ok", items }],
    hub: { "/ext/items": [200, { added: 8, known: 0, unsupported: 0 }] },
  });
  await bg.context.check(false);
  assert.match(bg.reports()[0].text, /older saves may be missing/);
});

// The user closes the Facebook tab at one step; everything that touches the tab afterwards fails as in Chrome.
const MESSAGES = ["No tab with id: 1.", "The tab was closed.", "Frame with ID 0 was removed."];

const injectStep = (bg, wanted, message) => {
  const inject = bg.chrome.scripting.executeScript;
  bg.chrome.scripting.executeScript = async (details) => {
    if (wanted(details)) {
      bg.closeTab(1);
      throw new Error(message);
    }
    return inject(details);
  };
};
const STEPS = {
  "while the page loads": (bg) => {
    const create = bg.chrome.tabs.create;
    bg.chrome.tabs.create = async (properties) => {
      const tab = await create(properties);
      bg.closeTab(tab.id);
      return tab;
    };
  },
  "while the scripts are added": (bg, message) => injectStep(bg, (details) => details.files, message),
  "while the reader starts": (bg, message) => injectStep(bg, (details) => details.func, message),
};

for (const [step, arrange] of Object.entries(STEPS)) {
  for (const message of step === "while the page loads" ? MESSAGES.slice(0, 1) : MESSAGES) {
    test(`check: the tab closed ${step} (${message}) gives a plain sentence`, async () => {
      const bg = loadBackground();
      arrange(bg, message);
      await bg.context.check(false);
      assert.match(bg.local.last.text, /^Check stopped: the Facebook tab was closed/);
      assert.equal(bg.local.last.kind, "problem");
      assert.ok(!bg.local.blocked);
      assert.equal(bg.session.checkTab, undefined);
      assert.equal(bg.posted().length, 0);
    });

    test(`import: the tab closed ${step} (${message}) gives a plain sentence`, async () => {
      const bg = loadBackground();
      arrange(bg, message);
      const answer = await bg.send({ type: "import" });
      assert.match(answer.error, /^Import stopped: the Facebook tab was closed/);
      assert.equal(bg.local.last.text, answer.error);
      assert.equal(bg.local.last.kind, "problem");
      assert.equal(bg.session.importTab, undefined);
      assert.equal((await bg.send({ type: "status" })).data.busy, false);
    });
  }
}

test("check: the tab closed before a manual check shows it gives a plain sentence", async () => {
  const bg = loadBackground({ pages: [{ status: "empty", items: [] }] });
  bg.chrome.tabs.update = async (id) => {
    bg.closeTab(id);
    throw new Error("No tab with id: 1.");
  };
  await bg.context.check(true);
  assert.match(bg.local.last.text, /^Check stopped: the Facebook tab was closed/);
});

test("check: a tab closed after the page was read still delivers the items", async () => {
  const bg = loadBackground();
  const inject = bg.chrome.scripting.executeScript;
  bg.chrome.scripting.executeScript = async (details) => {
    const result = await inject(details);
    if (details.func) bg.closeTab(1);
    return result;
  };
  await bg.context.check(false);
  assert.deepEqual(bg.posted().map(({ read, ...sent }) => sent), [{ site: "facebook", items: ITEMS }]);
  assert.deepEqual([...bg.posted()[0].read.list], ITEMS.map((item) => item.id || item.url));
  assert.equal(bg.local.last.kind, "check");
  assert.equal(bg.session.checkTab, undefined);
});

test("an import tab that vanished without an event is noticed at the next status", async () => {
  const bg = loadBackground();
  await bg.send({ type: "import" });
  bg.closeTab(1);
  assert.equal((await bg.send({ type: "status" })).data.importing, false);
  assert.equal(bg.session.importTab, undefined);
  assert.match(bg.local.last.text, /closed or reloaded/);
});

test("a finished import whose tab is already gone is still noted", async () => {
  const bg = running();
  bg.closeTab(5);
  assert.equal((await done(bg)).ok, true);
  assert.equal(bg.local.imported, true);
});

test("the advice to run again survives the hub's 300 character cut of a very long unread list", async () => {
  const bg = running();
  await done(bg, { found: 12345, collections: 3, unread: Array.from({ length: 200 }, (_, n) => `“${"Long name ".repeat(20)}${n}”`) });
  const kept = bg.reports()[0].text.slice(0, 300); // web.py keeps this much
  assert.match(kept, /^Import not complete\. Run it again later to get the rest\. 12345 saved items read, 3 collections\. Not read to the end: /);
});

test("empty collections are listed after the totals", async () => {
  const bg = running();
  await done(bg, { empty: ["“A”", "“B”"] });
  assert.deepEqual(bg.reports(), [{ kind: "import", text: "Import finished: 3 saved items read, 2 collections. Empty: “A”, “B”." }]);
  assert.equal(bg.local.imported, true);
});

test("an incomplete import lists the empty collections and the unread ones apart", async () => {
  const bg = running();
  await done(bg, { empty: ["“A”"], unread: ["“B”"] });
  assert.equal(bg.reports()[0].text,
    "Import not complete. Run it again later to get the rest. 3 saved items read, 2 collections. Not read to the end: “B”. Empty: “A”.");
});

test("a stopped import with unread lists says stopped, not incomplete", async () => {
  const bg = running();
  await done(bg, { outcome: "stopped", unread: ["the full list"] });
  assert.deepEqual(bg.reports(), [{ kind: "import", text: "Import stopped: 3 saved items read, 2 collections." }]);
  assert.ok(!bg.local.imported);
});

test("pairing forgets that an import was complete", async () => {
  const bg = loadBackground({ local: { token: "tok", imported: true } });
  await bg.send({ type: "pair", code: "123456" });
  assert.equal(bg.local.imported, false);
  assert.equal((await bg.send({ type: "status" })).data.imported, false);
});

for (const [job, start] of [
  ["Check stopped", (bg) => bg.context.check(true)],
  ["Import stopped", (bg) => bg.send({ type: "import" })],
]) {
  test(`${job.split(" ")[0].toLowerCase()} says that Facebook could not be loaded instead of Chrome's error page text`, async () => {
    const bg = loadBackground();
    bg.chrome.scripting.executeScript = async () => { throw new Error("Frame with ID 0 is showing error page"); };
    await start(bg);
    assert.equal(bg.local.last.text, `${job}: Facebook could not be loaded. Check the internet connection and try again.`);
  });
}

test("many long names of empty collections do not push the unread names past the hub's 300 character cut", async () => {
  const bg = running();
  const empty = Array.from({ length: 30 }, (_, n) => `“An empty collection ${n}”`);
  await done(bg, { empty, unread: ["“First unread”", "“Second unread”"] });
  const kept = bg.reports()[0].text.slice(0, 300); // web.py keeps this much
  assert.ok(kept.includes("Not read to the end: “First unread”, “Second unread”."), kept);
});
