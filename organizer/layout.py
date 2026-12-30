"""版面定位：把任何解析度的畫面換算成標準座標（2608 寬、介面比例 1）。

遊戲的左側列表、中央卡片、右側詳情各自靠邊，所以分三區各記一組位移。
第一次遇到新解析度時完整定位並存檔，之後直接讀檔。
"""
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import cv2
import numpy as np

from .device import DeviceError
from .rules import SETS
from .vision import CARD_CORES, COL_X, LOCK_AT, PITCH, SET, WIDTH, match_set, parse_core

ZONES = {"left": (0, 1000), "center": (1000, 1700), "right": (1700, WIDTH)}
# 標記圖樣在標準座標中的左上角
ARROW_AT = (786, 178)
CARD_X = 1326                   # 中央卡片文字的中心


@dataclass
class Layout:
    size: list                      # 截圖的 [寬, 高]
    scale: float = 1.0
    left: tuple = (0, 0)
    center: tuple = (0, 0)
    right: tuple = (0, 0)

    def view(self, img):
        """截圖 → 標準座標畫面。"""
        h, w = img.shape[:2]
        if [w, h] != list(self.size):
            raise DeviceError("畫面大小改變，已停止操作")
        img = shrink(img, self.scale)
        h, w = img.shape[:2]
        if w == WIDTH and not any((*self.left, *self.center, *self.right)):
            return img
        out = np.zeros((h, WIDTH, 3), np.uint8)
        for name, (x0, x1) in ZONES.items():
            dx, dy = getattr(self, name)
            a, b = max(0, x0 + dx), min(w, x1 + dx)
            c, d = max(0, dy), min(h, h + dy)
            if b > a and d > c:
                out[c - dy:d - dy, a - dx:b - dx] = img[c:d, a:b]
        return out

    def point(self, x, y):
        """標準座標 → 手機座標。"""
        name = next(n for n, (x0, x1) in ZONES.items() if x0 <= x < x1)
        dx, dy = getattr(self, name)
        return round((x + dx) * self.scale), round((y + dy) * self.scale)


class View:
    """包住手機，讓其他程式只看得到標準座標。"""

    def __init__(self, phone, layout):
        self.phone, self.layout = phone, layout

    def capture(self):
        return self.layout.view(self.phone.capture())

    def tap(self, x, y):
        self.phone.tap(*self.layout.point(x, y))

    def drag(self, x, y0, y1):
        (a, b), (_, c) = self.layout.point(x, y0), self.layout.point(x, y1)
        self.phone.drag(a, b, c)

    def fling(self, x, y0, y1):
        (a, b), (_, c) = self.layout.point(x, y0), self.layout.point(x, y1)
        self.phone.fling(a, b, c)


def shrink(img, scale):
    if scale == 1:
        return img
    h, w = img.shape[:2]
    mode = cv2.INTER_AREA if scale > 1 else cv2.INTER_CUBIC
    return cv2.resize(img, (round(w / scale), round(h / scale)), interpolation=mode)


def find(gray, tmpl, x0, y0, x1, y1):
    """在範圍內找圖樣，回傳 (分數, x, y)。"""
    part = gray[y0:y1, x0:x1]
    if part.shape[0] < tmpl.shape[0] or part.shape[1] < tmpl.shape[1]:
        return 0.0, 0, 0
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(part, tmpl, cv2.TM_CCOEFF_NORMED))
    return score, x + x0, y + y0


def find_left(gray, arrow):
    """篩選欄右端的箭頭：左側區域的定位點。"""
    h, w = gray.shape
    return find(gray, arrow, int(w * .15), 0, int(w * .45), int(h * .3))


def rows_of(vision, gray, left):
    """列表中「Lv」文字的 y（每排取一個），用來量列距。"""
    x0, x1 = max(0, COL_X[0] - 80 + left[0]), COL_X[-1] + 80 + left[0]
    res = cv2.matchTemplate(gray[:, x0:x1], vision.lv, cv2.TM_CCOEFF_NORMED)
    best = res.max(axis=1)
    out = []
    while best.max() > 0.8:
        y = int(best.argmax())
        out.append(y)
        best[max(0, y - PITCH // 2):y + PITCH // 2] = -1
    return sorted(y for y in out if y > 300 + left[1])


def find_scale(img, vision, arrow):
    """介面縮放比例。先試遊戲的規則（以 2:1 為界取高或寬），不合再逐一嘗試。"""
    h, w = img.shape[:2]
    guess = min(h / 1200, w / 2400)

    def score(s):
        return find_left(cv2.cvtColor(shrink(img, s), cv2.COLOR_BGR2GRAY), arrow)[0]
    if score(guess) < 0.85:
        tries = [guess * 1.03 ** k for k in range(-20, 21)]
        guess = max(tries, key=score)
        if score(guess) < 0.8:
            raise DeviceError("定位失敗：找不到「套裝篩選」欄（請停在繪影列表並收起選單）")
    for _ in range(3):                  # 用列距核對並修正
        gray = cv2.cvtColor(shrink(img, guess), cv2.COLOR_BGR2GRAY)
        _, x, y = find_left(gray, arrow)
        ys = rows_of(vision, gray, (x - ARROW_AT[0], y - ARROW_AT[1]))
        if len(ys) < 2:
            raise DeviceError("定位失敗：列表至少要有兩排繪影")
        steps = np.diff(ys)
        if any(abs(d - PITCH) > PITCH * .06 for d in steps):
            raise DeviceError("定位失敗：繪影的排列間距不符")
        ratio = (ys[-1] - ys[0]) / (PITCH * len(steps))
        if abs(ratio - 1) < 0.006:      # 量測誤差範圍內就相信原值
            break
        guess *= ratio
    return guess


def find_center(img, vision):
    """中央卡片：用套裝名稱與兩條詞條的文字位置，算出相對標準座標的位移。"""
    h, w = img.shape[:2]
    x0, y0 = int(w * .35), int(h * .4)
    res, _ = vision.ocr(img[y0:int(h * .95), x0:int(w * .66)])
    boxes = [((b[0][0] + b[2][0]) / 2 + x0, (b[0][1] + b[2][1]) / 2 + y0, t) for b, t, _ in res or []]
    want = [(CARD_X, (b[1] + b[3]) / 2) for b in (SET, *CARD_CORES)]
    for sx, sy, text in boxes:
        if match_set(text) not in SETS:
            continue
        got = [(sx, sy)]
        for wx, wy in want[1:]:
            near = [(x, y) for x, y, t in boxes if abs(y - sy - wy + want[0][1]) < 12 and abs(x - sx) < 40
                    and parse_core(t)["effect"]]
            got += near[:1]
        if len(got) == 3:
            return tuple(round(float(np.mean([g[i] - k[i] for g, k in zip(got, want)]))) for i in (0, 1))
    raise DeviceError("定位失敗：找不到中央卡片的套裝與詞條")


def locate(img, vision):
    """完整定位；任何一項找不到就報錯，不猜。"""
    h, w = img.shape[:2]
    if w <= h:
        raise DeviceError("定位失敗：手機要橫放")
    scale = find_scale(img, vision, vision.arrow)
    ref = shrink(img, scale)
    gray = cv2.cvtColor(ref, cv2.COLOR_BGR2GRAY)
    rh, rw = gray.shape
    _, x, y = find_left(gray, vision.arrow)
    left = (x - ARROW_AT[0], y - ARROW_AT[1])
    score, x, y = max(find(gray, t, int(rw * .7), 0, rw, int(rh * .35))
                      for t in (vision.unlocked, vision.locked))
    if score < 0.85:
        raise DeviceError("定位失敗：找不到鎖頭圖示")
    right = (x - LOCK_AT[0], y - LOCK_AT[1])
    out = Layout([w, h], float(scale), left, find_center(ref, vision), right)
    missing = check(out.view(img), vision, full=True)
    if missing:
        raise DeviceError("定位失敗：讀不到" + "、".join(missing))
    return out


def check(view, vision, full=False):
    """用換算後的畫面實際讀一張卡，回傳讀不到的項目。"""
    out = []
    if not vision.is_list_page(view):
        return ["繪影列表"]
    gray = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
    marks = [((vision.unlocked, vision.locked), LOCK_AT)]
    if not vision.menu_open(view):      # 選單展開時箭頭會翻轉
        marks.append(((vision.arrow,), ARROW_AT))
    for tmpls, (tx, ty) in marks:
        h, w = tmpls[0].shape
        score, x, y = max(find(gray, t, tx - 15, ty - 15, tx + w + 15, ty + h + 15) for t in tmpls)
        if score < 0.8 or abs(x - tx) > 4 or abs(y - ty) > 4:
            return ["正確的版面位置"]
    if vision.lock_state(view) is None:
        out.append("鎖頭")
    if full:
        item = vision.item(view)
        out += [n for n, v in (("套裝", item["set"]), ("佔用", item["cost"]), ("等級", item["level"])) if v is None]
        if any(c["effect"] is None or c["value"] is None for c in item["cores"]):
            out.append("主詞條")
        if len(vision.cells(view)) < 4:
            out.append("列表格子")
    return out


def prepare(phone, vision, folder, say=lambda text: None):
    """取得可用的版面：內建 → 設定檔 → 重新定位。回傳包好的手機。"""
    img = phone.capture()
    h, w = img.shape[:2]
    path = Path(folder) / f"{w}x{h}.json"
    known = [Layout([w, h])] if (w, h) == (WIDTH, 1200) else []
    try:
        known.insert(0, Layout(**json.loads(path.read_text(encoding="utf-8"))))
    except (OSError, ValueError, TypeError):
        pass
    for layout in known:
        if not check(layout.view(img), vision):
            return View(phone, layout)
    say(f"第一次使用 {w}×{h}，正在定位…" if not known else "版面和設定檔不符，重新定位…")
    layout = locate(img, vision)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(layout)), encoding="utf-8")
    return View(phone, layout)
