"""Per-user setup. Run from the signed-in user's desktop, never as a service."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import venv
import winreg

start = time.monotonic()
source = Path(__file__).resolve().parent
smoke = sys.argv[1:] == ["--smoke"]
home = source / "Test Install" if smoke else Path(os.environ["LOCALAPPDATA"]) / "MiraPGL"
runtime = home / "runtime"
bin_dir = runtime / "Scripts"
if sys.version_info < (3,10):
    raise SystemExit("Install Python 3.10 or newer.")
venv.create(runtime, with_pip=True)
subprocess.run([bin_dir/"python.exe","-I","-m","pip","install","--no-index","--force-reinstall",
                source/"mirapgl-1.2.2-py3-none-any.whl"],check=True)
subprocess.run([bin_dir/"mirapgl.exe","run",source/"welcome.mj"],check=True)
sample = home/"hello.mj"
if not sample.exists():
    shutil.copyfile(source/"welcome.mj",sample)
if not smoke:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
        try:
            path, kind = winreg.QueryValueEx(key,"Path")
        except FileNotFoundError:
            path, kind = "", winreg.REG_EXPAND_SZ
        if str(bin_dir).lower() not in path.lower().split(";"):
            winreg.SetValueEx(key,"Path",0,kind,str(bin_dir)+";"+path)
    ctypes.windll.user32.SendMessageTimeoutW(65535,26,0,"Environment",2,2000,None)
    code = shutil.which("code.cmd")
    if code:
        subprocess.run([code,"--install-extension",source/"mirapgl.vsix"],check=False)
    for folder in Path.home().glob("eclipse/*/eclipse/dropins"):
        if folder.is_dir():
            shutil.copy(source/"org.mirapgl_1.2.2.jar",folder)
    udl_src = source / "mirapgl-udl.xml"
    npp_dir = Path(os.environ.get("APPDATA", "")) / "Notepad++"
    if udl_src.exists() and npp_dir.is_dir():
        udl_dst = npp_dir / "userDefineLangs"
        udl_dst.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(udl_src, udl_dst / "mirapgl-udl.xml")
    if udl_src.exists():
        shutil.copyfile(udl_src, home / "mirapgl-udl.xml")
    for package in ("MiraPGL-IntelliJ.jar","org.mirapgl_1.2.2.jar","mirapgl.vsix"):
        shutil.copy(source/package,home)
print(f"Ready in {time.monotonic()-start:.1f}s. Restart your editor and open {sample}")
