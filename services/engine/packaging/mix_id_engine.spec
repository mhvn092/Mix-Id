# -*- mode: python ; coding: utf-8 -*-
"""Build a single-file Mix-ID engine sidecar for the Flutter desktop bundles."""

import os

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

entry_script = os.path.join(SPECPATH, "engine_entry.py")

datas = [
    (os.path.join(SPECPATH, "..", "src", "mix_id_engine", "static"), "mix_id_engine/static"),
]
binaries = []
hiddenimports = collect_submodules("mix_id_engine")

# These packages are imported dynamically (entry points, optional backends, scrapers).
for package in (
    "acoustid",
    "fastapi",
    "google_auth_oauthlib",
    "googleapiclient",
    "httpx",
    "keyring",
    "send2trash",
    "shazamio",
    "trafilatura",
    "uvicorn",
    "yt_dlp",
    "zeroconf",
):
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(package)
    except Exception:
        continue
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

for dist in (
    "mix-id-engine",
    "fastapi",
    "google-api-python-client",
    "google-auth-oauthlib",
    "httpx",
    "keyring",
    "pydantic",
    "trafilatura",
    "uvicorn",
    "yt-dlp",
    "zeroconf",
):
    try:
        datas += copy_metadata(dist)
    except Exception:
        pass

a = Analysis(
    [entry_script],
    pathex=["src"],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "PyQt5", "PySide6", "matplotlib", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="mix-id-engine",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
