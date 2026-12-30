"""篩選規則：詞條檔位表、主詞條組合、是否該鎖定。"""
from itertools import combinations_with_replacement

SETS = ["影繪之武技", "影繪之猛力", "影繪之灼焰", "影繪之水御", "影繪之湧雷",
        "影繪之引導", "影繪之恩賜", "影繪之守護", "影繪之破龍", "影繪之共鳴",
        "影繪之冰霜", "鋼龍之嵐威", "風暴之主宰", "不屈毀滅者"]

CRIT, ELEM, CHARGE = "會心率", "屬性傷害", "奧義充能效率"

# TABLE[佔用][詞條] = (Lv1 四檔, Lv10 四檔)，由低到高
TABLE = {
    4: {CRIT: ([1.75, 2.34, 2.80, 3.51], [3.46, 4.68, 5.59, 7.02]),
        CHARGE: ([1.81, 2.41, 2.89, 3.62], [3.61, 4.84, 5.77, 7.22])},
    3: {ELEM: ([2.44, 3.26, 3.91, 4.88], [4.87, 6.50, 7.78, 9.74]),
        CHARGE: ([1.67, 2.23, 2.67, 3.34], [3.38, 4.48, 5.37, 6.67])},
    1: {CRIT: ([0.92, 1.23, 1.47, 1.84], [1.82, 2.49, 2.91, 3.64]),
        ELEM: ([1.56, 2.07, 2.49, 3.11], [3.09, 4.14, 5.01, 6.26]),
        CHARGE: ([0.91, 1.21, 1.45, 1.81], [1.81, 2.38, 2.89, 3.61])},
}


def combo_key(cost, effects):
    order = list(TABLE[cost])
    return f"{cost}|" + "+".join(sorted(effects, key=order.index))


COMBOS = [combo_key(c, p) for c in TABLE
          for p in combinations_with_replacement(TABLE[c], 2)]


def default_config():
    # 範圍以節點位置表示：0～3 對應表上四個數值，2.5 就是第 3、4 個節點的正中間
    return {"sets": list(SETS), "combos": list(COMBOS), "mode": "any",
            "range": {f"{c}|{e}": [2, 3] for c in TABLE for e in TABLE[c]}}


def clean_config(raw):
    """只留下合法的設定值；缺少或錯誤時報錯。"""
    cfg = {"sets": [s for s in SETS if s in raw["sets"]],
           "combos": [c for c in COMBOS if c in raw["combos"]],
           "mode": raw["mode"], "range": {}}
    if cfg["mode"] not in ("any", "all"):
        raise ValueError("mode")
    for key in default_config()["range"]:
        # 舊版設定只有最低檔位
        lo, hi = raw["range"][key] if "range" in raw else (raw["min"][key], 3)
        if any(type(v) not in (int, float) for v in (lo, hi)) or not 0 <= lo <= hi <= 3:
            raise ValueError(key)
        cfg["range"][key] = [round(lo, 2), round(hi, 2)]
    return cfg


def position(cost, effect, level, value):
    """數值在四個節點間的位置，回傳 (位置 0～3, 種類)。

    種類：table=表上數值、special=節點之間的特殊數值、estimate=Lv 2～9 推算；
    超出表的範圍或資料不全時回傳 (None, None)。
    """
    if cost not in TABLE or effect not in TABLE[cost] or value is None \
            or level is None or not 1 <= level <= 10:
        return None, None
    lv1, lv10 = TABLE[cost][effect]
    nodes = [a + (b - a) * (level - 1) / 9 for a, b in zip(lv1, lv10)]
    exact = level in (1, 10)
    slack = 0.006 if exact else 0.05
    for i, v in enumerate(nodes):
        if abs(v - value) < slack:
            return i, "table" if exact else "estimate"
    for i in range(3):
        if nodes[i] < value < nodes[i + 1]:
            pos = i + (value - nodes[i]) / (nodes[i + 1] - nodes[i])
            return round(pos, 3), "special" if exact else "estimate"
    return None, None


def evaluate(item, cfg):
    """回傳 (狀態, 原因)。狀態：lock / locked / extra / skip / unsure

    extra=已鎖定但確定不符合條件，只有這種才可以解鎖。
    """
    if item["locked"] is None:
        return "unsure", "看不清鎖定狀態"
    state, why = judge(item, cfg)
    if item["locked"] is False:
        return state, why
    if state == "lock":
        return "locked", "已鎖定"
    # Lv 2～9 的數值是推算的；非金色與套裝未勾選的不在處理範圍，都不解鎖
    if state == "skip" and item["gold"] and item["level"] in (1, 10) and item["set"] in cfg["sets"]:
        return "extra", why
    return "locked", f"保留鎖定：{why}"


def judge(item, cfg):
    """不看鎖定狀態，只看是否符合條件。回傳 (lock / skip / unsure, 原因)"""
    if item["gold"] is None:
        return "unsure", "看不清是不是金色"
    if not item["gold"]:
        return "skip", "不是金色"
    any_set = item.get("any_set")       # 鍊金的套裝是隨機的，只看數值
    if item["set"] is None and not any_set or item["cost"] not in TABLE or item["level"] is None:
        return "unsure", "套裝、佔用或等級讀不清"
    cost, found = item["cost"], []
    for core in item["cores"]:
        pos, kind = position(cost, core["effect"], item["level"], core["value"])
        if pos is None:
            return "unsure", "詞條數值超出表的範圍"
        if kind == "special" and not core.get("confirmed"):
            return "unsure", "特殊數值兩處讀取不一致"
        found.append((core["effect"], pos, kind))
    if len(found) != 2:
        return "unsure", "主詞條不足兩條"
    if not any_set and item["set"] not in cfg["sets"]:
        return "skip", "套裝未勾選"
    if combo_key(cost, [f[0] for f in found]) not in cfg["combos"]:
        return "skip", "組合未勾選"
    hits = []
    for effect, pos, _ in found:
        lo, hi = cfg["range"][f"{cost}|{effect}"]
        hits.append(lo - 0.005 <= pos <= hi + 0.005)
    if not (all(hits) if cfg["mode"] == "all" else any(hits)):
        return "skip", "數值不在範圍"
    if any(f[2] == "estimate" for f in found):
        return "unsure", "Lv 2～9 的節點為推算"
    return "lock", "符合條件"
