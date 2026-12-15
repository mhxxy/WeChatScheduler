# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from importlib.metadata import distribution

base = Path(SPECPATH)
assets = [(str(base / item), ".") for item in (
    "wechat_desktop.ps1", "wechat_vision.ps1", "wechat_background.ps1", "wechat_scheduler.ps1",
    "mobile.html", "mobile.js", "desktop.html", "desktop.js", "desktop.css",
)]
assets.append((str(base / "vendor"), "vendor"))
for package in ("segno", "PyNaCl", "cffi", "pywebview", "pythonnet", "clr_loader", "bottle"):
    dist = distribution(package)
    for file in dist.files:
        if "license" in file.name.lower() and ".dist-info" in str(file):
            assets.append((str(dist.locate_file(file)), "licenses/" + package))
a = Analysis([str(base / "wechat_gui.py")], pathex=[str(base)], binaries=[],
             datas=assets, hiddenimports=["_cffi_backend","webview.platforms.edgechromium","webview.platforms.winforms"],
             excludes=["playwright", "PIL", "webview.platforms.qt","webview.platforms.gtk","webview.platforms.cef"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="WeChatScheduler", icon=str(base / "scheduler.ico"),
          debug=False, strip=False, upx=False, console=False)
