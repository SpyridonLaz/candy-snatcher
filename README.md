# Candy Snatcher

Snatch the videos you like and keep them on your own PC. A Windows app with a browser extension for Chrome and Edge.

- **Finds the real video on a page.** It weighs size, length, sound and source to tell the video you want from the ads around it, and reads a stream's playlist to check that it is the right one.
- **Saves it with one click**, whether it is a file or a stream.
- **Reads your whole Facebook Saved list**, and checks for new saves every 6 hours. It also saves the pictures of saved posts as JPG when you ask for it.
- **Reads your Instagram Saved list** when you press a button, never by itself: reels, photos, and posts with several items.
- **A library you want to look at:** videos and pictures per site, in the order you saved them, and in lists of your own, with search and silent previews, and a player with its controls over the video.
- **Local only.** No account, no cloud, no tracking, unless you connect an AI agent yourself (see Privacy). Videos are normal files in a folder you choose.

## Install
Get the newest `candy-snatcher-…-setup.exe` from [Releases](../../releases), or install it with [Forge Launcher](https://github.com/SpyridonLaz/forge-launcher). Windows may warn that the publisher is unknown, because the setup is not signed.

Then, in the app under **Settings**:
1. Choose a video folder.
2. Add the extension: copy the address of the extensions page, turn on **Developer mode**, press **Load unpacked**, and paste the folder's path that the app copies for you.
3. Press **Connect a browser** and type the code in the extension.

## Control it with an AI agent
Under **Settings → AI agents** you can connect an agent on the same PC, such as Claude Code or Codex. Choose yours, and the app copies the setup for it. Then ask it things like "show me my cooking videos" or "why did these downloads fail?".

- None is connected until you do it there, and you can disconnect it at any time.
- It works through [MCP](https://modelcontextprotocol.io), only on this PC.
- Skipping items, adding links and more than 10 changes an hour wait for your **Allow** in the window. It can't delete files or change settings.

## What it does not do
- Copy-protected (DRM) videos and live streams are left alone.
- It does not get around paywalls. Videos that need a login work only with your own, on sites where you turn that on.
- Photos are saved only from Facebook and Instagram posts in your Saved list.

Save only what you are allowed to: the makers' rights and each site's terms still apply.

## Privacy
The extension looks at a page only when you ask for its video; it notes the addresses of videos the page loads until the browser closes. It talks only to the app on the same PC (127.0.0.1), after pairing with a code. Cookies are read only for sites where you turned on your login, are kept in memory for at most a day, and are never written to disk or a log.

An AI agent that you connect can read titles, creators, sites, dates, download problems and the names of your lists, and a page's link when it asks for one. What it reads goes to the company behind that agent. It never gets videos, pictures, cookies, logins or folders from the app. The last 1000 things agents did are kept on your PC; the newest are shown in Settings.

## Build it yourself
| Part | Folder |
|---|---|
| App: downloads, library, window (Python, Qt Quick, yt-dlp, ffmpeg) | `hub/` |
| Browser extension (plain JavaScript, no build step) | `extension/` |
| Setup | `packaging/` |

```powershell
cd hub; uv sync; uv run candy-snatcher      # run it
uv run pytest -q                            # test the app
cd ../extension; npm ci; npm test           # test the extension
../packaging/build.ps1 -Setup               # build the setup (needs Inno Setup 6)
```

YouTube and a few other sites need a JavaScript runtime on the PC, such as [Deno](https://deno.com) or Node.js.

Third-party software: [THIRD-PARTY.md](THIRD-PARTY.md).
