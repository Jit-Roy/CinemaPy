# -*- mode: python ; coding: utf-8 -*-

import os
import shutil
from PyInstaller.utils.hooks import collect_all

datas = [('assets', 'assets')]
binaries = []
hiddenimports = []


def _find_build_ffmpeg():
    candidates = [
        os.environ.get('CINEMAPY_FFMPEG_PATH'),
        os.path.join('vendor', 'ffmpeg', 'bin', 'ffmpeg.exe'),
        os.path.join('vendor', 'ffmpeg', 'ffmpeg.exe'),
        os.path.join('bin', 'ffmpeg.exe'),
        'ffmpeg.exe',
        shutil.which('ffmpeg'),
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return os.path.abspath(path)
    return None


_ffmpeg_exe = _find_build_ffmpeg()
if not _ffmpeg_exe:
    raise FileNotFoundError(
        "ffmpeg.exe not found for release packaging! Place ffmpeg.exe in bin/ or vendor/ffmpeg/, "
        "add ffmpeg to PATH, or set CINEMAPY_FFMPEG_PATH."
    )
binaries.append((_ffmpeg_exe, '.'))
_ffprobe_exe = os.path.join(os.path.dirname(_ffmpeg_exe), 'ffprobe.exe')
if os.path.isfile(_ffprobe_exe):
    binaries.append((_ffprobe_exe, '.'))

tmp_ret = collect_all('curl_cffi')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

tmp_ret = collect_all('yt_dlp')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]

UNUSED_QT_MODULES = [
    'PySide6.QtWebEngineCore',
    'PySide6.QtWebEngineWidgets',
    'PySide6.QtWebEngineQuick',
    'PySide6.QtQuick',
    'PySide6.QtQuickWidgets',
    'PySide6.QtQuickControls2',
    'PySide6.QtQuick3D',
    'PySide6.QtQml',
    'PySide6.QtPdf',
    'PySide6.QtPdfWidgets',
    'PySide6.QtDesigner',
    'PySide6.Qt3DCore',
    'PySide6.Qt3DRender',
    'PySide6.Qt3DInput',
    'PySide6.Qt3DLogic',
    'PySide6.Qt3DExtras',
    'PySide6.Qt3DAnimation',
    'PySide6.QtGraphs',
    'PySide6.QtCharts',
    'PySide6.QtMultimedia',
    'PySide6.QtMultimediaWidgets',
    'PySide6.QtPositioning',
    'PySide6.QtLocation',
    'PySide6.QtSensors',
    'PySide6.QtSerialPort',
    'PySide6.QtBluetooth',
    'PySide6.QtNfc',
    'PySide6.QtSql',
    'PySide6.QtTest',
    'PySide6.QtXml',
    'PySide6.QtOpenGL',
    'PySide6.QtOpenGLWidgets',
    'PySide6.QtRemoteObjects',
    'PySide6.QtScxml',
    'PySide6.QtStateMachine',
    'PySide6.QtDataVisualization',
    'PySide6.QtHttpServer',
    'PySide6.QtWebSockets',
    'PySide6.QtWebChannel',
    'PySide6.QtHelp',
    'PySide6.QtUiTools',
    'PySide6.QtPrintSupport',
]

a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'PyQt5', 'PyQt6', 'PySide2',
        'playwright', 'dotenv', 'python-dotenv',
        'torch', 'pandas', 'scipy', 'numpy', 'matplotlib',
        'IPython', 'jupyter', 'tkinter', '_tkinter',
        'pyarrow', 'PIL', 'Pillow', 'lxml', 'zmq', 'tornado', 'mkl',
        'pytest', 'pydoc',
        *UNUSED_QT_MODULES,
    ],
    noarchive=False,
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='CinemaPy',
    debug=False,
    icon='assets/icons/app_icon.ico',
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
    name='CinemaPy',
)
