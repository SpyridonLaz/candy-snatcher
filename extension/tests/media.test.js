"use strict";

// media.js in the background worker: what it notes per tab, logins, snatching and the context menu.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { loadBackground, plain } = require("./helpers.js");
const { PAGE, video, frame, child } = require("./pages.js");

const CDN = "https://cdn.example.net";
const tab = { id: 5, url: PAGE };

const response = (url, type = "", more = {}) => ({
  tabId: 5, frameId: 0, statusCode: 200, url, responseHeaders: type ? [{ name: "Content-Type", value: type }] : [], ...more,
});
async function load(bg, ...responses) {
  for (const one of responses) bg.chrome.webRequest.onResponseStarted.listeners[0](one);
  for (let n = 0; n <= responses.length / 20; n += 1) await bg.settle();
}
const noted = (bg, tabId = 5) => plain(bg.session[`media-${tabId}`] || []);
const find = async (bg) => bg.send({ type: "find" });
const sent = (bg, route) => bg.calls.requests.filter((r) => r.route === route);

for (const [url, type, kind] of [
  [`${CDN}/a.m3u8?k=1`, "", "hls"], [`${CDN}/a`, "application/vnd.apple.mpegURL", "hls"], [`${CDN}/a`, "audio/x-mpegurl", "hls"],
  [`${CDN}/a.mpd`, "", "dash"], [`${CDN}/a`, "application/dash+xml", "dash"], [`${CDN}/a`, "video/mp4", "file"],
  [`${CDN}/a.MP4`, "application/octet-stream", "file"], [`${CDN}/a.webm`, "", "file"],
  [`${CDN}/a.ts`, "video/mp2t", ""], [`${CDN}/a`, "video/mp2t", ""], [`${CDN}/a.m4s`, "video/mp4", ""], [`${CDN}/a.key`, "", ""],
  [`${CDN}/a.js`, "text/javascript", ""], [`${CDN}/a.jpg`, "image/jpeg", ""], [`${CDN}/a`, "text/html", ""], ["nonsense", "video/mp4", ""],
]) {
  test(`a response ${url.replace(CDN, "")} of type "${type}" is ${kind || "not noted"}`, async () => {
    const bg = loadBackground();
    await load(bg, response(url, type));
    assert.deepEqual(noted(bg).map((one) => one.kind), kind ? [kind] : []);
  });
}

test("failed requests and requests outside a tab are not noted", async () => {
  const bg = loadBackground();
  await load(bg, response(`${CDN}/a.m3u8`, "", { statusCode: 403 }), response(`${CDN}/b.m3u8`, "", { tabId: -1 }));
  assert.deepEqual(noted(bg), []);
  assert.deepEqual(noted(bg, -1), []);
});

test("parallel responses are all noted once, per tab, with their size", async () => {
  const bg = loadBackground();
  const range = response(`${CDN}/a.mp4`, "video/mp4");
  range.responseHeaders.push({ name: "Content-Range", value: "bytes 0-9/5000000" }, { name: "Content-Length", value: "10" });
  await load(bg, range, response(`${CDN}/b.m3u8`), response(`${CDN}/c.m3u8`), range, response(`${CDN}/d.m3u8`, "", { tabId: 6, frameId: 2 }));
  assert.deepEqual(noted(bg).map((one) => [one.url, one.bytes]), [[`${CDN}/a.mp4`, 5000000], [`${CDN}/b.m3u8`, 0], [`${CDN}/c.m3u8`, 0]]);
  assert.deepEqual(noted(bg, 6), [{ url: `${CDN}/d.m3u8`, kind: "hls", frameId: 2, bytes: 0 }]);
});

test("at most 150 addresses are kept for a tab, the newest", async () => {
  const bg = loadBackground();
  await load(bg, ...Array.from({ length: 160 }, (_, n) => response(`${CDN}/${n}.m3u8`)));
  assert.equal(noted(bg).length, 150);
  assert.equal(noted(bg)[149].url, `${CDN}/159.m3u8`);
});

test("opening another page or closing the tab clears the notes of that tab", async () => {
  const bg = loadBackground();
  await load(bg, response(`${CDN}/a.m3u8`), response(`${CDN}/b.m3u8`, "", { tabId: 6 }));
  bg.chrome.webRequest.onBeforeRequest.listeners[0]({ tabId: 5 });
  await bg.settle();
  assert.deepEqual(noted(bg), []);
  assert.equal(noted(bg, 6).length, 1);
  for (const listener of bg.chrome.tabs.onRemoved.listeners) listener(6);
  await bg.settle();
  assert.equal(bg.session["media-6"], undefined);
});

const HIDDEN = [frame([video({ source: "blob:x" })])];
const WEB = {
  [`${CDN}/master.m3u8`]: "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=1\nlow.m3u8\n",
  [`${CDN}/low.m3u8`]: "#EXTM3U\n#EXTINF:600,\na.ts\n#EXT-X-ENDLIST\n",
};

test("find reads a master list and one quality for its length, with the page's rights", async () => {
  const bg = loadBackground({ activeTab: tab, frames: HIDDEN, web: WEB });
  await load(bg, response(`${CDN}/master.m3u8`), response(`${CDN}/low.m3u8`));
  const { data } = await find(bg);
  assert.deepEqual(data.items.map((item) => [item.url, item.how, item.page]), [[`${CDN}/master.m3u8`, "stream", PAGE]]);
  assert.ok(data.items[0].why.includes("its stream has the same length"));
  assert.ok(bg.calls.pages.every((one) => one.credentials === "include"));
  assert.deepEqual([data.may, data.web, data.site, data.login, data.tabId], [true, true, "example.com", false, 5]);
});

test("find takes the protection of a quality over to its master list", async () => {
  const bg = loadBackground({ activeTab: tab, frames: HIDDEN, web: { ...WEB,
    [`${CDN}/low.m3u8`]: '#EXTM3U\n#EXT-X-KEY:METHOD=SAMPLE-AES,URI="skd://x"\n#EXTINF:600,\na.ts\n#EXT-X-ENDLIST\n' } });
  await load(bg, response(`${CDN}/master.m3u8`));
  assert.equal((await find(bg)).data.items[0].locked, true);
});

test("find marks a main list live when its quality is", async () => {
  const bg = loadBackground({ activeTab: tab, frames: HIDDEN, web: { ...WEB,
    [`${CDN}/low.m3u8`]: "#EXTM3U\n#EXTINF:600,\na.ts\n" } });
  await load(bg, response(`${CDN}/master.m3u8`));
  const [item] = (await find(bg)).data.items;
  assert.deepEqual([item.url, item.seconds], [`${CDN}/master.m3u8`, -1]);
});

test("find still offers a stream it cannot read", async () => {
  const bg = loadBackground({ activeTab: tab, frames: HIDDEN });
  await load(bg, response(`${CDN}/film.m3u8`));
  assert.equal((await find(bg)).data.items[0].url, `${CDN}/film.m3u8`);
});

test("find never reads lists of ad servers, and asks the hub about the page", async () => {
  const bg = loadBackground({ activeTab: tab, frames: HIDDEN, hub: { "/ext/known": [200, { name: "vimeo" }] } });
  await load(bg, response("https://x.doubleclick.net/a.m3u8"));
  const { data } = await find(bg);
  assert.deepEqual(bg.calls.pages, []);
  assert.deepEqual(sent(bg, "/ext/known")[0].body, { page: PAGE });
  assert.deepEqual([data.items[0].how, data.items[0].url], ["page", PAGE]);
});

test("an unpaired browser does not ask the hub about pages", async () => {
  const bg = loadBackground({ local: {}, activeTab: tab, frames: HIDDEN });
  await find(bg);
  assert.equal(bg.calls.requests.length, 0);
});

test("find looks at nothing without the permission", async () => {
  const bg = loadBackground({ activeTab: tab, frames: HIDDEN, may: false });
  const { data } = await find(bg);
  assert.deepEqual([data.may, data.items], [false, []]);
});

for (const url of ["chrome://extensions", "file:///C:/x.mp4", undefined]) {
  test(`there is nothing to find on ${url}`, async () => {
    const bg = loadBackground({ activeTab: { id: 5, url } });
    const { data } = await find(bg);
    assert.deepEqual([data.web, data.site, data.items], [false, "", []]);
  });
}

test("siteOf keeps the registered name of a host", () => {
  const bg = loadBackground();
  const siteOf = (host) => vm.runInContext(`siteOf("https://${host}/x")`, bg.context);
  assert.deepEqual(["example.com", "www.video.example.com", "a.example.co.uk", "example.co.uk"].map(siteOf),
    ["example.com", "example.com", "example.co.uk", "example.co.uk"]);
});

const COOKIES = [{ name: "sid", value: "s3", domain: ".example.com", path: "/", secure: true, httpOnly: true, storeId: "0" }];
const LENT = [{ name: "sid", value: "s3", domain: ".example.com", path: "/", secure: true }];
const item = (more = {}) => ({ how: "stream", url: `${CDN}/f.m3u8`, page: PAGE, title: "Film", seconds: 90, referer: PAGE, ...more });
const snatch = (bg, more) => bg.send({ type: "snatch", item: item(more) });

test("turning a login on lends the cookies of that site to the hub only", async () => {
  const bg = loadBackground({ cookies: COOKIES });
  await bg.send({ type: "login", site: "example.com", wanted: true });
  assert.deepEqual(plain(bg.local.logins), ["example.com"]);
  assert.deepEqual(plain(bg.calls.cookieAsks), [{ domain: "example.com" }]);
  assert.deepEqual(sent(bg, "/ext/login").map((r) => r.body), [{ site: "example.com", cookies: LENT }]);
  assert.equal(bg.calls.pages.length, 0);
});

test("turning a login off makes the hub forget it", async () => {
  const bg = loadBackground({ local: { token: "tok", logins: ["example.com", "example.org"] }, cookies: COOKIES });
  await bg.send({ type: "login", site: "example.com", wanted: false });
  assert.deepEqual(plain(bg.local.logins), ["example.org"]);
  assert.deepEqual(sent(bg, "/ext/login").map((r) => r.body), [{ site: "example.com", cookies: [] }]);
  assert.deepEqual(bg.calls.cookieAsks, []);
});

for (const [name, options] of [["the site was not turned on", {}],
  ["cookies are not allowed", { local: { token: "tok", logins: ["example.com"] }, cookiesAllowed: false }]]) {
  test(`no cookie is read or sent when ${name}`, async () => {
    const bg = loadBackground({ cookies: COOKIES, ...options });
    await snatch(bg);
    assert.deepEqual(bg.calls.cookieAsks, []);
    assert.equal(sent(bg, "/ext/login").length, 0);
    assert.equal(sent(bg, "/ext/snatch").length, 1);
  });
}

test("snatching lends the login first and sends what the hub needs", async () => {
  const bg = loadBackground({ local: { token: "tok", logins: ["example.com"] }, cookies: COOKIES,
    hub: { "/ext/snatch": [200, { state: "added" }] } });
  const answer = await snatch(bg, { seconds: 605, why: ["x"], score: 3 });
  assert.deepEqual(answer, { ok: true, data: "Snatched: Film (10:05)" });
  assert.deepEqual(bg.calls.requests.map((r) => r.route), ["/ext/login", "/ext/snatch"]);
  assert.deepEqual(sent(bg, "/ext/snatch")[0].body, { how: "stream", url: `${CDN}/f.m3u8`, page: PAGE, title: "Film",
    seconds: 605, referer: PAGE, agent: "Mozilla/5.0 Chrome/140" });
});

test("a login the hub cannot take does not stop the snatch", async () => {
  const bg = loadBackground({ local: { token: "tok", logins: ["example.com"] }, cookies: COOKIES,
    hub: { "/ext/login": [400, { error: "no" }], "/ext/snatch": [200, { state: "again" }] } });
  assert.deepEqual(await snatch(bg, { title: "", seconds: 0 }), { ok: true, data: "Trying again: the video" });
});

test("the length in the answer never shows 60 seconds", async () => {
  const bg = loadBackground({ hub: { "/ext/snatch": [200, { state: "known" }] } });
  assert.equal((await snatch(bg, { seconds: 119.6 })).data, "You already have: Film (2:00)");
});

for (const [more, reason] of [[{ locked: true }, /copy-protected/], [{ seconds: -1 }, /Live streams/], [{ how: "" }, /not known yet/]]) {
  test(`snatch refuses ${JSON.stringify(more)} and sends nothing`, async () => {
    const bg = loadBackground({ local: { token: "tok", logins: ["example.com"] }, cookies: COOKIES });
    const answer = await snatch(bg, more);
    assert.equal(answer.ok, false);
    assert.match(answer.error, reason);
    assert.equal(bg.calls.requests.length, 0);
  });
}

test("snatch needs a paired browser", async () => {
  const bg = loadBackground({ local: {} });
  assert.equal((await snatch(bg)).ok, false);
  assert.equal(sent(bg, "/ext/snatch").length, 0);
});

test("outline draws on the frame of the video and clears the top frame", async () => {
  const bg = loadBackground();
  await bg.send({ type: "outline", tabId: 5, item: { frameId: 3, index: 1 } });
  await bg.send({ type: "outline", tabId: 5, item: null });
  assert.deepEqual(bg.calls.outlines, [{ target: { tabId: 5, frameIds: [3] }, args: [1] }, { target: { tabId: 5, frameIds: [0] }, args: [-1] }]);
});

test("the context menu is made on install", async () => {
  const bg = loadBackground();
  for (const listener of bg.chrome.runtime.onInstalled.listeners) listener();
  await bg.settle();
  assert.deepEqual(bg.calls.menus.map((one) => [one.id, one.title]), [["snatch", "Snatch this video"]]);
});

async function click(bg, info) {
  bg.chrome.contextMenus.onClicked.listeners[0](info, tab);
  await bg.settle();
  return bg.calls.notifications.map(([, details]) => details.message);
}
const TWO = [frame([video({ index: 0, source: `${CDN}/film.mp4` }),
  video({ index: 1, width: 300, height: 170, seconds: 20, source: `${CDN}/small.mp4` })])];
const snatched = (bg) => sent(bg, "/ext/snatch").map((r) => r.body.url);

test("the context menu takes the video pointed at, even a lower scored one", async () => {
  const bg = loadBackground({ frames: TWO });
  await click(bg, { srcUrl: `${CDN}/small.mp4`, frameId: 0 });
  assert.deepEqual(snatched(bg), [`${CDN}/small.mp4`]);
});

test("the context menu takes the best video that is not an ad when none was pointed at", async () => {
  const bg = loadBackground({ frames: [frame([video({ index: 0, marked: true, playing: true, source: `${CDN}/a.mp4` }),
    video({ index: 1, source: `${CDN}/film.mp4` })])] });
  const said = await click(bg, {});
  assert.deepEqual(snatched(bg), [`${CDN}/film.mp4`]);
  assert.equal(said.length, 1);
});

test("pointing at a player with a hidden address picks a video of that frame", async () => {
  const url = "https://player.example.org/e/1";
  const bg = loadBackground({ frames: [...TWO, { ...child(3, url, [video({ source: "blob:y" })]) }] });
  await click(bg, { srcUrl: "blob:y", frameId: 3 });
  assert.deepEqual(snatched(bg), [url]);
});

test("the context menu says when there is nothing to take", async () => {
  const bg = loadBackground({ frames: [frame()] });
  assert.match((await click(bg, {}))[0], /No video was found/);
  assert.equal(snatched(bg).length, 0);
});

test("the context menu says why a snatch failed", async () => {
  const bg = loadBackground({ frames: TWO, down: true });
  const said = await click(bg, {});
  assert.equal(said.length, 1);
  assert.doesNotMatch(said[0], /^Snatched/);
});

for (const [host, site] of [["www.vk.ru", "vk.ru"], ["www.zdf.de", "zdf.de"], ["www.bbc.co.uk", "bbc.co.uk"],
  ["www.co.uk", "www.co.uk"], ["m.co.uk", "m.co.uk"], ["www.com.au", "www.com.au"], ["www.example.com", "example.com"]]) {
  test(`siteOf of ${host} is ${site}`, () => {
    assert.equal(vm.runInContext(`siteOf("https://${host}/x")`, loadBackground().context), site);
  });
}
