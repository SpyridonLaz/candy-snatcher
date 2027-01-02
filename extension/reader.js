// Runs inside the Saved page of Facebook or Instagram (insta.js says what is different there). Reads and scrolls. The only things it presses are your collections
// in the menu and the button that shows more of them.
"use strict";

(() => {
  if (globalThis.CandyReader) return;

  const STEP = 3000; // pause between scrolls
  const QUIET_ROUNDS = 6; // rounds without anything new before a list counts as finished
  const QUIET_ROUNDS_MARKED = 3; // the same, once we know Facebook shows its loading mark
  const QUIET_ROUNDS_EMPTY = 7; // the same, for a list that has shown nothing yet: it may just be slow
  const WAIT = 20; // seconds to wait for Facebook after pressing something
  const STALLED_ROUNDS = 30; // rounds with the loading mark but nothing new before we give up on a list
  const LIST = 3000; // how much of the list goes along with every step, to stay below the hub's limits
  const LEFT = "The tab left the Saved page. Run the import again.";
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const site = globalThis.CandyParse?.page || { name: "Facebook", list: '[role="main"]', saved: /^\/saved(\/|$)/ };
  const list = () => document.querySelector(site.list);
  const needsUser = () => site.needsUser ? site.needsUser() :
    /^\/(login|checkpoint|two_step_verification|two_factor|auth_platform|recover|consent|privacy\/consent)/.test(location.pathname) ||
    Boolean(document.querySelector('input[type="password"]'));
  // Facebook changes pages without reloading, so other pages could be read by mistake.
  const onSavedPage = () => site.saved.test(location.pathname);
  // Instagram drops rows that are far away, so its list is read in steps of less than a screen.
  const atEnd = () => !site.small || window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 5;
  const keyOf = (item) => item.id || item.url;
  // Facebook keeps this placeholder at the end of a list for as long as there is more to load.
  const loading = () => Boolean(list()?.querySelector('[data-visualcompletion="loading-state"]'));
  const openList = () => new URLSearchParams(location.search).get("list_id");

  /**
   * Waits until the first items are on the page and their number has settled.
   * "login" means Facebook shows anything else than the Saved page, whatever its address is.
   */
  async function readOnce(limit = 20000) {
    const until = Date.now() + limit;
    let before = -1;
    let elsewhere = 0;
    while (Date.now() < until) {
      elsewhere = onSavedPage() ? 0 : elsewhere + 1;
      if (needsUser() || elsewhere > 3) return { status: "login", items: [] };
      const items = list() && onSavedPage() ? CandyParse.collect(list()) : [];
      if (items.length && items.length === before) return { status: "ok", items };
      before = items.length;
      await sleep(1000);
    }
    return { status: "empty", items: [] };
  }

  function banner(onStop) {
    const host = document.createElement("div");
    const shadow = host.attachShadow({ mode: "closed" });
    const box = document.createElement("div");
    box.style.cssText =
      "position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:2147483647;display:flex;gap:14px;" +
      "align-items:center;padding:12px 16px;border-radius:10px;background:#241a20;color:#fff;" +
      "font:15px/1.4 'Segoe UI',sans-serif;box-shadow:0 6px 24px rgba(0,0,0,.4)";
    const text = document.createElement("span");
    text.setAttribute("role", "status");
    const stop = document.createElement("button");
    stop.textContent = "Stop";
    stop.style.cssText = "font:inherit;padding:6px 14px;border:0;border-radius:7px;background:#ff8fb8;color:#2a0c19;cursor:pointer";
    stop.addEventListener("click", onStop);
    box.append(text, stop);
    shadow.append(box);
    document.body.append(host);
    return { say: (message) => { text.textContent = message; }, remove: () => host.remove() };
  }

  let running = false;
  let stopped = false;

  /** Reads one import: the whole Saved list first, then every collection, because the list leaves some items out. */
  class Import {
    found = new Set();
    named = new Map(); // collections named on the items: id -> name
    unread = []; // names of lists that could not be read to the end
    began = Date.now();
    whole = false; // the full list was read to its end
    read = 0; // collections read to the end
    empty = []; // names of the collections among them without any item
    marked = false; // whether the loading mark was ever seen
    bar = banner(() => { stopped = true; });

    /** Shows a message in the tab, the popup and the hub. */
    async tell(text) {
      this.bar.say(text);
      await chrome.runtime.sendMessage({ type: "import-progress", text }).catch(() => {});
    }

    /** Facebook loads nothing in a hidden tab, so wait until it is shown. */
    async shown(text) {
      if (!document.hidden) return;
      await this.tell(`Import paused. Open the ${site.name} tab to continue.`);
      while (document.hidden && !stopped) await sleep(1000);
      await this.tell(text);
    }

    /** Why the import has to end right now, or "". */
    ended() {
      if (stopped) return "stopped";
      if (needsUser()) return "login";
      return onSavedPage() ? "" : LEFT;
    }

    /** Scrolls the open list to its end. Returns "done", "stalled", or why the whole import has to end. */
    async readList(text, collection) {
      const sent = new Set();
      let quiet = 0;
      let waiting = 0;
      let missing = 0;
      await this.tell(text);
      while (quiet < (!sent.size ? QUIET_ROUNDS_EMPTY : this.marked ? QUIET_ROUNDS_MARKED : QUIET_ROUNDS)) {
        await this.shown(text);
        const end = this.ended();
        if (end) return end;
        if (openList() !== (collection?.id ?? null)) return LEFT;
        // Without the list the rest of the page would be read, with videos that were never saved.
        missing = list() ? 0 : missing + 1;
        if (missing > 3) return "The Saved list disappeared from the page. Run the import again.";
        const fresh = (missing ? [] : CandyParse.collect(list())).filter((item) => !sent.has(keyOf(item))).slice(0, 500);
        if (fresh.length) {
          const items = collection ? fresh.map((item) => ({ ...item, collection: { id: collection.id, name: collection.name } })) : fresh;
          const answer = await chrome.runtime.sendMessage({
            // The list so far, so the hub knows what was saved before what.
            type: "import-items", items, read: {
              at: this.began, list: [...sent, ...fresh.map(keyOf)].slice(-LIST), ...(collection ? { collection: true, whole: this.whole } : {}),
            },
          });
          if (!answer?.ok) return answer?.error || "The hub did not answer.";
          for (const item of fresh) {
            sent.add(keyOf(item));
            this.found.add(keyOf(item));
            if (item.collection) this.named.set(item.collection.id, item.collection.name);
          }
          quiet = 0;
          waiting = 0;
        } else if (loading()) {
          quiet = 0;
          waiting += 1;
          if (waiting >= STALLED_ROUNDS) return "stalled";
        } else if (!missing && atEnd()) {
          quiet += 1;
        }
        this.marked ||= loading();
        this.bar.say(`${text} ${this.found.size} items so far. Keep this tab in view.`);
        if (site.small) window.scrollBy(0, window.innerHeight * 0.9);
        else window.scrollTo(0, document.documentElement.scrollHeight);
        await sleep(STEP);
      }
      if (collection && !sent.size) {
        if (this.named.has(collection.id)) return "stalled"; // an item in the full list says it is not empty
        this.empty.push(`“${collection.name}”`);
      }
      return "done";
    }

    /**
     * Opens a collection and waits until the list before it is gone, or its items would be filed in the wrong one.
     * Returns "open", "missing", "stuck", or why the whole import has to end.
     */
    async open(id, text) {
      await this.shown(text);
      if (this.ended()) return this.ended();
      const link = CandyParse.collections(document, list()).find((entry) => entry.id === id)?.link;
      if (!link) return "missing";
      const before = list()?.querySelector("a[href]");
      link.click();
      for (let tries = 0; tries < WAIT; tries += 1) {
        await sleep(1000);
        await this.shown(text);
        if (this.ended()) return this.ended();
        if (openList() === id && !before?.isConnected) return "open";
      }
      return "stuck";
    }

    /** Presses "See more" until the menu shows every collection. */
    async showAllCollections() {
      const text = "Looking for your collections.";
      const count = () => CandyParse.collections(document, list()).length;
      for (let presses = 0; presses < 20; presses += 1) {
        await this.shown(text);
        if (this.ended()) return;
        const button = CandyParse.moreButton(document, list());
        if (!button) {
          // In a menu we don't recognise, the button may be there without us seeing it.
          const [first] = CandyParse.collections(document, list());
          if (first && !first.link.closest('[role="navigation"]')) break;
          return;
        }
        const before = count();
        button.click();
        for (let tries = 0; tries < WAIT && count() <= before; tries += 1) {
          await sleep(1000);
          await this.shown(text);
          if (this.ended()) return;
        }
        if (count() <= before) break;
        for (let same = 0, last = count(); same < 3; ) { // the rest of the menu may still be drawn
          await sleep(1000);
          same = count() === last ? same + 1 : 0;
          last = count();
        }
      }
      this.unread.push("the rest of your collections");
    }

    async run() {
      this.bar.say("Candy Snatcher is reading your Saved list…");
      const first = await readOnce();
      if (first.status !== "ok") return first.status;
      let outcome = await this.readList("Reading all saved items.");
      if (outcome === "stalled") this.unread.push("the full list");
      else if (outcome !== "done") return outcome;
      else this.whole = this.found.size <= LIST;

      await this.showAllCollections();
      if (this.ended()) return this.ended();
      const collections = CandyParse.collections(document, list()).map(({ id, name }) => ({ id, name }));
      for (const [index, collection] of collections.entries()) {
        const text = `Reading “${collection.name}”, collection ${index + 1} of ${collections.length}.`;
        outcome = await this.open(collection.id, text);
        if (outcome === "open") outcome = await this.readList(text, collection);
        if (outcome === "done") this.read += 1;
        else if (outcome === "stalled" || outcome === "missing") this.unread.push(`“${collection.name}”`);
        else if (outcome === "stuck") {
          // Its list may still arrive later, and would then be filed under the next collection.
          this.unread.push(...collections.slice(index).map(({ name }) => `“${name}”`));
          break;
        } else return outcome;
      }
      for (const { id } of collections) this.named.delete(id);
      for (const name of this.named.values()) this.unread.push(`“${name}”`); // not in the menu, so never opened
      return "done";
    }
  }

  async function importAll() {
    if (running) return;
    const job = new Import();
    running = true;
    stopped = false;
    let outcome;
    try {
      outcome = await job.run();
    } catch (error) {
      outcome = String(error?.message || error);
    } finally {
      running = false;
      job.bar.remove();
    }
    await chrome.runtime
      .sendMessage({ type: "import-done", outcome, found: job.found.size, collections: job.read, empty: job.empty, unread: job.unread })
      .catch(() => {});
  }

  chrome.runtime.onMessage.addListener((message, sender, answer) => {
    if (message?.type === "stop-import") stopped = true;
    if (message?.type === "still-importing") answer(running);
  });

  globalThis.CandyReader = { readOnce, importAll };
})();
