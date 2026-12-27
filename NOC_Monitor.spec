# -*- mode: python ; coding: utf-8 -*-
"""Build do NOC Monitor v2 (PyInstaller, modo pasta/onedir).

Diferenças para o spec antigo:
- sem UPX (evita falso positivo de antivírus e DLL do Qt corrompida);
- config.json NÃO vai embutido: ele fica ao lado do .exe, editável pelo
  operador sem recompilar. O build_windows.bat copia o arquivo para dist/.
- settings.example.json acompanha o pacote como referência.
"""
import os

datas = []
if os.path.exists("settings.example.json"):
    datas.append(("settings.example.json", "."))
if os.path.exists("README.md"):
    datas.append(("README.md", "."))
if os.path.exists("assets/icon.png"):
    datas.append(("assets/icon.png", "assets"))
if os.path.exists("assets/icon.ico"):
    datas.append(("assets/icon.ico", "assets"))

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["PyQt5", "PyQt6", "PySide2", "pandas", "openpyxl"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="NOC_Monitor",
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
    icon="assets/icon.ico" if os.path.exists("assets/icon.ico") else None,
    version="version_info.txt" if os.path.exists("version_info.txt") else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="NOC_Monitor",
)
