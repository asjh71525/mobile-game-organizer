"""透過 scrcpy 附帶的 adb 截圖與點擊。"""
import struct
import subprocess
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
GAME = "com.tencent.mhadv"


class DeviceError(RuntimeError):
    pass


class Phone:
    def __init__(self):
        found = sorted(ROOT.glob("scrcpy*/**/adb.exe"))
        if not found:
            raise DeviceError("找不到 scrcpy 資料夾裡的 adb.exe")
        self.adb = str(found[0])
        lines = self._run("devices").decode(errors="replace").splitlines()[1:]
        ready = [x.split()[0] for x in lines if x.strip().endswith("\tdevice")]
        if len(ready) != 1:
            raise DeviceError(f"需要剛好一支已授權的手機，目前有 {len(ready)} 支")
        self.serial = ready[0]

    def _run(self, *args):
        try:
            r = subprocess.run([self.adb, *args], capture_output=True, timeout=20,
                               creationflags=subprocess.CREATE_NO_WINDOW)
        except subprocess.TimeoutExpired:
            raise DeviceError("手機沒有回應")
        if r.returncode:
            raise DeviceError("adb 失敗：" + r.stderr.decode(errors="replace").strip()[:200])
        return r.stdout

    def shell(self, cmd):
        return self._run("-s", self.serial, "shell", cmd)

    def capture(self):
        for left in (2, 1, 0):      # 截圖不會操作手機，偶發逾時可以放心重試
            try:
                raw = self._run("-s", self.serial, "exec-out", "screencap")
                break
            except DeviceError:
                if not left:
                    raise
        if len(raw) < 16:
            raise DeviceError("截圖失敗")
        w, h = struct.unpack("<II", raw[:8])
        head = len(raw) - w * h * 4
        if head not in (12, 16):
            raise DeviceError("截圖格式不支援")
        rgba = np.frombuffer(raw, np.uint8, offset=head).reshape(h, w, 4)
        return cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)

    def tap(self, x, y):
        self.shell(f"input tap {int(x)} {int(y)}")

    def drag(self, x, y0, y1):
        """慢速拖曳並停住再放開，避免慣性滑動。"""
        steps = [f"input motionevent DOWN {x} {y0}"]
        steps += [f"input motionevent MOVE {x} {int(y0 + (y1 - y0) * i / 8)}" for i in range(1, 9)]
        steps += ["sleep 0.25", f"input motionevent MOVE {x} {y1}", f"input motionevent UP {x} {y1}"]
        self.shell("; ".join(steps))

    def swipe(self, x, y0, y1, ms):
        self.shell(f"input swipe {int(x)} {int(y0)} {int(x)} {int(y1)} {int(ms)}")

    def fling(self, x, y0, y1):
        self.shell(f"input swipe {x} {y0} {x} {y1} 150")
