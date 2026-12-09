# -*- mode: python ; coding: utf-8 -*-
# Appli Linux en dossier (onedir), emballée ensuite en AppImage par
# packaging/build_appimage.sh.
import os

from PyInstaller.utils.hooks import collect_data_files

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(SPECPATH, "launcher.py")],
    pathex=[ROOT],
    datas=[
        (os.path.join(ROOT, "connectiy.sh"), "."),
        (os.path.join(ROOT, "connectiy.conf"), "."),
    ] + collect_data_files("customtkinter"),
    hiddenimports=["reshare.backend.linux"],
    excludes=["reshare.backend.windows", "reshare.backend.ttlfix_windows", "winrt"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="reshare", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="reshare")
