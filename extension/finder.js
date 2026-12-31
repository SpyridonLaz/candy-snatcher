// Runs inside a page, only when you ask for its video. Looks at the videos and changes nothing on the page.
"use strict";

(() => {
  const AD_BOX = /(^|[-_\s])(ads?|advert(isement)?|sponsor(ed)?|promoted|preroll|vast|ima|outstream|banner)([-_\s]|$)/i;
  const text = (value, limit = 300) => [...String(value || "").replace(/\s+/g, " ").trim()].slice(0, limit).join("");
  const meta = (name) => document.querySelector(`meta[property="${name}"], meta[name="${name}"]`)?.content || "";

  /** Videos in open shadow roots too: many players hide there. */
  function videosIn(root, found = []) {
    found.push(...root.querySelectorAll("video"));
    for (const element of root.querySelectorAll("*")) if (element.shadowRoot) videosIn(element.shadowRoot, found);
    return found;
  }

  function isoSeconds(value) {
    const parts = String(value || "").match(/^P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:([\d.]+)S)?$/);
    return parts ? (parts[1] || 0) * 86400 + (parts[2] || 0) * 3600 + (parts[3] || 0) * 60 + Number(parts[4] || 0) : 0;
  }

  /** What the page tells search engines about its own video: title and length. */
  function about() {
    const videos = [];
    const walk = (value, depth = 0) => {
      if (!value || typeof value !== "object" || depth > 6 || videos.length > 20) return;
      if ([value["@type"]].flat().includes("VideoObject")) videos.push(value);
      for (const part of Object.values(value)) walk(part, depth + 1);
    };
    for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
      try { walk(JSON.parse(script.textContent)); } catch { /* not ours to repair */ }
    }
    const main = videos.length === 1 ? videos[0] : null; // several: a list of videos, not this page's own
    const address = document.querySelector('link[rel="canonical"]')?.href;
    let same = "";
    try {
      // Sites that change video without loading a new page can leave the previous video's address here.
      const url = new URL(address);
      const here = new URL(location.href).searchParams;
      if (url.host === location.host && url.pathname === location.pathname && [...url.searchParams].every(([name, value]) => (here.get(name) ?? value) === value)) same = address;
    } catch { /* none, or a broken address */ }
    // A canonical address without the page's own query can lose the video, so keep the real one then.
    return {
      title: text(main?.name || meta("og:title") || document.title),
      seconds: isoSeconds(main?.duration) || Number(meta("og:video:duration") || meta("video:duration")) || 0,
      address: same && (same.includes("?") || !location.search) ? same : location.href.split("#")[0],
    };
  }

  const all = videosIn(document);
  const marked = (video) => {
    for (let box = video, up = 0; box && up < 6; box = box.parentElement || box.getRootNode()?.host, up += 1) {
      if (AD_BOX.test(`${box.id || ""} ${box.getAttribute?.("class") || ""} ${box.getAttribute?.("aria-label") || ""}`)) return true;
    }
    return false;
  };
  const titleNear = (video) => {
    for (let box = video.parentElement, up = 0; box && up < 5; box = box.parentElement, up += 1) {
      const heading = box.querySelector("h1, h2, h3");
      if (heading) return text(heading.textContent);
    }
    return text(video.title || video.getAttribute("aria-label"));
  };

  globalThis.CandyVideos = all; // for the outline
  return {
    top: window === window.top, url: location.href.split("#")[0], width: innerWidth, height: innerHeight, about: about(),
    adFrames: [...document.querySelectorAll("iframe[src]")].filter(marked).map((frame) => frame.src.split("#")[0]).slice(0, 50),
    videos: all.slice(0, 40).map((video, index) => {
      const box = video.getBoundingClientRect();
      const shown = Math.max(0, Math.min(box.bottom, innerHeight) - Math.max(box.top, 0)) * Math.max(0, Math.min(box.right, innerWidth) - Math.max(box.left, 0));
      return {
        index, width: Math.round(box.width), height: Math.round(box.height), visible: shown > 0.2 * box.width * box.height && shown > 0,
        pixelWidth: video.videoWidth, pixelHeight: video.videoHeight,
        seconds: video.duration === Infinity ? -1 : Number.isFinite(video.duration) ? video.duration : 0,
        position: video.currentTime, playing: !video.paused && !video.ended && video.readyState > 2,
        muted: video.muted || video.volume === 0, loop: video.loop, controls: video.controls,
        source: video.currentSrc || video.src || "", poster: /^https?:/.test(video.poster) ? video.poster : "",
        locked: Boolean(video.mediaKeys), marked: marked(video), title: all.length > 1 ? titleNear(video) : "",
      };
    }).filter((video) => video.source || video.seconds || video.width > 200),
  };
})();
