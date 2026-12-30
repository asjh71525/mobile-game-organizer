"""模擬手機：可捲動的繪影列表、套裝選單、兩種詳情畫面、可切換的鎖定。"""
from pathlib import Path

import cv2
import numpy as np

from organizer.vision import COL_X, GRID, LOCK, PITCH, SHOT

FIX = Path(__file__).parent / "fixtures"
FIRST_Y = 344
# 選單三個捲動位置（真機截圖）中，每一列的中心 y
MENU = [("menu_top", {"全部": 290, "影繪之破龍": 380, "不屈毀滅者": 468, "影繪之猛力": 557,
                      "影繪之灼焰": 646, "影繪之水御": 736, "影繪之湧雷": 825}),
        ("menu_mid", {"影繪之湧雷": 284, "影繪之武技": 373, "影繪之引導": 463, "影繪之恩賜": 552,
                      "影繪之守護": 641, "影繪之共鳴": 730, "影繪之冰霜": 820}),
        ("menu_end", {"影繪之引導": 333, "影繪之恩賜": 423, "影繪之守護": 511, "影繪之共鳴": 600,
                      "影繪之冰霜": 690, "鋼龍之嵐威": 780, "風暴之主宰": 868})]
KINDS = {True: "影繪之武技", False: "影繪之共鳴"}


class FakePhone:
    def __init__(self, count=26, leave_after=None, dead_lock=False, same=False, dead_menu=False, height=1200,
                 purple=()):
        self.purple, self.opened = set(purple), []
        self.purple_detail = cv2.imread(str(FIX / "purple_detail.png"))
        purple_tile = cv2.imread(str(FIX / "purple_tile.png"))
        self.height, self.bottom = height, height - 175
        self.a = cv2.imread(str(FIX / "list_lv1.png"))
        self.b = cv2.imread(str(FIX / "detail_lv10.png"))
        self.lock_icon = cv2.imread(str(FIX / "locked_lv10.png"))[LOCK[1]:LOCK[3], LOCK[0]:LOCK[2]]
        self.count, self.scroll, self.sel = count, 300, 0
        self.locked, self.taps = set(), 0
        self.filter, self.open, self.page, self.dead_menu = "全部", False, 0, dead_menu
        self.menus = [cv2.imread(str(FIX / f"{n}.png")) for n, _ in MENU]
        self.closed = cv2.imread(str(FIX / "filter_closed.png"))
        self.leave_after, self.dead_lock = leave_after, dead_lock
        rng = np.random.default_rng(1)
        src = [(x, y) for y in (344, 721, 910) for x in COL_X]
        self.tiles = []
        for i in range(count):
            x, y = src[i % 9]
            t = self.a[y - 84:y + 86, x - 71:x + 71].copy()
            t[60:110, 40:100] = rng.integers(0, 160, 3)
            self.tiles.append(purple_tile if i in self.purple else self.tiles[0] if same and i else t)

    def kind(self, i):
        return i % 3 == 0        # 每三張有一張是 Lv10 櫻火龍

    def view(self):
        return [i for i in range(self.count) if self.filter in ("全部", KINDS[self.kind(i)])]

    def max_scroll(self):
        return max(0, (len(self.view()) + 2) // 3 * PITCH - (self.bottom - GRID[1]) + 10)

    def capture(self):
        if self.leave_after is not None and self.taps >= self.leave_after:
            return cv2.imread(str(FIX / "battle.png"))
        img = (self.b if self.kind(self.sel) else self.a).copy()
        img = cv2.copyMakeBorder(img, 0, self.height - 1200, 0, 0, cv2.BORDER_REPLICATE)
        img[160:240, 380:850] = self.a[160:240, 380:850]
        canvas = np.full((self.bottom + 400, img.shape[1], 3), 25, np.uint8)
        for n, i in enumerate(self.view()):
            t = self.tiles[i]
            x, y = COL_X[n % 3], FIRST_Y + n // 3 * PITCH - self.scroll
            if 100 < y < self.bottom + 200:
                canvas[y - 84:y + 86, x - 71:x + 71] = t
                if i == self.sel:
                    cv2.rectangle(canvas, (x - 72, y - 86), (x + 72, y + 87), (90, 240, 240), 5)
        img[GRID[1]:self.bottom, GRID[0]:GRID[2]] = canvas[GRID[1]:self.bottom, GRID[0]:GRID[2]]
        if self.sel in self.purple:
            img[SHOT[1]:SHOT[3], SHOT[0]:SHOT[2]] = self.purple_detail
        if self.sel in self.locked:
            img[LOCK[1]:LOCK[3], LOCK[0]:LOCK[2]] = self.lock_icon
        if self.filter != "全部":
            img[160:240, 380:850] = self.closed
            for menu, (_, rows) in zip(self.menus, MENU):
                if self.filter in rows:
                    y = rows[self.filter] - 160
                    img[179:219, 440:610] = menu[y - 20:y + 20, 50:220]
        if self.open:
            head = img[172:226, 440:690].copy()
            img[160:920, 380:850] = self.menus[self.page]
            img[172:226, 440:690] = head
        return img

    def tap(self, x, y):
        if self.open:
            rows = MENU[self.page][1]
            name = min(rows, key=lambda k: abs(rows[k] - y))
            if not self.dead_menu:
                self.filter, self.open, self.scroll = name, False, 0
                self.sel = self.view()[0] if self.view() else self.sel
            return
        if y < 240 and x < 850:
            self.open = True
            return
        self.taps += 1
        if LOCK[0] <= x <= LOCK[2] and LOCK[1] <= y <= LOCK[3]:
            if not self.dead_lock:
                self.locked ^= {self.sel}
            return
        for n, i in enumerate(self.view()):
            cy = FIRST_Y + n // 3 * PITCH - self.scroll
            if abs(COL_X[n % 3] - x) < 71 and abs(cy - y) < 84:
                self.sel = i
                self.opened.append(i)

    def drag(self, x, y0, y1):
        if self.open:
            self.page = max(0, min(2, self.page + (1 if y1 < y0 else -1)))
            return
        self.scroll = max(0, min(self.max_scroll(), self.scroll + y0 - y1 - 17))

    def fling(self, x, y0, y1):
        self.scroll = max(0, self.scroll - 900)


class OtherScreen(FakePhone):
    """同一支模擬手機，但畫面換成另一種解析度與左右邊距。"""

    def __init__(self, size, scale, left, right, **kw):
        super().__init__(height=round(size[1] / scale), **kw)
        self.size, self.scale = size, scale
        self.zones = [(380, 1000, left), (1000, 1700, right // 2), (1700, 2608, right)]

    def capture(self):
        img = super().capture()
        if img.shape[0] != self.height:
            return img
        out = np.full((self.height, round(self.size[0] / self.scale), 3), 25, np.uint8)
        for x0, x1, dx in self.zones:
            part = img[:, x0:min(x1, out.shape[1] - dx)]
            out[:, x0 + dx:x0 + dx + part.shape[1]] = part
        return cv2.resize(out, self.size, interpolation=cv2.INTER_AREA)

    def ref(self, x, y):
        x, y = x / self.scale, y / self.scale
        dx = next(d for a, b, d in reversed(self.zones) if x >= a + d)
        return x - dx, y

    def tap(self, x, y):
        super().tap(*self.ref(x, y))

    def drag(self, x, y0, y1):
        super().drag(x, round(y0 / self.scale), round(y1 / self.scale))
