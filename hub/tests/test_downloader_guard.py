"""While yt-dlp runs, its thread only reaches the internet, not this PC or the home network."""

import _socket
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yt_dlp

from candy_hub import config, downloader
from candy_hub.downloader import GiveUp

REAL_YDL = yt_dlp.YoutubeDL
REFUSED = "inside the home network"
REASON = "in the home network, so it was not opened"


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    for name in ("http_proxy", "https_proxy", "all_proxy", "ftp_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.upper(), raising=False)


@pytest.fixture
def real_ytdlp(monkeypatch):
    monkeypatch.setattr(yt_dlp, "YoutubeDL", REAL_YDL)
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    monkeypatch.setattr(config, "js_runtimes", lambda: {})


@pytest.fixture
def server():
    """Starts web servers on this PC; each notes what it was asked for."""
    made = []

    def start(redirect=""):
        hits = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(self.path)
                if redirect:
                    self.send_response(302)
                    self.send_header("Location", redirect)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Type", "video/mp4")
                self.send_header("Content-Length", "100")
                self.end_headers()
                self.wfile.write(b"x" * 100)

            do_HEAD = do_GET

            def log_message(self, *args):
                pass

        web = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=web.serve_forever, args=(0.05,), daemon=True).start()
        made.append(web)
        return web.server_port, hits

    yield start
    for web in made:
        web.shutdown()
        web.server_close()


def connect(address, port=9):
    """A UDP "connection" sends nothing, and the plain socket class is not the one the tests fence in."""
    family = _socket.AF_INET6 if ":" in address else _socket.AF_INET
    sock = _socket.socket(family, _socket.SOCK_DGRAM)
    try:
        if family == _socket.AF_INET6:
            sock.setsockopt(_socket.IPPROTO_IPV6, _socket.IPV6_V6ONLY, 0)
        sock.connect((address, port))
    finally:
        sock.close()


def save(url, folder):
    return downloader.download(url, folder, ["generic"], lambda done: None, site="the site")


@pytest.mark.parametrize("address", ["127.0.0.1", "127.8.9.1", "0.0.0.0", "10.1.2.3", "172.16.0.1", "192.168.1.1",
                                     "169.254.169.254", "100.64.0.1", "::1", "::", "fc00::1", "fd12:3456::1", "fe80::1",
                                     "::ffff:127.0.0.1", "::ffff:192.168.1.1", "::ffff:10.0.0.1"])
def test_an_address_on_this_pc_or_in_the_home_network_is_refused(address):
    with downloader._outside_only(), pytest.raises(OSError, match=REFUSED):
        connect(address)


@pytest.mark.parametrize("address", ["8.8.8.8", "2606:4700:4700::1111", "::ffff:8.8.8.8"])
def test_an_address_on_the_internet_is_not_refused(address):
    with downloader._outside_only():
        try:
            connect(address)
        except OSError as error:  # a PC without a network, or without IPv6
            assert REFUSED not in str(error)


def test_a_name_that_was_not_looked_up_is_refused():
    with downloader._outside_only(), pytest.raises(OSError, match=REFUSED):
        connect("localhost")


def test_the_guard_not_the_tests_own_fence_stops_a_real_connection(server):
    port, hits = server()
    socket.create_connection(("127.0.0.1", port), timeout=5).close()  # the tests allow this one
    with downloader._outside_only(), pytest.raises(OSError, match=REFUSED):
        socket.create_connection(("127.0.0.1", port), timeout=5)
    socket.create_connection(("127.0.0.1", port), timeout=5).close()


def test_the_guard_is_off_again_after_an_error(server):
    port, _ = server()
    with pytest.raises(KeyError):
        with downloader._outside_only():
            raise KeyError("broken")
    socket.create_connection(("127.0.0.1", port), timeout=5).close()


def test_other_threads_stay_free_while_a_download_runs(server):
    port, _ = server()
    got = []

    def other():
        socket.create_connection(("127.0.0.1", port), timeout=5).close()
        got.append("connected")

    with downloader._outside_only():
        thread = threading.Thread(target=other)
        thread.start()
        thread.join(10)
    assert got == ["connected"]


def test_without_the_guard_the_local_video_would_be_saved(real_ytdlp, server, tmp_path, monkeypatch):
    """The control for the tests below: it is the guard that stops them."""
    port, hits = server()
    monkeypatch.setattr(downloader, "_proxies", lambda: {("127.0.0.1", port)})
    assert save(f"http://127.0.0.1:{port}/v.mp4", tmp_path).path.stat().st_size == 100
    assert hits


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "[::1]"])
def test_a_link_to_this_pc_is_given_up_before_anything_is_asked(real_ytdlp, server, tmp_path, host):
    port, hits = server()
    with pytest.raises(GiveUp, match=REASON):
        save(f"http://{host}:{port}/v.mp4", tmp_path)
    assert hits == []


def test_a_name_that_leads_into_the_home_network_is_given_up(real_ytdlp, server, tmp_path, monkeypatch):
    port, hits = server()
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *args, **kwargs:
                        real("127.0.0.1" if host == "router.example" else host, *args, **kwargs))
    with pytest.raises(GiveUp, match=REASON):
        save(f"http://router.example:{port}/v.mp4", tmp_path)
    assert hits == []


def test_a_redirect_into_the_home_network_is_not_followed(real_ytdlp, server, tmp_path, monkeypatch):
    inside, inside_hits = server()
    entry, entry_hits = server(redirect=f"http://127.0.0.1:{inside}/secret.mp4")
    monkeypatch.setattr(downloader, "_proxies", lambda: {("127.0.0.1", entry)})  # let the first server stand for the internet
    with pytest.raises(GiveUp, match=REASON):
        save(f"http://127.0.0.1:{entry}/v.mp4", tmp_path)
    assert entry_hits and inside_hits == []


def test_asking_who_posted_and_whether_it_answers_are_guarded_too(real_ytdlp, server):
    port, hits = server()
    url = f"http://127.0.0.1:{port}/v.mp4"
    with pytest.raises(GiveUp, match=REASON):
        downloader.find_creator(url, ["generic"])
    assert downloader.answers(url, ["generic"]) is True  # given up on counts as an answer
    assert hits == []
    socket.create_connection(("127.0.0.1", port), timeout=5).close()  # and the guard is off again


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_the_users_own_proxy_on_this_pc_is_used(real_ytdlp, server, tmp_path, monkeypatch, host):
    port, hits = server()
    monkeypatch.setenv("http_proxy", f"http://{host}:{port}")
    assert save("http://video.example/v.mp4", tmp_path).path.is_file()
    assert hits[0] == "http://video.example/v.mp4"


def test_the_users_own_proxy_given_by_name_is_used(real_ytdlp, server, tmp_path, monkeypatch):
    port, hits = server()
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *args, **kwargs:
                        real("127.0.0.1" if host == "myproxy.lan" else host, *args, **kwargs))
    monkeypatch.setenv("http_proxy", f"http://myproxy.lan:{port}")
    assert save("http://video.example/v.mp4", tmp_path).path.is_file()


def test_a_proxy_written_without_its_port_is_used(monkeypatch):
    monkeypatch.setenv("http_proxy", "http://192.168.1.5")  # port 80
    with downloader._outside_only():
        try:
            connect("192.168.1.5", 80)
        except OSError as error:
            assert REFUSED not in str(error)


def test_only_the_proxys_own_port_is_open(monkeypatch):
    monkeypatch.setenv("http_proxy", "http://192.168.1.5:3128")
    with downloader._outside_only(), pytest.raises(OSError, match=REFUSED):
        connect("192.168.1.5", 80)
