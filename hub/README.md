# Candy Snatcher app

Runs on your PC, downloads what the browser extension finds, and keeps the library.

## Start
Needs [uv](https://docs.astral.sh/uv/). ffmpeg and Deno (for sites such as YouTube) can be installed under Settings → Needed programs.

```powershell
uv sync
.venv\Scripts\candy-snatcher.exe
```

The window opens and a candy icon appears near the clock. Choose the video folder under Settings; nothing downloads before that. Then connect the browser extension there.

Closing the window keeps it running; quit from the icon near the clock. Starting it again shows the window.

`--background` starts without showing the window. `--headless` (no window or icon) is for testing.

## Keys
Ctrl+J: ask Claude or Gemini. Ctrl+M: talk with them, and end the conversation. F2 on a list or site in the sidebar: rename.
Library: arrows and Enter, Ctrl+F search, Ctrl + mouse wheel picture size, Ctrl+1/2/3 library, downloads, settings.
Player: Space play or pause, ←/→ 5 seconds, ↑/↓ or mouse wheel previous or next video, M mute, +/− volume, R repeat, I about, F full screen, Esc back.

## Files
- Videos: `<archive>\Facebook\<creator>\<date> <title> [fb-<id>].mp4`, or `<archive>\Instagram\<creator>\… [ig-<code>].mp4`
- `<archive>\.candy-snatcher\` (unfinished downloads), `.burrowlink\` and `Candy Snatcher library\` belong to the hub and Bit Burrow
- Settings, library, log, still pictures and programs installed from Settings (`tools\`), the voice conversation (`voice\`, 1.1 GB): `%USERPROFILE%\.candy-snatcher\`

## Tests
```powershell
uv run pytest -q
```

Test runs of the hub itself: set `CANDY_HOME` and `CANDY_PORT` to keep them away from the real library.
