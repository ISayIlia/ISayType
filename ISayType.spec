# -*- mode: python ; coding: utf-8 -*-
import os
from PyInstaller.utils.hooks import collect_all

datas = []
binaries = []
hiddenimports = ['tinyasr_engine']

# Lightweight core distribution:
# Whisper models (Hugging Face) and NVIDIA CUDA runtime (PyPI) are downloaded on demand.
for pkg in ['faster_whisper', 'ctranslate2', 'sounddevice', 'pyperclip', 'keyboard']:
    tmp_ret = collect_all(pkg)
    datas += tmp_ret[0]
    binaries += tmp_ret[1]
    hiddenimports += tmp_ret[2]

conda_lib_bin = os.path.expanduser(r'~\miniconda3\envs\music_finder\Library\bin')
if os.path.exists(conda_lib_bin):
    for f in os.listdir(conda_lib_bin):
        if f.lower().endswith('.dll'):
            binaries.append((os.path.join(conda_lib_bin, f), '.'))

if os.path.isfile('tinyasr.dll'):
    binaries.append(('tinyasr.dll', '.'))

if os.path.isfile('app_icon.ico'):
    datas.append(('app_icon.ico', '.'))
if os.path.isfile('app_icon.png'):
    datas.append(('app_icon.png', '.'))

excludes = [
    'matplotlib', 'scipy', 'torch', 'torchvision', 'torchaudio',
    'IPython', 'streamlit', 'notebook',
    'nvidia', 'nvidia.cublas', 'nvidia.cudnn', 'nvidia.cuda_runtime',
]

pathex_dirs = ['.']
if os.path.exists(conda_lib_bin):
    pathex_dirs.append(conda_lib_bin)

a = Analysis(
    ['main.py'],
    pathex=pathex_dirs,
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='ISayType',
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
    icon='app_icon.ico'
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='ISayType',
)
