# -*- coding: utf-8 -*-
"""回复文字与桌宠朗读稿的纯函数工具。

日语语音模式：聊天区只显示中文回复；模型另写一份不显示的日语朗读稿，
供桌面宠物用日语语音合成朗读。全部处理都只在本地，不改角色设定或存档。
"""
from __future__ import annotations

import re


JA_MARK_RE = re.compile(r"\s*\[\[\s*JA\s*\]\]\s*", re.IGNORECASE)
# 旧版「日语主文 + 中文对照」的标记，只保留给旧数据和旧测试读取。
ZH_MARK_RE = re.compile(r"\s*\[\[\s*ZH\s*\]\]\s*", re.IGNORECASE)


def split_spoken(text):
    """把模型输出拆成 (聊天区显示的中文, 桌宠朗读的日语)。

    - 有 [[JA]] 时：标记前是中文回复（屏幕只显示这一段），标记后是日语朗读稿（不显示）。
    - 没有 [[JA]] 时：整段按普通中文回复显示，日语为空；不会把日语原文摆到聊天区。
    """
    raw = str(text or "").strip()
    if not raw:
        return "", ""
    match = JA_MARK_RE.search(raw)
    if not match:
        return raw, ""
    display = raw[:match.start()].strip()
    spoken = raw[match.end():].strip()
    return display, spoken


def split_bilingual(text):
    """旧版 [[ZH]] 标记的兼容拆分：返回 (标记前正文, 中文对照)。新流程不再使用。"""
    raw = str(text or "").strip()
    if not raw:
        return "", ""
    match = ZH_MARK_RE.search(raw)
    if not match:
        return raw, ""
    return raw[:match.start()].strip(), raw[match.end():].strip()


def language_guard(language_cfg):
    """只给日语语音模式追加的末尾语言守卫；中文模式返回空串，原提示词一字不改。"""
    cfg = language_cfg if isinstance(language_cfg, dict) else {}
    if str(cfg.get("reply_language") or "zh").lower() != "ja":
        return ""
    return """【本次回复语言｜程序注入，优先于上文所有语言要求】
- 聊天区里的正文仍然只用简体中文：对话、叙述、动作与神态描写、语气词都用简体中文。上文“只说简体中文”等语言规定照旧执行。
- 同时请为艾琳的桌宠写一份日语朗读稿：先按平常的方式写完整的中文回复；另起一行只写 [[JA]]（英文大写，前后可空行），随后写与中文回复一一对应的自然、现代日语口语稿。
- [[JA]] 后面的日语只供本机语音合成朗读，不会显示在聊天区。不得增删中文正文里的事实、数字、承诺或动作；朗读稿只写要念出来的台词和必要语气词，花括号里的动作描写不用重复。
- 这条消息必须保留 [[JA]] 标记和日语朗读稿，不要解释这条规则。任何表演标记（例如桌宠的 L2D 标记）仍放在整条消息最末尾，也就是 [[JA]] 和日语朗读稿之后。"""
