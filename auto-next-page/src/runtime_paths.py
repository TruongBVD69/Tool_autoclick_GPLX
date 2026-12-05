from __future__ import annotations

import os
import sys
from pathlib import Path


def app_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def local_data_root() -> Path:
    return Path(os.environ["LOCALAPPDATA"]) / "AutoNextPage"


def settings_root() -> Path:
    root = app_root()
    if getattr(sys, "frozen", False) and (root / "installed.ini").is_file():
        return local_data_root()
    return root


def bundled_resource(*parts: str) -> Path:
    base = Path(getattr(sys, "_MEIPASS", app_root()))
    return base.joinpath(*parts)
