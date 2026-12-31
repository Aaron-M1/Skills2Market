"""Open the app when the user signs in to Windows (the same per-user list Task Manager shows under Startup apps)."""
from __future__ import annotations

import sys
from pathlib import Path

from skills2market.config import REPO_ROOT

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "Skills2Market"


def command() -> str:
    python = Path(sys.executable).with_name("pythonw.exe")
    return f'"{python if python.exists() else sys.executable}" "{REPO_ROOT / "skills2market.pyw"}"'


def supported() -> bool:
    return sys.platform.startswith("win")


def is_on() -> bool:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as key:
            return bool(winreg.QueryValueEx(key, NAME)[0])
    except OSError:
        return False


def turn(on: bool) -> None:
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as key:
        if on:
            winreg.SetValueEx(key, NAME, 0, winreg.REG_SZ, command())
        elif is_on():
            winreg.DeleteValue(key, NAME)
