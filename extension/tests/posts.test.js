"use strict";

// posts.js: finding the pictures of one saved post, and walking through its photos.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");
const { source, plain } = require("./helpers.js");

const BASE = "https://www.facebook.com/";
const photoLink = (id, set = "pcb.900", inside = '<img alt="">') => `<a href="${BASE}photo/?fbid=${id}&set=${set}&__cft__=x">${inside}</a>`;
const article = (inside, extra = "") => `<div role="article" ${extra}>${inside}</div>`;
const dialog = (inside) => `<div role="dialog">${inside}</div>`;
const main = (inside) => `<div role="main">${inside}</div>`;

/** posts.js in a fake tab: time only moves when the script sleeps. */
function load(html = "", { pathname = "/groups/1/posts/2/", href = BASE + "groups/1/posts/2/", onSleep } = {}) {
  const dom = new JSDOM(`<body>${html}</body>`, { url: BASE });
  const { document } = dom.window;
  const location = { pathname, href };
  const state = { now: 0, delays: [] };
  const context = vm.createContext({
    document, location, URL,
    Date: { now: () => state.now },
    setTimeout: (resolve, ms) => {
      state.now += ms;
      state.delays.push(ms);
      if (state.delays.length > 20000) throw new Error("the script never finished");
      onSleep?.(state, document, location);
      setImmediate(resolve);
    },
  });
  vm.runInContext(source("posts.js"), context);
  return { posts: context.CandyPosts, document, location, state };
}

const ids = (posts, page) => plain(posts.photosIn(page.findPost(page.document))).map((photo) => photo.id);
const found = (html) => {
  const page = load(html);
  const post = page.posts.findPost(page.document);
  return { ...page, post };
};

// findPost
test("findPost takes the post in the box, not the posts behind it", () => {
  const { post } = found(main(article("behind one") + article("behind two")) + dialog(article("the post", 'aria-posinset="1"')));
  assert.equal(post.textContent, "the post");
});

test("findPost takes the topmost of two boxes", () => {
  const { post } = found(dialog(article("lower")) + dialog(article("upper")));
  assert.equal(post.textContent, "upper");
});

test("findPost passes over a box that holds no post", () => {
  const { post } = found(dialog(article("the post")) + dialog("a notice"));
  assert.equal(post.textContent, "the post");
});

test("findPost never takes a comment for the post", () => {
  const { post } = found(dialog(article("a comment", 'aria-label="Comment by A"') + article("the post")));
  assert.equal(post.textContent, "the post");
});

test("findPost takes the only post of a page without a box", () => {
  const { post } = found(main(article("alone" + article("nested share"))));
  assert.match(post.textContent, /^alone/);
});

for (const [name, html] of [["several posts", main(article("a") + article("b"))], ["no post", main("")], ["no main", article("a")]]) {
  test(`findPost answers null for a page with ${name} and no box`, () => {
    assert.equal(found(html).post, null);
  });
}

// photosIn
test("photosIn gives each photo once, with a clean link", () => {
  const { posts, post } = found(dialog(article(photoLink("111111", "gm.5") + photoLink("111111", "gm.5") + photoLink("222222", "a.7"))));
  assert.deepEqual(plain(posts.photosIn(post)), [
    { id: "111111", set: "gm.5", link: BASE + "photo/?fbid=111111&set=gm.5" },
    { id: "222222", set: "a.7", link: BASE + "photo/?fbid=222222&set=a.7" },
  ]);
});

test("photosIn leaves out comments, the posts behind, profile photos and links without a picture", () => {
  const html = main(article(photoLink("999999"))) + dialog(article(
    photoLink("111111")
    + article(photoLink("222222"), 'aria-label="Comment by A"')
    + photoLink("333333", "p.100")
    + photoLink("444444", "pcb.900", "only words")
    + photoLink("12", "pcb.900")
    + `<a href="${BASE}photo/?fbid=abcdefg"><img></a>`));
  const page = load(html);
  assert.deepEqual(ids(page.posts, { findPost: page.posts.findPost, document: page.document }), ["111111"]);
});

test("photosIn drops a set that does not look like one", () => {
  const { posts, post } = found(dialog(article(photoLink("111111", "x%26y%3D<z>"))));
  assert.equal(posts.photosIn(post)[0].link, BASE + "photo/?fbid=111111");
});

// authorOf
const author = (inside) => {
  const { posts, post } = found(dialog(article(inside)));
  return plain(posts.authorOf(post));
};
const named = (html) => `<div data-ad-rendering-role="profile_name">${html}</div>`;

test("authorOf takes the member of a group, not the group named first", () => {
  assert.deepEqual(author(named(`<a href="${BASE}groups/55/">The Group</a>`) + `<a href="${BASE}groups/55/user/4242/?__cft__=x">Ann</a>`),
    { name: "Ann", url: BASE + "4242" });
});

test("authorOf does not take the author of a comment", () => {
  assert.deepEqual(author(article(`<a href="${BASE}groups/55/user/1/">Commenter</a>`, 'aria-label="Comment"')), { name: "", url: "" });
});

for (const [href, url] of [
  [BASE + "some.page?__cft__=x", BASE + "some.page"],
  [BASE + "profile.php?id=1234&x=1", BASE + "1234"],
  [BASE + "profile.php?id=abc", ""],
]) {
  test(`authorOf reads the name of a page post from ${href}`, () => {
    assert.deepEqual(author(named(`<a href="${href}">Bea</a>`)), { name: "Bea", url });
  });
}

test("authorOf cuts a very long name", () => {
  assert.equal(author(named(`<a href="${BASE}x">${"n".repeat(500)}</a>`)).name.length, 200);
});

// readPost
test("readPost answers with the photos and the author", async () => {
  const { posts } = load(dialog(article(photoLink("111111") + named(`<a href="${BASE}bea">Bea</a>`))));
  const result = plain(await posts.readPost());
  assert.equal(result.status, "ok");
  assert.deepEqual(result.photos.map((p) => p.id), ["111111"]);
  assert.deepEqual(result.author, { name: "Bea", url: BASE + "bea" });
});

test("readPost waits for photos that come late", async () => {
  const { posts } = load(dialog(article("words")), {
    onSleep: (state, document) => {
      if (state.now === 2800) document.querySelector('[role="article"]').innerHTML = photoLink("111111");
    },
  });
  assert.equal((await posts.readPost()).photos.length, 1);
});

test("readPost gives a post without photos more than five seconds", async () => {
  const { posts, state } = load(dialog(article("words")));
  const result = await posts.readPost();
  assert.equal(result.status, "ok");
  assert.equal(result.photos.length, 0);
  assert.ok(state.now > 5000 && state.now < 8000, String(state.now));
});

test("readPost says unreadable when no post shows in time", async () => {
  const { posts, state } = load(main(article("a") + article("b")));
  assert.deepEqual(plain(await posts.readPost()), { status: "unreadable" });
  assert.ok(state.now >= 15000);
});

for (const [name, html, options] of [
  ["a sign-in address", dialog(article("x")), { pathname: "/login/" }],
  ["a checkpoint", "", { pathname: "/checkpoint/123" }],
  ["a password field", '<input type="password">', {}],
]) {
  test(`readPost stops at ${name}`, async () => {
    const { posts } = load(html, options);
    assert.deepEqual(plain(await posts.readPost()), { status: "login" });
  });
}

// readPhotos
/** A photo viewer. steps: photo ids, null for a video in between. "next" goes round. */
function viewer(steps, { buttons = 2, stuckAt = -1, blankAt = -1, backTo = 0, lag = 0 } = {}) {
  const url = (id) => `${BASE}photo/?fbid=${id}`;
  let waiting = 0; // sleeps until the picture follows the address
  const onSleep = () => { if (waiting && --waiting === 0) draw(); };
  const page = load('<div data-name="media-viewer-nav-container"></div><div id="stage"></div>', { pathname: "/photo/", href: url(steps[0]), onSleep });
  const { document, location } = page;
  const pressed = [];
  let at = 0;
  const draw = () => {
    const id = steps[at];
    location.href = id ? url(id) : `${BASE}watch/?v=50000${at}`;
    const stage = document.getElementById("stage");
    stage.innerHTML = "";
    if (!id) return;
    const image = document.createElement("img");
    image.setAttribute("data-visualcompletion", "media-vc-image");
    image.src = `https://scontent.xx.fbcdn.net/${id}.jpg`;
    Object.defineProperty(image, "complete", { value: true });
    Object.defineProperty(image, "naturalWidth", { value: at === blankAt ? 0 : 900 });
    stage.append(image);
  };
  for (let n = 0; n < buttons; n += 1) {
    const button = document.createElement("div");
    button.setAttribute("role", "button");
    button.addEventListener("click", () => {
      pressed.push(n);
      if (at === stuckAt) return;
      at = at + 1 < steps.length ? at + 1 : backTo;
      if (!lag) return draw();
      location.href = url(steps[at]);
      waiting = lag;
    });
    document.querySelector('[data-name="media-viewer-nav-container"]').append(button);
  }
  draw();
  return { ...page, pressed };
}
const got = (result) => plain(result).pictures.map((picture) => picture.id);

test("readPhotos without all takes only the photo on show and presses nothing", async () => {
  const page = viewer(["111111", "222222"]);
  assert.deepEqual(plain(await page.posts.readPhotos(false)),
    { status: "ok", pictures: [{ id: "111111", url: "https://scontent.xx.fbcdn.net/111111.jpg" }] });
  assert.deepEqual(page.pressed, []);
});

test("readPhotos walks the whole set with the last button until the first comes back", async () => {
  const page = viewer(["111111", "222222", "333333"]);
  const result = await page.posts.readPhotos(true);
  assert.deepEqual(got(result), ["111111", "222222", "333333"]);
  assert.equal(result.cut, undefined);
  assert.deepEqual(page.pressed, [1, 1, 1]);
  assert.ok(page.state.delays.filter((ms) => ms === 1500).length === 3, "a pause before every press");
});

test("readPhotos passes one video between the photos", async () => {
  const result = await viewer(["111111", null, "333333"]).posts.readPhotos(true);
  assert.deepEqual(got(result), ["111111", "333333"]);
  assert.equal(result.cut, undefined);
});

test("readPhotos passes two videos in a row", async () => {
  const result = await viewer(["111111", null, null, "444444"]).posts.readPhotos(true);
  assert.deepEqual(got(result), ["111111", "444444"]);
});

test("readPhotos takes a single photo without a next button", async () => {
  assert.deepEqual(got(await viewer(["111111"], { buttons: 0 }).posts.readPhotos(true)), ["111111"]);
});

test("readPhotos marks the set as cut when the next button stops working", async () => {
  const result = await viewer(["111111", "222222", "333333"], { stuckAt: 1 }).posts.readPhotos(true);
  assert.deepEqual(got(result), ["111111", "222222"]);
  assert.equal(result.cut, true);
});

test("readPhotos marks the set as cut when a photo never loads", async () => {
  const result = await viewer(["111111", "222222"], { blankAt: 1 }).posts.readPhotos(true);
  assert.deepEqual(got(result), ["111111"]);
  assert.equal(result.cut, true);
});

test("readPhotos stops at two hundred", async () => {
  const many = Array.from({ length: 205 }, (_, n) => String(100000 + n));
  assert.equal(got(await viewer(many).posts.readPhotos(true)).length, 200);
});

test("readPhotos says unreadable when no photo shows", async () => {
  assert.deepEqual(plain(await load("").posts.readPhotos(true)), { status: "unreadable" });
});

test("readPhotos stops at a sign-in page", async () => {
  assert.deepEqual(plain(await load("", { pathname: "/login" }).posts.readPhotos(true)), { status: "login" });
});

// the repeated photo, the slow picture
test("readPhotos stops when a photo other than the first comes round again", async () => {
  const page = viewer(["111111", "222222", "333333"], { backTo: 1 });
  const result = await page.posts.readPhotos(true);
  assert.deepEqual(got(result), ["111111", "222222", "333333"]);
  assert.equal(result.cut, undefined);
  assert.equal(page.pressed.length, 3);
});

test("readPhotos waits for the picture to change after the address did", async () => {
  const result = plain(await viewer(["111111", "222222", "333333"], { lag: 3 }).posts.readPhotos(true));
  assert.deepEqual(result.pictures, ["111111", "222222", "333333"].map((id) => ({ id, url: `https://scontent.xx.fbcdn.net/${id}.jpg` })));
});

// photo links of the other form
test("photosIn reads /photos/<set>/<id>/ links too", () => {
  const link = (path) => `<a href="${BASE}${path}"><img alt=""></a>`;
  const { posts, post } = found(dialog(article(
    link("some.page/photos/a.55/111111/?type=3") + link("some.page/photos/222222/") + link("some.page/photos/pcb.9/333333")
    + link("some.page/photos/p.100/444444/") + link("some.page/photos/") + link("some.page/photos/a.55/abc/"))));
  assert.deepEqual(plain(posts.photosIn(post)), [
    { id: "111111", set: "a.55", link: BASE + "photo/?fbid=111111&set=a.55" },
    { id: "222222", set: "", link: BASE + "photo/?fbid=222222" },
    { id: "333333", set: "pcb.9", link: BASE + "photo/?fbid=333333&set=pcb.9" },
  ]);
});

// what counts as a post
for (const pathname of ["/some.page/posts/pfbid0a", "/groups/1/permalink/2/", "/permalink.php", "/story.php", "/photo/", "/photo.php",
  "/some.page/photos/a.5/111111/", "/some.page/videos/111111/", "/reel/111111"]) {
  test(`readPost reads the post at ${pathname}`, async () => {
    const { posts } = load(dialog(article(photoLink("111111"))), { pathname });
    assert.equal((await posts.readPost()).status, "ok");
  });
}

for (const pathname of ["/", "/groups/1/", "/some.page", "/marketplace/item/1/", "/events/1/"]) {
  test(`readPost says unreadable when Facebook sent us to ${pathname}`, async () => {
    const { posts } = load(dialog(article(photoLink("111111"))), { pathname });
    assert.deepEqual(plain(await posts.readPost()), { status: "unreadable" });
  });
}

// "+12"
for (const [name, inside, more] of [
  ["a +12 link", `<a href="${BASE}photo/?fbid=111111">+12</a>`, true],
  ["a + 3 link", `<a href="${BASE}x">+ 3</a>`, true],
  ["no such link", `<a href="${BASE}x">+12 people</a>`, false],
  ["a +12 in a comment only", article(`<a href="${BASE}x">+12</a>`, 'aria-label="Comment"'), false],
]) {
  test(`readPost says whether more photos are shown than linked: ${name}`, async () => {
    const { posts } = load(dialog(article(photoLink("111111") + inside)));
    assert.equal((await posts.readPost()).more, more);
  });
}
