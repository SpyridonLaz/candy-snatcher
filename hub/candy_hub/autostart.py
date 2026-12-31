"""Start with Windows, for this user only."""

from __future__ import annotations

import sys
from pathlib import Path

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "Candy Snatcher"


def command() -> str:
    folder = Path(sys.executable).parent
    launcher = folder / "candy-snatcher.exe"
    if launcher.is_file():
        return f'"{launcher}" --background'
    return f'"{folder / "pythonw.exe"}" -m candy_hub --background'


def enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, NAME)[0] == command()
    except OSError:
        return False


def set_enabled(wanted: bool) -> None:
    if sys.platform != "win32":
        raise OSError("only available on Windows")
    import winreg

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if wanted:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(key, NAME)
            except FileNotFoundError:
                pass
