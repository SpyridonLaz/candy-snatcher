"use strict";

// finder.js: what it reads from a page. jsdom draws nothing, so sizes and player state are set by hand.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");
const { source, plain } = require("./helpers.js");

const PAGE = "https://videos.example.com/watch?v=7";

function run(html, { url = PAGE, state = {}, shadow } = {}) {
  const { window } = new JSDOM(html, { url });
  const { document } = window;
  if (shadow) document.querySelector("#host").attachShadow({ mode: "open" }).innerHTML = shadow;
  const videos = [...document.querySelectorAll("video"), ...(document.querySelector("#host")?.shadowRoot?.querySelectorAll("video") || [])];
  videos.forEach((video, n) => {
    const given = { box: [0, 0, 640, 360], duration: 60, currentSrc: "", ...(state[n] || {}) };
    const [left, top, width, height] = given.box;
    video.getBoundingClientRect = () => ({ left, top, width, height, right: left + width, bottom: top + height });
    for (const [name, value] of Object.entries(given)) if (name !== "box") Object.defineProperty(video, name, { value, configurable: true });
  });
  const context = vm.createContext({ document, location: window.location, innerWidth: 1280, innerHeight: 800, URL });
  context.window = vm.runInContext("globalThis", context);
  context.window.top = context.window;
  return plain(vm.runInContext(source("finder.js"), context));
}

const ld = (value) => `<script type="application/ld+json">${JSON.stringify(value)}</script>`;
const one = { "@type": "VideoObject", name: "The  film\n", duration: "PT1H2M3S" };

test("one described video gives the page's title and length", () => {
  const { about } = run(`<title>Site</title>${ld({ "@graph": [{ "@type": "WebPage" }, one] })}`);
  assert.deepEqual([about.title, about.seconds], ["The film", 3723]);
});

test("a list of described videos is not taken as the page's own", () => {
  const { about } = run(`<title>Site</title>${ld([one, { ...one, name: "Another" }])}`);
  assert.deepEqual([about.title, about.seconds], ["Site", 0]);
});

test("og tags give title and length, and broken JSON-LD is passed over", () => {
  const { about } = run('<title>Site</title><meta property="og:title" content="Og title"><meta property="og:video:duration" content="95">' +
    '<script type="application/ld+json">{broken</script>');
  assert.deepEqual([about.title, about.seconds], ["Og title", 95]);
});

for (const [canonical, url, address] of [
  ["https://videos.example.com/watch?v=7&lang=en", PAGE, "https://videos.example.com/watch?v=7&lang=en"],
  ["https://videos.example.com/film-7", "https://videos.example.com/x#t=3", "https://videos.example.com/x"],
  ["https://videos.example.com/watch?v=OLD", "https://videos.example.com/watch?v=NEW", "https://videos.example.com/watch?v=NEW"],
  ["https://videos.example.com/watch?v=7&v=8", PAGE, PAGE],
  ["https://videos.example.com/watch/?v=7", PAGE, PAGE],
  ["http://videos.example.com:81/watch?v=7", PAGE, PAGE],
  ["https://videos.example.com/x", "https://videos.example.com/x#t=3", "https://videos.example.com/x"],
  ["https://videos.example.com/x?id=9", "https://videos.example.com/x", "https://videos.example.com/x?id=9"],
  ["https://videos.example.com/watch", PAGE, PAGE],
  ["https://elsewhere.example.org/watch?v=7", PAGE, PAGE],
  ["http://[broken", `${PAGE}#t=3`, PAGE],
]) {
  test(`the page's address with canonical ${canonical} is ${address}`, () => {
    assert.equal(run(`<link rel="canonical" href="${canonical}">`, { url }).about.address, address);
  });
}

test("a video's state is reported", () => {
  const { videos, top, url } = run('<video controls loop poster="https://videos.example.com/p.jpg"></video>', {
    url: `${PAGE}#x`,
    state: { 0: { duration: 90, currentSrc: "https://cdn.example.net/a.mp4", paused: false, ended: false, readyState: 4,
      currentTime: 12, videoWidth: 1920, videoHeight: 1080 } },
  });
  assert.equal(top, true);
  assert.equal(url, PAGE);
  assert.deepEqual(videos, [{ index: 0, width: 640, height: 360, visible: true, pixelWidth: 1920, pixelHeight: 1080, seconds: 90,
    position: 12, playing: true, muted: false, loop: true, controls: true, source: "https://cdn.example.net/a.mp4",
    poster: "https://videos.example.com/p.jpg", locked: false, marked: false, title: "" }]);
});

test("endless, unknown, silent, locked and off-screen players are reported as such", () => {
  const { videos } = run("<video></video><video></video>", {
    state: {
      0: { duration: Infinity, volume: 0, mediaKeys: {} },
      1: { duration: NaN, box: [0, 5000, 640, 360] },
    },
  });
  assert.deepEqual(videos.map((v) => [v.seconds, v.muted, v.locked, v.visible]), [[-1, true, true, true], [0, false, false, false]]);
});

test("videos inside open shadow roots are found", () => {
  const { videos } = run('<div id="host"></div>', { shadow: "<video></video>" });
  assert.equal(videos.length, 1);
});

for (const box of ['class="ad"', 'id="ads-top"', 'class="player preroll"', 'class="video_ad"', 'aria-label="Advertisement"', 'class="sponsored"']) {
  test(`a video in a box with ${box} is marked`, () => {
    assert.equal(run(`<div ${box}><p><video></video></p></div>`).videos[0].marked, true);
  });
}

test("a box marked outside the shadow root counts", () => {
  assert.equal(run('<div class="ad"><div id="host"></div></div>', { shadow: "<div><video></video></div>" }).videos[0].marked, true);
});

test("boxes called loads, header, badge or shadow are not ads", () => {
  const { videos } = run('<div id="loads" class="header badge"><div class="shadow uploads download-area"><video></video></div></div>');
  assert.equal(videos[0].marked, false);
});

test("only frames marked as ads are listed, without their fragment", () => {
  const { adFrames } = run('<div class="banner"><iframe src="https://x.example.org/b#1"></iframe></div>' +
    '<iframe src="https://player.example.org/e/1"></iframe><iframe class="ads" src="/inside"></iframe>');
  assert.deepEqual(adFrames, ["https://x.example.org/b", "https://videos.example.com/inside"]);
});

test("several videos get the title of the nearest heading, else their own", () => {
  const { videos } = run('<div><div><h2>First</h2><video></video></div></div><main><div><div><div><div><div><video title="Second"></video></div></div></div></div></div></main>');
  assert.deepEqual(videos.map((v) => v.title), ["First", "Second"]);
});

test("an empty little placeholder is left out, and a page without videos gives none", () => {
  assert.deepEqual(run("<video></video>", { state: { 0: { duration: NaN, box: [0, 0, 100, 50] } } }).videos, []);
  assert.deepEqual(run("<p>nothing</p>").videos, []);
});

test("a player with a broken address on the page does not break the ranking", () => {
  const { rank } = require("../rank.js");
  const page = run('<video src="https://[broken"></video>');
  assert.doesNotThrow(() => rank({ frames: [{ ...page, frameId: 0 }] }));
});
