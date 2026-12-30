"""製作免安裝版 zip。執行：.venv\\Scripts\\python.exe packaging/build.py"""
import hashlib
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from organizer import __version__  # noqa: E402

BUILD, NAME = ROOT / "build", "繪影整理工具"
CACHE, APP = BUILD / "cache", BUILD / NAME
PYTHON = ("https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip", None)
SCRCPY = ("https://github.com/Genymobile/scrcpy/releases/download/v5.0.1/scrcpy-win64-v5.0.1.zip",
          "b12a2c4ee8be317422451fc7dcf8ee20a71b5ea7ef9ad73ddd825a25316227a5")
CSC = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
# onnxruntime 和 opencv 需要；沒裝過 Visual C++ 執行檔的電腦上不會有
RUNTIME = ["msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll", "vcruntime140_1.dll"]


def fetch(url, sha):
    path = CACHE / url.rsplit("/", 1)[1]
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(url, path)
    if sha and hashlib.sha256(path.read_bytes()).hexdigest() != sha:
        path.unlink()
        raise SystemExit(f"{path.name} 的雜湊值不符")
    return path


def signed(path, owner):
    cmd = f"$s = Get-AuthenticodeSignature -LiteralPath '{path}'; \"$($s.Status) $($s.SignerCertificate.Subject)\""
    out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True).stdout
    if not out.startswith("Valid") or owner not in out:
        raise SystemExit(f"{path} 的數位簽章不符：{out}")


def main():
    shutil.rmtree(APP, ignore_errors=True)
    py = APP / "python"
    with zipfile.ZipFile(fetch(*PYTHON)) as z:
        z.extractall(py)
    signed(py / "python.exe", "Python Software Foundation")
    (py / "python311._pth").write_text("python311.zip\n.\nLib\\site-packages\n..\nimport site\n", encoding="ascii")
    for name in RUNTIME:
        src = Path(r"C:\Windows\System32") / name
        signed(src, "Microsoft")
        shutil.copy2(src, py / name)
    subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "--disable-pip-version-check",
                           "--only-binary", ":all:", "--target", str(py / "Lib/site-packages"),
                           "pip", "-r", str(ROOT / "requirements.txt")])
    with zipfile.ZipFile(fetch(*SCRCPY)) as z:
        z.extractall(APP)
    files = subprocess.check_output(["git", "ls-files", "organizer", "README.md", "requirements.txt"],
                                    cwd=ROOT, text=True).split()
    for name in files:
        (APP / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, APP / name)
    subprocess.check_call([CSC, "/nologo", "/codepage:65001", f"/out:{APP / (NAME + '.exe')}",
                           str(ROOT / "packaging/launcher.cs")])
    for cache in list(APP.rglob("__pycache__")):
        shutil.rmtree(cache)
    out = BUILD / f"mobile-game-organizer-v{__version__}-win64.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path in sorted(APP.rglob("*")):
            if path.is_file():
                z.write(path, path.relative_to(BUILD))
    print(f"{out}  {out.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
