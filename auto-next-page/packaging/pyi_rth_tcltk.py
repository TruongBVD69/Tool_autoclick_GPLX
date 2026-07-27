from __future__ import annotations

import os
import sys
from pathlib import Path


def _bundle_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(sys.base_prefix)


root = _bundle_root()
for env_name, folder in (("TCL_LIBRARY", "tcl/tcl8.6"), ("TK_LIBRARY", "tcl/tk8.6")):
    candidate = root / folder
    if candidate.exists() and not os.environ.get(env_name):
        os.environ[env_name] = str(candidate)
