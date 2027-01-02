// Instagram's Saved page and saved posts: what reader.js needs to know about the page, and what a post holds.
// Reads only, presses nothing. No network and no browser APIs, so it can be tested alone.
"use strict";

(() => {
  const CODE = /^\/(?:p|reel|tv)\/([A-Za-z0-9_-]{5,60})\/?$/;
  const BARRED = /^\/(accounts|challenge|auth_platform|checkpoint|consent|privacy|terms|suspended|two_factor)(\/|$)/;
  const needsUser = () =>
    BARRED.test(location.pathname) || Boolean(document.querySelector('input[type="password"]')) ||
    Boolean(document.querySelector('[role="dialog"]')); // whatever Instagram wants to say, the user should read it
  // "Please wait a few minutes before you try again" comes as bare text, without any data.
  const bare = () => document.readyState === "complete" && !document.querySelector('script[type="application/json"]');
  const LOOK_AGAIN = 2500; // a warning may come a moment after the page
  const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const codeOf = (href) => {
    try { return new URL(href, "https://www.instagram.com/").pathname.match(CODE)?.[1] || null; } catch { return null; }
  };
  const shorten = (text) => [...(text || "").replace(/\s+/g, " ").trim()].slice(0, 300).join("");

  /** Every item in the list, as {id, title} and post: true when it is not a reel. */
  function collect(root) {
    const found = new Map();
    for (const link of root.querySelectorAll("a[href]")) {
      const id = codeOf(link.href);
      if (!id || found.has(id)) continue;
      // The icon's name is in the language of the page, its drawing is not: none for a photo, 48 wide for several items.
      // A wrong guess is put right later, by the download or when the post is opened.
      const icon = link.querySelector("svg");
      const post = !icon || icon.getAttribute("viewBox") === "0 0 48 48";
      found.set(id, { id, title: shorten(link.querySelector("img")?.alt), ...(post ? { post } : {}) });
    }
    return [...found.values()];
  }

  /** Calls see(object) for every object in the data that came with the page, until it returns true. */
  function search(page, word, see) {
    const walk = (value) => {
      if (!value || typeof value !== "object") return false;
      return (!Array.isArray(value) && see(value)) || Object.values(value).some(walk);
    };
    for (const script of page.querySelectorAll('script[type="application/json"]')) {
      if (!script.textContent.includes(word)) continue;
      try { if (walk(JSON.parse(script.textContent))) return; } catch { /* not the data we look for */ }
    }
  }

  /** The address of the signed-in user's Saved list, or "". */
  function savedAddress(page) {
    let name = "";
    search(page, "xdt_viewer", (value) => {
      const found = value.xdt_viewer?.user?.username;
      if (typeof found === "string" && /^[\w.]{1,30}$/.test(found)) name = found;
      return Boolean(name);
    });
    return name && `https://www.instagram.com/${name}/saved/all-posts/`;
  }

  async function findSaved(limit = 20000) {
    for (const until = Date.now() + limit; Date.now() < until; await sleep(1000)) {
      if (needsUser() || bare()) return { status: "login" };
      const url = savedAddress(document);
      if (!url) continue;
      await sleep(LOOK_AGAIN);
      return needsUser() ? { status: "login" } : { status: "ok", url };
    }
    return { status: "empty" };
  }

  const biggest = (media) => (media.image_versions2?.candidates || []).filter((one) => one?.url)
    .reduce((best, one) => (!best || one.width * one.height > best.width * best.height ? one : best), null);

  /** What the post with this code holds, or null when the page does not say. Videos by their place in the post. */
  function postIn(page, code) {
    let post = null;
    search(page, code.slice(0, 11), (value) => {
      const same = typeof value.code === "string" && value.code.length >= 5 && (value.code === code || code.startsWith(value.code) && code.length > 28);
      if (same && (value.carousel_media?.length || ([1, 2].includes(value.media_type) && value.image_versions2?.candidates?.length))) post = value;
      return Boolean(post);
    });
    if (!post) return null;
    const pictures = [];
    const videos = [];
    let cut = post.carousel_media_count > (post.carousel_media?.length || 0);
    for (const [index, media] of (post.carousel_media?.length ? post.carousel_media : [post]).entries()) {
      const image = media.media_type === 2 ? null : biggest(media);
      if (media.media_type === 2) videos.push(index + 1);
      else if (image) pictures.push({ id: String(media.pk || media.id || "").split("_")[0], url: image.url });
      else cut = true;
    }
    const name = post.user?.username || "";
    return {
      status: "ok", pictures, videos, cut: Boolean(cut), title: shorten(post.caption?.text),
      author: { name: shorten(post.user?.full_name || name), url: /^[\w.]{1,30}$/.test(name) ? `https://www.instagram.com/${name}/` : "" },
    };
  }

  /** wanted: the code of the post that was opened; a slow page may still show the one before it. */
  async function readPost(wanted, limit = 15000) {
    for (const until = Date.now() + limit; Date.now() < until; await sleep(700)) {
      if (needsUser()) return { status: "login" };
      if (codeOf(location.href) !== wanted) continue;
      if (bare()) return { status: "login" };
      const post = postIn(document, wanted);
      if (!post) continue;
      await sleep(LOOK_AGAIN);
      return needsUser() ? { status: "login" } : post;
    }
    return { status: "unreadable" };
  }

  const page = {
    name: "Instagram", list: "main", saved: /^\/[\w.]+\/saved\/all-posts\/?$/, needsUser,
    small: true, // rows that are far away leave the page, so no big jumps
  };
  const api = { page, collect, collections: () => [], moreButton: () => null, findSaved, savedAddress, postIn, readPost };
  globalThis.CandyParse = api;
  if (typeof module !== "undefined") module.exports = api;
})();
