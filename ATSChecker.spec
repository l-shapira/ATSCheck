# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['ats_checker_gui.py'],
    pathex=[],
    binaries=[],
    datas=[('ats_checker\\data', 'ats_checker\\data')],
    hiddenimports=['pdfplumber', 'docx', 'rapidfuzz', 'requests', 'bs4', 'ats_checker.interactive', 'ats_checker.bestfit', 'ats_checker.factgate', 'ats_checker.fixes'],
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
    a.binaries,
    a.datas,
    [],
    name='ATSChecker',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
