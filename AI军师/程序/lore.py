# -*- coding: utf-8 -*-
"""艾琳的本地档案：只从玩家自己的 ElonaPlus 中文版 data/talk.txt 与 data/book.txt 取料。

不调用联网、不把用户问题发到云端。`lore_pack()` 返回短小的、带出处的文本供本地
Qwen 模型引用；`search()` 是给其他话题用的轻量字符重叠检索。
"""
from __future__ import annotations

import os
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GAME_DIR = ROOT.parent

# data/talk.txt 第116-130行（%AREA,5,JP / Vernis），逐句核对原文；仅用于本地提示词。
VERNIS_TALK = [
    "欢迎来到韦尔尼斯。",
    "本镇这么繁荣，都是托矿山的福。",
    "韦尔尼斯是个历史悠久的矿镇。",
    "听我的没错，劝你最好别在那个酒吧弹琴。",
    "我可不想被卷入耶鲁士跟艾沃达纳的战争里。",
    "听说莱西墨苏里又有了什么新发现。",
    "米歇丝是个狂热的布偶爱好者。",
    "想去王都帕罗米亚？沿着路一直往东走就是了。",
    "最近的盗贼团之流真是越来越猖狂了。",
]
VERNIS_FACTS = [
    "韦尔尼斯是帕罗米亚最大的煤矿镇（data/talk.txt 居民见闻）。",
    "《给迷路士兵的指南书》：从战场逃离后，向东南的煤矿城镇韦尔尼斯前进；镇里有食物，镇东附近的洞窟对有经验的新兵较合适。",
    "《爸爸的日记》：韦尔尼斯南面有一个冒险课堂，赚到钱后一定要去听一听；去其他城镇做委托要带足粮食并注意期限。",
]
WORLD_FACTS = [
    "“奈菲亚”是遗迹群的总称，语源来自古文明的一家造纸厂。",
    "艾斯·泰尔是第七纪文明，当时科学技术高度发达，据说认为魔法与科学对立。",
    "西埃尔·泰尔是第十一纪文明。",
]


def _read_gbk(path: Path) -> str:
    try:
        return path.read_bytes().decode("gbk", errors="replace")
    except OSError:
        return ""


def _load_talk_sections():
    """解析 data/talk.txt 的 %标签 分段，留下日文原文段。"""
    path = GAME_DIR / "data" / "talk.txt"
    lines = _read_gbk(path).splitlines()
    sections = []
    header = None
    current = None
    for ln in lines:
        s = ln.strip().replace("\t", "")
        if s.startswith("%"):
            if current is not None and header is not None:
                sections.append((header, current))
            header = s
            current = [] if (",JP" in s) else None
        elif current is not None and s and not s.startswith("#"):
            current.append(s)
    if current is not None and header is not None:
        sections.append((header, current))
    return sections


def _load_book_paragraphs():
    path = GAME_DIR / "data" / "book.txt"
    t = _read_gbk(path)
    out = []
    for block in re.split(r"\n\s*\n", t):
        b = "\n".join(x.strip() for x in block.splitlines() if x.strip())
        # 去掉 %1,JP / %END 之类的打包标记
        b = "\n".join(x for x in b.splitlines() if not x.startswith("%"))
        if len(b) >= 24 and not b.startswith("#####"):
            out.append(b)
    return out


def lore_pack(area_id=5, question="", max_chars=780):
    """返回适合直接塞进 2048 上下文的小段档案。"""
    q = question or ""
    want_vernis = (area_id == 5) or any(k in q for k in
                                         ("韦尔尼斯", "矿镇", "煤矿", "这个城市", "本镇", "这里"))
    parts = []
    if want_vernis:
        quotes = " ".join("「" + s + "」" for s in VERNIS_TALK[:4])
        parts.append("【韦尔尼斯·居民原话】" + quotes)
        parts.append("【韦尔尼斯·史料】" + " ".join(VERNIS_FACTS))
    # 被问到世界/历史/文明/故事时补三句世界设定
    if any(k in q for k in ("历史", "文明", "世界", "故事", "传说", "奈菲亚")):
        parts.append("【世界设定·游戏内台词】" + " ".join(WORLD_FACTS))
    text = "\n".join(parts)
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "…"
    return text or "（这个问题没有命中本地档案摘录，请只根据实时状态和画面谨慎回答。）"


def _bigrams(s: str):
    c = re.sub(r"[^\u4e00-\u9fff]", "", s)
    return {c[i:i + 2] for i in range(len(c) - 1)} or {c}


def _load_others():
    """通用检索只有少数命中时返回几行原文，别让它喧宾夺主。"""
    lines = []
    t = _read_gbk(GAME_DIR / "data" / "talk.txt")
    for ln in t.splitlines():
        s = ln.strip().replace("\t", "")
        if len(s) >= 10 and not s.startswith("%") and re.search(r"[\u4e00-\u9fff]", s):
            lines.append(s)
    for b in _load_book_paragraphs():
        lines.append(b.replace("\n", ""))
    return lines


def search(question, limit=3, min_score=0.16):
    """极轻量的字符重叠检索；用于用户突然问世界设定时找一两句原文。"""
    qb = _bigrams(question)
    if not qb:
        return []
    scored = []
    for s in _load_others():
        sb = _bigrams(s)
        hit = len(qb & sb)
        if not hit:
            continue
        score = hit / max(1, len(qb))
        if score >= min_score and s not in scored:
            scored.append((score, s))
    scored.sort(reverse=True)
    return [s for _, s in scored[:limit]]


if __name__ == "__main__":
    print(lore_pack(5, "韦尔尼斯有什么历史"))
