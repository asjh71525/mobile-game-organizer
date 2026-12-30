import pytest

from fake_phone import KINDS, FakePhone
from organizer import rules, scanner as mod
from organizer.device import DeviceError
from organizer.vision import Vision

A, B = KINDS[True], KINDS[False]        # 影繪之武技、影繪之共鳴


@pytest.fixture(scope="module")
def vision():
    return Vision()


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)


def config(*sets):
    return {**rules.default_config(), "sets": list(sets)}


def scan(vision, phone, *sets, **kw):
    s = mod.Scanner(lambda: phone, vision)
    s.run(config(*sets), **kw)
    return s


@pytest.mark.parametrize("count,same", [(5, False), (14, False), (30, False), (30, True)])
def test_every_card_once(vision, count, same):
    phone = FakePhone(count, same=same)
    s = scan(vision, phone, A, B)
    first = len([i for i in range(count) if phone.kind(i)])
    assert [i["set"] for i in s.items] == [A] * first + [B] * (count - first)
    assert phone.locked == set()


def test_only_checked_set_is_scanned(vision):
    phone = FakePhone(14)
    s = scan(vision, phone, A)
    assert phone.filter == A and [i["set"] for i in s.items] == [A] * 5


def test_limit_is_per_set(vision):
    s = scan(vision, FakePhone(26), A, B, limit=4)
    assert [i["set"] for i in s.items] == [A] * 4 + [B] * 4


def test_no_set_checked(vision):
    with pytest.raises(DeviceError):
        mod.Scanner(FakePhone, vision).start(config())


def test_lock_only_matching(vision):
    phone = FakePhone(14)
    s = scan(vision, phone, A, lock=True)
    assert [x.get("new") for x in s.items] == [True] * 5
    assert phone.locked == {0, 3, 6, 9, 12} and s.locked_count == 5
    s.run(config(A), lock=True)       # 再跑一次不能解鎖
    assert phone.locked == {0, 3, 6, 9, 12} and s.locked_count == 0


@pytest.mark.parametrize("page", [0, 1, 2])
def test_choose_every_set_from_any_scroll(vision, page):
    phone = FakePhone(14)
    s = mod.Scanner(None, vision)
    s.phone = phone
    for name in rules.SETS[page::3]:
        phone.page = page
        s.choose_set(name)
        assert phone.filter == name and not phone.open


def test_menu_that_does_not_switch_stops(vision):
    phone = FakePhone(14, dead_menu=True)
    with pytest.raises(DeviceError):
        scan(vision, phone, A)
    assert phone.taps == 0


def test_stops_when_filter_changes(vision):
    phone = FakePhone(14)
    s = mod.Scanner(None, vision)
    s.phone = phone
    s.choose_set(A)
    phone.filter = B
    with pytest.raises(DeviceError):
        s.frame()
    phone.filter, phone.open = A, True
    with pytest.raises(DeviceError):
        s.frame()


def test_stops_when_game_page_changes(vision):
    phone = FakePhone(leave_after=3)
    with pytest.raises(DeviceError):
        scan(vision, phone, A)
    assert phone.taps == 3


def test_unconfirmed_lock_stops(vision):
    phone = FakePhone(5, dead_lock=True)
    s = mod.Scanner(lambda: phone, vision)
    with pytest.raises(DeviceError):
        s.run(config(A), lock=True)
    assert s.locked_count == 0 and len(s.items) == 1


def test_unlock_only_mismatched(vision):
    phone = FakePhone(14)
    s = scan(vision, phone, A)
    item = s.items[0]
    key = rules.combo_key(item["cost"], [c["effect"] for c in item["cores"]])
    phone.locked = {0, 3, 4}            # 4 屬於沒勾選的套裝
    s.run(config(A), unlock=True)       # 都符合條件：不解鎖，也不會新鎖定
    assert phone.locked == {0, 3, 4} and s.unlocked_count == 0
    cfg = config(A)
    cfg["combos"].remove(key)
    s.run(cfg)                          # 只掃描或只鎖定時不解鎖
    s.run(cfg, lock=True)
    assert phone.locked == {0, 3, 4}
    s.run(cfg, unlock=True)
    assert phone.locked == {4} and s.unlocked_count == 2 and s.locked_count == 0
    assert [bool(x.get("unlocked")) for x in s.items] == [True, True, False, False, False]


def test_unconfirmed_unlock_stops(vision):
    phone = FakePhone(5, dead_lock=True)
    phone.locked = {0, 3}
    s = mod.Scanner(lambda: phone, vision)
    with pytest.raises(DeviceError, match="解鎖"):
        s.run({**config(A), "combos": []}, unlock=True)
    assert s.unlocked_count == 0 and len(s.items) == 1


def test_unlock_needs_a_combo(vision):
    with pytest.raises(DeviceError):
        mod.Scanner(FakePhone, vision).start({**config(A), "combos": []}, unlock=True)


@pytest.mark.parametrize("purple", [{1, 7, 8, 20}, set(range(12, 45)), set(range(45))])
def test_purple_is_skipped(vision, purple):
    """零星、連續好幾個畫面、整個套裝都是紫色；其餘每張剛好讀一次。"""
    phone = FakePhone(45, purple=purple)
    phone.locked = {1, 13}
    s = scan(vision, phone, B, lock=True)
    mine = [i for i in range(45) if not phone.kind(i)]
    gold = [i for i in mine if i not in purple]
    assert len(s.items) == len(gold) and s.skipped == len(mine) - len(gold)
    assert set(gold) <= set(phone.opened)
    s.run({**config(B), "combos": rules.COMBOS[:1]}, unlock=True)
    assert purple & phone.locked == purple & {1, 13}        # 紫色不鎖也不解鎖


def test_missed_purple_tile_is_caught_by_text(vision, monkeypatch):
    monkeypatch.setattr(vision, "purple_tile", lambda *a: False)
    phone = FakePhone(14, purple={0, 3})
    s = scan(vision, phone, A, lock=True)
    assert len(s.items) == 3 and s.skipped == 2 and phone.locked == {6, 9, 12}
