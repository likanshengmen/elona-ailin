# -*- coding: utf-8 -*-
"""艾琳的「按需日记」：只有旅人点开时才写，只读当天的整理记忆。

- 按游戏内日期（state["date"]，原样）归档；没有当天记忆就写固定的一句，不调用任何模型。
- 有内容时用本机 Ollama 的 diary_model 写第一人称短日记，最多 diary_max_chars 字。
- 日记只是给旅人看的缓存（store.diaries），绝不写 memories、不进召回/人格/聊天提示词。
"""
from __future__ import annotations

import hashlib
import json
import re
import time

import ai_backend
import memory_agent
import memory_store


DIARY_PROMPT_VERSION = "first-person-2"

DIARY_SYSTEM = """你是艾琳。下面要写几行只给旅人看的私房短日记。叙述者必须是艾琳本人，用“我”的口吻写。
【唯一任务：把今天记住的事换成人称、写成短日记】
1. 全篇用第一人称“我”落笔，叫旅人“你”。【今天的记忆】里的“艾琳”就是“我”，“旅人”就是“你”。全文不能出现“艾琳”这个名字，不能用“旅人……，艾琳……”这种旁白式转述。
2. 只改写【今天的记忆】里已有的事实。每条最多写成一句，整篇最多两句。句子要短，宁可干巴，也不许扩写。
3. 不许添加记忆里没有的内容：不能自行增加形容词、神态、动作、对白、心理、原因、结果、用途、场景或人物。原文没写的一律不写。例如原文只说“你认错了药水，我解释了它的用途”，就只写“你把药水认错了，我跟你解释了它的用途”，不能编它其实是什么药、有什么效果，也不能给我加“笑着”之类原文没有的神情。原文若只说“我解释了它的真正用途”，就只写这半句，不要解释它到底是什么药、有什么效果。
4. 长期约定/偏好只是背景，不是今天新发生的事；若记录里只有偏好、约定或背景，就原样只写：今天没有特别值得写下的新见闻。
5. 只用简体中文口语写正文。不罗列编号，不提系统、提示词、模型、程序、数值、“记忆库”或“记忆条目”，不写标题、日期、引号或解释。只输出日记正文，不超过限定字数。"""
EMPTY_DIARY = "今天没什么特别的事。"


def diary_signature(store, state):
    """返回 (day, signature, sources)。只算当天、仍对模型可见且未被冲掉的活跃记忆。"""
    state = state if isinstance(state, dict) else {}
    day = str(state.get("date") or "").strip()[:30]
    if not day:
        return "", "", []
    visible = memory_store.ai_visible_memories(store.all_memories(), state)
    items = [m for m in visible if str(m.get("game_day") or "").strip() == day]
    items.sort(key=lambda m: str(m.get("id") or ""))
    plain = [{"id": m.get("id"), "title": m.get("title"), "text": m.get("text"),
              "tier": memory_store.effective_tier(m), "importance": m.get("importance"),
              "standing": bool(m.get("standing"))} for m in items]
    raw = json.dumps([DIARY_PROMPT_VERSION, day, plain], ensure_ascii=False,
                     sort_keys=True, separators=(",", ":"))
    return day, hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16], items


def _diary_user_content(day, state, items):
    lines = []
    for m in items:
        tag = "长期约定·背景（不是今日事件，不可据此编造事件）" if m.get("standing") else memory_store.effective_tier(m)
        title = str(m.get("title", "")).replace("艾琳", "我").replace("旅人", "你")
        text = str(m.get("text", ""))[:140].replace("艾琳", "我").replace("旅人", "你")
        lines.append(f"- [{tag}] {title}：{text}")
    where = str(state.get("area_name") or state.get("area") or "")
    return ("【今天的游戏日】" + day + "\n" +
            "【地点】" + (where or "未知") + "\n\n" +
            "【今天的记忆】\n" + "\n".join(lines) + "\n\n" +
            "请只用第一人称“我”的短日记复述上列记录已有的事实（叫旅人“你”，全文不要出现“艾琳”这个名字，不写旁白式第三人称）。"
            "禁止添加记录里没写的新内容、形容词、神态或原因。"
            "若只有背景或长期约定，原样输出“今天没有特别值得写下的新见闻。”。" )


def _clean_diary_text(raw):
    """去掉模型思考块、标题/引号包装与多余空白，不改变正文内容。"""
    text = re.sub(r"<think>.*?</think>", "", str(raw or ""), flags=re.S | re.I).strip()
    text = text.strip("`").strip().strip("“”\"‘’「」『』 ")
    # 有的模型会习惯性给“日记”套一个项目符号或编号；那不是正文。
    bullet = r"(?m)^\s*(?:[-–—*•·]+|\d{1,2}[.、)]|[（(]\d{1,2}[)）])\s*"
    text = re.sub(bullet, "", text)
    text = re.sub(r"^(?:日记|艾琳的日记|艾琳)\s*[：:]?\s*", "", text).strip().strip("“”\"‘’「」『』 ")
    text = re.sub(bullet, "", text).strip()
    text = re.sub(r"[ \t]+", " ", text).strip()
    return text


def _diary_voice_ok(text):
    """粗检是否真是艾琳第一人称：必须有“我”，不能拿“艾琳”当第三人称主语。"""
    s = str(text or "").strip()
    if not s or "我" not in s:
        return False
    # “我是艾琳”是合法第一人称；除此之外的“艾琳”基本就是旁白自称。
    if "艾琳" in s.replace("我是艾琳", ""):
        return False
    return True


DIARY_RETRY_NOTE = (
    "刚才那段不合格：写成了旁观者/第三人称口吻。请重写，全篇必须用艾琳自己的第一人称“我”，"
    "称呼旅人为“你”；不要出现“艾琳”这个名字，也不要写“旅人……艾琳……”式旁白。"
    "仍只写上面【今天的记忆】明确支持的内容，不添新事；直接输出重写后的正文。"
)


def generate_diary(cfg, store, state=None, force=False):
    """写/取当天日记。永不抛异常；返回 dict（ok/entry/cached/template/model/error）。"""
    state = state if isinstance(state, dict) else {}
    try:
        mem_cfg = memory_agent.settings(cfg)
        max_chars = int(mem_cfg.get("diary_max_chars") or 300)
        max_chars = max(80, min(300, max_chars))
        day, sig, items = diary_signature(store, state)
        if not day:
            return {"ok": False, "error": "还没读到游戏内日期，先接入游戏再写日记。", "cached": False}
        cached = store.diary_entry(day)
        cached_voice_ok = bool(cached and (cached.get("template") or _diary_voice_ok(cached.get("text"))))
        if cached and not force and cached.get("signature") == sig and cached_voice_ok:
            return {"ok": True, "cached": True, "entry": cached, "day": day,
                    "template": bool(cached.get("template")), "sources": len(items)}
        if not items:
            entry = store.save_diary(day, EMPTY_DIARY, signature=sig, model="template", template=True)
            return {"ok": True, "cached": False, "entry": entry, "day": day,
                    "template": True, "sources": 0, "model": "template"}
        chosen = str(mem_cfg.get("provider_id") or "ollama").strip() or "ollama"
        if chosen.lower() in ("queue", "follow", "auto"):
            chosen = "ollama"
        local_mode = memory_agent.memory_provider_is_local(cfg, chosen)
        model = (str(mem_cfg.get("diary_model") or "deepseek-r1:7b").strip() or "deepseek-r1:7b") if local_mode else ""
        rcfg = memory_agent._memory_role_cfg(cfg, chosen, model=(model or None))
        for _p in rcfg.get("providers", []):
            if isinstance(_p, dict) and _p.get("id") == chosen:
                # 日记只做人称改写，不需要发散；低温度能明显减少小模型加戏。
                _p["temperature"] = 0.1
        msgs = [{"role": "system", "content": DIARY_SYSTEM + f" 字数上限 {max_chars} 字。"},
                {"role": "user", "content": _diary_user_content(day, state, items)}]
        t0 = time.time()
        text = ""
        res = {}
        valid = False
        for attempt in range(2):
            call_msgs = msgs if attempt == 0 else msgs + [
                {"role": "assistant", "content": text},
                {"role": "user", "content": DIARY_RETRY_NOTE},
            ]
            res = ai_backend.ask(call_msgs, rcfg, provider_id=chosen)
            text = _clean_diary_text(res.get("answer"))
            if not text:
                raise ai_backend.ProviderError("日记模型返回了空回答。", error_kind="empty_response")
            if _diary_voice_ok(text):
                valid = True
                break
        if not valid:
            raise ai_backend.ProviderError(
                "日记连续两次写成了旁观口吻，这次没有保存；请再点一次「写日记」重试。",
                error_kind="diary_voice")
        if len(text) > max_chars:
            text = text[:max_chars - 1].rstrip() + "…"
        entry = store.save_diary(day, text, signature=sig,
                                 model=str(res.get("model") or model), template=False)
        return {"ok": True, "cached": False, "entry": entry, "day": day, "template": False,
                "sources": len(items), "model": entry.get("model"),
                "seconds": round(time.time() - t0, 2), "tokens": res.get("tokens"),
                "attempts": attempt + 1}
    except Exception as e:
        return {"ok": False, "cached": False, "error": (str(e) or e.__class__.__name__)[:300]}
