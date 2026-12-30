#!/usr/bin/env python
"""ElonaPlus 2.30 的只读行囊 / 装备 / 地面物品读取。

来源与边界
----------
* 物品编号、数量、已识别程度、装备槽等来自游戏进程里的 inv 数组
  （每格 70 个 int，玩家行囊使用前 200 格；城镇/地城地面物品使用
  5080..5479 这 400 格，见下方 GROUND_FIRST_SLOT 的来源说明）。
* 名称来自同版本游戏进程导出的 ``item_names.json``；这是游戏的静态
  名称表，不依赖当前进程的内存地址。
* 只读取，不修改游戏内存，也不替玩家使用/装备任何物品。
"""
from __future__ import annotations

import array
from collections import Counter
import json
import math
import os

import elona_state as es

HERE = os.path.dirname(os.path.abspath(__file__))
NAMES_FILE = os.path.join(HERE, "item_names.json")
INV_STRIDE = 70
PLAYER_SLOTS = 200          # 玩家行囊；500 以后是其他角色/NPC 的行囊
# ElonaPlus 2.05 参考源码 defines/mod.hsp:23-28：MAX_MAP_INV=400，
# RANGE_INV2=5080，MAX_INV_DATA=5480；inv 的第二维就是槽号。
# 2.30 实机只读核对时，5080..5479 确实是城镇地面物品（名称、坐标均匹配），
# 且 5480 之后不再读，避免碰到相邻数组。
GROUND_FIRST_SLOT = 5080
GROUND_SLOTS = 400

# INV_ITEM_*（见 mod.hsp 1732-1760）
F_NUM, F_VALUE, F_ID, F_QUALITY, F_WEIGHT, F_KNOWN = 0, 1, 3, 4, 7, 8
F_DICE1, F_DICE2, F_DAMAGE, F_ATTACK, F_DV, F_PV = 10, 11, 12, 13, 14, 15
F_EQUIP, F_LEVEL, F_PROPERTY, F_MATERIAL = 18, 20, 21, 24
F_GROUND_X, F_GROUND_Y = 5, 6

ITEM_KNOWN_FULL = 3

# 2.30 实际 INV_ITEM_EQUIP 值（100..112），经游戏内装备分组核对。
EQUIP_SLOTS = {
    100: "头部",
    101: "颈部",
    102: "身体",
    103: "披风",
    104: "武器",
    105: "副手",
    106: "戒指1",
    107: "戒指2",
    108: "手部",
    109: "腰部",
    110: "足部",
    111: "射击",
    112: "弹药",
}
EQUIP_ORDER = (100, 101, 102, 103, 104, 105, 106, 107, 108, 109, 110, 111, 112)

_NAMES = None


def _load_names():
    global _NAMES
    if _NAMES is None:
        with open(NAMES_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        _NAMES = {
            table: {int(k): v for k, v in mapping.items()}
            for table, mapping in raw["tables"].items()
        }
    return _NAMES


def item_name(item_id, known):
    """优先用游戏实际显示规则：未完全识别时用外观原名。"""
    names = _load_names()
    if int(known) >= ITEM_KNOWN_FULL:
        order = ("known", "original", "alpha")
    else:
        order = ("original", "known", "alpha")
    for table in order:
        value = names.get(table, {}).get(int(item_id))
        if value:
            return value
    return f"物品#{item_id}"


def item_true_name(item_id):
    """名称表里的已识别名称（即使当前尚未鉴定，也用于重要物品的只读标注）。"""
    return item_name(item_id, ITEM_KNOWN_FULL)


def locate_inventory(mem, inv_save):
    """用存档里的 inv 快照在现代游戏内存中找同一个数组。

    返回 (base, diff)；找不到或不像时返回 (None, None)。调用方在刚读取
    存档的窗口期调用即可；之后同一进程的行囊地址不会再变。
    """
    n = len(inv_save)
    nslots = min(PLAYER_SLOTS, n // INV_STRIDE)
    offsets = []
    for slot in range(nslots):
        base = slot * INV_STRIDE
        if inv_save[base + F_NUM] > 0 or inv_save[base + F_ID] > 0:
            offsets.extend((base, base + 4, base + 18, base + 24))
    anchors = es.choose_anchors(inv_save, n, offsets, window=16)
    if not anchors:
        return None, None
    # 20 格的行囊最多约 80 个锚点；均匀抽到 20 个，控制整片内存扫描耗时。
    if len(anchors) > 20:
        step = math.ceil(len(anchors) / 20)
        anchors = anchors[::step][:20]
    counts = Counter()
    for base, data in mem.iter_readable():
        for off, sig in anchors:
            pos = data.find(sig)
            while pos != -1:
                cand = base + pos - off * 4
                if 0 < cand < 0x100000000:
                    counts[cand] += 1
                pos = data.find(sig, pos + 1)
    best = None
    for base, hits in counts.most_common(8):
        raw = mem.read(base, n * 4)
        if raw is None:
            continue
        live = array.array("i")
        live.frombytes(raw)
        diff = sum(1 for i in range(n) if live[i] != inv_save[i])
        if best is None or diff < best[1]:
            best = (base, diff, hits)
        if diff == 0:
            break
    if best and best[1] < max(800, n // 100):
        return best[0], best[1]
    return None, (best[1] if best else None)


def read_inventory(mem, base, slots=PLAYER_SLOTS):
    """读取玩家行囊，返回精简且可直接给模型阅读的物品字典列表。"""
    raw = mem.read(base, slots * INV_STRIDE * 4)
    if raw is None or len(raw) < slots * INV_STRIDE * 4:
        raise RuntimeError("读取行囊内存失败")
    a = array.array("i")
    a.frombytes(raw)
    items = []
    for slot in range(slots):
        row = a[slot * INV_STRIDE:(slot + 1) * INV_STRIDE]
        num = int(row[F_NUM])
        item_id = int(row[F_ID])
        if num <= 0 or item_id <= 0:
            continue
        known = int(row[F_KNOWN])
        eq = int(row[F_EQUIP])
        it = {
            "slot": slot,
            "id": item_id,
            "name": item_name(item_id, known),
            "count": num,
            "quality": int(row[F_QUALITY]),
            "weight_s": round(int(row[F_WEIGHT]) / 1000.0, 1),
            "known": known,
            "value": int(row[F_VALUE]),
        }
        if eq in EQUIP_SLOTS:
            it["equip_code"] = eq
            it["equip_slot"] = EQUIP_SLOTS[eq]
        if int(row[F_MATERIAL]):
            it["material_id"] = int(row[F_MATERIAL])
        if int(row[F_LEVEL]):
            it["level"] = int(row[F_LEVEL])
        stats = {}
        d1, d2 = int(row[F_DICE1]), int(row[F_DICE2])
        if d1 > 0 and d2 > 0:
            dmg = int(row[F_DAMAGE])
            stats["dice"] = f"{d1}d{d2}" + (f"{dmg:+d}" if dmg else "")
        for key, idx in (("attack", F_ATTACK), ("dv", F_DV), ("pv", F_PV)):
            if int(row[idx]):
                stats[key] = int(row[idx])
        if stats:
            it["stats"] = stats
        items.append(it)
    return items


def read_ground_items(mem, base):
    """只读当前地图地面物品（inv 的 5080..5479 槽）。

    返回原始信息的精简字典；是否属于“重要物品”由显示层过滤，读取层不
    擅自删改或改写任何游戏数据。坐标是地图格，地面物品的 x/y 与玩家
    x/y 相减即相对位置。切换地图后游戏会清空/重填这段数组，这里每次
    都读最新的一帧，所以不会把上一张地图的物品带过去。
    """
    start = GROUND_FIRST_SLOT * INV_STRIDE * 4
    size = GROUND_SLOTS * INV_STRIDE * 4
    raw = mem.read(base + start, size)
    if raw is None or len(raw) < size:
        raise RuntimeError("读取地面物品内存失败")
    a = array.array("i")
    a.frombytes(raw)
    items = []
    for slot in range(GROUND_SLOTS):
        row = a[slot * INV_STRIDE:(slot + 1) * INV_STRIDE]
        num = int(row[F_NUM])
        item_id = int(row[F_ID])
        if num <= 0 or item_id <= 0:
            continue
        known = int(row[F_KNOWN])
        quality = int(row[F_QUALITY])
        x, y = int(row[F_GROUND_X]), int(row[F_GROUND_Y])
        eq = int(row[F_EQUIP])
        prop = int(row[F_PROPERTY])
        if not (0 <= quality <= 6 and x >= 0 and y >= 0):
            continue
        it = {
            "slot": GROUND_FIRST_SLOT + slot,
            "id": item_id,
            "name": item_name(item_id, known),
            "true_name": item_true_name(item_id),
            "count": num,
            "quality": quality,
            "x": x,
            "y": y,
            "known": known,
            "value": int(row[F_VALUE]),
            "property": prop,
            "precious": bool(prop & (1 << 5)),
        }
        if eq in EQUIP_SLOTS:
            it["equip_code"] = eq
            it["equip_slot"] = EQUIP_SLOTS[eq]
        items.append(it)
    return items


def equipped_by_slot(items):
    out = {}
    for it in items:
        code = it.get("equip_code")
        if code in EQUIP_SLOTS:
            out[EQUIP_SLOTS[code]] = it
    return out


def _stat_suffix(it):
    s = it.get("stats") or {}
    bits = []
    if s.get("dice"):
        bits.append(s["dice"])
    for key, label in (("attack", "攻击"), ("dv", "DV"), ("pv", "PV")):
        if s.get(key):
            bits.append(f"{label}{s[key]:+d}")
    return ("（" + "，".join(bits) + "）") if bits else ""


def summary_lines(items):
    """给军师 UI 用的紧凑两行：装备清单 / 行囊清单。"""
    eq = equipped_by_slot(items)
    e_parts = []
    for code in EQUIP_ORDER:
        label = EQUIP_SLOTS[code]
        if label in eq:
            e_parts.append(f"{label} {eq[label]['name']}")
    equip_line = " ｜ ".join(e_parts) if e_parts else "（空）"
    bag = "、".join(
        f"{it['name']}×{it['count']}" + (f"[{it['equip_slot']}]" if it.get("equip_slot") else "")
        for it in items
    ) or "（空）"
    return f"装备：{equip_line}", f"行囊 {len(items)} 格：{bag}"


def ai_brief(items, include_equipment=True, include_bag=True, include_details=True, max_items=None):
    """塞进模型上下文的事实文本。"""
    eq = equipped_by_slot(items)
    lines = ["【行囊与装备｜内存只读】"]
    if not items:
        lines.append("行囊为空。")
        return "\n".join(lines)
    if include_equipment:
        eq_line = []
        for code in EQUIP_ORDER:
            label = EQUIP_SLOTS[code]
            it = eq.get(label)
            if it:
                detail = (_stat_suffix(it) + (f"，品质{it['quality']}" if it.get("quality") else "")) if include_details else ""
                eq_line.append(f"{label}：{it['name']}{detail}")
        lines.append("已装备：" + ("；".join(eq_line) if eq_line else "无"))
    elif include_bag:
        lines.append("已装备：（本次没有发送装备槽详情）")
    if include_bag:
        shown = list(items)
        if max_items is not None and int(max_items) > 0:
            shown = shown[:int(max_items)]
        for it in shown:
            tag = ""
            if it.get("equip_slot"):
                tag = f"[{it['equip_slot']}]"
            detail = ""
            if include_details:
                detail = ((f"，重量约{it['weight_s']}s" if it["weight_s"] > 0 else "") +
                          (f"，品质{it['quality']}" if it.get("quality") else "") +
                          _stat_suffix(it))
            lines.append(f"- {it['name']}{tag}×{it['count']}{detail}")
        if len(shown) < len(items):
            lines.append(f"（背包共 {len(items)} 格，本次只发送前 {len(shown)} 格；其余未发送。）")
    elif include_equipment:
        lines.append("（本次没有发送背包物品清单。）")
    return "\n".join(lines)
