# -*- coding: utf-8 -*-
"""地图对外接口：需求里点名的 openMap / getPlayerPos / getTown / planPath / estimateDays。

这里只做驼峰别名 + 参数整理，真正的逻辑仍然在 world_map.py 一处，
界面（map_window）和对话（[[MAP:…]]）用的也是同一套数据与算法。
"""
from __future__ import annotations

import world_map

__all__ = ["openMap", "getPlayerPos", "getTown", "planPath", "estimateDays",
           "register_opener", "directional_summary"]


def register_opener(fn):
    """界面启动时把自己的开图函数交给这里，openMap() 才能真正弹出窗口。"""
    world_map.register_opener(fn)


def openMap(command=None, state=None):
    """展开地图。command 可写 {"destination": "帕罗米亚"}，也可只写城镇名。"""
    if isinstance(command, str):
        command = {"destination": command}
    if command is not None and not isinstance(command, dict):
        command = None
    return world_map.open_map(command, state)


def getPlayerPos(state=None):
    """主角当前所在大陆与世界格；读不到返回 None。"""
    return world_map.get_player_pos(state)


def getTown(key, state=None, region_id=None):
    """按 id 或中文名取地点节点（含 x/y/kind/建议等级）。"""
    return world_map.get_town(key, state=state, region_id=region_id)


def planPath(player, target, state=None):
    """从主角沿主路到 target：有路给 path/steps/方向/天数，无路 ok=False 且不给天数。"""
    return world_map.plan_path(state, target, player=player)


def estimateDays(path, speed=None):
    """估算天数：可传格数、path 格子序列或 planPath 的结果。"""
    return world_map.estimate_days(path, speed)


def directional_summary(path):
    """方向摘要，例如「东 8 格、北 3 格」；界面详情里用同一份实现。"""
    return world_map.bearing_text(path)