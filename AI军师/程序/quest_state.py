"""待交付委托：从活内存里的 qdata 查“目标已完成、还没去交”的委托人。

只读，不操作游戏。qdata 是 500 条 × 20 个 32 位整数的定长数组
（ElonaPlus 2.05 源码 defines/mod.hsp）。本模块只关心状态 3（SUCCESS），
这时 qdata 仍保留任务与委托人槽号；去交付后游戏会清掉这条记录。
"""

import array
import os
import time

import elona_state as es
import npc_state as npcs


QDATA_SLOTS = 500
QDATA_STRIDE = 20
QDATA_BYTES = QDATA_SLOTS * QDATA_STRIDE * 4
STATUS_SUCCESS = 3
CHAR_STATE_ALIVE = 1

OFF_CLIENT = 0
OFF_MAP = 1
OFF_EXIST = 3
OFF_STATUS = 8
OFF_TYPE = 14


def _saved_qname(save_dir):
    """存档里的 qname.s1 是每行一个委托人的名字（不是定长二进制）。"""
    if not save_dir:
        return []
    try:
        with open(os.path.join(str(save_dir), "qname.s1"), "rb") as f:
            raw = f.read()
        return raw.decode("gb18030", "replace").splitlines()
    except Exception:
        return []


def locate_qdata(mem, save_dir=None):
    """用当前存档的完整 qdata 在游戏进程里找它的活内存地址。

    找不到、读不到就返回 None，不抛异常。找到的地址只在本次连接里缓存。
    """
    if mem is None:
        return None
    try:
        saved = es.load_save_ints("qdata", save_dir)
    except Exception:
        return None
    if len(saved) < QDATA_SLOTS * QDATA_STRIDE:
        return None
    raw = saved.tobytes()
    if len(raw) != QDATA_BYTES or not any(raw):
        return None
    try:
        for page_base, data in mem.iter_readable():
            if len(data) < QDATA_BYTES:
                continue
            start = 0
            while True:
                p = data.find(raw, start)
                if p < 0:
                    break
                addr = int(page_base) + p
                if addr % 4 == 0:
                    return addr
                start = p + 1
    except Exception:
        return None
    return None


def read_turnin_quests(mem, base, cdata, save_dir=None, area_id=None,
                       map_level=None, name_base=None):
    """返回当前待交付（status=3）的委托列表；读不到返回 None。

    - 名字优先用活名字表；读不到再用存档 qname.s1。
    - 只有同地图、在切比雪夫半径之外不影响这里给出的相对坐标；
      HUD 自己按它当前显示的半径画雷达点。
    - 跨地图时不返回坐标/方向，避免把另一张图上的旧坐标当成本图位置。
    """
    if mem is None or not base or cdata is None or len(cdata) < npcs.CHARA_STRIDE:
        return None
    try:
        raw = mem.read(int(base), QDATA_BYTES)
    except Exception:
        raw = None
    if raw is None or len(raw) != QDATA_BYTES:
        return None
    q = array.array("i")
    q.frombytes(raw)
    px, py = int(cdata[1]), int(cdata[2])
    saved_names = _saved_qname(save_dir)
    pointers = None
    if name_base:
        try:
            pointers = npcs._read_name_table(mem, name_base)
        except Exception:
            pointers = None
    try:
        cur_area = int(area_id) if area_id is not None else None
    except (TypeError, ValueError):
        cur_area = None
    rows = []
    for idx in range(QDATA_SLOTS):
        o = idx * QDATA_STRIDE
        try:
            if int(q[o + OFF_STATUS]) != STATUS_SUCCESS:
                continue
            slot = int(q[o + OFF_CLIENT])
            if slot < 1 or slot >= npcs.MAX_CHARA_TOTAL:
                continue
            map_id = int(q[o + OFF_MAP])
            b = slot * npcs.CHARA_STRIDE
            state = int(cdata[b + 0])
            cx, cy = int(cdata[b + 1]), int(cdata[b + 2])
        except (IndexError, TypeError, ValueError):
            continue
        name = ""
        if pointers and slot * npcs.NAME_FIELDS + 1 < len(pointers):
            try:
                p = slot * npcs.NAME_FIELDS
                name = (npcs._read_cstr(mem, pointers[p]) or
                        npcs._read_cstr(mem, pointers[p + 1]))
            except Exception:
                name = ""
        if not name and idx < len(saved_names):
            # qname 与 qdata 同下标（任务槽），不是委托人的角色槽。
            name = saved_names[idx].strip()
        same_map = (cur_area is not None and map_id == cur_area)
        has_place = bool(same_map and state == CHAR_STATE_ALIVE
                         and (cx > 0 or cy > 0))
        item = {
            "quest_slot": idx,
            "client_slot": slot,
            "name": name or "（委托人名字未读到）",
            "quest_type": int(q[o + OFF_EXIST]),
            "subtype": int(q[o + OFF_TYPE]),
            "map_id": map_id,
            "map_name": es.AREA_NAMES.get(map_id, f"地区{map_id}"),
            "same_map": bool(same_map),
            "has_position": has_place,
        }
        if has_place:
            dx, dy = cx - px, cy - py
            item.update({
                "x": cx, "y": cy, "dx": dx, "dy": dy,
                "distance": max(abs(dx), abs(dy)),
                "direction": npcs.relative_text(dx, dy),
            })
        else:
            item.update({
                "x": None, "y": None, "dx": None, "dy": None,
                "distance": None, "direction": "",
            })
        rows.append(item)
    rows.sort(key=lambda r: (
        0 if r.get("has_position") else 1,
        0 if r.get("same_map") else 1,
        r.get("distance") if r.get("distance") is not None else 9999,
        r["name"],
    ))
    return {
        "available": True,
        "total": len(rows),
        "items": rows,
        "read_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }


__all__ = ["locate_qdata", "read_turnin_quests"]
