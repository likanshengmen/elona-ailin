# -*- coding: utf-8 -*-
"""艾琳的 Live2D 表演决策层（不依赖 Tkinter，可在无界面环境测试）。

职责：
* 只在已启用且已取得桌宠能力时生成一段临时系统提示词；
* 从 AI 原始回答末尾解析表演标记，清洗正文，并把显示名映射为桌宠 id；
* 管理短生命周期的后台查询/动作线程；人工选择优先于尚未发出的旧 AI 指令；
* 不保存任何记忆，不把原文或 token 发到网络。
"""
from __future__ import annotations

import json
import re
import threading
import time
import uuid
from dataclasses import dataclass

import live2d_link


MARKER_OPEN = "[[L2D:"
REFRESH_INTERVAL = 3.0          # 已连接时重新查询能力的间隔
FAIL_BACKOFF = (0.3, 0.6, 1.2, 2.0, 3.0)
_ALLOWED_FIELDS = ("expression", "motion")
_BEAT_FIELDS = ("expression", "motion")
MAX_PERFORMANCE_BEATS = 6
_MISSING = object()
_DUPLICATE = object()


@dataclass(frozen=True)
class PerformanceBeat:
    """分句表演中的一步；空白的字段表示这一句沿用之前的表情/动作。"""
    expression: object = None
    motion: object = None


@dataclass(frozen=True)
class ParsedPerformance:
    """parse_reply 的结果：text 永远是可以直接展示/存历史的干净正文。"""
    text: str
    expression: object = None
    motion: object = None
    beats: tuple = ()


def capability_names(capabilities):
    """返回 ({表情显示名}, {动作显示名})；非法结构当作没有能力。"""
    expressions, motions = set(), set()
    if not isinstance(capabilities, dict):
        return expressions, motions
    for key, target in (("expressions", expressions), ("motions", motions)):
        items = capabilities.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            if isinstance(item, dict):
                name = item.get("name")
                if isinstance(name, str) and name:
                    target.add(name)
    return expressions, motions


def build_performance_prompt(capabilities):
    """根据桌宠实际返回的 name 生成动态提示词；没有可用项时返回空串。

    不在这里检查 enabled/connected，由 Live2DDirector.prompt_for_ai 负责。
    """
    expressions, motions = capability_names(capabilities)
    if not expressions and not motions:
        return ""
    # 保留桌宠返回的原始顺序（set 只为查找）；提示词只列 name，不列 id。
    caps = capabilities if isinstance(capabilities, dict) else {}
    expr_names = []
    motion_names = []
    for item in caps.get("expressions", []) or []:
        if isinstance(item, dict) and item.get("name") in expressions and item["name"] not in expr_names:
            expr_names.append(item["name"])
    for item in caps.get("motions", []) or []:
        if isinstance(item, dict) and item.get("name") in motions and item["name"] not in motion_names:
            motion_names.append(item["name"])
    lines = [
        "【Live2D 桌宠表演（可选）】",
        "除了正常回复，你可以在整条回复的最后另起一行，附加且仅附加一条表演标记：",
        '[[L2D:{"expression":"某个表情名","motion":"某个动作名"}]]',
        "- expression 和 motion 可以只写一个，也可以都写，但不能同时为空；每个字段最多一个值。",
        "- 只能选下面实际可用的名称，不能编造、不能把 PNG 文件名当作动作、不要新增其它字段。",
        "- 只要没有合适的表演就不写标记，不要每句话都强行配动作。正文仍按平时的语气和长度回答。",
        "- 标记是后台指令，不是正文。不要向用户解释它，不要在普通回答里重复展示它。",
        "- 如果回复有两到六句、想逐句换表情或动作，仍只用这一条标记，改成下面的分句写法：",
        '[[L2D:{"beats":[{"expression":"第一句的表情","motion":"第一句的动作"},{"expression":"第二句的表情"},"…"]}]]',
        "  beats 的第 1 项对应第 1 个完整句子，以此类推；这里只是格式示例，不能写省略号，必须写完整数组。",
        "  不想让某句换表情或动作就把该项写成 {}，沿用上一句；逐句表演时中文正文和 [[JA]] 后的日语稿都要每句用句末标点，且句数等于 beats 的条数（2到6）。",
        "  如果句数对不上、只表演一次，或拿不准，就继续用上面的整体写法，不要硬凑。",
    ]
    if expr_names:
        lines.append("当前可用表情：" + "、".join(expr_names))
    if motion_names:
        lines.append("当前可用动作：" + "、".join(motion_names))
    return "\n".join(lines)


def _quoted_token(text, start):
    """从引号处读取一个字符串字面量，返回 (内容, 结束位置)；失败返回 (None, 原位置)。"""
    if start >= len(text) or text[start] not in ('"', "'"):
        return None, start
    quote = text[start]
    i = start + 1
    out = []
    while i < len(text):
        ch = text[i]
        if ch == "\\":
            if i + 1 >= len(text):
                return None, start
            nxt = text[i + 1]
            if nxt == "u" and i + 5 < len(text):
                try:
                    out.append(chr(int(text[i + 2:i + 6], 16)))
                except ValueError:
                    return None, start
                i += 6
                continue
            escapes = {'"': '"', "'": "'", "\\": "\\", "/": "/", "b": "\b",
                       "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
            if nxt in escapes:
                out.append(escapes[nxt])
                i += 2
                continue
            # 非法转义就原样保留后面的字符，尽量不让整段解析崩掉。
            out.append(nxt)
            i += 2
            continue
        if ch == quote:
            return "".join(out), i + 1
        out.append(ch)
        i += 1
    return None, start


def _skip_value(text, start):
    """跳过一个不是字符串的（可能是嵌套对象/数组或垃圾）值，停在逗号或顶层右花括号。"""
    i = start
    depth = 0
    quote = None
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch in "[{":
            depth += 1
        elif ch == "]":
            if depth > 0:
                depth -= 1
        elif ch == "}":
            if depth == 0:
                return i
            depth -= 1
        elif ch == "," and depth == 0:
            return i
        i += 1
    return i


def _scan_fields(inner):
    """宽松地扫出标记对象顶层的字符串字段，供坏 JSON 时尽量抢救有效字段。

    这不是 eval：只支持字段名/字符串字面量，未知字段和非字符串值直接跳过。
    重复字段视为无效（每个字段最多一个值）。
    """
    fields = {}
    if not isinstance(inner, str):
        return fields
    start = inner.find("{")
    if start < 0:
        return fields
    i = start + 1
    n = len(inner)
    while i < n:
        while i < n and (inner[i].isspace() or inner[i] == ","):
            i += 1
        if i >= n or inner[i] == "}":
            break
        # 字段名：双引号、单引号或裸标识符都容忍。
        if inner[i] in ('"', "'"):
            key, after = _quoted_token(inner, i)
            if key is None:
                i += 1
                continue
            i = after
        else:
            match = re.match(r"[A-Za-z_][A-Za-z0-9_]*", inner[i:])
            if not match:
                i += 1
                continue
            key = match.group(0)
            i += len(key)
        while i < n and inner[i].isspace():
            i += 1
        if i >= n or inner[i] != ":":
            # 缺冒号：跳到下一个可能的分隔处继续找，不抛异常。
            nxt = inner.find(",", i)
            if nxt < 0:
                break
            i = nxt + 1
            continue
        i += 1
        while i < n and inner[i].isspace():
            i += 1
        if i >= n:
            break
        if inner[i] in ('"', "'"):
            value, after = _quoted_token(inner, i)
            if value is None:
                break
            i = after
        else:
            i = _skip_value(inner, i)
            value = None
        if key in _ALLOWED_FIELDS:
            if key in fields:
                fields[key] = _DUPLICATE
            else:
                fields[key] = value
        # 值后允许逗号、右花括号、空白；其它杂字跳过直到分隔符。
        while i < n and inner[i] not in (",", "}"):
            i += 1
    return fields


class _JSONObject(dict):
    """保留顶层重复键信息的小字典；只用于执行严格 JSON 解析。"""

    def __init__(self, pairs):
        super().__init__()
        self.duplicate_keys = set()
        for key, value in pairs:
            if key in self:
                self.duplicate_keys.add(key)
            self[key] = value


def _strict_fields(inner):
    """严格 JSON 优先；返回 (fields, ok)。顶层重复字段通过 duplicate_keys 暴露。"""
    try:
        obj = json.loads(inner.strip(), object_pairs_hook=_JSONObject)
    except (ValueError, TypeError):
        return None, False
    if not isinstance(obj, dict):
        return None, False
    return obj, True


def _parse_beats(value, allowed_expr, allowed_motion):
    """只接受 2–6 个对象的列表；未知字段忽略，编造的名字单独丢弃。"""
    if not isinstance(value, list) or not 2 <= len(value) <= MAX_PERFORMANCE_BEATS:
        return ()
    beats = []
    for item in value:
        if not isinstance(item, dict):
            return ()
        if isinstance(item, _JSONObject) and getattr(item, "duplicate_keys", set()):
            return ()
        expr = _valid_name(item.get("expression"), allowed_expr) if "expression" in item else None
        motion = _valid_name(item.get("motion"), allowed_motion) if "motion" in item else None
        beats.append(PerformanceBeat(expression=expr, motion=motion))
    if not any(b.expression is not None or b.motion is not None for b in beats):
        return ()
    return tuple(beats)


def _marker_end(raw, start):
    """返回从 start 开始的标记应当清理到的位置。

    正常标记按字符串/花括号/方括号层级寻找最外层的 ``]]``，这样合法显示名里
    即使含有 ``]``、``]]`` 也不会把标记截断而留下残片。坏 JSON 或未闭合标记
    则退回到第一个 ``]]``；若其后只剩多余的右方括号则一并吞掉。找不到任何
    结束时清理到文本末尾（未闭合标记不能原样露给用户）。
    """
    content = start + len(MARKER_OPEN)
    n = len(raw)
    stack = []
    quote = None
    i = content
    while i < n:
        ch = raw[i]
        if quote is not None:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in ('"', "'"):
            quote = ch
            i += 1
            continue
        if ch == "]" and not stack and raw.startswith("]]", i):
            return i + 2
        if ch in "[{":
            stack.append(ch)
        elif ch == "]" and stack and stack[-1] == "[":
            stack.pop()
        elif ch == "}" and stack and stack[-1] == "{":
            stack.pop()
        i += 1
    legacy = raw.find("]]", content)
    if legacy < 0:
        return n
    # 只有括号未闭合等坏结构才会走到这里。标记位于末尾且余下只有多余 ``]`` 时
    # 全部清理，避免像 ["担心"] 这样的坏对象留下一个方括号残片。
    tail_end = len(raw.rstrip())
    if (tail_end >= content + 2 and raw[tail_end - 2:tail_end] == "]]"
            and all(ch in "] \t\r\n" for ch in raw[legacy + 2:tail_end])):
        return tail_end
    return legacy + 2


def _marker_spans(raw):
    """找出所有形似 L2D 标记的区间（含坏 JSON / 缺闭合），仅用于从可见正文去掉。"""
    spans = []
    i = 0
    while True:
        start = raw.find(MARKER_OPEN, i)
        if start < 0:
            break
        end = _marker_end(raw, start)
        spans.append((start, end))
        if end <= start:
            i = start + len(MARKER_OPEN)
        else:
            i = end
    return spans


def strip_marker_spans(raw):
    if not isinstance(raw, str):
        return ""
    spans = _marker_spans(raw)
    if not spans:
        return raw
    parts = []
    last = 0
    for start, end in spans:
        parts.append(raw[last:start])
        last = end
    parts.append(raw[last:])
    return "".join(parts)


def _trailing_inner(raw):
    """若原始回答的末尾是一段完整的 L2D 标记，返回括号内文本；否则返回 None。"""
    if not isinstance(raw, str):
        return None
    trimmed = raw.rstrip()
    last = trimmed.rfind(MARKER_OPEN)
    if last < 0 or not trimmed.endswith("]]"):
        return None
    # 只认一段标记，而且它必须正好结束在整条回复的末尾（不是截断出来的假结尾）。
    if _marker_end(trimmed, last) != len(trimmed):
        return None
    start = last + len(MARKER_OPEN)
    inner = trimmed[start:-2]
    # 规定：只认最后一段。括号内不应再出现另一个开始标记；合法的 JSON 字符串
    # 值可以含有 ]]（由 _marker_end 按字符串层级处理），不能粗暴拒绝。
    if MARKER_OPEN in inner:
        return None
    return inner


def _valid_name(value, allowed):
    if not isinstance(value, str):
        return None
    name = value.strip()
    return name if name in allowed else None


def parse_reply(raw, capabilities=None):
    """清洗一条 AI 原始回复，并验证末尾最后的表演标记。

    * 所有标记区间都从可见正文删除；只处理最后一段完整的末尾标记。
    * 只接受 expression/motion 两个字符串字段；名称必须是 capabilities 里的 name。
    * 坏 JSON / 多余字段 / 杂字时尽量从顶层抢救已知的字符串字段；无效字段单独丢弃。
    * 一次最多返回一个表情、一个动作；不会执行或保留任何动作队列。
    """
    raw = raw if isinstance(raw, str) else ""
    clean = strip_marker_spans(raw).strip()
    expression = motion = None
    beats = ()
    allowed_expr, allowed_motion = capability_names(capabilities)
    inner = _trailing_inner(raw)
    if inner is not None:
        fields, strict_ok = _strict_fields(inner)
        if strict_ok:
            # 严格 JSON 时也要限制为规定字段；未知字段自然被忽略。
            duplicates = getattr(fields, "duplicate_keys", set())
            strict_values = {}
            for key in _ALLOWED_FIELDS:
                if key in fields and key not in duplicates:
                    strict_values[key] = fields[key] if isinstance(fields[key], str) else _MISSING
            expression = _valid_name(strict_values.get("expression", _MISSING), allowed_expr)
            motion = _valid_name(strict_values.get("motion", _MISSING), allowed_motion)
            if "beats" in fields and "beats" not in duplicates:
                beats = _parse_beats(fields.get("beats"), allowed_expr, allowed_motion)
        else:
            scanned = _scan_fields(inner)
            value = scanned.get("expression", _MISSING)
            if value is not _MISSING and value is not _DUPLICATE:
                expression = _valid_name(value, allowed_expr)
            value = scanned.get("motion", _MISSING)
            if value is not _MISSING and value is not _DUPLICATE:
                motion = _valid_name(value, allowed_motion)
    return ParsedPerformance(text=clean, expression=expression, motion=motion, beats=beats)


def _public_ticket(ticket):
    keys = ("ticket_id", "kind", "target", "label", "origin", "status",
            "error_code", "request_id", "epoch")
    return {key: ticket.get(key) for key in keys}


class Live2DDirector:
    """主线程创建；tick/status/parse 在主线程调用，网络只在 daemon 线程。"""

    def __init__(self, config=None, link=None):
        self.config = live2d_link.normalize_config(
            config if config is not None else live2d_link.default_config())
        # 关闭时要能唤醒可能正在等条件的后台线程，因此使用 Condition；
        # 它的底层仍是可重入锁，同一线程内可安全调用会再次取锁的辅助方法。
        self._cond = threading.Condition(threading.RLock())
        self._link = link if link is not None else live2d_link.Live2DLink(self.config)
        self._closed = False
        self._started = False
        self._generation = 0
        self._revision = 0
        self._refreshing = False
        self._refresh_attempts = 0
        self._next_refresh_at = 0.0
        self._connected = False
        self._state = "disabled" if not self.config.get("enabled") else "connecting"
        self._capabilities = None
        self._error_code = None
        self._error_message = ""
        self._current_expression = None
        self._current_motion = None
        self._human_epoch = 0
        self._queue = []
        self._action_worker_alive = False
        self._threads = []
        self._notifications = []
        self._ticket_seq = 0
        self._interaction_cursor = 0

    # ------------------------------------------------------------- lifecycle
    def start(self):
        """允许后台健康检查；默认关闭时调用也不会启动任何线程。"""
        with self._cond:
            if self._closed:
                return
            self._started = True
            self._next_refresh_at = 0.0
        self.tick()

    def close(self, timeout=1.3):
        """停止接新工作并在有限时间内等待后台线程退出（均为 daemon，不留进程）。"""
        with self._cond:
            self._closed = True
            self._started = False
            self._generation += 1
            self._refreshing = False
            for ticket in self._queue:
                if ticket.get("status") == "queued":
                    ticket["status"] = "cancelled"
            self._queue.clear()
            threads = list(self._threads)
            self._cond.notify_all()
        deadline = time.monotonic() + max(0.0, float(timeout))
        for thread in threads:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if thread is not threading.current_thread():
                thread.join(remaining)

    def reload(self, config):
        """设置保存后调用：作废旧能力/旧基数的未发指令并立即重新连接。"""
        new_cfg = live2d_link.normalize_config(config)
        with self._cond:
            if self._closed:
                self.config = new_cfg
                return
            self.config = new_cfg
            self._link = live2d_link.Live2DLink(new_cfg)
            self._revision += 1
            self._generation += 1
            self._refreshing = False
            self._refresh_attempts = 0
            for ticket in self._queue:
                if ticket.get("status") == "queued":
                    ticket["status"] = "cancelled"
            self._queue = []
            # 保留最近一次真实取得的能力名，仅用于离线时按显示名尝试静态兜底/
            # 校验旧回答；未连接时绝不注入提示词、也绝不向桌宠发送动作。
            self._connected = False
            self._current_expression = None
            self._current_motion = None
            self._interaction_cursor = 0
            self._error_code = None
            self._error_message = ""
            self._state = "connecting" if new_cfg.get("enabled") else "disabled"
            self._next_refresh_at = 0.0
            self._notifications.append({"type": "state", "state": self._state})
        self.tick()

    def request_refresh(self, force=True):
        """立即安排一次能力查询；作废正在进行的旧查询结果（force 时）。"""
        with self._cond:
            if self._closed or not self.config.get("enabled"):
                return
            if force:
                self._generation += 1
                self._refreshing = False
            self._next_refresh_at = time.monotonic()
        self.tick()

    # -------------------------------------------------------------- utilities
    def is_connected(self):
        with self._cond:
            return bool(self._connected and not self._closed)

    def action_epoch(self):
        with self._cond:
            return self._human_epoch

    def interrupt(self):
        """人工改了静态表情但没有发 Live2D 动作时，也让尚未发送的旧 AI 票失效。"""
        with self._cond:
            self._human_epoch += 1
            for ticket in self._queue:
                if ticket.get("origin") == "ai" and ticket.get("status") == "queued":
                    ticket["status"] = "cancelled"

    def status_text(self):
        with self._cond:
            if self._closed:
                return "Live2D：已停止"
            if not self.config.get("enabled"):
                return "Live2D：未启用"
            if self._connected:
                model = ""
                if isinstance(self._capabilities, dict):
                    model = self._capabilities.get("model") or ""
                return "Live2D：已连接 · " + (model or "桌宠")
            if self._state == "connecting" and self._refreshing:
                return "Live2D：正在连接…"
            if self._error_code:
                label = live2d_link.describe_error(
                    {"ok": False, "error": {"code": self._error_code}})
                return "Live2D：未连接 · " + label
            return "Live2D：未连接"

    def snapshot(self):
        """给主线程 UI 的只读副本；不包含配置对象或 token。"""
        with self._cond:
            caps = self._capabilities if isinstance(self._capabilities, dict) else {}
            return {
                "enabled": bool(self.config.get("enabled")),
                "connected": bool(self._connected and not self._closed),
                "state": self._state,
                "status_text": self.status_text(),
                "model": caps.get("model", ""),
                "expressions": [dict(item) for item in caps.get("expressions", []) or []],
                "motions": [dict(item) for item in caps.get("motions", []) or []],
                "current_expression": self._current_expression,
                "current_motion": self._current_motion,
                "error_code": self._error_code,
            }

    def prompt_for_ai(self):
        """只在启用且已连接、确有可用项时返回动态说明；不写任何持久化状态。"""
        with self._cond:
            if (self._closed or not self.config.get("enabled")
                    or not self._connected or not isinstance(self._capabilities, dict)):
                return ""
            caps = {
                "expressions": [dict(item) for item in self._capabilities.get("expressions", [])],
                "motions": [dict(item) for item in self._capabilities.get("motions", [])],
            }
        return build_performance_prompt(caps)

    def parse_reply(self, raw):
        """用最近一次真实取得的能力清单验证；离线时保留清单仅作名称校验。"""
        with self._cond:
            caps = None
            if isinstance(self._capabilities, dict):
                caps = {
                    "expressions": [dict(item) for item in self._capabilities.get("expressions", [])],
                    "motions": [dict(item) for item in self._capabilities.get("motions", [])],
                }
        return parse_reply(raw, caps)

    def poll_events(self):
        """主线程取走状态/动作结果事件；事件不含请求头或 token。"""
        with self._cond:
            events = list(self._notifications)
            self._notifications = []
        return events

    # ------------------------------------------------------------- AI actions
    def _find_target(self, caps, kind, target):
        key = "expressions" if kind == "expression" else "motions"
        for item in (caps or {}).get(key, []) or []:
            if isinstance(item, dict) and item.get("id") == target:
                return item.get("name")
        return None

    def _find_id(self, caps, kind, name):
        key = "expressions" if kind == "expression" else "motions"
        for item in (caps or {}).get(key, []) or []:
            if isinstance(item, dict) and item.get("name") == name:
                return item.get("id")
        return None

    def _new_ticket(self, kind, target, label, origin, epoch=None):
        self._ticket_seq += 1
        return {
            "ticket_id": "l2d-%d-%s" % (self._ticket_seq, uuid.uuid4().hex[:8]),
            "kind": kind, "target": target, "label": label, "origin": origin,
            "status": "queued", "error_code": None, "request_id": None,
            "epoch": self._human_epoch if epoch is None else int(epoch),
        }

    def _start_action_worker_locked(self):
        if self._action_worker_alive or self._closed:
            return
        self._action_worker_alive = True
        thread = threading.Thread(target=self._action_loop, name="elina-l2d-action", daemon=True)
        self._threads.append(thread)
        thread.start()

    def _enqueue_ai(self, kind, target, label, epoch):
        self._queue.append(self._new_ticket(kind, target, label, "ai", epoch))

    def submit_ai_performance(self, performance, epoch=None):
        """把已解析、已按能力验证过的字段排队；返回实际排队的动作数（0~2）。"""
        if isinstance(performance, dict):
            expression = performance.get("expression")
            motion = performance.get("motion")
        else:
            expression = getattr(performance, "expression", None)
            motion = getattr(performance, "motion", None)
        with self._cond:
            if (self._closed or not self.config.get("enabled")
                    or not self._connected or not isinstance(self._capabilities, dict)):
                return 0
            if epoch is not None and epoch != self._human_epoch:
                return 0
            caps = self._capabilities
            started = 0
            for kind, name in (("expression", expression), ("motion", motion)):
                if not isinstance(name, str):
                    continue
                target = self._find_id(caps, kind, name)
                if target:
                    self._enqueue_ai(kind, target, name, self._human_epoch)
                    started += 1
            if started:
                self._start_action_worker_locked()
            return started

    # ---------------------------------------------------------- human actions
    def _human_enqueue_locked(self, kind, target, label):
        # 人工优先：递增代号会作废所有尚未发送的旧 AI 票；已经在飞的网络请求
        # 无法撤回，但人工票紧接在它后面发送，最终状态由人工决定。
        self._human_epoch += 1
        for ticket in self._queue:
            if ticket.get("origin") == "ai" and ticket.get("status") == "queued":
                ticket["status"] = "cancelled"
        ticket = self._new_ticket(kind, target, label, "human", self._human_epoch)
        self._queue.append(ticket)
        self._start_action_worker_locked()
        return True

    def human_action(self, kind, target=None):
        """菜单手选：kind=expression/motion 时 target 必须是当前能力里的 id；reset 无 target。"""
        with self._cond:
            if (self._closed or not self._connected
                    or not isinstance(self._capabilities, dict)):
                return False
            caps = self._capabilities
            if kind == "reset":
                return self._human_enqueue_locked("reset", None, "重置")
            if kind not in ("expression", "motion"):
                return False
            label = self._find_target(caps, kind, target)
            if not label:
                return False
            return self._human_enqueue_locked(kind, target, label)

    def cycle_human(self):
        """左键切换：优先循环桌宠报出的表情；没有表情时循环动作。"""
        with self._cond:
            if (self._closed or not self._connected
                    or not isinstance(self._capabilities, dict)):
                return False
            caps = self._capabilities
            choices = [item for item in caps.get("expressions", []) or []
                       if isinstance(item, dict) and item.get("id") and item.get("name")]
            current = self._current_expression
            kind = "expression"
            if not choices:
                choices = [item for item in caps.get("motions", []) or []
                           if isinstance(item, dict) and item.get("id") and item.get("name")]
                current = self._current_motion
                kind = "motion"
            if not choices:
                return False
            index = 0
            for pos, item in enumerate(choices):
                if item["name"] == current:
                    index = (pos + 1) % len(choices)
                    break
            chosen = choices[index]
            return self._human_enqueue_locked(kind, chosen["id"], chosen["name"])

    # ----------------------------------------------------------- refresh path
    def _plan_refresh_locked(self):
        if (not self._started or self._closed or self._refreshing
                or not self.config.get("enabled")):
            return None
        if time.monotonic() < self._next_refresh_at:
            return None
        self._refreshing = True
        self._generation += 1
        gen = self._generation
        link = self._link
        if not self._connected and self._state != "connecting":
            self._state = "connecting"
        thread = threading.Thread(target=self._refresh_worker, args=(gen, link),
                                  name="elina-l2d-info", daemon=True)
        self._threads.append(thread)
        thread.start()
        return gen

    def _finish_thread_locked(self, thread):
        try:
            self._threads.remove(thread)
        except ValueError:
            pass

    def _refresh_worker(self, gen, link):
        try:
            result = link.info()
            interactions = None
            if result.get("ok"):
                with self._cond:
                    cursor = self._interaction_cursor
                reader = getattr(link, "interactions", None)
                if callable(reader):
                    try:
                        interactions = reader(cursor)
                    except Exception:
                        interactions = None
            with self._cond:
                if self._closed or gen != self._generation:
                    return
                self._refreshing = False
                now = time.monotonic()
                if result.get("ok"):
                    changed = self._apply_capabilities_locked(result)
                    was_connected = self._connected
                    self._connected = True
                    self._state = "connected"
                    self._error_code = None
                    self._error_message = ""
                    self._refresh_attempts = 0
                    self._next_refresh_at = now + REFRESH_INTERVAL
                    if changed or not was_connected:
                        self._notifications.append({"type": "state", "state": "connected"})
                    if isinstance(interactions, dict) and interactions.get("ok"):
                        for event in interactions.get("events", []) or []:
                            try:
                                ident = int(event.get("id") or 0)
                            except (TypeError, ValueError):
                                continue
                            self._interaction_cursor = max(self._interaction_cursor, ident)
                            # Never replay stale caresses after reconnect.
                            if time.time() * 1000 - float(event.get("ts") or 0) > 12000:
                                continue
                            if event.get("kind") in ("poke", "pat", "drag"):
                                self._notifications.append({"type": "interaction", "event": dict(event)})
                        try:
                            self._interaction_cursor = max(self._interaction_cursor, int(interactions.get("latest") or 0))
                        except (TypeError, ValueError):
                            pass
                else:
                    err = result.get("error") if isinstance(result.get("error"), dict) else {}
                    self._connected = False
                    self._state = "offline"
                    self._error_code = err.get("code") or "unavailable"
                    self._error_message = str(err.get("message") or "")
                    attempts = self._refresh_attempts
                    self._refresh_attempts = attempts + 1
                    delay = FAIL_BACKOFF[min(attempts, len(FAIL_BACKOFF) - 1)]
                    self._next_refresh_at = now + min(REFRESH_INTERVAL, delay)
                    self._notifications.append({"type": "state", "state": "offline"})
        except Exception:
            # 决策层不让后台异常冒到 Tkinter；下次 tick 再重试。
            with self._cond:
                if not self._closed and gen == self._generation:
                    self._refreshing = False
                    self._connected = False
                    self._state = "offline"
                    self._error_code = "unavailable"
                    self._next_refresh_at = time.monotonic() + 1.0
        finally:
            with self._cond:
                self._finish_thread_locked(threading.current_thread())

    def _apply_capabilities_locked(self, caps):
        """替换能力清单；清单变了就作废尚未发送的旧 AI 票，保留人工选择。"""
        old = self._capabilities if isinstance(self._capabilities, dict) else {}
        signature = lambda c: (
            c.get("model"),
            tuple((x.get("id"), x.get("name")) for x in c.get("expressions", []) or []),
            tuple((x.get("id"), x.get("name")) for x in c.get("motions", []) or []),
        )
        changed = signature(old) != signature(caps)
        self._capabilities = {
            "model": caps.get("model") or "Live2D 桌宠",
            "expressions": [dict(x) for x in caps.get("expressions", []) or []],
            "motions": [dict(x) for x in caps.get("motions", []) or []],
        }
        if changed:
            for ticket in self._queue:
                if ticket.get("origin") == "ai" and ticket.get("status") == "queued":
                    ticket["status"] = "cancelled"
            if self._current_expression and not self._find_id(
                    self._capabilities, "expression", self._current_expression):
                self._current_expression = None
            if self._current_motion and not self._find_id(
                    self._capabilities, "motion", self._current_motion):
                self._current_motion = None
        return changed

    # ------------------------------------------------------------ action path
    def _mark_unavailable_locked(self, error_code, now):
        """动作遇到桌宠不可用：切回降级状态，并作废在途的旧能力查询。"""
        if error_code in ("unknown_target", "action_rejected", "invalid_request",
                          "request_mismatch", "model_switching", "model_not_ready"):
            # 连接还在，只是这次没有执行/能力可能变了：尽快刷新，但不切静态图。
            # 换肤期间旧动作会被 action-router 以 model_switching 拒绝；
            # 新皮肤加载中则返回 model_not_ready。两者都是正常过渡，不是掉线。
            if error_code == "unknown_target":
                self._next_refresh_at = min(self._next_refresh_at, now + 0.1)
            return False
        self._connected = False
        self._state = "offline"
        self._error_code = error_code or "unavailable"
        self._generation += 1
        self._refreshing = False
        self._refresh_attempts = 0
        self._next_refresh_at = now + FAIL_BACKOFF[0]
        return True

    def _action_loop(self):
        me = threading.current_thread()
        try:
            while True:
                with self._cond:
                    if self._closed:
                        self._action_worker_alive = False
                        return
                    if not self._queue:
                        self._action_worker_alive = False
                        return
                    ticket = self._queue.pop(0)
                    if ticket.get("status") == "cancelled":
                        continue
                    if (ticket.get("origin") == "ai"
                            and ticket.get("epoch") != self._human_epoch):
                        ticket["status"] = "cancelled"
                        self._notifications.append({"type": "action", "status": "cancelled",
                                                    "origin": "ai", "kind": ticket.get("kind")})
                        continue
                    ticket["status"] = "sending"
                    link = self._link
                    revision = self._revision
                    kind = ticket["kind"]
                    target = ticket["target"]
                result = link.act(kind, target)
                with self._cond:
                    ticket["status"] = "done" if result.get("ok") else "failed"
                    ticket["request_id"] = result.get("request_id")
                    if result.get("ok"):
                        if revision == self._revision and not self._closed:
                            if kind == "expression":
                                self._current_expression = ticket["label"]
                            elif kind == "motion":
                                self._current_motion = ticket["label"]
                            else:
                                self._current_expression = None
                                self._current_motion = None
                    else:
                        err = result.get("error") if isinstance(result.get("error"), dict) else {}
                        ticket["error_code"] = err.get("code") or "unavailable"
                        if revision == self._revision and not self._closed:
                            self._mark_unavailable_locked(ticket["error_code"], time.monotonic())
                    if revision != self._revision or self._closed:
                        ticket["status"] = "cancelled"
                    self._notifications.append({
                        "type": "action", "ticket": _public_ticket(ticket),
                    })
        except Exception:
            # 动作线程绝不把异常抛给 Tk 主循环。
            with self._cond:
                self._action_worker_alive = False
                self._notifications.append({"type": "state", "state": "offline"})
        finally:
            with self._cond:
                self._finish_thread_locked(me)

    # -------------------------------------------------------------------- tick
    def tick(self):
        """由主线程定期调用（约 120ms 一次）：非阻塞地安排查询并取 UI 事件。"""
        events = self.poll_events()
        with self._cond:
            if not self._closed and self._started and self.config.get("enabled"):
                # 若有旧的已取消 AI 票仍排在队列里，无需专门处理；动作线程会跳过。
                self._plan_refresh_locked()
        return events


__all__ = [
    "ParsedPerformance", "build_performance_prompt", "capability_names",
    "parse_reply", "strip_marker_spans", "Live2DDirector",
]
