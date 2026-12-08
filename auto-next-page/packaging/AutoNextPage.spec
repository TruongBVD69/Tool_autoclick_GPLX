# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

from PyInstaller.utils.hooks.tcl_tk import tcltk_info


project_root = Path(SPECPATH).resolve().parent
src_dir = project_root / "src"
app_icon = project_root / "assets" / "AutoNextPage.ico"

if not tcltk_info.available:
    raise SystemExit("The build Python must include tkinter and Tcl/Tk.")

a = Analysis(
    [str(src_dir / "student_app.py")],
    pathex=[str(src_dir)],
    binaries=[],
    datas=[(str(app_icon), "assets"), (str(app_icon.with_suffix(".png")), "assets")],
    hiddenimports=[],
    excludes=["pytest", "tests"],
    noarchive=False,
    optimize=0,
)

for data_dir, startup_script in (("_tcl_data", "init.tcl"), ("_tk_data", "tk.tcl")):
    if not any(Path(name).parts == (data_dir, startup_script) for name, _, _ in a.datas):
        raise SystemExit(f"PyInstaller did not collect {data_dir}/{startup_script}.")

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    exclude_binaries=False,
    name="AutoNextPage",
    icon=str(app_icon),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
