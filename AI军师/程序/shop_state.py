# -*- coding: utf-8 -*-
"""只读读取 ElonaPlus 2.30 的当前商店货架（第一版：面包屋实测）。

数据来自游戏进程的 inv 全局商店区段（从 5080 号格开始，共 400 格）。
只在画面 OCR 明确显示“买入道具”时由 engine 调用；不写游戏内存、不改库存、
不替玩家买卖。价格按游戏公式估算，只用于给艾琳作参考，不是交易指令。
"""
from __future__ import annotations

import array
import re
import time

import inventory_state as invs

INV_STRIDE = invs.INV_STRIDE
SHOP_FIRST_SLOT = 5080
SHOP_SLOTS = 400

F_NUM, F_VALUE, F_ID, F_QUALITY, F_WEIGHT, F_KNOWN = 0, 1, 3, 4, 7, 8
F_LEVEL, F_PARAM1, F_PARAM2 = 20, 25, 26

# sdata[SKILL_NORMAL_NEGOTIATION]；存档 sav_yang 当前为 8。
NEGOTIATION_INDEX = 156

# 已由实机屏幕 OCR 与内存对照确认的料理名称。key=(PARAM1//1000, PARAM2)。
# 尚未核对的料理不要猜名字，返回 None，由调用方标成“未识别料理”。
_FOOD_NAMES = {
    (5, 3): "通心粉沙拉",
    (5, 4): "乌冬面",
    (5, 5): "冷荞麦",
    (7, 3): "核桃面包",
    (7, 4): "苹果派",
    (7, 5): "三明治",
}


def looks_like_buy_menu(text):
    """Windows OCR 的买入道具界面。界面标题通常能稳定读出。"""
    s = re.sub(r"\s+", "", str(text or ""))
    return "买入道具" in s


def _name_and_rank(row):
    """返回 (画面显示名, Rank)。无法确认的料理返回 (None, rank)。"""
    item_id = int(row[F_ID])
    known = int(row[F_KNOWN])
    rank = int(row[F_PARAM2])
    p1 = int(row[F_PARAM1])
    group = p1 // 1000 if p1 > 0 else 0
    if group and rank > 0:
        return _FOOD_NAMES.get((group, rank)), rank
    return invs.item_name(item_id, known), (rank if rank > 0 else None)


def _estimated_buy_price(row, negotiation):
    """料理买价估算，照 calculation.hsp:176-180、307-317 的主要分支。

    当前实测：6 种料理的 value=280、rank=3/4/5、交涉=8 →
    233/414/648，与画面买入价逐项一致。没有加上“强援随从”的 tiep；
    若玩家有该类随从，实际价可能略低。无法确认是料理时返回 None。
    """
    p1 = int(row[F_PARAM1])
    rank = int(row[F_PARAM2])
    if p1 <= 0 or rank <= 0:
        return None
    value = int(row[F_VALUE]) + int(row[F_LEVEL]) * 300
    value = rank * value // 10 * rank
    try:
        neg = max(-99, int(negotiation))
    except (TypeError, ValueError):
        return None
    price = value * 100 // (100 + neg)
    return max(1, price, value // 2)


def read_active_shop(mem, inv_base, negotiation=None):
    """读 5080..5479 商店区段。只在“买入道具”界面中调用。

    返回给 state/UI 用的纯数据字典；内存读不到就抛异常，由 engine 捕获为 None。
    绝不猜商店里没有显示在内存里的物品；空区段就是空。
    """
    raw = mem.read(inv_base + SHOP_FIRST_SLOT * INV_STRIDE * 4,
                   SHOP_SLOTS * INV_STRIDE * 4)
    if raw is None or len(raw) < SHOP_SLOTS * INV_STRIDE * 4:
        raise RuntimeError("读取商店库存内存失败")
    a = array.array("i")
    a.frombytes(raw)
    items = []
    for offset in range(SHOP_SLOTS):
        row = a[offset * INV_STRIDE:(offset + 1) * INV_STRIDE]
        num, item_id = int(row[F_NUM]), int(row[F_ID])
        if num <= 0 or item_id <= 0:
            continue
        name, rank = _name_and_rank(row)
        if name is None:
            name = f"未识别料理（食材档{int(row[F_PARAM1]) // 1000}，等级{rank or '?'}）"
            unresolved = True
        else:
            unresolved = False
        it = {
            "slot": SHOP_FIRST_SLOT + offset,
            "id": item_id,
            "name": name,
            "count": num,
            "rank": rank,
            "weight_s": round(int(row[F_WEIGHT]) / 1000.0, 1),
            "price_gp": _estimated_buy_price(row, negotiation),
        }
        if unresolved:
            it["unidentified"] = True
        items.append(it)
    return {
        "active": True,
        "read_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "menu": "buy",
        "source": "ElonaPlus2.30 inv.global shop band 5080..5479 (read-only)",
        "item_count": len(items),
        "items": items,
        "price_note": "买价按游戏公式估算（含玩家当前交涉，不含强援随从加成）；仅作参考，以游戏画面为准。",
    }


def ai_brief(shop_data):
    """塞进模型上下文的只读货架段。没有活动商店时返回空串。"""
    if not shop_data:
        return ""
    items = shop_data.get("items") or []
    lines = ["【当前商店货架｜内存只读｜打开买入界面时读取】"]
    if not items:
        lines.append("当前买入界面没有读到货架商品（可能是空店或读取失败）。不要凭猜补货。")
        return "\n".join(lines)
    lines.append("以下只对应当前打开的这个商店，不是旅人的行囊，也不是家里的仓库。"
                 "只能按这些名字、数量和买价报价；没列出的货说没读到。")
    for it in items:
        bits = [f"{it['name']}×{it['count']}"]
        if it.get("rank") is not None:
            bits.append(f"Rank{it['rank']}")
        if it.get("weight_s") is not None:
            bits.append(f"单件约{it['weight_s']}s")
        price = it.get("price_gp")
        bits.append(f"买价约{price}gp" if price is not None else "买价未算出")
        if it.get("unidentified"):
            bits.append("未完全核对名称")
        lines.append("- " + "，".join(bits))
    lines.append("买价是估算（按游戏公式，可能与画面略差）；不要替旅人买、卖或使用。")
    return "\n".join(lines)
