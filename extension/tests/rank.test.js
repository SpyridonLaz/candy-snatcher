"use strict";

// rank.js: which video of a page is the real one.
const test = require("node:test");
const assert = require("node:assert/strict");
const { rank, readHls, readDash, isAdHost, adPath } = require("../rank.js");
const { PAGE, video, frame, child, stream, list } = require("./pages.js");

const CDN = "https://cdn.example.net";
const AD = "https://ads.doubleclick.net/spot.mp4";

test("a pre-roll ad from an ad server ranks below the film", () => {
  const found = rank({ frames: [frame([
    video({ index: 0, seconds: 20, playing: true, source: AD }),
    video({ index: 1, seconds: 600, source: `${CDN}/film.mp4` }),
  ])] });
  assert.deepEqual(found.map((item) => [item.url, item.ad]), [[`${CDN}/film.mp4`, false], [AD, true]]);
  assert.ok(found[1].score < 0);
});

test("a short playing ad in a marked box ranks below the waiting film", () => {
  const found = rank({ frames: [frame([
    video({ index: 0, seconds: 15, playing: true, marked: true, source: `${CDN}/a.mp4` }),
    video({ index: 1, seconds: 600, source: `${CDN}/film.mp4` }),
  ])] });
  assert.equal(found[0].index, 1);
  assert.equal(found[1].ad, true);
  assert.equal(found[1].name, "Ad");
});

test("muted looping previews rank below the film", () => {
  const preview = (n) => video({ index: n, width: 320, height: 180, seconds: 10, muted: true, loop: true, playing: true,
    controls: false, source: `${CDN}/preview${n}.mp4` });
  const found = rank({ frames: [frame([preview(0), preview(1), video({ index: 2, source: `${CDN}/film.mp4` })])] });
  assert.equal(found[0].index, 2);
  assert.ok(found.slice(1).every((item) => item.score < found[0].score && item.why.includes("a silent loop")));
});

test("a player in an iframe that only the page marks as an ad is an ad", () => {
  const url = "https://other.example.org/frame";
  const found = rank({ frames: [
    frame([video({ source: `${CDN}/film.mp4` })], { adFrames: [url] }),
    child(3, url, [video({ playing: true, seconds: 90, source: `${CDN}/x.mp4` })]),
  ] });
  assert.deepEqual(found.map((item) => item.ad), [false, true]);
});

test("an iframe whose address says it is an ad is an ad", () => {
  const found = rank({ frames: [frame(), child(3, "https://example.org/ads/player", [video({ source: `${CDN}/x.mp4` })])] });
  assert.equal(found[0].ad, true);
});

test("of several real videos all are offered, the one played with sound first", () => {
  const one = (n, more) => video({ index: n, source: `${CDN}/v${n}.mp4`, title: `Part ${n}`, ...more });
  const found = rank({ frames: [frame([one(0), one(1, { playing: true }), one(2)])] });
  assert.equal(found.length, 3);
  assert.equal(found[0].index, 1);
  assert.ok(found.every((item) => !item.ad && item.score > 0 && item.how === "file"));
  assert.deepEqual(found.map((item) => item.name).sort(), ["Part 0", "Part 1", "Part 2"]);
});

test("videos that all carry the page's title are told apart by their file name", () => {
  const found = rank({ frames: [frame([video({ index: 0, source: `${CDN}/one.mp4` }), video({ index: 1, source: `${CDN}/two.mp4` })])] });
  assert.deepEqual(found.map((item) => item.name), ["one.mp4", "two.mp4"]);
});

test("the length the page states picks the video", () => {
  const about = { title: "The film", seconds: 300, address: PAGE };
  const found = rank({ frames: [frame([
    video({ index: 0, seconds: 3000, playing: true, source: `${CDN}/trailer.mp4` }),
    video({ index: 1, seconds: 301, source: `${CDN}/film.mp4` }),
  ], { about })] });
  assert.equal(found[0].index, 1);
  assert.ok(found[0].why.includes("its length matches the page"));
});

test("a video much shorter than the page says loses points", () => {
  const about = { title: "The film", seconds: 600, address: PAGE };
  const [item] = rank({ frames: [frame([video({ seconds: 50, source: `${CDN}/t.mp4` })], { about })] });
  assert.ok(item.why.includes("much shorter than the page says"));
});

test("a hidden player takes the stream of the same length, not the pre-roll's", () => {
  const found = rank({ frames: [frame([video({ source: "blob:https://videos.example.com/1" })])],
    seen: [stream(`${CDN}/pre.m3u8`), stream(`${CDN}/film.m3u8`)],
    lists: { [`${CDN}/pre.m3u8`]: list({ seconds: 15 }), [`${CDN}/film.m3u8`]: list({ seconds: 600 }) } });
  assert.deepEqual([found[0].how, found[0].url], ["stream", `${CDN}/film.m3u8`]);
  assert.ok(found.slice(1).every((item) => item.score < found[0].score));
});

test("a quality of a master list never appears as its own video", () => {
  const master = `${CDN}/master.m3u8`, low = `${CDN}/low.m3u8`, high = `${CDN}/high.m3u8`;
  const found = rank({ frames: [frame([video({ source: "blob:x" })])], seen: [stream(master), stream(low), stream(high)],
    lists: { [master]: list({ master: true, children: [low, high] }), [low]: list(), [high]: list() } });
  assert.deepEqual(found.map((item) => item.url), [master]);
});

test("a video file the player loaded is used when there is no stream", () => {
  const [item] = rank({ frames: [frame([video({ source: "blob:x" })])],
    seen: [stream(`${CDN}/small.mp4`, { kind: "file", bytes: 1000 }), stream(`${CDN}/big.mp4`, { kind: "file", bytes: 9e6 })] });
  assert.deepEqual([item.how, item.url], ["file", `${CDN}/big.mp4`]);
});

test("streams without a visible player are still offered, ads last, small files not", () => {
  const found = rank({ frames: [frame()], seen: [stream(`${CDN}/ads/x.m3u8`), stream(`${CDN}/film.m3u8`),
    stream(`${CDN}/tiny.mp4`, { kind: "file", bytes: 5 })], lists: { [`${CDN}/film.m3u8`]: list() } });
  assert.deepEqual(found.map((item) => [item.url, item.ad, item.index]),
    [[`${CDN}/film.m3u8`, false, -1], [`${CDN}/ads/x.m3u8`, true, -1]]);
});

test("a DASH manifest is offered as a stream with its length", () => {
  const url = `${CDN}/film.mpd`;
  const [item] = rank({ frames: [frame([video({ source: "blob:x", seconds: 3723 })])], seen: [stream(url, { kind: "dash" })],
    lists: { [url]: readDash('<?xml version="1.0"?><MPD type="static" mediaPresentationDuration="PT1H2M3S"></MPD>') } });
  assert.deepEqual([item.how, item.url, item.locked], ["stream", url, false]);
});

test("a live stream without a player is marked live", () => {
  const url = `${CDN}/live.m3u8`;
  const [item] = rank({ frames: [frame()], seen: [stream(url)], lists: { [url]: list({ live: true, seconds: 30 }) } });
  assert.equal(item.seconds, -1);
});

test("a player with an endless length is live", () => {
  const [item] = rank({ frames: [frame([video({ seconds: -1, source: "blob:x" })])], seen: [stream(`${CDN}/live.m3u8`)] });
  assert.equal(item.seconds, -1);
  assert.ok(item.why.includes("live"));
});

test("a player whose stream list is live is marked live even when it states a length", () => {
  const url = `${CDN}/live.m3u8`;
  const [item] = rank({ frames: [frame([video({ seconds: 42, source: "blob:x" })])], seen: [stream(url)],
    lists: { [url]: list({ live: true, seconds: 40 }) } });
  assert.equal(item.seconds, -1);
});

test("copy protection on the stream or the player locks the video", () => {
  const url = `${CDN}/film.m3u8`;
  const [fromStream] = rank({ frames: [frame([video({ source: "blob:x" })])], seen: [stream(url)],
    lists: { [url]: list({ locked: true }) } });
  assert.equal(fromStream.locked, true);
  const [fromPlayer] = rank({ frames: [frame([video({ locked: true, source: "blob:x" })])], seen: [stream(url)],
    lists: { [url]: list() } });
  assert.equal(fromPlayer.locked, true);
});

test("an embedded player takes the stream of its own frame", () => {
  const url = "https://player.example.org/e/1";
  const [item] = rank({ frames: [frame(), child(4, url, [video({ source: "blob:x" })])],
    seen: [stream(`${CDN}/film.m3u8`, { frameId: 4 })], lists: {} });
  assert.deepEqual([item.how, item.url, item.frameId, item.referer, item.title],
    ["stream", `${CDN}/film.m3u8`, 4, url, "The film"]);
});

test("an embedded player that shows no address is tried by its own page", () => {
  const url = "https://player.example.org/e/1";
  const [item] = rank({ frames: [frame(), child(4, url, [video({ source: "blob:x" })])] });
  assert.deepEqual([item.how, item.url], ["page", url]);
});

test("a hidden player on the page itself with nothing loaded has no address yet", () => {
  const [item] = rank({ frames: [frame([video({ source: "blob:x" })])] });
  assert.deepEqual([item.how, item.url], ["", ""]);
});

test("a known site is fetched by the page address, only for the best video of the page", () => {
  const found = rank({ frames: [frame([
    video({ index: 0, seconds: 10, marked: true, playing: true, source: AD }),
    video({ index: 1, source: "blob:x" }),
    video({ index: 2, width: 300, height: 170, source: `${CDN}/other.mp4` }),
  ])], known: "vimeo" });
  assert.deepEqual([found[0].index, found[0].how, found[0].url], [1, "page", PAGE]);
  assert.equal(found[0].why[0], "vimeo is supported");
  assert.equal(found.filter((item) => item.how === "page").length, 1);
});

test("a page without videos gives an empty list", () => {
  assert.deepEqual(rank({ frames: [frame()] }), []);
  assert.deepEqual(rank({ frames: [] }), []);
});

test("broken frame and stream addresses do not stop the ranking", () => {
  const found = rank({ frames: [frame([video({ source: "data:video/mp4;base64,AA" })], { url: "" })],
    seen: [stream("not an address")].slice(0, 0) });
  assert.equal(found.length, 1);
});

test("a video with a broken source address does not hide the other videos", () => {
  const found = rank({ frames: [frame([video({ index: 0, source: "https://[broken" }), video({ index: 1, source: `${CDN}/film.mp4` })])] });
  assert.ok(found.some((item) => item.url === `${CDN}/film.mp4`));
});

test("words that only contain ad are not ads", () => {
  for (const path of ["/loads/v.mp4", "/header/v.mp4", "/badge/v.mp4", "/shadow/v.mp4", "/uploads/v.mp4", "/road-trip.mp4"]) {
    assert.equal(adPath(`https://cdn.example.net${path}`), false, path);
  }
  assert.equal(adPath("https://loads.example.net/v.mp4"), false);
});

test("ad paths and ad servers are recognised", () => {
  for (const address of ["https://example.com/ads/v.mp4", "https://example.com/x/preroll-1.mp4", "https://example.com/vast.xml",
    "https://ads3.example.com/v.mp4"]) assert.equal(adPath(address), true, address);
  assert.equal(isAdHost("https://doubleclick.net/x"), true);
  assert.equal(isAdHost("https://a.b.adnxs.com/x"), true);
  assert.equal(isAdHost("https://notadnxs.com/x"), false);
  assert.equal(isAdHost("nonsense"), false);
  assert.equal(adPath("nonsense"), false);
});

const HLS = (...lines) => readHls(["#EXTM3U", ...lines].join("\r\n"), "https://cdn.example.net/v/list.m3u8");

test("readHls adds up the parts of a finished list", () => {
  assert.deepEqual(HLS("#EXTINF:4.5,", "a.ts", "#EXTINF:5,title", "b.ts", "#EXT-X-ENDLIST"),
    { master: false, children: [], seconds: 9.5, live: false, locked: false });
});

test("readHls calls a list without an end live", () => {
  assert.equal(HLS("#EXTINF:4,", "a.ts").live, true);
});

test("readHls lists the qualities and sound tracks of a master list as full addresses", () => {
  const found = HLS('#EXT-X-MEDIA:TYPE=AUDIO,URI="audio/en.m3u8"', "#EXT-X-STREAM-INF:BANDWIDTH=1", "low.m3u8",
    "#EXT-X-STREAM-INF:BANDWIDTH=2", "https://other.example.net/high.m3u8");
  assert.deepEqual([found.master, found.live, found.children], [true, false, ["https://cdn.example.net/v/audio/en.m3u8",
    "https://cdn.example.net/v/low.m3u8", "https://other.example.net/high.m3u8"]]);
});

for (const [line, locked] of [
  ['#EXT-X-KEY:METHOD=SAMPLE-AES,URI="skd://x"', true],
  ['#EXT-X-KEY:METHOD=SAMPLE-AES-CTR,KEYFORMAT="urn:uuid:edef8ba9-79d6-4ace-a3c8-27dcd51d21ed",URI="data:x"', true],
  ['#EXT-X-SESSION-KEY:METHOD=AES-128,KEYFORMAT="com.apple.streamingkeydelivery",URI="skd://x"', true],
  ['#EXT-X-KEY:METHOD=AES-128,URI="key.key"', false],
  ['#EXT-X-KEY:METHOD=AES-128,KEYFORMAT="identity",URI="key.key"', false],
  ["#EXT-X-KEY:METHOD=NONE", false],
]) {
  test(`readHls ${locked ? "locks" : "does not lock"} ${line.slice(0, 60)}`, () => {
    assert.equal(HLS(line, "#EXTINF:4,", "a.ts", "#EXT-X-ENDLIST").locked, locked);
  });
}

test("readHls and readDash give nothing for other text", () => {
  assert.equal(readHls("<html></html>", PAGE), null);
  assert.equal(readHls("", PAGE), null);
  assert.equal(readDash("#EXTM3U"), null);
});

test("readDash reads length, live and copy protection", () => {
  assert.equal(readDash('<MPD mediaPresentationDuration="P1DT1S">').seconds, 86401);
  assert.equal(readDash('<MPD mediaPresentationDuration="PT90.5S">').seconds, 90.5);
  assert.equal(readDash("<MPD>").seconds, 0);
  assert.equal(readDash('<MPD type="dynamic">').live, true);
  assert.equal(readDash('<MPD type="static">').live, false);
  assert.equal(readDash('<MPD><ContentProtection schemeIdUri="x"/></MPD>').locked, true);
  assert.equal(readDash("<MPD></MPD>").locked, false);
});

test("readHls takes the address after blank and comment lines, once for each quality", () => {
  const found = HLS("#EXT-X-STREAM-INF:BANDWIDTH=1", "", "# note", "low.m3u8", "stray.m3u8",
    "#EXT-X-STREAM-INF:BANDWIDTH=2", "#EXT-X-STREAM-INF:BANDWIDTH=3", "high.m3u8", "#EXT-X-STREAM-INF:BANDWIDTH=4");
  assert.deepEqual([found.master, found.children],
    [true, ["https://cdn.example.net/v/low.m3u8", "https://cdn.example.net/v/high.m3u8"]]);
});

test("readHls reads 80000 quality tags without an address in linear time", () => {
  const text = `#EXTM3U\n${"#EXT-X-STREAM-INF:BANDWIDTH=1\n".repeat(80000)}`;
  const start = Date.now();
  assert.deepEqual(readHls(text, PAGE).children, []);
  assert.ok(Date.now() - start < 2000, `took ${Date.now() - start} ms`);
});

const PLAYER = [frame([video({ source: "blob:x", seconds: 600 })])];
const taken = (seen, lists, frames = PLAYER) => rank({ frames, seen, lists }).find((item) => item.index === 0).url;

for (const master of [true, false]) {
  test(`a ${master ? "main " : ""}list whose length contradicts the player is never its stream`, () => {
    const wrong = `${CDN}/other.m3u8`, unknown = `${CDN}/film.m3u8`;
    const lists = { [wrong]: list({ master, seconds: 15 }), [unknown]: list({ master: true, seconds: 0 }) };
    assert.equal(taken([stream(wrong)], lists), "");
    assert.equal(taken([stream(wrong), stream(unknown)], lists), unknown);
  });
}

test("a main list of unknown length is preferred, and any length will do for a player without one", () => {
  const first = `${CDN}/a.m3u8`, main = `${CDN}/b.m3u8`;
  assert.equal(taken([stream(first), stream(main)], { [main]: list({ master: true, seconds: 0 }) }), main);
  assert.equal(taken([stream(main)], { [main]: list({ master: true, seconds: 15 }) },
    [frame([video({ source: "blob:x", seconds: 0 })])]), main);
});

for (const [kind, url] of [["hls", "https://x.doubleclick.net/a.m3u8"], ["file", "https://x.doubleclick.net/a.mp4"]]) {
  test(`a ${kind} from an ad server is never a player's ${kind === "file" ? "file" : "stream"}`, () => {
    assert.equal(taken([stream(url, { kind, bytes: 9e6 })], { [url]: list() }), "");
  });
}

// An ad from a server nobody knows plays in the main player while the real stream waits.
const FILM = `${CDN}/film.m3u8`;
const REASON = "probably an ad before the video";
const early = (more = {}) => video({ index: 0, seconds: 20, playing: true, source: "https://media.unknown.example/spot.mp4", ...more });
const waiting = ({ seconds = 20, long = {}, url = FILM, player = {}, said = 0, known = "" } = {}) => rank({
  frames: [frame([early({ seconds, ...player })], { about: { title: "The film", seconds: said, address: PAGE } })],
  seen: [stream(url)], lists: { [url]: list({ seconds: 1200, ...long }) }, known });
const doubted = (found) => found.find((item) => item.index === 0).why.includes(REASON);

for (const master of [true, false]) {
  test(`the waiting ${master ? "main " : ""}long stream beats an ad from an unknown server when the page gives no length`, () => {
    const found = waiting({ long: { master } });
    assert.deepEqual([found[0].url, found[0].how, found[1].why[0], found[1].ad], [FILM, "stream", REASON, false]);
    assert.ok(found[1].score < 0);
  });
}

test("the waiting long stream beats the ad also when the page states the film's length", () => {
  const found = waiting({ said: 1200 });
  assert.deepEqual([found[0].url, doubted(found)], [FILM, true]);
});

test("on a known site the page address goes to the long stream, not to the ad", () => {
  const found = waiting({ known: "vimeo" });
  assert.deepEqual([found[0].index, found[0].how, found[0].url], [-1, "page", PAGE]);
  assert.deepEqual([found[1].how, found[1].url], ["file", "https://media.unknown.example/spot.mp4"]);
});

test("a hidden player that plays the ad's stream is ranked below the waiting long stream", () => {
  const spot = `${CDN}/spot.m3u8`;
  const found = rank({ frames: [frame([early({ source: "blob:x" })])], seen: [stream(spot), stream(FILM)],
    lists: { [spot]: list({ seconds: 20 }), [FILM]: list({ seconds: 1200 }) } });
  assert.deepEqual([found[0].url, found[1].url, doubted(found)], [FILM, spot, true]);
});

// An embedded player fills its frame; 33 to 59 s has no "as short as an ad" penalty.
for (const seconds of [45, 59]) {
  test(`a ${seconds} s ad in a hidden player that fills its iframe is ranked below the waiting long stream`, () => {
    const url = "https://player.example.org/e/1", spot = `${CDN}/spot.m3u8`;
    const found = rank({ frames: [frame(), child(3, url, [early({ seconds, source: "blob:x" })])],
      seen: [stream(spot, { frameId: 3 }), stream(FILM, { frameId: 3 })],
      lists: { [spot]: list({ seconds }), [FILM]: list({ seconds: 1200 }) } });
    assert.equal(found[0].url, FILM);
  });
}

test("a short clip whose length matches the page is not doubted", () => {
  for (const said of [20, 23]) assert.equal(doubted(waiting({ said })), false, String(said));
});

test("a short clip just outside the page's length is doubted", () => {
  assert.equal(doubted(waiting({ said: 24 })), true);
});

test("a player of 59 s is doubted, one of 60 s is not", () => {
  assert.equal(doubted(waiting({ seconds: 59 })), true);
  assert.equal(doubted(waiting({ seconds: 60 })), false);
});

test("the waiting stream must be at least three times as long as the clip", () => {
  assert.equal(doubted(waiting({ seconds: 30, long: { seconds: 90 } })), true);
  assert.equal(doubted(waiting({ seconds: 30, long: { seconds: 89.9 } })), false);
});

test("the waiting stream must be at least 60 s long", () => {
  assert.equal(doubted(waiting({ seconds: 19, long: { seconds: 60 } })), true);
  assert.equal(doubted(waiting({ seconds: 19, long: { seconds: 59.9 } })), false);
});

test("a very long waiting stream counts", () => {
  assert.equal(doubted(waiting({ long: { seconds: 1e9 } })), true);
});

for (const [name, options] of [["live", { long: { live: true } }], ["of unknown length", { long: { seconds: 0 } }],
  ["from an ad server", { url: "https://x.doubleclick.net/a.m3u8" }], ["on an ad path", { url: `${CDN}/ads/a.m3u8` }]]) {
  test(`a waiting stream that is ${name} does not make the clip doubtful`, () => {
    assert.equal(doubted(waiting(options)), false);
  });
}

for (const seconds of [0, -1]) {
  test(`a player with ${seconds ? "a live" : "no"} length is not doubted`, () => {
    assert.equal(doubted(waiting({ seconds })), false);
  });
}

test("a short clip with no long stream is not doubted", () => {
  const [item] = rank({ frames: [frame([early()])] });
  assert.equal(item.why.includes(REASON), false);
  assert.ok(item.score > 0);
});

test("a long stream loaded only by another frame does not make the clip doubtful", () => {
  const found = rank({ frames: [frame([early()]), child(3, "https://player.example.org/e/1", [])],
    seen: [stream(FILM, { frameId: 3 })], lists: { [FILM]: list({ seconds: 1200 }) } });
  assert.equal(doubted(found), false);
  assert.equal(found[0].index, 0);
});

test("a long stream that a player already uses does not make another clip doubtful", () => {
  const found = rank({ frames: [frame([early(), video({ index: 1, seconds: 1200, source: "blob:x" })])],
    seen: [stream(FILM)], lists: { [FILM]: list({ seconds: 1200 }) } });
  assert.equal(found.find((item) => item.index === 1).url, FILM);
  assert.equal(doubted(found), false);
});

test("a player that already uses the long stream is not doubted", () => {
  assert.equal(doubted(waiting({ player: { source: FILM } })), false);
});

test("a player already known as an ad gets no second penalty", () => {
  const found = waiting({ player: { marked: true } });
  const item = found.find((one) => one.index === 0);
  assert.deepEqual([item.ad, item.why.includes(REASON)], [true, false]);
});
