"""The window's side of the browser line: service, bridge and the new buttons in the screens."""

import pytest
from PySide6.QtGui import QGuiApplication

from candy_hub import extension_folder
from candy_hub.access import Access
from candy_hub.app import bridge as bridge_module
from candy_hub.app.bridge import Bridge
from candy_hub.service import Hub
from conftest import pump
from helpers import FakeDownload, Manual, make_worker
from test_app_qml import items, one, ready, run, settle, warnings, window  # noqa: F401  (fixtures)

pytestmark = pytest.mark.usefixtures("free_space")


class FakeLink:
    def __init__(self, here=()):
        self.here, self.sent = list(here), []

    def connected(self):
        return self.here

    def send(self, command, **more):
        self.sent.append(command)
        return bool(self.here)


def make_hub(library, link=None):
    return Hub(library, make_worker(library, FakeDownload()), Access(library), link or FakeLink())


def test_tell_browser_sends_the_command(library):
    link = FakeLink([1])
    make_hub(library, link).tell_browser("check")
    assert link.sent == ["check"]


def test_tell_browser_says_when_none_is_connected(library):
    with pytest.raises(ValueError, match="not connected"):
        make_hub(library).tell_browser("check")


def test_state_says_which_browsers_are_here(library):
    first = library.add_client("Chrome", "a")
    library.add_client("Edge", "b")
    clients = make_hub(library, FakeLink([first])).state()["clients"]
    assert [(c["name"], c["here"]) for c in clients] == [("Chrome", True), ("Edge", False)]


def test_the_hub_offers_the_version_of_its_copy_of_the_extension(library):
    hub = make_hub(library)
    assert hub.link.newest_version() == ""
    extension_folder.prepare()
    assert hub.link.newest_version() == extension_folder.version(extension_folder.source()) != ""


@pytest.fixture
def opened(monkeypatch):
    done = []
    monkeypatch.setattr(bridge_module.QDesktopServices, "openUrl", done.append)
    return done


def bridge_with(qapp, library, link):
    bridge = Bridge(make_hub(library, link), Manual(auto=True))
    heard = []
    bridge.said.connect(lambda text, bad: heard.append((text, bad)))
    return bridge, heard


@pytest.mark.parametrize("command", ["check", "import", "stop"])
def test_bridge_passes_on_what_the_browser_may_be_told(qapp, library, command):
    link = FakeLink([1])
    bridge, heard = bridge_with(qapp, library, link)
    bridge.tellBrowser(command)
    assert link.sent == [command] and not any(bad for _, bad in heard)


@pytest.mark.parametrize("command", ["update", "login", "format", ""])
def test_bridge_passes_nothing_else_to_the_browser(qapp, library, command):
    link = FakeLink([1])
    bridge_with(qapp, library, link)[0].tellBrowser(command)
    assert link.sent == []


def test_bridge_says_why_the_browser_could_not_be_told(qapp, library):
    bridge, heard = bridge_with(qapp, library, FakeLink())
    bridge.tellBrowser("check")
    assert len(heard) == 1 and "not connected" in heard[0][0] and heard[0][1] is True


def test_copy_text_fills_the_clipboard_and_says_so(qapp, library):
    bridge, heard = bridge_with(qapp, library, FakeLink())
    bridge.copyText("chrome://extensions", "Copied")
    assert QGuiApplication.clipboard().text() == "chrome://extensions" and heard == [("Copied", False)]


def test_the_extension_folder_is_named_and_opened(qapp, library, opened):
    bridge, _ = bridge_with(qapp, library, FakeLink())
    assert bridge.extensionFolder == str(extension_folder.folder())
    bridge.openExtensionFolder()
    assert [url.toLocalFile() for url in opened] == [extension_folder.folder().as_posix()]


def buttons(desktop):
    found = {}
    for button in items(desktop.window.contentItem(), "Press"):
        found.setdefault(button.property("text"), button)
    return found


def go(qapp, desktop, place):
    run(one(desktop, "Sidebar"), f"window.go('{place}')")
    settle(qapp)


def shown(desktop, *names):
    found = buttons(desktop)
    return [name for name in names if name in found and found[name].isVisible()]


def test_the_window_copies_the_extension_when_it_starts(qapp, window, warnings):
    window()
    pump(qapp, lambda: (extension_folder.folder() / "manifest.json").is_file())


def test_settings_offers_the_steps_to_add_the_extension(qapp, window, warnings):
    desktop = window()
    ready(qapp, desktop, 0)
    go(qapp, desktop, "settings")
    assert shown(desktop, "Chrome", "Edge", "Copy path") == ["Chrome", "Edge", "Copy path"]
    buttons(desktop)["Copy path"].clicked.emit()
    assert QGuiApplication.clipboard().text() == str(extension_folder.folder())
    buttons(desktop)["Edge"].clicked.emit()
    assert QGuiApplication.clipboard().text() == "edge://extensions"
    assert warnings == []


def test_settings_hides_the_steps_once_a_browser_is_paired(qapp, window, warnings, library):
    library.add_client("Chrome", "made-up-hash")
    desktop = window()
    ready(qapp, desktop, 0)
    go(qapp, desktop, "settings")
    assert shown(desktop, "Copy path") == []
    buttons(desktop)["Add it to another browser"].clicked.emit()
    settle(qapp)
    assert shown(desktop, "Copy path") == ["Copy path"]
    assert warnings == []


def saved_section(qapp, window, library, *, paired=True, here=False, report=""):
    if paired:
        client = library.add_client("Chrome", "made-up-hash")
    if report:
        library.set("report", '{"kind": "import", "text": "%s", "at": 1}' % report)
    desktop = window()
    desktop.hub.link.connected = lambda: [client] if here else []
    sent = []
    desktop.hub.link.send = lambda command, **more: sent.append(command) or True
    # A look that began before the fake browser was set up may still be running, so ask until it shows.
    pump(qapp, lambda: desktop.bridge.look() or [c["here"] for c in desktop.bridge._state.get("clients", [])] == ([here] if paired else []))
    ready(qapp, desktop, 0)
    go(qapp, desktop, "downloads")
    return desktop, sent


def test_downloads_offers_no_saved_buttons_without_a_browser(qapp, window, warnings, library):
    desktop, _ = saved_section(qapp, window, library, paired=False)
    assert shown(desktop, "Check now", "Import everything", "Stop") == []
    assert warnings == []


@pytest.mark.parametrize("here", [False, True])
def test_downloads_enables_check_and_import_only_while_the_browser_is_here(qapp, window, warnings, library, here):
    desktop, sent = saved_section(qapp, window, library, here=here)
    assert shown(desktop, "Check now", "Import everything", "Stop") == ["Check now", "Import everything"]
    assert [buttons(desktop)[name].isEnabled() for name in ("Check now", "Import everything")] == [here, here]
    if here:
        for name in ("Check now", "Import everything"):
            buttons(desktop)[name].clicked.emit()
        pump(qapp, lambda: len(sent) == 2)
        assert sorted(sent) == ["check", "import"]
    assert warnings == []


def test_downloads_offers_stop_during_an_import(qapp, window, warnings, library):
    desktop, sent = saved_section(qapp, window, library, here=True, report="Reading your lists")
    assert shown(desktop, "Check now", "Import everything", "Stop") == ["Stop"]
    buttons(desktop)["Stop"].clicked.emit()
    pump(qapp, lambda: sent == ["stop"])
    assert warnings == []
