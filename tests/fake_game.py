"""模擬整個遊戲：主畫面、選單、冒險者、繪影列表與繪影鍊金。底圖是真機截圖，會變的部分另外畫上去。"""
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from fake_phone import FIX, FakePhone
from organizer import rules

SHOW = {rules.CRIT: "會心率", rules.ELEM: "屬性傷害", rules.CHARGE: "奧義蓄能效率"}
LOCK_BOX = (slice(82, 166), slice(1558, 1642))
PITCH, TOP = 155, 190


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
        self.phone = FakePhone(14)

    # ---- 畫面 ----
    def order(self):
        gold = [m for m in self.materials if m["color"] == "gold"]
        rest = [m for m in self.materials if m["color"] != "gold"]
        return gold + rest if self.desc else rest + gold

    def max_scroll(self):
        return max(0, (len(self.materials) + 1) // 2 * PITCH - 850)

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
            if not 100 < y < 1400:
                continue
            cell = (self.gold_cell if m["color"] == "gold" else self.purple_cell).copy()
            if m["level"] != 1:
                cell[100:130, 82:98] = 30
                cv2.putText(cell, str(m["level"]), (83, 126), cv2.FONT_HERSHEY_SIMPLEX, .85, (230,) * 3, 2, cv2.LINE_AA)
            canvas[y:y + 150, x:x + 425] = cell
            if m["id"] in self.sel:
                canvas[y:y + 41, x + 381:x + 423] = (60, 60, 190)
        img[TOP:1045, 195:1050] = canvas[400:400 + 1045 - TOP, :855]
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
            n = int((y - TOP + self.scroll) // PITCH * 2 + (x > 620))
            if n < len(self.materials) and not self.dead_tap:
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
