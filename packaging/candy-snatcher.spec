# Builds dist/candy-snatcher/ with PyInstaller. Run through packaging/build.ps1.
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

root = Path(SPECPATH).parent
app = root / "hub" / "candy_hub" / "app"
extension = root / "extension"

datas = [(str(path), str(Path("candy_hub/app") / path.parent.relative_to(app))) for path in (app / "qml").rglob("*") if path.is_file()]
datas += [(str(path), "extension") for pattern in ("*.js", "*.html", "*.css", "manifest.json") for path in extension.glob(pattern)]
datas += [(str(path), "extension/icons") for path in (extension / "icons").glob("*.png")]
datas += [(str(root / "THIRD-PARTY.md"), ".")]
# Voice: what turns sound into the speech model's input, and the version it looks up when it loads.
datas += collect_data_files("onnx_asr") + copy_metadata("onnx_asr")

# mutagen: GPL, and only used by yt-dlp for cover pictures, which we don't write.
a = Analysis(
    [str(root / "packaging" / "start.py")],
    pathex=[str(root / "hub")],
    binaries=[(str(root / "packaging" / "ffmpeg" / "ffmpeg.exe"), ".")],
    datas=datas,
    # QtMultimedia: only the QML files use it, so its video plugins would be left out.
    hiddenimports=["PySide6.QtMultimedia", "uvicorn.lifespan.on", "uvicorn.loops.auto", "uvicorn.protocols.http.auto", "uvicorn.protocols.websockets.auto"],
    excludes=["mutagen", "tkinter", "PySide6.QtWebEngineCore", "PySide6.QtPdf"],
)
# Qt parts the window never uses.
unused = ("Qt63D", "Qt6Charts", "Qt6DataVis", "Qt6Graphs", "Qt6Quick3D", "Qt6WebEngine", "Qt6Pdf", "Qt6VirtualKeyboard", "Qt6Location",
          "Qt6Designer", "opengl32sw", "Qt6Sensors", "Qt6SerialPort", "Qt6RemoteObjects", "Qt6Scxml", "Qt6TextToSpeech")
folders = ("QtQuick3D", "Qt3D", "QtCharts", "QtDataVisualization", "QtGraphs", "QtGraphs2D", "QtWebEngine", "QtWebView", "QtLocation",
           "QtPositioning", "QtSensors", "QtRemoteObjects", "QtScxml", "QtTextToSpeech", "QtTest", "QtWebSockets", "QtWebChannel")


def wanted(entry):
    parts = Path(entry[0]).parts
    return not Path(entry[0]).name.startswith(unused) and not ("qml" in parts and any(part in folders for part in parts)) and "translations" not in parts


a.binaries = [entry for entry in a.binaries if wanted(entry)]
a.datas = [entry for entry in a.datas if wanted(entry)]

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, exclude_binaries=True, name="candy-snatcher", console=False, upx=False,
    icon=str(root / "assets" / "candy.ico"), version=str(root / "packaging" / "version.txt"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="candy-snatcher", upx=False)
