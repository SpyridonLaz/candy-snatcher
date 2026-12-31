"use strict";

// The popup's part about the video on this page: find, permission, snatch and login rows.
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");
const { source, tick, plain } = require("./helpers.js");

const state = { paired: true, busy: false, starting: false, importing: false, imported: false, blocked: false };
const item = (more = {}) => ({ title: "Film", name: "film.mp4", seconds: 3723, height: 720, ad: false, locked: false,
  how: "file", url: "https://cdn.example.net/film.mp4", index: 0, frameId: 0, score: 60, why: ["long"], ...more });
const found = (more = {}) => ({ may: true, web: true, site: "example.com", login: false, tabId: 5, items: [item()], ...more });

const settle = async () => { for (let n = 0; n < 10; n += 1) await tick(); };

async function open({ status = state, find = found(), answers = {}, allow = true } = {}) {
  const dom = new JSDOM(source("popup.html"));
  const sent = [];
  const asked = [];
  const data = { status, find };
  const chrome = {
    runtime: { sendMessage: async (message) => {
      sent.push(plain(message));
      return answers[message.type] || { ok: true, data: data[message.type] };
    } },
    permissions: { request: async (wanted) => { asked.push(plain(wanted)); return allow; } },
  };
  let poll;
  const context = vm.createContext({ document: dom.window.document, chrome, setInterval: (run) => { poll = run; return 1; } });
  vm.runInContext(source("popup.js"), context);
  await settle();
  const $ = (id) => dom.window.document.getElementById(id);
  const press = async (element) => { element.click(); await settle(); };
  const types = (type) => sent.filter((message) => message.type === type);
  return { $, sent, asked, press, types, poll: async () => { poll(); await settle(); }, window: dom.window };
}

test("the best video is shown with its length and size, the others folded away", async () => {
  const { $ } = await open({ find: found({ items: [item(), item({ name: "other.mp4", index: 1, seconds: 0, height: 0 })] }) });
  assert.equal($("best").children.length, 1);
  assert.match($("best").textContent, /Film.*1:02:03, 720p/);
  assert.equal($("others").hidden, false);
  assert.match($("others").querySelector("summary").textContent, /\(1\)/);
  assert.match($("rest").textContent, /other\.mp4/);
  assert.equal($("looking").hidden, true);
  assert.equal($("again").hidden, false);
});

test("the page is looked at once, not at every poll", async () => {
  const popup = await open();
  await popup.poll();
  await popup.poll();
  assert.equal(popup.types("find").length, 1);
});

test("an unpaired browser looks at nothing", async () => {
  const popup = await open({ status: { ...state, paired: false } });
  assert.equal(popup.$("page").hidden, true);
  assert.equal(popup.types("find").length, 0);
});

for (const [name, items] of [["no videos", []], ["only an ad", [item({ ad: true, score: -40 })]]]) {
  test(`with ${name} no video is put forward`, async () => {
    const { $ } = await open({ find: found({ items }) });
    assert.equal($("best").children.length, 0);
    assert.match($("looking").textContent, /No video found yet/);
    assert.equal($("others").hidden, !items.length);
  });
}

test("videos that cannot be snatched say why and cannot be pressed", async () => {
  const items = [item({ locked: true, score: 90 }), item({ seconds: -1 }), item({ how: "", url: "" })];
  const { $ } = await open({ find: found({ items }) });
  const buttons = [...$("page").querySelectorAll(".video button")];
  assert.deepEqual(buttons.map((button) => button.disabled), [true, true, true]);
  assert.match($("best").textContent, /copy-protected/);
  assert.match($("rest").textContent, /live/);
  assert.match($("rest").textContent, /play it first/);
});

test("Snatch sends that video and shows the answer", async () => {
  const popup = await open({ answers: { snatch: { ok: true, data: "Snatched: Film (1:00)" } } });
  const button = popup.$("best").querySelector("button");
  await popup.press(button);
  assert.equal(popup.types("snatch")[0].item.url, "https://cdn.example.net/film.mp4");
  assert.deepEqual([button.textContent, button.disabled], ["Snatched", true]);
});

test("a refused snatch shows the reason and can be tried again", async () => {
  const popup = await open({ answers: { snatch: { ok: false, error: "No." } } });
  const button = popup.$("best").querySelector("button");
  await popup.press(button);
  assert.deepEqual([popup.$("problem").textContent, button.textContent, button.disabled], ["No.", "Snatch", false]);
});

test("pointing at a video outlines it on the page and leaving removes it", async () => {
  const popup = await open();
  const card = popup.$("best").firstElementChild;
  card.dispatchEvent(new popup.window.Event("mouseenter"));
  card.dispatchEvent(new popup.window.Event("mouseleave"));
  await settle();
  assert.deepEqual(popup.types("outline").map((m) => [m.tabId, Boolean(m.item)]), [[5, true], [5, false]]);
});

test("without the permission it asks for it, and looks again once allowed", async () => {
  const popup = await open({ find: found({ may: false, items: [] }) });
  assert.equal(popup.$("permit").hidden, false);
  assert.equal(popup.$("login-row").hidden, true);
  await popup.press(popup.$("allow"));
  assert.deepEqual(popup.asked, [{ origins: ["http://*/*", "https://*/*"] }]);
  assert.equal(popup.types("find").length, 2);
});

test("a refused permission looks no further", async () => {
  const popup = await open({ find: found({ may: false, items: [] }), allow: false });
  await popup.press(popup.$("allow"));
  assert.equal(popup.types("find").length, 1);
});

test("a page that is not a web page offers nothing", async () => {
  const { $ } = await open({ find: found({ web: false, site: "", items: [] }) });
  assert.deepEqual([$("permit").hidden, $("login-row").hidden, $("again").hidden], [true, true, true]);
  assert.match($("looking").textContent, /Open a page with a video/);
});

test("a failed look shows the reason", async () => {
  const { $ } = await open({ answers: { find: { ok: false, error: "There is nothing to snatch on this page." } } });
  assert.equal($("looking").textContent, "There is nothing to snatch on this page.");
});

test("Look again looks again", async () => {
  const popup = await open();
  await popup.press(popup.$("again"));
  assert.equal(popup.types("find").length, 2);
  assert.equal(popup.$("best").children.length, 1);
});

test("turning the login on asks for cookies and remembers it for this site", async () => {
  const popup = await open();
  assert.equal(popup.$("login-name").textContent, "Use my login for example.com");
  await popup.press(popup.$("login"));
  assert.deepEqual(popup.asked, [{ permissions: ["cookies"] }]);
  assert.deepEqual(popup.types("login"), [{ type: "login", site: "example.com", wanted: true }]);
});

test("turning it off asks for nothing", async () => {
  const popup = await open({ find: found({ login: true }) });
  assert.equal(popup.$("login").checked, true);
  await popup.press(popup.$("login"));
  assert.deepEqual(popup.asked, []);
  assert.equal(popup.types("login")[0].wanted, false);
});

test("a refused cookie permission leaves the login off", async () => {
  const popup = await open({ allow: false });
  await popup.press(popup.$("login"));
  assert.equal(popup.$("login").checked, false);
  assert.equal(popup.types("login").length, 0);
  assert.equal(popup.$("problem").hidden, false);
});
