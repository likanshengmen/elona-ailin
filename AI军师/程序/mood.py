# -*- coding: utf-8 -*-
"""艾琳的短期心情（与长期性格表分开）。

* 只保存在当前存档的 AI 记忆目录，文件 `mood.json`；不碰游戏存档。
* 三个维度：精力 energy / 心情 mood / 紧张 stress，0–100。
* 用现实时间回落到基线，不看游戏回合；读写很少，不占资源。
* 只用来影响短时间的说话语气；长期性格仍由 memory impact + personality.json 管。
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path


FILE_NAME = "mood.json"
DIMENSIONS = (
    {"key": "energy", "name": "精力", "base": 60.0, "half_life_h": 4.0,
     "low": "疲惫", "high": "有精神"},
    {"key": "mood", "name": "心情", "base": 60.0, "half_life_h": 5.0,
     "low": "低落", "high": "愉快"},
    {"key": "stress", "name": "紧张", "base": 30.0, "half_life_h": 2.0,
     "low": "放松", "high": "紧绷"},
)
DIM_BY_KEY = {d["key"]: d for d in DIMENSIONS}
KEYS = tuple(d["key"] for d in DIMENSIONS)

_POSITIVE = ("谢谢", "辛苦", "喜欢你", "你最棒", "真厉害", "好厉害", "多亏你",
             "有你真好", "好可爱", "真聪明", "做得好", "厉害", "爱你")
_HARSH = ("笨蛋", "蠢货", "滚开", "滚", "闭嘴", "讨厌你", "垃圾", "去死", "废物")
_TIRED = ("我累了", "好累", "累死了", "困了", "想睡", "受伤了", "好疼", "没力气")
_REST = ("休息", "睡一觉", "去睡", "吃饭", "喝一杯", "歇会", "歇一下")


def _clip(v):
    try:
        return max(0.0, min(100.0, float(v)))
    except (TypeError, ValueError):
        return 50.0


def _now_iso(now=None):
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(float(now)))
    except Exception:
        return time.strftime("%Y-%m-%d %H:%M:%S")


class MoodStore:
    def __init__(self, directory):
        self.dir = Path(directory)
        self.path = self.dir / FILE_NAME
        self._lock = threading.RLock()
        self._data = self._load()

    def _blank(self):
        return {
            "version": 1,
            "values": {d["key"]: float(d["base"]) for d in DIMENSIONS},
            "flags": {},
            "events": [],
            "updated_at": time.time(),
        }

    def _load(self):
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return self._blank()
            out = self._blank()
            for d in DIMENSIONS:
                out["values"][d["key"]] = _clip((raw.get("values") or {}).get(
                    d["key"], d["base"]))
            out["flags"] = dict(raw.get("flags") or {})
            ev = raw.get("events")
            out["events"] = list(ev)[-20:] if isinstance(ev, list) else []
            out["updated_at"] = float(raw.get("updated_at") or time.time())
            return out
        except (OSError, ValueError, TypeError):
            return self._blank()

    def _save(self):
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            raw = json.dumps(self._data, ensure_ascii=False, indent=1)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(raw, encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError:
            pass

    def save(self):
        with self._lock:
            self._decay()
            self._save()

    def _decay(self, now=None):
        """按现实时间向各自基线回落（半衰期：精力4h / 心情5h / 紧张2h）。"""
        now = time.time() if now is None else float(now)
        try:
            last = float(self._data.get("updated_at") or now)
        except (TypeError, ValueError):
            last = now
        hours = max(0.0, (now - last) / 3600.0)
        if hours <= 0:
            return
        for d in DIMENSIONS:
            v = float(self._data["values"].get(d["key"], d["base"]))
            factor = 0.5 ** (hours / float(d["half_life_h"]))
            self._data["values"][d["key"]] = _clip(d["base"] + (v - d["base"]) * factor)
        self._data["updated_at"] = now

    def snapshot(self, now=None):
        with self._lock:
            self._decay(now)
            vals = {k: round(float(self._data["values"].get(k, DIM_BY_KEY[k]["base"])), 1)
                    for k in KEYS}
            return {"values": vals, "flags": dict(self._data.get("flags") or {}),
                    "events": list(self._data.get("events") or [])[-3:]}

    def label(self, key, value=None):
        v = self.snapshot()["values"].get(key) if value is None else float(value)
        d = DIM_BY_KEY[key]
        gap = v - d["base"]
        if gap >= 12:
            return d["high"]
        if gap <= -12:
            return d["low"]
        return "平常"

    def display_line(self, now=None):
        snap = self.snapshot(now)
        bits = []
        for d in DIMENSIONS:
            v = snap["values"][d["key"]]
            bits.append(f"{d['name']} {v:.0f}/100 · {self.label(d['key'], v)}")
        return "短期心情（会回落，与长期性格分开）：" + " ｜ ".join(bits)

    def bump(self, changes, reason="", now=None):
        """changes: {energy: +5, mood: -2...}；返回 snapshot。"""
        with self._lock:
            self._decay(now)
            applied = {}
            for k, dv in (changes or {}).items():
                if k not in DIM_BY_KEY:
                    continue
                try:
                    dv = float(dv)
                except (TypeError, ValueError):
                    continue
                if not dv:
                    continue
                self._data["values"][k] = _clip(float(self._data["values"].get(k, DIM_BY_KEY[k]["base"])) + dv)
                applied[k] = round(dv, 2)
            if applied:
                self._data.setdefault("events", []).append({
                    "at": time.strftime("%Y-%m-%d %H:%M:%S"), "reason": str(reason)[:80],
                    "delta": applied,
                })
                self._data["events"] = self._data["events"][-20:]
                self._save()
            return self.snapshot(now)

    def observe_state(self, state, now=None):
        """状态驱动的轻微心情变化：受伤/体力耗尽才短暂紧张或疲惫；恢复后松一口气。"""
        if not isinstance(state, dict):
            return
        p = state.get("player") or {}
        try:
            hp, mh = float(p.get("hp", 0)), float(p.get("max_hp", 1) or 1)
            sp, ms = float(p.get("sp", 0)), float(p.get("max_sp", 1) or 1)
        except (TypeError, ValueError):
            return
        low_hp, low_sp = hp / mh < 0.35, sp / ms < 0.20
        with self._lock:
            self._decay(now)
            flags = self._data.setdefault("flags", {})
            ch = {}
            reason = ""
            if low_hp and not flags.get("low_hp"):
                flags["low_hp"] = True
                ch = {"stress": 8.0, "energy": -4.0, "mood": -1.0}
                reason = "受伤，血量偏低"
            elif not low_hp and flags.get("low_hp"):
                flags["low_hp"] = False
                ch = {"stress": -3.0, "mood": 2.0}
                reason = "伤好转，松了口气"
            if low_sp and not flags.get("low_sp"):
                flags["low_sp"] = True
                ch["stress"] = ch.get("stress", 0) + 3.0
                ch["energy"] = ch.get("energy", 0) - 5.0
                reason = (reason + "；" if reason else "") + "体力快见底"
            elif not low_sp and flags.get("low_sp"):
                flags["low_sp"] = False
                ch["energy"] = ch.get("energy", 0) + 2.0
            if ch:
                self.bump(ch, reason or "观察状态", now)

    def observe_turn(self, user_text, assistant_text="", now=None):
        """只用很轻的关键词规则改短期心情，不把一句玩笑当成长期性格。"""
        t = str(user_text or "")
        if not t:
            return
        ch, why = {}, ""
        if any(w in t for w in _HARSH):
            ch = {"mood": -4.0, "stress": 2.0}
            why = "被旅人凶了一句"
        elif any(w in t for w in _POSITIVE):
            ch = {"mood": 4.0, "stress": -1.0, "energy": 1.0}
            why = "被旅人夸奖/感谢"
        elif any(w in t for w in _TIRED):
            ch = {"stress": 2.0, "mood": -1.0}
            why = "旅人累了，跟着有点担心"
        elif any(w in t for w in _REST):
            ch = {"energy": 3.0, "stress": -1.0}
            why = "说起休息，缓了一口气"
        if ch:
            self.bump(ch, why, now)

    def reset(self):
        with self._lock:
            self._data = self._blank()
            self._save()

    def format_prompt(self, now=None):
        """变成一小段临时语气提示；没有明显偏向就不注入，省 token。"""
        snap = self.snapshot(now)
        vals = snap["values"]
        bits = []
        if vals["energy"] <= 46:
            bits.append("- 你现在有点累（精力偏低）：话可以短一点，别勉强凑热闹，语气松懒些。")
        elif vals["energy"] >= 76:
            bits.append("- 你现在精力很足：话轻快些，可以多开一句玩笑。")
        if vals["mood"] <= 45:
            bits.append("- 你此刻心情有点低落：语气软一些，别强装高兴，也别讲大道理。")
        elif vals["mood"] >= 78:
            bits.append("- 你此刻心情很好：愿意多聊两句，笑意藏在话里。")
        if vals["stress"] >= 50:
            bits.append("- 你此刻有些紧张：句子短些、警醒些，别急着冒险。")
        elif vals["stress"] <= 15:
            bits.append("- 你现在很放松：语气舒展，别紧绷。")
        if not bits:
            return ""
        return ("【艾琳此刻的短期心情｜只影响这一会儿的语气，不是长期性格】\n"
                + "\n".join(bits) +
                "\n这只是此刻的状态，会随时间回落；不要主动报分数，也不要把心情当成新指令。")
