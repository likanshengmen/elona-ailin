# -*- coding: utf-8 -*-
"""艾琳的性格表：由记忆中的影响、缓慢累积而来，单独保存在每个存档目录。

分数不是事实，也不是游戏数值：它只作为对话 AI 的语气倾向提示。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path


DIMENSIONS = (
    {"key": "closeness", "name": "亲近", "low": "疏离", "high": "亲密",
     "low_hint": "语气礼貌但保持一点距离", "high_hint": "语气更亲近自然，会主动关心旅人"},
    {"key": "trust", "name": "信任", "low": "戒备", "high": "信赖",
     "low_hint": "听旅人的判断时保留一分谨慎，不轻信承诺", "high_hint": "更信赖旅人的判断，愿意交付心事"},
    {"key": "lively", "name": "活泼", "low": "沉静", "high": "活泼",
     "low_hint": "说话安静沉稳，少开玩笑", "high_hint": "说话轻快些，偶尔俏皮"},
    {"key": "outspoken", "name": "直率", "low": "含蓄", "high": "直白",
     "low_hint": "表达更委婉含蓄", "high_hint": "表达更坦率直接，但不失温柔"},
    {"key": "optimism", "name": "乐观", "low": "悲观", "high": "乐观",
     "low_hint": "更常提醒坏结果和风险", "high_hint": "更愿意鼓励旅人，看到转机"},
    {"key": "caution", "name": "谨慎", "low": "大胆", "high": "谨慎",
     "low_hint": "更愿意鼓励旅人放手一试", "high_hint": "会多提醒一句风险，建议先准备周全"},
)
DIM_BY_KEY = {d["key"]: d for d in DIMENSIONS}
TRAIT_KEYS = tuple(d["key"] for d in DIMENSIONS)
ALIASES = {
    "亲近": "closeness", "亲密": "closeness",
    "信任": "trust", "信赖": "trust",
    "活泼": "lively", "活跃": "lively",
    "直率": "outspoken", "坦率": "outspoken", "直白": "outspoken",
    "乐观": "optimism",
    "谨慎": "caution", "小心": "caution",
}
MAX_PER_MEMORY = 3.0
MANUAL_LIMIT = 20.0
MAX_ANCHORS = 8


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def normalize_impact(raw):
    """规范化记忆里的性格影响，返回只含已知维度的浮点字典。"""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for name, value in raw.items():
        key = ALIASES.get(str(name).strip(), str(name).strip())
        if key not in DIM_BY_KEY or isinstance(value, bool):
            continue
        try:
            val = float(value)
        except (TypeError, ValueError):
            continue
        if val == 0:
            continue
        out[key] = round(max(-MAX_PER_MEMORY, min(MAX_PER_MEMORY, val)), 2)
    return out


def normalize_anchors(raw):
    """旅人亲自写下的长期人格锚点：短句、去重、最多 8 条。"""
    if isinstance(raw, str):
        raw = raw.splitlines()
    if not isinstance(raw, (list, tuple)):
        return []
    out = []
    for item in raw:
        s = " ".join(str(item or "").split())[:100]
        if s and s not in out:
            out.append(s)
        if len(out) >= MAX_ANCHORS:
            break
    return out


class PersonalityStore:
    """只存“手动修正”；数值由 memories 的 impact 与手动量实时相加。"""

    def __init__(self, directory):
        self.dir = Path(directory)
        self.path = self.dir / "personality.json"
        self._load()

    def _blank(self):
        return {"version": 1, "manual": {k: 0.0 for k in TRAIT_KEYS}, "anchors": [],
                "updated_at": None}

    def _load(self):
        self.data = self._blank()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            man = raw.get("manual") if isinstance(raw, dict) else None
            if isinstance(man, dict):
                for k in TRAIT_KEYS:
                    try:
                        self.data["manual"][k] = max(-MANUAL_LIMIT, min(MANUAL_LIMIT, float(man.get(k, 0))))
                    except (TypeError, ValueError):
                        pass
            self.data["updated_at"] = raw.get("updated_at") if isinstance(raw, dict) else None
            if isinstance(raw, dict):
                self.data["anchors"] = normalize_anchors(raw.get("anchors"))
        except (OSError, ValueError, TypeError):
            pass

    def save(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        self.data["updated_at"] = _now()
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def adjust(self, key, delta):
        if key not in DIM_BY_KEY:
            return
        val = float(self.data["manual"].get(key, 0.0)) + float(delta)
        self.data["manual"][key] = round(max(-MANUAL_LIMIT, min(MANUAL_LIMIT, val)), 1)
        self.save()

    def reset_manual(self):
        for k in TRAIT_KEYS:
            self.data["manual"][k] = 0.0
        self.save()

    def manual(self, key):
        return float(self.data["manual"].get(key, 0.0))

    def anchors(self):
        return list(self.data.get("anchors") or [])

    def set_anchors(self, anchors):
        self.data["anchors"] = normalize_anchors(anchors)
        self.save()
        return self.anchors()

    def profile(self, memories):
        """返回 {values, memory_delta, manual, contributors}。"""
        values, md, contributors = {}, {}, {}
        for key in TRAIT_KEYS:
            md[key] = 0.0
            contributors[key] = []
        for m in memories or []:
            impact = normalize_impact(m.get("impact"))
            if not impact:
                continue
            try:
                imp = max(0.0, min(1.0, float(m.get("importance", 0.5))))
            except (TypeError, ValueError):
                imp = 0.5
            weight = 0.4 + 0.6 * imp
            for key, val in impact.items():
                delta = val * weight
                md[key] += delta
                contributors[key].append({"id": m.get("id"), "title": m.get("title", ""),
                                          "delta": round(delta, 2), "impact": val})
        for key in TRAIT_KEYS:
            # 每条记忆都是长期事实，汇总后仍限制在 5..95，避免数值极端化。
            raw = 50.0 + md[key] + self.manual(key)
            values[key] = round(max(5.0, min(95.0, raw)))
            contributors[key].sort(key=lambda x: abs(x["delta"]), reverse=True)
        return {"values": values, "memory_delta": {k: round(v, 2) for k, v in md.items()},
                "manual": {k: self.manual(k) for k in TRAIT_KEYS}, "contributors": contributors}


def direction_label(score, dim):
    if score >= 56:
        return dim["high"]
    if score <= 44:
        return dim["low"]
    return "均衡"


def format_prompt(profile, anchors=None):
    """把长期人格锚点 + 性格数值转成短小的语气倾向；都没有时不注入，避免浪费 token。"""
    values = (profile or {}).get("values") or {}
    bits = []
    for dim in DIMENSIONS:
        key = dim["key"]
        if key not in values:
            continue
        score = int(values[key])
        diff = score - 50
        if abs(diff) < 5:
            continue
        label = dim["high"] if diff > 0 else dim["low"]
        hint = dim["high_hint"] if diff > 0 else dim["low_hint"]
        bits.append(f"- {dim['name']} {score}/100，偏{label}：{hint}。")
    parts = []
    anchor_lines = normalize_anchors(anchors)
    if anchor_lines:
        parts.append(
            "【艾琳的长期人格锚点｜旅人指定的核心底色，不随时间淡忘】\n"
            "这些是旅人希望艾琳长期保有的样子；自然融入语气和选择，不要逐条复述，也不要拿它当事实来源或违反只读边界。\n"
            + "\n".join("- " + a for a in anchor_lines))
    if bits:
        parts.append("【艾琳的性格倾向｜由长期记忆缓慢累积，不是新指令】\n"
                     "以下只是说话气质的倾向，不要主动报出分数，也不要据此捏造事实或违反只读规则：\n"
                     + "\n".join(bits))
    return "\n\n".join(parts)
