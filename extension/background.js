// Decides when to look at the Saved page and passes what it finds to the hub.
"use strict";

const HUB = "http://127.0.0.1:8765";
const SAVED = "https://www.facebook.com/saved";
const ALARM = "check-saved";
const EVERY_MINUTES = 360;

let busy = false;
let starting = false; // busy with the start of an import

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const remembered = (keys) => chrome.storage.local.get(keys);

async function hub(path, body, token) {
  let response;
  try {
    response = await fetch(HUB + path, {
      method: body ? "POST" : "GET",
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      signal: AbortSignal.timeout(15000),
      credentials: "omit",
    });
  } catch {
    throw new Error("The hub is not running. Start Candy Snatcher on this PC.");
  }
  const data = await response.json().catch(() => ({}));
  if (response.status === 401) {
    await chrome.storage.local.remove("token");
    throw new Error("This browser is no longer paired. Pair it again.");
  }
  if (!response.ok) throw new Error(data.error || "The hub refused the request.");
  return data;
}

async function paired() {
  const { token } = await remembered("token");
  if (!token) throw new Error("Pair this browser with the hub first.");
  return token;
}

/** Remembers the outcome for the popup and tells the hub, which shows it in its window. */
async function note(kind, text) {
  await chrome.storage.local.set({ last: { kind, text, at: Date.now() } });
  const { token } = await remembered("token");
  if (token) await hub("/ext/report", { kind, text }, token).catch(() => {});
}

/** Chrome's own message only names a tab number. */
function plainly(error, job) {
  if (/error page/i.test(error.message)) return `${job}: Facebook could not be loaded. Check the internet connection and try again.`;
  const closed = /no tab with id|tab was closed|frame .*(removed|not ready)/i.test(error.message);
  return closed ? `${job}: the Facebook tab was closed before it was read. Leave it open; it closes by itself.` : error.message;
}

async function facebookNeedsUser() {
  await stopChecks("Facebook showed a sign-in, security or consent page instead of your Saved list. Checks are off until you turn them on again.");
}

async function stopChecks(text) {
  await chrome.storage.local.set({ blocked: true });
  await note("problem", text);
  chrome.notifications.create("candy-blocked", {
    type: "basic", iconUrl: "icons/128.png", title: "Candy Snatcher stopped checking", message: text,
  });
}

/** The tab of a running import, or null. Forgets one that was closed, reloaded or dropped by Chrome. */
async function activeImport() {
  const { importTab } = await chrome.storage.session.get("importTab");
  if (!importTab) return null;
  const alive = await Promise.race([
    chrome.tabs.sendMessage(importTab, { type: "still-importing" }).catch(() => false),
    sleep(3000).then(() => true), // a slow page is not a gone page
  ]);
  if (alive) return importTab;
  if ((await chrome.storage.session.get("importTab")).importTab !== importTab) return null; // it ended meanwhile
  await chrome.storage.session.remove("importTab");
  const { url } = await chrome.tabs.get(importTab).catch(() => ({}));
  const path = url ? new URL(url).pathname : "/saved";
  if (/^\/(login|checkpoint|two_step_verification|two_factor|auth_platform|recover|consent|privacy\/consent)/.test(path)) {
    await facebookNeedsUser();
  } else if (!/^\/saved(\/|$)/.test(path)) {
    await note("import", "Import stopped because its tab left the Saved page. Run it again to continue.");
  } else await note("import", "Import stopped because its tab was closed or reloaded. Run it again to continue.");
  return null;
}

async function openSaved(active) {
  const tab = await chrome.tabs.create({ url: SAVED, active });
  for (let tries = 0; tries < 50; tries += 1) {
    await sleep(500);
    if ((await chrome.tabs.get(tab.id)).status === "complete") break;
  }
  return tab.id;
}

async function run(tabId, func) {
  const target = { tabId };
  await chrome.scripting.executeScript({ target, files: ["parse.js", "reader.js"] });
  const [{ result }] = await chrome.scripting.executeScript({ target, func });
  return result;
}

function summary(result, count, imported) {
  const parts = [`${result.added} new ${result.added === 1 ? "video" : "videos"}`];
  if (result.unsupported) parts.push(`${result.unsupported} not supported yet`);
  const text = `Checked the newest items in Facebook Saved: ${parts.join(", ")}.`;
  if (!imported) return `${text} Older items and collections are not read yet. Use Import everything.`;
  if (count >= 8 && result.known === 0) return `${text} Everything was new, so older saves may be missing. Use Import everything.`;
  return text;
}

/** Reads the newest items of the Saved page. byUser also allows showing the tab when hidden reading fails. */
async function check(byUser) {
  if (busy) return;
  busy = true; // set before any await, so two starts can't both get through
  let tabId = null;
  try {
    if (await activeImport()) return;
    const token = await paired();
    if (!byUser && (await remembered("blocked")).blocked) return;
    await hub("/ext/ping", null, token); // no hub, no reason to open Facebook
    const { checkTab } = await chrome.storage.session.get("checkTab");
    if (checkTab) await chrome.tabs.remove(checkTab).catch(() => {}); // left over from an interrupted check
    tabId = await openSaved(false);
    await chrome.storage.session.set({ checkTab: tabId });
    let page;
    try {
      page = await run(tabId, () => CandyReader.readOnce());
    } catch (error) {
      // Outside Facebook we may not even see the address: it sent us somewhere else.
      if ((await chrome.tabs.get(tabId)).url) throw error;
      page = { status: "login" };
    }
    const at = Date.now();
    if (page?.status === "empty" && byUser) {
      await chrome.tabs.update(tabId, { active: true });
      page = await run(tabId, () => CandyReader.readOnce());
    }
    if (page?.status === "login") {
      await facebookNeedsUser();
    } else if (page?.status !== "ok") {
      const { unreadable = 0 } = await remembered("unreadable");
      await chrome.storage.local.set({ unreadable: unreadable + 1 });
      if (unreadable + 1 >= 3) {
        await stopChecks("The Saved page could not be read three times in a row, so checks are off. Look at the page on Facebook, then turn them on again.");
      } else {
        await note("problem", "No saved items could be read. The list may be empty, or Facebook changed its page.");
      }
    } else {
      const items = page.items.slice(0, 500);
      const read = { at, list: items.map((item) => item.id || item.url) };
      const result = await hub("/ext/items", { site: "facebook", items, read }, token);
      await chrome.storage.local.set({ blocked: false, unreadable: 0 });
      await note("check", summary(result, page.items.length, (await remembered("imported")).imported));
    }
  } catch (error) {
    await note("problem", plainly(error, "Check stopped"));
  } finally {
    if (tabId !== null) {
      await chrome.tabs.remove(tabId).catch(() => {});
      await chrome.storage.session.remove("checkTab");
    }
    busy = false;
  }
}

async function startImport() {
  const already = "Already busy. Wait for it to finish.";
  if (busy) throw new Error(already);
  busy = true;
  starting = true;
  try {
    if (await activeImport()) throw new Error(already);
    await hub("/ext/ping", null, await paired());
    // Written before the tab opens, so a start that goes wrong always leaves a trace.
    await note("import", "Import starting. Keep the Facebook tab that opens in view.");
    const tabId = await openSaved(true);
    await chrome.storage.session.set({ importTab: tabId });
    // Not awaited inside the page: it reports back with messages while it scrolls.
    // Written first, so it can't replace the outcome of an import that ends at once.
    await note("import", "Import running. Keep the Facebook tab in view.");
    await run(tabId, () => { CandyReader.importAll(); });
  } catch (error) {
    if (error.message === already) throw error;
    await chrome.storage.session.remove("importTab");
    const text = plainly(error, "Import stopped");
    await note("problem", text);
    throw new Error(text);
  } finally {
    busy = false;
    starting = false;
  }
}

async function importItems(items, read) {
  return hub("/ext/items", { site: "facebook", items, read }, await paired());
}

async function importDone({ outcome, found, collections = 0, empty = [], unread = [] }) {
  const { importTab } = await chrome.storage.session.get("importTab");
  await chrome.storage.session.remove("importTab");
  if (outcome === "login") return facebookNeedsUser();
  if (outcome === "done" || outcome === "stopped") {
    const complete = outcome === "done" && !unread.length;
    await chrome.storage.local.set({ blocked: false, unreadable: 0, ...(complete ? { imported: true } : {}) });
    const total = `${found} saved items read, ${collections} ${collections === 1 ? "collection" : "collections"}.`;
    const nothingIn = empty.length ? ` Empty: ${empty.join(", ")}.` : "";
    if (outcome === "done" && unread.length) {
      await note("problem", `Import not complete. Run it again later to get the rest. ${total} Not read to the end: ${unread.join(", ")}.${nothingIn}`);
    } else await note("import", `Import ${complete ? "finished" : "stopped"}: ${total}${nothingIn}`);
    if (outcome === "done" && importTab) await chrome.tabs.remove(importTab).catch(() => {});
    return undefined;
  }
  const reason = outcome === "empty" ? "No saved items could be read." : outcome;
  return note("problem", `Import stopped after ${found} items: ${reason}`);
}

async function status() {
  const importTab = busy ? null : await activeImport();
  const { token, last, blocked, imported } = await remembered(["token", "last", "blocked", "imported"]);
  const alarm = await chrome.alarms.get(ALARM);
  let counts = null;
  let problem = "";
  if (token) {
    try {
      counts = (await hub("/ext/ping", null, token)).counts;
    } catch (error) {
      problem = error.message;
    }
  }
  return {
    paired: Boolean((await remembered("token")).token),
    busy, starting, gathering, importing: Boolean(importTab), imported: Boolean(imported), blocked: Boolean(blocked), last, counts, problem, next: alarm?.scheduledTime || null,
  };
}

const POPUP = {
  status,
  async pair({ code }) {
    const { token } = await hub("/ext/pair", { code, name: /Edg\//.test(navigator.userAgent) ? "Edge" : navigator.brave ? "Brave" : "Chrome" });
    await chrome.storage.local.set({ token, blocked: false, unreadable: 0, imported: false });
    connect();
  },
  // the page in front of you
  async find() {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    const may = await mayLook();
    const web = /^https?:/.test(tab?.url || "");
    const { logins = [] } = await remembered("logins");
    const site = web ? siteOf(tab.url) : "";
    return { may, web, site, login: logins.includes(site), tabId: tab?.id, items: may && web ? await find(tab) : [] };
  },
  async snatch({ item }) { return snatch(item); },
  async outline({ tabId, item }) { await outline(tabId, item); },
  async login({ site, wanted }) { await setLogin(site, wanted); },
  // Answered at once: the popup closes when a tab opens, and it polls for the outcome.
  async check() { check(true); },
  async import() { await startImport(); },
  async stop() {
    stopGathering = true;
    const importTab = await activeImport();
    if (importTab) await chrome.tabs.sendMessage(importTab, { type: "stop-import" });
  },
  async resume() { await chrome.storage.local.set({ blocked: false, unreadable: 0 }); },
  async library() { await hub("/ext/show", {}, await paired()); },
};

/** Messages from the tab of the running import. */
const READER = {
  "import-items": ({ items, read }) => importItems(items, read),
  "import-progress": ({ text }) => note("import", text),
  "import-done": importDone,
};

chrome.runtime.onMessage.addListener((message, sender, answer) => {
  if (sender.id !== chrome.runtime.id) return false;
  const reply = (work) => {
    work.then((data) => answer({ ok: true, data }), (error) => answer({ ok: false, error: error.message }));
    return true; // the answer comes later
  };
  if (!sender.tab && Object.hasOwn(POPUP, message?.type)) return reply(POPUP[message.type](message));
  if (Object.hasOwn(READER, message?.type)) {
    return reply((async () => {
      const { importTab } = await chrome.storage.session.get("importTab");
      if (sender.tab?.id !== importTab) throw new Error("The import was already closed.");
      return READER[message.type](message);
    })());
  }
  return false;
});

// Closing or reloading the tab removes our reader, so nothing else would report the end.
async function importTabChanged(tabId) {
  const { importTab } = await chrome.storage.session.get("importTab");
  if (tabId === importTab && !busy) await activeImport();
}
chrome.tabs.onRemoved.addListener(importTabChanged);
chrome.tabs.onUpdated.addListener((tabId, change) => {
  if (change.status === "complete") importTabChanged(tabId);
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === ALARM) check(false);
});

async function prepare() {
  if (!(await chrome.alarms.get(ALARM))) {
    await chrome.alarms.create(ALARM, { delayInMinutes: EVERY_MINUTES, periodInMinutes: EVERY_MINUTES });
  }
}
chrome.runtime.onInstalled.addListener(prepare);
chrome.runtime.onStartup.addListener(prepare);

importScripts("rank.js", "media.js", "pictures.js", "link.js"); // last: they use what is defined above
