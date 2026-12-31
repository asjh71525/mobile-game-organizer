"""繪影鍊金：逐張確認後放入未鎖定的 Lv 1 繪影，合成後先把符合條件的新繪影上鎖。

遊戲的材料清單本來就不含已鎖定的繪影。每批只放同一種品質，金色材料才一定產出金色。
"""
import re
import time

import cv2
import numpy as np

from .device import DeviceError
from .pages import Game
from .rules import SETS, evaluate
from .vision import ASSETS, load_gray, match_set, parse_core

QUALITY = {"purple": "紫色", "gold": "金色"}
BATCH, NEED = 20, 5
LIST = (180, 190, 1050, 1045)       # 材料清單；下緣和排序列一樣貼著畫面底部
TILE = (-125, -65, -8, 50)          # 小圖相對於坩堝圖示左上角的位置
LEVEL = (-72, 0, 0, 58)
SORT_BAR, SORT_WAY = (520, 1102), (904, 1102)
BLANK = (300, 1120)
PANEL_X, PANEL_HALF = 1430, 525     # 材料詳情面板：中心 x、高度的一半；上下置中
POPUP = (970, 60, 1645, 1130)
POPUP_LOCK = (1558, 82, 1642, 166)
LOCK_ICON = (1580, 104)             # 鎖圖示模板在標準畫面上的位置，用來推算視窗的上下位移


def tint(px):
    """底色：gold / purple / None。"""
    d = px[..., 0].astype(int) - px[..., 1].astype(int)
    gold, purple = float((d < -10).mean()), float((d > 15).mean())
    if gold > 0.5 and purple < 0.15:
        return "gold"
    if purple > 0.2 and gold < 0.45:
        return "purple"
    return None


class Mismatch(DeviceError):
    """放入的材料和預期不同；已清空選擇，可以重來。"""


class Alchemist:
    def __init__(self, scanner, phone):
        self.s, self.vision = scanner, scanner.vision
        self.game = Game(phone, self.vision, self.check, scanner.wait)
        self.pot = load_gray(ASSETS / "pot.png")
        lv1 = load_gray(ASSETS / "lv1.png")
        # 縮放過的畫面，文字可能落在半個像素上，所以多備幾個位移半像素的模板
        self.lv1 = [cv2.warpAffine(lv1, np.float32([[1, 0, dx], [0, 1, dy]]), lv1.shape[::-1],
                                   borderMode=cv2.BORDER_REPLICATE) for dx in (0, .5) for dy in (0, .5)]

    def check(self):
        self.s.check_stop()

    def pause(self, times=1):
        time.sleep(self.s.wait * times)

    # ---- 讀材料清單 ----
    def list_box(self, img):
        x0, y0, x1, y1 = LIST
        return x0, y0, x1, y1 + img.shape[0] - 1200

    def list_part(self, img):
        x0, y0, x1, y1 = self.list_box(img)
        return img[y0:y1, x0:x1]

    def tiles(self, img):
        """清單上完整可見的材料：[{x, y, on, color, lv1}]，x、y 是可點的位置。"""
        x0, y0, x1, y1 = self.list_box(img)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        res = cv2.matchTemplate(gray[y0:y1, x0:x1], self.pot, cv2.TM_CCOEFF_NORMED)
        out = []
        while True:
            _, score, _, (x, y) = cv2.minMaxLoc(res)
            if score < 0.8:
                break
            res[max(0, y - 40):y + 40, max(0, x - 40):x + 40] = -1
            x, y = x + x0, y + y0
            if y + TILE[1] < y0 + 5 or y + TILE[3] > y1 - 5:
                continue
            tile = img[y + TILE[1]:y + TILE[3], x + TILE[0]:x + TILE[2]]
            corner = img[y - 62:y - 42, x + 244:x + 282].astype(int)    # 減號的下半，最上排被切到也看得見
            red = (corner[..., 2] > 140) & (corner[..., 1] < 90) & (corner[..., 0] < 90)
            out.append({"x": x + 60, "y": y, "on": float(red.mean()) > 0.3,
                        "color": tint(tile), "lv1": self.is_lv1(gray, x, y)})
        return sorted(out, key=lambda t: (t["y"] // 60, t["x"]))

    def is_lv1(self, gray, x, y):
        """小圖右下角是不是「1級」。真的都在 0.9 以上，換成其他數字不到 0.7；1 的部分另外再比一次。"""
        area = gray[y + LEVEL[1]:y + LEVEL[3], x + LEVEL[0]:x + LEVEL[2]]
        score, (a, b), lv1 = max(((s, at, t) for t in self.lv1 for _, s, _, at in
                                  [cv2.minMaxLoc(cv2.matchTemplate(area, t, cv2.TM_CCOEFF_NORMED))]),
                                 key=lambda m: m[0])
        if score < 0.82:
            return False
        one = area[max(0, b - 1):b + 31, max(0, a - 1):a + 17]
        return float(cv2.matchTemplate(one, lv1[:, :16], cv2.TM_CCOEFF_NORMED).max()) > 0.65

    def value(self, img):
        """(放入的張數, 會得到的張數)；讀不清楚時為 None。"""
        g = self.game
        text = [t for t, _, _ in g.read(img, (g.right(1830), 440, g.right(2430), 500))]
        put = next((re.search(r"(\d+)\s*/\s*\d+", t) for t in text if "/" in t), None)
        got = next((re.search(r"\+\s*(\d)", t) for t in text if "+" in t), None)
        return int(put.group(1)) // 100 if put else None, int(got.group(1)) if got else None

    def settled(self):
        """等清單停止捲動再回傳畫面，否則會點到隔壁那張。"""
        img = self.game.capture()
        for _ in range(10):
            self.pause()
            last, img = img, self.game.capture()
            if cv2.absdiff(self.list_part(last), self.list_part(img)).mean() < 1:
                break
        return img

    # ---- 放材料 ----
    def clear(self):
        page = self.game.look()
        spot = page.find("清空選") if page.name == "alchemy" else None
        if spot:
            self.game.tap(*spot)
            self.pause(2)

    def sort_for(self, color):
        """依稀有度排序，並讓要用的品質排在最前面；沒有這種品質時回傳 False。"""
        page = self.game.goto("alchemy")
        if not any("稀有度" in t for t, x, y in page.lines if y > self.game.low(1070) and x < 900):
            self.game.tap(SORT_BAR[0], self.game.low(SORT_BAR[1]))
            self.pause(2)
            spot = next(((x, y) for t, x, y in self.game.look().lines if "稀有度" in t and y < self.game.low(1070)), None)
            if not spot:
                raise DeviceError("無法切換成稀有度排序")
            self.game.tap(*spot)
            self.pause(3)
        for turn in range(2):
            tiles = self.tiles(self.settled())
            if tiles and tiles[0]["color"] == color:
                return True
            if not tiles:
                return False
            self.game.tap(SORT_WAY[0], self.game.low(SORT_WAY[1]))
            self.pause(3)
        return False

    def close_panel(self):
        """點材料會跳出詳情面板，畫面較窄時會蓋住右排的減號；點空白處關掉。
        點面板下緣到畫面底部的中間：4:3 的畫面太靠邊緣時點了沒反應。"""
        h = self.game.h
        self.game.tap(self.game.mid(PANEL_X), (h / 2 + PANEL_HALF + h) / 2)
        self.pause()

    def pick(self, color):
        """放入最多 20 張指定品質的 Lv 1 繪影，回傳張數（5 的倍數）。"""
        for left in (2, 1, 0):
            try:
                return self.pick_once(color)
            except Mismatch:
                if not left:
                    raise

    def pick_once(self, color):
        self.clear()
        if not self.sort_for(color):
            return 0
        img, picked = self.settled(), 0
        while picked < BATCH:
            tiles = self.tiles(img)
            todo = [t for t in tiles if not t["on"] and t["color"] == color and t["lv1"]][:BATCH - picked]
            for t in todo:
                self.check()
                self.game.tap(t["x"], t["y"])
                self.pause()
            if todo:
                self.close_panel()
            picked += len(todo)
            img = self.confirm_count(picked)
            for retry in range(4):
                on = {(t["x"], t["y"]) for t in self.tiles(img) if t["on"]}
                missing = any((t["x"], t["y"]) not in on for t in todo)
                if not missing or retry == 3:
                    break
                self.close_panel()          # 面板可能慢一拍才跳出來，剛才沒關到
                img = self.game.capture()
            if missing:
                self.clear()
                raise Mismatch("材料沒有正確放入，已取消選擇")
            if any(t["color"] not in (color, None) for t in tiles):
                break                               # 已經排到另一種品質
            if picked < BATCH:
                self.check()
                self.game.swipe(622, 980, 515, 1500)
                part = self.list_part(img)
                img = self.settled()
                if cv2.absdiff(part, self.list_part(img)).mean() < 2:
                    break                           # 捲到底了
        extra = picked % NEED if picked >= NEED else 0
        on = [t for t in self.tiles(img) if t["on"]][-extra:] if extra else []
        for t in on:                    # 點卡片只會顯示詳情，要點右上角的減號才會取消
            self.game.tap(t["x"] + 203, t["y"] - 58)
            self.pause()
            self.close_panel()
        if extra:
            picked -= len(on)
            self.confirm_count(picked)
        return picked

    def confirm_count(self, want):
        """確認遊戲顯示的張數和放入的一致。"""
        for _ in range(4):
            self.pause()
            img = self.game.capture()
            if self.value(img)[0] == want:
                return img
        self.clear()
        raise Mismatch(f"放入的張數和預期的 {want} 張不符，已取消選擇")

    # ---- 合成 ----
    def wait_page(self, name, tries, error):
        for _ in range(tries):
            self.pause()
            page = self.game.look()
            if page.name == name:
                return page
        raise DeviceError(error)

    def make(self, color, picked, cfg):
        page = self.game.look()
        count = picked // NEED
        start = page.find("開始")
        if page.name != "alchemy" or not start or self.value(page.img) != (picked, count):
            raise DeviceError("開始鍊金前的確認不符，已停止")
        self.check()
        self.game.tap(*start)
        page = self.wait_page("confirm", 8, "沒有出現鍊金確認視窗，已停止")
        spot = page.find("確定", exact=2)
        if not spot:
            raise DeviceError("找不到「確定」，已停止")
        self.check()
        self.game.tap(*spot)
        # 從這裡開始材料已經用掉，按停止也要先把新繪影處理完
        self.s.used += picked
        page = self.wait_page("result", 40, "沒有看到鍊金結果，請到遊戲中確認新繪影")
        cards = self.cards(count)
        self.s.made += count
        for card in cards:
            if color == "gold" or card["color"] != "purple":     # 紫色材料只會產出紫色以下，不必點開
                self.inspect(card, cfg)
        self.game.tap(*BLANK)
        self.wait_page("alchemy", 12, "鍊金結果關不掉，已停止")

    def cards(self, count):
        """結果頁上的新繪影：位置、底色、套裝與兩條主詞條。"""
        for _ in range(5):
            img = self.game.capture()
            lines = self.game.read(img, (0, 330, img.shape[1], self.game.low(860)))
            names = sorted((x, y, t) for t, x, y in lines if re.search(r"影\s*[·・.]", t))
            out = []
            for x, y, name in names:
                below = sorted((ly, t) for t, lx, ly in lines if abs(lx - x) < 120 and 20 < ly - y < 170)
                cores = [c for c in (parse_core(t) for _, t in below) if c["value"] is not None]
                sets = [m for m in (match_set(t) for _, t in below if "%" not in t) if m]
                out.append({"x": x, "y": y - 140, "name": re.sub(r"^.*?[·・.]\s*", "", name), "cores": cores,
                            "set": sets[0] if sets else None,
                            "color": tint(np.hstack([img[y + 120:y + 165, x + d:x + d + 20] for d in (-170, 150)]))})
            if len(out) == count and all(len(c["cores"]) == 2 for c in out):
                return out
            self.pause(2)
        raise DeviceError("新繪影讀不清楚，畫面已停在鍊金結果，請自行確認要不要上鎖")

    def popup_box(self, img, box):
        """詳情視窗上的區域。視窗的高低隨畫面比例改變，所以先找到鎖圖示再推算；找不到時為 None。"""
        x0, x1 = self.game.mid(POPUP_LOCK[0]), self.game.mid(POPUP_LOCK[2])
        gray = cv2.cvtColor(img[:img.shape[0] // 2, x0:x1], cv2.COLOR_BGR2GRAY)
        score, y = max((s, at[1]) for t in (self.vision.locked, self.vision.unlocked) for _, s, _, at in
                       [cv2.minMaxLoc(cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED))])
        dy = y - LOCK_ICON[1]
        if score < 0.85 or POPUP_LOCK[1] + dy < 0:
            return None
        return self.game.mid(box[0]), max(0, box[1] + dy), self.game.mid(box[2]), box[3] + dy

    def lock_state(self, img):
        box = self.popup_box(img, POPUP_LOCK)
        return self.vision.lock_state(img, box) if box else None

    def read_popup(self, img):
        """詳情視窗的 (全部文字, 佔用, 等級, 看得到的主詞條)。"""
        text = [t for t, _, _ in self.game.read(img, self.popup_box(img, POPUP) or self.popup)]
        whole = "\n".join(text)
        cost = re.search(r"用\D{0,2}([134])\s*$", whole, re.M)
        level = re.search(r"Lv\s*(\d{1,2})\s*$", whole, re.M | re.I)
        return (whole, int(cost.group(1)) if cost else None, int(level.group(1)) if level else None,
                [c for c in map(parse_core, text) if c["value"] is not None and c["effect"]])

    def inspect(self, card, cfg):
        """點開新繪影，核對品質、佔用與數值；符合條件或沒把握的都上鎖。"""
        failed = DeviceError("新繪影的詳情打不開，畫面已停在鍊金結果，請自行確認要不要上鎖")
        self.game.tap(card["x"], card["y"])
        for _ in range(8):
            self.pause()
            img = self.game.capture()
            if self.lock_state(img) is not None:
                break
        else:
            raise failed
        x0, y0, x1, y1 = self.popup = self.popup_box(img, POPUP)
        for _ in range(12):             # 上一張的「已鎖定」橫幅會蓋住等級幾秒，等它消失再讀
            whole, cost, level, shown = self.read_popup(img)
            if cost and level and "已鎖定" not in whole and "無法被" not in whole:
                break
            self.pause()
            img = self.game.capture()
        match = lambda cores: [(a["effect"], a["value"]) == (b["effect"], b["value"])
                               for a, b in zip(cores, card["cores"])]
        same = match(shown)
        if len(same) < 2 or not all(same):      # 說明文字長時第二條會被擠出視窗，往下捲再核對
            self.game.swipe(self.game.mid(1400), y0 + 840, y0 + 540, 500)
            for _ in range(4):
                self.pause()
                lower = match(self.read_popup(self.game.capture())[3])
                if len(lower) == 2:
                    same = lower
                    if all(same):
                        break
        gold = True if "超凡" in whole else False if "卓越" in whole or "稀有" in whole else None
        cores = [{**c, "confirmed": i < len(same) and same[i]} for i, c in enumerate(card["cores"])]
        if not same or not all(same):
            gold = None                 # 兩處數值對不起來，當作讀不清
        item = {"name": card["name"], "set": card["set"], "any_set": True, "gold": gold, "cores": cores,
                "cost": cost, "level": level,
                "locked": self.lock_state(img)}
        state, why = evaluate(item, cfg)
        self.s.shots.append(cv2.imencode(".jpg", img[y0:y1, x0:x1])[1].tobytes())
        self.s.items.append(item)
        if state in ("lock", "unsure") and item["locked"] is False:
            self.lock()
            item["locked"], item["note"] = True, "鍊金獲得，" + ("已鎖定" if state == "lock" else f"先鎖起來：{why}")
            self.s.locked_count += 1
        elif not item["locked"]:
            item["note"] = f"鍊金獲得：{why}"
        self.game.tap(*BLANK)
        self.wait_page("result", 8, "詳情視窗關不掉，已停止")

    def lock(self):
        box = self.popup_box(self.game.capture(), POPUP_LOCK)
        if not box:
            raise DeviceError("找不到鎖定按鈕，畫面已停在鍊金結果，請自行上鎖")
        self.game.tap((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)
        for _ in range(6):
            self.pause()
            if self.lock_state(self.game.capture()) is True:
                return
        raise DeviceError("新繪影上鎖後無法確認結果，畫面已停在鍊金結果，請自行上鎖")

    def run(self, cfg, colors, batches):
        self.s.message = "前往繪影鍊金…"
        self.game.goto("alchemy")
        done = 0
        for color in colors:
            while not batches or done < batches:
                self.s.message = f"第 {done + 1} 批（{QUALITY[color]}）：放入材料…{self.s.alchemy_tally()}"
                picked = self.pick(color)
                if picked < NEED:
                    self.clear()
                    break
                self.s.message = f"第 {done + 1} 批（{QUALITY[color]}）：合成 {picked} 張…{self.s.alchemy_tally()}"
                self.make(color, picked, cfg)
                done += 1
