# -*- mode: python ; coding: utf-8 -*-
# Construit deux exécutables qui partagent le même dossier :
#   PDUtil.exe      -> l'application (fenêtrée)
#   pdutil-mcp.exe  -> le serveur MCP (console, transport stdio)
from PyInstaller.utils.hooks import collect_all, collect_submodules

# OCR Windows (winrt) : importé à la demande, il faut l'embarquer explicitement
WINRT_DATAS, WINRT_BINS, WINRT_HIDDEN = [], [], []
for _pkg in ("winrt",):
    _d, _b, _h = collect_all(_pkg)
    WINRT_DATAS += _d
    WINRT_BINS += _b
    WINRT_HIDDEN += _h

ICON = "assets/pdutil.ico"
QT_EXCLUDES = [
    "tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtWebEngineQuick",
    "PySide6.Qt3DCore", "PySide6.Qt3DRender", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtQuickWidgets",
    "PySide6.QtMultimedia", "PySide6.QtMultimediaWidgets", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtBluetooth", "PySide6.QtNetwork", "PySide6.QtPdf", "PySide6.QtPdfWidgets", "PySide6.QtSql",
    "PySide6.QtSvg", "PySide6.QtOpenGL", "PySide6.QtOpenGLWidgets", "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtPositioning", "PySide6.QtLocation", "PySide6.QtSerialPort", "PySide6.QtSensors",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtTextToSpeech", "PySide6.QtSpatialAudio",
    "PySide6.QtGraphs", "PySide6.QtHttpServer", "PySide6.QtWebSockets", "PySide6.QtWebChannel",
]

COMMON_EXCLUDES = ["numpy", "scipy", "PIL", "pandas", "matplotlib", "onnxruntime", "pymupdf.layout",
                   "pymupdf4llm", "IPython", "pytest", "setuptools", "pip"]
# fichiers embarqués inutiles (modèles IA de mise en page, en-têtes de dev, Qt Quick/Pdf, OpenGL logiciel)
DROP = ("mupdf-devel", "layout\\resources", "layout/resources", "opengl32sw.dll", "Qt6Quick", "Qt6Qml",
        "Qt6Pdf", "Qt6Network", "Qt6OpenGL", "Qt6Svg", "Qt6VirtualKeyboard", "qtquick", "qml\\",
        "translations\\qtwebengine")


def prune(toc):
    return [e for e in toc if not any(d.lower() in (e[0] + "|" + str(e[1])).lower() for d in DROP)]


gui = Analysis(
    ["run_gui.py"],
    pathex=["."],
    datas=[("assets/pdutil.ico", "assets")] + WINRT_DATAS,
    binaries=WINRT_BINS,
    hiddenimports=WINRT_HIDDEN,
    excludes=QT_EXCLUDES + COMMON_EXCLUDES + ["mcp", "uvicorn", "starlette", "cryptography", "pydantic"],
)
mcp = Analysis(
    ["run_mcp.py"],
    pathex=["."],
    datas=WINRT_DATAS,
    binaries=WINRT_BINS,
    hiddenimports=collect_submodules("mcp.server") + collect_submodules("mcp.shared")
    + collect_submodules("mcp.types") + WINRT_HIDDEN,
    excludes=["tkinter", "PySide6"] + COMMON_EXCLUDES,
)

gui_exe = EXE(
    PYZ(gui.pure), gui.scripts, [], exclude_binaries=True, name="PDUtil", console=False, icon=ICON,
    upx=False,
)
mcp_exe = EXE(
    PYZ(mcp.pure), mcp.scripts, [], exclude_binaries=True, name="pdutil-mcp", console=True, icon=ICON,
    upx=False,
)

for a in (gui, mcp):
    a.binaries = prune(a.binaries)
    a.datas = prune(a.datas)

coll = COLLECT(
    gui_exe, gui.binaries, gui.datas,
    mcp_exe, mcp.binaries, mcp.datas,
    name="PDUtil", upx=False,
)
