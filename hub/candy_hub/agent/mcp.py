"""The tools as MCP offers them to agents. What they do is in tools.py, who gets in is in door.py."""

from __future__ import annotations

import contextlib
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from mcp.types import ToolAnnotations
from pydantic import Field

from .. import __version__
from .tools import ABOUT, FREE_CHANGES, MOST_LINKS, PAGE, Agents

INSTRUCTIONS = f"""Candy Snatcher is the user's own library of saved videos and pictures, with a queue of downloads, on this PC.
{ABOUT}
When the user wants to see something, show it in the Candy Snatcher window instead of listing it.
Some changes wait until the user presses Allow in that window. Say so, and don't look for a way around it."""

LOOK = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
SHOW = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
CHANGE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

Ids = Annotated[list[int], Field(min_length=1, max_length=500, description="Ids from search_library or list_downloads.")]
Start = Annotated[int, Field(ge=0, description=f"Where to go on: next_start of the last answer. An answer holds at most {PAGE} items.")]
Kind = Literal["all", "videos", "pictures"]


@contextlib.contextmanager
def _told(agents: Agents, ctx: Context, tool: str):
    """Who asks; and reasons reach the agent, while other errors only reach the log."""
    who = ctx.request_context.request.scope["candy_agent"]
    try:
        yield who
    except ValueError as error:
        if type(error) is not ValueError:  # a mistake in the app, not a reason
            raise
        agents.note(who, f"{tool}: {error}", "failed")
        raise ToolError(str(error)) from error


def _server(agents: Agents) -> MCPServer:
    server = MCPServer("candy-snatcher", title="Candy Snatcher", version=__version__, instructions=INSTRUCTIONS, log_level=None)

    @server.tool(annotations=LOOK)
    def overview(ctx: Context) -> dict:
        """How much is saved per site, how many downloads wait or failed, and why nothing starts."""
        with _told(agents, ctx, "overview") as who:
            return agents.overview(who)

    @server.tool(annotations=LOOK)
    def search_library(
        ctx: Context,
        words: Annotated[str, Field(description="Every word must be in the title or the creator's name. Empty: everything.")] = "",
        site: Annotated[str, Field(description="A site from overview. Empty: all sites.")] = "",
        kind: Kind = "all",
        sort: Literal["newest", "oldest", "longest", "shortest", "title", "creator"] = "newest",
        start: Start = 0,
    ) -> dict:
        """Find saved videos and pictures. It matches words, not topics: for a topic such as cooking, read the whole list
        with empty words, page by page, and choose by title and creator. newest and oldest go by when the user saved it.
        The dates are when the app first saw and downloaded it; the sites don't tell when something was saved."""
        with _told(agents, ctx, "search_library") as who:
            return agents.search(who, words, site, kind, sort, start)

    @server.tool(annotations=LOOK)
    def item_details(
        ctx: Context, id: int,
        with_link: Annotated[bool, Field(description="Only when the user needs the address of the original page.")] = False,
    ) -> dict:
        """One item."""
        with _told(agents, ctx, "item_details") as who:
            return agents.details(who, id, with_link)

    @server.tool(annotations=LOOK)
    def list_downloads(ctx: Context, status: Literal["waiting", "failed", "not a video", "skipped"], start: Start = 0) -> dict:
        """What is not saved (yet), with the problem of each."""
        with _told(agents, ctx, "list_downloads") as who:
            return agents.downloads(who, status, start)

    @server.tool(annotations=SHOW)
    def show_in_window(
        ctx: Context,
        ids: Annotated[list[int], Field(max_length=500, description="Exactly these saved items. Empty: everything that fits the rest.")] = [],
        words: Annotated[str, Field(description="Every word must be in the title or creator.")] = "",
        site: str = "",
        kind: Kind = "all",
        heading: Annotated[str, Field(description="A few words above the picked items, such as: Cooking.")] = "",
    ) -> dict:
        """Show saved items in the Candy Snatcher window."""
        with _told(agents, ctx, "show_in_window") as who:
            return agents.show(who, ids, words, site, kind, heading)

    @server.tool(annotations=SHOW)
    def play_in_window(ctx: Context, id: int) -> dict:
        """Open one saved video or post in the window and play it."""
        with _told(agents, ctx, "play_in_window") as who:
            return agents.play(who, id)

    @server.tool(annotations=SHOW)
    def pause_downloads(ctx: Context, paused: Annotated[bool, Field(description="true: pause, false: resume.")]) -> dict:
        """Pause or resume the queue. A download that runs is finished first."""
        with _told(agents, ctx, "pause_downloads") as who:
            return agents.pause(who, paused)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
    def add_links(
        ctx: Context, links: Annotated[list[str], Field(min_length=1, max_length=MOST_LINKS, description="Addresses of pages with a video.")],
    ) -> dict:
        """Download the video on each page. Only links the user gave or asked for. Waits for the user's Allow, unless the user typed them in the app's own chat."""
        with _told(agents, ctx, "add_links") as who:
            return agents.add_links(who, links)

    @server.tool(annotations=CHANGE, description=f"Try failed downloads again. More than {FREE_CHANGES} changed items an hour wait for the user's Allow.")
    def retry_downloads(ctx: Context, ids: Ids) -> dict:
        with _told(agents, ctx, "retry_downloads") as who:
            return agents.retry(who, ids)

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
    def skip_items(ctx: Context, ids: Ids) -> dict:
        """Take waiting, failed or not-a-video items off the lists. Saved files are never touched. Always waits for the user's Allow."""
        with _told(agents, ctx, "skip_items") as who:
            return agents.skip(who, ids)

    @server.tool(annotations=CHANGE, description=f"Put skipped items back. More than {FREE_CHANGES} changed items an hour wait for the user's Allow.")
    def bring_back_items(ctx: Context, ids: Ids) -> dict:
        with _told(agents, ctx, "bring_back_items") as who:
            return agents.bring_back(who, ids)

    @server.tool(annotations=LOOK)
    def check_request(ctx: Context, request: str) -> dict:
        """What the user answered to something that waited for Allow: waiting, working, done, refused, failed or expired."""
        with _told(agents, ctx, "check_request") as who:
            return agents.check(who, request)

    return server


def build(agents: Agents) -> tuple[StreamableHTTPSessionManager, StreamableHTTPASGIApp]:
    """Its run() must be active while the app serves. Without sessions, an agent goes on after the hub was started again."""
    server = _server(agents)
    server.streamable_http_app(stateless_http=True, json_response=True)
    return server.session_manager, StreamableHTTPASGIApp(server.session_manager)
