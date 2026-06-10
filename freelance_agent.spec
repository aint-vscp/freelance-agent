# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller spec file for Freelance Auto-Agent.
Builds a single-file Windows executable.
"""

import sys
from pathlib import Path

block_cipher = None

# Collect all source files
src_path = Path('src')
datas = []

# Add any data files if needed
# datas.append(('assets', 'assets'))

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=[
        'src',
        'src.config',
        'src.config.settings',
        'src.core',
        'src.core.brain',
        'src.core.template_parser',
        'src.email',
        'src.email.handler',
        'src.onboarding',
        'src.onboarding.wizard',
        'src.scheduler',
        'src.scheduler.worker',
        'src.gui',
        'src.gui.app',
        # External dependencies
        'ollama',
        'customtkinter',
        'PIL',
        'docx',
        'reportlab',
        'imap_tools',
        'apscheduler',
        'plyer',
        'plyer.platforms.win.notification',
        'keyring',
        'keyring.backends.Windows',
        'pydantic',
        'pydantic_settings',
        'httpx',
        'psutil',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='FreelanceAutoAgent',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # No console window
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=None,  # Add icon path here: icon='assets/icon.ico'
)
