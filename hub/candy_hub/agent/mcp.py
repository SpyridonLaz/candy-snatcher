"""The tools as MCP offers them to agents. What they do is in tools.py, who gets in is in door.py."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from typing import Annotated, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPASGIApp, StreamableHTTPSessionManager
from mcp.types import ToolAnnotations
from pydantic import Field

from .. import __version__
from .tools import ABOUT, FREE_CHANGES, LONGEST_NAME, MOST_LINKS, PAGE, Agents

INSTRUCTIONS = f"""Candy Snatcher is the user's own library of saved videos and pictures, with a queue of downloads, on this PC.
{ABOUT}
When the user wants to see something, show it in the Candy Snatcher window instead of listing it.
Some changes wait until the user presses Allow in that window. Say so, and don't look for a way around it."""

log = logging.getLogger(__name__)

SPARE = 1000  # bytes beside the items in an answer: what it is about, totals

LOOK = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
SHOW = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
CHANGE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

Ids = Annotated[list[int], Field(min_length=1, max_length=500, description="Ids from search_library or list_downloads.")]
Start = Annotated[int, Field(ge=0, description=f"Where to go on: next_start of the last answer. An answer holds at most {PAGE} items.")]
Kind = Literal["all", "videos", "pictures"]
InList = Annotated[int, Field(ge=0, description="Only what is in this list of the user: its id from overview. 0: everything.")]
ListId = Annotated[int, Field(ge=1, description="The list's id from overview.")]
ListName = Annotated[str, Field(min_length=1, max_length=LONGEST_NAME)]
FREE = f"More than {FREE_CHANGES} changed items an hour wait for the user's Allow."


def _told(agents: Agents, ctx: Context, tool: str, work: Callable[[dict], dict]) -> dict:
    """Does it for whoever asks. Reasons reach the agent, while other errors only reach the log. Every answer passes here, so this is
    also where one is held back that is too long for its agent: see Agents._fitting."""
    who = ctx.request_context.request.scope["candy_agent"]
    try:
        answer = work(who)
        if who.get("room") and len(json.dumps(answer, ensure_ascii=False).encode()) > who["room"] + SPARE:
            log.warning("%s: the answer was too long for %s", tool, who["name"])
            raise ValueError("It is done, but the answer is too long for you to read. Look at it in smaller parts.")
        return answer
    except ValueError as error:
        if type(error) is not ValueError:  # a mistake in the app, not a reason
            raise
        agents.note(who, f"{tool}: {error}", "failed")
        raise ToolError(str(error)) from error


def _server(agents: Agents | None) -> MCPServer:
    server = MCPServer("candy-snatcher", title="Candy Snatcher", version=__version__, instructions=INSTRUCTIONS, log_level=None)

    @server.tool(annotations=LOOK)
    def overview(
        ctx: Context, lists_start: Annotated[int, Field(ge=0, description="Where to go on with the lists: lists_next_start of the last answer.")] = 0,
    ) -> dict:
        """How much is saved per site, the user's own lists, how many downloads wait or failed, and why nothing starts."""
        return _told(agents, ctx, "overview", lambda who: agents.overview(who, lists_start))

    @server.tool(annotations=LOOK)
    def search_library(
        ctx: Context,
        words: Annotated[str, Field(description="Every word must be in the title or the creator's name. Empty: everything.")] = "",
        site: Annotated[str, Field(description="A site from overview. Empty: all sites.")] = "",
        kind: Kind = "all",
        sort: Literal["newest", "oldest", "longest", "shortest", "title", "creator"] = "newest",
        in_list: InList = 0,
        start: Start = 0,
    ) -> dict:
        """Find saved videos and pictures. It matches words, not topics: for a topic such as cooking, read the whole list
        with empty words, page by page, and choose by title and creator. newest and oldest go by when the user saved it.
        The dates are when the app first saw and downloaded it; the sites don't tell when something was saved."""
        return _told(agents, ctx, "search_library", lambda who: agents.search(who, words, site, kind, sort, start, in_list))

    @server.tool(annotations=LOOK)
    def item_details(
        ctx: Context, id: int,
        with_link: Annotated[bool, Field(description="Only when the user needs the address of the original page.")] = False,
    ) -> dict:
        """One item."""
        return _told(agents, ctx, "item_details", lambda who: agents.details(who, id, with_link))

    @server.tool(annotations=LOOK)
    def list_downloads(ctx: Context, status: Literal["waiting", "failed", "not a video", "skipped"], start: Start = 0) -> dict:
        """What is not saved (yet), with the problem of each."""
        return _told(agents, ctx, "list_downloads", lambda who: agents.downloads(who, status, start))

    @server.tool(annotations=SHOW)
    def show_in_window(
        ctx: Context,
        ids: Annotated[list[int], Field(max_length=500, description="Exactly these saved items. Empty: everything that fits the rest.")] = [],
        words: Annotated[str, Field(description="Every word must be in the title or creator.")] = "",
        site: str = "",
        kind: Kind = "all",
        heading: Annotated[str, Field(description="A few words above the picked items, such as: Cooking.")] = "",
        in_list: InList = 0,
    ) -> dict:
        """Show saved items in the Candy Snatcher window."""
        return _told(agents, ctx, "show_in_window", lambda who: agents.show(who, ids, words, site, kind, heading, in_list))

    @server.tool(annotations=SHOW)
    def play_in_window(ctx: Context, id: int) -> dict:
        """Open one saved video or post in the window and play it."""
        return _told(agents, ctx, "play_in_window", lambda who: agents.play(who, id))

    @server.tool(annotations=CHANGE, description=f"Make a list for the user, with these saved items in it. It shows in the window under Lists. {FREE}")
    def make_list(ctx: Context, name: ListName, ids: Annotated[list[int], Field(max_length=500, description="Ids from search_library. Empty: an empty list.")] = []) -> dict:
        return _told(agents, ctx, "make_list", lambda who: agents.make_list(who, name, ids))

    @server.tool(annotations=CHANGE)
    def rename_list(ctx: Context, list: ListId, name: ListName) -> dict:
        """Give one of the user's lists another name."""
        return _told(agents, ctx, "rename_list", lambda who: agents.rename_list(who, list, name))

    @server.tool(annotations=CHANGE, description=f"Put saved items in one of the user's lists. {FREE}")
    def add_to_list(ctx: Context, list: ListId, ids: Ids) -> dict:
        return _told(agents, ctx, "add_to_list", lambda who: agents.add_to_list(who, list, ids))

    @server.tool(annotations=CHANGE, description=f"Take items out of one of the user's lists. They stay saved. {FREE}")
    def remove_from_list(ctx: Context, list: ListId, ids: Ids) -> dict:
        return _told(agents, ctx, "remove_from_list", lambda who: agents.remove_from_list(who, list, ids))

    @server.tool(annotations=SHOW)
    def pause_downloads(ctx: Context, paused: Annotated[bool, Field(description="true: pause, false: resume.")]) -> dict:
        """Pause or resume the queue. A download that runs is finished first."""
        return _told(agents, ctx, "pause_downloads", lambda who: agents.pause(who, paused))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=True))
    def add_links(
        ctx: Context, links: Annotated[list[str], Field(min_length=1, max_length=MOST_LINKS, description="Addresses of pages with a video.")],
    ) -> dict:
        """Download the video on each page. Only links the user gave or asked for. Waits for the user's Allow, unless the user typed them in the app's own chat."""
        return _told(agents, ctx, "add_links", lambda who: agents.add_links(who, links))

    @server.tool(annotations=CHANGE, description=f"Try failed downloads again. {FREE}")
    def retry_downloads(ctx: Context, ids: Ids) -> dict:
        return _told(agents, ctx, "retry_downloads", lambda who: agents.retry(who, ids))

    @server.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, openWorldHint=False))
    def skip_items(ctx: Context, ids: Ids) -> dict:
        """Take waiting, failed or not-a-video items off the lists. Saved files are never touched. Always waits for the user's Allow."""
        return _told(agents, ctx, "skip_items", lambda who: agents.skip(who, ids))

    @server.tool(annotations=CHANGE, description=f"Put skipped items back. {FREE}")
    def bring_back_items(ctx: Context, ids: Ids) -> dict:
        return _told(agents, ctx, "bring_back_items", lambda who: agents.bring_back(who, ids))

    @server.tool(annotations=LOOK)
    def check_request(ctx: Context, request: str) -> dict:
        """What the user answered to something that waited for Allow: waiting, working, done, refused, failed or expired."""
        return _told(agents, ctx, "check_request", lambda who: agents.check(who, request))

    return server


def described() -> str:
    """The tools in words, for a program that does not show them to its model. One line each."""

    def kind(schema: dict) -> str:
        if "enum" in schema:
            return "|".join(map(str, schema["enum"]))
        if schema.get("type") == "array":
            return f"[{kind(schema['items'])}]"
        return {"integer": "number", "boolean": "true|false"}.get(schema.get("type"), "string")

    lines = []
    for tool in asyncio.run(_server(None).list_tools()):
        needed = tool.input_schema.get("required", [])
        given = ", ".join(
            f'"{name}"{"" if name in needed else "?"}: {kind(schema)}' + (f" ({schema['description']})" if schema.get("description") else "")
            for name, schema in tool.input_schema.get("properties", {}).items()
        )
        lines.append(f"- {tool.name} {{{given}}}: {' '.join((tool.description or '').split())}")
    return "\n".join(lines)


def build(agents: Agents) -> tuple[StreamableHTTPSessionManager, StreamableHTTPASGIApp]:
    """Its run() must be active while the app serves. Without sessions, an agent goes on after the hub was started again."""
    server = _server(agents)
    server.streamable_http_app(stateless_http=True, json_response=True)
    return server.session_manager, StreamableHTTPASGIApp(server.session_manager)
