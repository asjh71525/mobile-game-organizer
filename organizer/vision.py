"""繪影頁面的圖像辨識。座標都是標準座標：2608 寬，高度至少 1200（見 layout.py）。"""
import re
from difflib import SequenceMatcher
from pathlib import Path

import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

from .rules import CHARGE, CRIT, ELEM, SETS, position

ASSETS = Path(__file__).resolve().parent / "assets"
WIDTH, MIN_HEIGHT = 2608, 1190

# (x0, y0, x1, y1)
FILTER = (440, 172, 780, 226)
MENU = (430, 242, 640, 914)     # 展開後的套裝選單
NAME = (1910, 140, 2330, 205)
LEVEL = (2335, 148, 2420, 198)
COST = (1860, 205, 2190, 252)   # 戰力旁的升降箭頭會讓文字左右移動
CORES = [(1860, 292, 2210, 344), (1860, 368, 2210, 420)]
CARD_CORES = [(1195, 803, 1470, 838), (1195, 843, 1470, 878)]   # 中央卡片上的同一組詞條
SET = (1180, 756, 1480, 800)
LOCK = (2345, 192, 2422, 266)
LOCK_AT = (2362, 208)           # 鎖頭圖樣的左上角
SHOT = (1850, 135, 2425, 430)
GRID = (382, 262, 848)          # 列表的左、上、右；下緣隨畫面高度改變

COL_X = (457, 616, 773)
PITCH = 188
LV_DY = 72          # 「Lv」文字中心在格子中心下方的距離
TAP_TOP = 290       # 格子中心至少要在這條線以下才點


def grid(img):
    """列表範圍；下方按鈕靠底，所以下緣固定離底部 175。"""
    return (*GRID, img.shape[0] - 175)


def crop(img, box):
    x0, y0, x1, y1 = box
    return img[y0:y1, x0:x1]


def match_set(text):
    """OCR 會漏掉部分繁體字，所以比對固定名單；不夠明確就回傳 None。"""
    text = text.replace("绘", "繪").replace("龙", "龍").replace("护", "護").replace("导", "導")
    text = text.replace("赐", "賜").replace("鸣", "鳴").replace("岚", "嵐").replace("钢", "鋼")
    scored = sorted(((SequenceMatcher(None, text, s).ratio(), s) for s in SETS), reverse=True)
    if scored[0][0] >= 0.6 and scored[0][0] - scored[1][0] >= 0.08:
        return scored[0][1]
    return None


def parse_core(text):
    m = re.search(r"\+?(\d{1,2}\.\d{2})\s*%", text)
    value = float(m.group(1)) if m else None
    if "心率" in text:
        effect = CRIT
    elif "充能" in text or "蓄能" in text:   # 遊戲內寫作「奧義蓄能效率」
        effect = CHARGE
    elif re.search(r"性[傷伤]害", text):
        effect = ELEM
    else:
        effect = None
    return {"effect": effect, "value": value, "text": text}


def load_gray(path):
    """cv2.imread 在 Windows 讀不了中文路徑，所以自己讀檔再解碼。"""
    return cv2.imdecode(np.frombuffer(Path(path).read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)


class Vision:
    def __init__(self):
        self.ocr = RapidOCR(intra_op_num_threads=4)     # 預設會用光所有 CPU，反而比較慢
        self.lv = load_gray(ASSETS / "lv.png")
        self.locked = load_gray(ASSETS / "locked.png")
        self.unlocked = load_gray(ASSETS / "unlocked.png")
        self.arrow = load_gray(ASSETS / "arrow.png")

    def read(self, img, box):
        res, _ = self.ocr(crop(img, box), use_det=False, use_cls=False, use_rec=True)
        return (res[0][0].strip(), float(res[0][1])) if res else ("", 0.0)

    def is_list_page(self, img):
        if img.shape[1] != WIDTH or img.shape[0] < MIN_HEIGHT:
            return False
        return self.filter_name(img) is not None and self.has_detail(img)

    def has_detail(self, img):
        return "用" in self.read(img, COST)[0]

    def filter_name(self, img):
        """目前的套裝篩選：套裝名稱、「全部」，或看不出來時 None。"""
        text = self.read(img, FILTER)[0]
        return "全部" if "全部" in text else match_set(text)

    def menu_open(self, img):
        """選單展開時，標題列由灰變成黃褐色。"""
        b, _, r = img[180:220, 700:780].reshape(-1, 3).mean(axis=0)
        return r - b > 24

    def menu_rows(self, img):
        """選單中完整可見的套裝 {名稱: 中心 y}；邊緣被切掉一半的不算。"""
        res, _ = self.ocr(crop(img, MENU))
        rows = {}
        for box, text, _ in res or []:
            y0, y1, name = box[0][1], box[2][1], match_set(text)
            if name and y1 - y0 >= 26:
                rows[name] = None if name in rows else int(y0 + y1) // 2 + MENU[1]
        return {k: y for k, y in rows.items() if y is not None}

    def gold_text(self, img):
        """主詞條的文字顏色：金色繪影是黃字 True，其他品質（紫字）False，看不出來 None。"""
        found = set()
        for box in CORES:
            px = crop(img, box).reshape(-1, 3).astype(int)
            px = px[px.max(axis=1) > 150]
            tint = np.median(px[:, 2] - px[:, 0]) if len(px) > 200 else 0
            found.add(True if tint > 15 else False if tint < -10 else None)
        return found.pop() if len(found) == 1 else None

    def purple_tile(self, img, x, y):
        """列表上的小卡是否為紫底。只在很明顯時回傳 True，其餘點開後再看文字顏色。"""
        px = img[y - 25:y + 50, x - 60:x + 61].astype(int)
        tint = px[..., 0] - px[..., 1]
        # 紫底約 0.38、金底不到 0.04；魔物圖案本身可能是紫的，所以還要確認沒有金底
        return float((tint > 25).mean()) > 0.2 and float((tint < -10).mean()) < 0.3

    def lock_scores(self, img, box=LOCK):
        """(未鎖模板分數, 已鎖模板分數, 亮黃色比例)"""
        area = crop(img, box)
        gray = cv2.cvtColor(area, cv2.COLOR_BGR2GRAY)
        a, b = (float(cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED).max())
                for t in (self.unlocked, self.locked))
        px = area.astype(int)
        yellow = (px[..., 2] > 200) & (px[..., 1] > 190) & (px[..., 0] < 170)
        return a, b, float(yellow.mean())

    def lock_state(self, img, box=LOCK):
        """False=未鎖定、True=已鎖定、None=無法判斷；形狀與顏色必須一致。"""
        a, b, yellow = self.lock_scores(img, box)
        if a >= 0.9 and a > b + 0.02 and yellow < 0.01:
            return False
        if b >= 0.9 and b > a + 0.02 and yellow > 0.03:
            return True
        return None

    def item(self, img):
        level = re.search(r"(\d{1,2})\s*$", self.read(img, LEVEL)[0])
        cost = re.search(r"用\D{0,2}([134])\s*$", self.read(img, COST)[0])
        name = re.sub(r"^.*?[·・.]\s*", "", self.read(img, NAME)[0])
        level = int(level.group(1)) if level else None
        cost = int(cost.group(1)) if cost else None
        cores = [parse_core(self.read(img, b)[0]) for b in CORES]
        for core, box in zip(cores, CARD_CORES):
            # 表上沒有的數值無法靠表檢查，改用卡片上的同一數字核對
            if position(cost, core["effect"], level, core["value"])[1] == "special":
                other = parse_core(self.read(img, box)[0])
                core["confirmed"] = (other["effect"], other["value"]) == (core["effect"], core["value"])
        return {"name": name, "gold": self.gold_text(img), "set": match_set(self.read(img, SET)[0]),
                "level": level, "cost": cost, "cores": cores,
                "locked": self.lock_state(img)}

    def selected(self, img, x, y):
        return selection_score(img, x, y) > 0.7

    def cells(self, img):
        """找出目前可點的格子中心 [(x, y)]，由上到下、由左到右。"""
        area = cv2.cvtColor(crop(img, grid(img)), cv2.COLOR_BGR2GRAY)
        res = cv2.matchTemplate(area, self.lv, cv2.TM_CCOEFF_NORMED)
        h, w = self.lv.shape
        out = []
        while True:
            _, score, _, (x, y) = cv2.minMaxLoc(res)
            if score < 0.7:
                break
            res[max(0, y - h):y + h, max(0, x - w):x + w] = -1
            cx, cy = x + w // 2 + GRID[0], y + h // 2 + GRID[1] - LV_DY
            col = min(COL_X, key=lambda c: abs(c + 25 - cx))
            if abs(col + 25 - cx) < 45 and TAP_TOP <= cy <= grid(img)[3] - 40:
                out.append((col, cy))
        rows = []
        for x, y in sorted(out, key=lambda p: p[1]):
            if rows and y - rows[-1][0] < PITCH // 2:
                rows[-1][1].add(x)
            else:
                rows.append((y, {x}))
        # 卡片由左到右排滿：非最後一列必有三格，最後一列補到最右邊的命中處
        return [(x, y) for i, (y, xs) in enumerate(rows)
                for x in COL_X if i < len(rows) - 1 or x <= max(xs)]


def same_header(a, b):
    """兩張圖的套裝篩選標題列是否相同（文字不同時至少約 3.4%的像素明顯改變）。"""
    return float((cv2.absdiff(a, b).max(axis=2) > 60).mean()) < 0.01


def find_selected(img, x):
    """在 x 這一欄找黃色選取框的中心 y；找不到回傳 None。"""
    sides = []
    for side in (-72, 72):
        strip = img[GRID[1]:grid(img)[3], x + side - 6:x + side + 7].astype(int)
        yellow = (strip[..., 2] > 170) & (strip[..., 1] > 170) & (strip[..., 0] < 150)
        # 框線上偶有一兩個像素的雜訊，補起 4 像素以內的缺口
        solid = cv2.morphologyEx(yellow.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 1), np.uint8))
        found = []
        for col in solid.T:             # 卡片本身也是黃的，只認長度和格子一樣高的直線
            d = np.diff(np.concatenate([[0], col.astype(int), [0]]))
            found += [(a + b) / 2 for a, b in zip(np.where(d == 1)[0], np.where(d == -1)[0])
                      if 150 <= b - a <= 200]
        sides.append(found)
    pairs = [(abs(a - b), (a + b) / 2) for a in sides[0] for b in sides[1] if abs(a - b) <= 8]
    return GRID[1] + int(min(pairs)[1]) if pairs else None


def selection_score(img, x, y):
    """選取中的格子左右有亮黃色外框；回傳外框上黃色像素的比例。"""
    best = []
    for side in (-72, 72):
        strip = img[y - 50:y + 50, x + side - 6:x + side + 7].astype(int)
        b, g, r = strip[..., 0], strip[..., 1], strip[..., 2]
        yellow = (r > 170) & (g > 170) & (b < 150)
        best.append(float(yellow.mean(axis=0).max()))
    return min(best)
