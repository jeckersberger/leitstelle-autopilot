"""
Builds the setup file: python installer/build.py  ->  dist/Leitstelle-Autopilot-Setup-<version>.exe
Needs the packages of requirements.txt, pyinstaller and Inno Setup 6.
"""
import os
import shutil
import subprocess
import sys
import tempfile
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


def check_application():
    """Lets the built application start Chrome, with an empty data folder of its own; stops the build if it cannot."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        result = subprocess.run([str(ROOT / "dist" / "Leitstelle" / "Leitstelle.exe"), "--selbsttest"], timeout=120,
                                env={**os.environ, "LOCALAPPDATA": folder})
        if result.returncode:
            log = Path(folder) / "Leitstelle Autopilot" / "runtime" / "bot.log"
            raise SystemExit("Die Anwendung kann Chrome nicht starten:\n"
                             + (log.read_text(encoding="utf-8") if log.exists() else f"Code {result.returncode}"))


def main():
    command = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--log-level", "WARN",
               "--name", "Leitstelle", "--icon", str(ROOT / "missionchief/web/bot.ico"), "--paths", str(ROOT),
               "--specpath", str(ROOT / "build"), "--workpath", str(ROOT / "build"), "--distpath", str(ROOT / "dist")]
    # selenium loads its browser modules by name at runtime, PyInstaller does not see them
    command += ["--collect-submodules", "selenium"]
    for name in FILES:
        source = ROOT / name
        target = Path(name) if source.is_dir() else Path(name).parent
        command += ["--add-data", f"{source}{os.pathsep}{target}"]
    subprocess.run([*command, str(ROOT / "Leitstelle.pyw")], cwd=ROOT, check=True)
    check_application()
    subprocess.run([find_inno(), "/Qp", f"/DVersion={VERSION}", str(ROOT / "installer" / "setup.iss")], check=True)
    print(ROOT / "dist" / f"Leitstelle-Autopilot-Setup-{VERSION}.exe")


if __name__ == "__main__":
    main()
