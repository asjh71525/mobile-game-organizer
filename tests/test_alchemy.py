import cv2
import pytest

from fake_game import FIX, FakeGame, OtherGame
from fake_phone import KINDS
from organizer import rules, scanner as mod
from organizer.alchemy import Alchemist
from organizer.device import DeviceError
from organizer.pages import Game
from organizer.vision import Vision

CFG = {**rules.default_config(), "sets": [rules.SETS[0]]}      # 套裝刻意和新繪影不同
GOOD = {"gold": True, "cost": 4, "cores": [(rules.CRIT, 3.51), (rules.CRIT, 1.75)]}
BAD = {"gold": True, "cost": 4, "cores": [(rules.CRIT, 1.75), (rules.CHARGE, 1.81)]}
HIDDEN = {"gold": True, "cost": 3, "cores": [(rules.CHARGE, 1.67), (rules.ELEM, 4.88)], "shown": 1}
ODD = {"gold": True, "cost": 1, "cores": [(rules.CRIT, 0.92), (rules.CRIT, 5.55)]}
PURPLE = {"gold": False, "cost": 1, "cores": [(rules.CRIT, 0.46), (rules.CHARGE, 0.45)]}


@pytest.fixture(scope="module")
def vision():
    return Vision()


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)


def alchemy(vision, game, colors=("purple", "gold"), batches=1, cfg=CFG):
    s = mod.Scanner(lambda: game, vision)
    s.alchemy(cfg, colors, batches)
    return s


@pytest.mark.parametrize("name", ["main", "menu", "alchemy_menu", "painting", "alchemy", "confirm", "result"])
def test_pages_are_recognised(vision, name):
    game = Game(FakeGame(name), vision, lambda: None)
    game.phone.capture = lambda: cv2.imread(str(FIX / f"page_{name}.jpg"))
    assert game.look().name == name


def test_result_page_with_misread_text(vision):
    """1920×1080 真機上，底部小字固定被讀成這樣。"""
    game = Game(FakeGame("result"), vision, lambda: None)
    assert game.identify(game.capture(), [("點選空自處關", 1200, 1270)]) == "result"


def test_walk_both_ways(vision):
    fake = FakeGame("main")
    game = Game(fake, vision, lambda: None)
    game.goto("list")
    assert fake.page == "list"
    game.goto("alchemy")
    assert fake.page == "alchemy"
    game.goto("list")
    assert fake.page == "list"


def test_unknown_page_stops(vision):
    fake = FakeGame("main")
    fake.capture = lambda: fake.pics["main"] * 0
    fake.tap = lambda x, y: pytest.fail("認不出畫面時不該點擊")
    with pytest.raises(DeviceError):
        Game(fake, vision, lambda: None).goto("list")


def test_scan_starts_from_main_screen(vision):
    fake = FakeGame("main")
    s = mod.Scanner(lambda: fake, vision)
    s.run({**CFG, "sets": [KINDS[True]]}, limit=2)
    assert len(s.items) == 2


def test_gold_batch(vision):
    """紫色不足 5 張不湊數；升過級的不放；新繪影不看套裝，符合或讀不準的上鎖。"""
    fake = FakeGame(materials=[("purple", 1)] * 3 + [("gold", 5)] + [("gold", 1)] * 24,
                    results=[GOOD, BAD, HIDDEN, ODD])
    s = alchemy(vision, fake)
    assert [len(b) for b in fake.used] == [20]
    assert all(m["color"] == "gold" and m["level"] == 1 for m in fake.used[0])
    assert fake.locked == [GOOD, HIDDEN, ODD]
    assert (s.used, s.made, s.locked_count) == (20, 4, 3) and fake.page == "alchemy"
    assert [i["cost"] for i in s.items] == [4, 4, 3, 1]


def test_banner_and_hidden_core_do_not_cause_unsure(vision):
    """上鎖後的橫幅蓋住下一張的等級、第二條數值被擠出視窗，都要等到或捲到看得見再判斷。"""
    special = {"gold": True, "cost": 3, "cores": [(rules.ELEM, 4.27), (rules.ELEM, 4.27)], "shown": 1}
    fake = FakeGame(materials=[("gold", 1)] * 15, results=[GOOD, BAD, special])
    s = alchemy(vision, fake, ("gold",))
    assert fake.locked == [GOOD, special]
    assert [i["level"] for i in s.items] == [1, 1, 1]
    assert [i["note"] for i in s.items] == ["鍊金獲得，已鎖定", "鍊金獲得：數值不在範圍", "鍊金獲得，已鎖定"]


def test_purple_results_are_left_alone(vision):
    fake = FakeGame(materials=[("gold", 1)] * 6 + [("purple", 1)] * 7, results=[PURPLE])
    alchemy(vision, fake)
    assert [m["color"] for m in fake.used[0]] == ["purple"] * 5
    assert fake.opened == [] and fake.locked == []


def test_runs_until_materials_are_gone(vision):
    fake = FakeGame(materials=[("gold", 1)] * 21, results=[BAD] * 4 + [GOOD])
    s = alchemy(vision, fake, ("gold",), 0)
    assert [len(b) for b in fake.used] == [20, 5] and len(fake.materials) == 0
    assert fake.locked == [GOOD] and s.made == 5


def test_stop_after_confirm_still_locks(vision):
    s = mod.Scanner(None, vision)
    fake = FakeGame(materials=[("gold", 1)] * 12, results=[GOOD, GOOD], on_confirm=lambda: s.stop())
    s.phone_factory = lambda: fake
    with pytest.raises(mod.Stopped):
        s.alchemy(CFG, ("gold",), 0)
    assert len(fake.used) == 1 and fake.locked == [GOOD, GOOD]


def test_failed_lock_stops_everything(vision):
    fake = FakeGame(materials=[("gold", 1)] * 12, results=[GOOD, GOOD], dead_lock=True)
    with pytest.raises(DeviceError, match="上鎖"):
        alchemy(vision, fake, ("gold",), 0)
    assert len(fake.used) == 1 and fake.page == "result"


def test_materials_that_do_not_go_in(vision):
    fake = FakeGame(materials=[("gold", 1)] * 12, dead_tap=True)
    with pytest.raises(DeviceError):
        alchemy(vision, fake, ("gold",))
    assert fake.used == []


def test_only_level_one_is_accepted(vision):
    fake = FakeGame("alchemy", [("gold", n) for n in range(1, 10)])
    a = Alchemist(mod.Scanner(None, vision), fake)
    assert [t["lv1"] for t in a.tiles(a.game.capture())] == [True] + [False] * 8


def test_selected_mark_is_seen_when_cut_off(vision):
    """捲動後最上排的減號只露出一半，仍要認得出已經放入。"""
    fake = FakeGame("alchemy", [("gold", 1)] * 16)
    fake.sel, fake.scroll = [0, 1, 4], 11
    a = Alchemist(mod.Scanner(None, vision), fake)
    assert [t["on"] for t in a.tiles(a.game.capture())][:6] == [True, True, False, False, True, False]


def test_needs_a_combo(vision):
    with pytest.raises(DeviceError):
        mod.Scanner(None, vision).start_alchemy({**CFG, "combos": []}, ("gold",), 1)


# (解析度, 介面比例, 左側位移, 右側位移)：16:9、4:3 平板、20:9、低解析度
SCREENS = [((1920, 1080), .8, -13, -208), ((2048, 1536), 2048 / 2400, -13, -208),
           ((2400, 1080), .9, 0, 59), ((1600, 720), .6, 0, 59)]


@pytest.mark.parametrize("screen", SCREENS, ids=lambda s: "%dx%d" % s[0])
def test_other_screen_walks(vision, screen):
    fake = OtherGame(*screen)
    game = Game(fake, vision, lambda: None)
    for page in ("list", "alchemy", "list"):
        game.goto(page)
        assert fake.page == page


@pytest.mark.parametrize("screen", SCREENS, ids=lambda s: "%dx%d" % s[0])
def test_other_screen_alchemy(vision, screen):
    """排序、捲動、只放 Lv 1、合成後上鎖，在其他解析度也要一樣。"""
    materials = [("purple", 1)] * 3 + [("gold", 5)] + [("gold", 1)] * 24
    fake = OtherGame(*screen, materials=materials, results=[GOOD, BAD, HIDDEN, ODD])
    fake.desc = False                               # 一開始紫色在前，必須按到排序方向的按鈕
    s = alchemy(vision, fake, ("gold",))
    assert [len(b) for b in fake.used] == [20]
    assert all(m["color"] == "gold" and m["level"] == 1 for m in fake.used[0])
    assert fake.locked == [GOOD, HIDDEN, ODD] and fake.page == "alchemy"
    assert [i["cost"] for i in s.items] == [4, 4, 3, 1]


@pytest.mark.parametrize("screen", SCREENS, ids=lambda s: "%dx%d" % s[0])
def test_other_screen_only_level_one(vision, screen):
    fake = OtherGame(*screen, "alchemy", [("gold", n) for n in range(1, 10)])
    a = Alchemist(mod.Scanner(None, vision), fake)
    assert [t["lv1"] for t in a.tiles(a.game.capture())] == [True] + [False] * 8
