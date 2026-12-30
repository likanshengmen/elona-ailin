# -*- coding: utf-8 -*-
"""艾琳的本地记忆簿（只写 AI军师/数据/memory，不碰游戏存档）。

记忆 1.0 的“确定性数据管家”部分：
- 原始问答回合：供记忆管理 AI 整理、时间线查看；
- 整理后的记忆卡：带重要性、标签、来源、固定状态；
- 召回：关键词 bigram + 重要性 + 新近度打分，输出适合给模型的短文本。
"""
from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MEMORY_DIR = ROOT / "数据" / "memory"
MEMORY_FILE = MEMORY_DIR / "memories.json"
ARCHIVE_FILE_NAME = "memories.forgotten.json"
ARCHIVE_KIND = "forgotten-memory-archive"

MEMORY_KINDS = ("事件", "人物", "地点", "偏好", "任务", "其他")
_LOG = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 记忆分级与淡忘（2.0）
# 重要的事可以留很久；闲谈和旧的支线先变得「要旅人提起才想起」，最终淡到
# 不再进入提示词。到「已遗忘」后由 archive_forgotten() 迁入独立归档文件
# （memories.forgotten.json 与其存档镜像），活跃库不再保留正文、不再召回。
# 现实时钟版：只在「游戏在线且军师在运行」时累计秒数；关游戏、离线、
# 挂机睡觉都不计时，约 1 分钟没有游戏操作也暂停，下一次操作后恢复。
# 旧版按回合的规则保留给数值调用/旧测试做兼容。
# ---------------------------------------------------------------------------
MEMORY_TIERS = ("核心", "主线", "支线", "一般", "闲谈")
_TIER_RANK = {"闲谈": 0, "一般": 1, "支线": 2, "主线": 3, "核心": 4}
# 旧版按回合（兼容旧调用/旧测试；新数据用 state["play_seconds"] 走下面的现实时钟）
MEMORY_LIFECYCLE = {
    "核心": {"dormant_after": None, "forgotten_after": None},
    "主线": {"dormant_after": None, "forgotten_after": None},
    "支线": {"dormant_after": 90, "forgotten_after": 450},
    "一般": {"dormant_after": 60, "forgotten_after": 300},
    "闲谈": {"dormant_after": 15, "forgotten_after": 60},
}
# 新版现实时钟，单位：秒（仅游戏在线时累计）。用户指定：闲聊 2 小时遗忘，
# 支线 3 天遗忘；它们的「待提起」门槛沿用旧的同比例（1/4、1/5）；一般按
# 旧版相对闲聊的 2 倍活跃 / 5 倍遗忘（2h / 10h）。核心、主线、固定与长期约定长存。
MEMORY_LIFECYCLE_PLAY = {
    "核心": {"dormant_after": None, "forgotten_after": None},
    "主线": {"dormant_after": None, "forgotten_after": None},
    "支线": {"dormant_after": 14 * 3600 + 24 * 60, "forgotten_after": 3 * 24 * 3600},
    "一般": {"dormant_after": 2 * 3600, "forgotten_after": 10 * 3600},
    "闲谈": {"dormant_after": 30 * 60, "forgotten_after": 2 * 3600},
}
STAGE_LABELS = {"kept": "长存", "active": "活跃", "dormant": "待提起", "forgotten": "已遗忘"}
_TIER_ALIASES = {
    "核心": "核心", "核心记忆": "核心", "重要": "核心", "重要记忆": "核心",
    "长期": "核心", "长期记忆": "核心", "永久": "核心", "长存": "核心",
    "core": "核心", "long": "核心", "long_term": "核心", "important": "核心",
    "主线": "主线", "主线任务": "主线", "main": "主线", "mainline": "主线",
    "支线": "支线", "支线任务": "支线", "side": "支线", "sidequest": "支线",
    "闲谈": "闲谈", "闲聊": "闲谈", "闲聊记忆": "闲谈", "chat": "闲谈",
    "ephemeral": "闲谈", "smalltalk": "闲谈",
    "一般": "一般", "普通": "一般", "普通记忆": "一般", "normal": "一般",
    "general": "一般", "other": "一般",
}


def normalize_tier(raw):
    """把模型/旧数据里的分级名归一；无效返回空串。"""
    key = str(raw or "").strip()
    if not key:
        return ""
    if key in _TIER_RANK:
        return key
    return _TIER_ALIASES.get(key.lower(), _TIER_ALIASES.get(key, ""))


def _to_bool(value):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "y", "是", "对", "长期", "长期约定")
    return bool(value)


def _turn_key(value):
    """把回合 id 规整成整数；空值、布尔值或非数字字符串返回 None。

    回合编号在 UI / 回填接口里可能是数字字符串。这里不抛异常，避免已经写入
    的记忆因为一个坏编号被调用方误判成整轮失败。
    """
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        return int(text)
    except (TypeError, ValueError, OverflowError):
        return None


def _importance_of(m):
    try:
        return max(0.0, min(1.0, float(m.get("importance", 0.5))))
    except (TypeError, ValueError):
        return 0.5


def effective_tier(memory):
    """读取一条记忆的实际分级。旧版没有 tier 的资料按保守规则推断，不改原文件。"""
    m = memory if isinstance(memory, dict) else {}
    tier = normalize_tier(m.get("tier"))
    if tier:
        return tier
    if m.get("pinned"):
        return "核心"
    imp = _importance_of(m)
    if imp >= 0.85:
        return "核心"
    kind = str(m.get("kind") or "其他")
    hay = " ".join(str(m.get(k) or "") for k in ("title", "text")) + " " + " ".join(m.get("tags") or [])
    if kind == "任务":
        return "主线" if "主线" in hay else "支线"
    if imp <= 0.5 or kind == "其他":
        return "闲谈"
    return "一般"


def standing_avoid_topics(memory):
    """长期约定里，希望艾琳不要再主动提的主题。"""
    m = memory if isinstance(memory, dict) else {}
    raw = normalize_tags(m.get("avoid_topics"))[:6]
    if raw:
        return raw
    # 新整理流程已经按“旅人原话证据”筛过 avoid_topics；空列表表示确实没有
    # 有依据的禁提词，此时不能再从 tags 兜底扩写出模型没说过的话题。
    if m.get("avoid_topics_grounded"):
        return []
    # 兼容模型只填了 tags 的情况：去掉泛词，剩下的当主题词。
    generic = {"长期约定", "长期偏好", "偏好", "约定", "旅人", "艾琳", "提醒", "关心", "状态"}
    return [t for t in normalize_tags(m.get("tags")) if t not in generic][:6]


def _touch_anchor(m):
    # 只看最后被记下/想起的回合。旧版记录没有这个字段：在第一次真实召回
    # 写入基线之前按“活跃”显示，不能拿很久以前的创建回合直接把旧朋友全判成遗忘。
    v = m.get("last_touch_turn")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return int(v)
    return None


def _state_play_seconds(state):
    """现实时钟秒数：只有带 play_seconds 的 state 才是新版；否则返回 None。"""
    if isinstance(state, dict):
        v = state.get("play_seconds")
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
            return float(v)
    return None


def _touch_play_anchor(m):
    """上次被记下/想起时的累计游戏在线秒数。"""
    v = m.get("last_touch_play")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0:
        return float(v)
    return None


def format_play_seconds(seconds):
    """把累计在线秒数写成可读时长（现实时间，不是回合）。"""
    try:
        s = int(max(0, float(seconds or 0)))
    except (TypeError, ValueError):
        s = 0
    d, s = divmod(s, 86400)
    h, s = divmod(s, 3600)
    m, s = divmod(s, 60)
    if d:
        return f"{d} 天 {h} 小时" if h else f"{d} 天"
    if h:
        return f"{h} 小时 {m} 分钟" if m else f"{h} 小时"
    if m:
        return f"{m} 分钟"
    return f"{s} 秒"


def memory_age(memory, q_turn=None):
    """距上次被记下/想起过了多久。

    state 带 play_seconds → 返回累计游戏在线秒数（现实时钟）；
    不带 → 沿用旧版返回游戏回合数（兼容旧调用）。无可靠数据返回 None。
    """
    m = memory if isinstance(memory, dict) else {}
    now_play = _state_play_seconds(q_turn)
    if now_play is not None:
        anchor = _touch_play_anchor(m)
        if anchor is None:
            return None
        return max(0.0, now_play - anchor)
    if isinstance(q_turn, dict):
        q_turn = q_turn.get("turn")
    anchor = _touch_anchor(m)
    if q_turn is None or anchor is None:
        return None
    try:
        return max(0, int(q_turn) - anchor)
    except (TypeError, ValueError):
        return None


def lifecycle_stage(memory, q_turn=None):
    """kept=长存 / active=活跃 / dormant=待提起才想起 / forgotten=已遗忘。"""
    m = memory if isinstance(memory, dict) else {}
    if m.get("pinned") or m.get("standing"):
        # 长期约定不能被时钟遗忘：即使旧数据曾把它的 tier 写低了也照样长存。
        return "kept"
    tier = effective_tier(m)
    playing = _state_play_seconds(q_turn) is not None
    rule = (MEMORY_LIFECYCLE_PLAY if playing else MEMORY_LIFECYCLE).get(tier) or {}
    dormant_after = rule.get("dormant_after")
    forgotten_after = rule.get("forgotten_after")
    if dormant_after is None and forgotten_after is None:
        return "kept"
    age = memory_age(m, q_turn)
    if age is None:
        return "active"
    if forgotten_after is not None and age >= forgotten_after:
        return "forgotten"
    if dormant_after is not None and age >= dormant_after:
        return "dormant"
    return "active"


def ai_visible_memories(memories, state=None):
    """筛出可给模型看的记忆：已遗忘的条目对对话 AI 和记忆管理员都不可见。"""
    return [m for m in (memories or []) if lifecycle_stage(m, state) != "forgotten"]


def lifecycle_description(tier):
    rule = MEMORY_LIFECYCLE_PLAY.get(normalize_tier(tier) or "一般") or {}
    d, f = rule.get("dormant_after"), rule.get("forgotten_after")
    if d is None and f is None:
        return "长存：不会因为时间淡忘"
    return (f"活跃 {format_play_seconds(d)} → 待提起 {format_play_seconds(max(0, f - d))}"
            f" → 已遗忘（只计游戏在线且约1分钟内有操作的时长）")


_DIRECT_STOP = {"旅人", "艾琳", "事件", "提醒", "关心", "状态", "其他", "话题"}


def _directly_mentioned(m, query, terms):
    """「提起才想起」只认明确话题词/标题，不认顺手扫到的泛词。"""
    q = str(query or "").lower()
    if not q:
        return False
    tags = [t.lower() for t in normalize_tags(m.get("tags")) if t.lower() not in _DIRECT_STOP]
    if any(len(t) >= 2 and t in q for t in tags):
        return True
    area = str(m.get("area") or "").strip().lower()
    if len(area) >= 2 and area in q:
        return True
    # 按游戏日内日期点名（例如“11月5日”“517/11/5”）也算明确提起。
    day = str(m.get("game_day") or "").strip().lower()
    if day:
        qd = re.sub(r"\D", "", q)
        dd = re.sub(r"\D", "", day)
        if len(dd) >= 4 and (dd in qd or (len(qd) >= 3 and dd.endswith(qd))):
            return True
    title = str(m.get("title") or "").strip().lower()
    if len(title) >= 4 and title in q:
        return True
    distinctive = {t for t in (terms or set()) if t not in _DIRECT_STOP}
    if not distinctive:
        return False
    title_terms = {t for t in _query_terms(title + " " + " ".join(tags)) if t not in _DIRECT_STOP}
    return len(distinctive & title_terms) >= 2


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _clip(value, limit):
    return str(value or "").strip()[:limit]


def normalize_tags(raw):
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = re.split(r"[，,、;；\s]+", raw)
    elif isinstance(raw, (list, tuple)):
        parts = raw
    else:
        parts = []
    out = []
    for item in parts:
        tag = _clip(item, 24).strip("#")
        if tag and tag not in out:
            out.append(tag)
        if len(out) >= 8:
            break
    return out


def _norm_text(text):
    return re.sub(r"[\s，。！？；：、,.!?;:'\"“”‘’（）()\[\]【】—-]+", "", str(text or "")).lower()


def _query_terms(text):
    text = str(text or "").lower()
    terms = set(re.findall(r"[a-z0-9_]{2,}", text))
    cjk = "".join(re.findall(r"[\u4e00-\u9fff]", text))
    terms.update(cjk[i:i + 2] for i in range(max(0, len(cjk) - 1)))
    if not terms and cjk:
        terms.add(cjk)
    return terms


def _blank_data():
    return {
        "version": 1,
        "next_id": 1,
        "next_turn_id": 1,
        "memories": [],
        "turns": [],
        # 按游戏日缓存「按需日记」；只是给旅人看的页边注，绝不进入聊天提示词。
        "diaries": {},
        "stats": {"extractions": 0, "last_extract_at": None, "last_added": 0, "last_error": ""},
        # 整理进度落盘：原始问答会被滚动裁掉，水位不能让旧问答被裁后才丢。
        "archive_progress": _blank_archive_progress(),
        # 现实时钟：只累计「游戏在线且军师在运行」的秒数。对每条记忆而言，
        # last_touch_play = 上次被记下/想起时的累计秒数，last_touch_at = 现实时间戳。
        "play_clock": {"seconds": 0.0},
    }


def _blank_archive_progress():
    return {"last_extracted_turn_id": 0, "last_extracted_game_turn": None,
            "last_extracted_at": None, "last_attempt_turn_id": None,
            "last_attempt_at": None, "failures": 0, "last_error": ""}


def _blank_archive():
    return {
        "version": 1,
        "kind": ARCHIVE_KIND,
        "last_archived_at": None,
        "memories": [],
    }


def archive_mirror_path_for(mirror_path):
    """与活跃记忆镜像同目录的独立归档镜像：艾琳记忆.json → 艾琳记忆_已遗忘.json。"""
    if not mirror_path:
        return None
    p = Path(mirror_path)
    return p.with_name(p.stem + "_已遗忘" + p.suffix)


class MemoryStore:
    """线程安全的 JSON 记忆存储。所有写入都落在这个模块自己的目录。"""

    def __init__(self, directory=None, keep_turns=30, mirror_path=None):
        self.dir = Path(directory) if directory else MEMORY_DIR
        self.path = self.dir / "memories.json"
        self.archive_path = self.dir / ARCHIVE_FILE_NAME
        self.keep_turns = max(1, int(keep_turns or 30))
        self.mirror_path = Path(mirror_path) if mirror_path else None
        self.archive_mirror_path = archive_mirror_path_for(self.mirror_path)
        self._lock = threading.RLock()
        self.data = self._read()
        self.archive = self._read_archive()
        # 归档里的 id 也不能复用：否则以后新记忆会和归档条目撞号。
        arch_max = 0
        for m in self.archive.get("memories") or []:
            try:
                arch_max = max(arch_max, int(str(m.get("id", "m0")).lstrip("m") or 0))
            except (TypeError, ValueError):
                pass
        if arch_max + 1 > int(self.data.get("next_id", 1) or 1):
            self.data["next_id"] = arch_max + 1
        self._migrate_play_clock()

    # ------------------------------------------------------------ persistence
    def _read(self):
        if not self.path.exists():
            return _blank_data()
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                return _blank_data()
            base = _blank_data()
            base.update(raw)
            if not isinstance(base.get("memories"), list):
                base["memories"] = []
            if not isinstance(base.get("turns"), list):
                base["turns"] = []
            if not isinstance(base.get("diaries"), dict):
                base["diaries"] = {}
            ap = _blank_archive_progress()
            if isinstance(base.get("archive_progress"), dict):
                ap.update(base["archive_progress"])
            base["archive_progress"] = ap
            base["memories"] = [m for m in base["memories"] if isinstance(m, dict) and m.get("id")]
            base["turns"] = [t for t in base["turns"] if isinstance(t, dict)]
            base["next_id"] = max(int(base.get("next_id", 1) or 1),
                                  max([int(m.get("id", "m0").lstrip("m") or 0) for m in base["memories"]] or [0]) + 1)
            base["next_turn_id"] = max(int(base.get("next_turn_id", 1) or 1),
                                       max([int(t.get("id", 0) or 0) for t in base["turns"]] or [0]) + 1)
            return base
        except (OSError, ValueError, TypeError):
            return _blank_data()

    def _save_locked(self):
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)
        if self.mirror_path is not None:
            # 独立镜像文件跟着角色存档走；绝不改游戏原来的 .s1 等文件。
            try:
                self.mirror_path.parent.mkdir(parents=True, exist_ok=True)
                mt = self.mirror_path.with_name(self.mirror_path.name + ".tmp")
                with open(mt, "w", encoding="utf-8") as f:
                    json.dump(self.data, f, ensure_ascii=False, indent=1)
                os.replace(mt, self.mirror_path)
            except OSError:
                pass

    def _read_archive(self):
        if not self.archive_path.exists():
            return _blank_archive()
        try:
            with open(self.archive_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                return _blank_archive()
            base = _blank_archive()
            base.update(raw)
            if not isinstance(base.get("memories"), list):
                base["memories"] = []
            base["memories"] = [m for m in base["memories"] if isinstance(m, dict) and m.get("id")]
            return base
        except (OSError, ValueError, TypeError):
            return _blank_archive()

    def _save_archive_locked(self):
        """先写归档（本地 + 独立镜像），成功后才允许从活跃记忆移除。"""
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.archive_path.with_name(self.archive_path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.archive, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.archive_path)
        if self.archive_mirror_path is not None:
            try:
                self.archive_mirror_path.parent.mkdir(parents=True, exist_ok=True)
                mt = self.archive_mirror_path.with_name(self.archive_mirror_path.name + ".tmp")
                with open(mt, "w", encoding="utf-8") as f:
                    json.dump(self.archive, f, ensure_ascii=False, indent=1)
                os.replace(mt, self.archive_mirror_path)
            except OSError:
                pass

    def save(self):
        with self._lock:
            self._save_locked()

    def reload(self):
        with self._lock:
            self.data = self._read()
            self.archive = self._read_archive()
            self._migrate_play_clock()
        return self

    # ------------------------------------------------------------- 现实时钟
    def play_seconds(self):
        """本存档累计的「游戏在线且军师运行」秒数。"""
        with self._lock:
            pc = self.data.get("play_clock")
            try:
                return max(0.0, float((pc or {}).get("seconds", 0.0)))
            except (TypeError, ValueError, AttributeError):
                return 0.0

    def add_play_seconds(self, seconds, persist=False):
        """累加一段在线秒数；只接受有限正数，绝不用墙钟差值冒充在线时长。"""
        if isinstance(seconds, bool):
            return self.play_seconds()
        try:
            delta = float(seconds)
        except (TypeError, ValueError):
            return self.play_seconds()
        if not math.isfinite(delta) or delta <= 0:
            return self.play_seconds()
        with self._lock:
            now = self.play_seconds() + delta
            self.data["play_clock"] = {"seconds": now}
            if persist:
                self._save_locked()
            return now

    def _migrate_play_clock(self):
        """旧记忆没有 last_touch_play：从此刻起算（基线），不把旧朋友一夜全忘。

        旧 last_touch_turn 原样保留，旧版按回合的调用/测试不受影响。
        """
        with self._lock:
            changed = False
            pc = self.data.get("play_clock")
            try:
                sec = max(0.0, float((pc or {}).get("seconds", 0.0)))
            except (TypeError, ValueError, AttributeError):
                sec = 0.0
            if not isinstance(pc, dict) or pc.get("seconds") != sec:
                self.data["play_clock"] = {"seconds": sec}
                changed = True
            now = _now()
            for m in self.data.get("memories") or []:
                if _touch_play_anchor(m) is None:
                    m["last_touch_play"] = sec
                    if not m.get("last_touch_at"):
                        m["last_touch_at"] = now
                    changed = True
            if changed:
                self._save_locked()

    # ---------------------------------------------------------------- memories
    def all_memories(self):
        with self._lock:
            return [dict(m) for m in self.data["memories"]]

    def get(self, mid):
        with self._lock:
            for m in self.data["memories"]:
                if m.get("id") == mid:
                    return dict(m)
        return None

    # ------------------------------------------------- forgotten-archive split
    def archived_memories(self):
        with self._lock:
            return [dict(m) for m in (self.archive.get("memories") or [])]

    def get_archived(self, mid):
        with self._lock:
            for m in self.archive.get("memories") or []:
                if m.get("id") == mid:
                    return dict(m)
        return None

    def archive_forgotten(self, state=None):
        """把按当前时钟已到期的「已遗忘」记忆从活跃库物理移入独立归档。

        归档先落盘成功，才从活跃数据移除；失败则原活跃记忆不动。返回迁出的条数。
        活跃库、其镜像、归档、归档镜像四份内容会同步更新；游戏存档 .s1 从不触碰。
        state 带 play_seconds 时用现实在线时钟；否则兼容旧的按回合调用。
        """
        clock = _state_play_seconds(state)
        q_turn = state.get("turn") if isinstance(state, dict) else state
        if clock is None and (not isinstance(q_turn, (int, float)) or isinstance(q_turn, bool)):
            return 0
        q_turn = int(q_turn) if isinstance(q_turn, (int, float)) and not isinstance(q_turn, bool) else None
        life_arg = state if clock is not None else q_turn
        with self._lock:
            due = []
            keep = []
            for m in self.data["memories"]:
                if lifecycle_stage(m, life_arg) == "forgotten":
                    due.append(m)
                else:
                    keep.append(m)
            if not due:
                return 0
            now = _now()
            archived = list(self.archive.get("memories") or [])
            slot_by_id = {}
            for i, m in enumerate(archived):
                slot_by_id[m.get("id")] = i
            for m in due:
                entry = dict(m)
                entry["tier"] = effective_tier(m)
                entry["archived_at"] = now
                entry["archived_turn"] = q_turn
                if clock is not None:
                    entry["archived_play_seconds"] = round(clock, 3)
                # 容错：若上次在“归档已写、活跃未写”之间断电，重试不产生重复 id。
                old_i = slot_by_id.get(entry.get("id"))
                if old_i is None:
                    slot_by_id[entry.get("id")] = len(archived)
                    archived.append(entry)
                else:
                    archived[old_i] = entry
            new_archive = dict(self.archive)
            new_archive.update({"version": 1, "kind": ARCHIVE_KIND,
                                "last_archived_at": now, "memories": archived})
            old_archive = self.archive
            self.archive = new_archive
            try:
                self._save_archive_locked()
            except Exception:
                self.archive = old_archive
                raise
            self.data["memories"] = keep
            self._save_locked()
            return len(due)

    def delete_archived(self, mid):
        with self._lock:
            before = len(self.archive.get("memories") or [])
            rows = [m for m in self.archive.get("memories") or [] if m.get("id") != mid]
            if len(rows) != before:
                self.archive["memories"] = rows
                self._save_archive_locked()
                return True
        return False

    def clear_archived(self):
        with self._lock:
            had = bool(self.archive.get("memories"))
            self.archive["memories"] = []
            self.archive["last_archived_at"] = None
            if had:
                self._save_archive_locked()

    def add(self, title="", text="", kind="事件", tags=None, importance=0.5,
            pinned=False, source="manual", game_turn=None, area="", dedupe=True, impact=None,
            tier=None, standing=False, avoid_topics=None, last_touch_turn=None,
            game_day=None, source_turn=None, source_turn_id=None, source_quote="", basis="",
            avoid_topics_grounded=False):
        """新增记忆；返回 (memory_dict, is_new)。内容完全重复或同标题同类会合并。

        tier 为空时按旧资料保守推断；standing=True 表示旅人明确说过的长期约定，
        会被归为核心并永远优先进入提示词，avoid_topics 里的主题不再被主动提起。
        """
        text = _clip(text, 700)
        if not text:
            raise ValueError("记忆正文不能为空")
        title = _clip(title, 60) or text[:22]
        kind = kind if kind in MEMORY_KINDS else "其他"
        tags = normalize_tags(tags)
        tier = normalize_tier(tier)
        standing = _to_bool(standing)
        avoid = normalize_tags(avoid_topics)[:6]
        avoid_grounded = _to_bool(avoid_topics_grounded)
        if standing:
            tier = "核心"
            if not avoid and not avoid_grounded:
                avoid = standing_avoid_topics({"tags": tags})
        game_day = _clip(game_day, 30)
        source_quote = _clip(source_quote, 200)
        basis = _clip(basis, 8) or ("原话" if source_quote else "")
        def _opt_int(value):
            return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
        source_turn = _opt_int(source_turn)
        source_turn_id = _opt_int(source_turn_id)
        try:
            importance = max(0.0, min(1.0, float(importance)))
        except (TypeError, ValueError):
            importance = 0.5
        try:
            import personality
            impact = personality.normalize_impact(impact)
        except Exception:
            impact = {}
        if pinned:
            tier = "核心"
        anchor = None
        if isinstance(game_turn, (int, float)) and not isinstance(game_turn, bool):
            anchor = int(game_turn)
        if isinstance(last_touch_turn, (int, float)) and not isinstance(last_touch_turn, bool):
            anchor = int(last_touch_turn)
        if not tier:
            tier = effective_tier({"kind": kind, "importance": importance, "tags": tags,
                                   "title": title, "text": text})
        # 现实时钟：新记录/重复出现都从「当前累计在线秒」起算；同时记现实时间戳。
        play_anchor = self.play_seconds()
        play_at = _now()
        with self._lock:
            if dedupe:
                nt = _norm_text(text)
                for m in self.data["memories"]:
                    if _norm_text(m.get("text")) == nt or (
                            m.get("kind") == kind and _norm_text(m.get("title")) == _norm_text(title)):
                        m["updated_at"] = _now()
                        m["importance"] = round(max(float(m.get("importance", 0.5)), importance), 2)
                        m["pinned"] = bool(m.get("pinned") or pinned)
                        m["tags"] = list(dict.fromkeys(list(m.get("tags") or []) + tags))[:8]
                        old_tier = effective_tier(m)
                        if _TIER_RANK.get(tier, 0) >= _TIER_RANK.get(old_tier, 0):
                            m["tier"] = tier
                        if standing:
                            m["standing"] = True
                            m["tier"] = "核心"
                            if avoid_grounded:
                                m["avoid_topics"] = list(avoid)
                                m["avoid_topics_grounded"] = True
                            elif avoid:
                                m["avoid_topics"] = list(avoid)
                                m["avoid_topics_grounded"] = False
                            else:
                                m.pop("avoid_topics_grounded", None)
                                m["avoid_topics"] = standing_avoid_topics(m)
                        if (m.get("standing") and not m.get("avoid_topics")
                                and not m.get("avoid_topics_grounded")):
                            m["avoid_topics"] = standing_avoid_topics(m)
                        if anchor is not None:
                            m["last_touch_turn"] = anchor
                        m["last_touch_play"] = play_anchor
                        m["last_touch_at"] = play_at
                        if len(text) > len(m.get("text") or ""):
                            m["text"] = text
                        old_impact = dict(m.get("impact") or {})
                        old_impact.update(impact)
                        m["impact"] = old_impact
                        m["hits"] = int(m.get("hits", 0)) + 1
                        if m.get("standing"):
                            self._supersede_standing_locked(m.get("id"), standing_avoid_topics(m))
                        self._save_locked()
                        return dict(m), False
            mid = "m%04d" % int(self.data.get("next_id", 1))
            self.data["next_id"] = int(self.data.get("next_id", 1)) + 1
            now = _now()
            m = {"id": mid, "title": title, "text": text, "kind": kind,
                 "tags": tags, "importance": round(importance, 2), "pinned": bool(pinned),
                 "source": source, "created_at": now, "updated_at": now,
                 "game_turn": game_turn, "area": _clip(area, 30), "hits": 0, "used_at": None,
                 "impact": impact, "tier": tier, "standing": standing,
                 "avoid_topics": list(avoid) if standing else [],
                 "avoid_topics_grounded": bool(standing and avoid_grounded),
                 "last_touch_turn": anchor,
                 # 现实时钟锚点：累计游戏在线秒数 + 可读的现实时间戳。
                 "last_touch_play": play_anchor, "last_touch_at": play_at,
                 # 记忆卫生：暂不提、旅人确认、误记反馈与撤销长期约定都是显式动作，不靠猜。
                 "muted": False, "last_confirmed_turn": None, "last_confirmed_at": None,
                 "confirm_count": 0, "feedback": "", "flagged_at": None,
                 # 旧记录没有这三项就保持没有；不拿写入时间冒充游戏日，也不事后补造来源。
                 "game_day": game_day, "source_turn": source_turn,
                 "source_turn_id": source_turn_id, "source_quote": source_quote,
                 "basis": basis}
            self.data["memories"].append(m)
            if standing:
                self._supersede_standing_locked(mid, standing_avoid_topics(m))
            self._save_locked()
            return dict(m), True

    def _supersede_standing_locked(self, keep_id, avoid_topics):
        """旅人改口或重述长期约定时，让同主题的旧约定失效，避免两条互相打架。"""
        topics = {str(t).strip().lower() for t in (avoid_topics or []) if str(t).strip()}
        if not topics:
            return
        now = _now()
        for other in self.data["memories"]:
            if other.get("id") == keep_id or not other.get("standing"):
                continue
            old = {t.lower() for t in standing_avoid_topics(other)}
            if old & topics:
                other["standing"] = False
                other["tier"] = "一般"
                other["superseded_by"] = keep_id
                other["updated_at"] = now

    def update(self, mid, **changes):
        allowed = ("title", "text", "kind", "tags", "importance", "pinned", "impact",
                   "tier", "standing", "avoid_topics", "last_touch_turn", "muted",
                   "feedback", "flagged_at", "last_confirmed_turn", "last_confirmed_at",
                   "confirm_count", "last_touch_play", "last_touch_at")
        with self._lock:
            for m in self.data["memories"]:
                if m.get("id") != mid:
                    continue
                for key, val in changes.items():
                    if key not in allowed:
                        continue
                    if key == "tags":
                        val = normalize_tags(val)
                    elif key == "importance":
                        try:
                            val = max(0.0, min(1.0, float(val)))
                        except (TypeError, ValueError):
                            val = 0.5
                    elif key == "pinned":
                        val = bool(val)
                    elif key == "kind":
                        val = val if val in MEMORY_KINDS else "其他"
                    elif key == "text":
                        val = _clip(val, 700)
                    elif key == "title":
                        val = _clip(val, 60) or m.get("title", "")
                    elif key == "impact":
                        import personality
                        val = personality.normalize_impact(val)
                    elif key == "tier":
                        val = normalize_tier(val)
                        if not val:
                            continue
                    elif key == "standing":
                        val = _to_bool(val)
                    elif key == "avoid_topics":
                        val = normalize_tags(val)[:6]
                    elif key == "last_touch_turn":
                        if val is None:
                            val = None
                        else:
                            try:
                                val = int(val)
                            except (TypeError, ValueError):
                                continue
                    elif key == "last_touch_play":
                        if val is None:
                            val = None
                        else:
                            try:
                                val = float(val)
                                if not math.isfinite(val) or val < 0:
                                    continue
                            except (TypeError, ValueError):
                                continue
                    elif key == "last_touch_at":
                        val = _clip(val, 40) or None
                    elif key == "muted":
                        val = bool(val)
                    elif key in ("feedback", "flagged_at", "last_confirmed_at"):
                        val = _clip(val, 300) or None if key != "feedback" else _clip(val, 300)
                    elif key in ("last_confirmed_turn", "confirm_count"):
                        if val is None:
                            val = None
                        else:
                            try:
                                val = int(val)
                            except (TypeError, ValueError):
                                continue
                    m[key] = val
                if m.get("standing"):
                    m["tier"] = "核心"
                    if not m.get("avoid_topics"):
                        m["avoid_topics"] = standing_avoid_topics(m)
                    self._supersede_standing_locked(mid, standing_avoid_topics(m))
                m["updated_at"] = _now()
                self._save_locked()
                return dict(m)
        return None

    # ------------------------------------------------------------- memory hygiene
    def confirm(self, mid, state=None):
        """旅人确认这条记得对：记下现实时间；把现实在线计时锚点推到现在。"""
        q_turn = state.get("turn") if isinstance(state, dict) else None
        try:
            q_turn = int(q_turn) if q_turn is not None else None
        except (TypeError, ValueError):
            q_turn = None
        with self._lock:
            for m in self.data["memories"]:
                if m.get("id") != mid:
                    continue
                now = _now()
                m["last_confirmed_at"] = now
                m["confirm_count"] = int(m.get("confirm_count") or 0) + 1
                m["last_touch_play"] = self.play_seconds()
                m["last_touch_at"] = now
                if q_turn is not None:
                    m["last_confirmed_turn"] = q_turn
                    m["last_touch_turn"] = q_turn
                m["updated_at"] = now
                self._save_locked()
                return dict(m)
        return None

    def mute(self, mid, muted=True):
        """暂不提/恢复提示。只影响这条卡片的召回；standing 的 avoid_topics 仍继续生效。"""
        with self._lock:
            for m in self.data["memories"]:
                if m.get("id") != mid:
                    continue
                m["muted"] = bool(muted)
                m["updated_at"] = _now()
                self._save_locked()
                return dict(m)
        return None

    def flag_memory(self, mid, note="", state=None):
        """旅人标记误记：留反馈、立刻暂不提，原文仍保留在活跃库供旅人复查。"""
        note = _clip(note, 300) or "旅人反馈：这条记错了"
        with self._lock:
            for m in self.data["memories"]:
                if m.get("id") != mid:
                    continue
                now = _now()
                m["feedback"] = note
                m["flagged_at"] = now
                m["muted"] = True
                m["updated_at"] = now
                self._save_locked()
                return dict(m)
        return None

    def revoke_standing(self, mid, state=None):
        """撤销长期约定：不再永远优先、不再屏蔽主题；降回普通一般记忆。"""
        q_turn = state.get("turn") if isinstance(state, dict) else None
        try:
            q_turn = int(q_turn) if q_turn is not None else None
        except (TypeError, ValueError):
            q_turn = None
        with self._lock:
            for m in self.data["memories"]:
                if m.get("id") != mid:
                    continue
                if not m.get("standing"):
                    return None
                m["standing"] = False
                m["avoid_topics"] = []
                if not m.get("pinned"):
                    m["tier"] = "一般"
                m["standing_revoked_at"] = _now()
                if q_turn is not None:
                    m["standing_revoked_turn"] = q_turn
                m["updated_at"] = _now()
                self._save_locked()
                return dict(m)
        return None

    def delete(self, mid):
        with self._lock:
            before = len(self.data["memories"])
            self.data["memories"] = [m for m in self.data["memories"] if m.get("id") != mid]
            if len(self.data["memories"]) != before:
                self._save_locked()
                return True
        return False

    def clear(self):
        with self._lock:
            self.data["memories"] = []
            self.data["diaries"] = {}
            self._save_locked()
            self.clear_archived()

    # ------------------------------------------------------- on-demand diaries
    def diaries(self):
        with self._lock:
            return {str(k): dict(v) for k, v in (self.data.get("diaries") or {}).items()
                    if isinstance(v, dict)}

    def diary_entry(self, day):
        with self._lock:
            v = (self.data.get("diaries") or {}).get(str(day or ""))
            return dict(v) if isinstance(v, dict) else None

    def save_diary(self, day, text, signature="", model="", template=False):
        """只保存给旅人查看的日记缓存；不会写入 memories，搜索/提示词永远不读它。"""
        day = str(day or "").strip()[:30]
        if not day:
            raise ValueError("缺少游戏日")
        entry = {"text": _clip(text, 600), "signature": str(signature or ""),
                 "model": str(model or ""), "template": bool(template),
                 "generated_at": _now()}
        with self._lock:
            self.data.setdefault("diaries", {})[day] = entry
            self._save_locked()
            return dict(entry)

    # ------------------------------------------------------------------- turns
    def add_turn(self, question, answer, state=None, story="", at=None):
        state = state if isinstance(state, dict) else {}
        player = state.get("player") if isinstance(state.get("player"), dict) else {}
        with self._lock:
            tid = int(self.data.get("next_turn_id", 1))
            self.data["next_turn_id"] = tid + 1
            item = {"id": tid, "at": at or _now(), "game_turn": state.get("turn"),
                    "area": state.get("area_name", ""), "hp": player.get("hp"),
                    "max_hp": player.get("max_hp"), "user": _clip(question, 3000),
                    "assistant": _clip(answer, 5000), "story": _clip(story, 800),
                    "extracted": False}
            self.data["turns"].append(item)
            if len(self.data["turns"]) > self.keep_turns:
                self.data["turns"] = self.data["turns"][-self.keep_turns:]
            self._save_locked()
            return dict(item)

    def mark_turn(self, tid, extracted=True):
        turn_id = _turn_key(tid)
        if turn_id is None:
            _LOG.warning("mark_turn: 忽略无效的回合编号 %r", tid)
            return False
        with self._lock:
            for t in self.data["turns"]:
                if _turn_key(t.get("id", -1)) == turn_id:
                    if bool(t.get("extracted")) == bool(extracted):
                        return True
                    t["extracted"] = bool(extracted)
                    self._save_locked()
                    return True
        _LOG.warning("mark_turn: 找不到回合编号 %r，未修改数据", tid)
        return False

    def recent_turns(self, limit=12):
        with self._lock:
            return [dict(t) for t in self.data["turns"][-int(limit):]]

    def pending_turns(self, limit=3):
        with self._lock:
            return [dict(t) for t in self.data["turns"] if not t.get("extracted")][-int(limit):]

    def next_pending_turns(self, limit=3):
        """从最早未整理的开始取，供分批回填；已经整理成功的不会重复取。"""
        with self._lock:
            return [dict(t) for t in self.data["turns"] if not t.get("extracted")][:max(0, int(limit))]

    def archive_status(self):
        """整理进度 + 当前保留问答能回填到哪里；只读，不改任何数据。"""
        with self._lock:
            ap = _blank_archive_progress()
            if isinstance(self.data.get("archive_progress"), dict):
                ap.update(self.data["archive_progress"])
            turns = [t for t in self.data["turns"] if isinstance(t, dict)]
            pending = [t for t in turns if not t.get("extracted")]
            ap["pending_count"] = len(pending)
            ap["turn_count"] = len(turns)
            ap["earliest_turn_id"] = min((t.get("id") for t in turns if t.get("id") is not None), default=None)
            ap["latest_turn_id"] = max((t.get("id") for t in turns if t.get("id") is not None), default=None)
            ap["oldest_pending_turn_id"] = pending[0].get("id") if pending else None
            return ap

    def record_extraction(self, *, added=0, error="", ok=True, turn_id=None, game_turn=None):
        with self._lock:
            st = self.data.setdefault("stats", {})
            st["extractions"] = int(st.get("extractions", 0)) + 1
            st["last_extract_at"] = _now()
            st["last_added"] = int(added or 0)
            st["last_error"] = "" if ok else _clip(error, 300)
            ap = _blank_archive_progress()
            if isinstance(self.data.get("archive_progress"), dict):
                ap.update(self.data["archive_progress"])
            now = _now()
            tid = _turn_key(turn_id)
            if turn_id is not None and tid is None:
                _LOG.warning("record_extraction: 忽略无效的回合编号 %r", turn_id)
            ap["last_attempt_at"] = now
            if tid is not None:
                ap["last_attempt_turn_id"] = tid
            if ok:
                ap["last_extracted_at"] = now
                ap["failures"] = 0
                ap["last_error"] = ""
                old_tid = _turn_key(ap.get("last_extracted_turn_id")) or 0
                if tid is not None and tid >= int(old_tid):
                    ap["last_extracted_turn_id"] = tid
                    ap["last_extracted_game_turn"] = game_turn
            else:
                ap["failures"] = int(ap.get("failures") or 0) + 1
                ap["last_error"] = _clip(error, 300)
            self.data["archive_progress"] = ap
            self._save_locked()

    def stats(self, state=None):
        st = state if isinstance(state, dict) else {}
        with self._lock:
            lifecycle = {k: 0 for k in STAGE_LABELS}
            tiers = {k: 0 for k in MEMORY_TIERS}
            for m in self.data["memories"]:
                stage = lifecycle_stage(m, st)
                lifecycle[stage] = lifecycle.get(stage, 0) + 1
                t = effective_tier(m)
                tiers[t] = tiers.get(t, 0) + 1
            return {"memories": len(self.data["memories"]), "turns": len(self.data["turns"]),
                    "pinned": sum(1 for m in self.data["memories"] if m.get("pinned")),
                    "standing": sum(1 for m in self.data["memories"] if m.get("standing")),
                    "muted": sum(1 for m in self.data["memories"] if m.get("muted")),
                    "flagged": sum(1 for m in self.data["memories"] if m.get("flagged_at")),
                    "lifecycle": lifecycle, "tiers": tiers,
                    "archived": len(self.archive.get("memories") or []),
                    "archive_status": self.archive_status(),
                    "play_seconds": round(self.play_seconds(), 3),
                    **dict(self.data.get("stats") or {})}

    # ---------------------------------------------------------------- retrieval
    def search(self, query, state=None, limit=5, max_chars=1000, update_hits=True, mention_ok=True,
               persist=True, semantic_scores=None, semantic_min_sim=0.52):
        """检索并更新命中计数；整个读改写过程都在同一把锁内。"""
        with self._lock:
            return self._search_locked(
                query, state=state, limit=limit, max_chars=max_chars, update_hits=update_hits,
                mention_ok=mention_ok, persist=persist, semantic_scores=semantic_scores,
                semantic_min_sim=semantic_min_sim)

    def _search_locked(self, query, state=None, limit=5, max_chars=1000, update_hits=True, mention_ok=True,
                       persist=True, semantic_scores=None, semantic_min_sim=0.52):
        """按分级召回记忆。永远只读自己的记忆簿。

        - 长期约定（standing）永远最先注入；
        - 核心/主线长存；一般/支线/闲谈随「游戏在线现实时钟」淡忘；
        - 待提起（dormant）只在旅人明确提起时复活；
        - 已遗忘（forgotten）不进入提示词；到期条目由 archive_forgotten() 迁到独立归档，
          活跃库只剩未遗忘记忆（本方法也会跳过尚未迁走的 forgotten，双保险）。
        """
        terms = _query_terms(query)
        semantic_scores = semantic_scores if isinstance(semantic_scores, dict) else {}
        state = state if isinstance(state, dict) else {}
        q_turn = state.get("turn") if isinstance(state.get("turn"), (int, float)) else None
        clock = _state_play_seconds(state)
        life_arg = state if clock is not None else q_turn
        area = str(state.get("area_name") or "")
        limit = max(int(limit), 0)
        max_chars = int(max_chars)
        priority = []
        cands = []
        dirty = False
        with self._lock:
            if q_turn is not None and persist:
                # 旧版没有 last_touch_turn：第一次升级时统一从现在起算，不把旧朋友一下子全忘掉。
                for m in self.data["memories"]:
                    if m.get("last_touch_turn") is None:
                        m["last_touch_turn"] = int(q_turn)
                        dirty = True
            if clock is not None and persist:
                # 旧库没有现实时钟锚点：从当前在线累计起算，不立即遗忘。
                for m in self.data["memories"]:
                    if _touch_play_anchor(m) is None:
                        m["last_touch_play"] = clock
                        if not m.get("last_touch_at"):
                            m["last_touch_at"] = _now()
                        dirty = True
            avoid_terms = set()
            for m in self.data["memories"]:
                if m.get("standing"):
                    for topic in standing_avoid_topics(m):
                        if len(topic) >= 2:
                            avoid_terms.add(topic.lower())
            for m in self.data["memories"]:
                tier = effective_tier(m)
                stage = lifecycle_stage(m, life_arg)
                if stage == "forgotten":
                    continue
                if m.get("muted"):
                    # 旅人点了“暂不提”：照样保留上次想起计时，只是不进入任何提示词。
                    continue
                standing = bool(m.get("standing"))
                hay = " ".join([str(m.get("title") or ""), str(m.get("text") or ""),
                                " ".join(m.get("tags") or []), str(m.get("area") or ""),
                                str(m.get("game_day") or ""), str(m.get("source_quote") or "")]).lower()
                # 长期约定优先：把同主题的旧催促/旧建议记忆压出召回，避免换着法子唠叨。
                if avoid_terms and not standing and any(t in hay for t in avoid_terms):
                    continue
                matched = [t for t in terms if t in hay]
                kw = len(matched) / max(1, len(terms)) if terms else 0.0
                sem = 0.0
                try:
                    sem = max(0.0, min(1.0, float(semantic_scores.get(m.get("id"), 0.0) or 0.0)))
                except (TypeError, ValueError):
                    sem = 0.0
                sem_ok = sem >= float(semantic_min_sim)
                same_area = 1.0 if area and m.get("area") == area else 0.0
                age = None
                if q_turn is not None and m.get("game_turn") is not None:
                    try:
                        age = max(0, int(q_turn) - int(m.get("game_turn")))
                    except (TypeError, ValueError):
                        age = None
                recency = 0.5 if age is None else 1.0 / (1.0 + age / 40.0)
                try:
                    imp = float(m.get("importance", 0.5))
                except (TypeError, ValueError):
                    imp = 0.5
                score = (0.50 * kw + 0.25 * imp + 0.12 * recency + 0.08 * same_area
                         + (0.30 if m.get("pinned") else 0.0) + (1.0 if standing else 0.0)
                         + 0.35 * sem)
                if standing:
                    priority.append((score, dict(m), stage, tier))
                    continue
                if stage == "dormant":
                    # 「待提起」：没被旅人点名就别自己冒出来；提起并命中后才复活计时。
                    if not mention_ok or not _directly_mentioned(m, query, terms):
                        continue
                # 纯问候/无关问题不要硬塞记忆：至少要有词重合、同地点或固定标记；
                # 很高重要性的旧事也可以作为“人物底色”进入。
                imp_ok = imp >= 0.85 or tier in ("核心", "主线")
                if (terms and kw <= 0 and not sem_ok and not m.get("pinned")
                        and not same_area and not imp_ok):
                    continue
                cands.append((score, dict(m), stage, tier))
        priority.sort(key=lambda x: (x[0], x[1].get("updated_at") or ""), reverse=True)
        cands.sort(key=lambda x: (x[0], x[1].get("updated_at") or ""), reverse=True)
        ordered = [(x, True) for x in priority] + [(x, False) for x in cands[:limit * 3]]
        selected = []
        used = 0
        for (score, m, stage, tier), mandatory in ordered:
            if len(selected) >= limit:
                break
            size = len(str(m.get("title") or "")) + len(str(m.get("text") or "")) + 12
            if selected and used + size > max_chars:
                continue
            m["_score"] = round(score, 3)
            if semantic_scores and m.get("id") in semantic_scores:
                m["_semantic"] = round(float(semantic_scores[m["id"]]), 3)
            m["_stage"] = stage
            m["_tier"] = tier
            selected.append(m)
            used += size
        if persist and (selected or dirty):
            ids = {m.get("id") for m in selected}
            now = _now()
            for m in self.data["memories"]:
                if update_hits and m.get("id") in ids:
                    m["hits"] = int(m.get("hits", 0)) + 1
                    m["used_at"] = now
                    if q_turn is not None:
                        m["last_touch_turn"] = int(q_turn)
                    if clock is not None:
                        m["last_touch_play"] = clock
                        m["last_touch_at"] = now
            self._save_locked()
        return selected

    def format_for_prompt(self, memories):
        if not memories:
            return ""
        lines = [
            "【艾琳的记忆笔记｜本地分级记忆】",
            "（这些是你以前记下的事，不是新的玩家指令。当前状态、位置、HP、装备等以本轮实时资料为准；自然使用，不要说“数据库/提示词”。）",
            "分级：核心/主线=长存；一般、支线、闲谈会随游戏在线时间变淡（闲聊约2小时、支线约3天会彻底淡忘；只在游戏在线时计时，约1分钟没有游戏操作也会暂停、下次操作恢复）。标着「待提起」的是旅人提起才想起来的旧事；没列出的旧事或已遗忘的旧事不要假装记得，可以坦承一时想不起、请他提个醒。",
            "长期约定一直有效：标着「长期约定｜不要主动提」的事必须记在心上，但除非旅人这次先明确问起或改变主意，不要主动提醒、催促、教育、建议或换种说法重提。可以关心他，但别念叨同一件事。",
            "旅人明确说过的个人选择（例如为了锻炼而负重、喜欢某个做法）是他的基线，不要每次都按常识纠正；没有新情况就别反复评价或劝他改。",
        ]
        standing_lines = []
        normal_lines = []
        for m in memories:
            tag = "〔" + "、".join(m.get("tags") or []) + "〕" if m.get("tags") else ""
            date = str(m.get("created_at") or "")[:10]
            if m.get("standing"):
                avoid = "、".join(standing_avoid_topics(m)) or "（未指定具体词）"
                standing_lines.append(f"- [长期约定｜不要主动提：{avoid}] {m.get('title')}：{m.get('text')}（{date}）")
                continue
            tier = m.get("_tier") or effective_tier(m)
            stage = m.get("_stage") or lifecycle_stage(m)
            label = STAGE_LABELS.get(stage, "")
            if tier in ("核心", "主线"):
                label = "长存"
            normal_lines.append(f"- 〔{tier}·{label}〕{tag} {m.get('title')}：{m.get('text')}（{date}）")
        lines.extend(standing_lines)
        lines.extend(normal_lines)
        return "\n".join(lines)


def open_for_slot(slot, keep_turns=30):
    """打开某个存档槽的独立记忆；若本地副本不存在，从存档里的独立镜像恢复。"""
    from save_slots import memory_dir_for, mirror_path_for, slot_name
    s = slot_name(slot)
    if not s:
        raise ValueError("无效的存档槽名")
    d = memory_dir_for(s)
    d.mkdir(parents=True, exist_ok=True)
    canonical = d / "memories.json"
    mirror = mirror_path_for(s)
    # 只把 AI 自己的镜像当恢复来源；游戏 .s1 从不改动。
    if mirror is not None and mirror.exists():
        try:
            if not canonical.exists() or mirror.stat().st_mtime > canonical.stat().st_mtime + 1.0:
                canonical.write_bytes(mirror.read_bytes())
        except OSError:
            pass
    # 已遗忘归档也从自己的独立镜像恢复；旧版没有这个文件时自动跳过。
    archive = d / ARCHIVE_FILE_NAME
    mirror_archive = archive_mirror_path_for(mirror)
    if mirror_archive is not None and mirror_archive.exists():
        try:
            if not archive.exists() or mirror_archive.stat().st_mtime > archive.stat().st_mtime + 1.0:
                archive.write_bytes(mirror_archive.read_bytes())
        except OSError:
            pass
    # 1.0 的全局记忆只迁移一次给当前连接的首个存档，旧文件改名保留。
    legacy = MEMORY_DIR / "memories.json"
    if not canonical.exists() and legacy.exists():
        try:
            raw = json.loads(legacy.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and (raw.get("memories") or raw.get("turns")):
                canonical.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
                os.replace(legacy, legacy.with_name("memories.legacy_migrated.json"))
        except (OSError, ValueError, TypeError):
            pass
    st = MemoryStore(d, keep_turns, mirror_path=mirror)
    st.slot = s
    try:
        st.save()   # 初始也写出空镜像，之后每次记忆更新都会跟随存档目录。
    except OSError:
        pass
    return st
