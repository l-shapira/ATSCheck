# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

datas = [('ats_checker\\data', 'ats_checker\\data')]
if os.path.isdir('.hf_cache'):
    datas.append(('.hf_cache', '.hf_cache'))
datas += collect_data_files('wordfreq')
datas += collect_data_files('pycountry')

hiddenimports = [
    'pdfplumber',
    'docx',
    'rapidfuzz',
    'requests',
    'bs4',
    'wordfreq',
    'pycountry',
    'win32com',
    'win32com.client',
    'pythoncom',
    'pywintypes',
    'sentence_transformers',
    'transformers',
    'huggingface_hub',
    'tokenizers',
    'safetensors',
    'torch',
    'ats_checker.interactive',
    'ats_checker.bestfit',
    'ats_checker.factgate',
    'ats_checker.fixes',
    'ats_checker.render',
    'ats_checker.report',
    'ats_checker.searchable',
    'ats_checker.concepts',
    'ats_checker.adjacency',
    'ats_checker.jd_parser',
    'ats_checker.fetcher',
    'ats_checker.taxonomy',
    'ats_checker.taxonomy.db',
    'ats_checker.taxonomy.match',
    'ats_checker.taxonomy.text',
] + collect_submodules('sentence_transformers')


a = Analysis(
    ['ats_checker_gui.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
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
