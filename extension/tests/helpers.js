"use strict";

const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { JSDOM } = require("jsdom");

const source = (name) => fs.readFileSync(path.join(__dirname, "..", name), "utf8");
const tick = () => new Promise((resolve) => setImmediate(resolve));

/** Objects made inside a vm context have other prototypes; compare them as plain data. */
const plain = (value) => JSON.parse(JSON.stringify(value));

/** A card of the Saved page, shaped like the real one. */
function videoCard(id, title = `Video ${id}`, poster = "Poster Name") {
  return `<div class="card"><div>
    <a href="https://www.facebook.com/watch/?ref=saved&v=${id}"><img alt=""></a>
    <a href="https://www.facebook.com/watch/?ref=saved&v=${id}"><span>${title}</span></a>
    <a href="https://www.facebook.com/profile.php?id=100000001">${poster}</a>
    <a href="https://www.facebook.com/reel/${id}/">Saved from ${poster}'s long post about many things</a>
    <a href="https://www.facebook.com/stories/100000001/UzpfSVNDOjE=/?view_single">story</a>
  </div></div>`;
}

const postCard = (href, title) =>
  `<div class="card"><div><a href="https://www.facebook.com/profile.php?id=5">Someone</a><a href="${href}">${title}</a></div></div>`;

function page(cards, menu = "") {
  return `<body><nav>${menu}</nav><div role="main"><div class="list">${cards}</div></div></body>`;
}

/** reader.js in a fake tab: time only moves when the script sleeps. */
function loadReader({ html = page(""), pathname = "/saved", search = "", collect, collections, moreButton, parse, onSleep, send,
  sleepLimit = 500 } = {}) {
  const dom = new JSDOM(html);
  const { document } = dom.window;
  const state = { now: 0, delays: [], scrolledAt: [], sleeps: 0, hidden: false, sent: [], scrolls: 0, listeners: [], shadow: null };
  Object.defineProperty(document, "hidden", { get: () => state.hidden });
  const attach = dom.window.Element.prototype.attachShadow;
  dom.window.Element.prototype.attachShadow = function (options) {
    state.shadow = attach.call(this, options);
    return state.shadow;
  };
  const location = { pathname, search };
  const chrome = {
    runtime: {
      onMessage: { addListener: (listener) => state.listeners.push(listener) },
      sendMessage: async (message) => {
        state.sent.push(plain(message));
        return send ? send(message, state) : { ok: true };
      },
    },
  };
  const context = vm.createContext({
    document,
    location,
    chrome,
    URL,
    URLSearchParams,
    window: { scrollTo: () => { state.scrolls += 1; state.scrolledAt.push(state.now); } },
    Date: { now: () => state.now },
    setTimeout: (resolve, ms) => {
      state.now += ms;
      state.delays.push(ms);
      state.sleeps += 1;
      if (state.sleeps > sleepLimit) throw new Error("the reader never finished");
      onSleep?.(state, location);
      setImmediate(resolve);
    },
    ...(parse ? {} : {
      CandyParse: {
        collect: (root) => (collect ? collect(state, root) : []),
        collections: () => (collections ? collections(state) : []),
        moreButton: () => (moreButton ? moreButton(state) : null),
      },
    }),
  });
  if (parse) vm.runInContext(source(parse === true ? "parse.js" : parse), context); // a real parser, for a fake Saved page
  vm.runInContext(source("reader.js"), context);
  const message = (body) => {
    let reply;
    state.listeners.forEach((listener) => listener(body, {}, (value) => { reply = value; }));
    return reply;
  };
  return { context, document, location, state, message, reader: context.CandyReader };
}

const event = () => {
  const listeners = [];
  return { listeners, addListener: (listener) => listeners.push(listener) };
};

function area(data) {
  return {
    data,
    async get(keys) {
      await tick();
      return Object.fromEntries([keys].flat().filter((key) => key in data).map((key) => [key, data[key]]));
    },
    async set(values) { await tick(); Object.assign(data, values); },
    async remove(key) { await tick(); delete data[key]; },
  };
}

const ITEMS = [{ id: "11111", title: "a" }];

/** background.js with a fake chrome and a fake hub. */
function loadBackground({ local = { token: "tok" }, session = {}, pages, hub = {}, down = false, tabUrl,
  may = true, cookiesAllowed = true, cookies = [], frames = [], activeTab, web = {}, userAgent = "Mozilla/5.0 Chrome/140", brave } = {}) {
  const calls = { created: [], removed: [], updated: [], requests: [], notifications: [], messages: [], injected: [], alarms: [],
    menus: [], cookieAsks: [], pages: [], sockets: [], reloads: 0, outlines: [] };
  const access = { may, cookiesAllowed };
  const results = pages ? [...pages] : [{ status: "ok", items: ITEMS }];
  let nextTab = 1;
  const gone = new Set(); // tabs the user closed
  const needTab = (id) => { if (gone.has(id)) throw new Error(`No tab with id: ${id}.`); };
  const alarms = new Map();
  const options = { stillImporting: false };
  const chrome = {
    storage: { local: area({ ...local }), session: area({ ...session }) },
    tabs: {
      onRemoved: event(),
      onUpdated: event(),
      query: async () => (activeTab ? [activeTab] : []),
      create: async (properties) => {
        await tick();
        calls.created.push(plain(properties));
        return { id: nextTab++ };
      },
      get: async (id) => { needTab(id); return { id, status: "complete", url: tabUrl || "https://www.facebook.com/saved" }; },
      remove: async (id) => { needTab(id); calls.removed.push(id); },
      update: async (id, properties) => { needTab(id); calls.updated.push([id, plain(properties)]); },
      sendMessage: async (id, message) => {
        needTab(id);
        calls.messages.push([id, plain(message)]);
        return message.type === "still-importing" ? options.stillImporting : undefined;
      },
    },
    scripting: {
      executeScript: async ({ target, files, func, args }) => {
        needTab(target.tabId);
        if (files?.includes("finder.js")) return frames.map(({ frameId = 0, ...result }) => ({ frameId, result }));
        if (args) { calls.outlines.push({ target: plain(target), args: plain(args) }); return []; }
        if (files) { calls.injected.push(plain(files)); return []; }
        if (String(func).includes("importAll")) return [{}];
        return [{ result: results.length > 1 ? results.shift() : results[0] }];
      },
    },
    notifications: { create: (id, details) => calls.notifications.push(details ? [id, plain(details)] : [undefined, plain(id)]) },
    alarms: {
      onAlarm: event(),
      get: async (name) => alarms.get(name),
      create: async (name, info) => { calls.alarms.push([name, plain(info)]); alarms.set(name, info); },
    },
    runtime: {
      id: "me", onMessage: event(), onInstalled: event(), onStartup: event(),
      getManifest: () => JSON.parse(source("manifest.json")),
      reload: () => { calls.reloads += 1; },
    },
    webRequest: { onResponseStarted: event(), onBeforeRequest: event() },
    permissions: { contains: async (wanted) => (wanted.permissions?.includes("cookies") ? access.cookiesAllowed : access.may) },
    cookies: { getAll: async (query) => { calls.cookieAsks.push(plain(query)); return cookies; } },
    contextMenus: { create: (item) => calls.menus.push(plain(item)), onClicked: event() },
  };
  class FakeSocket {
    static CONNECTING = 0;
    static OPEN = 1;
    static CLOSED = 3;
    constructor(url) { this.url = url; this.readyState = 0; this.sent = []; calls.sockets.push(this); }
    send(data) { this.sent.push(JSON.parse(data)); }
    open() { this.readyState = 1; this.onopen(); }
    receive(data) { this.onmessage({ data: typeof data === "string" ? data : JSON.stringify(data) }); }
    close() { this.readyState = 3; this.onclose(); }
  }
  const intervals = new Map();
  const fetch = async (url, init) => {
    if (!url.startsWith("http://127.0.0.1:8765/")) { // a playlist, read with the page's rights
      calls.pages.push({ url, credentials: init.credentials });
      await tick();
      if (!(url in web)) throw new TypeError("fetch failed");
      return { status: 200, ok: true, text: async () => web[url] };
    }
    const route = new URL(url).pathname;
    calls.requests.push({ route, method: init.method, headers: init.headers, body: init.body && JSON.parse(init.body), url,
      credentials: init.credentials, signal: init.signal });
    await tick();
    if (down) throw new TypeError("fetch failed");
    const [status, body] = hub[route] || [200, {
      "/ext/ping": { counts: { done: 0 } },
      "/ext/items": { added: 1, known: 0, unsupported: 0, ignored: 0 },
      "/ext/pair": { token: "new-token" },
    }[route] || { ok: true }];
    return { status, ok: status < 300, json: async () => body };
  };
  const context = vm.createContext({
    chrome, fetch, URL,
    WebSocket: FakeSocket,
    navigator: { userAgent, ...(brave ? { brave: {} } : {}) },
    setInterval: (run, ms) => { const id = intervals.size + 1; intervals.set(id, { run, ms }); return id; },
    clearInterval: (id) => { intervals.delete(id); },
    importScripts: (...names) => names.forEach((name) => vm.runInContext(source(name), context)),
    AbortSignal: { timeout: (ms) => ({ timeoutMs: ms }) },
    setTimeout: (resolve) => setImmediate(resolve),
  });
  vm.runInContext(source("background.js"), context);

  const settle = async () => { for (let i = 0; i < 200; i += 1) await tick(); };
  const send = (message, sender = { id: "me" }) =>
    new Promise((resolve) => {
      const later = chrome.runtime.onMessage.listeners[0](message, sender, (value) => resolve(plain(value)));
      if (!later) resolve(undefined);
    });
  const reports = () => calls.requests.filter((r) => r.route === "/ext/report").map((r) => r.body);
  const posted = () => calls.requests.filter((r) => r.route === "/ext/items").map((r) => r.body);
  const closeTab = (id) => { gone.add(id); };
  return { context, chrome, calls, options, access, intervals, settle, send, reports, posted, closeTab,
    local: chrome.storage.local.data, session: chrome.storage.session.data };
}

/**
 * How many times longer `run(large)` takes than `run(small)`. The best of several alternating runs,
 * so a busy PC slows both or is left out.
 */
function growth(run, small, large, rounds = 3) {
  const best = [Infinity, Infinity];
  for (let round = 0; round < rounds; round += 1) {
    [small, large].forEach((input, n) => {
      const start = process.hrtime.bigint();
      run(input);
      best[n] = Math.min(best[n], Number(process.hrtime.bigint() - start));
    });
  }
  return best[1] / best[0];
}

module.exports = { growth, loadReader, loadBackground, videoCard, postCard, page, source, plain, tick, ITEMS };
