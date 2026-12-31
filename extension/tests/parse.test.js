"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const { JSDOM } = require("jsdom");
const { videoId, cleanLink, collect } = require("../parse.js");
const { videoCard, postCard, page, growth } = require("./helpers.js");

const read = (html) => collect(new JSDOM(html).window.document.querySelector('[role="main"]'));

for (const [href, id] of [
  ["https://www.facebook.com/watch/?ref=saved&v=12345", "12345"],
  ["https://m.facebook.com/watch?v=12345", "12345"],
  ["/reel/1234567890/", "1234567890"],
  ["https://facebook.com/some.page/videos/12345", "12345"],
  ["https://www.facebook.com/page/videos/a-title/12345/?x=1", "12345"],
]) {
  test(`videoId reads ${href}`, () => assert.equal(videoId(href), id));
}

for (const href of [
  "https://evilfacebook.com/reel/12345/", "https://facebook.com.evil.example/reel/12345/",
  "https://example.com/watch/?v=12345", "/reel/1234/", `/reel/${"1".repeat(26)}/`, "/watch/?v=abc", "/watch/",
  "/profile.php?id=12345", "/stories/12345/UzpfSVND/?view_single", "javascript:alert(1)", "http://[", "",
]) {
  test(`videoId rejects ${JSON.stringify(href)}`, () => assert.equal(videoId(href), null));
}

test("cleanLink drops tracking and keeps the identifying parameters", () => {
  assert.equal(cleanLink("https://m.facebook.com/permalink.php?story_fbid=1&id=2&__cft__=x&ref=saved#top"),
    "https://www.facebook.com/permalink.php?story_fbid=1&id=2");
});

test("cleanLink unwraps Facebook's outside-link redirect", () => {
  const href = "https://l.facebook.com/l.php?u=" + encodeURIComponent("https://shop.example/p?utm_source=a&fbclid=b&color=red#x") + "&h=z";
  assert.equal(cleanLink(href), "https://shop.example/p?color=red");
});

for (const href of ["/", "/saved", "/saved/?list_id=123", "https://www.facebook.com/l.php?u=javascript:alert(1)", "mailto:a@b.c"]) {
  test(`cleanLink gives null for ${href}`, () => assert.equal(cleanLink(href), null));
}

test("collect returns one item per video with the title of the title link", () => {
  assert.deepEqual(read(page(videoCard("11111", "First") + videoCard("22222", "Second"))),
    [{ id: "11111", title: "First" }, { id: "22222", title: "Second" }]);
});

test("collect finds the ten items of a first page and ignores the left menu", () => {
  const ids = Array.from({ length: 10 }, (_, n) => String(50000 + n));
  const menu = '<a href="/saved/?list_id=999">My list</a>';
  const items = read(page(ids.map((id) => videoCard(id)).join(""), menu));
  assert.deepEqual(items.map((item) => item.id), ids);
});

test("collect reports sibling cards without a video as url and title", () => {
  const post = postCard("https://www.facebook.com/some.page/posts/pfbid0abc?__cft__=1", "A saved post");
  const items = read(page(videoCard("11111") + videoCard("22222") + post));
  assert.deepEqual(items[2], { url: "https://www.facebook.com/some.page/posts/pfbid0abc", title: "A saved post" });
  assert.equal(items.length, 3);
});

test("collect ignores a sibling that only holds saved-list menu links", () => {
  const items = read(page(videoCard("11111") + videoCard("22222") + postCard("/saved/", "x").replace(/<a href="https[^>]*>Someone<\/a>/, "")));
  assert.equal(items.length, 2);
});

test("collect reports a saved post when the list holds only one video", () => {
  const post = postCard("https://www.facebook.com/some.page/posts/123", "A saved post");
  const items = read(page(videoCard("11111") + post));
  assert.equal(items.length, 2, JSON.stringify(items));
});

test("collect returns nothing for an empty list", () => {
  assert.deepEqual(read(page("")), []);
});

test("collect limits titles to 300 characters", () => {
  assert.equal(read(page(videoCard("11111", "x".repeat(900))))[0].title.length, 300);
});

test("collect does not cut an emoji in half when shortening a title", () => {
  const [item] = read(page(videoCard("11111", "x".repeat(299) + "\u{1F389} tail")));
  assert.ok(item.title.isWellFormed(), "title ends in a lone surrogate");
});

// Runs on every scroll step of a long import. Four times the cards should take about four times as long;
// a version that compares every card with every other takes about sixteen times as long.
const many = (count, make) => Array.from({ length: count }, (_, n) => make(n)).join("");
const post = (n) => postCard(`https://www.facebook.com/some.page/posts/${100000 + n}`, `Post ${n}`);
const rootOf = (cards) => new JSDOM(page(cards)).window.document.querySelector('[role="main"]');

for (const [name, make] of [
  ["videos", () => (n) => videoCard(String(100000 + n))],
  ["videos and posts", () => (n) => (n % 2 ? post(n) : videoCard(String(100000 + n)))],
  ["one video among posts", (count) => (n) => (n === count / 2 ? videoCard("100000") : post(n))],
  ["posts", () => post],
]) {
  test(`collect takes about four times as long for 1000 cards of ${name} as for 250`, () => {
    const [small, large] = [250, 1000].map((count) => rootOf(many(count, make(count))));
    assert.deepEqual([collect(small).length, collect(large).length], [250, 1000]);
    const times = growth(collect, small, large);
    assert.ok(times < 10, `took ${times.toFixed(1)} times as long`);
  });
}

// R-36
const unavailable = '<div><div><span>This content isn\'t available right now</span></div>' +
  '<div><a href="https://www.facebook.com/help/">Visit our Help Center</a></div></div>';

for (const href of ["/help", "/help/", "https://www.facebook.com/help/1234567890", "https://l.facebook.com/l.php?u=https%3A%2F%2Fwww.facebook.com%2Fhelp%2F"]) {
  test(`cleanLink gives null for ${href}`, () => {
    assert.equal(cleanLink(href), null);
  });
}

test("a content not available page with a Help link is not a list with one item", () => {
  assert.deepEqual(read(page(unavailable)), []);
});
