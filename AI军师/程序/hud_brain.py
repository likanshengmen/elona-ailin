# -*- coding: utf-8 -*-
"""艾琳旅途 HUD 的「即时建议」提示词与离线兜底。

模型只拿到已经压过的小快照；没有本地地形格、敌人意图、宝箱数据就不让它猜。
实际请求在 HUD 的后台线程里调用 ai_backend.ask，失败时回退到本地规则文案。
"""
from __future__ import annotations

import json
import re

from hud_state import build_snapshot, load_rules


HUD_SYSTEM_PROMPT = """你是艾琳，旅人的桌面军师，正在看一块只读的旅途 HUD。
请用简体中文给一句到两句、合计不超过70个汉字的即时建议。
只能依据下面提供的数据；没有提供的脚下地形、宝箱、敌人意图、抗性、未列出的物品用途不要编造。
“附近最近的人”以“是否敌人”为准：只有 true 才是真正的敌人，才可以说“敌人/敌对/威胁”；false 的人即使“关系”是不喜欢你、厌恶你或冷淡，也不是敌人，不要叫敌人，也不要建议主动攻击或优先处理。
“地面重要物品”是雷达读到的地上未拾取物，不是行囊里的东西；可以提醒旅人绕路查看，
但不要说已经拾取或持有。物品名称按雷达标注称呼即可，不必猜它的具体用途。
不要用 Markdown、列表、颜文字或引号。开头不要叫「主人」，不要复述整张面板。
优先级：体力告急先提醒脱离危险/恢复；有触发事件先点它；否则只说当前最有用的一件事。"""


def _event_view(event):
    if not isinstance(event, dict):
        return None
    return {
        "类别": str(event.get("cue") or ""),
        "标题": str(event.get("title") or ""),
        "内容": str(event.get("detail") or ""),
    }


def prompt_state(st, event=None, rules=None):
    """送给模型的最小快照；坐标和姓名来自只读内存。"""
    rules = rules or load_rules()
    snap = build_snapshot(st, rules)
    nearby = [
        {
            "称呼": it["name"], "身份": it["short_role"], "关系": it["relation"],
            "是否敌人": it["style"] == "hostile",
            "关系分类": {
                "hostile": "敌对（真正敌人）",
                "unfriendly": "态度冷淡，但不是敌人",
                "companion": "同伴，不是敌人",
            }.get(it["style"], "中立，不是敌人"),
            "方向": it["direction"], "距离": it["distance"],
        }
        for it in snap["nearby"][:7]
    ]
    return {
        "当前地点": f'{snap["area"]} · 第{snap["level"]}层',
        "坐标": [snap["x"], snap["y"]],
        "体力": f'{snap["hp"]}/{snap["max_hp"]}',
        "魔力": f'{snap["mp"]}/{snap["max_mp"]}',
        "精力": f'{snap["sp"]}/{snap["max_sp"]}',
        "日期": snap["date"], "时间": snap["clock"],
        "附近最近的人": nearby,
        "行囊亮点（规则筛选）": [
            {"名称": it["name"], "数量": it["count"], "标签": it["label"]}
            for it in snap["rare_picks"]
        ],
        "地面重要物品（只读，尚未拾取；按重要度排序）": [
            {"名称": it["name"], "数量": it["count"], "标签": it["label"],
             "方向": it["direction"], "距离格": it["distance"],
             "在雷达内": it["on_radar"], "未鉴定": it["unidentified"]}
            for it in (snap.get("ground_valuables") or [])[:8]
        ],
        "触发事件": _event_view(event) or "无（这是打开 HUD 后或手动刷新时的主动观察）",
    }


def build_messages(st, event=None, rules=None):
    payload = json.dumps(prompt_state(st, event, rules), ensure_ascii=False, indent=1)
    return [
        {"role": "system", "content": HUD_SYSTEM_PROMPT},
        {"role": "user", "content": "旅途 HUD 小快照：\n" + payload + "\n请给艾琳此刻的一句提示。"},
    ]


def clean_answer(text, limit=125):
    t = str(text or "").strip()
    t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    t = re.sub(r"^(?:建议|提示|艾琳|回答)\s*[：:]\s*", "", t)
    t = t.strip(" \t\r\n\"'“”‘’「」『』")
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > limit:
        cut = t[: limit - 1]
        # 尽量在最近的句号/问号/感叹号处截断，读起来像一句完整的话。
        pos = max(cut.rfind("。"), cut.rfind("！"), cut.rfind("？"), cut.rfind("."))
        if pos >= limit * 0.55:
            t = cut[: pos + 1]
        else:
            t = cut.rstrip("，、；：,;: ") + "…"
    return t


def fallback_hint(st, event=None, rules=None):
    """模型失败/禁用时的本地短句，仍然只复述读到的数据。"""
    rules = rules or load_rules()
    # 主窗口传原始 state；也有调用方只拿着已经 build_snapshot 的小快照。
    if isinstance(st, dict) and "nearby_npcs" not in st and isinstance(st.get("nearby"), list) and "hp" in st:
        snap = st
    else:
        snap = build_snapshot(st, rules)
    hp_ratio = (snap["hp"] / snap["max_hp"]) if snap["max_hp"] else 1.0
    cue = event.get("cue") if isinstance(event, dict) else None
    detail = str(event.get("detail") or "") if isinstance(event, dict) else ""
    if cue == "danger" or hp_ratio <= float(rules.get("critical_hp_ratio", 0.30)):
        return f"体力只剩 {snap['hp']}/{snap['max_hp']}。先脱离危险或补血，别硬撑。"
    if cue in ("rare", "loot"):
        return f"行囊刚有变化：{detail}。先确认用途，再决定何时用。"
    grounds = [x for x in (snap.get("ground_valuables") or []) if x.get("on_radar")]
    if cue == "area":
        text = f"到了{snap['area']}第{snap['level']}层，先看周围与补给；不熟的地方别乱走。"
        if grounds:
            top = grounds[0]
            text += f"雷达内地面有{top['name']}（{top['direction']}）。"
        return text
    picks = snap.get("rare_picks") or []
    nearest = snap.get("nearby") or []
    bits = []
    if grounds:
        top = grounds[0]
        bits.append(f"雷达内地面有{top['name']}×{top['count']}（{top['direction']}）")
    if picks:
        top = picks[0]
        bits.append(f"行囊亮点有{top['name']}×{top['count']}")
    if nearest:
        who = nearest[0]
        bits.append(f"附近最近的是{who['name']}（{who['short_role']}，{who['direction']}）")
    if bits:
        return "；".join(bits) + "。先按自己的节奏行动。"
    return f"现在在{snap['area']}，体力 {snap['hp']}/{snap['max_hp']}；先观察周围再走。"
