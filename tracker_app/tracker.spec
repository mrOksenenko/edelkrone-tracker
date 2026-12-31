# PyInstaller recipe for "edelkrone Tracker.app"
from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

datas, binaries, hidden = collect_all("edelkrone")
hidden += collect_submodules("bleak.backends.corebluetooth")
datas += collect_data_files("cv2", includes=["data/*.xml"])
datas += [("models", "models")]
hidden += ["Vision", "AVFoundation", "Quartz", "objc"]

a = Analysis(["app.py"], pathex=["."], datas=datas, binaries=binaries, hiddenimports=hidden,
             excludes=["tkinter", "PySide6.QtWebEngineCore", "PySide6.QtWebEngineWidgets", "PySide6.QtQml",
                       "PySide6.QtQuick", "PySide6.QtPdf", "PySide6.Qt3DCore", "PySide6.QtCharts"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="edelkrone Tracker", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="edelkrone Tracker")
app = BUNDLE(coll, name="edelkrone Tracker.app", bundle_identifier="local.edelkrone.tracker", icon="icon.icns",
             info_plist={
                 "NSCameraUsageDescription": "The camera is used to see the person and point the head at them.",
                 "NSBluetoothAlwaysUsageDescription": "Bluetooth is used to control the edelkrone equipment.",
                 "NSCameraUseContinuityCameraDeviceType": True,
                 "NSHighResolutionCapable": True,
                 "CFBundleShortVersionString": "сборка 7",
                 "CFBundleVersion": "7",
                 "NSHumanReadableCopyright": "Kirill Oksenenko",
                 "LSMinimumSystemVersion": "13.0",
             })
