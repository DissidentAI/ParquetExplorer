"""Build on the target OS with Python 3.13 and PyInstaller."""
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile

name = "ParquetExplorer"
mac = sys.platform == "darwin"
win = sys.platform == "win32"
label = "macOS" if mac else "Windows" if win else "Linux"
cpu = "arm64" if platform.machine().lower() in ("aarch64", "arm64") else "x64"
universal = mac and "--universal2" in sys.argv
if universal:
    cpu = "universal2"
dest = Path("packages")
dest.mkdir(exist_ok=True)
archive = str(dest / f"{name}-{label}-{cpu}")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
from design import icon
app = QApplication([])
art = icon("logo", size=256).pixmap(256,256)
art.setDevicePixelRatio(1)
art.save("app.png")
args = [
    sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
    "--onedir", "--name", name, "--hidden-import", "_duckdb", "--collect-all",
    "duckdb", "--collect-all", "pytz", "--collect-data", "certifi",
]
if mac or win:
    args.extend(["--icon","app.png"])
if mac:
    args.extend(["--osx-bundle-identifier","com.dissidentai.parquetexplorer"])
if universal:
    args.extend(["--target-arch","universal2","--exclude-module","PIL"])
subprocess.run(args+["app.py"], check=True)
folder = Path("dist") / name
exe = folder / (name+".exe" if win else name)
if mac:
    folder = folder.with_suffix(".app")
    exe = folder / "Contents" / "MacOS" / name
if universal:
    for path in folder.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        with path.open("rb") as f:
            magic = f.read(4).hex()
        if magic in ("cafebabe","cafebabf","cffaedfe","feedfacf"):
            subprocess.run(["lipo",str(path),"-verify_arch","arm64","x86_64"],check=True)
subprocess.run([str(exe.resolve()), "--smoke-test"], check=True, timeout=100)
if mac:
    subprocess.run(["ditto","-c","-k","--sequesterRsrc","--keepParent",str(folder),archive+".zip"],check=True)
elif win:
    shutil.make_archive(archive, "zip", "dist", name)
else:
    with tarfile.open(archive+".tar.gz", "w:gz") as package:
        package.add(folder, arcname=name)
