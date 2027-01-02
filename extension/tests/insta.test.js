"use strict";

// insta.js: what is read from Instagram's Saved page and from a saved post.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");
const { source, plain } = require("./helpers.js");

/** insta.js in a fake tab; time only moves when it sleeps. */
function load(html = "", href = "https://www.instagram.com/") {
  const { document } = new JSDOM(`<body>${html}</body>`).window;
  const state = { now: 0 };
  const context = vm.createContext({
    document, location: new URL(href), URL, Date: { now: () => state.now },
    setTimeout: (resolve, ms) => { state.now += ms; setImmediate(resolve); },
  });
  vm.runInContext(source("insta.js"), context);
  return { insta: context.CandyParse, document, state };
}

const icon = (viewBox) => `<svg viewBox="${viewBox}"></svg>`;
const card = (href, { alt = "", svg = "" } = {}) => `<a href="${href}"><img alt="${alt}">${svg}</a>`;
const collect = (html) => { const { insta, document } = load(`<main>${html}</main>`); return plain(insta.collect(document.querySelector("main"))); };
const data = (value) => `<script type="application/json">${typeof value === "string" ? value : JSON.stringify(value)}</script>`;

test("a photo and a post with several items are posts, a reel is not", () => {
  const items = collect([
    card("/p/PHOTO_1/", { alt: "photo" }),
    card("/p/ALBUM-2/", { alt: "album", svg: icon("0 0 48 48") }),
    card("/reel/REEL_3/", { alt: "reel", svg: icon("0 0 24 24") }),
  ].join(""));
  assert.deepEqual(items, [{ id: "PHOTO_1", title: "photo", post: true }, { id: "ALBUM-2", title: "album", post: true }, { id: "REEL_3", title: "reel" }]);
});

test("each post is listed once, whichever kind of address links to it", () => {
  const items = collect(card("/p/SAME_1/", { alt: "first" }) + card("/reel/SAME_1/") + card("/tv/OTHER_2/") +
    card("https://www.instagram.com/p/FULL_3/?img_index=2"));
  assert.deepEqual(items.map((one) => one.id), ["SAME_1", "OTHER_2", "FULL_3"]);
});

test("links that are not a post are not listed", () => {
  assert.deepEqual(collect(["/someone/", "/explore/", "/p/abc/", "/p/CODE_1/liked_by/", "/stories/someone/12345/"].map((href) => card(href)).join("")), []);
});

test("the title is the picture's text on one line, at most 300 characters, and empty without one", () => {
  const items = collect(card("/p/LONG_1/", { alt: `  a\n\n  b ${"x".repeat(400)}` }) + '<a href="/p/NONE_2/"></a>');
  assert.equal(items[0].title, `a b ${"x".repeat(296)}`);
  assert.equal(items[1].title, "");
});

const viewer = (username) => data({ require: [[{ data: { xdt_viewer: { user: { username } } } }]] });

test("the Saved address holds the signed-in user's name", () => {
  const { insta, document } = load(data("{not json xdt_viewer") + viewer("ann.b_1"));
  assert.equal(insta.savedAddress(document), "https://www.instagram.com/ann.b_1/saved/all-posts/");
});

for (const [what, html] of [["nothing about the user", data({ other: 1 })], ["a name with a slash", viewer("a/../b")],
  ["a name that is too long", viewer("a".repeat(31))], ["a name that is not text", viewer(5)], ["an empty name", viewer("")]]) {
  test(`there is no Saved address with ${what}`, () => {
    const { insta, document } = load(html);
    assert.equal(insta.savedAddress(document), "");
  });
}

test("findSaved waits and gives up as empty when the page never names the user", async () => {
  const { insta, state } = load();
  assert.deepEqual(plain(await insta.findSaved(5000)), { status: "empty" });
  assert.equal(state.now, 5000);
});

for (const [what, html, href] of [
  ["the sign-in page", "", "https://www.instagram.com/accounts/login/"],
  ["a challenge", "", "https://www.instagram.com/challenge/"],
  ["a password field", '<input type="password">', "https://www.instagram.com/"],
  ["any dialog", '<div role="dialog">Turn on notifications</div>', "https://www.instagram.com/"],
]) {
  test(`reading stops at ${what}`, async () => {
    const { insta } = load(html + viewer("ann"), href);
    assert.deepEqual(plain(await insta.findSaved()), { status: "login" });
    assert.deepEqual(plain(await insta.readPost()), { status: "login" });
    assert.equal(insta.page.needsUser(), true);
  });
}

const CODE = "Cpost_1";
const picture = (pk, sizes = [[1080, 1350]]) => ({
  pk, media_type: 1,
  image_versions2: { candidates: sizes.map(([width, height]) => ({ width, height, url: `https://x.cdninstagram.com/${pk}-${width}.jpg` })) },
});
const video = (pk) => ({ ...picture(pk), media_type: 2 });
const post = (more = {}) => ({ code: CODE, ...picture("111"), user: { username: "ann.b", full_name: "Ann B" }, caption: { text: "Hello\n there" }, ...more });
const album = (media, more = {}) => post({ media_type: 8, carousel_media: media, carousel_media_count: media.length, ...more });
const postIn = (...values) => { const { insta, document } = load(values.map(data).join("")); return plain(insta.postIn(document, CODE)); };

test("a photo post gives its largest picture, author and caption", () => {
  assert.deepEqual(postIn({ items: [post(picture("111", [[320, 400], [1080, 1350], [640, 800]]))] }), {
    status: "ok", pictures: [{ id: "111", url: "https://x.cdninstagram.com/111-1080.jpg" }], videos: [], cut: false,
    title: "Hello there", author: { name: "Ann B", url: "https://www.instagram.com/ann.b/" },
  });
});

test("several items give the pictures and the places of the videos", () => {
  const found = postIn({ items: [album([video("1"), picture("2_999"), video("3"), picture("4")])] });
  assert.deepEqual(found.videos, [1, 3]);
  assert.deepEqual(found.pictures.map((one) => one.id), ["2", "4"]);
  assert.equal(found.cut, false);
});

test("a single video is place 1 and has no picture", () => {
  const found = postIn({ items: [post(video("111"))] });
  assert.deepEqual([found.videos, found.pictures], [[1], []]);
});

test("the author without a full name is called by the user name", () => {
  assert.equal(postIn(post({ user: { username: "ann" } })).author.name, "ann");
});

test("other posts of the same person on the page are ignored", () => {
  const found = postIn({ more: [{ ...post(), code: "Other_9", pk: "999" }] }, { items: [post()] }, { more: [{ ...post(), code: "Other_8", pk: "888" }] });
  assert.deepEqual(found.pictures.map((one) => one.id), ["111"]);
});

test("a page without this post gives nothing", () => {
  assert.equal(postIn({ items: [{ ...post(), code: "Other_9" }] }), null);
});

test("a mention of the post without its media is passed over", () => {
  assert.equal(postIn({ code: CODE, media_type: 8 }, { items: [post()] }).pictures.length, 1);
});

test("a script that is not JSON is skipped", () => {
  assert.equal(postIn(`{broken ${CODE}`, { items: [post()] }).status, "ok");
});

test("fewer items than the post counts means it is cut", () => {
  assert.equal(postIn(album([picture("1")], { carousel_media_count: 3 })).cut, true);
});

test("a picture without an address means the post is cut", () => {
  const found = postIn(album([picture("1"), { pk: "2", media_type: 1 }]));
  assert.deepEqual([found.pictures.length, found.cut], [1, true]);
});

test("readPost answers unreadable when the post never shows", async () => {
  const { insta } = load("", `https://www.instagram.com/p/${CODE}/`);
  assert.deepEqual(plain(await insta.readPost(3000)), { status: "unreadable" });
});

test("readPost reads the post of the address the tab is on", async () => {
  const { insta } = load(data({ items: [post()] }), `https://www.instagram.com/p/${CODE}/`);
  assert.equal((await insta.readPost()).status, "ok");
});
