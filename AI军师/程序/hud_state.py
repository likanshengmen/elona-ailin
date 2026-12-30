# -*- coding: utf-8 -*-
"""艾琳旅途 HUD 的只读分析层。

只做三件事：
1. 把 runtime/state_latest.json 压成适合覆盖层显示的小快照；
2. 从行囊里按可编辑规则挑出「亮点物品」；
3. 对比前后两帧，找出新区域 / 新物品 / 体力告急，并给出提示类别。

另有只读的 ``ground_valuables``：把军师读到的当前地图地面物品按
“黑星 / 白星装备 / 贵重品 / 许愿系与稀有消耗品”标出来，并换算成相对
玩家的雷达坐标。它只展示，不替玩家拾取或使用。

不读取也不写入游戏内存；不创建窗口，不调用模型或语音。
"""
from __future__ import annotations

import json
import time
from pathlib import Path


HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
RUNTIME = ROOT / "runtime"
CONFIG_DIR = ROOT / "配置"
DEFAULT_STATE_PATH = RUNTIME / "state_latest.json"
DEFAULT_RULES_PATH = CONFIG_DIR / "hud_rules.json"


DEFAULT_RULES = {
    "radar_radius": 8,
    "max_highlight_items": 4,
    "critical_hp_ratio": 0.30,
    "rare_items": [
        {"match": "复活药水", "label": "复活保命", "priority": 100},
        {"match": "以太抗体", "label": "以太防护", "priority": 98},
        {"match": "传送卷轴", "label": "传送", "priority": 96},
        {"match": "脱离卷轴", "label": "脱险", "priority": 94},
        {"match": "太阳的结晶", "label": "稀有素材", "priority": 93},
        {"match": "星之碎片", "label": "稀有素材", "priority": 91},
        {"match": "魔法木之种", "label": "稀有种子", "priority": 88},
        {"match": "神谕卷轴", "label": "神谕", "priority": 86},
        {"match": "宝石之种", "label": "珍贵种子", "priority": 82},
        {"match": "巨人草", "label": "珍贵药草", "priority": 78},
        {"match": "宝石绚烂的药水", "label": "珍贵药水", "priority": 74},
    ],
}


STYLE_LABELS = {
    "companion": "同伴",
    "shop": "店主",
    "official": "官员",
    "special": "特殊",
    "hostile": "敌对",
    "unfriendly": "冷淡（非敌人）",
    "neutral": "居民",
}


# 地面“重要物品”静态补充表：物品编号 -> (排序优先级, 显示样式, 短标签)。
# 星级/贵重品/装备等通用判定见 ground_valuables()；这里补的是游戏没有
# 统一“贵重品”标记、但维基与玩家经验认为值得绕路去拿的少量道具。
# 数值只影响 HUD 的显示顺序，不是游戏内价值。
GROUND_SPECIAL = {
    290: (132, "wish", "许愿"),
    289: (130, "wish", "许愿"),
    243: (128, "special", "能力获得"),
    715: (126, "special", "天赋点"),
    999: (124, "special", "变异壳"),
    1000: (124, "special", "变异壳"),
    1001: (124, "special", "变异壳"),
    1002: (124, "special", "变异壳"),
    1003: (124, "special", "变异壳"),
    900: (122, "special", "星芒光笔"),
    1066: (121, "special", "强化素材"),
    711: (120, "special", "进化药水"),
    430: (118, "special", "成长卷轴"),
    847: (116, "special", "速度潜力"),
    287: (114, "special", "潜力药水"),
    1191: (112, "special", "记忆碎片"),
    626: (111, "special", "赫尔墨斯之血"),
    839: (110, "special", "以太之镜"),
    717: (109, "special", "罗米阿斯"),
    969: (108, "special", "奈菲亚之核"),
    1011: (106, "special", "魔女点心"),
    952: (104, "special", "特制深海便当"),
    706: (102, "special", "下降药水"),
    622: (100, "special", "小奖章"),
}

EQUIP_NAMES = {"头部", "颈部", "身体", "披风", "武器", "副手", "戒指1", "戒指2",
               "手部", "腰部", "足部", "射击", "弹药"}


def load_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError, TypeError):
        return default


def load_rules(path=None):
    """读取用户可编辑的规则；缺字段用默认值补齐，坏条目忽略。"""
    path = Path(path) if path else DEFAULT_RULES_PATH
    raw = load_json(path, None)
    rules = {
        "radar_radius": DEFAULT_RULES["radar_radius"],
        "max_highlight_items": DEFAULT_RULES["max_highlight_items"],
        "critical_hp_ratio": DEFAULT_RULES["critical_hp_ratio"],
        "rare_items": [],
    }
    source = raw if isinstance(raw, dict) else DEFAULT_RULES
    for key in ("radar_radius", "max_highlight_items", "critical_hp_ratio"):
        value = source.get(key, DEFAULT_RULES[key])
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            rules[key] = value
    items = source.get("rare_items")
    if isinstance(items, list):
        for it in items:
            if not isinstance(it, dict):
                continue
            match = str(it.get("match") or "").strip()
            if not match:
                continue
            try:
                priority = int(it.get("priority", 0))
            except (TypeError, ValueError):
                priority = 0
            rules["rare_items"].append({
                "match": match,
                "label": str(it.get("label") or "亮点").strip(),
                "priority": priority,
            })
    if not rules["rare_items"]:
        rules["rare_items"] = [dict(x) for x in DEFAULT_RULES["rare_items"]]
    try:
        rules["radar_radius"] = max(4, min(25, int(rules["radar_radius"])))
    except (TypeError, ValueError):
        rules["radar_radius"] = DEFAULT_RULES["radar_radius"]
    try:
        rules["max_highlight_items"] = max(1, min(8, int(rules["max_highlight_items"])))
    except (TypeError, ValueError):
        rules["max_highlight_items"] = DEFAULT_RULES["max_highlight_items"]
    try:
        rules["critical_hp_ratio"] = max(0.05, min(0.9, float(rules["critical_hp_ratio"])))
    except (TypeError, ValueError):
        rules["critical_hp_ratio"] = DEFAULT_RULES["critical_hp_ratio"]
    return rules


def _int(value, default=0):
    try:
        if isinstance(value, bool):
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def inventory_counts(st):
    """把同名物品的多个堆叠相加；没有可读背包时返回空字典。"""
    counts = {}
    inv = st.get("inventory") if isinstance(st, dict) else None
    if not isinstance(inv, list):
        return counts
    for it in inv:
        if not isinstance(it, dict):
            continue
        name = str(it.get("name") or "").strip()
        count = _int(it.get("count"), 0)
        if not name or count <= 0:
            continue
        counts[name] = counts.get(name, 0) + count
    return counts


def rare_picks(st, rules=None):
    """按词典优先级给行囊里的亮点排序（这是辅助规则，不是游戏内稀有度表）。"""
    rules = rules or load_rules()
    groups = {}
    for name, count in inventory_counts(st).items():
        best = None
        for rule in rules.get("rare_items", []):
            if rule["match"] in name and (best is None or rule["priority"] > best["priority"]):
                best = rule
        if best is None:
            continue
        item = groups.setdefault(name, {
            "name": name, "count": 0, "label": best["label"], "priority": best["priority"],
        })
        item["count"] += count
    ordered = sorted(groups.values(), key=lambda x: (-x["priority"], -x["count"], x["name"]))
    return ordered[: int(rules.get("max_highlight_items", 4))]


def _ground_direction(dx, dy):
    """与窗口里 compact_direction 同义的方向短词。"""
    if dx == 0 and dy == 0:
        return "同格"
    horizontal = ("右" if dx > 0 else "左") + str(abs(dx)) if dx else ""
    vertical = ("下" if dy > 0 else "上") + str(abs(dy)) if dy else ""
    return horizontal + vertical


def _ground_mark(it, rules):
    """返回 (priority, kind, label)；不是重要物品返回 None。"""
    item_id = _int(it.get("id"), 0)
    quality = _int(it.get("quality"), 0)
    eq = _int(it.get("equip_code"), 0)
    eq_name = str(it.get("equip_slot") or "")
    is_equipment = 100 <= eq <= 112 or eq_name in EQUIP_NAMES
    prop = _int(it.get("property"), 0)
    name = str(it.get("true_name") or it.get("name") or "")
    marks = []
    special = GROUND_SPECIAL.get(item_id)
    if special:
        marks.append(special)
    # ITEM_BIT_PRECIOUS=5 (1<<5)：游戏自己的“贵重品”位，适用于非黑星
    # 但同样唯一的贵重物。黑星装备不一定设置此位，所以质量6单独判。
    if it.get("precious") is True or (prop & (1 << 5)):
        marks.append((124, "precious", "贵重品"))
    if quality == 6:
        marks.append((126, "blackstar", "黑星"))
    if is_equipment and quality in (4, 5):
        marks.append((120 if quality == 5 else 118, "whitestar", "白星"))
    for rule in rules.get("rare_items", []):
        if rule["match"] in name or rule["match"] in str(it.get("name") or ""):
            marks.append((rule["priority"], "supply", rule["label"]))
    if not marks:
        return None
    return max(marks, key=lambda m: m[0])


def ground_valuables(st, rules=None):
    """把 state 的原始 ground_items 过滤成带雷达坐标的重要物品列表。"""
    rules = rules or load_rules()
    st = st if isinstance(st, dict) else {}
    raw = st.get("ground_items")
    if not isinstance(raw, list):
        return []
    player = st.get("player") if isinstance(st.get("player"), dict) else {}
    px, py = _int(player.get("x"), 0), _int(player.get("y"), 0)
    radius = int(rules.get("radar_radius", 8))
    out = []
    for it in raw:
        if not isinstance(it, dict):
            continue
        mark = _ground_mark(it, rules)
        if mark is None:
            continue
        priority, kind, label = mark
        x, y = _int(it.get("x"), 0), _int(it.get("y"), 0)
        dx, dy = x - px, y - py
        true_name = str(it.get("true_name") or it.get("name") or f"物品#{it.get('id', 0)}").strip()
        known = _int(it.get("known"), 0)
        out.append({
            "slot": _int(it.get("slot"), 0),
            "id": _int(it.get("id"), 0),
            "name": true_name,
            "count": max(1, _int(it.get("count"), 1)),
            "quality": _int(it.get("quality"), 0),
            "x": x, "y": y, "dx": dx, "dy": dy,
            "distance": max(abs(dx), abs(dy)),
            "direction": _ground_direction(dx, dy),
            "kind": kind, "label": label, "priority": priority,
            "on_radar": abs(dx) <= radius and abs(dy) <= radius,
            "unidentified": known < 3,
        })
    out.sort(key=lambda x: (-x["priority"], 0 if x["on_radar"] else 1,
                            x["distance"], x["slot"]))
    return out


def npc_style(it):
    """给雷达圆点和图例归一个只用于着色的类别。"""
    relation = str(it.get("relation") or "")
    relation_code = _int(it.get("relation_code"), 0)
    role = str(it.get("role") or "")
    role_code = _int(it.get("role_code"), 0)
    if relation_code == 10 or "同伴" in relation:
        return "companion"
    # 游戏关系：-3 才是会主动攻击的敌对；-1 不喜欢、-2 厌恶只是态度差，
    # 仍是城镇里的人物，不能涂成红色敌人。未知负数也不直接当敌对。
    if relation_code == -3 or "敌对" in relation or "敌意" in relation:
        return "hostile"
    if relation_code in (-1, -2) or "不喜欢" in relation or "厌恶" in relation:
        return "unfriendly"
    if 1000 <= role_code < 1100 or "店主" in role:
        return "shop"
    if role_code == 6 or "镇长" in role:
        return "official"
    if role_code == 3 or "特殊" in role:
        return "special"
    return "neutral"


def short_role(it):
    style = npc_style(it)
    if style in ("companion", "hostile", "shop", "unfriendly"):
        return STYLE_LABELS[style]
    role = str(it.get("role") or "").strip()
    if style == "official":
        return "镇长" if "镇长" in role else "官员"
    if style == "special":
        return "特殊"
    if role and role not in ("无特定身份", "无", "一般"):
        return role[:6]
    return "居民"


def turnin_quests(st, rules=None):
    """待交付委托：目标已完成（qdata status=3）、还没向委托人领奖。

    同地图时给出委托人的相对坐标，供 HUD 卡片和雷达标记使用；跨地图只保留
    城市名，不拿另一张图的坐标猜本图位置。输入不完整时返回空列表。
    """
    rules = rules or load_rules()
    radius = int(rules.get("radar_radius", 8))
    raw = st.get("turnin_quests") if isinstance(st, dict) else None
    if not isinstance(raw, dict):
        return []
    items = raw.get("items") if isinstance(raw.get("items"), list) else []
    rows = []
    for it in items:
        if not isinstance(it, dict):
            continue
        same_map = bool(it.get("same_map"))
        has_position = bool(it.get("has_position")) and same_map
        if has_position:
            dx, dy = _int(it.get("dx"), 0), _int(it.get("dy"), 0)
            dist = max(abs(dx), abs(dy))
            direction = str(it.get("direction") or "").strip()
            x, y = _int(it.get("x"), 0), _int(it.get("y"), 0)
        else:
            dx = dy = dist = x = y = None
            direction = ""
        name = str(it.get("name") or "").strip() or "（委托人名字未读到）"
        rows.append({
            "name": name,
            "map_name": str(it.get("map_name") or "未知地图").strip(),
            "same_map": same_map,
            "has_position": has_position,
            "x": x, "y": y, "dx": dx, "dy": dy,
            "distance": dist, "direction": direction,
            "on_radar": bool(has_position and abs(dx) <= radius and abs(dy) <= radius),
        })
    return rows


def dungeon_navigation(st):
    """压缩随机地城导览；非随机图或没有读到时返回 None。

    仅保留可展示的楼梯、Boss 位置和状态。坐标只是相对玩家的格子，
    不包含内存地址、存档路径或写操作能力。
    """
    raw = st.get("dungeon") if isinstance(st, dict) else None
    if not isinstance(raw, dict) or not raw.get("available"):
        return None
    stairs = []
    seen = set()
    for item in raw.get("stairs") or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "")
        if kind not in ("up", "down"):
            continue
        x, y = _int(item.get("x"), 0), _int(item.get("y"), 0)
        key = (kind, x, y)
        if key in seen:
            continue
        seen.add(key)
        stairs.append({
            "kind": kind,
            "label": "上行" if kind == "up" else "下行",
            "x": x, "y": y,
            "dx": _int(item.get("dx"), 0), "dy": _int(item.get("dy"), 0),
            "distance": max(0, _int(item.get("distance"), 0)),
            "direction": str(item.get("direction") or "").strip(),
            "locked": bool(item.get("locked")) if kind == "down" else False,
        })
    stairs.sort(key=lambda it: (0 if it["kind"] == "up" else 1,
                                it["distance"], it["y"], it["x"]))

    status = str(raw.get("boss_status") or "unreadable")
    if status not in ("alive", "dead", "absent", "invalid", "unreadable"):
        status = "unreadable"
    boss_raw = raw.get("boss") if isinstance(raw.get("boss"), dict) else None
    boss = None
    if status in ("alive", "dead") and boss_raw is not None:
        name = str(boss_raw.get("name") or "").strip()[:40] or "地城Boss"
        boss = {
            "name": name,
            "x": _int(boss_raw.get("x"), 0), "y": _int(boss_raw.get("y"), 0),
            "dx": _int(boss_raw.get("dx"), 0), "dy": _int(boss_raw.get("dy"), 0),
            "distance": max(0, _int(boss_raw.get("distance"), 0)),
            "direction": str(boss_raw.get("direction") or "").strip(),
        }
    elif status == "alive":
        status = "unreadable"
    return {
        "available": True,
        "area_id": _int(raw.get("area_id"), 0),
        "level": _int(raw.get("level"), 0),
        "map_id": str(raw.get("map_id") or ""),
        "width": max(0, _int(raw.get("width"), 0)),
        "height": max(0, _int(raw.get("height"), 0)),
        "map_source": str(raw.get("map_source") or ""),
        "stairs_readable": bool(raw.get("stairs_readable")),
        "stairs": stairs,
        "boss_readable": bool(raw.get("boss_readable")) and status in ("alive", "dead", "absent"),
        "boss_status": status,
        "boss": boss,
    }


def build_snapshot(st, rules=None):
    """把一帧实时状态压成 HUD 所用的小型、可 JSON 序列化字典。"""
    rules = rules or load_rules()
    st = st if isinstance(st, dict) else {}
    player = st.get("player") if isinstance(st.get("player"), dict) else {}
    radius = int(rules.get("radar_radius", 8))
    nearby_raw = st.get("nearby_npcs") if isinstance(st.get("nearby_npcs"), dict) else {}
    items = nearby_raw.get("items") if isinstance(nearby_raw.get("items"), list) else []
    nearby = []
    for it in items:
        if not isinstance(it, dict):
            continue
        dx, dy = _int(it.get("dx"), 0), _int(it.get("dy"), 0)
        dist = _int(it.get("distance"), abs(dx) + abs(dy))
        style = npc_style(it)
        nearby.append({
            "name": str(it.get("name") or "未知名").strip(),
            "role": str(it.get("role") or "").strip(),
            "relation": str(it.get("relation") or "").strip(),
            "dx": dx, "dy": dy, "distance": dist,
            "direction": str(it.get("direction") or "").strip(),
            "role_code": _int(it.get("role_code"), 0),
            "relation_code": _int(it.get("relation_code"), 0),
            "style": style, "short_role": short_role(it),
            "on_radar": abs(dx) <= radius and abs(dy) <= radius,
        })
    nearby.sort(key=lambda x: (x["distance"], x["name"]))
    hp, max_hp = _int(player.get("hp"), 0), _int(player.get("max_hp"), 0)
    sp, max_sp = _int(player.get("sp"), 0), _int(player.get("max_sp"), 0)
    mp, max_mp = _int(player.get("mp"), 0), _int(player.get("max_mp"), 0)
    ground_raw = st.get("ground_items")
    ground_readable = isinstance(ground_raw, list)
    turnin_raw = st.get("turnin_quests") if isinstance(st.get("turnin_quests"), dict) else {}
    turnin = turnin_quests(st, rules)
    dungeon = dungeon_navigation(st)
    return {
        "area_id": st.get("area_id"),
        "area": str(st.get("area_name") or "未知地点"),
        "level": _int(st.get("map_level"), 0),
        "x": _int(player.get("x"), 0),
        "y": _int(player.get("y"), 0),
        "turn": _int(st.get("turn"), 0),
        "date": str(st.get("date") or ""),
        "clock": str(st.get("clock") or ""),
        "read_at": str(st.get("read_at") or ""),
        "hp": hp, "max_hp": max_hp, "sp": sp, "max_sp": max_sp,
        "mp": mp, "max_mp": max_mp,
        "gold": _int(player.get("gold"), 0),
        "nearby_total": _int(nearby_raw.get("total"), len(nearby)),
        "nearby": nearby,
        "radar_radius": radius,
        "rare_picks": rare_picks(st, rules),
        "ground_items_readable": ground_readable,
        "ground_total": len(ground_raw) if ground_readable else 0,
        "ground_valuables": ground_valuables(st, rules) if ground_readable else [],
        "turnin_quests": turnin[:4],
        "turnin_quests_total": max(_int(turnin_raw.get("total"), 0), len(turnin)),
        "dungeon": dungeon,
    }


class HudTracker:
    """逐帧比较状态，产生稀少的提示事件；第一帧只建立基线，不报警。"""

    def __init__(self, rules=None):
        self.rules = rules or load_rules()
        self._initialized = False
        self._area = None
        self._counts = {}
        self._hp_ratio = None
        self._low_hp = False
        self._last_fire = {}
        self.events_log = []

    def reset(self):
        self.__init__(self.rules)

    def _cool(self, cue, now, seconds):
        last = self._last_fire.get(cue)
        if last is not None and now - last < seconds:
            return False
        self._last_fire[cue] = now
        return True

    def _event(self, cue, title, detail, priority, now):
        ev = {"cue": cue, "title": title, "detail": detail,
              "priority": priority, "ts": time.time(), "mono": now}
        self.events_log.append(ev)
        del self.events_log[:-30]
        return ev

    def observe(self, st, now=None):
        """传入新一帧原始 state，返回本次新发生的事件列表（通常为空）。"""
        if not isinstance(st, dict) or not isinstance(st.get("player"), dict):
            return []
        now = time.monotonic() if now is None else float(now)
        player = st["player"]
        area_key = (st.get("area_id"), st.get("map_level"))
        inv = st.get("inventory")
        # 空列表代表「行囊确实是空的」，不能当成背包不可读，否则从空背包
        # 捡起第一件物品时不会产生增量事件。
        counts = inventory_counts(st) if isinstance(inv, list) else None
        hp, max_hp = _int(player.get("hp"), 0), _int(player.get("max_hp"), 0)
        ratio = (hp / max_hp) if max_hp > 0 else None

        if not self._initialized:
            self._initialized = True
            self._area = area_key
            self._counts = dict(counts or {})
            self._hp_ratio = ratio
            self._low_hp = bool(ratio is not None and ratio <= self.rules["critical_hp_ratio"])
            return []

        events = []
        if area_key != self._area:
            self._area = area_key
            if st.get("area_name") or st.get("area_id") is not None:
                if self._cool("area", now, 8.0):
                    area = str(st.get("area_name") or "未知地点")
                    level = _int(st.get("map_level"), 0)
                    events.append(self._event(
                        "area", "抵达新区域", f"{area} · 第 {level} 层", 60, now))

        if counts is not None:
            deltas = []
            for name, count in counts.items():
                before = self._counts.get(name, 0)
                if count > before:
                    deltas.append((count - before, name))
            if deltas:
                deltas.sort(key=lambda x: (-x[0], x[1]))
                rules = self.rules.get("rare_items", [])
                rare_names = set()
                for _, name in deltas:
                    for rule in rules:
                        if rule["match"] in name:
                            rare_names.add(name)
                            break
                shown = " · ".join(f"{name} ×{delta}" for delta, name in deltas[:3])
                if len(deltas) > 3:
                    shown += f" 等 {len(deltas)} 种"
                if rare_names:
                    if self._cool("rare", now, 3.0):
                        events.append(self._event("rare", "发现亮点物资", shown, 90, now))
                else:
                    if self._cool("loot", now, 2.0):
                        events.append(self._event("loot", "获得新物品", shown, 55, now))
            self._counts = dict(counts)

        if ratio is not None:
            if ratio <= self.rules["critical_hp_ratio"]:
                if not self._low_hp:
                    self._low_hp = True
                    if self._cool("danger", now, 12.0):
                        events.append(self._event(
                            "danger", "体力告急",
                            f"HP {hp}/{max_hp}（{ratio:.0%}）", 100, now))
            elif ratio >= self.rules["critical_hp_ratio"] + 0.08:
                self._low_hp = False
            prev = self._hp_ratio
            if prev is not None and prev - ratio >= 0.20 and not self._low_hp:
                self._low_hp = True
                if self._cool("danger", now, 12.0):
                    events.append(self._event(
                        "danger", "体力骤降",
                        f"HP {hp}/{max_hp}（一帧内 {ratio - prev:+.0%}）", 100, now))
            self._hp_ratio = ratio
        return events


def load_state(path=None):
    """读取一帧 state；文件不存在、正在写或读档切换时返回 None。"""
    path = Path(path) if path else DEFAULT_STATE_PATH
    data = load_json(path, None)
    return data if isinstance(data, dict) and isinstance(data.get("player"), dict) else None
