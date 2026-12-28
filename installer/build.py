"""
Builds the setup file: python installer/build.py  ->  dist/Leitstelle-Autopilot-Setup-<version>.exe
Needs the packages of requirements.txt, pyinstaller and Inno Setup 6.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from missionchief.version import VERSION  # noqa: E402

FILES = ("data", "config/config.example.ini", "config/server.ini", "missionchief/web")


def find_inno():
    folders = [os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""),
               os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")]
    for folder in folders:
        if (Path(folder) / "Inno Setup 6" / "ISCC.exe").exists():
            return str(Path(folder) / "Inno Setup 6" / "ISCC.exe")
    found = shutil.which("iscc")
    if not found:
        raise SystemExit("Inno Setup 6 fehlt: https://jrsoftware.org/isdl.php")
    return found


def main():
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--log-level", "WARN",
               "--name", "Leitstelle", "--icon", str(ROOT / "missionchief/web/bot.ico"), "--paths", str(ROOT),
               "--specpath", str(ROOT / "build"), "--workpath", str(ROOT / "build"), "--distpath", str(ROOT / "dist")]
    for name in FILES:
        source = ROOT / name
        target = Path(name) if source.is_dir() else Path(name).parent
        command += ["--add-data", f"{source}{os.pathsep}{target}"]
    subprocess.run([*command, str(ROOT / "Leitstelle.pyw")], cwd=ROOT, check=True)
    subprocess.run([find_inno(), "/Qp", f"/DVersion={VERSION}", str(ROOT / "installer" / "setup.iss")], check=True)
    print(ROOT / "dist" / f"Leitstelle-Autopilot-Setup-{VERSION}.exe")


if __name__ == "__main__":
    main()
