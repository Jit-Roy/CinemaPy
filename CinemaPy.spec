# -*- mode: python ; coding: utf-8 -*-

import os
from pathlib import Path
import shutil
import sys

import pefile
from PyInstaller.utils.hooks import collect_all

_ENV_PREFIX = Path(sys.prefix).resolve()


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


def _isolate_env_path():
    """Keep active environment DLL directories ahead of System32 and drop foreign conda paths."""
    env_dirs = [
        _ENV_PREFIX,
        _ENV_PREFIX / 'Library' / 'bin',
        _ENV_PREFIX / 'DLLs',
        _ENV_PREFIX / 'Scripts',
        _ENV_PREFIX / 'Lib' / 'site-packages' / 'pywin32_system32',
    ]
    cleaned = [str(p) for p in env_dirs if p.is_dir()]
    seen = {p.lower() for p in cleaned}
    env_low = str(_ENV_PREFIX).lower()
    sys_root = os.environ.get('SystemRoot', r'C:\Windows').lower()

    for entry in os.environ.get('PATH', '').split(os.pathsep):
        if not entry:
            continue
        norm = os.path.normpath(entry)
        low = norm.lower()
        if low in seen:
            continue
        # Drop other conda/Python installations (e.g. base Anaconda) whose Library\bin DLLs clash with Qt6/System32.
        if (
            ('anaconda' in low or 'miniconda' in low or 'conda' in low)
            and not low.startswith(env_low)
        ):
            continue
        if low.startswith(sys_root) or low.startswith(env_low) or os.path.isdir(norm):
            cleaned.append(norm)
            seen.add(low)

    os.environ['PATH'] = os.pathsep.join(cleaned)


def collect_environment_dlls():
    """Resolve DLLs imported by extension modules in the active environment."""
    prefix = _ENV_PREFIX
    roots = [prefix / "DLLs"]
    roots.extend(path.parent for path in prefix.glob("Lib/site-packages/**/*.pyd"))
    search_dirs = {path for path in roots if path.is_dir()}
    search_dirs.update({
        prefix / "Library" / "bin",
        prefix / "DLLs",
        prefix / "Lib" / "site-packages" / "pywin32_system32",
    })

    candidates = {}
    for directory in search_dirs:
        if not directory.is_dir():
            continue
        for path in directory.glob("*"):
            if path.suffix.lower() in {".dll", ".pyd"}:
                candidates.setdefault(path.name.lower(), path)

    extension_modules = []
    for directory in roots:
        extension_modules.extend(directory.glob("*.pyd"))

    collected = []
    collected_paths = set()
    queued = set(extension_modules)
    visited = set()
    while queued:
        module = queued.pop()
        if module in visited:
            continue
        visited.add(module)

        try:
            binary = pefile.PE(str(module), fast_load=True)
            binary.parse_data_directories(
                directories=[pefile.DIRECTORY_ENTRY["IMAGE_DIRECTORY_ENTRY_IMPORT"]]
            )
        except (OSError, pefile.PEFormatError):
            continue

        for entry in getattr(binary, "DIRECTORY_ENTRY_IMPORT", []):
            dependency_name = entry.dll.decode("ascii", "ignore").lower()
            dependency = candidates.get(dependency_name)
            if dependency is None or dependency.suffix.lower() != ".dll":
                continue
            if dependency not in visited and dependency not in queued:
                queued.add(dependency)
            if dependency not in collected_paths:
                collected.append((dependency, "."))
                collected_paths.add(dependency)

    return [(str(path), destination) for path, destination in collected]


_ffmpeg_exe = _find_build_ffmpeg()
if not _ffmpeg_exe:
    raise FileNotFoundError(
        "ffmpeg.exe not found for release packaging! Place ffmpeg.exe in bin/ or vendor/ffmpeg/, "
        "add ffmpeg to PATH, or set CINEMAPY_FFMPEG_PATH."
    )
_isolate_env_path()

datas = [('assets', 'assets')]
binaries = collect_environment_dlls()
hiddenimports = []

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

# Exclude accidental non-environment DLLs (e.g. foreign conda ICU DLLs shadowing System32\icuuc.dll)
_allowed_explicit_bins = {os.path.normcase(os.path.abspath(_ffmpeg_exe))}
if os.path.isfile(_ffprobe_exe):
    _allowed_explicit_bins.add(os.path.normcase(os.path.abspath(_ffprobe_exe)))
_env_root_case = os.path.normcase(str(_ENV_PREFIX))
_sys_root_case = os.path.normcase(os.environ.get('SystemRoot', r'C:\Windows'))

a.binaries = [
    entry for entry in a.binaries
    if (
        os.path.normcase(os.path.abspath(entry[1])) in _allowed_explicit_bins
        or os.path.normcase(os.path.abspath(entry[1])).startswith(_env_root_case)
        or (
            os.path.normcase(os.path.abspath(entry[1])).startswith(_sys_root_case)
            and not os.path.basename(entry[0]).lower().startswith('icu')
        )
    )
]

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
