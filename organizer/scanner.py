"""依勾選的套裝切換遊戲內的篩選，逐格掃描，遇到符合條件的就當場鎖定。"""
import threading
import time

import cv2
import numpy as np

from .device import ROOT, DeviceError
from .layout import prepare
from .rules import evaluate
from .vision import FILTER, LOCK, PITCH, SHOT, crop, grid, find_selected, same_header

MID_X = 616


class Stopped(Exception):
    pass


def signature(item):
    return (item["set"], item["cost"], item["level"],
            tuple((c["effect"], c["value"]) for c in item["cores"]))


class Scanner:
    def __init__(self, phone_factory, vision, wait=0.35, folder=ROOT / "data" / "layouts"):
        self.phone_factory, self.vision, self.wait, self.folder = phone_factory, vision, wait, folder
        self.items, self.shots, self.filter = [], [], None
        self.running, self.message, self.locked_count = False, "尚未掃描", 0
        self.stop_flag = threading.Event()
        self.guard = threading.Lock()

    def start(self, cfg, limit=0, lock=False):
        """只掃 cfg 勾選的套裝，每個套裝最多 limit 張；lock=True 時邊掃邊鎖。"""
        if not cfg["sets"]:
            raise DeviceError("請至少勾選一個套裝")
        with self.guard:
            if self.running:
                raise DeviceError("正在執行中")
            self.running, self.message, self.locked_count = True, "準備中…", 0
            self.stop_flag.clear()
        threading.Thread(target=self._thread, args=(cfg, limit, lock), daemon=True).start()

    def say(self, text):
        self.message = text

    def stop(self):
        self.stop_flag.set()

    def _thread(self, cfg, limit, lock):
        try:
            self.run(cfg, limit, lock)
            tail = f"，新鎖定 {self.locked_count} 張" if lock else ""
            self.message = f"完成：共 {len(self.items)} 張{tail}"
        except Stopped:
            self.message = f"已停止：讀到 {len(self.items)} 張，新鎖定 {self.locked_count} 張"
        except DeviceError as e:
            self.message = f"已中止：{e}（讀到 {len(self.items)} 張，新鎖定 {self.locked_count} 張）"
        except Exception as e:  # 背景執行緒的錯誤要顯示在介面上
            self.message = f"程式錯誤：{type(e).__name__}: {e}"
        finally:
            self.running = False

    def frame(self, menu=False):
        """每次操作手機前都重新截圖；離開繪影頁、選單蓋住列表或篩選被改掉就立刻中止。"""
        if self.stop_flag.is_set():
            raise Stopped
        img = self.phone.capture()
        # 標題列和切換完成時一模一樣，就不必每次重讀文字
        if not menu and self.filter and same_header(crop(img, FILTER), self.header) \
                and not self.vision.menu_open(img) and self.vision.has_detail(img):
            return img
        if not self.vision.is_list_page(img):
            raise DeviceError("畫面不是繪影列表，已停止操作")
        if not menu:
            if self.vision.menu_open(img):
                raise DeviceError("套裝選單擋住了列表，已停止操作")
            if self.filter and self.vision.filter_name(img) != self.filter:
                raise DeviceError("遊戲內的套裝篩選被改變，已停止操作")
        return img

    def choose_set(self, name):
        """把遊戲內的套裝篩選切換成 name，並確認真的切換了。"""
        self.filter = None
        img = self.frame(menu=True)
        if not self.vision.menu_open(img):
            if self.vision.filter_name(img) == name:
                self.filter, self.header = name, crop(img, FILTER).copy()
                return
            self.phone.tap(MID_X, (FILTER[1] + FILTER[3]) // 2)
            for _ in range(4):
                time.sleep(self.wait)
                img = self.frame(menu=True)
                if self.vision.menu_open(img):
                    break
            else:
                raise DeviceError("無法打開套裝選單")
        # 選單順序會隨角色推薦改變，所以每次都用文字找；先往下找，再往上找
        rows, ways = self.vision.menu_rows(img), [(800, 420), (420, 800)]
        for _ in range(12):
            if name in rows or not ways:
                break
            self.phone.drag(MID_X, *ways[0])
            time.sleep(0.4)
            before, rows = rows, self.vision.menu_rows(self.frame(menu=True))
            if rows.keys() == before.keys():     # 已到盡頭，換方向
                ways.pop(0)
        if name not in rows:
            raise DeviceError(f"套裝選單中找不到「{name}」")
        self.phone.tap(MID_X, rows[name])
        for _ in range(4):
            time.sleep(self.wait)
            img = self.frame(menu=True)
            if not self.vision.menu_open(img) and self.vision.filter_name(img) == name:
                self.filter, self.header = name, crop(img, FILTER).copy()
                return
        raise DeviceError(f"無法切換到「{name}」")

    def to_top(self):
        before = self.frame()
        for _ in range(80):
            self.phone.fling(MID_X, 420, 950)
            time.sleep(0.6)
            after = self.frame()
            if np.abs(crop(before, grid(before)).astype(int) - crop(after, grid(after))).mean() < 3:
                return after
            before = after
        raise DeviceError("無法捲到列表頂端")

    def open_cell(self, x, y):
        for _ in range(3):
            self.phone.tap(x, y)
            time.sleep(self.wait)
            for _ in range(2):
                img = self.frame()
                if self.vision.selected(img, x, y):
                    return img
        raise DeviceError("點選繪影後沒有反應")

    def read_stable(self, img, previous):
        """右側詳情可能晚一步更新；與上一張相同時再讀一次。"""
        item = self.vision.item(img)
        if previous and signature(item) == signature(previous):
            time.sleep(self.wait)
            img = self.frame()
            item = self.vision.item(img)
        return item, img

    def lock(self, item):
        img = self.frame()
        now = self.vision.item(img)
        if now["locked"] is not False or signature(now) != signature(item):
            return False
        self.phone.tap((LOCK[0] + LOCK[2]) // 2, (LOCK[1] + LOCK[3]) // 2)
        for _ in range(4):
            time.sleep(self.wait)
            now = self.vision.item(self.frame())
            if now["locked"] is True and signature(now) == signature(item):
                return True
        raise DeviceError("按下鎖定後無法確認結果")

    def run(self, cfg, limit=0, lock=False):
        self.phone = prepare(self.phone_factory(), self.vision, self.folder, self.say)
        self.items, self.shots, self.locked_count = [], [], 0
        self.shifts = []
        for i, name in enumerate(cfg["sets"], 1):
            self.stage = f"{name}（第 {i}／{len(cfg['sets'])} 個套裝）"
            self.message = self.stage + "：切換篩選…"
            self.choose_set(name)
            self.scan_list(cfg, limit, lock)

    def scan_list(self, cfg, limit, lock):
        """從頭到尾掃完目前篩選出的列表。"""
        img = self.to_top()
        start, done_y = len(self.items), None
        item = self.items[-1] if self.items else None
        while True:
            last_y = done_y
            for cx, y in self.vision.cells(img):
                if done_y is not None and y <= done_y + PITCH // 2:
                    continue
                x = cx
                shot = self.open_cell(x, y)
                item, shot = self.read_stable(shot, item)
                self.shots.append(cv2.imencode(".jpg", crop(shot, SHOT))[1].tobytes())
                self.items.append(item)
                if lock and evaluate(item, cfg)[0] == "lock" and self.lock(item):
                    item["locked"] = item["new"] = True
                    self.locked_count += 1
                self.message = f"{self.stage}：共讀取 {len(self.items)} 張" + (
                    f"，新鎖定 {self.locked_count} 張" if lock else "")
                if limit and len(self.items) - start >= limit:
                    return
                last_y = y
            if len(self.items) == start:
                raise DeviceError("找不到任何繪影")
            # 追蹤剛點選那張的選取框；比對畫面內容會被長得一樣的卡片誤導
            before = find_selected(self.frame(), x)
            self.phone.drag(MID_X, grid(img)[3] - 125, 480)
            time.sleep(0.5)
            img = self.frame()
            after = find_selected(img, x)
            if before is None or after is None:
                raise DeviceError("捲動後找不到選取中的繪影")
            self.shifts.append(before - after)
            if before - after < 12:
                return
            done_y = last_y - (before - after)
