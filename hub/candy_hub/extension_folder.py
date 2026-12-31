"""Keeps a ready-to-load copy of the browser extension in one fixed place."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

from . import config

PARTS = ("*.js", "*.html", "*.css", "icons/*.png")  # the manifest goes last, so a half copy never looks new


def source() -> Path:
    if packed := getattr(sys, "_MEIPASS", None):
        return Path(packed) / "extension"
    return Path(__file__).parents[2] / "extension"


def folder() -> Path:
    return config.data_dir() / "extension"


def version(path: Path) -> str:
    try:
        found = json.loads((path / "manifest.json").read_text("utf-8")).get("version")
    except (OSError, ValueError, AttributeError):
        return ""
    return found if isinstance(found, str) else ""


def prepare() -> Path:
    """Copies what changed. Raises OSError when the folder can't be written."""
    origin, target = source(), folder()
    wanted = [path.relative_to(origin) for part in PARTS for path in sorted(origin.glob(part))] + [Path("manifest.json")]
    for name in wanted:
        ours = target / name
        if ours.is_file() and ours.read_bytes() == (origin / name).read_bytes():
            continue
        ours.parent.mkdir(parents=True, exist_ok=True)
        working = ours.with_name(ours.name + ".part")
        shutil.copyfile(origin / name, working)
        os.replace(working, ours)
    return target
