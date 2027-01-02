"use strict";

// The service worker's side of Instagram: check, import, saved posts, orders from the hub and the popup's buttons.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");
const { loadBackground, source, plain, tick } = require("./helpers.js");

const HOME = "https://www.instagram.com/";
const SAVED = "https://www.instagram.com/me/saved/all-posts/";
const FOUND = { status: "ok", url: SAVED };
const ITEMS = [{ id: "REEL_1", title: "a" }, { id: "POST_2", title: "b", post: true }];
const LIST = { status: "ok", items: ITEMS };
const added = (more = {}) => ({ "/ext/items": [200, { added: 1, known: 0, unsupported: 1, ignored: 0, ...more }] });
const load = (options = {}) => loadBackground({ pages: [FOUND, LIST], hub: added(), tabUrl: SAVED, ...options });

async function press(bg, type) {
  const answer = await bg.send({ type, site: "instagram" });
  await bg.settle();
  return answer;
}
const alarm = async (bg) => { bg.chrome.alarms.onAlarm.listeners.forEach((run) => run({ name: "check-saved" })); await bg.settle(); };
const urls = (bg) => bg.calls.created.map((tab) => tab.url);

test("a check opens Instagram, goes to the Saved address and sends the newest items", async () => {
  const bg = load();
  await press(bg, "check");
  assert.deepEqual(bg.calls.created, [{ url: HOME, active: true }]);
  assert.deepEqual(bg.calls.updated, [[1, { url: SAVED }]]);
  assert.ok(bg.calls.injected.every((files) => files.join() === "insta.js,reader.js"));
  const [body] = bg.posted();
  assert.deepEqual([body.site, body.items, body.read.list], ["instagram", ITEMS, ["REEL_1", "POST_2"]]);
  assert.ok(Number.isInteger(body.read.at));
  assert.deepEqual(bg.calls.removed, [1]);
});

test("a check reports new videos and posts under Instagram", async () => {
  const bg = load();
  await press(bg, "check");
  assert.deepEqual(bg.reports().at(-1), {
    kind: "check", site: "instagram",
    text: "Checked the newest items in Instagram Saved: 1 new video, 1 new post. Everything was new, so older saves may be missing. Use Import everything.",
  });
});

test("a check that met known items does not warn about older saves", async () => {
  const bg = load({ hub: added({ added: 0, known: 2, unsupported: 0 }) });
  await press(bg, "check");
  assert.equal(bg.reports().at(-1).text, "Checked the newest items in Instagram Saved: 0 new videos, 0 new posts.");
});

for (const [where, pages] of [["while looking for the Saved page", [{ status: "login" }]], ["on the Saved page", [FOUND, { status: "login", items: [] }]]]) {
  test(`a sign-in or message ${where} is reported and notified without blocking Facebook`, async () => {
    const bg = load({ pages });
    await press(bg, "check");
    assert.equal(bg.posted().length, 0);
    const report = bg.reports().at(-1);
    assert.deepEqual([report.kind, report.site], ["problem", "instagram"]);
    assert.match(report.text, /^Instagram showed a sign-in/);
    assert.equal(bg.calls.notifications[0][0], "candy-blocked");
    assert.equal(bg.local.blocked, undefined);
    assert.deepEqual(bg.calls.removed, [1]);
  });
}

test("an empty Saved list is a problem that names Instagram", async () => {
  const bg = load({ pages: [FOUND, { status: "empty", items: [] }] });
  await press(bg, "check");
  assert.equal(bg.reports().at(-1).site, "instagram");
  assert.match(bg.reports().at(-1).text, /No saved items.*Instagram/);
});

for (const type of ["check", "import"]) {
  test(`a tab closed during the ${type} is reported with the word Instagram`, async () => {
    const bg = load();
    bg.chrome.scripting.executeScript = async () => { throw new Error("No tab with id: 1."); };
    await press(bg, type);
    const report = bg.reports().at(-1);
    assert.deepEqual([report.kind, report.site], ["problem", "instagram"]);
    assert.match(report.text, /the Instagram tab was closed/);
  });
}

test("a page that does not load is reported with the word Instagram", async () => {
  const bg = load();
  bg.chrome.scripting.executeScript = async () => { throw new Error("Frame with ID 0 is showing error page"); };
  await press(bg, "check");
  assert.match(bg.reports().at(-1).text, /^Check stopped: Instagram could not be loaded/);
});

test("the alarm checks Facebook and never touches Instagram", async () => {
  const bg = loadBackground();
  await alarm(bg);
  assert.deepEqual(urls(bg), ["https://www.facebook.com/saved"]);
  assert.ok(bg.reports().every((report) => !("site" in report)));
  assert.equal(bg.posted()[0].site, "facebook");
});

test("with Facebook blocked the alarm opens nothing at all", async () => {
  const bg = loadBackground({ local: { token: "tok", blocked: true } });
  await alarm(bg);
  assert.deepEqual(urls(bg), []);
});

test("a sign-in at Instagram leaves Facebook's next check alone", async () => {
  const bg = load({ pages: [{ status: "login" }, { status: "ok", items: [{ id: "11111", title: "a" }] }] });
  await press(bg, "check");
  await alarm(bg);
  assert.deepEqual(urls(bg), [HOME, "https://www.facebook.com/saved"]);
});

test("an import goes to the Saved page and remembers that it reads Instagram", async () => {
  const bg = load();
  assert.equal((await press(bg, "import")).ok, true);
  assert.deepEqual(urls(bg), [HOME]);
  assert.deepEqual(bg.calls.updated, [[1, { url: SAVED }]]);
  assert.deepEqual([bg.session.importTab, bg.session.importSite], [1, "instagram"]);
  assert.deepEqual(bg.reports().map((r) => [r.site, r.text]), [
    ["instagram", "Import starting. Keep the Instagram tab that opens in view."],
    ["instagram", "Import running. Keep the Instagram tab in view."],
  ]);
});

test("items, progress and the end of an import are sent on as Instagram's", async () => {
  const bg = load();
  await press(bg, "import");
  const fromTab = (message) => bg.send(message, { id: "me", tab: { id: 1 } });
  await fromTab({ type: "import-items", items: ITEMS, read: { at: 5, list: ["REEL_1"] } });
  await fromTab({ type: "import-progress", text: "Reading all saved items." });
  await fromTab({ type: "import-done", outcome: "done", found: 2, collections: 0, empty: [], unread: [] });
  await bg.settle();
  assert.deepEqual(bg.posted(), [{ site: "instagram", items: ITEMS, read: { at: 5, list: ["REEL_1"] } }]);
  assert.ok(bg.reports().every((report) => report.site === "instagram"));
  assert.equal(bg.reports().at(-1).text, "Import finished: 2 saved items read. If you saved more than that, run it again later.");
  assert.deepEqual(bg.calls.removed, [1]);
  assert.equal(bg.local.imported, undefined);
});

test("a message during the import stops it without blocking Facebook", async () => {
  const bg = load();
  await press(bg, "import");
  await bg.send({ type: "import-done", outcome: "login", found: 3 }, { id: "me", tab: { id: 1 } });
  await bg.settle();
  assert.match(bg.reports().at(-1).text, /^Instagram showed a sign-in/);
  assert.equal(bg.calls.notifications.length, 1);
  assert.equal(bg.local.blocked, undefined);
});

test("an import tab that ends up on the sign-in page is reported as a sign-in", async () => {
  const bg = load();
  await press(bg, "import");
  bg.chrome.tabs.get = async (id) => ({ id, status: "complete", url: "https://www.instagram.com/accounts/login/?next=x" });
  bg.chrome.tabs.onUpdated.listeners.forEach((run) => run(1, { status: "complete" }));
  await bg.settle();
  assert.equal(bg.reports().at(-1).site, "instagram");
  assert.match(bg.reports().at(-1).text, /^Instagram showed a sign-in/);
  assert.equal(bg.local.blocked, undefined);
});

test("closing the import tab is reported under Instagram", async () => {
  const bg = load();
  await press(bg, "import");
  bg.closeTab(1);
  bg.chrome.tabs.onRemoved.listeners.forEach((run) => run(1));
  await bg.settle();
  assert.equal(bg.reports().at(-1).site, "instagram");
  assert.match(bg.reports().at(-1).text, /tab was closed or reloaded/);
});

test("an import without a user name says what Instagram did not tell", async () => {
  const bg = load({ pages: [{ status: "empty" }] });
  const answer = await press(bg, "import");
  assert.equal(answer.ok, false);
  assert.match(answer.error, /Instagram did not say whose Saved page/);
  assert.deepEqual([bg.reports().at(-1).kind, bg.reports().at(-1).site], ["problem", "instagram"]);
  assert.equal(bg.session.importTab, undefined);
});

/** The open line to the hub. */
async function connected() {
  const bg = load();
  await bg.settle();
  const [line] = bg.calls.sockets;
  line.open();
  await bg.settle();
  return { bg, order: async (data) => { line.receive(data); await bg.settle(); } };
}

for (const what of ["check", "import"]) {
  test(`the hub's order to ${what} Instagram opens Instagram`, async () => {
    const { bg, order } = await connected();
    await order({ do: "site", site: "instagram", what });
    assert.deepEqual(urls(bg), [HOME]);
    assert.equal(bg.session.importSite, what === "import" ? "instagram" : undefined);
  });
}

test("the hub's order to save Instagram's pictures asks for its posts", async () => {
  const { bg, order } = await connected();
  await order({ do: "site", site: "instagram", what: "pictures" });
  assert.ok(bg.calls.requests.some((r) => r.url.endsWith("/ext/posts?site=instagram")));
});

for (const data of [{ do: "site", site: "youtube", what: "check" }, { do: "site", site: "instagram", what: "erase" }, { do: "site" }]) {
  test(`an order that is not known does nothing: ${JSON.stringify(data)}`, async () => {
    const { bg, order } = await connected();
    const before = bg.calls.requests.length;
    await order(data);
    assert.deepEqual([urls(bg), bg.calls.requests.length], [[], before]);
  });
}

// saved posts
const POSTS = [1, 2, 3, 4, 5, 6, 7].map((n) => ({ key: `POST_${n}`, url: `https://www.instagram.com/p/POST_${n}/` }));
const READ = {
  status: "ok", pictures: [{ id: "1", url: "https://x.cdninstagram.com/1.jpg" }], videos: [2], cut: false, title: "Caption",
  author: { name: "Ann", url: "https://www.instagram.com/ann/" },
};

/** read(url) says what the page of a post holds. */
async function gather(posts, read = () => READ, warns = () => false) {
  const bg = loadBackground({ hub: { "/ext/posts": [200, { posts }] } });
  const tab = { url: "", visited: [], pauses: [], inFront: false };
  bg.context.setTimeout = (resolve, ms) => { if (ms >= 4000) tab.pauses.push(ms); setImmediate(resolve); };
  bg.chrome.tabs.update = async (id, { url, active }) => {
    if (url) { tab.url = url; tab.visited.push(url); }
    tab.inFront ||= Boolean(active);
  };
  bg.chrome.tabs.get = async (id) => ({ id, status: "complete", active: false });
  bg.context.CandyParse = { readPost: async (wanted) => read(tab.url, wanted), page: { needsUser: () => warns(tab) } };
  bg.chrome.scripting.executeScript = async ({ files, func, args = [] }) =>
    (files ? (bg.calls.injected.push(plain(files)), []) : [{ result: await func(...args) }]);
  await bg.context.gatherPictures("instagram");
  await bg.settle();
  const sent = () => bg.calls.requests.filter((r) => r.route === "/ext/pictures").map((r) => r.body);
  return { bg, tab, sent };
}

test("what an Instagram post holds is sent to the hub", async () => {
  const { bg, tab, sent } = await gather(POSTS.slice(0, 2));
  assert.equal(bg.calls.requests.find((r) => r.route === "/ext/posts").url, "http://127.0.0.1:8765/ext/posts?site=instagram");
  assert.deepEqual(sent()[0], {
    site: "instagram", key: "POST_1", read: true, pictures: READ.pictures, videos: [2], title: "Caption",
    creator: "Ann", creator_url: "https://www.instagram.com/ann/", whole: true,
  });
  assert.deepEqual(tab.visited, POSTS.slice(0, 2).map((post) => post.url));
  assert.equal(bg.calls.created.length, 1);
  assert.deepEqual(bg.calls.removed, [1]);
  assert.ok(bg.calls.injected.every((files) => files.join() === "insta.js,reader.js"));
});

test("saved posts are paced like Facebook's and the reports are Instagram's", async () => {
  const { bg, tab } = await gather(POSTS.slice(0, 3));
  assert.equal(tab.pauses.length, 2);
  assert.ok(tab.pauses.every((ms) => ms >= 4000 && ms <= 9000), tab.pauses.join());
  assert.ok(bg.reports().every((report) => report.site === "instagram"));
  assert.ok(bg.reports().slice(0, -1).every((report) => report.text.startsWith("Saving posts: ")));
  assert.equal(bg.reports().at(-1).text, "Looked at 3 of 3 saved posts, 3 with pictures or videos.");
});

test("an unreadable post is not tried again in front", async () => {
  const { tab, sent } = await gather(POSTS.slice(0, 1), () => ({ status: "unreadable" }));
  assert.deepEqual([tab.visited.length, tab.inFront], [1, false]);
  assert.equal(sent()[0].read, false);
});

test("a sign-in stops saving posts without blocking Facebook", async () => {
  const { bg, tab, sent } = await gather(POSTS, (url) => (url.includes("POST_2") ? { status: "login" } : READ));
  assert.equal(tab.visited.length, 2);
  assert.equal(sent().length, 1);
  assert.match(bg.reports().at(-1).text, /^Instagram showed a sign-in/);
  assert.equal(bg.calls.notifications.length, 1);
  assert.equal(bg.local.blocked, undefined);
});

test("five unreadable posts in a row stop saving", async () => {
  const { bg, tab } = await gather(POSTS, () => ({ status: "unreadable" }));
  assert.equal(tab.visited.length, 5);
  assert.deepEqual([bg.reports().at(-1).kind, bg.reports().at(-1).site], ["problem", "instagram"]);
  assert.match(bg.reports().at(-1).text, /^Saving posts stopped: five posts in a row/);
});

test("no waiting posts opens no tab", async () => {
  const { bg } = await gather([]);
  assert.equal(bg.calls.created.length, 0);
  assert.deepEqual(bg.reports(), [{ kind: "check", text: "No saved posts are waiting for their pictures.", site: "instagram" }]);
});

test("a run that was broken off is reported under Instagram", async () => {
  const bg = loadBackground({ local: { token: "tok", gatheringSince: 1, gatheringSite: "instagram" } });
  await bg.context.forgetBrokenRun();
  await bg.settle();
  assert.equal(bg.reports().at(-1).site, "instagram");
});

// popup
async function popup(state = {}) {
  const dom = new JSDOM(source("popup.html"));
  const sent = [];
  const data = { paired: true, busy: false, importing: false, blocked: false, ...state };
  const chrome = { runtime: { sendMessage: async (message) => { sent.push(plain(message)); return { ok: true, data }; } } };
  vm.runInContext(source("popup.js"), vm.createContext({ document: dom.window.document, chrome, setInterval: () => 0 }));
  await tick();
  return { $: (id) => dom.window.document.getElementById(id), sent };
}

for (const [id, type] of [["import-instagram", "import"], ["check-instagram", "check"]]) {
  test(`the popup's ${id} button asks for Instagram`, async () => {
    const { $, sent } = await popup();
    assert.equal($(id).disabled, false);
    $(id).click();
    await tick();
    assert.deepEqual(sent.filter((message) => message.type === type), [{ type, site: "instagram" }]);
  });
}

for (const state of [{ busy: true }, { importing: true }]) {
  test(`the Instagram buttons are off while ${Object.keys(state)[0]}`, async () => {
    const { $ } = await popup(state);
    assert.deepEqual([$("import-instagram").disabled, $("check-instagram").disabled], [true, true]);
  });
}

test("the page of a post is asked for the code of the address that was opened", async () => {
  const wanted = [];
  await gather(POSTS.slice(0, 2), (url, code) => { wanted.push(code); return READ; });
  assert.deepEqual(wanted, ["POST_1", "POST_2"]);
});

/** The real insta.js on a post's page; a dialog comes while it looks a second time. */
function realPage(url, wanted, lateDialog) {
  const { document } = new JSDOM(`<script type="application/json">${JSON.stringify({ code: wanted, media_type: 1,
    image_versions2: { candidates: [{ width: 1, height: 1, url: "https://x.cdninstagram.com/1.jpg" }] } })}</script>`).window;
  let now = 0;
  const context = vm.createContext({
    document, location: new URL(url), URL, Date: { now: () => now },
    setTimeout: (resolve, ms) => {
      now += ms;
      if (lateDialog && ms === 2500) document.body.innerHTML = '<div role="dialog">Slow down</div>';
      setImmediate(resolve);
    },
  });
  vm.runInContext(source("insta.js"), context);
  return context.CandyParse.readPost(wanted);
}

for (const [late, visited, saved] of [[true, 1, 0], [false, 7, 7]]) {
  test(`saving posts ${late ? "stops at the first post when a dialog comes late" : "goes through every post without a dialog"}`, async () => {
    const { bg, tab, sent } = await gather(POSTS, (url, wanted) => realPage(url, wanted, late));
    assert.deepEqual([tab.visited.length, sent().length, bg.calls.notifications.length], [visited, saved, late ? 1 : 0]);
  });
}

// Stop while the Saved address is looked up or the list is read
/** Runs stop() once, at the given moment of the run. */
function stopAt(bg, moment, stop) {
  let done = false;
  const once = async () => { if (!done) { done = true; await stop(); for (let i = 0; i < 20; i++) await tick(); } };
  const { update } = bg.chrome.tabs;
  const { executeScript } = bg.chrome.scripting;
  bg.chrome.tabs.update = async (...args) => { if (moment === "address") await once(); return update(...args); };
  bg.chrome.scripting.executeScript = async (what) => {
    if (moment === "list" && String(what.func).includes("readOnce")) await once();
    return executeScript(what);
  };
}

const STOPS = {
  "the popup's button": (bg) => bg.send({ type: "stop" }),
  "the hub's order": (bg) => bg.calls.sockets[0].receive({ do: "stop" }),
};

for (const [who, stop] of Object.entries(STOPS)) {
  for (const [what, moment, text, pages] of [
    ["check", "address", "Check stopped.", [FOUND, FOUND, LIST]],
    ["check", "list", "Check stopped.", [FOUND, LIST, FOUND, LIST]],
    ["import", "address", "Import stopped before it began.", [FOUND, FOUND]],
  ]) {
    test(`Stop by ${who} during the ${moment} step of a ${what} sends nothing, closes the tab and says so`, async () => {
      const bg = load({ pages });
      await bg.settle();
      bg.calls.sockets[0].open();
      await bg.settle();
      stopAt(bg, moment, () => stop(bg));
      await press(bg, what);
      assert.equal(bg.posted().length, 0);
      assert.deepEqual(bg.calls.removed, [1]);
      assert.deepEqual(bg.reports().at(-1), { kind: what, site: "instagram", text });
      assert.equal(bg.session.importTab, undefined);
      // the next start is not stopped by the old press
      await press(bg, what);
      assert.equal(bg.calls.created.length, 2);
      if (what === "check") assert.equal(bg.posted().length, 1);
      else assert.equal(bg.session.importSite, "instagram");
    });
  }
}

test("a check during an Instagram import opens no second tab", async () => {
  const bg = load();
  await press(bg, "import");
  bg.chrome.tabs.sendMessage = async () => true; // the import answers that it is still running
  await press(bg, "check");
  assert.equal(bg.calls.created.length, 1);
  assert.equal(bg.posted().length, 0);
});

test("a sign-in while an import starts is notified and the tab stays for the user", async () => {
  const bg = load({ pages: [{ status: "login" }] });
  await press(bg, "import");
  assert.deepEqual([bg.reports().at(-1).kind, bg.reports().at(-1).site], ["problem", "instagram"]);
  assert.match(bg.reports().at(-1).text, /^Instagram showed a sign-in/);
  assert.equal(bg.calls.notifications.length, 1);
  assert.deepEqual([bg.calls.removed, bg.session.importTab], [[], undefined]);
});

for (const [what, done, text] of [
  ["a stopped import", { outcome: "stopped", unread: [] }, "Import stopped: 2 saved items read."],
  ["an import with a list not read to the end", { outcome: "done", unread: ["All"] },
    "Import not complete. Run it again later to get the rest. 2 saved items read. Not read to the end: All."],
]) {
  test(`${what} does not get the sentence about having saved more`, async () => {
    const bg = load();
    await press(bg, "import");
    await bg.send({ type: "import-done", found: 2, collections: 0, empty: [], ...done }, { id: "me", tab: { id: 1 } });
    await bg.settle();
    assert.equal(bg.reports().at(-1).text, text);
  });
}

test("a finished Facebook import does not get the sentence about having saved more", async () => {
  const bg = loadBackground({ session: { importTab: 1, importSite: "facebook" } });
  await bg.context.importDone({ outcome: "done", found: 2 });
  await bg.settle();
  assert.equal(bg.reports().at(-1).text, "Import finished: 2 saved items read, 0 collections.");
});

test("a warning that comes during the pause stops the run before the next post is opened", async () => {
  // Nothing is there while the first post is read; it has appeared once the pause is over.
  const { bg, tab, sent } = await gather(POSTS, () => READ, (open) => open.pauses.length > 0);
  assert.equal(tab.pauses.length, 1);
  assert.deepEqual(tab.visited, [POSTS[0].url]);
  assert.deepEqual(sent().map((body) => body.key), ["POST_1"]);
  const last = bg.reports().at(-1);
  assert.deepEqual([last.kind, last.site], ["problem", "instagram"]);
  assert.match(last.text, /^Instagram showed a sign-in/);
  assert.equal(bg.calls.notifications.length, 1);
  assert.equal(bg.calls.notifications[0][0], "candy-blocked");
  assert.deepEqual(bg.calls.removed, [1]);
});

test("Facebook posts are not looked at again after the pause", async () => {
  const posts = [1, 2, 3].map((n) => ({ key: `link-${n}`, url: `https://www.facebook.com/groups/1/posts/${n}/` }));
  const bg = loadBackground({ hub: { "/ext/posts": [200, { posts }] } });
  let looks = 0;
  bg.context.setTimeout = (resolve) => setImmediate(resolve);
  bg.chrome.tabs.get = async (id) => ({ id, status: "complete", active: false });
  bg.context.CandyPosts = { readPost: async () => ({ status: "ok", photos: [], author: null }) };
  bg.context.CandyParse = { page: { needsUser: () => { looks += 1; return true; } } };
  bg.chrome.scripting.executeScript = async ({ files, func, args = [] }) =>
    (files ? (bg.calls.injected.push(plain(files)), []) : [{ result: await func(...args) }]);
  await bg.context.gatherPictures();
  await bg.settle();
  assert.equal(bg.calls.requests.filter((r) => r.route === "/ext/pictures").length, 3);
  assert.equal(looks, 0);
  assert.ok(bg.calls.injected.every((files) => files[0] === "posts.js"));
  assert.equal(bg.calls.notifications.length, 0);
});
