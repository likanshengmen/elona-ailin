# -*- coding: utf-8 -*-
"""艾琳的世界地图：只读资料、主路规划与回复中的地图标记。

本模块只用 Python 标准库，不导入 Tkinter，也不会访问网络或改写游戏存档。
地图坐标与游戏世界地图的格子坐标一致（x 向右、y 向下）。
"""
from __future__ import annotations

from collections import deque
from functools import lru_cache
import json
import math
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent.parent
DATA_FILE = ROOT / "数据" / "世界地图.json"
ASSET_DIR = ROOT / "素材" / "世界地图"

REGION_NORTH = 4
REGION_SOUTH = 44
REGION_LOST = 70
REGION_IDS = (REGION_NORTH, REGION_SOUTH, REGION_LOST)
WORLD_MAP_AREA = 2       # AREA_WILDERNESS：大地图本身，不是固定地点
ADATA_STRIDE = 40

MARKER_OPEN = "[[MAP:"
_ALLOWED_FIELDS = {"destination"}
MAX_APPROACH = 8
MIN_SPEED = 20
MAX_DESTINATION_CHARS = 60

# 显示与估算的默认值；真实值读 数据\世界地图.json 的 display 段，缺项自动回落。
DEFAULT_DISPLAY = {
    "zoom_min_ratio": 0.5,      # 缩放下限，相对「适应窗口」
    "zoom_max_ratio": 4.0,      # 缩放上限，相对「适应窗口」
    "day_formula": "ceil",      # ceil：向上取整到整天；exact：保留一位小数
    "daily_tiles_ref": 24.0,    # 速度 100 时一天走多少格
    "hover_hint": True,         # 悬停提示开关
    "origin_px": [0, 0],        # 底图左上角在世界格上的像素偏移（留作占位）
}

# 地图窗口的开图回调；由界面层注册，避免逻辑层反向依赖 Tkinter。
_OPENER = {"fn": None}


class MapReply:
    """AI 回复清洗结果：text 为可见正文，command 为合法地图指令或 None。"""

    __slots__ = ("text", "command")

    def __init__(self, text="", command=None):
        self.text = text
        self.command = command

    def __repr__(self):
        return f"MapReply(text={self.text!r}, command={self.command!r})"


@lru_cache(maxsize=1)
def _load_data():
    obj = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    if not isinstance(obj, dict) or not isinstance(obj.get("regions"), dict):
        raise ValueError("世界地图数据格式不正确")
    return obj


def reload_data():
    """丢弃内存缓存（供验证脚本或替换地图资料后使用）。"""
    _load_data.cache_clear()
    _graph.cache_clear()
    _nearest_cache.clear()


def all_regions():
    """返回按游戏世界 id 索引的大陆资料。"""
    return _load_data()["regions"]


def get_region(region_id):
    try:
        return all_regions().get(str(int(region_id)))
    except (TypeError, ValueError):
        return None


def region_for_area(area_id, state=None):
    """按当前内部地区代号找出所属大陆；地名和随机地城均来自只读地图资料。"""
    try:
        area_id = int(area_id)
    except (TypeError, ValueError):
        return None
    for rid, reg in all_regions().items():
        for site in reg.get("sites", []):
            if site.get("area") == area_id:
                return int(rid)
    if isinstance(state, dict):
        for site in state.get("random_dungeons") or ():
            if isinstance(site, dict) and site.get("area") == area_id:
                try:
                    rid = int(site.get("region_id"))
                except (TypeError, ValueError):
                    continue
                if str(rid) in all_regions():
                    return rid
    return None


def region_for_state(state):
    """从实时状态找出当前大陆 id；不把未知位置猜成北提里斯。"""
    if not isinstance(state, dict):
        return None
    # 城内 / 地城 / 家 / 随机地城里，当前地区代号比跨地图后可能滞后的世界光标可靠。
    area_rid = region_for_area(state.get("area_id"), state)
    if area_rid is not None:
        return area_rid
    for key in ("world_id", "world"):
        try:
            rid = int(state.get(key))
        except (TypeError, ValueError):
            continue
        if str(rid) in all_regions():
            return rid
    # 兼容本次改动前写出的 state_latest.json（没有 world_id）：按已知地点代号核对。
    return None


def _valid_position(region, position):
    try:
        x, y = int(position[0]), int(position[1])
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if 0 <= x < int(region["width"]) and 0 <= y < int(region["height"]):
        return x, y
    return None


def player_position(state, region=None):
    if not isinstance(state, dict):
        return None
    if region is None:
        region = get_region(region_for_state(state))
    if not region:
        return None
    return _valid_position(region, state.get("world_position"))


def resolved_world_position(area_id, world_position=None, adata=None, region_id=None):
    """返回主角在大地图上的格子。

    Elona 在城镇 / 地城时会保留一份可能滞后的世界光标；这些内部地图的
    ``adata(ADATA_X/Y, GDATA_AREA)`` 才是该地点所在的大地图坐标。荒野大地图
    自身则用 ``gdata(GDATA_WORLD_X/Y)``。读不到合法坐标时保留原值，由调用方回退。
    """
    try:
        aid = int(area_id)
    except (TypeError, ValueError):
        return None
    reg_id = region_for_area(aid)
    if reg_id is None:
        reg_id = region_id
    region = get_region(reg_id)
    if adata is not None and aid not in (WORLD_MAP_AREA,) + REGION_IDS:
        off = aid * ADATA_STRIDE
        if 0 <= off and off + 2 < len(adata):
            pos = _valid_position(region, (adata[off + 1], adata[off + 2])) if region else None
            if pos is not None:
                return pos
    if region is None:
        # 没有地图归属时无法校验；原样保留世界光标，保持旧 state 的兼容性。
        try:
            return [int(world_position[0]), int(world_position[1])]
        except (TypeError, ValueError, IndexError, KeyError):
            return None
    return _valid_position(region, world_position)


def current_place_name(state):
    """给界面用的当前地点名；已知固定 / 随机地城优先于 ``area#N``。"""
    if not isinstance(state, dict):
        return "未知地点"
    try:
        aid = int(state.get("area_id"))
    except (TypeError, ValueError):
        aid = None
    if aid is not None:
        for reg in all_regions().values():
            for site in reg.get("sites", []):
                if site.get("area") == aid and site.get("name"):
                    return str(site["name"])
        for site in state.get("random_dungeons") or ():
            if isinstance(site, dict) and site.get("area") == aid and site.get("name"):
                return str(site["name"])
    raw = str(state.get("area_name") or "").strip()
    if raw and not raw.lower().startswith("area#"):
        return raw
    if aid == WORLD_MAP_AREA:
        return "大地图（荒野）"
    return raw or "未知地点"


def player_speed(state):
    """主角实际速度；读不到或异常时按 100 基准估算，并让调用方显示这个假设。"""
    try:
        speed = int((state or {}).get("player", {}).get("speed"))
    except (TypeError, ValueError, AttributeError):
        return 100
    return speed if speed > 0 else 100


def random_dungeons_from_adata(adata):
    """从存档的 adata 数组提取本局随机地城（450..499 槽，每槽 40 个 int）。

    只整理公开的地图坐标、等级和所属大陆，不把原始数组或存档路径交给模型。
    """
    out = []
    if adata is None:
        return out
    try:
        n = len(adata)
    except TypeError:
        return out
    for area in range(450, 500):
        off = area * 40
        if off + 40 > n:
            break
        try:
            area_id = int(adata[off + 16])
            parent = int(adata[off + 30])
        except (TypeError, ValueError, IndexError):
            continue
        if area_id != 8 or parent not in REGION_IDS:  # AREA_RANDOM_DUNGEON == 8
            continue
        region = get_region(parent)
        if not region:
            continue
        pos = _valid_position(region, (adata[off + 1], adata[off + 2]))
        if pos is None:
            continue
        try:
            min_level = int(adata[off + 17])
            max_level = int(adata[off + 10])
        except (TypeError, ValueError, IndexError):
            min_level = max_level = 0
        out.append({
            "id": f"random_{area}",
            "area": area,
            "name": f"随机地城 #{area}",
            "kind": "random",
            "x": pos[0],
            "y": pos[1],
            "min_level": min_level,
            "max_level": max_level,
            "region_id": parent,
        })
    return out


def sites_for_region(region_id, state=None):
    """返回某大陆的固定地点，并合并实时状态中的随机地城（去重）。"""
    region = get_region(region_id)
    if not region:
        return []
    fixed = [dict(s) for s in region.get("sites", [])]
    known = {s.get("id") for s in fixed}
    extras = []
    if isinstance(state, dict):
        for item in state.get("random_dungeons") or ():
            if not isinstance(item, dict):
                continue
            if item.get("region_id") not in (None, int(region_id)):
                continue
            if item.get("id") in known:
                continue
            extras.append(dict(item))
    return fixed + extras


def _normalise_name(value):
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value.strip()).casefold()


def find_site(region_id, name, state=None):
    """按中文显示名或稳定 id 找地点；找不到返回 None。"""
    key = _normalise_name(name)
    if not key:
        return None
    for site in sites_for_region(region_id, state):
        if _normalise_name(site.get("name")) == key or _normalise_name(site.get("id")) == key:
            return site
    return None


@lru_cache(maxsize=8)
def _graph(region_id):
    region = get_region(region_id)
    if not region:
        return None
    cells = {tuple(p) for p in region.get("roads", [])}
    comps = []
    unseen = set(cells)
    while unseen:
        seed = next(iter(unseen))
        comp = {seed}
        unseen.remove(seed)
        q = deque([seed])
        while q:
            x, y = q.popleft()
            for nb in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if nb in unseen:
                    unseen.remove(nb)
                    comp.add(nb)
                    q.append(nb)
        comps.append(comp)
    main = max(comps, key=len) if comps else set()
    return {"cells": cells, "components": comps, "main": main}


_nearest_cache = {}


def _nearest_main_road(region_id, point):
    """最近的（属于最大连续主路网的）道路格及其曼哈顿距离。"""
    cache_key = (int(region_id), int(point[0]), int(point[1]))
    if cache_key in _nearest_cache:
        return _nearest_cache[cache_key]
    g = _graph(region_id)
    if not g or not g["main"]:
        ans = (None, None)
    else:
        x, y = point
        best = min(g["main"], key=lambda c: (abs(c[0] - x) + abs(c[1] - y), c[1], c[0]))
        ans = (abs(best[0] - x) + abs(best[1] - y), best)
    _nearest_cache[cache_key] = ans
    return ans


def _bfs_path(graph, start, end):
    if start == end:
        return [start]
    prev = {start: None}
    q = deque([start])
    main = graph["main"]
    while q:
        cur = q.popleft()
        x, y = cur
        for nb in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
            if nb in main and nb not in prev:
                prev[nb] = cur
                if nb == end:
                    q.clear()
                    break
                q.append(nb)
    if end not in prev:
        return None
    path = []
    cur = end
    while cur is not None:
        path.append(cur)
        cur = prev[cur]
    path.reverse()
    return path


def _estimate_days(steps, speed):
    data = _load_data()
    base = float(data.get("base_minutes_per_tile", 60))
    ref = float(data.get("speed_reference", 100))
    minutes = max(0, int(steps)) * base * ref / max(MIN_SPEED, int(speed))
    return minutes / 1440.0


def display_config():
    """读 数据\\世界地图.json 的 display 段；坏值一律回落到默认值。"""
    raw = _load_data().get("display")
    if not isinstance(raw, dict):
        raw = {}
    cfg = dict(DEFAULT_DISPLAY)
    for key, lo, hi in (("zoom_min_ratio", 0.1, 1.0), ("zoom_max_ratio", 1.0, 16.0),
                        ("daily_tiles_ref", 1.0, 400.0)):
        default = float(DEFAULT_DISPLAY[key])
        try:
            value = float(raw.get(key, default))
        except (TypeError, ValueError):
            value = default
        if not (lo <= value <= hi):      # 越界/坏值一律回默认，不要拿坏值去钳成边界
            value = default
        cfg[key] = value
    if cfg["zoom_max_ratio"] < cfg["zoom_min_ratio"]:
        cfg["zoom_max_ratio"] = cfg["zoom_min_ratio"]
    formula = str(raw.get("day_formula") or cfg["day_formula"]).strip().lower()
    cfg["day_formula"] = formula if formula in ("ceil", "exact") else "ceil"
    cfg["hover_hint"] = bool(raw.get("hover_hint", cfg["hover_hint"]))
    origin = raw.get("origin_px")
    try:
        if isinstance(origin, (list, tuple)) and len(origin) == 2:
            cfg["origin_px"] = [int(origin[0]), int(origin[1])]
    except (TypeError, ValueError):
        pass
    return cfg


def tiles_per_day(speed=None):
    """一天能走几格：速度 100 → daily_tiles_ref（默认 24 格/天），按速度线性缩放。"""
    cfg = display_config()
    try:
        ref = float(_load_data().get("speed_reference", 100) or 100)
    except (TypeError, ValueError):
        ref = 100.0
    try:
        sp = max(MIN_SPEED, int(speed)) if speed is not None else ref
    except (TypeError, ValueError):
        sp = ref
    return max(1.0, cfg["daily_tiles_ref"] * float(sp) / max(1.0, ref))


def days_ceil(steps, speed=None):
    """需求口径：ceil(主路路径总格数 / 玩家每日移动格数)。"""
    if int(steps) <= 0:
        return 0
    return int(math.ceil(int(steps) / tiles_per_day(speed)))


def format_days(days, steps=1):
    if int(steps) <= 0:
        return "就在此处"
    try:
        days = float(days)
    except (TypeError, ValueError):
        days = 0.0
    if display_config()["day_formula"] == "ceil":
        return f"约 {max(1, int(math.ceil(days)))} 天"
    return f"约 {max(0.1, days):.1f} 天"


_DIRS = {"E": "东", "W": "西", "S": "南", "N": "北",
         "NE": "东北", "NW": "西北", "SE": "东南", "SW": "西南"}


def _step_dir(a, b):
    dx = int(b[0]) - int(a[0])
    dy = int(b[1]) - int(a[1])
    hx = "E" if dx > 0 else ("W" if dx < 0 else "")
    hy = "S" if dy > 0 else ("N" if dy < 0 else "")
    tag = hy + hx
    if tag in _DIRS:
        return _DIRS[tag]
    if hx:
        return _DIRS[hx]
    if hy:
        return _DIRS[hy]
    return ""


def bearing_text(path, max_segments=6):
    """把格子序列压成方向摘要，如「东 8 格、北 3 格」。

    只按需求做方向摘要，不画连续道路线；合并同一方向的连续段，最多六个方向。
    """
    if not path or len(path) < 2:
        return ""
    order, counts = [], {}
    for a, b in zip(path, path[1:]):
        name = _step_dir(a, b)
        if not name:
            continue
        if name not in counts:
            counts[name] = 0
            order.append(name)
        counts[name] += 1
    if not order:
        return ""
    parts = [f"{name} {counts[name]} 格" for name in order[:max_segments]]
    if len(order) > max_segments:
        parts.append("等")
    return "、".join(parts)


def route_cells(plan):
    """规划结果里用于高亮的格子序列（去重保序）；没有路径时返回空表。"""
    out = []
    for point in (plan or {}).get("path") or []:
        try:
            cell = (int(point[0]), int(point[1]))
        except (TypeError, ValueError, IndexError, KeyError):
            continue
        if not out or out[-1] != cell:
            out.append(cell)
    return out


def _route_between(region_id, origin, target, speed):
    """同名内部实现：返回可序列化路线结果。"""
    if tuple(origin) == tuple(target):
        # 已经站在目的地：不需要先找路再折返；没有主路也仍然“就在这里”。
        return {
            "ok": True,
            "steps": 0,
            "road_steps": 0,
            "start_approach": 0,
            "target_approach": 0,
            "speed": int(max(MIN_SPEED, int(speed))),
            "days": 0.0,
            "days_ceil": 0,
            "tiles_per_day": tiles_per_day(speed),
            "days_text": format_days(0, 0),
            "path": [(int(origin[0]), int(origin[1]))],
            "bearing_text": "",
            "start_road": None,
            "target_road": None,
        }
    g = _graph(region_id)
    if not g or not g["main"]:
        return {"ok": False, "reason": "no_road", "message": "这张地图没有可用的主路网。"}
    sd, sc = _nearest_main_road(region_id, origin)
    td, tc = _nearest_main_road(region_id, target)
    if sd is None or td is None:
        return {"ok": False, "reason": "no_road", "message": "这里没有可用的主路网。"}
    if sd > MAX_APPROACH:
        return {
            "ok": False,
            "reason": "origin_off_road",
            "message": f"主角当前位置离主路 {sd} 格，未接入主路网，不能可靠估算路线或时间。",
        }
    if td > MAX_APPROACH:
        return {
            "ok": False,
            "reason": "no_main_road",
            "message": "这里没有与主路网连通，无法规划陆路路线或估算时间。",
        }
    road_path = _bfs_path(g, sc, tc)
    if road_path is None:
        return {"ok": False, "reason": "no_main_road", "message": "这里没有与主路网连通，无法规划陆路路线或估算时间。"}
    steps = int(sd) + max(0, len(road_path) - 1) + int(td)
    days = _estimate_days(steps, speed)
    points = [(int(origin[0]), int(origin[1]))] + list(road_path) + [(int(target[0]), int(target[1]))]
    # 去掉相邻重复点，便于 Tk 画线
    compact = []
    for p in points:
        if not compact or compact[-1] != p:
            compact.append(p)
    return {
        "ok": True,
        "steps": steps,
        "road_steps": max(0, len(road_path) - 1),
        "start_approach": int(sd),
        "target_approach": int(td),
        "speed": int(speed),
        "days": days,
        "days_ceil": days_ceil(steps, speed),
        "tiles_per_day": tiles_per_day(speed),
        "days_text": format_days(days, steps),
        "path": compact,
        "bearing_text": bearing_text(compact),
        "start_road": list(sc),
        "target_road": list(tc),
    }


def plan_route(state, destination, state_extra=True):
    """从主角位置沿最大连续主路网到目的地的路线与估算。

    不能接入主路（主角离家太远，或目的地在孤立道路/远离主路）时 ok=False，
    且不给出 path/days。调用方仍可在地图上定位该地点。
    """
    rid = region_for_state(state)
    region = get_region(rid)
    if not region:
        return {"ok": False, "reason": "unknown_region", "message": "尚未识别主角所在的world大陆。"}
    origin = player_position(state, region)
    if origin is None:
        return {"ok": False, "reason": "unknown_position", "message": "尚未读到主角的世界地图坐标。"}
    if isinstance(destination, dict):
        site = destination
    else:
        site = find_site(rid, destination, state if state_extra else None)
    if not site:
        return {"ok": False, "reason": "unknown_destination", "message": "这张地图上找不到这个地点。"}
    try:
        dx, dy = int(site["x"]), int(site["y"])
    except (TypeError, ValueError, KeyError):
        return {"ok": False, "reason": "unknown_destination", "message": "这个地点没有可用的地图坐标。"}
    speed = player_speed(state)
    res = _route_between(rid, origin, (dx, dy), speed)
    res.update({"region_id": rid, "origin": list(origin), "destination": site.get("name"),
                "site_id": site.get("id"), "target": [dx, dy]})
    return res


def _town_label(site):
    return site.get("kind") in ("town", "home")


# ---------------------------------------------------------------- 本轮自动开图校验
# 只有旅人本人这一轮明确要「看地图」或问路，才允许艾琳的 MAP 标记弹地图。
# 提示词里也写明，但本地仍要再校验一次，不能只靠模型自觉。
_MAP_VIEW_WORDS = ("地图", "开图")
_SELF_PLACE_WORDS = ("我在哪", "我的位置", "我的坐标", "我人在哪", "我人在哪里",
                     "我人在哪儿", "现在在哪", "现在在哪里", "现在在哪儿")
_ROUTE_ASK_WORDS = (
    "在哪", "哪里", "哪儿", "怎么走", "怎么去", "怎么到", "如何走", "如何去", "如何到",
    "怎样走", "怎样去", "带我去", "多远", "几天", "多久", "路线", "路程",
    "行程", "方向", "导览", "远不远", "远吗", "距离",
)


def _question_text(value):
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", value.strip()).casefold()


def map_request_allowed(question, command, proactive=False):
    """这一轮是否真的该由 AI 的 MAP 标记自动打开地图。

    返回 True 需同时满足：
    - 不是主动搭话（艾琳自己先开口时一律不自动弹地图）；
    - 是旅人这一轮的真实原话；
    - 要打开带目的地的地图时：旅人本轮明确在问路/问地点，并且亲口说出了这个地名；
    - 只要打开总览时：旅人本轮明确说要「地图 / 开图」，或问「我在哪 / 我的位置」。
    只在历史、故事、OCR、AI 自己的回复里出现地名或「地图」都不算。
    """
    if proactive:
        return False
    if not isinstance(command, dict):
        return False
    text = _question_text(question)
    if not text:
        return False
    wants_map = any(word in text for word in _MAP_VIEW_WORDS)
    destination = _question_text(command.get("destination"))
    if not destination:
        return wants_map or any(word in text for word in _SELF_PLACE_WORDS)
    asks_route = wants_map or any(word in text for word in _ROUTE_ASK_WORDS)
    if not asks_route:
        return False
    if destination in text:
        return True
    site_id = _question_text(command.get("site_id"))
    return bool(site_id and site_id in text)


def build_ai_prompt(state, max_sites=40):
    """生成本次请求临时追加的地图/主路行程说明。

    只在已经读到可识别的大陆和主角坐标时返回内容；不写配置、记忆或人设。
    规划结果都是大致估算，不把未连通的城镇写成能按主路到达。
    """
    rid = region_for_state(state)
    region = get_region(rid)
    if not region:
        return ""
    origin = player_position(state, region)
    if origin is None:
        return ""
    speed = player_speed(state)
    sites = [s for s in sites_for_region(rid, state) if _town_label(s)][:max_sites]
    reachable, unreachable = [], []
    for site in sites:
        plan = plan_route(state, site)
        if plan.get("ok"):
            reachable.append(f"{site['name']}（{plan['days_text']}）")
        else:
            unreachable.append(str(site.get("name") or "未命名地点"))
    lines = [
        "【世界地图与主路行程（只读；本次对话临时资料）】",
        f"当前大陆：{region['name']}；主角位于世界地图格 ({origin[0]},{origin[1]})；实际速度 {speed}。",
        f"行程按主路格四向最短路估算：每格 60 分钟 ×100/速度（天数向上取整到整天），不含天气、绕路与休息，只是大致估算，不是游戏精确承诺。",
    ]
    if reachable:
        lines.append("可从主角处接入主路并估算的城镇：" + "；".join(reachable) + "。")
    if unreachable:
        lines.append("没有主路连通、不得编造具体路线或时间的城镇：" + "、".join(unreachable) + "。")
    if not reachable:
        lines.append("主角当前没有接入主路网，因此不要给任何城镇的具体路线或天数，只可说明地图上的大致方位或建议先回到主路。")
    lines += [
        "【是否允许自动打开地图】默认不要加地图标记。只有旅人本轮明确叫你看地图，或明确问某个城镇怎么走、在哪里、多远、要几天时，"
        '才可以在回复最末尾另起一行附加且仅附加一条 [[MAP:{"destination":"城镇名"}]]；'
        "destination 必须是上面列出的实际地点名，而且必须是旅人本轮原话亲口说出的那个地名。"
        "只打开地图、不指定目的地时用 [[MAP:{}]]（只有当旅人本轮只叫你看地图、没点名地点时）；不要自己挑一个目的地。",
        "只是聊天时提到城镇、讲故事、回忆、OCR 原文或转述别人说的话，都不许加标记；与旅人本轮问题无关时不要硬加。"
        "不要新增其它字段，不要输出多条标记。",
        "地图标记是后台指令，不是正文：不要向旅人解释、引用或展示它。程序还会按旅人本轮原话再检查一次，不合格的标记不会打开地图。",
    ]
    return "\n".join(lines)


def _trailing_map_inner(raw):
    """若末尾是一整段 MAP 标记，返回 (去掉标记的正文, 括号内原文)，否则 None。"""
    if not isinstance(raw, str):
        return None
    trimmed = raw.rstrip()
    if not trimmed.endswith("]]"):
        return None
    start = trimmed.rfind(MARKER_OPEN)
    if start < 0:
        return None
    inner = trimmed[start + len(MARKER_OPEN):-2]
    # 只认最后一段；括号内再有开始标记或三元结尾视为夹带杂字。
    if MARKER_OPEN in inner or "]]" in inner:
        return None
    return trimmed[:start].rstrip(), inner


def _command_from_inner(inner, region_id=None, state=None):
    try:
        obj = json.loads(inner)
    except Exception:
        return None
    if not isinstance(obj, dict) or not set(obj).issubset(_ALLOWED_FIELDS):
        return None
    if not obj:
        return {"destination": None, "site_id": None}
    destination = obj.get("destination")
    if not isinstance(destination, str):
        return None
    destination = re.sub(r"\s+", " ", destination.strip())
    if not destination or len(destination) > MAX_DESTINATION_CHARS:
        return None
    site = None
    if region_id is not None:
        site = find_site(region_id, destination, state)
        if site is None:
            return None
        destination = str(site.get("name") or destination)
    return {"destination": destination, "site_id": site.get("id") if site else None}


def strip_marker_spans(raw):
    """兜底清洗：删掉回复中形似地图标记的片段，不改动其它正文。"""
    if not isinstance(raw, str):
        return ""
    parts, last, i = [], 0, 0
    while True:
        start = raw.find(MARKER_OPEN, i)
        if start < 0:
            break
        end = raw.find("]]", start + len(MARKER_OPEN))
        if end < 0:
            # 未闭合的尾标记也只用于兜底清洗。
            parts.append(raw[last:start])
            last = len(raw)
            break
        parts.append(raw[last:start])
        last = end + 2
        i = last
    parts.append(raw[last:])
    return "".join(parts)


def parse_reply(raw, region_id=None, state=None):
    """从 AI 回复末尾剥离所有连续 MAP 标记；只执行第一条合法指令。

    坏 JSON、多余字段、非法目的地或夹带杂字都不会抛出异常，也不会执行；
    这些形似标记的尾段仍会从可见正文去掉。不是回复末尾的 MAP 字样按普通正文保留。
    """
    if not isinstance(raw, str):
        return MapReply("")
    text = raw
    command = None
    while True:
        popped = _trailing_map_inner(text)
        if popped is None:
            break
        text, inner = popped
        if command is None:
            command = _command_from_inner(inner, region_id=region_id, state=state)
    return MapReply(text, command)


__all__ = [
    "ROOT", "DATA_FILE", "ASSET_DIR", "MapReply", "all_regions", "get_region",
    "region_for_area", "region_for_state", "player_position", "resolved_world_position",
    "current_place_name", "player_speed", "random_dungeons_from_adata",
    "sites_for_region", "find_site", "plan_route", "build_ai_prompt", "parse_reply",
    "strip_marker_spans", "format_days", "reload_data", "map_request_allowed",
    # 平面地图 MVP 新增：显示配置、天数口径、方向摘要与对外接口
    "display_config", "tiles_per_day", "days_ceil", "bearing_text", "route_cells",
    "get_player_pos", "get_town", "plan_path", "estimate_days",
    "register_opener", "open_map",
]


# ---------------------------------------------------------------- 对外结构化接口
# 需求里点名了 openMap / getPlayerPos / getTown / planPath / estimateDays；
# 这里给出蛇形名的实现，map_api.py 只做驼峰别名，不再复制一套逻辑。

def register_opener(fn):
    """界面层注册“展开地图”的实现；登记后 open_map() 才真的能开窗。"""
    _OPENER["fn"] = fn if callable(fn) else None


def open_map(command=None, state=None):
    """展开地图（可带目的地）。没有注册界面实现时返回 False，由调用方提示。"""
    fn = _OPENER.get("fn")
    if not callable(fn):
        return False
    try:
        fn(command, state)
        return True
    except Exception:
        return False


def get_player_pos(state=None):
    """主角现在在大地图上的位置；读不到就返回 None，绝不猜大陆。"""
    if not isinstance(state, dict):
        return None
    rid = region_for_state(state)
    region = get_region(rid)
    if not region:
        return None
    pos = player_position(state, region)
    if pos is None:
        return None
    return {"region": int(rid), "region_name": str(region.get("name") or ""),
            "x": int(pos[0]), "y": int(pos[1]), "area_id": state.get("area_id"),
            "area_name": current_place_name(state)}


def get_town(key, state=None, region_id=None):
    """按 id 或中文名找地点。

    默认在当前大陆找；找不到再到三张地图里找一遍，返回第一个同名的。
    """
    if isinstance(key, dict):          # 已经是节点就直接回传
        return dict(key)
    if key is None or str(key).strip() == "":
        return None
    try:
        rid = int(region_id) if region_id is not None else region_for_state(state)
    except (TypeError, ValueError):
        rid = None
    if rid is not None:
        site = find_site(rid, str(key), state)
        if site is not None:
            site = dict(site)
            site.setdefault("region_id", rid)
            return site
    for cand in REGION_IDS:
        site = find_site(cand, str(key), state)
        if site is not None:
            site = dict(site)
            site.setdefault("region_id", cand)
            return site
    return None


def plan_path(state, target, player=None):
    """从主角（player 只支持主角本人）沿主路到 target 的路线与天数。

    target 可以是地名、地点 id 或节点 dict。无主路连通时 ok=False，
    并且不返回 path / days —— 调用方只能高亮，不能编路线。
    """
    if not isinstance(state, dict):
        return {"ok": False, "reason": "no_state", "message": "还没读到主角状态。"}
    site = get_town(target, state) if not isinstance(target, dict) else dict(target)
    if site is None:
        return {"ok": False, "reason": "unknown_destination", "message": "这张地图上找不到这个地点。"}
    plan = plan_route(state, site)
    plan.setdefault("bearing_text", bearing_text(plan.get("path") or []))
    if plan.get("ok"):
        plan.setdefault("days_ceil", days_ceil(plan.get("steps") or 0, plan.get("speed")))
        plan.setdefault("days_text", format_days(plan.get("days") or 0, plan.get("steps") or 0))
    return plan


def estimate_days(steps, speed=None):
    """满足 estimateDays(path)：接受格数，也接受规划结果或格子序列。"""
    if isinstance(steps, dict):
        speed = steps.get("speed", speed)
        value = steps.get("steps")
        if value is None:
            path = route_cells(steps)
            value = max(0, len(path) - 1)
        steps = value
    elif isinstance(steps, (list, tuple)):
        path = route_cells({"path": steps})
        steps = max(0, len(path) - 1)
    try:
        steps = max(0, int(steps))
    except (TypeError, ValueError):
        steps = 0
    days = steps / tiles_per_day(speed)
    return {"steps": steps, "tiles_per_day": round(tiles_per_day(speed), 2),
            "days": round(days, 3), "days_ceil": days_ceil(steps, speed),
            "days_text": format_days(days, steps)}
