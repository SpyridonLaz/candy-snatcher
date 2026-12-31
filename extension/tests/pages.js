"use strict";

// Made-up pages in the shape finder.js reports them.
const PAGE = "https://videos.example.com/watch/7";

const video = (more = {}) => ({
  index: 0, width: 800, height: 450, visible: true, pixelWidth: 1280, pixelHeight: 720, seconds: 600, position: 0,
  playing: false, muted: false, loop: false, controls: true, source: "", poster: "", locked: false, marked: false, title: "", ...more,
});

const frame = (videos = [], more = {}) => ({
  frameId: 0, top: true, url: PAGE, width: 1280, height: 800, about: { title: "The film", seconds: 0, address: PAGE },
  adFrames: [], videos, ...more,
});

const child = (frameId, url, videos, more = {}) => frame(videos, { frameId, url, top: false, width: 800, height: 450,
  about: { title: "Player", seconds: 0, address: url }, ...more });

const stream = (url, more = {}) => ({ url, kind: "hls", frameId: 0, bytes: 0, ...more });
const list = (more = {}) => ({ master: false, children: [], seconds: 600, live: false, locked: false, ...more });

module.exports = { PAGE, video, frame, child, stream, list };
