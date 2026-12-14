# PyInstaller build: one windowed MijDim.exe
from PyInstaller.utils.hooks import collect_submodules

a = Analysis(
    ["run.py"],
    datas=[("app/web", "app/web")],
    hiddenimports=collect_submodules("tuya_sharing") + ["pystray._win32", "webview.platforms.edgechromium", "clr"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="MijDim", console=False, icon="app/icon.ico", upx=False)
