# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller onedir spec for 싹싹김치 창분할 (SsakKimchi Window Split).

LGPL-3.0 준수를 위해 onedir(COLLECT) 형태로 패키징하여 설치 폴더 및 포터블 ZIP 내
PySide6/shiboken6/Qt 동적 라이브러리(.pyd/.dll)를 사용자가 직접 교체할 수 있게 한다.

Usage:
    pyinstaller --noconfirm build.spec
"""

import os
import shutil

block_cipher = None
_spec_dir = os.path.dirname(os.path.abspath(SPEC))

_datas = []
for fname in ("FREEWARE_LICENSE.txt", "THIRD_PARTY_NOTICES.md", "version.json"):
    fpath = os.path.join(_spec_dir, fname)
    if os.path.isfile(fpath):
        _datas.append((fpath, "."))

_licenses_dir = os.path.join(_spec_dir, "LICENSES")
if os.path.isdir(_licenses_dir):
    for fname in sorted(os.listdir(_licenses_dir)):
        fpath = os.path.join(_licenses_dir, fname)
        if os.path.isfile(fpath):
            _datas.append((fpath, "LICENSES"))

_assets_dir = os.path.join(_spec_dir, "app", "assets")
if os.path.isdir(_assets_dir):
    for fname in sorted(os.listdir(_assets_dir)):
        fpath = os.path.join(_assets_dir, fname)
        if os.path.isfile(fpath):
            _datas.append((fpath, os.path.join("app", "assets")))

_icon_path = os.path.join(_assets_dir, "app_icon.ico")
_version_file = os.path.join(_spec_dir, "file_version_info.txt")

a = Analysis(
    ["main.py"],
    pathex=[_spec_dir],
    binaries=[],
    datas=_datas,
    hiddenimports=[
        "PySide6.QtCore",
        "PySide6.QtGui",
        "PySide6.QtWidgets",
        "PySide6.QtNetwork",
        "PySide6.QtSvg",
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "unittest",
        "pytest",
        "matplotlib",
        "numpy",
        "scipy",
        "pandas",
        "PySide6.QtWebEngineCore",
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtQuick",
        "PySide6.QtQml",
        "PySide6.Qt3DCore",
        "PySide6.QtMultimedia",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# 쓰지 않는 Qt 부품은 넣지 않는다. Qt Virtual Keyboard 는 GPL 전용(LGPL 아님)이라 배포할 수 없고,
# Qml/Quick 은 그 부품만 쓰며, Qt PDF 와 opengl32sw(Mesa)는 이 앱이 쓰지 않는다.
_DROP = ("qt6virtualkeyboard", "qtvirtualkeyboardplugin", "qt6qml", "qt6quick",
         "qt6pdf", "qpdf.dll", "opengl32sw")


def _keep(entry):
    return not os.path.basename(entry[0]).lower().startswith(_DROP)


a.binaries = [e for e in a.binaries if _keep(e)]
a.datas = [e for e in a.datas if _keep(e)]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SsakKimchiWindowSplit",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=_icon_path if os.path.isfile(_icon_path) else None,
    version=_version_file if os.path.isfile(_version_file) else None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="SsakKimchiWindowSplit",
)

# n11: 포터블 배포본(onedir 루트) 최상위에도 THIRD_PARTY_NOTICES.md, FREEWARE_LICENSE.txt, LICENSES/ 복사
_out_dir = os.path.join(DISTPATH, "SsakKimchiWindowSplit")
if os.path.isdir(_out_dir):
    for _fname in ("FREEWARE_LICENSE.txt", "THIRD_PARTY_NOTICES.md"):
        _src = os.path.join(_spec_dir, _fname)
        if os.path.isfile(_src):
            shutil.copy2(_src, os.path.join(_out_dir, _fname))
    if os.path.isdir(_licenses_dir):
        shutil.copytree(
            _licenses_dir,
            os.path.join(_out_dir, "LICENSES"),
            dirs_exist_ok=True,
        )
