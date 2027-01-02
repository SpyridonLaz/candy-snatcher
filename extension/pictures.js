// Opens your saved Facebook posts one by one, in one tab and without hurry, and hands the addresses of their pictures to the hub.
"use strict";

const BETWEEN_POSTS = [4000, 9000]; // ms
const BETWEEN_PHOTOS = 2000;
let gathering = false;
let stopGathering = false;

async function visit(tabId, url) {
  await chrome.tabs.update(tabId, { url });
  for (let tries = 0; tries < 50; tries += 1) {
    await sleep(500);
    if ((await chrome.tabs.get(tabId)).status === "complete") return;
  }
}

async function look(tabId, func, args = []) {
  const target = { tabId };
  await chrome.scripting.executeScript({ target, files: ["posts.js"] });
  const [{ result }] = await chrome.scripting.executeScript({ target, func, args });
  return result;
}

/** Everything in an Instagram post comes with its page. */
async function readInstagramPost(tabId, url) {
  await visit(tabId, url);
  return (await run(tabId, (code) => CandyParse.readPost(code), "instagram", [url.match(/\/p\/([\w-]+)/)?.[1] || ""])) || { status: "unreadable" };
}

/** One post as {status, pictures, author}. cut: there may be more pictures than these. */
async function readPost(tabId, url) {
  if (new URL(url).hostname === "www.instagram.com") return readInstagramPost(tabId, url);
  let post;
  const { pathname, searchParams } = new URL(url);
  const lone = /^\/photo(\.php)?\/?$/.test(pathname) ? searchParams.get("fbid") : pathname.match(/\/photos\/(?:[\w.-]+\/)?(\d+)\/?$/)?.[1];
  if (lone) { // a single photo was saved
    post = { status: "ok", photos: [{ id: lone, set: "", link: url }], author: null };
  } else {
    await visit(tabId, url);
    post = await look(tabId, () => CandyPosts.readPost());
  }
  if (post?.status !== "ok") return { status: post?.status || "unreadable" };
  const pictures = new Map();
  let cut = false;
  let whole = false; // went through all photos of the post
  for (const photo of post.photos) {
    if (pictures.has(photo.id)) continue; // seen while going through the others
    if (pictures.size) await sleep(BETWEEN_PHOTOS);
    if (stopGathering) return { status: "stopped" };
    await visit(tabId, photo.link);
    // Only such a set holds the photos of this post alone; others are whole albums.
    const all = photo.set.startsWith("pcb.");
    const found = await look(tabId, (every) => CandyPosts.readPhotos(every), [all]);
    if (found?.status === "login") return { status: "login" };
    if (found?.status !== "ok") return { status: "unreadable" };
    cut ||= Boolean(found.cut);
    whole ||= all;
    for (const one of found.pictures) pictures.set(one.id || photo.id, one.url);
  }
  return { status: "ok", pictures: [...pictures].map(([id, address]) => ({ id, url: address })), author: post.author, cut: cut || Boolean(post.more && !whole), stuck: cut };
}

/** The same, but a post that goes wrong does not end the run; a closed tab or a lost connection does. */
async function tryPost(tabId, url) {
  try {
    return await readPost(tabId, url);
  } catch (error) {
    if (/error page/i.test(error.message)) throw error; // no internet: that says nothing about the post
    await chrome.tabs.get(tabId);
    return { status: "unreadable", error };
  }
}

/** A run that ended with the browser, with this worker or while the hub was away could not say so itself. */
async function forgetBrokenRun() {
  const { gatheringSince, gatheringSite } = await remembered(["gatheringSince", "gatheringSite"]);
  if (!gatheringSince || gathering) return;
  await chrome.storage.local.remove("gatheringSince");
  const { picturesTab } = await chrome.storage.session.get("picturesTab");
  if (picturesTab) await chrome.tabs.remove(picturesTab).catch(() => {});
  await chrome.storage.session.remove("picturesTab");
  await note("problem", "Saving pictures was interrupted. Press Save pictures again to continue.", gatheringSite);
}

async function gatherPictures(site = "facebook") {
  if (busy) return;
  const job = site === "facebook" ? "Saving pictures" : "Saving posts";
  gathering = true;
  busy = true; // no check or import at the same time; set before any await
  stopGathering = false;
  let tabId = null;
  let done = 0;
  let saved = 0;
  let partly = 0;
  let failed = 0; // in a row
  try {
    if (await activeImport()) return undefined;
    const token = await paired();
    const { posts } = await hub(site === "facebook" ? "/ext/posts" : `/ext/posts?site=${site}`, null, token);
    if (!posts.length) return await note("check", "No saved posts are waiting for their pictures.", site);
    await note("import", `${job}: 0 of ${posts.length} posts.`, site);
    await chrome.storage.local.set({ gatheringSince: Date.now(), gatheringSite: site });
    tabId = (await chrome.tabs.create({ url: "about:blank", active: false })).id;
    await chrome.storage.session.set({ picturesTab: tabId });
    for (const post of posts) {
      if (stopGathering) break;
      if (done) await sleep(BETWEEN_POSTS[0] + Math.random() * (BETWEEN_POSTS[1] - BETWEEN_POSTS[0]));
      if (stopGathering) break;
      // The post before is still open: a warning may have come while we waited.
      if (done && site === "instagram" && await run(tabId, () => CandyParse.page.needsUser(), site)) return await needsUser(site);
      let found = await tryPost(tabId, post.url);
      if (site === "facebook" && (found.status === "unreadable" || found.stuck) && !(await chrome.tabs.get(tabId)).active) {
        await chrome.tabs.update(tabId, { active: true }); // Facebook may load less in a hidden tab
        const again = await tryPost(tabId, post.url);
        if (again.status !== "unreadable" || !found.pictures) found = again; // else what the first look gave
      }
      if (found.status === "login") return await needsUser(site);
      if (found.status === "stopped") break;
      done += 1;
      failed = found.status === "ok" ? 0 : failed + 1;
      await hub("/ext/pictures", {
        key: post.key, read: found.status === "ok", pictures: found.pictures || [], creator: found.author?.name || "", creator_url: found.author?.url || "", whole: !found.cut,
        ...(site === "facebook" ? {} : { site, title: found.title || "", videos: found.videos || [] }),
      }, token);
      if (failed >= 5) return await note("problem", `${job} stopped: five posts in a row could not be read. ${saved} of ${posts.length} posts have pictures.`, site);
      if (found.pictures?.length || found.videos?.length) saved += 1;
      if (found.cut) partly += 1;
      await note("import", `${job}: ${done} of ${posts.length} posts.`, site);
    }
    return await note("check", `${stopGathering ? "Stopped. " : ""}Looked at ${done} of ${posts.length} saved posts, ${saved} with ${site === "facebook" ? "pictures" : "pictures or videos"}.${partly ? ` ${partly} may not have all of them.` : ""}`, site);
  } catch (error) {
    return await note("problem", plainly(error, `${job} stopped`, site), site);
  } finally {
    if (tabId !== null) {
      await chrome.tabs.remove(tabId).catch(() => {});
      await chrome.storage.session.remove("picturesTab");
    }
    // Kept while the hub is away: it did not hear how this run ended.
    const heard = await paired().then((token) => hub("/ext/ping", null, token)).then(() => true, () => false);
    if (heard) await chrome.storage.local.remove("gatheringSince");
    busy = false;
    gathering = false;
  }
}
