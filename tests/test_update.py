import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from organizer import launch, server
from organizer.device import DeviceError
from organizer.update import REPO, UpdateError, Updater, allowed, blob_sha, restore

OLD = {"organizer/a.py": b"x = 1\r\n", "organizer/b.py": b"y = 1\n", "README.md": b"old\n"}
NEW = {"organizer/a.py": b"x = 1\n", "organizer/b.py": b"y = 2\n", "organizer/assets/new.png": b"\x89PNG",
       "README.md": b"old\n", "start.bat": b"new", "tests/big.png": b"0" * 9999, "data/config.json": b"{}"}


@pytest.fixture
def github():
    """假的 GitHub：可設定私人專案、版本、檔案內容。"""
    class Fake:
        tag, files, private, asked, corrupt = "v1.2.0", dict(NEW), False, [], None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            path = self.path.removeprefix(f"/repos/{REPO}")
            Fake.asked.append(path)
            blobs = {blob_sha(d): d for d in Fake.files.values()}
            out = None
            if Fake.private and self.headers.get("Authorization") != "Bearer good":
                pass
            elif path == "":
                out = b"{}"
            elif path == "/releases/latest" and Fake.tag:
                out = json.dumps({"tag_name": Fake.tag, "body": "說明"}).encode()
            elif path.startswith("/git/trees/"):
                out = json.dumps({"truncated": False, "tree": [
                    {"path": p, "type": "blob", "mode": "100644", "sha": blob_sha(d), "size": len(d)}
                    for p, d in Fake.files.items()]}).encode()
            elif path.startswith("/git/blobs/"):
                out = Fake.corrupt or blobs.get(path.rsplit("/", 1)[1])
            self.send_response(200 if out is not None else 404)
            self.end_headers()
            self.wfile.write(out or b"")

    Fake.asked = []
    web = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    Fake.url = f"http://127.0.0.1:{web.server_port}"
    yield Fake
    web.shutdown()
    web.server_close()


@pytest.fixture
def root(tmp_path):
    write(tmp_path, OLD)
    write(tmp_path, {"data/config.json": b"mine"})
    return tmp_path


def write(root, files):
    for name, data in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(data)


def make(root, github, version="1.1.0", token=lambda: None):
    return Updater(root, version, github.url, token)


def test_downloads_only_changed_files(root, github):
    u = make(root, github)
    info = u.check()
    changed = {"organizer/b.py", "organizer/assets/new.png"}      # a.py 只差換行，不算變動
    assert info["latest"] == "1.2.0" and {f["path"] for f in info["files"]} == changed
    u.apply()
    assert sum(p.startswith("/git/blobs/") for p in github.asked) == 2
    assert (root / "organizer/b.py").read_bytes() == b"y = 2\n"
    assert (root / "organizer/assets/new.png").exists() and not (root / "tests").exists()
    assert not (root / "start.bat").exists()      # 免安裝版沒有的檔案不補
    assert (root / "data/config.json").read_bytes() == b"mine"
    assert restore(root) and (root / "organizer/b.py").read_bytes() == b"y = 1\n"
    assert not (root / "organizer/assets/new.png").exists() and not restore(root)


@pytest.mark.parametrize("tag", ["v1.1.0", "v1.0.9", "beta", None])
def test_no_newer_version(root, github, tag):
    github.tag = tag
    assert make(root, github).check()["latest"] is None


def test_version_compares_as_numbers(root, github):
    github.tag = "v1.10.0"
    assert make(root, github, "1.9.0").check()["latest"] == "1.10.0"


@pytest.mark.parametrize("bad", ["corrupt", "syntax"])
def test_bad_download_changes_nothing(root, github, bad):
    if bad == "corrupt":
        github.corrupt = b"y = 3\n"
    else:
        github.files = {**NEW, "organizer/b.py": b"def (:\n"}
    u = make(root, github)
    u.check()
    with pytest.raises(UpdateError):
        u.apply()
    assert {p: (root / p).read_bytes() for p in OLD} == OLD


def test_failed_write_rolls_back(root, github, monkeypatch):
    import organizer.update as mod
    u, real = make(root, github), mod.os.replace
    u.check()

    def fail(a, b):
        if str(b).endswith("new.png"):
            raise OSError(13, "denied")
        real(a, b)
    monkeypatch.setattr(mod.os, "replace", fail)
    with pytest.raises(UpdateError):
        u.apply()
    assert {p: (root / p).read_bytes() for p in OLD} == OLD


def test_private_repo_needs_login(root, github):
    github.private = True
    with pytest.raises(UpdateError):
        make(root, github).check()
    assert make(root, github, token=lambda: "good").check()["latest"] == "1.2.0"


@pytest.mark.parametrize("path", ["../x.py", "organizer/../../x", "organizer\\x", "organizer/C:x", "/organizer/x",
                                  "data/config.json", "organizer", "organizer//x"])
def test_unsafe_paths(path):
    assert not allowed(path)


def test_no_update_while_scanning(root, github):
    class Busy:
        running, message, items = True, "", []
    app = server.App(Busy(), make(root, github))
    app.check_update()
    with pytest.raises(DeviceError):
        app.apply_update()
    assert (root / "organizer/b.py").read_bytes() == b"y = 1\n"


def test_launcher_restarts_and_restores(monkeypatch):
    calls, codes, restored = [], iter([launch.RESTART, 1, 0]), []
    monkeypatch.setattr(launch, "restore", lambda: restored.append(1) or True)
    assert launch.main(lambda a: calls.append(a) or next(codes), []) == 0
    assert len(calls) == 3 and restored == [1]
    assert "--no-browser" not in calls[0] and "--no-browser" in calls[1]
    assert launch.main(lambda a: 1, []) == 1 and restored == [1]     # 沒更新過就不還原
