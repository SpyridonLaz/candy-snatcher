// Finds the real video on the page in front of you and sends it to the hub. Runs in the background worker.
"use strict";

const EVERY_SITE = { origins: ["http://*/*", "https://*/*"] };
const KEEP = 150; // media addresses remembered per tab
const mayLook = () => chrome.permissions.contains(EVERY_SITE);

// --- what each tab loaded: streams and video files. Kept only while the browser runs.
let writing = Promise.resolve();
/** Changes the notes of a tab, one change at a time so none is lost. */
function notes(tabId, change) {
  const key = `media-${tabId}`;
  writing = writing.then(async () => {
    const before = (await chrome.storage.session.get(key))[key] || [];
    const after = change(before);
    if (after) await chrome.storage.session.set({ [key]: after.slice(-KEEP) });
  }).catch(() => {});
  return writing;
}

/** "hls", "dash", "file", or "" for anything else, such as the thousands of small parts of a stream. */
function kindOf(details) {
  const header = (name) => details.responseHeaders?.find((one) => one.name.toLowerCase() === name)?.value || "";
  const type = header("content-type").toLowerCase();
  let path = "";
  try { path = new URL(details.url).pathname.toLowerCase(); } catch { return ""; }
  if (/mpegurl/.test(type) || path.endsWith(".m3u8")) return "hls";
  if (/dash\+xml/.test(type) || path.endsWith(".mpd")) return "dash";
  if (/\.(ts|m4s|aac|m4a|key|vtt|jpg|png|js|json)$/.test(path) || /mp2t/.test(type)) return "";
  return /^video\//.test(type) || /\.(mp4|webm|mov|m4v)$/.test(path) ? "file" : "";
}

function bytesOf(details) {
  const header = (name) => details.responseHeaders?.find((one) => one.name.toLowerCase() === name)?.value || "";
  return Number(header("content-range").split("/")[1]) || Number(header("content-length")) || 0;
}

chrome.webRequest.onResponseStarted.addListener((details) => {
  if (details.tabId < 0 || details.statusCode >= 400) return;
  const kind = kindOf(details);
  if (!kind) return;
  const media = { url: details.url, kind, frameId: details.frameId, bytes: bytesOf(details) };
  notes(details.tabId, (list) => (list.some((one) => one.url === media.url) ? null : [...list, media]));
}, { ...{ urls: ["http://*/*", "https://*/*"] }, types: ["xmlhttprequest", "media", "object", "other"] }, ["responseHeaders"]);
chrome.webRequest.onBeforeRequest.addListener((details) => { notes(details.tabId, () => []); }, { urls: ["http://*/*", "https://*/*"], types: ["main_frame"] });
chrome.tabs.onRemoved.addListener((tabId) => chrome.storage.session.remove(`media-${tabId}`));

/** Reads a playlist with the page's own rights, to learn how long its video is. */
async function readList(media) {
  try {
    const response = await fetch(media.url, { signal: AbortSignal.timeout(6000), credentials: "include" });
    const body = (await response.text()).slice(0, 3e6);
    return media.kind === "dash" ? CandyRank.readDash(body) : CandyRank.readHls(body, media.url);
  } catch {
    return null; // some servers only answer the page itself
  }
}

/** All videos on the tab, best first. */
async function find(tab) {
  if (!/^https?:/.test(tab.url || "")) throw new Error("There is nothing to snatch on this page.");
  const answers = await chrome.scripting.executeScript({ target: { tabId: tab.id, allFrames: true }, files: ["finder.js"] });
  const frames = answers.filter((one) => one.result).map((one) => ({ ...one.result, frameId: one.frameId }));
  await writing;
  const key = `media-${tab.id}`;
  const seen = (await chrome.storage.session.get(key))[key] || [];

  const lists = {};
  const wanted = seen.filter((media) => media.kind !== "file" && !CandyRank.isAdHost(media.url)).slice(-12);
  await Promise.all(wanted.map(async (media) => { lists[media.url] = await readList(media); }));
  // A main list has no length of its own; one of its qualities does.
  await Promise.all(wanted.filter((media) => lists[media.url]?.master && !lists[media.url].seconds && lists[media.url].children[0]).map(async (media) => {
    const list = lists[media.url];
    const child = lists[list.children[0]] || (await readList({ url: list.children[0], kind: "hls" }));
    if (child) Object.assign(list, { seconds: child.seconds, live: child.live, locked: list.locked || child.locked });
  }));

  const top = frames.find((frame) => frame.top);
  const { token } = await remembered("token");
  const known = token && top ? (await hub("/ext/known", { page: top.about.address }, token).catch(() => ({}))).name || "" : "";
  return CandyRank.rank({ frames, seen, lists, known }).slice(0, 12).map((item) => ({ ...item, page: top?.about.address || tab.url }));
}

/** Draws a frame around a video on the page, or removes it. */
async function outline(tabId, item) {
  await chrome.scripting.executeScript({
    target: { tabId, frameIds: [item?.frameId || 0] },
    args: [item ? item.index : -1],
    func: (index) => {
      globalThis.CandyMark?.remove();
      const video = globalThis.CandyVideos?.[index];
      if (!video) return;
      video.scrollIntoView({ block: "nearest" });
      const box = video.getBoundingClientRect();
      const mark = globalThis.CandyMark = document.createElement("div");
      mark.style.cssText = `position:fixed;z-index:2147483647;pointer-events:none;box-sizing:border-box;border:5px solid #ffd34e;` +
        `border-radius:8px;box-shadow:0 0 0 9999px rgba(0,0,0,.45);left:${box.left}px;top:${box.top}px;width:${box.width}px;height:${box.height}px`;
      document.documentElement.append(mark);
      setTimeout(() => mark.remove(), 4000);
    },
  }).catch(() => {});
}

// --- logins, only for the sites you turned on
/** example.com for www.example.com; keeps three parts for names like example.co.uk. */
function siteOf(address) {
  const parts = new URL(address).hostname.split(".");
  // www.zdf.de is zdf.de, but never shorten to an ending that many sites share.
  if (parts.length === 3 && parts[0] === "www" && !/^(ac|co|com|edu|gob|gov|ltd|me|net|or|org|plc)$/.test(parts[1])) parts.shift();
  const short = parts.length > 2 && parts.at(-1).length === 2 && parts.at(-2).length <= 3;
  return parts.slice(short ? -3 : -2).join(".");
}

async function loginFor(site) {
  const { logins = [] } = await remembered("logins");
  if (!logins.includes(site) || !(await chrome.permissions.contains({ permissions: ["cookies"] }))) return null;
  const cookies = await chrome.cookies.getAll({ domain: site });
  return cookies.map(({ name, value, domain, path, secure }) => ({ name, value, domain, path, secure }));
}

/** Lends the login for a site to the hub, if you allowed that. */
async function lend(site) {
  const cookies = await loginFor(site);
  if (cookies?.length) await hub("/ext/login", { site, cookies }, await paired());
}

async function setLogin(site, wanted) {
  const { logins = [] } = await remembered("logins");
  await chrome.storage.local.set({ logins: wanted ? [...new Set([...logins, site])] : logins.filter((one) => one !== site) });
  if (wanted) await lend(site);
  else await hub("/ext/login", { site, cookies: [] }, await paired());
}

// --- snatching
const clock = (seconds) => (seconds > 0 ? ` (${Math.floor(Math.round(seconds) / 60)}:${String(Math.round(seconds) % 60).padStart(2, "0")})` : "");
const WORDS = { added: "Snatched", again: "Trying again", known: "You already have" };

async function snatch(item) {
  if (item.locked) throw new Error("This video is copy-protected, so it can't be saved.");
  if (item.seconds === -1) throw new Error("Live streams can't be saved yet.");
  if (!item.how) throw new Error("The video's address is not known yet. Play it for a moment, then try again.");
  const token = await paired();
  await lend(siteOf(item.page)).catch(() => {}); // a login that can't be read must not stop a public video
  const { how, url, page, title, seconds, referer } = item;
  const { state } = await hub("/ext/snatch", { how, url, page, title, seconds, referer, agent: navigator.userAgent }, token);
  return `${WORDS[state] || "Sent"}: ${title || "the video"}${clock(seconds)}`;
}

function tell(message, title = "Candy Snatcher") {
  chrome.notifications.create({ type: "basic", iconUrl: "icons/128.png", title, message });
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({ id: "snatch", title: "Snatch this video", contexts: ["page", "video", "frame"] }, () => void chrome.runtime.lastError);
});
chrome.contextMenus.onClicked.addListener(async ({ srcUrl, frameId }, tab) => {
  try {
    const found = await find(tab);
    // You pointed at one: that one, whatever its score. Otherwise the best that is not an ad.
    const pointed = srcUrl && found.find((item) => item.index >= 0 && item.frameId === (frameId || 0) && (item.url === srcUrl || srcUrl.startsWith("blob:")));
    const best = pointed || found.find((item) => !item.ad && item.score > 0);
    if (!best) throw new Error("No video was found on this page. Play it for a moment, then try again.");
    tell(await snatch(best));
  } catch (error) {
    tell(error.message);
  }
});
