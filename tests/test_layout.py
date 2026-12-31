from pathlib import Path

import cv2
import pytest

from fake_phone import KINDS, FakePhone, OtherScreen
from organizer import layout, rules, scanner as mod
from organizer.device import DeviceError
from organizer.vision import COL_X, Vision, find_selected

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def vision():
    return Vision()


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)


class Still:
    def __init__(self, img):
        self.img = img

    def capture(self):
        return self.img


@pytest.mark.parametrize("name,scale", [("1920x1080", .8), ("1600x720", .6), ("2048x1536", .8533)])
def test_locate_real_screens(vision, name, scale):
    img = cv2.imread(str(FIX / f"screen_{name}.jpg"))
    found = layout.locate(img, vision)
    view = found.view(img)
    item = vision.item(view)
    assert abs(found.scale - scale) < 0.004
    assert (item["set"], item["cost"], item["level"], item["locked"]) == ("影繪之引導", 1, 10, False)
    assert [c["value"] for c in item["cores"]] == [2.91, 3.64]
    assert find_selected(view, COL_X[0]) and find_selected(view, COL_X[1]) is None


def test_profile_is_saved_reused_and_repaired(vision, tmp_path, monkeypatch):
    img = cv2.imread(str(FIX / "screen_1600x720.jpg"))
    calls, real = [], layout.locate
    monkeypatch.setattr(layout, "locate", lambda *a: calls.append(1) or real(*a))
    first = layout.prepare(Still(img), vision, tmp_path).layout
    again = layout.prepare(Still(img), vision, tmp_path).layout
    assert len(calls) == 1 and list(again.right) == list(first.right)
    moved = cv2.copyMakeBorder(img, 0, 0, 20, 0, cv2.BORDER_REPLICATE)[:, :1600]    # 瀏海換邊
    assert layout.prepare(Still(moved), vision, tmp_path).layout.left != first.left
    assert len(calls) == 2
    (tmp_path / "1600x720.json").write_text("{壞掉", encoding="utf-8")
    layout.prepare(Still(img), vision, tmp_path)
    assert len(calls) == 3


def test_native_screen_needs_no_profile(vision, tmp_path):
    layout.prepare(FakePhone(5), vision, tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("size", [(2608, 1200), (2400, 1080), (1080, 2400)])
def test_wrong_page_is_refused(vision, tmp_path, size):
    img = cv2.resize(cv2.imread(str(FIX / "battle.png")), size)
    with pytest.raises(DeviceError):
        layout.prepare(Still(img), vision, tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("size,scale,left,right", [((2400, 1080), .9, 0, 40), ((1920, 1080), .8, -13, -210)])
def test_scan_and_lock_on_other_screen(vision, tmp_path, size, scale, left, right):
    phone = OtherScreen(size, scale, left, right, count=30)
    s = mod.Scanner(lambda: phone, vision, folder=tmp_path)
    s.run({**rules.default_config(), "sets": [KINDS[True], KINDS[False]]}, lock=True)
    assert [i["set"] for i in s.items] == [KINDS[True]] * 10 + [KINDS[False]] * 20
    assert {i for i in range(30) if phone.kind(i)} <= phone.locked
    assert len(phone.locked) == s.locked_count


def test_unlock_on_other_screen(vision, tmp_path):
    """在 16:9 畫面上只解鎖組合不符合的，符合的保持鎖定。"""
    phone = OtherScreen((1920, 1080), .8, -13, -210, count=12)
    phone.locked = set(range(12))
    cfg = {**rules.default_config(), "sets": [KINDS[True], KINDS[False]]}
    s = mod.Scanner(lambda: phone, vision, folder=tmp_path)
    s.run(cfg, limit=1)
    cost, cores = s.items[0]["cost"], [c["effect"] for c in s.items[0]["cores"]]
    s.run({**cfg, "combos": [c for c in cfg["combos"] if c != rules.combo_key(cost, cores)]}, unlock=True)
    assert phone.locked == {i for i in range(12) if not phone.kind(i)}
    assert s.unlocked_count == 4
