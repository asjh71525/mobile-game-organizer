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
