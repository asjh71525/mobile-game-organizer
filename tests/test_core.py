from pathlib import Path

import cv2
import numpy as np
import pytest

from organizer import rules
from organizer.vision import COL_X, LOCK, SHOT, Vision, match_set, find_selected, parse_core

FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="session")
def vision():
    return Vision()


def make(**kw):
    item = {"name": "x", "set": "影繪之武技", "cost": 4, "level": 10, "locked": False, "gold": True,
            "cores": [{"effect": rules.CRIT, "value": 4.68}, {"effect": rules.CRIT, "value": 7.02}]}
    return {**item, **kw}


def test_twelve_combos():
    assert [sum(c.startswith(f"{n}|") for c in rules.COMBOS) for n in (1, 3, 4)] == [6, 3, 3]


def test_every_table_value_is_a_node():
    for cost, effects in rules.TABLE.items():
        for e, (lv1, lv10) in effects.items():
            for i in range(4):
                assert rules.position(cost, e, 1, lv1[i]) == (i, "table")
                assert rules.position(cost, e, 10, lv10[i]) == (i, "table")


def elem(value, level=1, **kw):
    core = {"effect": rules.ELEM, "value": value, **kw}
    return make(cost=3, level=level, cores=[core, dict(core)])


@pytest.mark.parametrize("value,state", [(2.44, "skip"), (3.26, "lock"), (3.91, "lock"), (4.88, "skip")])
def test_range_includes_both_ends(value, state):
    cfg = rules.default_config()
    cfg["range"]["3|屬性傷害"] = [1, 2]
    assert rules.evaluate(elem(value), cfg)[0] == state


def test_special_value():
    cfg = rules.default_config()                      # 節點 3～4
    assert rules.evaluate(elem(8.50, 10, confirmed=True), cfg)[0] == "lock"
    assert rules.evaluate(elem(8.50, 10, confirmed=False), cfg)[0] == "unsure"
    cfg["range"]["3|屬性傷害"] = [1, 2]
    assert rules.evaluate(elem(8.50, 10, confirmed=True), cfg)[0] == "skip"
    assert rules.evaluate(elem(9.90, 10), cfg)[0] == "unsure"


def test_config_validation_and_old_format():
    old = rules.default_config()
    del old["range"]
    old["min"] = {k: 1 for k in rules.default_config()["range"]}
    assert rules.clean_config(old)["range"]["1|會心率"] == [1, 3]
    for bad in ([2, 1], [-1, 2], [0, 4], ["0", 3], [float("nan"), 3]):
        cfg = rules.default_config()
        cfg["range"]["1|會心率"] = bad
        with pytest.raises(ValueError):
            rules.clean_config(cfg)


def test_any_and_all():
    cfg = rules.default_config()
    assert rules.evaluate(make(), cfg)[0] == "lock"
    cfg["mode"] = "all"
    assert rules.evaluate(make(), cfg)[0] == "skip"


def test_set_and_combo_filters():
    cfg = rules.default_config()
    cfg["sets"].remove("影繪之武技")
    assert rules.evaluate(make(), cfg)[0] == "skip"
    cfg = rules.default_config()
    cfg["combos"].remove("4|會心率+會心率")
    assert rules.evaluate(make(), cfg)[0] == "skip"


@pytest.mark.parametrize("change", [
    {"set": None}, {"level": None}, {"cost": None}, {"locked": None},
    {"cores": [{"effect": rules.CRIT, "value": 7.62}, {"effect": rules.CRIT, "value": 7.02}]},
    {"level": 5, "cores": [{"effect": rules.CRIT, "value": 5.07}, {"effect": rules.CRIT, "value": 5.07}]}])
def test_uncertain_is_never_locked(change):
    assert rules.evaluate(make(**change), rules.default_config())[0] == "unsure"


def test_locked_is_left_alone():
    assert rules.evaluate(make(locked=True), rules.default_config())[0] == "locked"


def test_only_certain_mismatch_is_extra():
    cfg = rules.default_config()
    cfg["mode"] = "all"
    assert rules.evaluate(make(locked=True), cfg) == ("extra", "數值不在範圍")
    cfg = rules.default_config()
    cfg["combos"].remove("4|會心率+會心率")
    assert rules.evaluate(make(locked=True), cfg) == ("extra", "組合未勾選")
    cfg["sets"].remove("影繪之武技")
    assert rules.evaluate(make(locked=True), cfg)[0] == "locked"


@pytest.mark.parametrize("change", [
    {"set": None}, {"level": None}, {"cost": None},
    {"cores": [{"effect": rules.CRIT, "value": 7.62}, {"effect": rules.CRIT, "value": 7.02}]},
    {"cores": [{"effect": rules.CRIT, "value": 5.00}, {"effect": rules.CRIT, "value": 3.46}]},
    {"cores": [{"effect": None, "value": None}, {"effect": rules.CRIT, "value": 3.46}]},
    {"level": 5, "cores": [{"effect": rules.CRIT, "value": 2.51}, {"effect": rules.CRIT, "value": 2.51}]}])
def test_uncertain_is_never_extra(change):
    cfg = rules.default_config()
    cfg["combos"] = []
    assert rules.evaluate(make(locked=True, **change), cfg)[0] == "locked"


def test_only_gold_is_handled():
    cfg = rules.default_config()
    assert rules.evaluate(make(gold=False), cfg) == ("skip", "不是金色")
    assert rules.evaluate(make(gold=None), cfg)[0] == "unsure"
    for gold in (False, None):
        assert rules.evaluate(make(gold=gold, locked=True), {**cfg, "combos": []})[0] == "locked"


def test_gold_and_purple_colours(vision):
    img = cv2.imread(str(FIX / "list_lv1.png"))
    assert vision.gold_text(img) is True
    assert not any(vision.purple_tile(img, x, y) for x, y in vision.cells(img))
    x, y = vision.cells(img)[0]
    img[y - 84:y + 86, x - 71:x + 71] = cv2.imread(str(FIX / "purple_tile.png"))
    assert vision.purple_tile(img, x, y)
    img[SHOT[1]:SHOT[3], SHOT[0]:SHOT[2]] = cv2.imread(str(FIX / "purple_detail.png"))
    assert vision.gold_text(img) is False
    img[SHOT[1]:SHOT[3], SHOT[0]:SHOT[2]] = 30
    assert vision.gold_text(img) is None


def test_dropped_characters():
    assert match_set("影繪之共") == "影繪之共鳴"
    assert match_set("影繪之") is None
    assert parse_core("性傷害+2.07%")["effect"] == rules.ELEM


def test_read_shell_card(vision):
    img = cv2.imread(str(FIX / "list_lv1.png"))
    assert vision.is_list_page(img)
    it = vision.item(img)
    assert (it["set"], it["cost"], it["level"], it["locked"]) == ("影繪之共鳴", 1, 1, False)
    assert [(c["effect"], c["value"]) for c in it["cores"]] == [(rules.CRIT, 1.47), (rules.ELEM, 2.07)]


def test_read_rathian_card(vision):
    img = cv2.imread(str(FIX / "detail_lv10.png"))
    it = vision.item(img)
    assert (it["set"], it["cost"], it["level"], it["locked"]) == ("影繪之武技", 4, 10, False)
    assert [c["value"] for c in it["cores"]] == [4.68, 7.02]


def test_battle_screen_is_rejected(vision):
    assert not vision.is_list_page(cv2.imread(str(FIX / "battle.png")))


def test_grid_cells(vision):
    cells = vision.cells(cv2.imread(str(FIX / "list_lv1.png")))
    assert len(cells) == 12
    assert [x for x, _ in cells] == list(COL_X) * 4
    assert all(abs(y - e) < 8 for (_, y), e in zip(cells, sum(([v] * 3 for v in (347, 536, 724, 912)), [])))


def test_find_selected(vision):
    img = cv2.imread(str(FIX / "list_lv1.png"))
    assert abs(find_selected(img, COL_X[0]) - 535) <= 3
    assert find_selected(img, COL_X[1]) is None


@pytest.mark.parametrize("name,expected", [
    ("locked_lv10", ("影繪之灼焰", 3, 10, True, [(rules.ELEM, 8.50), (rules.ELEM, 8.50)])),
    ("charge_lv1", ("影繪之猛力", 4, 1, False, [(rules.CHARGE, 1.81), (rules.CHARGE, 3.62)]))])
def test_real_cards(vision, name, expected):
    it = vision.item(cv2.imread(str(FIX / f"{name}.png")))
    assert (it["set"], it["cost"], it["level"], it["locked"],
            [(c["effect"], c["value"]) for c in it["cores"]]) == expected
    assert all(c.get("confirmed", True) for c in it["cores"])
    assert ("confirmed" in it["cores"][0]) == (name == "locked_lv10")


def test_blank_lock_icon_is_unknown(vision):
    img = cv2.imread(str(FIX / "list_lv1.png"))
    x0, y0, x1, y1 = LOCK
    img[y0:y1, x0:x1] = 30
    assert vision.lock_state(img) is None


def test_selection_frame_with_noisy_pixel():
    img = np.full((1200, 2608, 3), 25, np.uint8)
    cv2.rectangle(img, (616 - 72, 823), (616 + 72, 996), (90, 240, 240), 3)
    img[880, :600] = 25        # 真機上出現過的 1 像素斷點
    assert abs(find_selected(img, 616) - 910) <= 3
    assert find_selected(img, 457) is None


def test_templates_load_from_chinese_path(tmp_path):
    from organizer.vision import ASSETS, load_gray
    folder = tmp_path / "朋友 測試"
    folder.mkdir()
    (folder / "鎖.png").write_bytes((ASSETS / "locked.png").read_bytes())
    assert load_gray(folder / "鎖.png").shape == (42, 42)
