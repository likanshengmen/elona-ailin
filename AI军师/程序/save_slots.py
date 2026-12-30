# -*- coding: utf-8 -*-
"""存档槽识别与每个角色存档独立的数据目录。

- 游戏存档本体：<游戏目录>/save/sav_xxx/ (cdata.s1、gdata.s1... 只读，绝不改)
- 艾琳的每存档数据：AI军师/数据/记忆/sav_xxx/ (memories.json、personality.json)
- 随存档镜像：<游戏目录>/save/sav_xxx/艾琳记忆.json (仅新增独立文件，不覆盖原名)
"""
from __future__ import annotations

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GAME_DIR = ROOT.parent
SAVE_ROOT = GAME_DIR / "save"
MEMORY_ROOT = ROOT / "数据" / "记忆"
LEGACY_MEMORY_DIR = ROOT / "数据" / "memory"
MIRROR_NAME = "艾琳记忆.json"


def valid_save_dirs():
    """所有含核心 .s1 文件的存档目录。返回 Path 列表（按目录名）。"""
    out = []
    try:
        for p in SAVE_ROOT.iterdir():
            if not p.is_dir():
                continue
            if (p / "cdata.s1").is_file() and (p / "gdata.s1").is_file():
                out.append(p)
    except OSError:
        pass
    return sorted(out, key=lambda x: x.name.lower())


def slot_name(slot) -> str:
    """把存档名限制为单层安全目录名；不合法返回空串。"""
    name = str(slot or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name:
        return ""
    if not re.fullmatch(r"[\w.\-]+", name, flags=re.UNICODE):
        return ""
    return name


def save_dir_for(slot):
    s = slot_name(slot)
    return SAVE_ROOT / s if s else None


def memory_dir_for(slot):
    s = slot_name(slot)
    return MEMORY_ROOT / s if s else None


def mirror_path_for(slot):
    d = save_dir_for(slot)
    return d / MIRROR_NAME if d else None
