from __future__ import annotations

import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files


project_root = Path(sys.base_prefix)

hiddenimports = [
    "_tkinter",
    "tkinter.ttk",
    "tkinter.filedialog",
    "tkinter.messagebox",
    "tkinter.simpledialog",
]

datas = collect_data_files("tkinter")
for path in (project_root / "tcl").rglob("*"):
    if path.is_file():
        datas.append((str(path), str(Path("tcl") / path.relative_to(project_root / "tcl"))))

binaries = []
for dll_name in ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll"):
    dll_path = project_root / "DLLs" / dll_name
    if dll_path.exists():
        binaries.append((str(dll_path), "."))
