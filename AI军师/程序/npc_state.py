# -*- coding: utf-8 -*-
"""只读读取当前地图的存活人物（附近 NPC 第一版）。

数据来源（全部只读，不写游戏内存）：
* cdata：245 个角色槽 × 500 个 int。存档只保存前 57 槽，地图上的
  临时人物在 57–244 槽，所以监控线程必须读取完整数组。
* cdatan：运行时的「角色字符串指针表」每次进程启动的地址都不同（不要在
  这里写死地址），由 locate_name_table 用存档里的已知名字在可读内存中
  找到、再逐槽与存档比对验证；每个槽 10 个 4 字节指针，玩家的显示名
  在字段 1，其他槽的显示名通常字段 0。

字段常量来自参考源码 defines/mod.hsp：
  CDATA_STATE=0, CDATA_X=1, CDATA_Y=2, CDATA_RELATION=9,
  CDATA_ROLE=150, CDATA_HP=50。
只有状态 == CHAR_STATE_ALIVE(1) 的人物才当成当前可见的存活人物；
状态 3 是离图冒险者，6 是倒下的同伴，不能当作旁边的人。
"""
from __future__ import annotations

import os
import struct

MAX_CHARA_TOTAL = 245
MAX_CHARA_SAVED = 57
CHARA_STRIDE = 500
NAME_FIELDS = 10
# 附近人物的默认搜索半径（切比雪夫距离）和最多列出行数。
DEFAULT_RADIUS = 10
MAX_LISTED = 12

CDATA_STATE = 0
CDATA_X = 1
CDATA_Y = 2
CDATA_RELATION = 9
CDATA_HP = 50
CDATA_ROLE = 150
CHAR_STATE_ALIVE = 1

# 来自 defines/mod.hsp 的 ROLE_* 常量；没有把握的代号不强行起职业名。
ROLE_LABELS = {
    0: "无特定身份",
    1: "店主",
    2: "厨师",
    3: "特殊人物",
    4: "市民",
    5: "鉴定师",
    6: "镇长",
    7: "训练师",
    8: "情报人员",
    9: "酒馆老板",
    10: "竞技场管理员",
    11: "宠物竞技场管理员",
    12: "治疗师",
    13: "冒险者",
    14: "守卫",
    15: "王族",
    16: "商店保镖",
    17: "奴隶商人",
    18: "女仆",
    19: "修女",
    20: "使用者",
    21: "归乡者",
    22: "驯马师",
    23: "商队领队",
    24: "赏金猎人",
    26: "临时工",
}

# CDATA_RELATION 的取值（defines/mod.hsp: RELATION_*）。
RELATION_LABELS = {
    10: "友好（同伴）",
    0: "中立",
    -1: "不喜欢你",
    -2: "厌恶你",
    -3: "敌对",
}


def _read_cstr(mem, addr, limit=64):
    """读取角色名（GB18030，零结尾）；地址无效时安静地返回空串。"""
    if not addr or addr < 0x10000:
        return ""
    try:
        raw = mem.read(int(addr), limit)
    except Exception:
        return ""
    if not raw:
        return ""
    raw = raw.split(b"\0", 1)[0][:limit]
    try:
        text = raw.decode("gb18030")
    except UnicodeDecodeError:
        text = raw.decode("gb18030", "ignore")
    # 去掉控制字符和可能混进指针串的不可打印字符，限长以免把奇怪内存发给模型。
    text = "".join(ch for ch in text if ch.isprintable()).strip()
    text = " ".join(text.split())
    return text[:60]


def _read_name_table(mem, name_base):
    """返回 2450 个指针；失败返回 None。只读取、不修改进程内存。"""
    try:
        base = int(name_base)
        raw = mem.read(base, MAX_CHARA_TOTAL * NAME_FIELDS * 4)
        if not raw or len(raw) != MAX_CHARA_TOTAL * NAME_FIELDS * 4:
            return None
        return struct.unpack("<%dI" % (MAX_CHARA_TOTAL * NAME_FIELDS), raw)
    except Exception:
        return None


def _saved_names(save_dir):
    """可选的存档名字表（cdatan.s1，不是 gzip）。只用于校验名字指针。"""
    if not save_dir:
        return []
    try:
        raw = open(os.path.join(str(save_dir), "cdatan.s1"), "rb").read()
        return raw.decode("gb18030", "replace").splitlines()
    except Exception:
        return []


def _name_score(mem, pointers, saved):
    """粗略验证候选指针表是真正的角色名表：有名字字符串、能和存档对上。"""
    if not pointers:
        return 0
    probe = []
    # 玩家显示名在字段 1；普通角色的名字在字段 0。
    for slot in (0, 1, 2, 3, 10, 11, 30, 40, 56):
        o = slot * NAME_FIELDS
        probe.append(_read_cstr(mem, pointers[o + (1 if slot == 0 else 0)]))
    named = sum(1 for s in probe if s)
    if not named:
        return 0
    score = named * 2
    if saved and len(saved) >= MAX_CHARA_SAVED * NAME_FIELDS:
        for slot in range(1, MAX_CHARA_SAVED):
            want = saved[slot * NAME_FIELDS].strip()
            if want and _read_cstr(mem, pointers[slot * NAME_FIELDS]) == want:
                score += 10
    return score


def locate_name_table(mem, save_dir):
    """用存档里的玩家/常驻角色名字在内存中动态定位名字指针表。

    只扫描当前进程已有的可读内存，不调用 WriteProcessMemory。先找已知名字的
    字符串地址，再找指向它的 4 字节指针，最后用整张表和 cdatan.s1 比对验证。
    成功返回表基址（之后一次连接内可缓存），失败返回 None。
    """
    saved = _saved_names(save_dir)
    if len(saved) < MAX_CHARA_SAVED * NAME_FIELDS:
        return None
    # 选几个最有辨识度的已知名字。玩家显示名在字段 1，其余人物名在字段 0。
    wanted = []
    for slot in range(MAX_CHARA_SAVED):
        field = 1 if slot == 0 else 0
        value = saved[slot * NAME_FIELDS + field].strip()
        if len(value) >= 2 and "\ufffd" not in value:
            try:
                raw = value.encode("gb18030")
            except UnicodeEncodeError:
                continue
            if raw not in [x[0] for x in wanted]:
                wanted.append((raw, slot * NAME_FIELDS + field))
    wanted = sorted(wanted, key=lambda x: -len(x[0]))[:10]
    if not wanted:
        return None
    needle_map = {raw: index for raw, index in wanted}
    hits = []
    try:
        for page, data in mem.iter_readable():
            for raw, index in needle_map.items():
                p = data.find(raw)
                while p >= 0:
                    hits.append((page + p, index))
                    p = data.find(raw, p + 1)
                    if len(hits) > 300:
                        break
    except Exception:
        return None
    if not hits:
        return None
    tested = set()
    try:
        for page, data in mem.iter_readable():
            for addr, index in hits:
                pat = struct.pack("<I", addr)
                p = data.find(pat)
                while p >= 0:
                    if p % 4 == 0:
                        table_base = page + p - index * 4
                        if table_base > 0 and table_base not in tested:
                            tested.add(table_base)
                            rawtab = mem.read(table_base, MAX_CHARA_TOTAL * NAME_FIELDS * 4)
                            if rawtab and len(rawtab) == MAX_CHARA_TOTAL * NAME_FIELDS * 4:
                                ptrs = struct.unpack("<%dI" % (MAX_CHARA_TOTAL * NAME_FIELDS), rawtab)
                                if _name_score(mem, ptrs, saved) >= 20:
                                    return table_base
                    p = data.find(pat, p + 1)
    except Exception:
        return None
    return None


def role_label(code):
    code = int(code)
    if code in ROLE_LABELS:
        return ROLE_LABELS[code]
    if 1000 <= code <= 1026:
        return "店主/商店人员"
    if 2000 <= code <= 2999:
        return "访客"
    return "身份未知"


def relation_label(code):
    code = int(code)
    if code in RELATION_LABELS:
        return RELATION_LABELS[code]
    if code > 0:
        return "友好"
    if code < -3:
        return "敌对"
    return "关系不明"


def relative_text(dx, dy):
    """把相对坐标写成可读方向；y 向下为正（与游戏画面一致）。"""
    parts = []
    if dx:
        parts.append(("右" if dx > 0 else "左") + str(abs(dx)) + "格")
    if dy:
        parts.append(("下" if dy > 0 else "上") + str(abs(dy)) + "格")
    return "、".join(parts) if parts else "与你同一格"


def read_nearby(mem, cdata, gdata_base=None, save_dir=None,
                radius=DEFAULT_RADIUS, max_listed=MAX_LISTED, name_base=None):
    """从已读到的 cdata 数组生成附近人物摘要。

    返回 None 表示输入异常；否则返回可 JSON 序列化的 dict。本函数不抛
    内存访问异常给监控线程，名字读取失败时保留人物坐标与身份并把名字留空。
    """
    if cdata is None or len(cdata) < CHARA_STRIDE:
        return None
    # cdata 必须覆盖全部 245 个槽；只有前 57 槽时读不到地图临时人物。
    if len(cdata) < MAX_CHARA_TOTAL * CHARA_STRIDE:
        return {
            "available": False,
            "reason": "cdata 只有存档的 57 槽，尚未读到完整 245 槽",
            "radius": int(radius), "total": 0, "items": [],
        }
    px, py = int(cdata[CDATA_X]), int(cdata[CDATA_Y])
    try:
        saved = _saved_names(save_dir)
        if name_base is None:
            name_base = locate_name_table(mem, save_dir)
        pointers = _read_name_table(mem, name_base) if name_base else None
        name_ok = bool(pointers) and _name_score(mem, pointers, saved) > 0
    except Exception:
        pointers, name_ok = None, False
    rows = []
    for slot in range(1, MAX_CHARA_TOTAL):  # 不含玩家自己（槽 0）
        b = slot * CHARA_STRIDE
        try:
            if int(cdata[b + CDATA_STATE]) != CHAR_STATE_ALIVE:
                continue
            x, y = int(cdata[b + CDATA_X]), int(cdata[b + CDATA_Y])
            # 有些槽位存活但我们没读到有效坐标（例如特殊/剧情人物）。
            if x <= 0 and y <= 0:
                continue
            dx, dy = x - px, y - py
            dist = max(abs(dx), abs(dy))
            if dist > int(radius):
                continue
            name = ""
            if name_ok and pointers:
                o = slot * NAME_FIELDS
                name = (_read_cstr(mem, pointers[o]) or
                        _read_cstr(mem, pointers[o + 1]))
            role = int(cdata[b + CDATA_ROLE])
            rel = int(cdata[b + CDATA_RELATION])
            rows.append({
                "slot": slot, "name": name or "（名字未读到）",
                "role": role_label(role), "role_code": role,
                "relation": relation_label(rel), "relation_code": rel,
                "x": x, "y": y, "dx": dx, "dy": dy, "distance": dist,
                "direction": relative_text(dx, dy),
            })
        except Exception:
            continue
    rows.sort(key=lambda r: (r["distance"], r["slot"]))
    total = len(rows)
    shown = rows[:max(1, int(max_listed))]
    return {
        "available": True, "names_available": bool(name_ok),
        "radius": int(radius), "total": total, "items": shown,
        "truncated": total > len(shown),
        "nearby_radius_note": "距离按切比雪夫（斜向1步算1格），只列当前存活且坐标有效的同图人物",
    }


def ai_brief(npc_data, fallback="本次尚未读到附近人物数据。", max_lines=MAX_LISTED):
    """供 engine.state_brief 使用的系统提示词段落；不会虚构任何人。"""
    out = ["【附近人物｜内存只读｜当前地图】"]
    if not isinstance(npc_data, dict) or not npc_data.get("available"):
        out.append(fallback)
        return "\n".join(out)
    items = npc_data.get("items") or []
    if not items:
        out.append(f"附近 {npc_data.get('radius', DEFAULT_RADIUS)} 格内没有读到其他存活人物。")
        return "\n".join(out)
    out.append("只列出当前地图中存活(state=1)且坐标有效的人物；他们是场景里的附近人物，不等于你可以操纵、召唤或攻击的对象。"
               "对话只有在此前 OCR 读到对白时才证明发生过。距离按斜向一步算1格，由近到远：")
    for row in items[:max_lines]:
        out.append(
            f"- {row.get('name', '（名字未读到）')}｜身份：{row.get('role', '身份未知')}"
            f"｜态度：{row.get('relation', '关系不明')}｜距你{row.get('distance', '?')}格"
            f"（{row.get('direction', '相对位置不明')}；x={row.get('x')}, y={row.get('y')}）"
        )
    total = int(npc_data.get("total") or len(items))
    if total > len(items):
        out.append(f"（附近共 {total} 位，按距离只列出最近的 {len(items)} 位。）")
    return "\n".join(out)


__all__ = ["read_nearby", "locate_name_table", "ai_brief", "role_label",
           "relation_label", "relative_text"]
