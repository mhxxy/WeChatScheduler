"""Build the private WebView2 helper with the same Microsoft runtime as pywebview."""
from importlib.metadata import distribution
from pathlib import Path
import os
import shutil
import subprocess


def build(base, folder, fixture=False):
    folder.mkdir(parents=True, exist_ok=True)
    lib = Path(distribution("pywebview").locate_file("webview/lib"))
    dlls = [lib / "Microsoft.Web.WebView2.Core.dll", lib / "Microsoft.Web.WebView2.WinForms.dll"]
    native = lib / "runtimes/win-x64/native/WebView2Loader.dll"
    csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    exe = folder / "WebLogin.exe"
    subprocess.run([str(csc), "/nologo", "/codepage:65001", "/target:exe", "/platform:x64", "/optimize+",
                    "/reference:System.Windows.Forms.dll", "/reference:System.Drawing.dll",
                    *("/reference:" + str(dll) for dll in dlls),
                    *(["/define:LOCAL_FIXTURE"] if fixture else []),
                    "/out:" + str(exe), str(base / "WebLogin.cs")], check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    files = [exe]
    for item in [*dlls, native, base / "web_channel.js"]:
        files.append(Path(shutil.copy2(item, folder)))
    return files


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    build(root, root / "dist" / "web-host")
