// The open line to the hub: Candy Snatcher's window can start checks and imports without you opening this extension.
"use strict";

const LINE = "ws://127.0.0.1:8765/ext/link";
let line = null;

async function connect() {
  if (line && line.readyState <= WebSocket.OPEN) return;
  const { token } = await remembered("token");
  if (!token || (line && line.readyState <= WebSocket.OPEN)) return;
  const mine = line = new WebSocket(LINE);
  let pulse = 0;
  mine.onopen = () => {
    mine.send(JSON.stringify({ token, version: chrome.runtime.getManifest().version }));
    forgetBrokenRun().catch(() => {});
    pulse = setInterval(() => mine.send("{}"), 20000); // also keeps this worker awake
  };
  mine.onmessage = ({ data }) => {
    let order;
    try { order = JSON.parse(data); } catch { return; }
    if (Object.hasOwn(ORDERS, order.do)) Promise.resolve(ORDERS[order.do](order)).catch(() => {});
  };
  mine.onclose = () => { clearInterval(pulse); if (line === mine) line = null; };
}

const ORDERS = {
  check: () => check(true),
  import: () => startImport(),
  pictures: () => gatherPictures(),
  /** The same for a site that came later; an extension that does not know it does nothing. */
  site: ({ site, what }) => {
    if (site !== "instagram") return undefined;
    return { check: () => checkInstagram(), import: () => startImport(site), pictures: () => gatherPictures(site) }[what]?.();
  },
  stop: async () => {
    stopGathering = true;
    const importTab = await activeImport();
    if (importTab) await chrome.tabs.sendMessage(importTab, { type: "stop-import" });
  },
  login: ({ site }) => lend(siteOf(`https://${site}/`)), // the hub may name a subdomain
  /** The hub holds a newer copy of this extension. Once per version, or a copy from elsewhere would restart forever. */
  update: async ({ version }) => {
    const { updatedTo } = await remembered("updatedTo");
    if (updatedTo === version || busy || (await activeImport())) return;
    await chrome.storage.local.set({ updatedTo: version });
    chrome.runtime.reload();
  },
};

chrome.alarms.onAlarm.addListener((alarm) => { if (alarm.name === "line") connect(); });
chrome.alarms.create("line", { periodInMinutes: 0.5 });
connect();
