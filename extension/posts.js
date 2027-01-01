// Runs inside one saved Facebook post, or the photo it opens. Finds the pictures of that post only: not those in
// comments and not those of the posts behind it. The only thing it presses is "next photo".
"use strict";

(() => {
  if (globalThis.CandyPosts) return;

  const PAUSE = 1500; // between two photos
  const MOST = 200; // photos in one post
  const COMMENT = '[role="article"][aria-label]'; // the post itself has no label
  const POST = '[role="article"]:not([aria-label])';
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const needsUser = () =>
    /^\/(login|checkpoint|two_step_verification|two_factor|auth_platform|recover|consent|privacy\/consent)/.test(location.pathname) ||
    Boolean(document.querySelector('input[type="password"]'));

  const query = (href) => new URL(href, "https://www.facebook.com/").searchParams;

  /** Facebook shows a post in a box over other posts, or alone on its page. Null while it is not clear which one it is. */
  function findPost(page) {
    const boxes = [...page.querySelectorAll('[role="dialog"]')].filter((box) => box.querySelector(POST));
    if (boxes.length) return boxes.at(-1).querySelector(POST);
    const alone = [...(page.querySelector('[role="main"]')?.querySelectorAll(POST) || [])].filter((one) => !one.parentElement.closest(POST));
    return alone.length === 1 ? alone[0] : null;
  }

  /** The photos a post links to, as {id, set, link}. A post with many shows only the first ones. */
  function photosIn(post) {
    const found = new Map();
    for (const link of post.querySelectorAll('a[href*="fbid="], a[href*="/photos/"]')) {
      if (!link.querySelector("img") || link.closest(COMMENT)) continue;
      const older = new URL(link.href, "https://www.facebook.com/").pathname.match(/\/photos\/(?:([\w.-]+)\/)?(\d+)\/?$/); // /photos/<set>/<id>/
      const id = query(link.href).get("fbid") || older?.[2] || "";
      const set = query(link.href).get("set") || older?.[1] || "";
      if (!/^\d{5,25}$/.test(id) || /^p\./.test(set) || found.has(id)) continue;
      found.set(id, { id, set, link: `https://www.facebook.com/photo/?fbid=${id}${/^[\w.-]{1,60}$/.test(set) ? `&set=${set}` : ""}` });
    }
    return [...found.values()];
  }

  /** Who posted it, as {name, url}. In a group the group's own name comes first, so look for the member. */
  function authorOf(post) {
    const links = [...post.querySelectorAll("a[href]")].filter((link) => !link.closest(COMMENT) && link.textContent.trim());
    const member = links.map((link) => [link, new URL(link.href, "https://www.facebook.com/").pathname.match(/^\/groups\/[^/]+\/user\/(\d+)/)])
      .find(([, match]) => match);
    if (member) return { name: member[0].textContent.trim().slice(0, 200), url: `https://www.facebook.com/${member[1][1]}` };
    const link = links.find((one) => one.closest('[data-ad-rendering-role="profile_name"]'));
    if (!link) return { name: "", url: "" };
    const { pathname, searchParams } = new URL(link.href, "https://www.facebook.com/");
    const id = searchParams.get("id") || "";
    const url = pathname === "/profile.php" ? (/^\d+$/.test(id) ? `https://www.facebook.com/${id}` : "") : `https://www.facebook.com${pathname}`;
    return { name: link.textContent.trim().slice(0, 200), url };
  }

  /** Whether the post shows a "+12" for photos it does not link to. */
  const more = (post) => [...post.querySelectorAll("a[href]")].some((link) => !link.closest(COMMENT) && /^\+\s?\d+$/.test(link.textContent.trim()));
  // Facebook may send us somewhere else when a post is gone.
  const onPost = () => /\/(posts|permalink|photos?|videos|reel)(\/|\.php|$)|\/story\.php$/.test(location.pathname);

  /** {status: "ok", photos, author, more}, or the status "login" or "unreadable". */
  async function readPost(limit = 15000) {
    const until = Date.now() + limit;
    let before = -1;
    let since = 0;
    while (Date.now() < until) {
      if (needsUser()) return { status: "login" };
      const post = onPost() ? findPost(document) : null;
      if (post) {
        since ||= Date.now();
        const photos = photosIn(post);
        // A post without photos gets a little longer: they may still come.
        if (photos.length === before && (photos.length || Date.now() - since > 5000)) return { status: "ok", photos, author: authorOf(post), more: more(post) };
        before = photos.length;
      }
      await sleep(700);
    }
    return { status: needsUser() ? "login" : "unreadable" };
  }

  const shown = () => query(location.href).get("fbid");
  const bigOne = () => document.querySelector('img[data-visualcompletion="media-vc-image"]');

  /** The photo on show in full size, or null when it does not come. last: the address of the one before it. */
  async function bigPhoto(last) {
    for (let tries = 0; tries < 25; tries += 1) {
      const image = bigOne();
      if (image?.complete && image.naturalWidth && image.src !== last) return { id: shown(), url: image.src };
      await sleep(400);
    }
    return null;
  }

  /** The photo this page shows; with all: every photo of the same post, until the first one comes back. */
  async function readPhotos(all) {
    if (needsUser()) return { status: "login" };
    const first = await bigPhoto("");
    if (!first) return { status: needsUser() ? "login" : "unreadable" };
    const pictures = [first];
    for (let steps = 0; all && pictures.length < MOST && steps < 2 * MOST; steps += 1) {
      const buttons = document.querySelectorAll('[data-name="media-viewer-nav-container"] [role="button"]');
      if (buttons.length < 2) break; // a single photo
      await sleep(PAUSE);
      const before = location.href; // the whole address, as videos have no photo id
      buttons[buttons.length - 1].click();
      for (let tries = 0; tries < 25 && location.href === before; tries += 1) await sleep(300);
      if (needsUser()) return { status: "login" };
      if (location.href === before) return { status: "ok", pictures, cut: true };
      const here = shown();
      if (here === first.id) break;
      if (!here) continue; // a video between the photos
      if (pictures.some((one) => one.id === here)) break;
      const next = await bigPhoto(pictures.at(-1).url);
      if (!next) return { status: "ok", pictures, cut: true };
      pictures.push(next);
    }
    return { status: "ok", pictures };
  }

  globalThis.CandyPosts = { findPost, photosIn, authorOf, readPost, readPhotos };
  if (typeof module !== "undefined") module.exports = globalThis.CandyPosts;
})();
