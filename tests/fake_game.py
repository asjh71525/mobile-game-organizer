"""模擬整個遊戲：主畫面、選單、冒險者、繪影列表與繪影鍊金。底圖是真機截圖，會變的部分另外畫上去。"""
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from fake_phone import FIX, FakePhone, OtherScreen
from organizer import rules

SHOW = {rules.CRIT: "會心率", rules.ELEM: "屬性傷害", rules.CHARGE: "奧義蓄能效率"}
LOCK_BOX = (slice(82, 166), slice(1558, 1642))
PITCH, TOP = 155, 190
PANEL = (1094, 75, 1769, 1120)      # 點材料時跳出的詳情面板，置中


def load(name):
    return cv2.imread(str(FIX / name))


def write(img, items):
    """items = [(文字, 中心 x, 中心 y, 大小, 顏色 BGR)]"""
    pic = Image.fromarray(img[..., ::-1])
    draw = ImageDraw.Draw(pic)
    for text, x, y, size, color in items:
        draw.text((x, y), text, font=ImageFont.truetype("msjh.ttc", size), fill=color[::-1], anchor="mm")
    return np.array(pic)[..., ::-1].copy()


class FakeGame:
    def __init__(self, page="main", materials=(), results=(), dead_lock=False, dead_tap=False, on_confirm=None):
        self.page, self.dead_lock, self.dead_tap, self.on_confirm = page, dead_lock, dead_tap, on_confirm
        self.pics = {n: load(f"page_{n}.jpg") for n in
                     ("main", "menu", "menu_end", "alchemy_menu", "painting", "alchemy", "confirm", "result")}
        self.popup, self.popup_locked = load("popup_open.jpg"), load("popup_locked.jpg")
        self.gold_cell = self.pics["alchemy"][190:340, 195:620].copy()
        self.purple_cell = load("tile_purple.png")
        self.purple_cell[:60, 375:] = self.gold_cell[:60, 375:]
        self.materials = [{"id": i, "color": c, "level": lv} for i, (c, lv) in enumerate(materials)]
        self.results, self.sel, self.used, self.locked, self.opened = list(results), [], [], [], []
        self.desc, self.scroll, self.new, self.open = True, 0, [], None
        self.low, self.toast = False, 0     # 詳情視窗捲到下面了嗎；「已鎖定」橫幅還會出現在幾張截圖上
        self.panel = False
        self.phone, self.extra = FakePhone(14), 0      # extra：畫面比 1200 高多少，清單會跟著變長

    # ---- 畫面 ----
    def order(self):
        gold = [m for m in self.materials if m["color"] == "gold"]
        rest = [m for m in self.materials if m["color"] != "gold"]
        return gold + rest if self.desc else rest + gold

    def max_scroll(self):
        return max(0, (len(self.materials) + 1) // 2 * PITCH - 850 - self.extra)

    def capture(self):
        if self.page == "list":
            return self.phone.capture()
        if self.page == "alchemy":
            return self.draw_list()
        if self.page == "result":
            return self.draw_popup() if self.open is not None else self.draw_result()
        return self.pics[self.page].copy()

    def draw_list(self):
        img = self.pics["alchemy"].copy()
        canvas = np.full((2400, 870, 3), 25, np.uint8)
        for n, m in enumerate(self.order()):
            y, x = n // 2 * PITCH - self.scroll + 400, n % 2 * 425
            if not 100 < y < 2200:
                continue
            cell = (self.gold_cell if m["color"] == "gold" else self.purple_cell).copy()
            if m["level"] != 1:
                cell[100:130, 82:98] = 30
                cv2.putText(cell, str(m["level"]), (83, 126), cv2.FONT_HERSHEY_SIMPLEX, .85, (230,) * 3, 2, cv2.LINE_AA)
            canvas[y:y + 150, x:x + 425] = cell
            if m["id"] in self.sel:
                canvas[y:y + 41, x + 381:x + 423] = (60, 60, 190)
        self.strip = canvas[400:400 + 1045 - TOP + self.extra, :855]
        img[TOP:1045, 195:1050] = canvas[400:400 + 1045 - TOP, :855]
        if self.panel:
            img[PANEL[1]:PANEL[3], PANEL[0]:PANEL[2]] = 35
        n = len(self.sel)
        img[445:495, 1850:2425] = 25
        text = [(f"鍊金值: {n * 100}/{max(5, (n + 4) // 5 * 5) * 100}", 2000, 470, 32, (230,) * 3),
                (f"+{n // 5}件", 2370, 468, 32, (90, 230, 150))]
        if n:
            img[735:785, 2225:2405] = 40
            text.append(("清空選擇", 2313, 758, 34, (230,) * 3))
        return write(img, text)

    def spots(self):
        n = len(self.new)
        return [round(1303 + (i - (n - 1) / 2) * 401) for i in range(n)]

    def draw_result(self):
        base = self.pics["result"]
        img = base.copy()
        img[330:870] = 20
        text = []
        for x, r in zip(self.spots(), self.new):
            card = base[330:870, 521:881].astype(float)
            if r["gold"]:
                card *= (.35, 1.1, 1.05)
            card = card.clip(0, 255).astype(np.uint8)
            card[325:510, 35:325] = (130, 205, 225) if r["gold"] else (191, 217, 230)
            img[330:870, x - 180:x + 180] = card
            text += [("繪影・搔鳥", x, 680, 36, (30,) * 3), ("影繪之水御", x, 750, 28, (30,) * 3)]
            text += [(f"{SHOW[e]}+{v:.2f}%", x, 785 + 35 * k, 26, (30,) * 3) for k, (e, v) in enumerate(r["cores"])]
        return write(img, text)

    def draw_popup(self):
        r, img = self.new[self.open], self.popup.copy()
        if self.open in self.now_locked:
            img[LOCK_BOX] = self.popup_locked[LOCK_BOX]
        img[205:250, 1540:1640] = 40
        img[335:375, 1590:1632] = 10
        img[800:940, 1000:1605] = 30
        text = [("超凡" if r["gold"] else "卓越", 1590, 229, 32, (120, 230, 240)), (str(r["cost"]), 1608, 355, 32, (220,) * 3)]
        for k, (e, v) in enumerate(r["cores"][:2 if self.low else r.get("shown", 2)]):
            text.append((f"{SHOW[e]}+{v:.2f}%", 1180, 837 + 70 * k, 32, (120, 230, 240)))
        img = write(img, text)
        if self.toast:
            self.toast -= 1
            img[255:330, 900:1750] = 20
            img = write(img, [("繪影・火龍已鎖定，無法被投入作為繪影升級材料", 1310, 290, 32, (230,) * 3)])
        return img

    # ---- 操作 ----
    def swipe(self, x, y0, y1, ms):
        if self.page in ("menu", "menu_end"):
            self.page = "menu_end" if y1 < y0 else "menu"
        elif self.page == "result" and self.open is not None:
            self.low = y1 < y0
        elif self.page == "alchemy":
            self.scroll = int(max(0, min(self.max_scroll(), self.scroll + (y0 - y1) * 1.18)))

    def drag(self, *a):
        self.phone.drag(*a)

    def fling(self, *a):
        self.phone.fling(*a)

    def tap(self, x, y):
        near = lambda a, b, r=45: abs(x - a) < r and abs(y - b) < r
        back, page = near(2382, 56), self.page
        if page == "list":
            if back:
                self.page = "painting"
            else:
                self.phone.tap(x, y)
        elif page == "main":
            self.page = "menu" if near(2390, 72) else page
        elif page in ("menu", "menu_end"):
            if back:
                self.page = "main"
            elif page == "menu" and near(1838, 660, 60):
                self.page = "painting"
            elif page == "menu_end" and near(1838, 885, 60):
                self.page = "alchemy_menu"
            else:
                raise AssertionError(f"點到選單上不該點的地方 {x},{y}")
        elif page == "alchemy_menu":
            assert back or near(2062, 264, 60)
            self.page = "main" if back else "alchemy"
        elif page == "painting":
            self.page = "menu" if back else "list" if near(708, 600) else page
        elif page == "alchemy":
            self.tap_alchemy(x, y, near, back)
        elif page == "confirm":
            if near(1565, 805, 80):
                self.synthesize()
            elif near(1046, 805, 80):
                self.page = "alchemy"
        elif page == "result":
            self.tap_result(x, y, near)

    def tap_alchemy(self, x, y, near, back):
        if back:
            self.page = "main"
        elif near(2313, 758, 60):
            assert self.sel, "不該使用快速放入"
            self.sel = []
        elif near(904, 1102):
            self.desc, self.scroll = not self.desc, 0
        elif near(2133, 1100, 60):
            if len(self.sel) >= 5:
                self.page = "confirm"
        elif 195 < x < 1040 and TOP < y < 1045:
            self.tap_tile(x, y)
        elif not (PANEL[0] < x < PANEL[2] and PANEL[1] < y < PANEL[3]):
            self.panel = self.panel == "opening"

    def tap_tile(self, x, y):
        if 195 < x < 1040:
            n = int((y - TOP + self.scroll) // PITCH * 2 + (x > 620))
            if n < len(self.materials) and not self.dead_tap:
                self.panel = "opening"        # 慢一拍才跳出來，這時點空白處關不掉
                pick, left = self.order()[n]["id"], x - 195 - (x > 620) * 425
                if pick not in self.sel:
                    self.sel.append(pick)
                elif left > 380 and (y - TOP + self.scroll) % PITCH < 42:
                    self.sel.remove(pick)       # 點減號才會取消，點卡片只會顯示詳情
                assert len(self.sel) <= 20

    def synthesize(self):
        self.used.append([m for m in self.materials if m["id"] in self.sel])
        self.materials = [m for m in self.materials if m["id"] not in self.sel]
        n, self.sel, self.scroll = len(self.sel) // 5, [], 0
        self.new, self.results = self.results[:n], self.results[n:]
        self.page, self.open, self.now_locked = "result", None, set()
        if self.on_confirm:
            self.on_confirm()

    def tap_result(self, x, y, near):
        if self.open is not None:
            if near(1600, 124):
                if not self.dead_lock:
                    self.now_locked ^= {self.open}
                    self.toast = 6
            elif not 970 < x < 1645:
                self.open = None
            return
        for i, cx in enumerate(self.spots()):
            if abs(cx - x) < 170 and 350 < y < 850:
                self.open, self.low = i, False
                self.opened.append(self.new[i])
                return
        for i, r in enumerate(self.new):
            if i in self.now_locked:
                self.locked.append(r)
            else:
                self.materials.append({"id": 1000 + len(self.used) * 10 + i, "level": 1,
                                       "color": "gold" if r["gold"] else "purple"})
        self.page = "alchemy"


class OtherGame(FakeGame):
    """同一個遊戲換成別的解析度。排版依真機切換解析度後的樣子：
    清單和開始按鈕貼底，右側貼右上，視窗與鍊金結果置中。"""

    def __init__(self, size, scale, left, right, *args, **kw):
        super().__init__(*args, **kw)
        self.phone = OtherScreen(size, scale, left, right, count=14)
        self.size, self.scale, self.left = size, scale, left
        self.W, self.H = round(size[0] / scale), round(size[1] / scale)
        self.dx, self.extra = self.W - 2608, self.H - 1200

    def areas(self):
        """[(標準畫面上的範圍, 位移)]，後面的蓋過前面的。"""
        full, e = (0, 0, 2608, 1200), self.extra
        if self.page in ("confirm", "result"):
            return [(full, (self.dx // 2, e // 2))]
        if self.page == "alchemy":
            return [((0, 0, 1100, 1045), (self.left, 0)), ((0, 1045, 1100, 1200), (self.left, e)),
                    ((1700, 0, 2608, 960), (self.dx, 0)), ((1700, 960, 2608, 1200), (self.dx, e))]
        return [((0, 0, 1300, 1200), (self.left, 0)), ((1300, 0, 2608, 1200), (self.dx, 0))]

    def capture(self):
        if self.page == "list":
            return self.phone.capture()
        img, out = super().capture(), np.full((self.H, self.W, 3), 25, np.uint8)
        for (x0, y0, x1, y1), (dx, dy) in self.areas():
            a, b, c, d = max(0, x0 + dx), max(0, y0 + dy), min(self.W, x1 + dx), min(self.H, y1 + dy)
            out[b:d, a:c] = img[b - dy:d - dy, a - dx:c - dx]
        if self.page == "alchemy":
            out[TOP:1045 + self.extra, 195 + self.left:1050 + self.left] = self.strip
            if self.panel:
                x0, y0, x1, y1 = self.panel_box()
                out[y0:y1, x0:x1] = 35
        return cv2.resize(out, self.size, interpolation=cv2.INTER_AREA)

    def panel_box(self):
        dx, dy = self.dx // 2, self.extra // 2
        return PANEL[0] + dx, PANEL[1] + dy, PANEL[2] + dx, PANEL[3] + dy

    def tap(self, x, y):
        if self.page == "list" and not (x > self.size[0] - 330 * self.scale and y < 110 * self.scale):
            return self.phone.tap(x, y)
        x, y = x / self.scale, y / self.scale
        if self.page == "list":
            return super().tap(x - self.dx, y)
        if self.page == "alchemy" and self.panel:
            x0, y0, x1, y1 = self.panel_box()
            if x0 < x < x1 and y0 < y < y1:
                return
        if self.page == "alchemy" and x < 1100 and TOP < y < 1045 + self.extra:
            return self.tap_tile(x - self.left, y)
        for (x0, y0, x1, y1), (dx, dy) in reversed(self.areas()):
            if x0 <= x - dx < x1 and y0 <= y - dy < y1:
                return super().tap(x - dx, y - dy)
        if self.page == "result":
            super().tap(300, 1120)      # 視窗外的空白處
        elif self.page == "alchemy" and (self.H < 1700 or 60 < y < self.H - 60):    # 4:3 真機的邊緣點了沒反應
            self.panel = self.panel == "opening"

    def swipe(self, x, y0, y1, ms):
        super().swipe(x / self.scale, y0 / self.scale, y1 / self.scale, ms)
