"use strict";

const $ = (id) => document.getElementById(id);
const time = (ms) => new Date(ms).toLocaleString([], { dateStyle: "medium", timeStyle: "short" });

async function ask(type, extra = {}) {
  const answer = await chrome.runtime.sendMessage({ type, ...extra });
  if (!answer?.ok) throw new Error(answer?.error || "That did not work.");
  return answer.data;
}

function problem(text) {
  $("problem").textContent = text;
  $("problem").hidden = !text;
}

async function show() {
  const state = await ask("status");
  $("pairing").hidden = state.paired;
  $("actions").hidden = !state.paired;
  $("library").hidden = !state.paired;
  const first = $("page").hidden && state.paired;
  $("page").hidden = !state.paired;
  if (first) look();
  $("blocked").hidden = !state.blocked;
  $("check").disabled = state.busy || state.importing;
  $("check").textContent = state.gathering ? "Saving pictures…" : state.busy && !state.starting ? "Checking…" : "Check for new saves";
  $("import").hidden = state.importing;
  $("import").disabled = state.busy;
  $("import").textContent = state.starting ? "Starting import…" : "Import everything";
  for (const id of ["import-instagram", "check-instagram"]) $(id).disabled = state.busy || state.importing;
  $("stop").hidden = !state.importing && !state.gathering;
  $("last").textContent = state.last ? `${time(state.last.at)}: ${state.last.text}` : "Not checked yet.";
  $("last").classList.toggle("bad", state.last?.kind === "problem");
  $("next").textContent = state.blocked ? "" : state.next ? `Next check: ${time(state.next)}` : "";
  $("counts").textContent = state.counts
    ? `${state.counts.done} saved, ${state.counts.queued + state.counts.downloading} waiting, ${state.counts.failed} failed` : "";
  if (state.problem) problem(state.problem);
}

function press(id, type, extra = {}) {
  $(id).addEventListener("click", async () => {
    problem("");
    $(id).disabled = true;
    try { await ask(type, extra); } catch (error) { problem(error.message); }
    $(id).disabled = false;
    await show().catch(() => {});
  });
}

$("pairing").addEventListener("submit", async (event) => {
  event.preventDefault();
  problem("");
  try {
    await ask("pair", { code: $("code").value.trim() });
    await show();
  } catch (error) {
    problem(error.message);
  }
});
// --- the video on this page
const length = (seconds) => {
  if (seconds === -1) return "live";
  if (!seconds) return "";
  const whole = Math.round(seconds), hours = Math.floor(whole / 3600), two = (n) => String(n).padStart(2, "0");
  return hours ? `${hours}:${two(Math.floor(whole / 60) % 60)}:${two(whole % 60)}` : `${Math.floor(whole / 60)}:${two(whole % 60)}`;
};

function videoCard(item, tabId, best) {
  const card = document.createElement("div");
  card.className = best ? "video best" : "video";
  const title = document.createElement("b");
  title.textContent = best ? item.title || "Video" : item.name || item.title || "Video";
  const facts = document.createElement("span");
  const reason = (words) => item.why.find((one) => words.test(one));
  const why = item.locked ? "copy-protected, can't be saved" : item.ad ? "looks like an ad" : item.how ? (best ? reason(/matches|same length|supported/) || reason(/short as an ad/) || item.why[0] : reason(/before the video/) || "") : "play it first";
  facts.textContent = [length(item.seconds), item.height ? `${item.height}p` : "", why].filter(Boolean).join(", ");
  const take = document.createElement("button");
  take.type = "button";
  take.textContent = "Snatch";
  take.className = best ? "main" : "small";
  take.disabled = item.locked || !item.how || item.seconds === -1;
  take.addEventListener("click", async () => {
    problem("");
    take.disabled = true;
    take.textContent = "Sending…";
    try {
      const said = await ask("snatch", { item });
      take.textContent = said.split(":")[0];
    } catch (error) {
      problem(error.message);
      take.textContent = "Snatch";
      take.disabled = false;
    }
  });
  card.append(title, facts, take);
  if (item.index >= 0) { // show on the page which one this is
    card.addEventListener("mouseenter", () => ask("outline", { tabId, item }).catch(() => {}));
    card.addEventListener("mouseleave", () => ask("outline", { tabId, item: null }).catch(() => {}));
  }
  return card;
}

async function look() {
  $("looking").hidden = false;
  $("looking").textContent = "Looking for the video…";
  $("again").hidden = true;
  $("best").replaceChildren();
  $("others").hidden = true;
  let found;
  try {
    found = await ask("find");
  } catch (error) {
    $("looking").textContent = error.message;
    return;
  }
  $("permit").hidden = found.may || !found.web;
  $("login-row").hidden = !found.may || !found.web;
  $("login-name").textContent = `Use my login for ${found.site}`;
  $("login").checked = found.login;
  $("login").dataset.site = found.site;
  if (!found.may || !found.web) {
    $("looking").hidden = found.web;
    $("looking").textContent = "Open a page with a video to snatch it.";
    return;
  }
  $("again").hidden = false;
  const best = found.items[0] && !found.items[0].ad && found.items[0].score > 0 ? found.items[0] : null;
  $("looking").hidden = Boolean(best);
  $("looking").textContent = "No video found yet. Play it for a moment, then look again.";
  if (best) $("best").append(videoCard(best, found.tabId, true));
  const rest = found.items.filter((item) => item !== best);
  $("others").hidden = !rest.length;
  $("others").querySelector("summary").textContent = `Other videos on this page (${rest.length})`;
  $("rest").replaceChildren(...rest.map((item) => videoCard(item, found.tabId, false)));
}

$("allow").addEventListener("click", async () => {
  // Must be asked right here, in the click. The page's streams are only seen from now on.
  if (await chrome.permissions.request({ origins: ["http://*/*", "https://*/*"] })) {
    await look();
    if (!$("best").children.length) $("looking").textContent = "Allowed. Reload the page and play the video, then open this again.";
  }
});
$("login").addEventListener("change", async () => {
  const { checked, dataset: { site } } = $("login");
  problem("");
  try {
    if (checked && !(await chrome.permissions.request({ permissions: ["cookies"] }))) throw new Error("The browser did not allow it.");
    await ask("login", { site, wanted: checked });
  } catch (error) {
    $("login").checked = !checked;
    problem(error.message);
  }
});
$("again").addEventListener("click", look);

press("check", "check");
press("import", "import");
press("import-instagram", "import", { site: "instagram" });
press("check-instagram", "check", { site: "instagram" });
press("stop", "stop");
press("resume", "resume");
press("library", "library");
show().catch((error) => problem(error.message));
setInterval(() => show().catch(() => {}), 1500);
