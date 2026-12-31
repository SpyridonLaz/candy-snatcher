"use strict";

// A made-up Saved page shaped like the real one: a menu of collections, a list that loads on scrolling,
// and clicks that change the address at once while the old list stays for a moment. Read by the real parse.js.

const { loadReader, videoCard } = require("./helpers.js");

const PER_LOAD = 10;
const range = (from, count) => Array.from({ length: count }, (_, n) => String(from + n));

const label = (ref) => `<a href="https://www.facebook.com/saved/?list_id=${ref.id}"><span>${ref.name}</span></a>`;

/** A video card, naming its collection when `ref` is given. */
function card(id, ref) {
  const html = videoCard(id);
  return ref ? html.replace(/<\/div><\/div>\s*$/, `${label(ref)}</div></div>`) : html;
}

const menuEntry = ({ id, name, letter }) =>
  `<div role="listitem"><a href="/saved/?list_id=${id}&referrer=SAVE_DASHBOARD_NAVIGATION_PANEL">` +
  `<div>${letter ? `<span>${letter}</span>` : ""}<span>${name}</span><span>Only me</span></div></a></div>`;

const button = (text) => `<div><div role="button" tabindex="0"><span>${text}</span></div></div>`;

/**
 * all: ids of the All list, or {id, ref} for cards naming a collection.
 * collections: [{id, name, items, swapAfter, stallAt, loadDelay, dead}]
 *   swapAfter: ms the old list stays after a click (800); Infinity = never replaced
 *   stallAt: after this many cards nothing more loads, though the loading mark stays
 *   loadDelay: scrolls needed for each further load
 *   dead: clicking does nothing, not even the address changes
 * moreStep: how many collections each "See more" press adds (all by default).
 * moreDelay: ms until the menu answers the press; Infinity = never
 * moreTrickle: ms between the first added collection and the rest; "See more" is gone after the first
 */
function fakeSaved({ all = range(10000, 3), collections = [], allStallAt, allLoadDelay, moreStep, moreDelay = 0, moreTrickle, hooks = {}, ...options } = {}) {
  const lists = new Map([[null, { items: all, stallAt: allStallAt, loadDelay: allLoadDelay }]]);
  for (const entry of collections) lists.set(entry.id, { items: [], ...entry });
  const fake = { clicks: [], createPresses: 0, morePresses: 0, visible: Math.min(5, collections.length), pending: [] };
  let open = null;
  let shown = 0;
  let waited = 0;

  const tab = loadReader({
    ...options,
    parse: true,
    sleepLimit: options.sleepLimit || 3000,
    html: `<body><div role="navigation"><div><div role="list"></div></div></div><div role="main"><div class="list"></div></div></body>`,
    onSleep: (state, location) => {
      for (const job of fake.pending.splice(0)) {
        if (job.at <= state.now) job.run();
        else fake.pending.push(job);
      }
      hooks.onSleep?.(state, location, fake);
    },
  });
  const { document, state, location } = tab;
  const find = (selector) => document.querySelector(selector);
  const listBox = find('[role="list"]');
  const wrapper = listBox.parentElement;

  function drawMenu() {
    listBox.innerHTML = collections.slice(0, fake.visible).map(menuEntry).join("");
    while (wrapper.nextElementSibling) wrapper.nextElementSibling.remove();
    wrapper.insertAdjacentHTML("afterend",
      (collections.length > fake.visible ? button("See more") : "") + button("Create new collection"));
  }

  function loadMore() {
    const main = find('[role="main"]');
    if (!main) return;
    const current = lists.get(open);
    const box = main.querySelector(".list");
    const end = Math.min(shown + PER_LOAD, current.items.length, current.stallAt ?? Infinity);
    const html = current.items.slice(shown, end)
      .map((item) => (typeof item === "string" ? card(item) : card(item.id, item.ref))).join("");
    box.insertAdjacentHTML("beforeend", html);
    shown = end;
    waited = 0;
    main.querySelector('[data-visualcompletion="loading-state"]')?.remove();
    if (shown < current.items.length) main.insertAdjacentHTML("beforeend", '<div data-visualcompletion="loading-state"></div>');
  }

  function show(id) {
    open = id;
    shown = 0;
    const main = find('[role="main"]');
    main.innerHTML = '<div class="list"></div>';
    loadMore();
  }

  document.body.addEventListener("click", (event) => {
    const link = event.target.closest('[role="list"] a');
    const pressed = event.target.closest('[role="button"]');
    if (link) {
      event.preventDefault();
      const id = new URL(link.href, "https://www.facebook.com").searchParams.get("list_id");
      fake.clicks.push({ id, at: state.now, hidden: state.hidden });
      const target = lists.get(id);
      if (!target.dead) {
        location.search = `?list_id=${id}&referrer=SAVE_DASHBOARD_NAVIGATION_PANEL`;
        const after = target.swapAfter ?? 800;
        if (after !== Infinity) fake.pending.push({ at: state.now + after, run: () => show(id) });
      }
      hooks.onClick?.(state, location, fake, id);
    } else if (pressed?.textContent === "See more") {
      fake.morePresses += 1;
      const target = Math.min(collections.length, fake.visible + (moreStep || collections.length));
      const grow = () => {
        if (!moreTrickle) {
          fake.visible = target;
          return drawMenu();
        }
        fake.visible += 1;
        drawMenu();
        wrapper.nextElementSibling.textContent === "See more" && wrapper.nextElementSibling.remove();
        fake.pending.push({ at: state.now + moreTrickle, run: () => { fake.visible = target; drawMenu(); } });
      };
      if (!moreDelay) grow();
      else if (moreDelay !== Infinity) fake.pending.push({ at: state.now + moreDelay, run: grow });
      hooks.onMore?.(state, location, fake);
    } else if (pressed?.textContent === "Create new collection") {
      fake.createPresses += 1;
    }
  });

  tab.context.window.scrollTo = () => {
    state.scrolls += 1;
    state.scrolledAt.push(state.now);
    const current = lists.get(open);
    if (shown >= current.items.length || shown >= (current.stallAt ?? Infinity)) return;
    waited += 1;
    if (waited >= (current.loadDelay || 1)) loadMore();
  };

  drawMenu();
  show(null);

  const sent = (type) => state.sent.filter((message) => message.type === type);
  const batches = () => sent("import-items").map((message) => message.items);
  return {
    ...tab,
    fake,
    batches,
    items: () => batches().flat(),
    /** Ids sent as part of the collection. */
    filed: (id) => batches().flat().filter((item) => item.collection?.id === id).map((item) => item.id),
    progress: () => sent("import-progress").map((message) => message.text),
    done: () => sent("import-done"),
    run: async () => {
      await tab.reader.importAll();
      return sent("import-done")[0];
    },
  };
}

module.exports = { fakeSaved, card, range };
