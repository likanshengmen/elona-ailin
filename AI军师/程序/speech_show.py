# -*- coding: utf-8 -*-
"""把一条长回复排成逐句同步的桌宠小演出（纯函数，方便离线验证）。

规划层不碰网络、不改配置；只负责：
* 把聊天区中文和隐藏的日语朗读稿按句切成对应的小段；
* 校验模型给出的逐句表演列表是否和两边句数对得上；
* 任何一项对不上都返回 None，调用方就可以放心退回原来的整段朗读。
"""
from __future__ import annotations

import re
from dataclasses import dataclass

MAX_BEATS = 6
_SENTENCE_END = "。！？!?…"
_CLOSERS = "」』”’）)】〕》\"'"
_OPEN_CLOSE = {
    "{": "}", "｛": "｝", "（": "）", "(": ")", "「": "」", "『": "』",
    "“": "”", "【": "】", "〔": "〕",
}
_ACTION_RE = re.compile(r"\{[^{}\n]*\}|｛[^｛｝\n]*｝")
_LETTER_RE = re.compile(r"[0-9A-Za-z\u3040-\u30ff\u3400-\u9fff]")


@dataclass(frozen=True)
class SpeechBeat:
    """一句可见中文气泡 + 它对应的日语朗读稿 + 这句要做的表演。"""
    zh: str
    ja: str
    expression: object = None
    motion: object = None


def _flush(parts, buf, pending):
    part = "".join(buf).strip()
    buf.clear()
    if not part:
        return pending
    # 只有动作/标点的碎片不是一句能单独读的话；挂到前一句末尾。开头遇到就暂存，
    # 等第一句真正的话出现后放回它前面，保持原本顺序。
    visible = _ACTION_RE.sub("", part)
    if not _LETTER_RE.search(visible):
        if parts:
            parts[-1] += (" " if parts[-1] and not parts[-1].endswith(("。", "！", "？", "…", "}", "｝", "」", "』", "”")) else "") + part
            return ""
        return pending + part
    parts.append((pending + part).strip())
    return ""


def split_sentences(text):
    """按句末标点和换行切成短句；花括号里的动作、括号和引号里的内容不拆开。"""
    s = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not s:
        return []
    parts = []
    buf = []
    stack = []
    pending = ""
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in _OPEN_CLOSE:
            stack.append(ch)
            buf.append(ch)
            i += 1
            continue
        if stack and ch == _OPEN_CLOSE[stack[-1]]:
            stack.pop()
            buf.append(ch)
            i += 1
            continue
        if ch == "\n" and not stack:
            pending = _flush(parts, buf, pending)
            i += 1
            continue
        buf.append(ch)
        if not stack and ch in _SENTENCE_END:
            i += 1
            while i < n and (s[i] in _SENTENCE_END or s[i] in _CLOSERS or s[i] in "〜～"):
                buf.append(s[i])
                i += 1
            pending = _flush(parts, buf, pending)
            continue
        i += 1
    pending = _flush(parts, buf, pending)
    if pending.strip():
        if parts:
            parts[-1] += pending
        else:
            parts.append(pending.strip())
    return parts


def make_show_plan(display_text, voice_text, performance, max_beats=MAX_BEATS):
    """把中文、日语和表演列表对上号；返回 tuple[SpeechBeat] 或 None。

    中文句数、表演条数要相同；日语常把一句中文拆成几句短日语，所以会按
    两边字数比例把多出来的日语短句并回对应的那一句中文，而不是强求标点一样。
    任何地方不吻合都返回 None——调用方仍可用原来的整段朗读。
    """
    beats = tuple(getattr(performance, "beats", ()) or ())
    if not 2 <= len(beats) <= max_beats:
        return None
    if not any(getattr(b, "expression", None) or getattr(b, "motion", None) for b in beats):
        return None
    zh = split_sentences(display_text)
    ja = split_sentences(voice_text)
    if len(zh) != len(beats):
        return None
    ja = align_japanese(zh, ja)
    if ja is None or len(ja) != len(beats):
        return None
    if any(not part.strip() for part in zh + ja):
        return None
    return tuple(
        SpeechBeat(
            zh=zh[i],
            ja=ja[i],
            expression=getattr(beats[i], "expression", None),
            motion=getattr(beats[i], "motion", None),
        )
        for i in range(len(beats))
    )


def make_bubble_plan(display_text, performance, max_beats=MAX_BEATS):
    """没有日语语音时，只按中文回复排逐句气泡。

    表演条数仍要和中文句数对得上；对不上就返回 None，让调用方退回
    单条气泡。返回的 SpeechBeat.ja 为空，只供气泡表演使用。
    """
    beats = tuple(getattr(performance, "beats", ()) or ())
    if not 2 <= len(beats) <= max_beats:
        return None
    if not any(getattr(b, "expression", None) or getattr(b, "motion", None) for b in beats):
        return None
    zh = split_sentences(display_text)
    if len(zh) != len(beats):
        return None
    if any(not part.strip() for part in zh):
        return None
    return tuple(
        SpeechBeat(
            zh=zh[i],
            ja="",
            expression=getattr(beats[i], "expression", None),
            motion=getattr(beats[i], "motion", None),
        )
        for i in range(len(beats))
    )


def _weight(text):
    """用「真正读出来的字」估算这段的长短：动作、标点和空白不算。"""
    body = _ACTION_RE.sub("", str(text or ""))
    return max(1, len(_LETTER_RE.findall(body)))


def align_japanese(zh_sentences, ja_sentences):
    """把日语短句按长度比例合并成与中文相同的 N 段；做不到时返回 None。

    例：中文 2 句，日语被写成 4 个短句。用动态规划找最优的连续合并方式：
    每段（若干相邻日语短句）的字数占比，尽量贴近对应中文段的字数占比。
    不调整中文顺序，不交叉拼句；只用于把朗读稿的一组短句交给同一条气泡。
    """
    zh = list(zh_sentences or [])
    ja = list(ja_sentences or [])
    n, m = len(zh), len(ja)
    if n == 0 or m < n or m > 24:
        return None
    if m == n:
        return ja
    zh_w = [_weight(part) for part in zh]
    ja_w = [_weight(part) for part in ja]
    total_zh, total_ja = float(sum(zh_w)), float(sum(ja_w))
    prefix = [0]
    for value in ja_w:
        prefix.append(prefix[-1] + value)
    inf = float("inf")
    dp = [[inf] * (n + 1) for _ in range(m + 1)]
    back = [[0] * (n + 1) for _ in range(m + 1)]
    dp[0][0] = 0.0
    for j in range(1, n + 1):
        share = zh_w[j - 1] / total_zh
        for i in range(j, m + 1):
            best, best_k = inf, j - 1
            for k in range(j - 1, i):
                if dp[k][j - 1] == inf:
                    continue
                ratio = (prefix[i] - prefix[k]) / total_ja
                cost = dp[k][j - 1] + (ratio - share) ** 2
                if cost < best:
                    best, best_k = cost, k
            dp[i][j], back[i][j] = best, best_k
    if dp[m][n] == inf:
        return None
    groups = []
    i = m
    for j in range(n, 0, -1):
        k = back[i][j]
        groups.append("".join(ja[k:i]))
        i = k
    groups.reverse()
    return groups
