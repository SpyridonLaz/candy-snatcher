"""Starts the hub: downloads, the connection for the extension and for agents, and the window."""

from __future__ import annotations

import argparse
import faulthandler
import logging
import os
import socket
import threading
import time
from logging.handlers import RotatingFileHandler

import uvicorn

from . import config
from .access import Access
from .agent import gemini
from .link import Link
from .library import Library
from .service import Hub
from .web import create_app
from .worker import Worker


log = logging.getLogger(__name__)


def claim_port() -> socket.socket | None:
    """Bind first, so a second start can tell that the hub is already running."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        server.bind((config.HOST, config.PORT))
    except OSError:
        server.close()
        return None
    return server


def main() -> None:
    parser = argparse.ArgumentParser(prog="candy-snatcher")
    parser.add_argument("--background", action="store_true", help="start without showing the window")
    parser.add_argument("--headless", action="store_true", help="run without a window or tray icon (for testing)")
    parser.add_argument("--quit", action="store_true", help="stop the running copy and wait for it (used by the installer)")
    options = parser.parse_args()

    server_socket = claim_port()
    if options.quit:
        if server_socket is None:
            from .app import desktop

            until = time.time() + 45
            if desktop.ask_to_quit():
                while time.time() < until and (server_socket := claim_port()) is None:
                    time.sleep(0.5)
        if server_socket:
            server_socket.close()
        return
    if server_socket is None:
        if not options.background:
            from .app import desktop

            desktop.ask_to_show()
        return

    folder = config.data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(folder / "hub.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(handlers=[handler], level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    crashes = (folder / "crash.log").open("a", encoding="utf-8")  # where a crash of Qt or another part happened; stays open
    faulthandler.enable(crashes)
    threading.Thread(target=gemini.clean, name="clean", daemon=True).start()
    library = Library(folder / "library.db")
    worker = Worker(library)
    access = Access(library)
    link = Link(library, access)
    worker.ask_login = lambda site: link.send("login", site=site)
    hub = Hub(library, worker, access, link)
    window = None
    if not options.headless:
        try:
            from .app import desktop

            window = desktop.Desktop(hub)
        except Exception:
            log.exception("The window could not be opened, so the hub stops")
            library.close()
            logging.shutdown()
            os._exit(1)
    app = create_app(library, worker, access, window.ring if window else lambda: None, link, hub.agents)
    # log_config=None: under pythonw there is no console for uvicorn's own loggers.
    server = uvicorn.Server(
        uvicorn.Config(
            app, log_config=None, access_log=False, server_header=False, proxy_headers=False, timeout_graceful_shutdown=3
        )
    )
    web = threading.Thread(target=server.run, kwargs={"sockets": [server_socket]}, name="web")
    web.start()
    worker.start()

    try:
        if window:
            window.run(hidden=options.background)
        else:
            while web.is_alive():
                time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    except Exception:
        log.exception("The window failed, so the hub stops")
    finally:
        for name, one in (("voice conversation", hub.voice), ("chat", hub.chat)):  # the microphone first
            try:
                one.close()
            except Exception:
                log.exception("The %s did not end as it should", name)
        # Downloads first: while the port is held, no second hub can open the same library.
        if not worker.stop():
            log.warning("A download did not end in time; it starts again next time")
        server.should_exit = True
        web.join(10)
        library.close()
        logging.shutdown()
        # Nothing may keep the hub alive without its icon.
        os._exit(0)


if __name__ == "__main__":
    main()
