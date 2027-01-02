"""The hub's local connection, for the paired browser extension and for connected AI agents. There is no web page."""

from __future__ import annotations

import json
import time
from collections.abc import Callable

from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response
from starlette.routing import Route, WebSocketRoute

from . import __version__, facebook, files, instagram, photos, service, snatch
from .access import Access
from .agent.door import Door
from .agent.tools import Agents
from .library import Library
from .link import Link
from .worker import Worker

MAX_BODY = 1024 * 1024
MAX_ITEMS = 500
MAX_LIST = 5000

SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
}


class Refused(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


async def read_json(request: Request) -> dict:
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            raise Refused(413, "Too much data.")
    try:
        data = json.loads(body or b"{}")
    except ValueError:
        raise Refused(400, "Not valid JSON.") from None
    if not isinstance(data, dict):
        raise Refused(400, "Expected an object.")
    return data


def text(value: object, limit: int) -> str:
    return " ".join(files.clean_text(value).split())[:limit] if isinstance(value, str) else ""


class Guard:
    """Checks the Host header and adds the security headers to every response."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message["headers"] = [
                    *message.get("headers", []),
                    *((k.lower().encode(), v.encode()) for k, v in SECURITY_HEADERS.items()),
                ]
            await send(message)

        if not Access.host_ok(Request(scope)):
            await Response("Wrong address.", 421)(scope, receive, send_with_headers)
            return
        await self.app(scope, receive, send_with_headers)


def create_app(
    library: Library, worker: Worker, access: Access, show: Callable[[], None] = lambda: None, link: Link | None = None,
    agents: Agents | None = None,
) -> Starlette:
    """show: brings the window to the front. Called from the web thread. agents: what AI agents can do; None: no connection for them."""
    link = link or Link(library, access)

    def extension_only(handler):
        async def wrapped(request: Request) -> Response:
            if not access.is_extension(request):
                raise Refused(401, "This browser is not paired.")
            return await handler(request)

        return wrapped

    async def pair(request: Request) -> Response:
        if not request.headers.get("origin", "").startswith("chrome-extension://"):
            raise Refused(403, "Pair from the Candy Snatcher extension.")
        data = await read_json(request)
        token = access.redeem(text(data.get("code"), 20), text(data.get("name"), 60) or "Chrome")
        if token is None:
            raise Refused(403, "That code is wrong or has expired. Make a new one in Candy Snatcher, under Settings.")
        return JSONResponse({"token": token})

    @extension_only
    async def ping(request: Request) -> Response:
        return JSONResponse({"version": __version__, "archive": bool(library.get("archive_dir")), "counts": library.counts()})

    @extension_only
    async def add_items(request: Request) -> Response:
        data = await read_json(request)
        found = data.get("items")
        site = site_of(data)
        if not isinstance(found, list) or len(found) > MAX_ITEMS:
            raise Refused(400, f"Expected a list of at most {MAX_ITEMS} items.")
        library.set("last_client", str(access.client_of(request.headers["authorization"].partition(" ")[2]) or 0))
        return JSONResponse(await run_in_threadpool(save_items, site, found, data.get("read")))

    def site_of(data: dict):
        """The module of the site a message is about."""
        site = data.get("site")
        if not isinstance(site, str) or site not in snatch.SAVED:
            raise Refused(400, "Only Facebook and Instagram are supported for now.")
        return snatch.SAVED[site]

    def save_items(site, found: list, read: object) -> dict:
        result = {"added": 0, "known": 0, "unsupported": 0, "ignored": 0}
        collections: dict[str, tuple[str, list[str]]] = {}
        fresh: list[str] = []
        for entry in found:
            entry = entry if isinstance(entry, dict) else {}
            title = text(entry.get("title"), 300)
            item = site.read_entry(entry)
            if item is None:
                result["ignored"] += 1
                continue
            site_id, address, video = item
            if site is instagram:
                service.adopt_instagram(library, site_id)
            new = library.add_item(site.SITE, site_id, address, title, video)
            if site is instagram and not new and not video:
                library.as_post(site_id)
            result["known" if not new else "added" if video else "unsupported"] += 1
            if new:
                fresh.append(site_id)
            collection = entry.get("collection")
            if isinstance(collection, dict) and site.is_collection_id(collection.get("id")):
                if name := text(collection.get("name"), 200):
                    collections.setdefault(collection["id"], (name, []))[1].append(site_id)
        for collection_id, (name, site_ids) in collections.items():
            library.file_under(site.SITE, collection_id, name, site_ids)
        remember_order(site, fresh, read)
        if result["added"]:
            worker.wake()
        return result

    full_list: dict[str, object] = {"at": None, "ids": set()}  # of the import that runs now

    def remember_order(site, fresh: list[str], read: object) -> None:
        """read: {at, list} with the keys (id or address) of the list so far, newest save first. at: when the reading began, in ms.
        For a collection also {collection: true, whole}. whole: the full list was read to its end before."""
        now = time.time()
        read = read if isinstance(read, dict) else {}
        at, keys = read.get("at"), read.get("list")
        if type(at) not in (int, float) or not 0 < at < 1e14 or not isinstance(keys, list) or len(keys) > MAX_LIST:
            library.order_saves(site.SITE, fresh, now)  # an extension from before this existed
            return
        listed = [site_id for key in keys if (site_id := site.read_key(key))]
        if read.get("collection") is True:
            whole = read.get("whole") is True and full_list["at"] == at
            library.slot_in(site.SITE, listed, full_list["ids"] if whole else None)
        else:
            full_list.update(at=at, ids=set(listed))
            library.order_saves(site.SITE, listed, min(at / 1000, now))

    @extension_only
    async def posts(request: Request) -> Response:
        """Saved posts whose pictures the browser should look up."""
        site = site_of({"site": request.query_params.get("site", facebook.SITE)})
        found = await run_in_threadpool(library.posts_to_read, site=site.SITE)
        return JSONResponse({"posts": [{"key": row["site_id"], "url": row["source_url"]} for row in found]})

    @extension_only
    async def post_pictures(request: Request) -> Response:
        """What the browser found in one of them."""
        data = await read_json(request)
        site = site_of({"site": facebook.SITE, **data})
        key, found = data.get("key"), data.get("pictures")
        if not isinstance(key, str) or not isinstance(found, list):
            raise Refused(400, "Expected a post and its pictures.")
        if data.get("read") is not True:
            library.no_pictures(key, "This post could not be read. It may be deleted, or not shared with you.", site.SITE)
            return JSONResponse({"state": "unreadable"})
        pictures = photos.sort_out(found)
        videos = data.get("videos") if site is instagram else None
        videos = [one for one in videos if type(one) is int and 0 < one <= photos.MOST] if isinstance(videos, list) else []
        if not pictures and not videos:
            library.no_pictures(key, "No pictures were found in this post.", site.SITE)
            return JSONResponse({"state": "none"})
        creator_url = data.get("creator_url")
        creator_url = creator_url if isinstance(creator_url, str) and site.CREATOR_PAGE.fullmatch(creator_url) else ""
        wanted = photos.request_for(pictures, text(data.get("creator"), 200), creator_url, data.get("whole") is not False) if pictures else ""
        if site is instagram:
            new = await run_in_threadpool(service.take_post, library, key, wanted, videos, text(data.get("title"), 300))
        else:
            new = library.want_pictures(key, wanted)
        worker.wake()
        return JSONResponse({"state": "added" if new else "known"})

    @extension_only
    async def snatch_video(request: Request) -> Response:
        data = await read_json(request)
        try:
            return JSONResponse({"state": service.take(library, worker, data, text(data.get("title"), 300))})
        except ValueError as error:
            raise Refused(400, str(error)) from error

    @extension_only
    async def known_site(request: Request) -> Response:
        """Whether yt-dlp can fetch this page by its address."""
        page = (await read_json(request)).get("page")
        if isinstance(page, str) and facebook.id_in(page):
            return JSONResponse({"name": "Facebook"})
        return JSONResponse({"name": await run_in_threadpool(snatch.supported, page) if isinstance(page, str) else ""})

    @extension_only
    async def login(request: Request) -> Response:
        """Lends the browser's login for one site, or takes it back with an empty list."""
        data = await read_json(request)
        site, cookies = data.get("site"), data.get("cookies")
        if not isinstance(site, str) or not snatch.outside_host(f"https://{site}/") or "/" in site or not isinstance(cookies, list):
            raise Refused(400, "Expected a site and its cookies.")
        return JSONResponse({"kept": worker.use_login(site, cookies)})

    @extension_only
    async def report(request: Request) -> Response:
        """What the extension last did, shown in the window."""
        data = await read_json(request)
        kind = data.get("kind")
        if kind not in ("check", "import", "problem"):
            raise Refused(400, "Unknown report.")
        site = site_of({"site": facebook.SITE, **data})
        library.set("report" if site is facebook else f"report_{site.SITE}", json.dumps({"kind": kind, "text": text(data.get("text"), 300), "at": time.time()}))
        return JSONResponse({"ok": True})

    @extension_only
    async def show_window(request: Request) -> Response:
        show()
        return JSONResponse({"ok": True})

    async def refused(request: Request, error: Exception) -> Response:
        return JSONResponse({"error": str(error)}, error.status)

    async def not_found(request: Request, error: Exception) -> Response:
        return PlainTextResponse(
            "Candy Snatcher has its own window now. Open it with the candy icon near the clock.", 404
        )

    for_agents, lifespan = [], None
    if agents:
        door = Door(agents, access)
        for_agents, lifespan = [Route("/mcp", door)], door.lifespan

    return Starlette(
        routes=[
            *for_agents,
            Route("/ext/pair", pair, methods=["POST"]),
            Route("/ext/ping", ping),
            Route("/ext/items", add_items, methods=["POST"]),
            Route("/ext/posts", posts),
            Route("/ext/pictures", post_pictures, methods=["POST"]),
            Route("/ext/report", report, methods=["POST"]),
            Route("/ext/show", show_window, methods=["POST"]),
            Route("/ext/snatch", snatch_video, methods=["POST"]),
            Route("/ext/known", known_site, methods=["POST"]),
            Route("/ext/login", login, methods=["POST"]),
            WebSocketRoute("/ext/link", link.serve),
        ],
        lifespan=lifespan,
        middleware=[Middleware(Guard)],
        exception_handlers={Refused: refused, 404: not_found},
    )
