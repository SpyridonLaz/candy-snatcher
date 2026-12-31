"""extension_folder.py: the ready-to-load copy of the extension."""

import json
import os
import re

import pytest

from candy_hub import extension_folder


@pytest.fixture
def origin(tmp_path, monkeypatch):
    folder = tmp_path / "shipped"
    for name, text in {"manifest.json": '{"version": "1.2.3"}', "a.js": "a", "popup.html": "h", "s.css": "c",
                       "icons/16.png": "p", "tests/a.test.js": "t", "node_modules/x/index.js": "n",
                       "package.json": "{}", "package-lock.json": "{}", "notes.md": "m"}.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, "utf-8")
    monkeypatch.setattr(extension_folder, "source", lambda: folder)
    return folder


def files(folder):
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())


def test_prepare_copies_the_extension_but_no_tests_or_modules(origin, tmp_path):
    target = extension_folder.prepare()
    assert target == tmp_path / "home" / "extension"
    assert files(target) == ["a.js", "icons/16.png", "manifest.json", "popup.html", "s.css"]


def test_prepare_replaces_the_manifest_last(origin, monkeypatch):
    order = []
    real = os.replace
    monkeypatch.setattr(extension_folder.os, "replace", lambda a, b: order.append(b.name) or real(a, b))
    extension_folder.prepare()
    assert len(order) == 5 and order[-1] == "manifest.json"


def test_prepare_copies_only_what_changed(origin, monkeypatch):
    extension_folder.prepare()
    (origin / "a.js").write_text("changed", "utf-8")
    order = []
    real = os.replace
    monkeypatch.setattr(extension_folder.os, "replace", lambda a, b: order.append(b.name) or real(a, b))
    target = extension_folder.prepare()
    assert order == ["a.js"] and (target / "a.js").read_text("utf-8") == "changed"


def test_prepare_raises_when_the_folder_cannot_be_written(origin, tmp_path):
    (tmp_path / "home").mkdir(exist_ok=True)
    (tmp_path / "home" / "extension").write_text("a file in the way", "utf-8")
    with pytest.raises(OSError):
        extension_folder.prepare()


@pytest.mark.parametrize("manifest, version", [('{"version": "2.0"}', "2.0"), ('{"version": 2}', ""), ("{}", ""),
                                               ("[]", ""), ("broken", ""), (None, "")])
def test_version_is_empty_when_it_cannot_be_read(tmp_path, manifest, version):
    if manifest is not None:
        (tmp_path / "manifest.json").write_text(manifest, "utf-8")
    assert extension_folder.version(tmp_path) == version


def test_the_shipped_copy_holds_every_file_the_extension_names():
    target = extension_folder.prepare()
    manifest = json.loads((target / "manifest.json").read_text("utf-8"))
    named = [manifest["background"]["service_worker"], manifest["action"]["default_popup"], *manifest.get("icons", {}).values()]
    background = (target / "background.js").read_text("utf-8")
    for call in re.findall(r"importScripts\(([^)]*)\)", background):
        named += re.findall(r'"([^"]+)"', call)
    for script in target.glob("*.js"):
        named += re.findall(r'files:\s*\[\s*"([^"]+)"', script.read_text("utf-8"))
    for page in target.glob("*.html"):
        named += re.findall(r'(?:src|href)="([^":]+\.(?:js|css|png))"', page.read_text("utf-8"))
    assert [name for name in named if not (target / name).is_file()] == []
    assert not (target / "tests").exists() and not (target / "node_modules").exists()
