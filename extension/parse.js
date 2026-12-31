// Finds saved items in Facebook's Saved page. No network and no browser APIs, so it can be tested alone.
"use strict";

(() => {
  const isFacebook = (host) => host === "facebook.com" || host.endsWith(".facebook.com");

  function toUrl(href) {
    try {
      const url = new URL(href, "https://www.facebook.com/");
      return url.protocol === "https:" || url.protocol === "http:" ? url : null;
    } catch {
      return null;
    }
  }

  /** The id of a Facebook video or reel link, or null. */
  function videoId(href) {
    const url = toUrl(href);
    if (!url || !isFacebook(url.hostname)) return null;
    const path = url.pathname;
    const found = path.match(/^\/reel\/(\d{5,25})\/?$/) || path.match(/^\/[^/]+\/videos\/(?:[^/]+\/)?(\d{5,25})\/?$/);
    if (found) return found[1];
    if (/^\/watch\/?$/.test(path)) {
      const id = url.searchParams.get("v") || "";
      return /^\d{5,25}$/.test(id) ? id : null;
    }
    return null;
  }

  /** A link without tracking, so the same item always gives the same address. Null for page navigation. */
  function cleanLink(href) {
    let url = toUrl(href);
    if (!url) return null;
    if (isFacebook(url.hostname) && url.pathname === "/l.php") url = toUrl(url.searchParams.get("u") || "");
    if (!url) return null;
    if (isFacebook(url.hostname)) {
      if (/^\/((saved|help)(\/|$)|$)/.test(url.pathname)) return null;
      const keep = new URLSearchParams();
      for (const name of ["fbid", "story_fbid", "id", "set"]) {
        if (url.searchParams.has(name)) keep.set(name, url.searchParams.get(name));
      }
      const query = keep.toString();
      return `https://www.facebook.com${url.pathname}${query ? `?${query}` : ""}`;
    }
    for (const name of [...url.searchParams.keys()]) {
      if (/^(utm_.*|fbclid|h|__.*)$/.test(name)) url.searchParams.delete(name);
    }
    url.hash = "";
    return url.href;
  }

  const words = (element) => (element.textContent || "").replace(/\s+/g, " ").trim();
  // Spread by whole characters, so an emoji is never cut in half.
  const longest = (texts) => [...texts.reduce((best, text) => (text.length > best.length ? text : best), "")].slice(0, 300).join("");
  const linksIn = (element) => [...element.querySelectorAll("a[href]")];
  // Links that name a saved thing, before links that only name who posted it.
  const ITEM_PATH = /\/(photo|photos|posts|permalink|permalink\.php|story\.php|photo\.php|item|events|share)(\/|$)/;

  const listLinks = (element) => [...element.querySelectorAll('a[href*="list_id="]')]; // few, so cheap to look at
  /** The id of the collection a link opens, or null. */
  function listId(link) {
    const url = toUrl(link.href);
    const id = url && isFacebook(url.hostname) && /^\/saved\/?$/.test(url.pathname) ? url.searchParams.get("list_id") || "" : "";
    return /^\d{5,25}$/.test(id) ? id : null;
  }

  /** The item with the collection its card names ("Saved to cooking"), if any. */
  function labelled(item, card) {
    const link = listLinks(card).find(listId);
    return link ? { ...item, collection: { id: listId(link), name: words(link).slice(0, 200) } } : item;
  }

  /** The collections in the menu, as {id, name, link}. The menu is everything outside the list itself. */
  function collections(page, list) {
    const found = new Map();
    for (const link of listLinks(page)) {
      const id = list?.contains(link) ? null : listId(link);
      if (!id || found.has(id)) continue;
      // Its texts are: a letter when it has no picture, the name, and who can see it.
      const texts = [...link.querySelectorAll("span")].filter((span) => !span.children.length).map(words).filter(Boolean);
      found.set(id, { id, name: (texts.at(-2) || texts.at(-1) || words(link)).slice(0, 200), link });
    }
    return [...found.values()];
  }

  /**
   * The button that shows the rest of the collections, or null.
   * "Create new collection" is always the last button there, so a single button is never the right one.
   */
  function moreButton(page, list) {
    const link = collections(page, list)[0]?.link;
    if (!link?.closest('[role="navigation"]')) return null; // not the menu we know, so press nothing
    let box = link.closest('[role="list"]');
    while (box && box.getAttribute("role") !== "navigation") {
      const buttons = [];
      for (let next = box.nextElementSibling; next; next = next.nextElementSibling) {
        buttons.push(...(next.matches('[role="button"]') ? [next] : next.querySelectorAll('[role="button"]')));
      }
      if (buttons.length) return buttons.length > 1 ? buttons[0] : null;
      box = box.parentElement;
    }
    return null;
  }

  /** The best link to a saved item that is not a video, or null. Only for cards without a video link. */
  function otherItem(card, strict) {
    const links = linksIn(card).map((link) => ({ url: cleanLink(link.href), title: words(link) })).filter((link) => link.url);
    const best = links.find((link) => ITEM_PATH.test(new URL(link.url).pathname)) || (strict ? null : links[0]);
    return best ? { url: best.url, title: longest(links.filter((link) => link.url === best.url).map((link) => link.title)) } : null;
  }

  /**
   * The box whose children are the cards, or null. In the Saved list every link is inside a card, and cards
   * look alike while the parts of one card don't. Null for a lone card.
   */
  function cardBox(root, links) {
    if (!links.length) return null;
    let box = links[0].parentElement;
    while (box !== root && !links.every((link) => box.contains(link))) box = box.parentElement;
    const cards = [...box.children].filter((card) => card.querySelector("a[href]"));
    return new Set(cards.map((card) => card.className)).size < cards.length ? box : null; // at least two look alike
  }

  /**
   * Every saved item under root: videos as {id, title}, anything else as {url, title},
   * both with the collection {id, name} when the card names one.
   * Runs on every scroll step of a long import, so each link is looked at once.
   */
  function collect(root) {
    const SEVERAL = Symbol("several");
    const videos = new Map(); // id -> its links
    const holds = new Map(); // element -> the one video id below it, or SEVERAL
    const links = linksIn(root);
    for (const link of links) {
      const id = videoId(link.href);
      if (!id) continue;
      if (!videos.has(id)) videos.set(id, []);
      videos.get(id).push(link);
      for (let element = link; element && element !== root; element = element.parentElement) {
        const held = holds.get(element);
        if (held === id || held === SEVERAL) break; // everything above is already right
        holds.set(element, held === undefined ? id : SEVERAL);
      }
    }

    /** Whether look-alike neighbours of a card hold another saved item. Needed when videos alone don't show the list. */
    const hasNeighbours = (card) => {
      // Stops at the first match; copying a long list of children for every card would be slow.
      for (let other = card.parentElement.firstElementChild; other; other = other.nextElementSibling) {
        if (other !== card && !holds.has(other) && other.tagName === card.tagName &&
            other.className === card.className && otherItem(other, true)) return true;
      }
      return false;
    };

    const items = [];
    const lists = new Set();
    const single = videos.size === 1;
    // With several videos, the box that holds them all shows the list. With fewer, look at the cards themselves.
    const box = videos.size < 2 ? cardBox(root, links) : null;
    if (box) lists.add(box);
    for (const [id, own] of videos) {
      // The picture and the title share one address form; "saved from X's post" uses another.
      const form = own[0].pathname;
      const title = longest(own.filter((link) => link.pathname === form).map(words));
      let card = own[0];
      if (box) {
        while (card.parentElement !== box) card = card.parentElement;
        items.push(labelled({ id, title }, card));
        continue;
      }
      while (card.parentElement !== root && holds.get(card.parentElement) === id && !(single && hasNeighbours(card))) {
        card = card.parentElement;
      }
      items.push(labelled({ id, title }, card));
      if (holds.get(card.parentElement) === SEVERAL || (card.parentElement === root && !single) || (single && hasNeighbours(card))) {
        lists.add(card.parentElement);
      }
    }
    if (!videos.size && !box) {
      // A list without any video: look for repeated cards instead.
      for (const link of links) {
        if (!ITEM_PATH.test(new URL(cleanLink(link.href) || "https://www.facebook.com/").pathname)) continue;
        let card = link;
        while (card.parentElement !== root && !hasNeighbours(card)) card = card.parentElement;
        if (hasNeighbours(card)) lists.add(card.parentElement);
      }
    }

    if (!videos.size && !lists.size) {
      const item = otherItem(root, false); // a lone card
      if (item) items.push(labelled(item, root));
    }

    // Cards next to the video cards that hold no video: posts, photos, products, outside links.
    for (const list of lists) {
      for (const card of list.children) {
        const item = holds.has(card) ? null : otherItem(card, false);
        if (item) items.push(labelled(item, card));
      }
    }
    return items;
  }

  const api = { videoId, cleanLink, collect, collections, moreButton };
  globalThis.CandyParse = api;
  if (typeof module !== "undefined") module.exports = api;
})();
