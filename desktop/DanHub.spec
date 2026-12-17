# -*- mode: python ; coding: utf-8 -*-
# PyInstaller: gera dist/DanHub/ (pasta com DanHub.exe). Rodar a partir de desktop/:
#   pyinstaller DanHub.spec --noconfirm
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
IS_WIN = sys.platform == "win32"

hidden = (
    collect_submodules("uvicorn")
    + collect_submodules("zeroconf")
    + collect_submodules("danhub")
    + collect_submodules("danhub_agent")
    + ["pystray", "PIL.Image", "multipart", "websockets.asyncio.client", "tkinter", "tkinter.messagebox"]
)
if IS_WIN:
    hidden += collect_submodules("pycaw") + ["comtypes", "comtypes.client", "pystray._win32"]

datas = [
    (str(ROOT / "server" / "danhub" / "static"), "danhub/static"),
    (str(ROOT / "desktop" / "assets"), "assets"),
] + collect_data_files("manuf")
build_json = ROOT / "server" / "danhub" / "_build.json"
if build_json.exists():
    datas.append((str(build_json), "danhub"))

a = Analysis(
    [str(ROOT / "desktop" / "danhub_desktop.py")],
    pathex=[str(ROOT / "server"), str(ROOT / "agent")],
    datas=datas,
    hiddenimports=hidden,
    excludes=["pytest", "matplotlib", "numpy", "scipy", "pandas"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="DanHub",
    icon=str(ROOT / "desktop" / "assets" / "danhub.ico"),
    console=False,
    version=str(ROOT / "desktop" / "version_info.txt") if (ROOT / "desktop" / "version_info.txt").exists() else None,
)
# Mesma aplicação em modo console: diagnóstico (mostra erros) e testes do build
exe_cli = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="DanHubCLI",
    icon=str(ROOT / "desktop" / "assets" / "danhub.ico"),
    console=True,
)
coll = COLLECT(exe, exe_cli, a.binaries, a.datas, name="DanHub")
