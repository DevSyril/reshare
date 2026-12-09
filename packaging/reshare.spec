# -*- mode: python ; coding: utf-8 -*-
# Exe Windows : python packaging/fetch_windivert.py packaging/windivert
#               pyinstaller packaging/reshare.spec
import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
WD = os.path.join(SPECPATH, "windivert")

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[ROOT],
    binaries=[
        (os.path.join(WD, "WinDivert.dll"), "."),
        (os.path.join(WD, "WinDivert64.sys"), "."),
    ],
    datas=collect_data_files("customtkinter"),
    hiddenimports=collect_submodules("winrt") + [
        "reshare.backend.windows",
        "reshare.backend.ttlfix_windows",
    ],
    excludes=["reshare.backend.linux"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="Reshare",
    console=False,
    uac_admin=True,
    upx=False,
)
