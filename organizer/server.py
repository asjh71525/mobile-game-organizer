"""只在本機開放的操作介面。執行：python -m organizer.server"""
import csv
import io
import json
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import __version__, rules
from .device import ROOT, DeviceError, Phone
from .launch import RESTART
from .scanner import Scanner
from .update import Updater, UpdateError
from .vision import Vision

PORT = 8765
DATA = ROOT / "data"
PAGE = Path(__file__).with_name("ui.html").read_text(encoding="utf-8")     # 啟動時就讀，網頁才會和程式同版本
STATUS = {"lock": "符合，未鎖定", "locked": "已鎖定", "extra": "已鎖定，不符合", "skip": "不處理", "unsure": "待確認"}


def load(name, default):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(name, value):
    DATA.mkdir(exist_ok=True)
    (DATA / name).write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


class App:
    def __init__(self, scanner, updater=None):
        self.updater, self.update, self.restart = updater or Updater(), {"text": ""}, None
        self.update_lock, self.updating = threading.Lock(), False
        self.scanner, self.token = scanner, secrets.token_urlsafe(24)
        try:
            self.cfg = rules.clean_config(load("config.json", None))
        except (KeyError, TypeError, ValueError):
            self.cfg = rules.default_config()
        self.presets = load("presets.json", {})

    def rows(self):
        out = []
        for i, item in enumerate(list(self.scanner.items)):
            state, why = rules.evaluate(item, self.cfg)
            if item.get("note"):
                why = item["note"]
            elif item.get("new"):
                why = "這次鎖定的"
            elif item.get("unlocked"):
                why = f"這次解鎖的：{why}"
            cores = [{**c, "pos": rules.position(item["cost"], c["effect"], item["level"], c["value"])[0]}
                     for c in item["cores"]]
            out.append({**item, "id": i, "cores": cores, "state": state, "why": why})
        return out

    def state(self):
        s = self.scanner
        return {"running": s.running, "message": s.message, "items": self.rows(),
                "update": self.update, "config": self.cfg, "presets": sorted(self.presets)}

    def meta(self):
        return {"token": self.token, "version": __version__, "sets": rules.SETS, "table": rules.TABLE,
                "combos": rules.COMBOS, "status": STATUS}

    def csv(self):
        f = io.StringIO()
        w = csv.writer(f)
        w.writerow(["編號", "名稱", "套裝", "佔用", "等級", "詞條1", "數值1", "詞條2", "數值2", "狀態", "原因"])
        for r in self.rows():
            a, b = r["cores"]
            w.writerow([r["id"] + 1, r["name"], r["set"], r["cost"], r["level"], a["effect"], a["value"],
                        b["effect"], b["value"], STATUS[r["state"]], r["why"]])
        return f.getvalue().encode("utf-8-sig")

    def check_update(self, quiet=False):
        with self.update_lock:
            try:
                info = self.updater.check()
            except UpdateError as e:
                self.update = {"text": "" if quiet else str(e)}
                return
            if info["latest"]:
                self.update = {"text": f"有新版 {info['latest']}：需更新 {len(info['files'])} 個檔案，"
                                       f"共 {info['size'] / 1024:.0f} KB", "latest": info["latest"], "notes": info["notes"]}
            else:
                self.update = {"text": "" if quiet else "已經是最新版"}

    def apply_update(self):
        with self.update_lock:
            if self.scanner.running:
                raise DeviceError("掃描中不能更新，請先停止")
            self.updating = True
            try:
                self.updater.apply()
            except UpdateError as e:
                raise DeviceError(str(e))
            finally:
                self.updating = False
            self.update = {"text": "更新完成，重新啟動中…", "restarting": True}
        if self.restart:
            threading.Timer(1, self.restart).start()

    def post(self, path, body):
        if self.updating:
            raise DeviceError("正在更新，請稍候")
        if self.update.get("restarting"):
            raise DeviceError("更新完成，重新啟動中…")
        if path == "/api/config":
            self.cfg = rules.clean_config(body)
            save("config.json", self.cfg)
        elif path == "/api/scan":
            self.scanner.start(self.cfg, max(0, int(body.get("limit") or 0)))
        elif path == "/api/lock":
            self.scanner.start(self.cfg, max(0, int(body.get("limit") or 0)), lock=True)
        elif path == "/api/unlock":
            self.scanner.start(self.cfg, max(0, int(body.get("limit") or 0)), unlock=True)
        elif path == "/api/alchemy":
            colors = {"both": ("purple", "gold"), "purple": ("purple",), "gold": ("gold",)}[body["use"]]
            self.scanner.start_alchemy(self.cfg, colors, max(0, int(body["batches"])))
        elif path == "/api/stop":
            self.scanner.stop()
        elif path == "/api/update/check":
            self.check_update()
        elif path == "/api/update/apply":
            self.apply_update()
        elif path == "/api/preset/save":
            name = str(body["name"]).strip()[:40]
            if not name:
                raise ValueError("name")
            self.presets[name] = self.cfg
            save("presets.json", self.presets)
        elif path == "/api/preset/load":
            self.cfg = rules.clean_config(self.presets[body["name"]])
            save("config.json", self.cfg)
        else:
            return None
        return self.state()


def handler(app, port):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, body, kind="application/json; charset=utf-8", extra=()):
            if not isinstance(body, bytes):
                body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in extra:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.headers.get("Host") not in hosts:
                return self.send(403, {"error": "host"})
            path = self.path.split("?")[0]
            if path == "/":
                meta = json.dumps(app.meta(), ensure_ascii=False).replace("<", "\\u003c")
                page = PAGE.replace("__META__", meta)
                return self.send(200, page.encode(), "text/html; charset=utf-8")
            if path == "/api/state":
                return self.send(200, app.state())
            if path == "/api/export.csv":
                return self.send(200, app.csv(), "text/csv; charset=utf-8",
                                 [("Content-Disposition", "attachment; filename=huiying.csv")])
            if path.startswith("/api/shot/"):
                try:
                    return self.send(200, app.scanner.shots[int(path.rsplit("/", 1)[1])], "image/jpeg")
                except (ValueError, IndexError):
                    pass
            self.send(404, {"error": "not found"})

        def do_POST(self):
            if self.headers.get("Host") not in hosts or not secrets.compare_digest(
                    self.headers.get("X-Token", ""), app.token):
                return self.send(403, {"error": "請重新整理頁面"})
            try:
                size = min(int(self.headers.get("Content-Length", 0)), 100_000)
                out = app.post(self.path, json.loads(self.rfile.read(size) or b"{}"))
            except DeviceError as e:
                return self.send(409, {"error": str(e)})
            except (KeyError, TypeError, ValueError):
                return self.send(400, {"error": "設定內容不正確"})
            self.send(200 if out else 404, out or {"error": "程式版本和網頁不同，請關掉黑色視窗後重開 start.bat"})

    return Handler


class Server(ThreadingHTTPServer):
    allow_reuse_address = False      # Windows 上開著會讓兩個程式同時占用同一個埠


def main():
    app = App(Scanner(Phone, Vision()))
    try:
        server = Server(("127.0.0.1", PORT), handler(app, PORT))
    except OSError:
        print(f"工具已經開著了：http://127.0.0.1:{PORT}（若不是，請關閉占用 {PORT} 埠的程式）", flush=True)
        if "--no-browser" in sys.argv:
            sys.exit(1)
        webbrowser.open(f"http://127.0.0.1:{PORT}")
        return
    code = []

    def restart():
        code.append(RESTART)
        server.shutdown()
    app.restart = restart
    threading.Thread(target=app.check_update, args=(True,), daemon=True).start()
    print(f"繪影整理工具 {__version__}：http://127.0.0.1:{PORT}（關閉此視窗即結束）", flush=True)
    if "--no-browser" not in sys.argv:
        webbrowser.open(f"http://127.0.0.1:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
    sys.exit(code[0] if code else 0)


if __name__ == "__main__":
    main()
