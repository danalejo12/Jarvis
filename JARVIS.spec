# -*- mode: python ; coding: utf-8 -*-
# Empaquetado de escritorio (Fase 12 Definitiva). --onedir (no --onefile):
# --onefile se auto-extrae a un temp dir en cada arranque (lento con un
# payload de este tamaño, y complica la asunción de sys.frozen en
# app/core/config.py) — --onedir deja JARVIS.exe directamente al lado de su
# propia carpeta, así .env/data/JARVIS_VAULT quedan editables junto al exe.

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[('app/ui/static', 'app/ui/static')],
    hiddenimports=[
        'faster_whisper',
        'ctranslate2',
        'webview.platforms.edgechromium',
        'webview.platforms.winforms',
        'pystray._win32',
        'PIL._tkinter_finder',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='JARVIS',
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
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='JARVIS',
)
