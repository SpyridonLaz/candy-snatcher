"use strict";

// parse.js: the collection a card names, the menu of collections and its See more button.

const test = require("node:test");
const assert = require("node:assert/strict");
const { JSDOM } = require("jsdom");
const { collect, collections, moreButton } = require("../parse.js");
const { page, postCard, growth } = require("./helpers.js");
const { card } = require("./fake-saved.js");

const documentOf = (html) => new JSDOM(html).window.document;
const read = (cards) => collect(documentOf(page(cards)).querySelector('[role="main"]'));
const REF = { id: "700001", name: "Cooking ideas" };

test("a video card with a list link gets that collection", () => {
  assert.deepEqual(read(card("11111", REF) + card("22222")), [
    { id: "11111", title: "Video 11111", collection: REF },
    { id: "22222", title: "Video 22222" },
  ]);
});

test("a card that is not a video also gets its collection", () => {
  const post = postCard("https://www.facebook.com/some.page/posts/123", "A post")
    .replace("</div></div>", `<a href="/saved/?list_id=700001">Cooking ideas</a></div></div>`);
  const items = read(card("11111") + card("22222") + post);
  assert.deepEqual(items[2], { url: "https://www.facebook.com/some.page/posts/123", title: "A post", collection: REF });
});

for (const [why, href] of [
  ["a 4 digit id", "/saved/?list_id=1234"],
  ["a 26 digit id", `/saved/?list_id=${"1".repeat(26)}`],
  ["a word as id", "/saved/?list_id=abcdef"],
  ["another site", "https://evil.example/saved/?list_id=700001"],
  ["another path", "https://www.facebook.com/groups/?list_id=700001"],
]) {
  test(`a card link with ${why} gives no collection`, () => {
    const html = card("11111", REF).replace(/https:\/\/www\.facebook\.com\/saved\/\?list_id=700001/, href);
    assert.ok(!("collection" in read(html + card("22222"))[0]));
  });
}

const entry = (href, spans) => `<a href="${href}"><div>${spans.map((text) => `<span>${text}</span>`).join("")}</div></a>`;
const menuOf = (links, list = "") => {
  const document = documentOf(`<body><div role="navigation">${links}</div><div role="main">${list}</div></body>`);
  return collections(document, document.querySelector('[role="main"]')).map(({ id, name }) => ({ id, name }));
};

test("collections takes the name before the who-can-see-it text", () => {
  assert.deepEqual(menuOf(entry("/saved/?list_id=700001&referrer=X", ["Recipes", "Only me"])), [{ id: "700001", name: "Recipes" }]);
});

test("collections skips the letter shown instead of a picture", () => {
  assert.deepEqual(menuOf(entry("/saved/?list_id=700001", ["R", "Recipes", "Only me"])), [{ id: "700001", name: "Recipes" }]);
});

test("collections keeps a one letter name", () => {
  assert.deepEqual(menuOf(entry("/saved/?list_id=700001", ["X", "X", "Only me"])), [{ id: "700001", name: "X" }]);
});

test("collections reads leaf spans only", () => {
  const link = `<a href="/saved/?list_id=700001"><span><span>Recipes</span></span><span><span>Only me</span></span></a>`;
  assert.deepEqual(menuOf(link), [{ id: "700001", name: "Recipes" }]);
});

test("collections lists each collection once", () => {
  const link = entry("/saved/?list_id=700001", ["Recipes", "Only me"]);
  assert.equal(menuOf(link + link).length, 1);
});

test("collections ignores links inside the list", () => {
  assert.deepEqual(menuOf("", entry("/saved/?list_id=700001", ["Recipes"])), []);
});

test("collections accepts ids of 5 and 25 digits only within that range, on facebook.com /saved", () => {
  const hrefs = ["/saved/?list_id=12345", `/saved/?list_id=${"9".repeat(25)}`, "/saved/?list_id=1234",
    `/saved/?list_id=${"9".repeat(26)}`, "https://evil.example/saved/?list_id=700001", "/marketplace/?list_id=700001"];
  assert.deepEqual(menuOf(hrefs.map((href) => entry(href, ["n", "Only me"])).join("")).map((c) => c.id), ["12345", "9".repeat(25)]);
});

const button = (text) => `<div><div role="button">${text}</div></div>`;
function menu(after, list = `<div role="listitem">${entry("/saved/?list_id=700001", ["Recipes", "Only me"])}</div>`) {
  const document = documentOf(
    `<body><div role="navigation"><div><div role="list">${list}</div></div>${after}</div><div role="main"></div></body>`);
  return moreButton(document, document.querySelector('[role="main"]'));
}

test("moreButton returns See more when Create follows it", () => {
  assert.equal(menu(button("See more") + button("Create new collection")).textContent, "See more");
});

test("moreButton returns null when only Create is left", () => {
  assert.equal(menu(button("Create new collection")), null);
});

test("moreButton returns See more when the sibling divs are themselves the buttons", () => {
  const found = menu('<div role="button">See more</div><div role="button">Create new collection</div>');
  assert.equal(found?.textContent, "See more");
});

test("moreButton returns null without collections", () => {
  assert.equal(menu(button("See more") + button("Create new collection"), ""), null);
});

test("moreButton never returns a button from outside the menu", () => {
  const document = documentOf(`<body><div role="navigation"><div role="list">${entry("/saved/?list_id=700001", ["Recipes", "Only me"])}</div></div>
    <div><div role="button">One</div><div role="button">Two</div></div><div role="main"></div></body>`);
  assert.equal(moreButton(document, document.querySelector('[role="main"]')), null);
});

test("collect stays linear with cards that each name a collection", () => {
  const [small, large] = [250, 1000].map((count) => {
    const cards = Array.from({ length: count }, (_, n) => card(String(100000 + n), REF)).join("");
    return documentOf(page(cards)).querySelector('[role="main"]');
  });
  assert.equal(collect(large).filter((item) => item.collection).length, 1000);
  const times = growth(collect, small, large);
  assert.ok(times < 10, `took ${times.toFixed(1)} times as long`);
});

// lists where nothing repeats. main holds no links but those of the saved cards.
const POST = "https://www.facebook.com/some.page/posts/123";
/** A card with a picture column and a text column; every card of a list has the same class. */
const saved = (picture, ...texts) =>
  `<div class="card"><div><div class="picture"><a href="${picture}"><img alt=""></a></div><div class="text">${texts.join("")}</div></div></div>`;
const to = (href, text) => `<a href="${href}"><span>${text}</span></a>`;

for (const [what, href, url] of [
  ["post", `${POST}?__cft__=1`, POST],
  ["photo", "https://www.facebook.com/photo.php?fbid=55&set=a.1", "https://www.facebook.com/photo.php?fbid=55&set=a.1"],
  ["outside link", "https://shop.example/thing?utm_source=a", "https://shop.example/thing"],
]) {
  test(`a lone ${what} gives one item`, () => {
    assert.deepEqual(read(saved(href, to(href, "The title"))), [{ url, title: "The title" }]);
  });

  test(`a lone ${what} gets the collection its card names`, () => {
    const label = to("https://www.facebook.com/saved/?list_id=700001", REF.name);
    assert.deepEqual(read(saved(href, to(href, "The title"), label)), [{ url, title: "The title", collection: REF }]);
  });
}

test("a lone post card with picture, title, author and saved-from links gives one item only", () => {
  const card = saved(POST, to(POST, "The title"), to("https://www.facebook.com/some.page", "Author"),
    to(`${POST}?ref=saved`, "Saved from Author's post"));
  assert.deepEqual(read(card).map((item) => item.url), [POST]); // which text becomes the title is not at issue here
});

test("a lone post is found while the loading mark is still in the list", () => {
  const html = page(saved(POST, to(POST, "The title"))).replace("</div></body>", `<div data-visualcompletion="loading-state"></div></div></body>`);
  assert.equal(collect(documentOf(html).querySelector('[role="main"]')).length, 1);
});

for (const count of [2, 5]) {
  test(`${count} outside links without any other link give one item each`, () => {
    const urls = Array.from({ length: count }, (_, n) => `https://shop.example/thing-${n}`);
    const cards = urls.map((url, n) => saved(url, to(url, `Thing ${n}`))).join("");
    assert.deepEqual(read(cards), urls.map((url, n) => ({ url, title: `Thing ${n}` })));
  });
}

test("outside links only each keep their own collection", () => {
  const other = { id: "700002", name: "Travel" };
  const cards = [REF, other].map((list, n) => saved(`https://shop.example/${n}`, to(`https://shop.example/${n}`, "t"),
    to(`https://www.facebook.com/saved/?list_id=${list.id}`, list.name))).join("");
  assert.deepEqual(read(cards).map((item) => item.collection), [REF, other]);
});

test("an empty main gives no items", () => {
  assert.deepEqual(collect(documentOf(`<body><div role="main"></div></body>`).querySelector('[role="main"]')), []);
  assert.deepEqual(read(""), []);
});

// one video among other cards (R-25)
const videoIn = (list, id = "11111") =>
  saved(`https://www.facebook.com/watch/?v=${id}`, to(`https://www.facebook.com/watch/?v=${id}`, "A video"),
    ...(list ? [to(`https://www.facebook.com/saved/?list_id=${list.id}`, list.name)] : []));
const linkIn = (list, n) =>
  saved(`https://shop.example/${n}`, to(`https://shop.example/${n}`, `Thing ${n}`),
    ...(list ? [to(`https://www.facebook.com/saved/?list_id=${list.id}`, list.name)] : []));
const TRAVEL = { id: "700002", name: "Travel" };

for (const [where, at] of [["first", 0], ["in the middle", 1], ["last", 2]]) {
  test(`one video ${where} among outside links gives all of them, each with its own collection`, () => {
    const cards = [linkIn(REF, 1), linkIn(REF, 2)];
    cards.splice(at, 0, videoIn(TRAVEL));
    const items = read(cards.join(""));
    assert.equal(items.length, 3);
    assert.deepEqual(items.find((item) => item.id === "11111"), { id: "11111", title: "A video", collection: TRAVEL });
    assert.deepEqual(items.filter((item) => item.url).map((item) => [item.url, item.collection]),
      [["https://shop.example/1", REF], ["https://shop.example/2", REF]]);
  });
}

test("one video beside one outside link gives both, and the unlabelled one gets no collection", () => {
  assert.deepEqual(read(videoIn(null) + linkIn(REF, 1)), [
    { id: "11111", title: "A video" },
    { url: "https://shop.example/1", title: "Thing 1", collection: REF },
  ]);
});

test("a lone video card with a label gives one item", () => {
  assert.deepEqual(read(videoIn(REF)), [{ id: "11111", title: "A video", collection: REF }]);
});

test("moreButton returns null when the menu has no navigation around it, whatever buttons follow", () => {
  const document = documentOf(`<body><div><div><div role="list">${entry("/saved/?list_id=700001", ["Recipes", "Only me"])}</div></div></div>
    <div role="main"><div role="button">Unsave</div><div role="button">More</div></div></body>`);
  assert.equal(moreButton(document, document.querySelector('[role="main"]')), null);
});

// R-35
for (const [at, odd] of ["the video", "the first link", "the last link"].entries()) {
  test(`one video and two links are all read when ${odd} has another class than the other cards`, () => {
    const document = documentOf(page(videoIn(null) + linkIn(null, 1) + linkIn(null, 2)));
    document.querySelector(".list").children[at].className = "unlike";
    assert.equal(collect(document.querySelector('[role="main"]')).length, 3);
  });
}
