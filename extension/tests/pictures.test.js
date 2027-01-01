"use strict";

// pictures.js: the service worker going through the saved posts.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");
const { loadBackground, source, plain, tick } = require("./helpers.js");

const POSTS = [1, 2, 3].map((n) => ({ key: `link-${n}`, url: `https://www.facebook.com/groups/1/posts/${n}/` }));
const photo = (id, set = "pcb.1") => ({ id, set, link: `https://www.facebook.com/photo/?fbid=${id}&set=${set}` });
const picture = (id) => ({ id, url: `https://scontent.xx.fbcdn.net/${id}.jpg` });

/** background.js with a fake CandyPosts. post(url, tab) and photos(url, all) say what each page shows. */
function load({ posts = POSTS, post, photos, hub = {}, ...options } = {}) {
  const bg = loadBackground({ hub: { "/ext/posts": [200, { posts }], ...hub }, ...options });
  const tab = { url: "", active: false, visited: [], pauses: [], asked: [] };
  bg.context.setTimeout = (resolve, ms) => { if (ms >= 4000) tab.pauses.push(ms); tab.onPause?.(ms); setImmediate(resolve); };
  bg.chrome.tabs.update = async (id, properties) => {
    bg.calls.updated.push([id, plain(properties)]);
    if (properties.url) { tab.url = properties.url; tab.visited.push(properties.url); }
    if (properties.active) tab.active = true;
  };
  bg.chrome.tabs.get = async (id) => ({ id, status: "complete", active: tab.active });
  bg.context.CandyPosts = {
    readPost: async () => (post ? post(tab.url, tab) : { status: "ok", photos: [photo("111111")], author: { name: "Ann", url: "https://www.facebook.com/42" } }),
    readPhotos: async (all) => {
      tab.asked.push([tab.url, all]);
      return photos ? photos(tab.url, all) : { status: "ok", pictures: [picture("111111")] };
    },
  };
  bg.chrome.scripting.executeScript = async ({ files, func, args = [] }) =>
    (files ? (bg.calls.injected.push(plain(files)), []) : [{ result: await func(...args) }]);
  const sent = () => bg.calls.requests.filter((r) => r.route === "/ext/pictures").map((r) => r.body);
  return { bg, tab, sent, last: () => bg.local.last };
}

const gather = async (page) => { await page.bg.context.gatherPictures(); await page.bg.settle(); };

test("each post's pictures are sent to the hub and the one tab is closed", async () => {
  const page = load();
  await gather(page);
  assert.equal(page.bg.calls.created.length, 1);
  assert.deepEqual(page.bg.calls.created[0], { url: "about:blank", active: false });
  assert.deepEqual(page.sent()[0], {
    key: "link-1", read: true, pictures: [picture("111111")], creator: "Ann", creator_url: "https://www.facebook.com/42", whole: true,
  });
  assert.equal(page.sent().length, 3);
  assert.deepEqual(page.bg.calls.removed, [1]);
  assert.equal(page.bg.session.picturesTab, undefined);
  assert.equal(page.last().text, "Looked at 3 of 3 saved posts, 3 with pictures.");
  assert.ok(page.bg.calls.injected.every((files) => files[0] === "posts.js"));
});

test("the progress report starts with the words the window looks for", async () => {
  const page = load();
  await gather(page);
  const texts = page.bg.reports().map((r) => r.text);
  assert.ok(texts.slice(0, -1).every((text) => /^Saving pictures: \d of 3 posts\.$/.test(text)), texts.join("|"));
});

for (const [random, ms] of [[0, 4000], [0.9999999, 9000]]) {
  test(`posts are read one at a time with a pause of about ${ms} ms between them`, async () => {
    const page = load();
    vm.runInContext(`Math.random = () => ${random}`, page.bg.context);
    await gather(page);
    assert.equal(page.tab.pauses.length, 2);
    for (const pause of page.tab.pauses) assert.ok(Math.abs(pause - ms) < 1, String(pause));
  });
}

test("only a pcb set is walked through; other photos are opened one by one", async () => {
  const page = load({
    posts: [POSTS[0]],
    post: () => ({ status: "ok", author: {}, photos: [photo("111111", "a.5"), photo("222222", "gm.6"), photo("333333", "pcb.7")] }),
    photos: (url) => ({ status: "ok", pictures: [picture(new URL(url).searchParams.get("fbid"))] }),
  });
  await gather(page);
  assert.deepEqual(page.tab.asked.map(([, all]) => all), [false, false, true]);
  assert.equal(page.sent()[0].pictures.length, 3);
});

test("a photo already seen while walking the set is not opened again", async () => {
  const page = load({
    posts: [POSTS[0]],
    post: () => ({ status: "ok", author: {}, photos: [photo("111111"), photo("222222")] }),
    photos: () => ({ status: "ok", pictures: [picture("111111"), picture("222222")] }),
  });
  await gather(page);
  assert.equal(page.tab.asked.length, 1);
  assert.equal(page.sent()[0].pictures.length, 2);
});

test("a post without photos is reported as read and empty", async () => {
  const page = load({ posts: [POSTS[0]], post: () => ({ status: "ok", photos: [], author: {} }) });
  await gather(page);
  assert.deepEqual(page.sent()[0], { key: "link-1", read: true, pictures: [], creator: "", creator_url: "", whole: true });
  assert.equal(page.last().text, "Looked at 1 of 1 saved posts, 0 with pictures.");
});

test("the tab is shown once when a hidden read fails, and the post read again", async () => {
  const page = load({
    posts: [POSTS[0], POSTS[1]],
    post: (url, tab) => (tab.active ? { status: "ok", photos: [photo("111111")], author: {} } : { status: "unreadable" }),
  });
  await gather(page);
  assert.equal(page.bg.calls.updated.filter(([, p]) => p.active).length, 1);
  assert.deepEqual(page.sent().map((s) => s.read), [true, true]);
});

test("a photo that can't be read makes the post unreadable", async () => {
  const page = load({ posts: [POSTS[0]], photos: () => ({ status: "unreadable" }) });
  await gather(page);
  assert.deepEqual(page.sent(), [{ key: "link-1", read: false, pictures: [], creator: "", creator_url: "", whole: true }]);
});

for (const where of ["post", "photos"]) {
  test(`a sign-in page met at the ${where} stops everything and asks the user`, async () => {
    const page = load({ [where]: () => ({ status: "login" }) });
    await gather(page);
    assert.equal(page.tab.visited.length, where === "post" ? 1 : 2);
    assert.deepEqual(page.sent(), []);
    assert.equal(page.bg.local.blocked, true);
    assert.equal(page.bg.calls.notifications.length, 1);
    assert.deepEqual(page.bg.calls.removed, [1]);
  });
}

const many = (n) => Array.from({ length: n }, (_, i) => ({ key: `link-${i}`, url: `https://www.facebook.com/groups/1/posts/${i}/` }));

test("five unreadable posts in a row stop the run", async () => {
  const page = load({ posts: many(8), post: () => ({ status: "unreadable" }) });
  await gather(page);
  assert.equal(page.sent().length, 5);
  assert.deepEqual(page.sent().map((s) => s.read), [false, false, false, false, false]);
  assert.ok(!page.tab.visited.includes(many(8)[5].url));
  assert.equal(page.last().kind, "problem");
  assert.match(page.last().text, /five posts in a row/);
  assert.deepEqual(page.bg.calls.removed, [1]);
});

test("a readable post starts the count of unreadable ones again", async () => {
  const page = load({
    posts: many(9),
    post: (url) => (url.endsWith("/4/") ? { status: "ok", photos: [], author: {} } : { status: "unreadable" }),
  });
  await gather(page);
  assert.equal(page.sent().length, 9);
});

test("stop ends the run after the post being read", async () => {
  const page = load({
    post: () => { page.bg.context.orderStop(); return { status: "ok", photos: [], author: {} }; },
  });
  vm.runInContext("function orderStop() { stopGathering = true; }", page.bg.context);
  await gather(page);
  assert.equal(page.sent().length, 1);
  assert.match(page.last().text, /^Stopped\. Looked at 1 of 3/);
  assert.deepEqual(page.bg.calls.removed, [1]);
});

test("stop pressed during the pause opens no further post", async () => {
  const page = load();
  page.bg.context.setTimeout = (resolve, ms) => {
    if (ms >= 4000) page.bg.send({ type: "stop" }).then(resolve);
    else setImmediate(resolve);
  };
  await gather(page);
  assert.deepEqual(page.tab.visited.filter((url) => url.includes("/posts/")), [POSTS[0].url]);
});

test("the orders from the hub start a run and stop it", async () => {
  const page = load({
    post: () => { page.line.receive({ do: "stop" }); return { status: "ok", photos: [], author: {} }; },
  });
  await page.bg.settle();
  [page.line] = page.bg.calls.sockets;
  page.line.open();
  page.line.receive({ do: "pictures" });
  await page.bg.settle();
  assert.equal(page.sent().length, 1);
});

test("a new run is not stopped by an earlier stop", async () => {
  const page = load();
  await page.bg.send({ type: "stop" });
  await gather(page);
  assert.equal(page.sent().length, 3);
});

test("with no posts waiting Facebook is not opened", async () => {
  const page = load({ posts: [] });
  await gather(page);
  assert.equal(page.bg.calls.created.length, 0);
  assert.equal(page.last().text, "No saved posts are waiting for their pictures.");
});

test("a second run while one is going does nothing", async () => {
  const page = load();
  await Promise.all([page.bg.context.gatherPictures(), page.bg.context.gatherPictures()]);
  assert.equal(page.bg.calls.created.length, 1);
});

test("no run starts during an import", async () => {
  const page = load({ session: { importTab: 7 } });
  page.bg.options.stillImporting = true;
  await gather(page);
  assert.equal(page.bg.calls.created.length, 0);
  assert.equal(page.bg.calls.requests.filter((r) => r.route === "/ext/posts").length, 0);
});

test("a hub refusal ends the run, closes the tab and frees the extension", async () => {
  const page = load({ hub: { "/ext/pictures": [500, { error: "The hub broke." }] } });
  await gather(page);
  assert.equal(page.last().text, "The hub broke.");
  assert.deepEqual(page.bg.calls.removed, [1]);
  await gather(page);
  assert.equal(page.bg.calls.created.length, 2);
});

test("the popup offers Stop while pictures are being saved", async () => {
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const page = load({ posts: [POSTS[0]], post: async () => { await gate; return { status: "ok", photos: [], author: {} }; } });
  const running = page.bg.context.gatherPictures();
  await page.bg.settle();
  const dom = new JSDOM(source("popup.html"));
  const chrome = { runtime: { sendMessage: (message) => page.bg.send(message) } };
  vm.runInContext(source("popup.js"), vm.createContext({ document: dom.window.document, chrome, setInterval: () => 0 }));
  await page.bg.settle();
  const hidden = dom.window.document.getElementById("stop").hidden;
  release();
  await running;
  assert.equal(hidden, false);
});

// one saved photo
for (const path of ["photo/?fbid=555555&set=a.1", "photo.php?fbid=555555", "photo?fbid=555555"]) {
  test(`a saved ${path} is opened as the photo, not read as a post`, async () => {
    const url = `https://www.facebook.com/${path}`;
    const page = load({
      posts: [{ key: "link-1", url }], post: () => assert.fail("read as a post"),
      photos: () => ({ status: "ok", pictures: [picture("555555")] }),
    });
    await gather(page);
    assert.deepEqual(page.tab.visited, [url]);
    assert.deepEqual(page.tab.asked, [[url, false]]);
    assert.deepEqual(page.sent(), [{ key: "link-1", read: true, pictures: [picture("555555")], creator: "", creator_url: "", whole: true }]);
  });
}

test("a picture the viewer gives no id for gets the id of its link", async () => {
  const page = load({ posts: [POSTS[0]], photos: () => ({ status: "ok", pictures: [{ id: null, url: picture("x").url }] }) });
  await gather(page);
  assert.deepEqual(page.sent()[0].pictures, [{ id: "111111", url: picture("x").url }]);
});

// between and inside the photos
const THREE = () => ({ status: "ok", author: {}, photos: ["111111", "222222", "333333"].map((id) => photo(id, "a.5")) });
const own = (url) => ({ status: "ok", pictures: [picture(new URL(url).searchParams.get("fbid"))] });

test("two seconds pass between two photo pages", async () => {
  const page = load({ posts: [POSTS[0]], post: THREE, photos: own });
  const seen = [];
  page.tab.onPause = (ms) => { if (ms === 2000) seen.push(page.tab.asked.length); };
  await gather(page);
  assert.deepEqual(seen, [1, 2]);
});

test("stop between two photos ends the run without reporting the half-read post", async () => {
  const page = load({
    post: THREE, photos: (url) => { vm.runInContext("stopGathering = true", page.bg.context); return own(url); },
  });
  await gather(page);
  assert.equal(page.tab.asked.length, 1);
  assert.deepEqual(page.sent(), []);
  assert.match(page.last().text, /^Stopped\. Looked at 0 of 3/);
  assert.deepEqual(page.bg.calls.removed, [1]);
});

// things going wrong
test("a post that goes wrong counts as unreadable and the run goes on", async () => {
  const page = load({
    post: (url) => {
      if (url === POSTS[0].url) throw new Error("the page broke");
      return { status: "ok", photos: [photo("111111")], author: {} };
    },
  });
  await gather(page);
  assert.deepEqual(page.sent().map((s) => [s.key, s.read]), [["link-1", false], ["link-2", true], ["link-3", true]]);
  assert.equal(page.last().text, "Looked at 3 of 3 saved posts, 2 with pictures.");
});

test("closing the tab ends the run", async () => {
  const page = load({
    post: () => {
      page.bg.chrome.tabs.get = async (id) => { throw new Error(`No tab with id: ${id}.`); };
      throw new Error("Frame was removed.");
    },
  });
  await gather(page);
  assert.equal(page.tab.visited.length, 1);
  assert.deepEqual(page.sent(), []);
  assert.equal(page.last().kind, "problem");
  assert.equal(page.bg.local.gatheringSince, undefined);
  assert.equal(page.bg.session.picturesTab, undefined);
});

// pictures that may be missing
const cut = () => ({ status: "ok", pictures: [picture("111111")], cut: true });

test("a cut set is read again with the tab shown, then sent as not whole and counted", async () => {
  const page = load({ posts: [POSTS[0], POSTS[1]], photos: (url) => (page.tab.visited.includes(POSTS[1].url) ? own(url) : cut()) });
  await gather(page);
  assert.equal(page.tab.visited.filter((url) => url === POSTS[0].url).length, 2);
  assert.equal(page.bg.calls.updated.filter(([, p]) => p.active).length, 1);
  assert.deepEqual(page.sent().map((s) => s.whole), [false, true]);
  assert.equal(page.last().text, "Looked at 2 of 2 saved posts, 2 with pictures. 1 may not have all of them.");
});

test("a set that is whole at the second look is not called cut", async () => {
  const page = load({ posts: [POSTS[0]], photos: (url) => (page.tab.active ? own(url) : cut()) });
  await gather(page);
  assert.equal(page.sent()[0].whole, true);
  assert.equal(page.last().text, "Looked at 1 of 1 saved posts, 1 with pictures.");
});

for (const [name, set, whole] of [["linked one by one", "a.5", false], ["walked as its own set", "pcb.7", true]]) {
  test(`a post showing +N with photos ${name} is sent with whole: ${whole}`, async () => {
    const page = load({ posts: [POSTS[0]], post: () => ({ status: "ok", author: {}, more: true, photos: [photo("111111", set)] }) });
    await gather(page);
    assert.equal(page.sent()[0].whole, whole);
  });
}

// a run that died with the browser
const died = { local: { token: "tok", gatheringSince: 5 }, session: { picturesTab: 99 } };
const connect = async (page) => {
  await page.bg.settle();
  page.bg.calls.sockets[0].open();
  await page.bg.settle();
};

test("a run that died with the browser is reported on connect and its tab closed", async () => {
  const page = load(died);
  await connect(page);
  assert.equal(page.last().kind, "problem");
  assert.match(page.last().text, /was interrupted/);
  assert.deepEqual(page.bg.calls.removed, [99]);
  assert.equal(page.bg.local.gatheringSince, undefined);
  assert.equal(page.bg.session.picturesTab, undefined);
});

test("connecting says nothing when no run had died", async () => {
  const page = load();
  await connect(page);
  assert.equal(page.last(), undefined);
  assert.deepEqual(page.bg.calls.removed, []);
});

test("the start of a run is remembered until it ends", async () => {
  const during = [];
  const page = load({
    posts: [POSTS[0]],
    post: () => { during.push(page.bg.local.gatheringSince); return { status: "ok", photos: [], author: {} }; },
  });
  await gather(page);
  assert.ok(during[0] > 0);
  assert.equal(page.bg.local.gatheringSince, undefined);
});

test("connecting during a run does not call it broken", async () => {
  const page = load({
    posts: [POSTS[0]],
    post: async () => {
      page.bg.calls.sockets[0].open();
      await page.bg.settle();
      return { status: "ok", photos: [], author: {} };
    },
  });
  await page.bg.settle();
  await gather(page);
  assert.equal(page.sent().length, 1);
  assert.equal(page.last().text, "Looked at 1 of 1 saved posts, 0 with pictures.");
  assert.ok(!page.bg.reports().some((r) => /was interrupted/.test(r.text)));
});

test("the run after a broken one finds its tab already closed and opens its own", async () => {
  const page = load(died);
  await connect(page);
  await gather(page);
  assert.deepEqual(page.bg.calls.removed, [99, 1]);
  assert.equal(page.sent().length, 3);
});

test("the popup says Saving pictures on its button while a run goes on", async () => {
  let release;
  const gate = new Promise((resolve) => { release = resolve; });
  const page = load({ posts: [POSTS[0]], post: async () => { await gate; return { status: "ok", photos: [], author: {} }; } });
  const running = page.bg.context.gatherPictures();
  await page.bg.settle();
  const dom = new JSDOM(source("popup.html"));
  const chrome = { runtime: { sendMessage: (message) => page.bg.send(message) } };
  vm.runInContext(source("popup.js"), vm.createContext({ document: dom.window.document, chrome, setInterval: () => 0 }));
  await page.bg.settle();
  const { textContent, disabled } = dom.window.document.getElementById("check");
  release();
  await running;
  assert.deepEqual([textContent, disabled], ["Saving pictures…", true]);
});

// no internet, and a hub that is away at the end
const errorPage = () => { throw new Error("Frame with ID 0 is showing error page"); };

for (const where of ["post", "photos"]) {
  test(`Chrome's error page met at the ${where} ends the run and marks no post`, async () => {
    const page = load({ [where]: errorPage });
    await gather(page);
    assert.equal(page.tab.visited.filter((url) => url.includes("/posts/")).length, 1);
    assert.deepEqual(page.sent(), []);
    assert.equal(page.last().kind, "problem");
    assert.match(page.last().text, /Check the internet connection/);
    assert.deepEqual(page.bg.calls.removed, [1]);
    assert.equal(page.bg.local.gatheringSince, undefined);
  });
}

test("a run the hub did not hear the end of is reported at the next connect", async () => {
  const page = load({ hub: { "/ext/ping": [500, { error: "away" }] } });
  await gather(page);
  assert.ok(page.bg.local.gatheringSince > 0);
  await connect(page);
  assert.equal(page.last().kind, "problem");
  assert.equal(page.last().text, "Saving pictures was interrupted. Press Save pictures again to continue.");
  assert.equal(page.bg.local.gatheringSince, undefined);
});

test("a closed tab is passed on by tryPost, not called an unreadable post", async () => {
  const page = load({ post: () => { throw new Error("Frame was removed."); } });
  page.bg.chrome.tabs.get = async () => { throw new Error("No tab with id: 1."); };
  page.bg.chrome.tabs.update = async () => { throw new Error("Frame was removed."); };
  await assert.rejects(page.bg.context.tryPost(1, POSTS[0].url), /No tab with id/);
});

// the second look
test("+N alone does not bring the tab to the front", async () => {
  const page = load({ posts: [POSTS[0]], post: () => ({ status: "ok", author: {}, more: true, photos: [photo("111111", "a.5")] }) });
  await gather(page);
  assert.equal(page.tab.active, false);
  assert.equal(page.tab.asked.length, 1);
  assert.equal(page.sent()[0].whole, false);
});

test("the pictures of the first look are kept when the second is unreadable", async () => {
  const page = load({ posts: [POSTS[0]], photos: () => (page.tab.active ? { status: "unreadable" } : cut()) });
  await gather(page);
  assert.equal(page.tab.asked.length, 2);
  assert.deepEqual(page.sent(), [{ key: "link-1", read: true, pictures: [picture("111111")], creator: "Ann", creator_url: "https://www.facebook.com/42", whole: false }]);
  assert.equal(page.last().text, "Looked at 1 of 1 saved posts, 1 with pictures. 1 may not have all of them.");
});

test("a sign-in page at the second look still stops the run", async () => {
  const page = load({ posts: [POSTS[0]], photos: () => (page.tab.active ? { status: "login" } : cut()) });
  await gather(page);
  assert.deepEqual(page.sent(), []);
  assert.equal(page.bg.local.blocked, true);
});

// the other form of a saved photo
for (const path of ["some.page/photos/a.5/555555/", "some.page/photos/555555"]) {
  test(`a saved ${path} is opened as the photo`, async () => {
    const url = `https://www.facebook.com/${path}`;
    const page = load({
      posts: [{ key: "link-1", url }], post: () => assert.fail("read as a post"),
      photos: () => ({ status: "ok", pictures: [picture("555555")] }),
    });
    await gather(page);
    assert.deepEqual(page.tab.visited, [url]);
    assert.deepEqual(page.tab.asked, [[url, false]]);
    assert.deepEqual(page.sent()[0].pictures, [picture("555555")]);
  });
}
