# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec of the Nebula host (named VRCN up to 1.3.4; onedir, windowless). Build on a Windows runner:  pyinstaller client/vrcn/vrcn.spec   (.github/workflows/vrcn.yml)

Only the Qt modules the host and the package use are bundled (QtCore/Gui/Widgets/Svg/SvgWidgets/Charts/Network); WebEngine, Quick/QML, 3D, Multimedia,
Bluetooth, ... are excluded (they are the bulk of PySide6). HOST_HIDDEN_IMPORTS lists the stdlib modules the stage 2 package may import: the package is pure
Python loaded at run time, so PyInstaller cannot see its imports - everything the package needs must be named here (`Nebula.exe pkg-selftest <zip>` proves it).
Host 1.2.0 adds pyopenvr (`openvr`) with its 64-bit DLL for the SteamVR notifications; `Nebula.exe selftest` imports it."""

import importlib.util
import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

HERE = Path(SPECPATH)  # noqa: F821 - PyInstaller injects SPECPATH
sys.path.insert(0, str(HERE))
from vrcn_host.version import HOST_VERSION  # noqa: E402

# the stdlib modules the package (vrcn_pkg) may import; extend here when a feature needs more (a new release of the host)
HOST_HIDDEN_IMPORTS = [
    "asyncio", "base64", "binascii", "bisect", "calendar", "collections", "colorsys", "concurrent.futures", "contextlib", "copy", "csv", "ctypes", "ctypes.wintypes",
    "dataclasses", "datetime", "decimal", "difflib", "email.utils", "enum", "fnmatch", "functools", "gzip", "hashlib", "heapq", "hmac", "html", "html.parser",
    "http.cookies", "importlib", "importlib.util", "inspect", "io", "ipaddress", "itertools", "json", "locale", "logging", "logging.handlers", "math", "mimetypes",
    "operator", "os", "pathlib", "pickle", "platform", "queue", "random", "re", "secrets", "select", "shlex", "shutil", "signal", "socket", "sqlite3", "ssl",
    "statistics", "string", "struct", "subprocess", "sys", "tempfile", "textwrap", "threading", "time", "timeit", "tomllib", "traceback", "types", "typing",
    "unicodedata", "urllib", "urllib.parse", "urllib.request", "uuid", "weakref", "webbrowser", "winreg", "xml.etree.ElementTree", "zipfile", "zlib", "zoneinfo",
]
QT_MODULES = ["PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtSvg", "PySide6.QtSvgWidgets", "PySide6.QtCharts", "PySide6.QtNetwork", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets"]  # Charts needs the two OpenGL modules
QT_EXCLUDES = [
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick", "PySide6.QtWebChannel", "PySide6.QtWebSockets", "PySide6.QtWebView",
    "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets", "PySide6.QtQuickControls2", "PySide6.QtQuick3D", "PySide6.Qt3DCore", "PySide6.Qt3DRender",
    "PySide6.Qt3DInput", "PySide6.Qt3DLogic", "PySide6.Qt3DAnimation", "PySide6.Qt3DExtras", "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets",
    "PySide6.QtBluetooth", "PySide6.QtNfc", "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtSensors", "PySide6.QtSerialPort", "PySide6.QtSerialBus",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtStateMachine", "PySide6.QtTextToSpeech", "PySide6.QtDataVisualization", "PySide6.QtGraphs",
    "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtDesigner", "PySide6.QtUiTools", "PySide6.QtHelp", "PySide6.QtSql", "PySide6.QtTest", "PySide6.QtXml",
    "PySide6.QtPrintSupport", "PySide6.QtConcurrent", "PySide6.QtDBus", "PySide6.QtHttpServer", "PySide6.QtSpatialAudio",
    "PySide6.QtAsyncio", "PySide6.QtNetworkAuth", "tkinter", "unittest", "pydoc", "doctest", "lib2to3", "test",
]

PARSER_DIR = HERE.parent.parent / "neglect"  # neglect/blackbox_parse.py: the public log parser the recorder package imports as `blackbox_parse`
# host 1.2.0: pyopenvr (only the binding, not its glframework demos) + the 64-bit openvr_api DLL, loaded by `importlib.resources` from openvr/
OPENVR = ["openvr", "openvr.error_code", "openvr.version", "atexit", "importlib.resources"]
hidden = list(dict.fromkeys(HOST_HIDDEN_IMPORTS + ["blackbox_parse"] + QT_MODULES + collect_submodules("nacl") + collect_submodules("aiohttp") + collect_submodules("pyotp") + ["certifi", "_cffi_backend"] + OPENVR))
datas = [(str(HERE / "vrcn_host" / "assets"), "vrcn_host/assets"), (str(HERE / "vrcn_host" / "assets" / "themes"), "vrcn_host/assets/themes"), (str(HERE / "vrcn_host" / "theme" / "base.qss"), "vrcn_host/theme")]
datas += collect_data_files("certifi") + collect_data_files("nacl")
_OPENVR_DIR = Path(importlib.util.find_spec("openvr").submodule_search_locations[0])  # without importing it (that would load the DLL)
datas += [(str(_OPENVR_DIR / "libopenvr_api_64.dll"), "openvr")]

a = Analysis(  # noqa: F821
    [str(HERE / "vrcn_host" / "main.py")],
    pathex=[str(HERE), str(PARSER_DIR)],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=QT_EXCLUDES,
    noarchive=False,
)
# drop the Qt libraries of excluded modules that PySide6's hook still drags in (WebEngine alone is ~150 MB)
DROP = ("WebEngine", "Qt6Quick", "Qt6Qml", "Qt6Multimedia", "Qt63D", "Qt6Pdf", "Qt6Designer", "Qt6Bluetooth", "Qt6Positioning", "Qt6Location", "Qt6Sensors",
        "Qt6Nfc", "Qt6Scxml", "Qt6RemoteObjects", "Qt6TextToSpeech", "Qt6Graphs", "Qt6DataVisualization", "Qt6SpatialAudio", "Qt6ShaderTools", "Qt6VirtualKeyboard",
        "Qt6Labs", "opengl32sw", "d3dcompiler", "Qt6Sql", "Qt6Test", "Qt6Help", "Qt6Xml", "Qt6PrintSupport", "Qt6Concurrent", "Qt6ChartsQml",
        "qml", "translations", "QtWebEngineProcess")
a.binaries = [b for b in a.binaries if not any(d in b[0] for d in DROP)]
a.datas = [d for d in a.datas if not any(x in d[0] for x in ("PySide6/qml", "PySide6\\qml", "PySide6/translations", "PySide6\\translations", "QtWebEngine"))]

pyz = PYZ(a.pure)  # noqa: F821
exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Nebula",  # host 2.0.0: dist\Nebula\Nebula.exe (VRCN.exe up to 1.3.4)
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(HERE / "vrcn_host" / "assets" / "logo.ico"),
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="Nebula")  # noqa: F821
os.environ["NEBULA_BUILT_VERSION"] = HOST_VERSION
