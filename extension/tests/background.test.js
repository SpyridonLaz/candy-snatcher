"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { loadBackground, plain, ITEMS } = require("./helpers.js");

const importer = (tabId) => ({ id: "me", tab: { id: tabId } });

test("check reads Saved in a background tab, sends the items and closes the tab", async () => {
  const bg = loadBackground();
  await bg.context.check(false);
  assert.deepEqual(bg.calls.created, [{ url: "https://www.facebook.com/saved", active: false }]);
  const [{ read, ...sent }] = bg.posted();
  assert.deepEqual(sent, { site: "facebook", items: ITEMS });
  assert.deepEqual([...read.list], ITEMS.map((item) => item.id || item.url));
  assert.ok(read.at > 0);
  assert.deepEqual(bg.calls.removed, [1]);
  assert.equal(bg.reports()[0].text, "Checked the newest items in Facebook Saved: 1 new video. Older items and collections are not read yet. Use Import everything.");
  assert.equal(bg.session.checkTab, undefined);
});

test("requests go only to the local hub with the token and without cookies", async () => {
  const bg = loadBackground();
  await bg.context.check(false);
  for (const request of bg.calls.requests) {
    assert.ok(request.url.startsWith("http://127.0.0.1:8765/ext/"));
    assert.equal(request.headers.Authorization, "Bearer tok");
  }
});

test("check sends at most 500 items", async () => {
  const items = Array.from({ length: 600 }, (_, n) => ({ id: String(10000 + n) }));
  const bg = loadBackground({ pages: [{ status: "ok", items }] });
  await bg.context.check(false);
  assert.equal(bg.posted()[0].items.length, 500);
});

test("check does not open Facebook when the hub is not running", async () => {
  const bg = loadBackground({ down: true });
  await bg.context.check(true);
  assert.equal(bg.calls.created.length, 0);
  assert.match(bg.local.last.text, /hub is not running/);
});

test("check does not open Facebook when not paired", async () => {
  const bg = loadBackground({ local: {} });
  await bg.context.check(true);
  assert.equal(bg.calls.created.length, 0);
  assert.match(bg.local.last.text, /Pair this browser/);
});

test("a 401 from the hub forgets the token", async () => {
  const bg = loadBackground({ hub: { "/ext/ping": [401, {}] } });
  await bg.context.check(false);
  assert.equal(bg.local.token, undefined);
  assert.equal(bg.calls.created.length, 0);
  assert.match(bg.local.last.text, /no longer paired/);
});

test("a login page blocks further automatic checks and notifies the user", async () => {
  const bg = loadBackground({ pages: [{ status: "login", items: [] }] });
  await bg.context.check(false);
  await bg.context.check(false);
  assert.equal(bg.local.blocked, true);
  assert.equal(bg.calls.created.length, 1);
  assert.equal(bg.calls.notifications.length, 1);
});

test("a manual check that succeeds lifts the block", async () => {
  const bg = loadBackground({ local: { token: "tok", blocked: true } });
  await bg.context.check(true);
  assert.equal(bg.local.blocked, false);
});

test("an empty hidden read shows the tab only for a manual check", async () => {
  const pages = [{ status: "empty", items: [] }, { status: "ok", items: ITEMS }];
  const manual = loadBackground({ pages });
  await manual.context.check(true);
  assert.deepEqual(manual.calls.updated, [[1, { active: true }]]);
  assert.equal(manual.posted().length, 1);

  const automatic = loadBackground({ pages });
  await automatic.context.check(false);
  assert.equal(automatic.calls.updated.length, 0);
  assert.equal(automatic.reports()[0].kind, "problem");
  assert.deepEqual(automatic.calls.removed, [1]);
});

test("check warns that older saves may be missing when everything was new", async () => {
  const items = Array.from({ length: 8 }, (_, n) => ({ id: String(10000 + n) }));
  const bg = loadBackground({
    pages: [{ status: "ok", items }],
    hub: { "/ext/items": [200, { added: 7, known: 0, unsupported: 1 }] },
  });
  await bg.context.check(false);
  assert.match(bg.reports()[0].text, /7 new videos, 1 not supported yet\. .*Import everything/);
});

test("check closes a tab left over from an interrupted check", async () => {
  const bg = loadBackground({ session: { checkTab: 99 } });
  await bg.context.check(false);
  assert.deepEqual(bg.calls.removed, [99, 1]);
});

test("a check that cannot run keeps the leftover tab for later", async () => {
  const bg = loadBackground({ session: { checkTab: 99 }, down: true });
  await bg.context.check(false);
  assert.equal(bg.session.checkTab, 99);
});

test("check does nothing while an import runs", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  bg.options.stillImporting = true; // the reader in that tab is still at work
  await bg.context.check(true);
  assert.equal(bg.calls.requests.length, 0);
});

test("two checks started at once open one tab", async () => {
  const bg = loadBackground();
  await Promise.all([bg.context.check(false), bg.context.check(true)]);
  assert.equal(bg.calls.created.length, 1);
});

test("two imports started at once open one tab", async () => {
  const bg = loadBackground();
  await Promise.allSettled([bg.context.startImport(), bg.context.startImport()]);
  assert.equal(bg.calls.created.length, 1);
});

test("import uses a visible tab and remembers it", async () => {
  const bg = loadBackground();
  const answer = await bg.send({ type: "import" });
  assert.equal(answer.ok, true);
  assert.deepEqual(bg.calls.created, [{ url: "https://www.facebook.com/saved", active: true }]);
  assert.equal(bg.session.importTab, 1);
});

test("a second import is refused", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  bg.options.stillImporting = true; // the reader in that tab is still at work
  assert.match((await bg.send({ type: "import" })).error, /Already busy/);
});

test("import items are accepted only from the import tab", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  const refused = await bg.send({ type: "import-items", items: ITEMS }, importer(6));
  assert.equal(refused.ok, false);
  assert.equal(bg.posted().length, 0);
  const taken = await bg.send({ type: "import-items", items: ITEMS }, importer(5));
  assert.equal(taken.ok, true);
  assert.equal(bg.posted().length, 1);
});

test("messages from other extensions and popup commands from tabs are ignored", async () => {
  const bg = loadBackground();
  assert.equal(await bg.send({ type: "status" }, { id: "other" }), undefined);
  assert.equal(await bg.send({ type: "check" }, importer(1)), undefined);
  assert.equal(await bg.send({ type: "nonsense" }), undefined);
});

test("a finished import reports and closes its tab", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  await bg.send({ type: "import-done", outcome: "done", found: 3 }, importer(5));
  assert.deepEqual(bg.calls.removed, [5]);
  assert.equal(bg.session.importTab, undefined);
  assert.equal(bg.reports()[0].text, "Import finished: 3 saved items read, 0 collections.");
});

test("a stopped import keeps its tab open", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  await bg.send({ type: "import-done", outcome: "stopped", found: 3 }, importer(5));
  assert.equal(bg.calls.removed.length, 0);
  assert.match(bg.reports()[0].text, /stopped/);
});

test("an import ending on a login page blocks checks", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  await bg.send({ type: "import-done", outcome: "login", found: 0 }, importer(5));
  assert.equal(bg.local.blocked, true);
});

test("closing the import tab ends the import", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  bg.chrome.tabs.onRemoved.listeners[0](5);
  await bg.settle();
  assert.equal(bg.session.importTab, undefined);
  assert.match(bg.reports()[0].text, /tab was closed/);
});

test("reloading the import tab ends the import", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  bg.chrome.tabs.onUpdated.listeners[0](5, { status: "complete" });
  await bg.settle();
  assert.equal(bg.session.importTab, undefined);
  assert.match(bg.reports()[0].text, /reloaded/);
});

test("a page load with the reader still running leaves the import alone", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  bg.options.stillImporting = true;
  bg.chrome.tabs.onUpdated.listeners[0](5, { status: "complete" });
  await bg.settle();
  assert.equal(bg.session.importTab, 5);
});

test("an import tab redirected to a security check blocks checks", async () => {
  const bg = loadBackground({ session: { importTab: 5 }, tabUrl: "https://www.facebook.com/checkpoint/123/" });
  bg.chrome.tabs.onUpdated.listeners[0](5, { status: "complete", url: "https://www.facebook.com/checkpoint/123/" });
  await bg.settle();
  assert.equal(bg.local.blocked, true);
});

test("stop is passed to the import tab", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  bg.options.stillImporting = true; // the reader in that tab is still at work
  await bg.send({ type: "stop" });
  assert.deepEqual(bg.calls.messages, [[5, { type: "still-importing" }], [5, { type: "stop-import" }]]);
});

test("pair stores the token and lifts the block", async () => {
  const bg = loadBackground({ local: { blocked: true } });
  await bg.send({ type: "pair", code: "123456" });
  assert.equal(bg.local.token, "new-token");
  assert.equal(bg.local.blocked, false);
});

test("pair shows the hub's refusal", async () => {
  const bg = loadBackground({ local: {}, hub: { "/ext/pair": [403, { error: "wrong code" }] } });
  assert.deepEqual(await bg.send({ type: "pair", code: "1" }), { ok: false, error: "wrong code" });
});

test("status reports pairing, counts and a hub problem", async () => {
  const good = await loadBackground().send({ type: "status" });
  assert.equal(good.data.paired, true);
  assert.deepEqual(good.data.counts, { done: 0 });
  const bad = await loadBackground({ down: true }).send({ type: "status" });
  assert.match(bad.data.problem, /not running/);
});

test("the 6-hour alarm is created once and runs a check", async () => {
  const bg = loadBackground();
  bg.chrome.runtime.onInstalled.listeners[0]();
  await bg.settle();
  bg.chrome.runtime.onStartup.listeners[0]();
  await bg.settle();
  assert.deepEqual(bg.calls.alarms.filter(([name]) => name === "check-saved"),
    [["check-saved", { delayInMinutes: 360, periodInMinutes: 360 }]]);
  bg.chrome.alarms.onAlarm.listeners[0]({ name: "other" });
  await bg.settle();
  assert.equal(bg.calls.created.length, 0);
  bg.chrome.alarms.onAlarm.listeners[0]({ name: "check-saved" });
  await bg.settle();
  assert.equal(bg.calls.created.length, 1);
});

test("hub requests never carry cookies and give up after 15 seconds", async () => {
  const bg = loadBackground();
  await bg.context.check(false);
  assert.ok(bg.calls.requests.length >= 3);
  for (const request of bg.calls.requests) {
    assert.equal(request.credentials, "omit");
    assert.deepEqual(plain(request.signal), { timeoutMs: 15000 });
  }
});

test("a page load during the start of an import does not end it", async () => {
  const bg = loadBackground(); // the reader is not running yet, so it would answer "no"
  const inject = bg.chrome.scripting.executeScript;
  bg.chrome.scripting.executeScript = async (details) => {
    if (details.files) {
      bg.chrome.tabs.onUpdated.listeners[0](1, { status: "complete" });
      await bg.settle();
    }
    return inject(details);
  };
  assert.equal((await bg.send({ type: "import" })).ok, true);
  assert.equal(bg.session.importTab, 1);
  assert.deepEqual(bg.reports().map((r) => r.kind), ["import", "import"]); // starting, running
});

test("Import running is noted before the reader starts, so a quick outcome stays", async () => {
  const bg = loadBackground();
  const inject = bg.chrome.scripting.executeScript;
  bg.chrome.scripting.executeScript = async (details) => {
    if (details.func) await bg.send({ type: "import-done", outcome: "done", found: 2 }, importer(1));
    return inject(details);
  };
  await bg.send({ type: "import" });
  assert.deepEqual(bg.reports().map((r) => r.text), [
    "Import starting. Keep the Facebook tab that opens in view.", "Import running. Keep the Facebook tab in view.",
    "Import finished: 2 saved items read, 0 collections.",
  ]);
  assert.equal(bg.local.last.text, "Import finished: 2 saved items read, 0 collections.");
});

test("an import that cannot start is forgotten", async () => {
  const bg = loadBackground();
  bg.chrome.scripting.executeScript = async () => { throw new Error("Cannot access the page"); };
  assert.equal((await bg.send({ type: "import" })).ok, false);
  assert.equal(bg.session.importTab, undefined);
  assert.equal(bg.local.last.text, "Cannot access the page");
});

test("an import that Chrome dropped does not keep checks off", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  await bg.context.check(false);
  assert.equal(bg.session.importTab, undefined);
  assert.equal(bg.calls.created.length, 1);
  assert.match(bg.reports()[0].text, /closed or reloaded/);
});

test("status forgets an import that no longer runs", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  assert.equal((await bg.send({ type: "status" })).data.importing, false);
  assert.equal(bg.session.importTab, undefined);
});

test("an import tab that is slow to answer counts as running", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  bg.chrome.tabs.sendMessage = () => new Promise(() => {});
  await bg.context.check(true);
  assert.equal(bg.session.importTab, 5);
  assert.equal(bg.calls.requests.length, 0);
});

test("a dead import on another page blocks checks", async () => {
  const bg = loadBackground({ session: { importTab: 5 }, tabUrl: "https://www.facebook.com/privacy/consent/" });
  await bg.context.check(false);
  assert.equal(bg.local.blocked, true);
  assert.equal(bg.calls.created.length, 0);
});

const EMPTY = { status: "empty", items: [] };
const GOOD = { status: "ok", items: ITEMS };

test("three unreadable checks in a row turn checks off", async () => {
  const bg = loadBackground({ pages: [EMPTY] });
  await bg.context.check(false);
  await bg.context.check(false);
  assert.ok(!bg.local.blocked);
  await bg.context.check(false);
  assert.equal(bg.local.blocked, true);
  assert.equal(bg.calls.notifications.length, 1);
  await bg.context.check(false);
  assert.equal(bg.calls.created.length, 3);
});

test("a good read starts the count of unreadable checks again", async () => {
  const bg = loadBackground({ pages: [EMPTY, EMPTY, GOOD, EMPTY, EMPTY] });
  for (let n = 0; n < 5; n += 1) await bg.context.check(false);
  assert.ok(!bg.local.blocked);
});

test("turning checks on again starts the count of unreadable checks again", async () => {
  const bg = loadBackground({ pages: [EMPTY] });
  for (let n = 0; n < 3; n += 1) await bg.context.check(false);
  await bg.send({ type: "resume" });
  await bg.context.check(false);
  assert.equal(bg.local.blocked, false);
});

// The reader can't run: an address we may not see means the tab is outside Facebook.
function cannotRead(bg, url) {
  bg.chrome.scripting.executeScript = async () => { throw new Error("Cannot access contents of the page"); };
  bg.chrome.tabs.get = async (id) => ({ id, status: "complete", ...(url ? { url } : {}) });
}

test("a tab whose address is hidden blocks checks when the reader can't run", async () => {
  const bg = loadBackground();
  cannotRead(bg);
  await bg.context.check(false);
  await bg.context.check(false);
  assert.equal(bg.local.blocked, true);
  assert.equal(bg.calls.created.length, 1);
  assert.equal(bg.calls.notifications.length, 1);
  assert.deepEqual(bg.calls.removed, [1]);
});

test("a reader failure on a visible address is a normal problem and blocks nothing", async () => {
  const bg = loadBackground();
  cannotRead(bg, "https://www.facebook.com/saved");
  await bg.context.check(false);
  assert.ok(!bg.local.blocked);
  assert.equal(bg.calls.notifications.length, 0);
  assert.deepEqual(bg.reports().map((r) => [r.kind, r.text]), [["problem", "Cannot access contents of the page"]]);
  assert.deepEqual(bg.calls.removed, [1]);
});

test("an import tab on another Facebook page is reported as having left Saved and blocks nothing", async () => {
  const bg = loadBackground({ session: { importTab: 5 }, tabUrl: "https://www.facebook.com/groups/1" });
  bg.chrome.tabs.onUpdated.listeners[0](5, { status: "complete" });
  await bg.settle();
  assert.ok(!bg.local.blocked);
  assert.equal(bg.calls.notifications.length, 0);
  assert.equal(bg.session.importTab, undefined);
  assert.deepEqual(bg.reports(), [
    { kind: "import", text: "Import stopped because its tab left the Saved page. Run it again to continue." },
  ]);
});

for (const path of ["login/", "checkpoint/1/", "two_step_verification/x", "two_factor/", "auth_platform/codesubmit/",
  "recover/initiate/", "consent/", "privacy/consent/"]) {
  test(`an import tab sent to /${path} blocks checks`, async () => {
    const bg = loadBackground({ session: { importTab: 5 }, tabUrl: `https://www.facebook.com/${path}` });
    bg.chrome.tabs.onUpdated.listeners[0](5, { status: "complete" });
    await bg.settle();
    assert.equal(bg.local.blocked, true);
  });
}

test("an import that ends while we wait for its tab is not reported as interrupted", async () => {
  const bg = loadBackground({ session: { importTab: 5 } });
  bg.chrome.tabs.sendMessage = async () => {
    await bg.chrome.storage.session.remove("importTab"); // import-done arrived meanwhile
    return false;
  };
  assert.equal(await bg.context.activeImport(), null);
  assert.deepEqual(bg.reports(), []);
  assert.equal(bg.local.last, undefined);
});

test("pairing again starts the count of unreadable checks again", async () => {
  const bg = loadBackground({ pages: [EMPTY] });
  for (let n = 0; n < 3; n += 1) await bg.context.check(false);
  await bg.send({ type: "pair", code: "123456" });
  await bg.context.check(false);
  assert.equal(bg.local.blocked, false);
});
