"""只在本機開放的操作介面。執行：python -m organizer.server"""
import csv
import io
import json
import secrets
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import rules
from .device import ROOT, DeviceError, Phone
from .scanner import Scanner
from .vision import Vision

PORT = 8765
DATA = ROOT / "data"
PAGE = Path(__file__).with_name("ui.html")
STATUS = {"lock": "符合，未鎖定", "locked": "已鎖定", "skip": "不處理", "unsure": "待確認"}


def load(name, default):
    try:
        return json.loads((DATA / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save(name, value):
    DATA.mkdir(exist_ok=True)
    (DATA / name).write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


class App:
    def __init__(self, scanner):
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
            if item.get("new"):
                why = "這次鎖定的"
            cores = [{**c, "pos": rules.position(item["cost"], c["effect"], item["level"], c["value"])[0]}
                     for c in item["cores"]]
            out.append({**item, "id": i, "cores": cores, "state": state, "why": why})
        return out

    def state(self):
        s = self.scanner
        return {"running": s.running, "message": s.message, "items": self.rows(),
                "config": self.cfg, "presets": sorted(self.presets)}

    def meta(self):
        return {"token": self.token, "sets": rules.SETS, "table": rules.TABLE,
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

    def post(self, path, body):
        if path == "/api/config":
            self.cfg = rules.clean_config(body)
            save("config.json", self.cfg)
        elif path == "/api/scan":
            self.scanner.start(self.cfg, max(0, int(body.get("limit") or 0)))
        elif path == "/api/lock":
            self.scanner.start(self.cfg, max(0, int(body.get("limit") or 0)), lock=True)
        elif path == "/api/stop":
            self.scanner.stop()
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
                page = PAGE.read_text(encoding="utf-8").replace("__META__", meta)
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
            self.send(200 if out else 404, out or {"error": "not found"})

    return Handler


def main():
    app = App(Scanner(Phone, Vision()))
    server = ThreadingHTTPServer(("127.0.0.1", PORT), handler(app, PORT))
    print(f"繪影整理工具：http://127.0.0.1:{PORT}（關閉此視窗即結束）", flush=True)
    if "--no-browser" not in sys.argv:
        webbrowser.open(f"http://127.0.0.1:{PORT}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
