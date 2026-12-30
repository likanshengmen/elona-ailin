# -*- coding: utf-8 -*-
"""只读随机地城导览：上下楼位置与地城 Boss。

数据来自正在运行的 ElonaPlus：

* 当前楼层的 10 层 ``map`` 数组；先用军师已经定位的地图分片做锚点，在游戏
  内存里找实时数组，找不到才退回同一分片的存档快照。
* 楼梯位置取第 6 层（特征层）的 ``CELL_FEATURE_UPSTAIRS / DOWNSTAIRS``；
  下楼的锁定状态看同一格是不是 ``tile_downlocked``。
* Boss 槽位取 ``adata[area * 40 + ADATA_BOSS]``，再只读 ``cdata`` 的存活状态、
  血量、位置；名称优先从已定位的角色名表读取。

本模块不写游戏内存、不读输入、不寻路，也不替玩家决定要不要下楼。
"""
from __future__ import annotations

import array
import gzip
import struct
from collections import Counter
from pathlib import Path

import npc_state as npcs


LAYERS = 10
AREA_RANDOM_DUNGEON = 8
RANDOM_DUNGEON_SLOT_MIN = 450
RANDOM_DUNGEON_SLOT_MAX = 499
CELL_FEATURE_UPSTAIRS = 10
CELL_FEATURE_DOWNSTAIRS = 11
TILE_DOWNLOCKED = 237
ADATA_STRIDE = 40
ADATA_ID = 16
ADATA_BOSS = 20
MAX_CHARA_TOTAL = 245
CHARA_STRIDE = 500
CDATA_STATE = 0
CDATA_X = 1
CDATA_Y = 2
CDATA_HP = 50
CDATA_AREA = 80
CHAR_STATE_ALIVE = 1


def _safe_int(value, default=0):
    try:
        if isinstance(value, bool):
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


def _direction(dx, dy):
    if dx == 0 and dy == 0:
        return "与你同一格"
    h = (f"右{abs(dx)}格" if dx > 0 else f"左{abs(dx)}格") if dx else ""
    v = (f"下{abs(dy)}格" if dy > 0 else f"上{abs(dy)}格") if dy else ""
    return h + ("、" if h and v else "") + v


def _relative(x, y, px, py):
    dx, dy = int(x) - int(px), int(y) - int(py)
    return {
        "x": int(x), "y": int(y),
        "dx": dx, "dy": dy,
        "distance": max(abs(dx), abs(dy)),
        "direction": _direction(dx, dy),
    }


def is_random_dungeon(area_id, adata=None):
    """按 adata 的区域 ID 判断，而不是拿地图类型（20–27）当区域号。

    450–499 是随机地城槽位；adata 的 ADATA_ID 等于 8 才表示该槽位本轮已生成。
    adata 暂时读不到时，仍允许当前所在的随机地城槽位进入“未读到”的导览界面。
    """
    area_id = _safe_int(area_id, -1)
    if not RANDOM_DUNGEON_SLOT_MIN <= area_id <= RANDOM_DUNGEON_SLOT_MAX:
        return False
    if adata is None:
        return True
    try:
        return _safe_int(adata[area_id * ADATA_STRIDE + ADATA_ID], -1) == AREA_RANDOM_DUNGEON
    except (IndexError, KeyError, TypeError):
        return False


def map_id_for_floor(area_id, level):
    """返回当前楼层的地图分片名：分片号是 100 + 楼层，不是 gdata[21]。"""
    area_id = _safe_int(area_id, -1)
    level = _safe_int(level, -1)
    if area_id < 0 or level < 0:
        return ""
    return f"{area_id}_{100 + level}"


def _map_files(save_dir, map_id):
    """返回当前分片可用的 (mtime_ns, mdata_path, map_path)；不猜其它存档。"""
    if not save_dir or not map_id:
        return None
    base = Path(save_dir)
    candidates = []
    # 存档目录可能尚未写入最新的临时楼层；游戏 tmp 是同一场游戏的临时副本。
    dirs = [base, base.parent.parent / "tmp"]
    seen = set()
    for folder in dirs:
        try:
            key = str(folder.resolve()).lower()
        except OSError:
            key = str(folder).lower()
        if key in seen:
            continue
        seen.add(key)
        mdata = folder / f"mdata_{map_id}.s2"
        tiles = folder / f"map_{map_id}.s2"
        try:
            if not mdata.is_file() or not tiles.is_file():
                continue
            mtime = max(mdata.stat().st_mtime_ns, tiles.stat().st_mtime_ns)
        except OSError:
            continue
        candidates.append((mtime, mdata, tiles))
    if not candidates:
        return None
    candidates.sort(key=lambda row: row[0], reverse=True)
    return candidates[0]


def _read_int_file(path):
    try:
        raw = gzip.decompress(Path(path).read_bytes())
    except (OSError, EOFError, ValueError):
        return None
    if len(raw) < 4 or len(raw) % 4:
        return None
    out = array.array("i")
    out.frombytes(raw)
    return out


def _load_disk_map(save_dir, map_id, cache=None):
    """读 mdata_<id>.s2 与 map_<id>.s2；失败返回 None。"""
    chosen = _map_files(save_dir, map_id)
    if chosen is None:
        return None
    mtime, mdata_path, map_path = chosen
    key = (mtime, str(mdata_path), str(map_path))
    if isinstance(cache, dict) and cache.get("disk_key") == key:
        return cache.get("disk_pack")
    mdata = _read_int_file(mdata_path)
    tiles = _read_int_file(map_path)
    pack = None
    if mdata is not None and tiles is not None and len(mdata) >= 2:
        width, height = _safe_int(mdata[0]), _safe_int(mdata[1])
        total = width * height * LAYERS
        if 1 <= width <= 200 and 1 <= height <= 200 and total > 0 and len(tiles) >= total:
            pack = (width, height, mdata, tiles[:total])
    if isinstance(cache, dict):
        cache["disk_key"] = key
        cache["disk_pack"] = pack
    return pack


def parse_stairs(tiles, width, height):
    """从 map 的第 6 层读楼梯；返回按上行优先、距离无关的原始坐标列表。"""
    width, height = _safe_int(width), _safe_int(height)
    layer_size = width * height
    if width <= 0 or height <= 0 or tiles is None or len(tiles) < layer_size * 7:
        return []
    feature = layer_size * 6
    found = []
    for y in range(height):
        row = feature + y * width
        for x in range(width):
            value = _safe_int(tiles[row + x])
            if value < 1000:
                continue
            feature_type, tile = value // 1000, value % 1000
            if feature_type not in (CELL_FEATURE_UPSTAIRS, CELL_FEATURE_DOWNSTAIRS):
                continue
            kind = "up" if feature_type == CELL_FEATURE_UPSTAIRS else "down"
            found.append({
                "kind": kind,
                "label": "上行" if kind == "up" else "下行",
                "x": x, "y": y,
                "locked": bool(kind == "down" and tile == TILE_DOWNLOCKED),
            })
    found.sort(key=lambda st: (0 if st["kind"] == "up" else 1, st["y"], st["x"]))
    return found


def _map_anchors(tiles, total, limit=28):
    """从磁盘快照取可区分的 16-int 窗口；只用于定位，不用于展示。"""
    anchors = []
    offsets = [i * total // (limit * 2) for i in range(limit * 2)]
    for off in offsets:
        if off + 16 > total:
            continue
        window = tiles[off:off + 16]
        if sum(1 for value in window if value) < 8 or len(set(window)) < 4:
            continue
        anchors.append((off, window.tobytes()))
        if len(anchors) >= limit:
            break
    return anchors


def locate_map_in_memory(mem, disk_tiles, mdata, max_candidates=12, cache=None):
    """在已打开的游戏内存里找与当前地图分片一致的实时 map 数组。

    仅在锚点足够且全图差异很小的前提下接受，找不到返回 None，由调用方退回
    存档地面快照。该函数只调用 mem.iter_readable()/mem.read()。
    """
    if mem is None or not mdata or len(mdata) < 2:
        return None
    width, height = _safe_int(mdata[0]), _safe_int(mdata[1])
    total = width * height * LAYERS
    if total <= 0 or len(disk_tiles) < total:
        return None
    anchors = _map_anchors(disk_tiles, total)
    if len(anchors) < 4:
        return None
    votes = Counter()
    try:
        for base, data in mem.iter_readable():
            for off, signature in anchors:
                pos = data.find(signature)
                while pos != -1:
                    cand = base + pos - off * 4
                    if 0 < cand < 0x100000000 and cand % 4 == 0:
                        votes[cand] += 1
                    pos = data.find(signature, pos + 1)
    except Exception:
        return None
    tolerance = max(8, len(disk_tiles) // 100)
    for cand, matched in votes.most_common(max_candidates):
        if matched < max(4, len(anchors) // 3):
            continue
        try:
            raw = mem.read(cand, total * 4)
        except Exception:
            continue
        if raw is None or len(raw) < total * 4:
            continue
        live = array.array("i")
        live.frombytes(raw[:total * 4])
        mismatches = 0
        for i in range(total):
            if live[i] != disk_tiles[i]:
                mismatches += 1
                if mismatches > tolerance:
                    break
        if mismatches <= tolerance:
            if isinstance(cache, dict):
                cache["live_snapshot"] = live
            return cand, live
    return None


def _read_boss_name(mem, name_base, slot):
    if mem is None or not name_base:
        return ""
    try:
        raw = mem.read(int(name_base) + int(slot) * npcs.NAME_FIELDS * 4,
                       npcs.NAME_FIELDS * 4)
        if raw is None or len(raw) < 8:
            return ""
        ptrs = struct.unpack("<" + "I" * npcs.NAME_FIELDS, raw[: npcs.NAME_FIELDS * 4])
        for ptr in ptrs[:2]:
            if ptr:
                name = npcs._read_cstr(mem, int(ptr), limit=64).strip()
                if name:
                    return name
    except Exception:
        pass
    return ""


def read_boss(cdata, adata, area_id, px=0, py=0, mem=None, name_base=None):
    """返回 (status, boss)；status 区分 absent / unreadable / dead / invalid / alive。"""
    if not cdata or adata is None:
        return "unreadable", None
    area_id = _safe_int(area_id, -1)
    index = area_id * ADATA_STRIDE + ADATA_BOSS
    if area_id < 0 or index >= len(adata):
        return "unreadable", None
    slot = _safe_int(adata[index], 0)
    if slot <= 0 or slot >= MAX_CHARA_TOTAL:
        return "absent", None
    base = slot * CHARA_STRIDE
    if base + CDATA_AREA >= len(cdata):
        return "unreadable", None
    state = _safe_int(cdata[base + CDATA_STATE], 0)
    hp = _safe_int(cdata[base + CDATA_HP], 0)
    if state != CHAR_STATE_ALIVE or hp <= 0:
        return "dead", None
    if _safe_int(cdata[base + CDATA_AREA], -1) != area_id:
        return "invalid", None
    x, y = _safe_int(cdata[base + CDATA_X], 0), _safe_int(cdata[base + CDATA_Y], 0)
    boss = {"name": _read_boss_name(mem, name_base, slot) or "地城Boss"}
    boss.update(_relative(x, y, px, py))
    return "alive", boss


def read_dungeon_landmarks(mem=None, save_dir=None, cdata=None, gdata=None,
                           adata=None, name_base=None, cache=None):
    """读当前随机地城的楼梯和 Boss；非随机地城返回 None。

    ``cache`` 是调用方持有的普通 dict（连接断开时清空）；同层复用实时 map
    的位置，换层或重连后重新定位，不把旧楼层的坐标带过去。
    """
    if gdata is None or len(gdata) < 23:
        if isinstance(cache, dict):
            cache.clear()
        return None
    area_id = _safe_int(gdata[20], -1)
    if not is_random_dungeon(area_id, adata):
        if isinstance(cache, dict):
            cache.clear()
        return None
    level = _safe_int(gdata[22], 0)
    map_id = map_id_for_floor(area_id, level)
    if isinstance(cache, dict) and cache.get("current_map_id") != map_id:
        # 同一连接换层：旧楼层的内存地址、旧的分片缓存都不能继续用。
        cache.clear()
        cache["current_map_id"] = map_id
    px, py = 0, 0
    if cdata is not None and len(cdata) > 2:
        px, py = _safe_int(cdata[CDATA_X], 0), _safe_int(cdata[CDATA_Y], 0)

    result = {
        "available": True,
        "area_id": area_id,
        "level": level,
        "map_id": map_id,
        "stairs_readable": False,
        "stairs": [],
        "boss_readable": False,
        "boss_status": "unreadable",
        "boss": None,
    }

    pack = _load_disk_map(save_dir, map_id, cache)
    selected = None
    source = "save"
    if pack is not None:
        width, height, mdata, disk_tiles = pack
        total = width * height * LAYERS
        selected = disk_tiles
        cache_ok = isinstance(cache, dict)
        live_mid = cache.get("live_map_id") if cache_ok else None
        live_base = cache.get("live_map_base") if cache_ok else None
        if live_mid == map_id and live_base:
            raw = None
            try:
                raw = mem.read(live_base, total * 4) if mem is not None else None
            except Exception:
                raw = None
            if raw is not None and len(raw) >= total * 4:
                live = array.array("i")
                live.frombytes(raw[:total * 4])
                selected = live
                source = "live"
            elif cache_ok:
                cache.pop("live_map_id", None)
                cache.pop("live_map_base", None)
        if source != "live" and mem is not None:
            disk_key = cache.get("disk_key") if cache_ok else None
            blocked = cache.get("scan_block_key") if cache_ok else None
            if blocked != disk_key:
                found = locate_map_in_memory(mem, disk_tiles, mdata, cache=cache)
                if found is not None:
                    live_base, live = found
                    selected = live
                    source = "live"
                    if cache_ok:
                        cache["live_map_id"] = map_id
                        cache["live_map_base"] = live_base
                        cache["live_snapshot"] = live
                        cache.pop("scan_block_key", None)
                elif cache_ok:
                    cache["scan_block_key"] = disk_key
        result["width"] = width
        result["height"] = height
        result["map_source"] = source
        result["stairs_readable"] = True
        stairs = parse_stairs(selected, width, height)
        for item in stairs:
            item.update(_relative(item["x"], item["y"], px, py))
        stairs.sort(key=lambda st: (0 if st["kind"] == "up" else 1,
                                    st["distance"], st["y"], st["x"]))
        result["stairs"] = stairs[:12]

    boss_status, boss = read_boss(
        cdata, adata, area_id, px, py, mem=mem, name_base=name_base)
    result["boss_readable"] = boss_status not in ("unreadable", "invalid")
    result["boss_status"] = boss_status
    result["boss"] = boss
    return result
