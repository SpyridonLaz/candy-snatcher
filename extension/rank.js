// Decides which video on a page is the real one and which are ads. No browser APIs, so it can be tested alone.
"use strict";

(() => {
  // Servers that only deliver advertising.
  const AD_HOSTS = [
    "doubleclick.net", "googlesyndication.com", "googleadservices.com", "imasdk.googleapis.com", "adnxs.com", "amazon-adsystem.com",
    "exoclick.com", "exosrv.com", "exdynsrv.com", "realsrv.com", "magsrv.com", "trafficjunky.net", "trafficjunky.com", "trafficstars.com",
    "tsyndicate.com", "juicyads.com", "popads.net", "propellerads.com", "adsterra.com", "taboola.com", "outbrain.com", "teads.tv",
    "criteo.com", "criteo.net", "rubiconproject.com", "pubmatic.com", "openx.net", "smartadserver.com", "spotxchange.com", "spotx.tv",
    "springserve.com", "innovid.com", "moatads.com", "adform.net", "yieldmo.com", "sharethrough.com", "primis.tech", "vidazoo.com",
    "connatix.com", "aniview.com", "unrulymedia.com", "tremorhub.com", "2mdn.net", "bidswitch.net", "casalemedia.com", "adsrvr.org",
  ];
  const AD_WORDS = /(^|[^a-z])(ads?|adv|adverts?|advertisement|advertising|sponsor(ed)?|promo(ted)?|preroll|midroll|postroll|vast|vpaid|banner|outstream)([^a-z]|$)/i;

  function hostOf(address) {
    try { return new URL(address).hostname; } catch { return ""; }
  }
  function fileOf(address) {
    try { return (new URL(address).pathname.split("/").pop() || "").slice(0, 60); } catch { return ""; }
  }
  const isAdHost = (address) => {
    const host = hostOf(address);
    return AD_HOSTS.some((name) => host === name || host.endsWith(`.${name}`));
  };
  function adPath(address) {
    try {
      const url = new URL(address);
      return AD_WORDS.test(url.pathname) || /^(ads?|adserver|vast)\d*\./.test(url.hostname);
    } catch {
      return false;
    }
  }
  const near = (a, b) => a > 0 && b > 0 && Math.abs(a - b) <= Math.max(3, b * 0.02);

  /** What a playlist says: {hls, master, children, seconds, live, locked}. locked: copy protection we leave alone. */
  function readHls(text, address) {
    if (!/^\s*#EXTM3U/.test(text)) return null;
    const lines = text.split(/\r?\n/).map((line) => line.trim());
    const absolute = (part) => { try { return new URL(part, address).href; } catch { return ""; } };
    const locked = lines.some((line) => /^#EXT-X-(SESSION-)?KEY:/.test(line) &&
      (/METHOD=SAMPLE-AES/i.test(line) || /KEYFORMAT="(?!identity")/i.test(line)));
    const children = [];
    let seconds = 0;
    let master = false;
    let awaited = false; // the next address belongs to a quality
    for (const line of lines) {
      if (/^#EXT-X-STREAM-INF:/.test(line)) {
        master = awaited = true;
      } else if (/^#EXT-X-MEDIA:/.test(line)) {
        const link = line.match(/URI="([^"]+)"/);
        if (link) children.push(absolute(link[1]));
      } else if (line.startsWith("#EXTINF:")) seconds += parseFloat(line.slice(8)) || 0;
      else if (awaited && line && !line.startsWith("#")) {
        children.push(absolute(line));
        awaited = false;
      }
    }
    return { master, children, seconds, live: !master && !lines.includes("#EXT-X-ENDLIST"), locked };
  }

  /** The same for a DASH manifest. */
  function readDash(text) {
    if (!/<MPD[\s>]/.test(text)) return null;
    const length = text.match(/mediaPresentationDuration="P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?"/);
    const [, days = 0, hours = 0, minutes = 0, seconds = 0] = length || [];
    return {
      master: true, children: [], live: /type="dynamic"/.test(text),
      seconds: days * 86400 + hours * 3600 + minutes * 60 + Number(seconds),
      locked: /<ContentProtection\b/.test(text),
    };
  }

  /**
   * All videos of a page, best first.
   * frames: what finder.js found per frame. seen: [{url, kind, frameId, bytes}] media the page loaded, oldest first.
   * lists: {url: readHls/readDash result}. known: the name of the site when the hub knows it, else "".
   */
  function rank({ frames, seen = [], lists = {}, known = "" }) {
    const top = frames.find((frame) => frame.top) || frames[0];
    if (!top) return [];
    const said = top.about.seconds || 0; // what the page says about its own video
    const inside = new Set(Object.values(lists).flatMap((list) => list?.children || []));
    const streams = seen.filter((media) => !inside.has(media.url)); // a quality of a list we already have
    const adFrames = new Set(frames.flatMap((frame) => frame.adFrames || []));
    const used = new Set();
    const found = [];

    for (const frame of frames) {
      for (const video of frame.videos) {
        const why = [];
        let score = 0;
        const count = (points, reason) => { score += points; if (reason) why.push(reason); };
        const seconds = video.seconds;

        const share = Math.min(1, (video.width * video.height) / Math.max(1, frame.width * frame.height));
        count(Math.round(share * 30), share > 0.3 ? "the largest part of the page" : "");
        if (video.width < 200 || video.height < 120) count(-25, "very small");
        if (!video.visible) count(-15, "not on screen");
        if (seconds === -1 || seconds >= 60) count(20, seconds === -1 ? "live" : "long");
        else if (seconds > 0 && seconds <= 32) count(-12, "as short as an ad");
        if (said && near(seconds, said)) count(45, "its length matches the page");
        else if (said > 60 && seconds > 0 && seconds < said / 3) count(-35, "much shorter than the page says");
        if (video.playing && !video.muted) count(18, "playing with sound");
        else if (video.position > 5 && !video.muted) count(10, "you watched it");
        if (video.muted && video.loop) count(-20, "a silent loop");
        if (video.controls) count(6);
        const ad = isAdHost(frame.url) || isAdHost(video.source) || video.marked || adFrames.has(frame.url) || (!frame.top && adPath(frame.url));
        if (ad) count(-70, "an ad");

        const item = {
          title: frame.top ? video.title || top.about.title : top.about.title || video.title, seconds, width: video.pixelWidth, height: video.pixelHeight,
          picture: video.poster, frameId: frame.frameId, index: video.index, referer: frame.url,
          locked: video.locked, ad, how: "", url: "",
        };
        if (/^https?:/.test(video.source) && hostOf(video.source)) {
          item.how = "file";
          item.url = video.source;
          used.add(video.source);
        } else {
          // The player hides the address, so look at what this frame loaded.
          const mine = streams.filter((media) => media.kind !== "file" && media.frameId === frame.frameId && !isAdHost(media.url));
          const open = mine.filter((media) => !adPath(media.url) && !(lists[media.url]?.seconds > 0 && seconds > 0)); // its length does not say no
          const fitting = mine.find((media) => near(lists[media.url]?.seconds, seconds)) ||
            // Several lists that don't tell their length: the first main list that is not an ad's.
            open.find((media) => lists[media.url]?.master) || open[0] ||
            streams.find((media) => media.kind === "file" && media.frameId === frame.frameId && media.bytes > 2e6 && !isAdHost(media.url));
          if (fitting) {
            item.how = fitting.kind === "file" ? "file" : "stream";
            item.url = fitting.url;
            item.locked ||= Boolean(lists[fitting.url]?.locked);
            if (lists[fitting.url]?.live) item.seconds = -1;
            used.add(fitting.url);
            if (near(lists[fitting.url]?.seconds, seconds)) count(10, "its stream has the same length");
          }
        }
        found.push({ ...item, score, why });
      }
    }

    // Streams no visible player belongs to.
    for (const media of streams) {
      if (used.has(media.url) || (media.kind === "file" && !(media.bytes > 2e6))) continue;
      const list = lists[media.url];
      const ad = isAdHost(media.url) || adPath(media.url);
      const seconds = list?.live ? -1 : list?.seconds || 0;
      let score = -5 + (ad ? -70 : 0) + (said && near(seconds, said) ? 45 : 0) + (seconds >= 60 ? 15 : 0) + (list?.master ? 5 : 0);
      if (seconds > 0 && seconds <= 32) score -= 12;
      const frame = frames.find((one) => one.frameId === media.frameId) || top;
      found.push({ title: top.about.title, seconds, width: 0, height: 0, picture: "", frameId: media.frameId, index: -1, referer: frame.url,
        locked: Boolean(list?.locked), ad, how: media.kind === "file" ? "file" : "stream", url: media.url, score, why: ad ? ["an ad"] : ["loaded by the page"] });
    }

    // An ad often plays first in the main player, while the real stream is loaded but belongs to no player yet.
    for (const item of found) {
      if (item.index < 0 || item.ad || !(item.seconds > 0 && item.seconds < 60) || near(item.seconds, said)) continue;
      const waiting = found.filter((other) => other.index < 0 && !other.ad && other.frameId === item.frameId &&
        other.seconds >= 60 && other.seconds >= item.seconds * 3);
      if (waiting.length) {
        item.score = Math.min(item.score - 50, Math.max(...waiting.map((other) => other.score)) - 1); // never above the real one
        item.why.unshift("probably an ad before the video");
      }
    }

    // Known sites are fetched by their page address: better quality, and no ads.
    const best = found.filter((item) => !item.ad && item.frameId === top.frameId).sort((a, b) => b.score - a.score)[0];
    if (known && best) {
      Object.assign(best, { how: "page", url: top.about.address, score: best.score + 40, why: [`${known} is supported`, ...best.why] });
    }
    // An embedded player that shows nothing we can use can still be tried by its own address.
    for (const item of found) if (!item.how && item.frameId !== top.frameId && !item.ad) Object.assign(item, { how: "page", url: item.referer });
    for (const item of found) {
      // Several with the page's title can't be told apart, so the others go by their file or player.
      const file = fileOf(item.url);
      item.name = item.ad ? "Ad" : item.title && item.title !== top.about.title ? item.title : file || hostOf(item.referer);
    }
    return found.sort((a, b) => b.score - a.score);
  }

  const api = { rank, readHls, readDash, isAdHost, adPath };
  globalThis.CandyRank = api;
  if (typeof module !== "undefined") module.exports = api;
})();
