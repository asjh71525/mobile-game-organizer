"""遊戲頁面導覽：從主畫面走到繪影列表或繪影鍊金。

每一步都先用文字認出目前在哪一頁才點；認不出來就停止，不猜。
座標以 2608×1200 為準，其他解析度依介面比例換算，靠右的圖示從右緣算起。
"""
import time

import cv2
import numpy as np

from .device import DeviceError
from .layout import shrink
from .vision import ASSETS, WIDTH, load_gray

MENU_WORDS = ("招募", "背包", "好友", "任務", "成就", "排行榜", "發明", "成長指南")
NAMES = {"list": "繪影列表", "alchemy": "繪影鍊金"}


class Page:
    """一張畫面和上面的文字。lines = [(文字, 中心 x, 中心 y)]"""

    def __init__(self, img, lines, name):
        self.img, self.lines, self.name = img, lines, name

    def find(self, *words, exact=None):
        for text, x, y in self.lines:
            if all(w in text for w in words) and (exact is None or len(text) <= exact):
                return x, y
        return None


class Game:
    def __init__(self, phone, vision, check, wait=0.5):
        """check：每次操作前呼叫，使用者按停止時由它丟出例外。"""
        self.phone, self.vision, self.check, self.wait = phone, vision, check, wait
        self.menu_icon = load_gray(ASSETS / "menu.png")

    # ---- 截圖與點擊（參考座標） ----
    def capture(self):
        img = self.phone.capture()
        h, w = img.shape[:2]
        if w <= h:
            raise DeviceError("手機要橫放")
        self.scale = min(h / 1200, w / 2400)
        img = shrink(img, self.scale)
        self.h, self.w = img.shape[:2]
        return img

    def right(self, x):
        """標準畫面上靠右元件的 x → 目前畫面的 x。"""
        return x + self.w - WIDTH

    def low(self, y):
        """標準畫面上貼著底部的元件的 y → 目前畫面的 y。"""
        return y + self.h - 1200

    def mid(self, x):
        return x + (self.w - WIDTH) // 2

    def tap(self, x, y):
        self.phone.tap(x * self.scale, y * self.scale)

    def swipe(self, x, y0, y1, ms=900):
        s = self.scale
        self.phone.swipe(x * s, y0 * s, y1 * s, ms)

    # ---- 認頁面 ----
    def read(self, img, box=None, shrink_to=1.0):
        x0, y0, x1, y1 = box or (0, 0, img.shape[1], img.shape[0])
        part = img[y0:y1, x0:x1]
        if shrink_to != 1:
            part = cv2.resize(part, None, fx=shrink_to, fy=shrink_to, interpolation=cv2.INTER_AREA)
        res, _ = self.vision.ocr(part)
        return [(t, int((b[0][0] + b[2][0]) / 2 / shrink_to) + x0, int((b[0][1] + b[2][1]) / 2 / shrink_to) + y0)
                for b, t, _ in res or []]

    def look(self):
        img = self.capture()
        lines = self.read(img, shrink_to=0.5)
        return Page(img, lines, self.identify(img, lines))

    def identify(self, img, lines):
        def has(*words):
            return any(all(w in t for w in words) for t, _, _ in lines)
        if has("消耗所選材料"):
            return "confirm"
        if has("點選空"):            # 縮放後的小字，「白」常被讀成「自」
            return "result"
        if has("品質及以下") and (has("快速放入") or has("清空選")):
            return "alchemy"
        if sum("查點" in t for t, _, _ in lines) >= 2:
            return "alchemy_menu"
        title = next((t for t, x, y in lines if y < 100 and x < 700 and "/" in t and "冒" in t), None)
        if title:
            return "painting" if "影" in title.split("/")[1] else "adventurer"
        if has("非主控"):
            return "list"
        if sum(has(w) for w in MENU_WORDS) >= 3:
            return "menu"
        return "main" if self.menu_score(img) > 0.6 else None

    def menu_score(self, img):
        """主畫面右上角的四方格圖示；背景是遊戲場景，所以只比亮部的形狀。"""
        part = cv2.cvtColor(img[20:140, -330:-120], cv2.COLOR_BGR2GRAY)
        bright = cv2.GaussianBlur((part > 170).astype(np.uint8) * 255, (5, 5), 0)
        return float(cv2.matchTemplate(bright, self.menu_icon, cv2.TM_CCOEFF_NORMED).max())

    # ---- 導覽 ----
    def goto(self, target):
        lost = 0
        for _ in range(16):
            self.check()
            page = self.look()
            if page.name == target:
                return page
            if page.name is None:       # 可能正在切換畫面，等一下再看
                lost += 1
                if lost > 5:
                    raise DeviceError("認不出目前的畫面，請回到遊戲主畫面再試")
                time.sleep(self.wait * 2)
                continue
            lost = 0
            self.step(page, target)
            time.sleep(self.wait * 2)
        raise DeviceError(f"走不到{NAMES[target]}，請回到遊戲主畫面再試")

    def step(self, page, target):
        name = page.name
        if name in ("confirm", "result"):
            raise DeviceError("遊戲停在鍊金確認或結果畫面，請先自行處理")
        if name == "main":
            return self.tap(self.right(2390), 72)
        if name == "menu":
            spot = page.find("冒", "者", exact=3) if target == "list" else page.find("金", exact=2)
            if spot and spot[1] > 400:
                return self.tap(spot[0], spot[1] - 40)
            down = target == "alchemy"
            return self.swipe(self.right(1920), *((1040, 560) if down else (560, 1040)))
        if name == "alchemy_menu" and target == "alchemy":
            spot = page.find("影", "金")
            if not spot:
                raise DeviceError("找不到「繪影鍊金」")
            return self.tap(*spot)
        if name == "adventurer" and target == "list":
            return self.tap(self.right(2382), 512)      # 右排第三個：繪影
        if name == "painting" and target == "list":
            return self.tap(708, 600)
        self.tap(self.right(2382), 56)                  # 返回
