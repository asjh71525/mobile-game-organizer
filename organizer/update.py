"""從 GitHub 發布版本更新，只下載內容有變動的檔案。"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__

ROOT = Path(__file__).resolve().parent.parent
REPO = "asjh71525/mobile-game-organizer"
API = "https://api.github.com"
EXTRA = {"README.md", "requirements.txt", "start.bat"}      # organizer/ 以外會更新的檔案
BACKUP = "data/backup"


class UpdateError(RuntimeError):
    pass


def number(tag):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag or "")
    return tuple(map(int, m.groups())) if m else None


def blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def same(path, sha):
    """本機檔案是否就是這個版本；Git 在 Windows 可能把換行改成 CRLF，視為相同。"""
    try:
        data = path.read_bytes()
    except OSError:
        return False
    return sha in (blob_sha(data), blob_sha(data.replace(b"\r\n", b"\n")))


def allowed(path):
    parts = path.split("/")
    return path in EXTRA or (parts[0] == "organizer" and len(parts) > 1 and "\\" not in path and ":" not in path
                             and not any(p in ("", ".", "..") for p in parts))


def gh_token():
    """私人專案需要登入；借用 GitHub CLI 的登入，沒有就回傳 None。"""
    exe = shutil.which("gh") or r"C:\Program Files\GitHub CLI\gh.exe"
    try:
        r = subprocess.run([exe, "auth", "token", "--hostname", "github.com"], capture_output=True,
                           text=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() or None if r.returncode == 0 else None


class Updater:
    def __init__(self, root=ROOT, version=__version__, api=API, token=gh_token):
        self.root, self.version, self.api = Path(root), version, api
        self.find_token, self.token = token, None
        self.info = None

    def get(self, path, raw=False):
        head = {"User-Agent": "mobile-game-organizer", "X-GitHub-Api-Version": "2022-11-28",
                "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json"}
        if self.token:
            head["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(f"{self.api}/repos/{REPO}{path}", headers=head)
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                data = r.read()
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise UpdateError("GitHub 拒絕連線，請稍後再試")
            if e.code == 404:
                return None
            raise UpdateError(f"GitHub 回應錯誤（{e.code}）")
        except OSError:
            raise UpdateError("連不上 GitHub，請檢查網路")
        return data if raw else json.loads(data)

    def check(self):
        """回傳 {version, latest, notes, files, size}；沒有新版時 latest 為 None。"""
        self.info = None
        out = {"version": self.version, "latest": None, "notes": "", "files": [], "size": 0}
        if self.token is None and self.get("") is None:         # 看不到專案：可能是私人專案
            self.token = self.find_token()
            if not self.token or self.get("") is None:
                self.token = None
                raise UpdateError("看不到更新來源：專案是私人的，這台電腦沒有登入有權限的 GitHub 帳號")
        release = self.get("/releases/latest")
        new = number(release["tag_name"]) if release else None
        if new is None or new <= number(self.version):
            return out
        tag = release["tag_name"]
        tree = self.get(f"/git/trees/{tag}?recursive=1")
        if not tree or tree.get("truncated"):
            raise UpdateError("讀不到新版的檔案清單")
        files = [{"path": t["path"], "sha": t["sha"], "size": t["size"]} for t in tree["tree"]
                 if t["type"] == "blob" and t["mode"] in ("100644", "100755") and allowed(t["path"])
                 and not same(self.root / t["path"], t["sha"])
                 # 免安裝版沒有 start.bat，不要補進去
                 and (t["path"] not in EXTRA or (self.root / t["path"]).exists())]
        out.update(latest=tag.lstrip("v"), tag=tag, notes=(release.get("body") or "")[:2000],
                   files=files, size=sum(f["size"] for f in files))
        self.info = out
        return out

    def apply(self, say=lambda text: None):
        """先全部下載並核對，再備份、替換；中途失敗就還原。"""
        info = self.info
        if not info:
            raise UpdateError("請先檢查更新")
        if (self.root / ".git").exists():
            return self.apply_git(info["tag"])
        stage, backup = self.root / "data/update", self.root / BACKUP
        shutil.rmtree(stage, ignore_errors=True)
        for i, f in enumerate(info["files"], 1):
            say(f"下載更新 {i}／{len(info['files'])}：{f['path']}")
            data = self.get(f"/git/blobs/{f['sha']}", raw=True)
            if data is None or blob_sha(data) != f["sha"]:
                raise UpdateError(f"{f['path']} 下載不完整，沒有更新任何檔案")
            if f["path"].endswith(".py"):
                try:
                    compile(data, f["path"], "exec")
                except (SyntaxError, ValueError):
                    raise UpdateError(f"{f['path']} 內容有誤，沒有更新任何檔案")
            path = stage / f["path"]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if any(f["path"] == "requirements.txt" for f in info["files"]):
            say("安裝新版需要的套件…")
            r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(stage / "requirements.txt")],
                               capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            if r.returncode:
                raise UpdateError("套件安裝失敗，沒有更新任何檔案")
        say("套用更新…")
        shutil.rmtree(backup, ignore_errors=True)
        backup.mkdir(parents=True)
        added = [f["path"] for f in info["files"] if not (self.root / f["path"]).exists()]
        for f in info["files"]:
            if f["path"] not in added:
                (backup / f["path"]).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(self.root / f["path"], backup / f["path"])
        (backup / "added.json").write_text(json.dumps(added), encoding="utf-8")
        try:
            for f in info["files"]:
                (self.root / f["path"]).parent.mkdir(parents=True, exist_ok=True)
                os.replace(stage / f["path"], self.root / f["path"])
        except OSError as e:
            restore(self.root)
            raise UpdateError(f"寫入失敗，已還原舊版：{e.strerror}")
        shutil.rmtree(stage, ignore_errors=True)

    def apply_git(self, tag):
        """開發用的 Git 資料夾交給 Git 更新，有未提交的修改就不動。"""
        def git(*args):
            return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
        if git("status", "--porcelain").stdout.strip():
            raise UpdateError("這是開發資料夾，而且有還沒提交的修改，為避免蓋掉所以不更新")
        if git("fetch", "origin", "tag", tag).returncode or git("merge", "--ff-only", tag).returncode:
            raise UpdateError("Git 無法直接更新到新版，請手動處理")


def restore(root=ROOT):
    """把上一次更新前的檔案放回去；沒有備份時回傳 False。"""
    root, backup = Path(root), Path(root) / BACKUP
    marker = backup / "added.json"
    if not marker.exists():
        return False
    for path in backup.rglob("*"):
        if path.is_file() and path != marker:
            shutil.copy2(path, root / path.relative_to(backup))
    for name in json.loads(marker.read_text(encoding="utf-8")):
        if allowed(name):
            (root / name).unlink(missing_ok=True)
    marker.unlink()
    return True
