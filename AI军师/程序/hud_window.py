# -*- coding: utf-8 -*-
"""艾琳 · 旅途 HUD 的窗口实现（只读覆盖层）。

日常入口：在 AI军师顶栏点「旅途」小牌，由军师在同一进程内创建/收起本窗口。
调试入口：pythonw elona_hud.pyw（或 AI军师\\启动艾琳HUD.bat），单独运行同一套界面。

它只读 AI军师\\runtime\\state_latest.json（其中 ground_items 由军师只读内存
转存），不连接游戏进程、不写存档；
窗口无系统标题栏、置顶、可拖动。上方三个按钮：AI 刷新 / 预录提示音开关 / 收起。
内嵌模式下收起会暂停轮询、事件提示、提示音和新的 AI 请求；独立模式点 × 直接退出。
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import threading
import time
import traceback
import queue
from pathlib import Path


HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import tkinter as tk
from tkinter import font as tkfont

import hud_brain
import hud_state
import refresh_policy

try:
    import winsound
except ImportError:  # 非 Windows 只影响预录提示音
    winsound = None


ROOT = hud_state.ROOT
RUNTIME = hud_state.RUNTIME
PREREC_DIR = ROOT / "语音预录"
MANIFEST_PATH = PREREC_DIR / "manifest.json"
POS_PATH = RUNTIME / "hud_position.json"
PREFS_PATH = RUNTIME / "hud_prefs.json"
LOG_PATH = RUNTIME / "hud.log"
LAST_HINT_PATH = RUNTIME / "hud_last_hint.json"


# 与军师主界面 / 记忆簿 / 性格表 / 世界地图同一套：墨绿石墨底 + 灯笼暖金。
BG = "#0d1413"
BORDER = "#384a46"
PANEL = "#17211f"
PANEL2 = "#1e2a28"
TRACK = "#22302d"
TEXT = "#e9efec"
DIM = "#9aaba7"
FAINT = "#70837f"
TEAL = "#74d6c1"
GOLD = "#e8c07c"
BLUE = "#84c3dc"
VIOLET = "#b9a3e0"
ROSE = "#ef8f9c"
AMBER = "#d9a06a"
LAVENDER = "#cbb6ea"
PINK = "#eda6cd"
NEUTRAL = "#8fa9a3"
# 像素装饰专用
PX_GOLD = "#c9a86c"
PX_DIM = "#2f4a45"
PX_SPARK = "#7d6a44"
EDGE = "#070d0c"
# 雷达底图（原本是蓝调网格，换成同一族的墨绿）
RADAR_BG = "#0c1618"
RADAR_LINE = "#1c2a28"
RADAR_GRID = "#2a3836"
RADAR_RING = "#354b46"
RADAR_DANGER = "#2a1d22"
# 扫描扇：由亮到暗的六层拖尾 + 一条前沿亮线。整圈约 10.8 秒。
SCAN_LINE_SEGS = ((0.0, 0.42, "#ffe9bd", 3), (0.42, 0.72, "#e2bd82", 2),
                  (0.72, 1.0, "#8f7248", 2))
SCAN_TAIL = ("#e7c68b", "#d9bb83", "#cbaf7b", "#bda474", "#af986c", "#a18d64",
             "#93815c", "#857654", "#776a4c", "#695f44", "#5b533c", "#4d4834",
             "#3f3c2c", "#313125", "#23251f", "#151a1a")
SCAN_TAIL_BREATH = "#f7dcae"     # 烛火呼吸时最内层在两点之间漂
SCAN_HALO = "#ffe6b4"            # 扫到外圈墙沿的那一小段亮弧
SCAN_SOFT_RING = "#3b2f1d"       # 灯火在中心的一圈薄光
SCAN_EDGE = "#8f7248"
SCAN_SPAN_DEG = 40.0
SCAN_SWING = True              # 提灯摆动而不是绕圈扫
SCAN_SWING_BASE = 90.0         # 中轴：正前方（图的北）
SCAN_SWING_SPAN = 66.0         # 左右各摆 66°，合计覆盖 178°
SCAN_SWING_PERIOD = 12.0       # 一个完整往返 12 秒，抓一整圈正好无缝循环
SCAN_STEP_DEG = 1.6            # 只在关掉摆动时用作匀速角速度
SCAN_INTERVAL_MS = 45
SCAN_HOT = "#fff3d8"          # 刚被灯扫到时点染上的暖白高光
SCAN_DECAY_DEG = 9.0          # 每 9° 退一档，四档共 36° 的余辉
SCAN_DECAY_T = (0.70, 0.46, 0.26, 0.11)

# 从中心往外扩的脉冲环：三个相位错开，单环 3.6 秒走满半径，颜色由亮金淡到近背景。
PING_PERIOD = 5.0             # 单环 5 秒匀速走满半径，约 19px/s
PING_PHASES = (0.0, 0.5)      # 两环错开半圈，每 2.5 秒起一圈，节奏均匀
PING_HEAD = "#ffe3b0"         # 刚出发时的亮金
PING_FADE_END = "#151d1c"     # 到边缘淡到几乎等于底色
SCAN_GLOW_DIST = 26.0         # 环离点 26px 以内才开始点亮，越近越亮


def _mix_hex(c1, c2, t):
    """在两个 #rrggbb 之间取中间色（tk 没有 alpha，只能用实色模拟余辉）。"""
    a = tuple(int(c1[i:i + 2], 16) for i in (1, 3, 5))
    b = tuple(int(c2[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(
        max(0, min(255, int(a[i] + (b[i] - a[i]) * t))) for i in range(3))


_PAL_CACHE = {}


def _scan_pal(base):
    """按被扫过的时间档位（0=刚扫到）给出四档渐暗色。"""
    pal = _PAL_CACHE.get(base)
    if pal is None:
        pal = tuple(_mix_hex(base, SCAN_HOT, t) for t in SCAN_DECAY_T)
        _PAL_CACHE[base] = pal
    return pal


STYLE_COLORS = {
    "companion": TEAL, "shop": GOLD, "official": LAVENDER,
    "special": PINK, "hostile": ROSE, "unfriendly": AMBER, "neutral": NEUTRAL,
}

# 地面重要物品：样式只决定图形和颜色，含义同时写在标签里。
# ★=黑星装备（游戏内 ★ 命名）/ ☆=白星装备 / ◆=贵重品、许愿系与稀有消耗品。
GROUND_STYLES = {
    "wish": ("◆", GOLD),
    "blackstar": ("★", GOLD),
    "whitestar": ("☆", LAVENDER),
    "precious": ("◆", PINK),
    "special": ("◆", BLUE),
    "supply": ("◆", TEAL),
}

W = 410
LOWER_SHIFT = 136              # 给“地面重要物品”新增的五行；行囊和 AI 区整体下移
H = 736 + LOWER_SHIFT
QUEST_TOP = 199
QUEST_HEAD_H = 34
QUEST_ROW_H = 44
QUEST_GAP = 10
DUNGEON_CARD_H = 116
DUNGEON_GAP = 10


def turnin_shift(count):
    """待交付委托卡片带来的整体下移量；没有待交付委托时保持旧高度。"""
    shown = min(2, max(0, int(count)))
    if not shown:
        return 0
    return QUEST_HEAD_H + shown * QUEST_ROW_H + QUEST_GAP


def dungeon_shift(dungeon):
    """随机地城导览卡占用的高度；城镇或没有读到时为 0。"""
    if isinstance(dungeon, dict) and dungeon.get("available"):
        return DUNGEON_CARD_H + DUNGEON_GAP
    return 0


def default_args():
    """供军师内嵌调用时使用的默认参数集（与命令行入口保持一致）。"""
    return argparse.Namespace(state_path=None, no_ai=False, no_voice=False,
                              reset_position=False)


def hud_log(message):
    try:
        RUNTIME.mkdir(parents=True, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(message).replace("\n", " ")[:800] + "\n")
    except OSError:
        pass


def _json_write(path, payload):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=1)
        tmp.replace(path)
    except OSError:
        hud_log("json write error " + traceback.format_exc())


def compact_direction(dx, dy):
    """压成右侧小图例用的短方向，如「下1」「右下4」。"""
    if dx == 0 and dy == 0:
        return "同格"
    h = ("右" if dx > 0 else "左") + str(abs(dx)) if dx else ""
    v = ("下" if dy > 0 else "上") + str(abs(dy)) if dy else ""
    return h + v


def _dungeon_where(it, radius):
    """地城导览的一行位置：短方向、距离、原坐标；出雷达范围时明说。"""
    dx, dy = int(it.get("dx", 0)), int(it.get("dy", 0))
    dist = max(0, int(it.get("distance", 0)))
    out = f"{compact_direction(dx, dy)} · {dist}格（{it.get('x', 0)},{it.get('y', 0)}）"
    if max(abs(dx), abs(dy)) > radius:
        out += " · 图外"
    return out


def dungeon_summary(dungeon):
    """地城卡第一行：区域编号、层数与地图尺寸。"""
    text = f"B{int(dungeon.get('area_id') or 0)} · 第 {int(dungeon.get('level') or 0)} 层"
    w, h = int(dungeon.get("width") or 0), int(dungeon.get("height") or 0)
    if w > 0 and h > 0:
        text += f" · {w}×{h} 格"
    return text


def dungeon_stair_line(dungeon, kind, radius):
    """楼梯行；kind 是 up/down。读不到、没有、已锁定三种情况不混淆。"""
    glyph = "▲" if kind == "up" else "▼"
    label = "上行" if kind == "up" else "下行"
    if not dungeon.get("stairs_readable"):
        return f"{glyph} {label}：楼梯位置暂未读到"
    it = next((s for s in (dungeon.get("stairs") or [])
               if isinstance(s, dict) and s.get("kind") == kind), None)
    if it is None:
        return f"{glyph} {label}：本层没有读到{label}楼梯"
    text = f"{glyph} {label} · {_dungeon_where(it, radius)}"
    if kind == "down" and it.get("locked"):
        text += " · 已锁定"
    return text


def dungeon_boss_line(dungeon, radius):
    """Boss 行；只有 alive 带位置，dead/absent/unreadable 不伪造目标。"""
    status = str(dungeon.get("boss_status") or "unreadable")
    boss = dungeon.get("boss") if isinstance(dungeon.get("boss"), dict) else None
    if status == "alive" and boss:
        name = str(boss.get("name") or "地城Boss")
        if len(name) > 10:
            name = name[:9] + "…"
        return f"◆ Boss：{name} · {_dungeon_where(boss, radius)}"
    if status == "dead":
        if boss:
            name = str(boss.get("name") or "地城Boss")
            if len(name) > 10:
                name = name[:9] + "…"
            return f"◆ Boss：{name} · 已击败"
        return "◆ Boss：已击败"
    if status == "absent":
        return "◆ Boss：本层没有记录"
    if status == "invalid":
        return "◆ Boss：资料异常，暂未读到"
    return "◆ Boss：暂未读到"


class ElonaHud:
    def __init__(self, root, args=None, embedded=False, on_visibility=None):
        if args is None:
            args = default_args()
        self.root = root
        self.args = args
        self._embedded = bool(embedded)
        self._on_visibility = on_visibility
        self._closing = False
        self._destroyed = False
        self._paused = False
        self._loop_job = None
        self._initial_hint_due = None
        self._need_refresh_on_resume = False
        self._drag = None
        self._frame = 0
        self._draw_count = 0
        self._scan_deg = 0.0
        self._scan_items = []
        self._scan_line = None
        self._scan_geo = None
        self._scan_job = None
        self._scan_marks = []
        self._mark_col = {}
        self._scan_jit = 0.0
        self._scan_head = None
        self._last_draw_sig = None
        self._snapshot = None
        self._raw_state = None
        self._turnin_shift = 0
        self._dungeon_shift = 0
        self._h = H
        self._state_mtime = None
        self._last_seen_mtime_ns = None
        self._first_hint_sent = False
        self._alert = None
        self._alert_until = 0.0
        self._hint_q = queue.Queue()
        self._ai_busy = False
        self._ai_generation = 0
        self._pending_ai_event = None
        self._pending_manual_refresh = False
        self._voice_notice = ""
        self._ai_enabled = not args.no_ai
        self.rules = hud_state.load_rules()
        self.manifest = hud_state.load_json(MANIFEST_PATH, {}) or {}
        prefs = hud_state.load_json(PREFS_PATH, {}) or {}
        self._voice_enabled = (not args.no_voice) and bool(prefs.get("voice_enabled", True))
        self._ai_text = "艾琳正在等待第一帧游戏状态…"
        self._ai_meta = ""
        self.state_path = Path(args.state_path) if args.state_path else hud_state.DEFAULT_STATE_PATH
        self.tracker = hud_state.HudTracker(self.rules)

        root.withdraw()
        root.title("艾琳 · 旅途 HUD")
        root.configure(bg=BG)
        root.overrideredirect(True)
        try:
            root.wm_attributes("-topmost", True)
            root.wm_attributes("-alpha", 0.975)
        except tk.TclError:
            pass

        self._setup_fonts()
        self.canvas = tk.Canvas(root, width=W, height=self._h, bg=BG, highlightthickness=1,
                                highlightbackground=BORDER, highlightcolor=BORDER, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_motion)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)
        root.bind("<Escape>", lambda _e: self._close())

        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        pos = {} if args.reset_position else (hud_state.load_json(POS_PATH, {}) or {})
        try:
            x = int(pos.get("x", sw - W - 32))
            y = int(pos.get("y", 96))
        except (TypeError, ValueError):
            x, y = sw - W - 32, 96
        self._x = max(0, min(max(0, sw - W), x))
        self._y = max(0, min(max(0, sh - self._h), y))
        # 内嵌时军师贴在屏幕右侧；独立版留下的右侧位置会压住军师自己的顶栏。
        # 首次打开若与军师主窗相交，就自动挪到主窗左侧；用户仍可随意拖动并记住。
        if self._embedded:
            self._x, self._y = self._avoid_covering_owner(self._x, self._y, sw, sh)
        root.geometry(f"{W}x{self._h}+{self._x}+{self._y}")
        root.deiconify()
        root.lift()
        self._schedule_loop(60)
        self._schedule_scan(180)
        self._notify_visibility(True)

    def _avoid_covering_owner(self, x, y, sw, sh):
        try:
            owner = self.root.master
            ox, oy = owner.winfo_rootx(), owner.winfo_rooty()
            ow, oh = owner.winfo_width(), owner.winfo_height()
        except (AttributeError, tk.TclError):
            return x, y
        if ow <= 1 or oh <= 1:
            return x, y
        if not (x < ox + ow and x + W > ox and y < oy + oh and y + self._h > oy):
            return x, y
        left_x = ox - W - 12
        if left_x >= 0:
            return left_x, max(0, min(max(0, sh - self._h), y))
        right_x = ox + ow + 12
        if right_x + W <= sw:
            return right_x, max(0, min(max(0, sh - self._h), y))
        return x, y

    # --------------------------------------------------------------- fonts
    def _setup_fonts(self):
        try:
            available = set(tkfont.families(self.root))
        except tk.TclError:
            available = set()
        family = next((n for n in ("Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC",
                                   "SimHei", "Segoe UI") if n in available), "TkDefaultFont")
        self.family = family
        self.f_title = (family, 12, "bold")
        self.f_big = (family, 19, "bold")
        self.f_section = (family, 10, "bold")
        self.f_body = (family, 10)
        self.f_body_b = (family, 10, "bold")
        self.f_small = (family, 8)
        self.f_small_b = (family, 8, "bold")
        self.f_tiny = (family, 7)
        self.f_button = (family, 9, "bold")
        self.f_num = (family, 9)

    # ------------------------------------------------------------- controls
    def _on_press(self, event):
        # 画布每 260ms 会清空重绘；不能依赖 Tk 的 "current" 项（鼠标停着不动时
        # 当前项可能被清掉）。直接按按钮的固定矩形做命中测试更可靠。
        bx = W - 156
        if 12 <= event.y <= 38 and bx <= event.x <= bx + 140:
            if event.x <= bx + 52:
                self.request_hint(None, manual=True)
            elif event.x <= bx + 96:
                self._toggle_voice()
            elif event.x >= bx + 100:
                self._close()
            return "break"
        if event.y <= 46 and event.x < W - 168:
            self._drag = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())
            return "break"
        return None

    def _on_motion(self, event):
        if self._drag is None:
            return "break"
        x = event.x_root - self._drag[0]
        y = event.y_root - self._drag[1]
        self._x, self._y = x, y
        try:
            self.root.geometry(f"+{x}+{y}")
        except tk.TclError:
            pass
        return "break"

    def _on_release(self, _event):
        if self._drag is not None:
            self._drag = None
            _json_write(POS_PATH, {"x": int(self.root.winfo_x()), "y": int(self.root.winfo_y())})
        return "break"

    def _toggle_voice(self):
        self._voice_enabled = not self._voice_enabled
        if not self._voice_enabled:
            self._stop_audio()
        _json_write(PREFS_PATH, {"voice_enabled": self._voice_enabled})
        self._voice_notice = "提示音：开" if self._voice_enabled else "提示音：关"
        self.root.after(1600, lambda: setattr(self, "_voice_notice", ""))

    def is_visible(self):
        if self._closing or self._destroyed or self._paused:
            return False
        try:
            return bool(self.root.winfo_exists()) and bool(self.root.winfo_viewable())
        except tk.TclError:
            return False

    def _notify_visibility(self, visible):
        cb = self._on_visibility
        if cb is not None:
            try:
                cb(bool(visible))
            except Exception:
                hud_log("hud visibility callback error " + traceback.format_exc())

    def _stop_audio(self):
        if winsound is not None:
            try:
                winsound.PlaySound(None, 0)
            except Exception:
                pass

    def _cancel_loop_job(self):
        job = self._loop_job
        self._loop_job = None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass

    def _schedule_loop(self, delay=260):
        if self._closing or self._destroyed or self._paused or self._loop_job is not None:
            return
        try:
            self._loop_job = self.root.after(delay, self._loop)
        except tk.TclError:
            self._loop_job = None

    def _schedule_scan(self, delay=SCAN_INTERVAL_MS):
        if self._closing or self._destroyed or self._paused or self._scan_job is not None:
            return
        try:
            self._scan_job = self.root.after(delay, self._scan_tick)
        except tk.TclError:
            self._scan_job = None

    def _cancel_scan_job(self):
        job = self._scan_job
        self._scan_job = None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass

    def _scan_tick(self):
        """脉冲环：只改几个圆的半径与描边色，环经过点位时把点染亮再退回去。"""
        self._scan_job = None
        if self._closing or self._destroyed or self._paused:
            return
        c = self.canvas
        dead = False
        t = time.monotonic()
        radii = []
        geo = self._scan_geo
        if geo:
            gx, gy, gr = geo
            for _kind, iid, off in list(self._scan_items):
                p = (t / PING_PERIOD + off) % 1.0
                rr = max(1.0, gr * p)
                radii.append(rr)
                fade = p ** 1.25
                try:
                    c.coords(iid, gx - rr, gy - rr, gx + rr, gy + rr)
                    c.itemconfigure(iid, outline=_mix_hex(PING_HEAD, PING_FADE_END, fade))
                except tk.TclError:
                    dead = True
                    break
        if not dead and radii and self._scan_marks:
            cols = self._mark_col
            for iid, dist, base, pal in self._scan_marks:
                # 哪个环离这个点最近就按距离分档点亮，环走过去之后自己退色。
                d = min(abs(r - dist) for r in radii)
                if d < SCAN_GLOW_DIST:
                    col = _mix_hex(base, SCAN_HOT, 0.78 * (1.0 - d / SCAN_GLOW_DIST))
                else:
                    col = base
                if cols.get(iid) == col:
                    continue
                try:
                    c.itemconfigure(iid, fill=col)
                except tk.TclError:
                    dead = True
                    break
                cols[iid] = col
        if dead:
            self._scan_marks = []
            self._mark_col = {}
            self._scan_items = []
            self._scan_line = None
            self._scan_geo = None
        self._schedule_scan()

    def hide(self):
        """内嵌模式：收起窗口并暂停轮询、提醒音和新的 AI 请求（军师仍运行）。"""
        if self._closing or self._destroyed or self._paused:
            return
        was_busy = self._ai_busy
        self._paused = True
        # 让已经发出的后台请求结果作废；网络线程无法强制中断，但结果不会再展示/落盘。
        self._cancel_inflight_hint()
        if was_busy:
            self._need_refresh_on_resume = True
        self._cancel_loop_job()
        self._cancel_scan_job()
        self._stop_audio()
        try:
            self.root.withdraw()
        except tk.TclError:
            return
        self._notify_visibility(False)

    def show(self):
        """重新显示被收起的窗口，恢复轮询；必要时补一条最新 AI 提示。"""
        if self._closing or self._destroyed or not self._paused:
            return
        self._paused = False
        self._last_draw_sig = None
        try:
            self.root.deiconify()
            self.root.lift()
        except tk.TclError:
            self._paused = True
            return
        if self._need_refresh_on_resume and self._snapshot and self._raw_state:
            self._need_refresh_on_resume = False
            self.request_hint(None)
        self._schedule_loop(30)
        self._schedule_scan(60)
        self._notify_visibility(True)

    def _close(self):
        if self._embedded:
            self.hide()
            return
        self.dispose()

    def dispose(self):
        """真正销毁窗口（仅内嵌模式由军师关闭时调用，或独立模式退出时调用）。"""
        self._closing = True
        self._paused = True
        self._cancel_loop_job()
        self._cancel_scan_job()
        self._stop_audio()
        self._destroyed = True
        try:
            self.root.destroy()
        except tk.TclError:
            pass
        self._notify_visibility(False)

    # --------------------------------------------------------------- events
    def _loop(self):
        self._loop_job = None
        if self._closing or self._destroyed or self._paused:
            return
        try:
            self._collect_hint_results()
            self._read_state_if_changed()
            self._tick_initial_hint()
            if self._alert and time.monotonic() > self._alert_until:
                self._alert = None
            self._frame += 1
            # 只有画面输入真的变了才 delete("all") 后重建上百个画布项。
            # 快层通常每 0.4 秒来一次；没必要在这之间用 260ms 的定时器空转重画。
            sig = self._draw_signature()
            if sig != self._last_draw_sig:
                self._draw()
                self._last_draw_sig = sig
                self._draw_count += 1
        except Exception:
            hud_log("hud loop error " + traceback.format_exc())
        finally:
            if not self._closing and not self._destroyed and not self._paused:
                self._schedule_loop(260)

    def _sync_turnin_height(self, snap):
        """待交付委托或地城导览出现/消失时改高窗口；否则内容会被裁掉。"""
        try:
            count = len((snap or {}).get("turnin_quests") or [])
        except Exception:
            count = 0
        shift = turnin_shift(count)
        dshift = dungeon_shift((snap or {}).get("dungeon"))
        if shift == self._turnin_shift and dshift == self._dungeon_shift:
            return
        self._turnin_shift = shift
        self._dungeon_shift = dshift
        self._h = H + shift + dshift
        try:
            screen_h = self.root.winfo_screenheight()
            self._y = max(0, min(max(0, screen_h - self._h), self._y))
            self.canvas.configure(height=self._h)
            self.root.geometry(f"{W}x{self._h}+{self._x}+{self._y}")
        except tk.TclError:
            pass

    def _read_state_if_changed(self):
        try:
            st = self.state_path.stat()
        except OSError:
            st = None
        mtime_ns = st.st_mtime_ns if st is not None else None
        if mtime_ns is None:
            if self._snapshot is not None and self._last_seen_mtime_ns is not None:
                # 实时状态文件不在了：回到等待状态，不保留过期提醒。
                self._snapshot = None
                self._raw_state = None
                self._state_mtime = None
                self._last_seen_mtime_ns = None
                self._first_hint_sent = False
                self._initial_hint_due = None
                self._alert = None
                self.tracker.reset()
                self._cancel_inflight_hint()
                self._ai_text = "等待艾琳的实时数据…"
                self._ai_meta = ""
                self._sync_turnin_height(None)
            return
        if mtime_ns == self._last_seen_mtime_ns:
            return
        data = hud_state.load_state(self.state_path)
        if data is None:
            return  # 文件正在被写入，下一拍再读
        self._last_seen_mtime_ns = mtime_ns
        self._state_mtime = st.st_mtime
        self._raw_state = data
        self._snapshot = hud_state.build_snapshot(data, self.rules)
        self._sync_turnin_height(self._snapshot)
        events = self.tracker.observe(data)
        self._handle_events(events)
        if not self._first_hint_sent:
            self._first_hint_sent = True
            # 用主循环里的截止时间，而不是 root.after：这样收起期间不会触发，
            # 重新展开后能自然补上第一条提示。
            self._initial_hint_due = time.monotonic() + 0.7

    def _tick_initial_hint(self):
        if self._initial_hint_due is None or self._paused:
            return
        if time.monotonic() < self._initial_hint_due:
            return
        self._initial_hint_due = None
        self._initial_hint()

    def _initial_hint(self):
        if (self._closing or self._destroyed or self._paused or not self._snapshot
                or self._first_hint_sent is not True):
            return
        if self._ai_enabled:
            self.request_hint(None)
        else:
            self._set_local_hint(None)

    def _cancel_inflight_hint(self):
        self._ai_generation += 1
        self._ai_busy = False
        self._pending_ai_event = None
        self._pending_manual_refresh = False

    def _handle_events(self, events):
        if not events:
            return
        primary = sorted(events, key=lambda e: e.get("priority", 0))[-1]
        self._alert = primary
        self._alert_until = time.monotonic() + 9.0
        if self._voice_enabled and not self.args.no_voice:
            self._play_cue(primary.get("cue"))
        hud_log("event " + json.dumps(primary, ensure_ascii=False))
        if self._ai_enabled:
            if self._ai_busy:
                self._pending_ai_event = primary
            else:
                self.request_hint(primary)
        else:
            self._set_local_hint(primary)

    def _play_cue(self, cue):
        entry = (self.manifest.get("cues") or {}).get(str(cue))
        if not isinstance(entry, dict):
            return False
        wav = PREREC_DIR / str(entry.get("file") or "")
        if not wav.is_file() or winsound is None:
            hud_log("cue missing " + str(cue))
            return False
        try:
            # 只播放用户事先录好的文件，不在提示路径上调用 TTS，因此没有合成延迟。
            winsound.PlaySound(str(wav), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
            return True
        except Exception:
            hud_log("cue play error " + traceback.format_exc())
            return False

    def _set_local_hint(self, event):
        if not self._snapshot:
            return
        self._ai_text = hud_brain.fallback_hint(self._snapshot, event, self.rules)
        self._ai_meta = "本地短讯 · 未调用模型"

    # ------------------------------------------------------------------ AI
    def request_hint(self, event=None, manual=False):
        if self._closing or self._destroyed or self._paused:
            return
        if self._ai_busy:
            if event is not None:
                self._pending_ai_event = event
            if manual:
                self._pending_manual_refresh = True
            return
        if not self._snapshot or not self._raw_state:
            self._ai_text = "还没有读到游戏状态；等军师接入后再看。"
            return
        if not self._ai_enabled:
            self._set_local_hint(event)
            if manual:
                self._ai_meta = "本地短讯 · AI 已用 --no-ai 禁用"
            return
        self._ai_generation += 1
        generation = self._ai_generation
        self._ai_busy = True
        self._pending_ai_event = None
        self._pending_manual_refresh = False
        self._ai_text = "艾琳正在看这份旅途数据…"
        self._ai_meta = "思考中"
        threading.Thread(target=self._hint_worker,
                         args=(generation, self._raw_state, event),
                         name="hud-hint", daemon=True).start()

    def _hint_worker(self, generation, raw_state, event):
        try:
            import ai_backend
            import ai_config
            cfg = ai_config.load_config()
            messages = hud_brain.build_messages(raw_state, event, self.rules)
            res = ai_backend.ask(messages, cfg)
            answer = hud_brain.clean_answer(res.get("answer"))
            if not answer:
                raise ValueError("模型返回了空提示")
            self._hint_q.put({"generation": generation, "ok": True, "answer": answer,
                              "event": event, "provider": str(res.get("provider_label") or res.get("provider") or "AI"),
                              "model": str(res.get("model") or ""), "seconds": res.get("seconds")})
        except Exception as exc:
            self._hint_q.put({"generation": generation, "ok": False, "error": str(exc)[:260],
                              "event": event})

    def _collect_hint_results(self):
        got = False
        while True:
            try:
                item = self._hint_q.get_nowait()
            except queue.Empty:
                break
            if item.get("generation") != self._ai_generation:
                continue
            self._ai_busy = False
            got = True
            if item.get("ok"):
                self._ai_text = item.get("answer") or ""
                secs = item.get("seconds")
                st = ""
                if isinstance(secs, (int, float)):
                    st = f" · {secs:.1f}s"
                self._ai_meta = f"{item.get('provider') or 'AI'}{st}"
                _json_write(LAST_HINT_PATH, {
                    "at": time.strftime("%Y-%m-%d %H:%M:%S"), "source": "ai",
                    "text": self._ai_text, "provider": item.get("provider"), "model": item.get("model"),
                    "event": item.get("event"), "area": (self._snapshot or {}).get("area"),
                })
            else:
                hud_log("hud AI fallback: " + str(item.get("error") or ""))
                if self._snapshot:
                    self._ai_text = hud_brain.fallback_hint(self._snapshot, item.get("event"), self.rules)
                self._ai_meta = "本地短讯 · AI 暂不可用"
                _json_write(LAST_HINT_PATH, {
                    "at": time.strftime("%Y-%m-%d %H:%M:%S"), "source": "fallback",
                    "text": self._ai_text, "error": str(item.get("error") or "")[:260],
                    "event": item.get("event"), "area": (self._snapshot or {}).get("area"),
                })
        if got and (self._pending_ai_event is not None or self._pending_manual_refresh):
            pending = self._pending_ai_event
            self._pending_ai_event = None
            self._pending_manual_refresh = False
            self.request_hint(pending)

    # ---------------------------------------------------------------- draw
    def _draw(self):
        c = self.canvas
        c.delete("all")
        self._scan_items = []
        self._scan_line = None
        self._scan_geo = None
        self._scan_marks = []
        self._mark_col = {}
        self._scan_head = None
        fam = self.family
        # 顶部金色点阵细线：和军师卡片、记忆簿标题下面那条同一种颗粒。
        self._dotted(0, 0, W, height=3)

        snap = self._snapshot
        age = (time.time() - self._state_mtime) if (snap is not None and self._state_mtime) else 0
        fresh = snap is not None and age <= 15.0

        # 标题 + 可拖动区域。实时/停留状态放在副标题，避免地点卡片内叠字。
        c.create_text(16, 24, text="✦", fill=GOLD, font=(fam, 11), anchor="w")
        c.create_text(35, 13, text="艾琳 · 旅途 HUD", fill=TEXT, font=self.f_title, anchor="nw")
        if snap is None:
            sub = "○ 等待实时状态 · 只读"
        elif fresh:
            sub = "● LIVE · 只读实时状态"
        else:
            sub = f"○ 数据停留 {int(max(0, age))} 秒 · 只读"
        c.create_text(36, 32, text=sub, fill=(TEAL if fresh else FAINT), font=self.f_tiny, anchor="nw")

        # 三个小按钮：AI / 提示音 / 关闭。
        bx = W - 156
        self._button(bx, 12, bx + 52, 36, "AI 刷新", TEAL, "btn_ai")
        self._button(bx + 56, 12, bx + 96, 36, "♪" if self._voice_enabled else "×♪",
                     TEAL if self._voice_enabled else FAINT, "btn_voice")
        self._button(bx + 100, 12, bx + 140, 36, "×", DIM, "btn_close")

        if snap is None:
            self._draw_empty_state(c)
            return

        # 地点卡片：左上地点、右上层数，底行左侧坐标/回合、右侧游戏内日期时间。
        c.create_rectangle(14, 48, W - 14, 116, fill=PANEL, outline=BORDER)
        c.create_rectangle(14, 48, 18, 116, fill=GOLD, outline="")
        self._corners(14, 48, W - 14, 116)
        c.create_text(29, 55, text=snap.get("area") or "未知地点", fill=TEXT, font=self.f_big, anchor="nw")
        c.create_text(W - 25, 57, text=f"第 {snap.get('level', 0)} 层", fill=GOLD,
                      font=self.f_body_b, anchor="ne")
        c.create_text(29, 95, text=f"坐标 {snap.get('x', 0)}, {snap.get('y', 0)}  ·  回合 {snap.get('turn', 0)}",
                      fill=DIM, font=self.f_small, anchor="nw")
        c.create_text(W - 25, 95, text=f"{snap.get('date', '')}  {snap.get('clock', '')}",
                      fill=DIM, font=self.f_small, anchor="ne")

        # 体力 / 精力 / 魔力条。
        hp, max_hp = snap.get("hp", 0), snap.get("max_hp", 0)
        ratio = (hp / max_hp) if max_hp else 0.0
        hp_color = ROSE if ratio <= float(self.rules.get("critical_hp_ratio", 0.3)) else (GOLD if ratio <= 0.55 else TEAL)
        self._bar(124, "HP", hp, max_hp, hp_color)
        self._bar(146, "SP", snap.get("sp", 0), snap.get("max_sp", 0), BLUE)
        self._bar(168, "MP", snap.get("mp", 0), snap.get("max_mp", 0), VIOLET)
        self._dotted(188, 16, W - 16)

        # 待交付委托：只有读到“目标已完成、还没交付”的记录才占位；领奖后
        # qdata 被游戏清掉，卡片消失，窗口恢复原高度。
        quests = snap.get("turnin_quests") or []
        qshift = self._turnin_shift if quests else 0
        if quests:
            self._draw_turnin(c, snap, quests, qshift)
        dungeon = snap.get("dungeon") if isinstance(snap.get("dungeon"), dict) else None
        dshift = self._dungeon_shift if dungeon and dungeon.get("available") else 0
        if dshift:
            self._draw_dungeon(c, dungeon, qshift)
        shift = qshift + dshift

        # 周围雷达（只用已经读到的附近人物相对坐标，不伪造地形格）。
        c.create_text(16, 193 + shift, text="✦ 周围雷达", fill=GOLD, font=self.f_section, anchor="nw")
        radius = int(snap.get("radar_radius", 8))
        c.create_text(W - 16, 195 + shift, text=f"附近 {snap.get('nearby_total', 0)} 人 · 显示 ±{radius} 格",
                      fill=DIM, font=self.f_small, anchor="ne")
        self._draw_radar(snap, shift)

        # 地面重要物品：只标已经读到的当前地图地面物品；没有读到就明说，
        # 不用行囊里的东西冒充，也不猜地形或宝箱。
        c.create_text(16, 436 + shift, text="✦ 地面重要物品", fill=GOLD, font=self.f_section, anchor="nw")
        grounds = snap.get("ground_valuables") or []
        if snap.get("ground_items_readable"):
            gmeta = f"本层 {snap.get('ground_total', 0)} 件 · 命中 {len(grounds)}"
            if any(it.get("unidentified") for it in grounds):
                gmeta += " · *=未鉴定"
        else:
            gmeta = "等待军师读取地面"
        c.create_text(W - 16, 438 + shift, text=gmeta, fill=FAINT, font=self.f_tiny, anchor="ne")
        if not snap.get("ground_items_readable"):
            c.create_text(18, 458 + shift, text="军师重启后即可显示地面重要物品", fill=DIM,
                          font=self.f_small, anchor="nw")
        elif not grounds:
            c.create_text(18, 458 + shift, text="本层地面没有命中重要规则的物品", fill=DIM,
                          font=self.f_small, anchor="nw")
        else:
            for i, it in enumerate(grounds[:5]):
                y = 458 + shift + i * 22
                glyph, color = GROUND_STYLES.get(it.get("kind"), ("◆", NEUTRAL))
                c.create_text(20, y + 1, text=glyph, fill=color, font=self.f_body_b, anchor="nw")
                name = str(it.get("name") or "未知道具")
                if len(name) > 13:
                    name = name[:12] + "…"
                if it.get("unidentified"):
                    name += "*"
                c.create_text(37, y, text=f"{name}×{it.get('count', 1)}", fill=TEXT,
                              font=self.f_body_b, anchor="nw")
                where = f"{it.get('label', '重要')} · {it.get('direction', '')}"
                if not it.get("on_radar"):
                    where = "图外 · " + where
                c.create_text(W - 16, y + 2, text=where, fill=color, font=self.f_small, anchor="ne")

        # 行囊亮点（整体下移，给地面重要物品让位）。
        ys = LOWER_SHIFT + shift
        c.create_text(16, 437 + ys, text="✦ 行囊亮点", fill=GOLD, font=self.f_section, anchor="nw")
        c.create_text(W - 16, 439 + ys, text="辅助规则 · 非游戏稀有度", fill=FAINT,
                      font=self.f_tiny, anchor="ne")
        picks = snap.get("rare_picks") or []
        if picks:
            for i, it in enumerate(picks[:4]):
                y = 460 + ys + i * 23
                col = GOLD if it.get("priority", 0) >= 90 else TEAL
                c.create_polygon(18, y + 7, 22, y + 3, 26, y + 7, 22, y + 11, fill=col, outline="")
                c.create_text(33, y, text=it.get("name") or "", fill=TEXT, font=self.f_body, anchor="nw")
                c.create_text(W - 55, y + 1, text=it.get("label") or "", fill=DIM,
                              font=self.f_small, anchor="ne")
                c.create_text(W - 18, y, text=f"×{it.get('count', 0)}", fill=GOLD,
                              font=self.f_body_b, anchor="ne")
        else:
            c.create_text(18, 460 + ys, text="没有命中辅助规则的亮点物品", fill=DIM,
                          font=self.f_small, anchor="nw")

        # AI 判断卡片 / 预录提示横幅。
        c.create_text(16, 550 + ys, text="✦ 艾琳的判断", fill=GOLD, font=self.f_section, anchor="nw")
        meta = (self._ai_meta or "")[:24]
        if self._voice_notice:
            meta = self._voice_notice
        c.create_text(W - 16, 552 + ys, text=meta, fill=DIM, font=self.f_small, anchor="ne")
        accent = BORDER
        if self._alert:
            accent = ROSE if self._alert.get("cue") == "danger" else GOLD
        c.create_rectangle(14, 569 + ys, W - 14, self._h - 14, fill=PANEL, outline=accent,
                           width=2 if self._alert else 1)
        self._corners(14, 569 + ys, W - 14, self._h - 14)
        text_y = 584 + ys
        if self._alert:
            line = "◆ " + str(self._alert.get("title") or "") + " · " + str(self._alert.get("detail") or "")
            c.create_text(29, 582 + ys, text=line, fill=accent, font=self.f_body_b,
                          anchor="nw", width=W - 58)
            lines = max(1, math.ceil(len(line) / 27))
            text_y = 582 + ys + lines * 18 + 7
        c.create_text(29, text_y, text=self._ai_text, fill=TEXT, font=self.f_body,
                      anchor="nw", width=W - 58)

    def _draw_signature(self):
        """覆盖 _draw 读取的全部画面输入；与到达频率无关，只和画面有关。"""
        snap = self._snapshot
        age = (time.time() - self._state_mtime) if (snap is not None and self._state_mtime) else 0
        fresh = snap is not None and age <= 15.0
        # 新鲜时副标题不变；过期后“停留 N 秒”每秒只重画一次，不按 260ms 白画。
        stale_seconds = 0 if (snap is None or fresh) else int(max(0, age))
        return refresh_policy.draw_signature(
            snapshot=snap, turnin_shift=self._turnin_shift, dungeon_shift=self._dungeon_shift,
            height=self._h, voice_enabled=self._voice_enabled,
            voice_notice=self._voice_notice, alert=self._alert,
            ai_text=self._ai_text, ai_meta=self._ai_meta,
            fresh=fresh, stale_seconds=stale_seconds,
        )

    def _dotted(self, y, x1=14, x2=None, height=3):
        """金色点阵细线：与记忆簿、地图卡片同一种颗粒。"""
        c = self.canvas
        x2 = (W - 14) if x2 is None else x2
        x, i = x1, 0
        while x < x2 - 2:
            c.create_rectangle(x, y, x + 3, y + height,
                               fill=(PX_GOLD if i % 4 == 0 else PX_DIM), outline="")
            x += 6
            i += 1

    def _corners(self, x1, y1, x2, y2, arm=8, thick=2):
        """四角像素括号，让平面卡片有游戏 UI 的边角。"""
        c = self.canvas
        for cx, cy, sx, sy in ((x1, y1, 1, 1), (x2, y1, -1, 1),
                               (x1, y2, 1, -1), (x2, y2, -1, -1)):
            col = PX_GOLD if (sx > 0) == (sy > 0) else PX_DIM
            ax2, ay2 = cx + sx * arm, cy + sy * (thick - 1)
            c.create_rectangle(min(cx, ax2), min(cy, ay2), max(cx, ax2), max(cy, ay2),
                               fill=col, outline="")
            ax2, ay2 = cx + sx * (thick - 1), cy + sy * arm
            c.create_rectangle(min(cx, ax2), min(cy, ay2), max(cx, ax2), max(cy, ay2),
                               fill=col, outline="")

    def _button(self, x1, y1, x2, y2, text, color, tag):
        """像素小牌：双层描边 + 四角铆钉，和军师顶栏小牌同一画法。"""
        c = self.canvas
        c.create_rectangle(x1, y1, x2, y2, fill=PANEL2, outline=EDGE, tags=(tag,))
        c.create_rectangle(x1 + 1, y1 + 1, x2 - 1, y2 - 1, outline=PX_DIM, tags=(tag,))
        for rx, ry in ((x1 + 1, y1 + 1), (x2 - 4, y1 + 1),
                       (x1 + 1, y2 - 4), (x2 - 4, y2 - 4)):
            c.create_rectangle(rx, ry, rx + 3, ry + 3, fill=PX_SPARK, outline="", tags=(tag,))
        c.create_text((x1 + x2) / 2, (y1 + y2) / 2 + 1, text=text, fill=color,
                      font=self.f_small_b if text == "AI 刷新" else self.f_button, tags=(tag,))

    def _bar(self, y, label, value, maximum, color):
        c = self.canvas
        c.create_text(18, y + 5, text=label, fill=color, font=self.f_small_b, anchor="w")
        x1, x2 = 54, W - 104
        c.create_rectangle(x1, y, x2, y + 9, fill=TRACK, outline=BORDER)
        try:
            ratio = max(0.0, min(1.0, float(value) / float(maximum))) if maximum else 0.0
        except (TypeError, ValueError):
            ratio = 0.0
        if ratio > 0:
            c.create_rectangle(x1, y, x1 + max(2, int((x2 - x1) * ratio)), y + 9, fill=color, outline="")
        c.create_text(W - 16, y + 5, text=f"{value} / {maximum}", fill=TEXT, font=self.f_num, anchor="e")

    def _draw_turnin(self, c, snap, rows, shift):
        """目标完成、尚未交付时的委托人位置卡；最多列最近的两笔。"""
        shown = rows[:2]
        total = int(snap.get("turnin_quests_total") or len(rows))
        top = QUEST_TOP
        card_h = shift - QUEST_GAP
        c.create_rectangle(14, top, W - 14, top + card_h, fill=PANEL, outline=BORDER)
        c.create_rectangle(14, top, 18, top + card_h, fill=GOLD, outline="")
        c.create_text(29, top + 8, text="待交付委托", fill=GOLD, font=self.f_section, anchor="nw")
        meta = "目标已完成 · 尚未交付"
        if total > len(shown):
            meta = f"另有 {total - len(shown)} 笔 · 只列最近"
        c.create_text(W - 22, top + 10, text=meta, fill=FAINT, font=self.f_tiny, anchor="ne")
        for i, it in enumerate(shown):
            yy = top + QUEST_HEAD_H + i * QUEST_ROW_H
            c.create_polygon(25, yy + 7, 29, yy + 3, 33, yy + 7, 29, yy + 11,
                             fill=GOLD, outline="")
            name = str(it.get("name") or "（委托人名字未读到）")
            if len(name) > 16:
                name = name[:15] + "…"
            c.create_text(39, yy, text=name, fill=TEXT, font=self.f_body_b, anchor="nw")
            c.create_text(W - 22, yy + 1, text="待交付", fill=GOLD,
                          font=self.f_small_b, anchor="ne")
            if it.get("has_position"):
                detail = (f"{it.get('map_name', '')} ({it.get('x', '?')},{it.get('y', '?')})"
                          f" · {compact_direction(int(it.get('dx', 0)), int(it.get('dy', 0)))}"
                          f" · {it.get('distance', '?')}格")
            elif it.get("same_map"):
                detail = f"{it.get('map_name', '当前地图')} · 委托人位置暂未读到"
            else:
                detail = f"{it.get('map_name', '其他地图')} · 不在当前地图"
            c.create_text(39, yy + 20, text=detail, fill=DIM, font=self.f_small, anchor="nw")

    def _draw_dungeon(self, c, dungeon, quest_shift):
        """随机地城的只读导览卡：当前层、上下行楼梯与 Boss。"""
        top = QUEST_TOP + quest_shift
        radius = int((self._snapshot or {}).get("radar_radius", 8))
        c.create_rectangle(14, top, W - 14, top + DUNGEON_CARD_H, fill=PANEL, outline=BORDER)
        c.create_rectangle(14, top, 18, top + DUNGEON_CARD_H, fill=TEAL, outline="")
        c.create_text(29, top + 8, text="地城导览", fill=TEAL, font=self.f_section, anchor="nw")
        c.create_text(W - 22, top + 10, text="只读 · 随机地城", fill=FAINT,
                      font=self.f_tiny, anchor="ne")
        c.create_text(29, top + 29, text=dungeon_summary(dungeon), fill=TEXT,
                      font=self.f_small_b, anchor="nw")

        readable = bool(dungeon.get("stairs_readable"))
        stairs = dungeon.get("stairs") if readable else []
        up = next((it for it in stairs if isinstance(it, dict) and it.get("kind") == "up"), None)
        down = next((it for it in stairs if isinstance(it, dict) and it.get("kind") == "down"), None)
        up_col = TEAL if up is not None else DIM
        down_col = (GOLD if not down.get("locked") else DIM) if down is not None else DIM
        c.create_text(29, top + 47, text=dungeon_stair_line(dungeon, "up", radius),
                      fill=up_col, font=self.f_small, anchor="nw")
        c.create_text(29, top + 65, text=dungeon_stair_line(dungeon, "down", radius),
                      fill=down_col, font=self.f_small, anchor="nw")
        boss_col = ROSE if dungeon.get("boss_status") == "alive" else DIM
        c.create_text(29, top + 83, text=dungeon_boss_line(dungeon, radius),
                      fill=boss_col, font=self.f_small, anchor="nw")
        c.create_text(29, top + 99, text="雷达：上=▲ 下=▼ 锁=× B=Boss", fill=FAINT,
                      font=self.f_tiny, anchor="nw")

    def _draw_radar(self, snap, dy=0):
        c = self.canvas
        x1, y1, x2, y2 = 14, 212 + dy, 248, 428 + dy
        marks = self._scan_marks

        def _glow(base, px, py):
            """重建这一帧就按环的实际位置给点着色，免得先暗一下再亮。

            调用时 rs / cx / cy 已经算好，闭包读的是那一刻的值。"""
            tt = time.monotonic()
            dmin = 1e9
            for off in PING_PHASES:
                r = rs * ((tt / PING_PERIOD + off) % 1.0)
                gap = abs(r - math.hypot(px - cx, py - cy))
                if gap < dmin:
                    dmin = gap
            if dmin >= SCAN_GLOW_DIST:
                return base
            return _mix_hex(base, SCAN_HOT, 0.78 * (1.0 - dmin / SCAN_GLOW_DIST))
        c.create_rectangle(x1, y1, x2, y2, fill=PANEL, outline=BORDER)
        radius = int(snap.get("radar_radius", 8))
        size = max(4, radius) * 2 + 1
        # 固定 12px 格子：第一版半径 8 时为 204×204，面板内正好居中。
        cell = 12 if size <= 17 else max(5, 204 // size)
        grid = cell * size
        x0 = x1 + (x2 - x1 - grid) // 2
        y0 = y1 + (y2 - y1 - grid) // 2
        c.create_rectangle(x0, y0, x0 + grid, y0 + grid, fill=RADAR_BG, outline=RADAR_GRID)
        cx = x0 + radius * cell + cell // 2
        cy = y0 + radius * cell + cell // 2
        for i in range(1, size):
            c.create_line(x0 + i * cell, y0, x0 + i * cell, y0 + grid, fill=RADAR_LINE)
            c.create_line(x0, y0 + i * cell, x0 + grid, y0 + i * cell, fill=RADAR_LINE)
        for mul in (0.5, 1.0):
            rr = radius * cell * mul
            c.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, outline=RADAR_RING)
        c.create_text(x0 + grid - 4, y0 + 4, text="N", fill=FAINT, font=self.f_tiny, anchor="ne")

        # 扫描扇：六层由亮到暗的拖尾扇形 + 前沿亮线，压在网格与圆环之上、
        # 点位之下。句柄交给 _scan_tick，只改起始角就能转起来。
        rs = radius * cell
        if rs >= 12:
            # 从中心往外扩的脉冲环：两环相位错开。建的时候直接按当前相位落到
            # 该在的位置，这样数据刷新重绘的那一帧环不会先缩成一个点再跳回去。
            t_now = time.monotonic()
            for off in PING_PHASES:
                ph = (t_now / PING_PERIOD + off) % 1.0
                rr0 = max(1.0, rs * ph)
                pid = c.create_oval(cx - rr0, cy - rr0, cx + rr0, cy + rr0,
                                    outline=_mix_hex(PING_HEAD, PING_FADE_END,
                                                     ph ** 1.25),
                                    width=2, tags=("hudscan",))
                self._scan_items.append(("ping", pid, off))
            self._scan_geo = (cx, cy, rs)

        nearby = snap.get("nearby") or []
        drawn = 0
        for it in nearby:
            if not it.get("on_radar"):
                continue
            dx, dy = int(it.get("dx", 0)), int(it.get("dy", 0))
            if dx == 0 and dy == 0:
                continue
            px = cx + dx * cell
            py = cy + dy * cell
            col = STYLE_COLORS.get(it.get("style"), NEUTRAL)
            if it.get("style") == "companion":
                c.create_oval(px - 6, py - 6, px + 6, py + 6, outline=TEAL)
            dot = c.create_oval(px - 4, py - 4, px + 4, py + 4, fill=_glow(col, px, py),
                                outline=BG)
            mrad = math.hypot(px - cx, py - cy)
            marks.append((dot, mrad, col, _scan_pal(col)))
            drawn += 1

        # 地面重要物品：按格子聚合，同一格只画最重要的一件并标 +N；◆/★/☆
        # 与下方“地面重要物品”清单同色，位置就是它相对玩家的真实格。
        ground_on = [it for it in (snap.get("ground_valuables") or []) if it.get("on_radar")]
        cells = {}
        for it in ground_on:
            dx, dy = int(it.get("dx", 0)), int(it.get("dy", 0))
            key = (dx, dy)
            bucket = cells.get(key)
            if bucket is None:
                cells[key] = {"item": it, "count": 1}
            else:
                bucket["count"] += 1
                if it.get("priority", 0) > bucket["item"].get("priority", 0):
                    bucket["item"] = it
        for (dx, dy), bucket in cells.items():
            it = bucket["item"]
            px = cx + dx * cell
            py = cy + dy * cell
            if dx == 0 and dy == 0:
                # 与玩家重叠的格子：在玩家菱形的右上方画，仍然指向同一格。
                px, py = cx + 12, cy - 12
            glyph, gcol = GROUND_STYLES.get(it.get("kind"), ("◆", NEUTRAL))
            c.create_oval(px - 7, py - 7, px + 7, py + 7, fill=RADAR_BG, outline="")
            gtxt = c.create_text(px, py, text=glyph, fill=_glow(gcol, px, py),
                                 font=self.f_body_b,
                                 anchor="center")
            mrad = math.hypot(px - cx, py - cy)
            marks.append((gtxt, mrad, gcol, _scan_pal(gcol)))
            if bucket["count"] > 1:
                c.create_text(px + 7, py - 8, text=f"+{bucket['count'] - 1}", fill=gcol,
                              font=self.f_tiny, anchor="w")

        # 地城导览：楼梯和 Boss 也按真实相对格落点；找不到/未解锁不画假位置。
        dungeon = snap.get("dungeon") if isinstance(snap.get("dungeon"), dict) else {}
        dng_stairs_on = []
        if dungeon.get("available") and dungeon.get("stairs_readable"):
            occupied = set()
            for it in (dungeon.get("stairs") or []):
                dx, dyi = int(it.get("dx", 0)), int(it.get("dy", 0))
                kind = str(it.get("kind") or "")
                key = (kind, dx, dyi)
                if abs(dx) > radius or abs(dyi) > radius or key in occupied:
                    continue
                occupied.add(key)
                px, py = cx + dx * cell, cy + dyi * cell
                if dx == 0 and dyi == 0:
                    px, py = cx + 22, cy + 8
                locked = bool(it.get("locked")) if kind == "down" else False
                glyph = "锁" if locked else ("上" if kind == "up" else "下")
                col = TEAL if kind == "up" else (GOLD if not locked else DIM)
                c.create_oval(px - 7, py - 7, px + 7, py + 7, fill=RADAR_BG, outline=col)
                stxt = c.create_text(px, py, text=glyph, fill=_glow(col, px, py),
                                     font=self.f_tiny,
                                     anchor="center")
                mrad = math.hypot(px - cx, py - cy)
                marks.append((stxt, mrad, col, _scan_pal(col)))
                dng_stairs_on.append(it)
            boss = dungeon.get("boss") if isinstance(dungeon.get("boss"), dict) else None
            if dungeon.get("boss_status") == "alive" and boss:
                dx, dyb = int(boss.get("dx", 0)), int(boss.get("dy", 0))
                if abs(dx) <= radius and abs(dyb) <= radius:
                    px, py = cx + dx * cell, cy + dyb * cell
                    if dx == 0 and dyb == 0:
                        px, py = cx - 22, cy + 8
                    c.create_oval(px - 7, py - 7, px + 7, py + 7, fill=RADAR_DANGER, outline=ROSE)
                    btxt = c.create_text(px, py, text="B", fill=_glow(ROSE, px, py),
                                         font=self.f_tiny,
                                         anchor="center")
                    mrad = math.hypot(px - cx, py - cy)
                    marks.append((btxt, mrad, ROSE, _scan_pal(ROSE)))

        # 待交付委托的委托人：金色圆标压在同格其他点上，位置仍是真实相对格。
        quest_on = [it for it in (snap.get("turnin_quests") or []) if it.get("on_radar")]
        for it in quest_on:
            dx, dyq = int(it.get("dx", 0)), int(it.get("dy", 0))
            px, py = cx + dx * cell, cy + dyq * cell
            if dx == 0 and dyq == 0:
                px, py = cx - 14, cy - 14
            qdot = c.create_oval(px - 8, py - 8, px + 8, py + 8,
                                 fill=_glow(GOLD, px, py), outline="#fff4ce")
            c.create_text(px, py, text="委", fill=BG, font=self.f_tiny, anchor="center")
            mrad = math.hypot(px - cx, py - cy)
            marks.append((qdot, mrad, GOLD, _scan_pal(GOLD)))
        # 玩家：中心金色菱形。
        me = c.create_polygon(cx, cy - 8, cx + 8, cy, cx, cy + 8, cx - 8, cy,
                              fill=GOLD, outline="#fff4ce")
        marks.append((me, 0.0, GOLD, _scan_pal(GOLD)))
        foot = f"● {drawn} / {len(nearby)}"
        if ground_on:
            foot += f"  ◆ {len(ground_on)}"
        if quest_on:
            foot += f"  ●委 {len(quest_on)}"
        if dng_stairs_on:
            foot += f"  梯{len(dng_stairs_on)}"
        c.create_text(x0 + 4, y0 + grid - 3, text=foot, fill=FAINT,
                      font=self.f_tiny, anchor="sw")

        # 右侧最近的人：名字 + 身份 + 短方向。
        rx = 258
        if not nearby:
            c.create_text(rx, y1 + 16, text="附近没有读到人物", fill=DIM, font=self.f_small, anchor="nw")
            return
        c.create_text(rx, y1 + 6, text="最近的人", fill=FAINT, font=self.f_tiny, anchor="nw")
        for i, it in enumerate(nearby[:5]):
            yy = y1 + 25 + i * 37
            col = STYLE_COLORS.get(it.get("style"), NEUTRAL)
            c.create_oval(rx, yy + 5, rx + 7, yy + 12, fill=col, outline="")
            name = str(it.get("name") or "未知名")
            if len(name) > 12:
                name = name[:11] + "…"
            c.create_text(rx + 13, yy, text=name, fill=TEXT, font=self.f_small_b, anchor="nw")
            detail = f"{it.get('short_role', '居民')} · {compact_direction(int(it.get('dx', 0)), int(it.get('dy', 0)))}"
            c.create_text(rx + 13, yy + 16, text=detail, fill=DIM, font=self.f_tiny, anchor="nw")

    def _draw_empty_state(self, c):
        c.create_rectangle(14, 48, W - 14, 116, fill=PANEL, outline=BORDER)
        c.create_text(29, 63, text="等待实时数据…", fill=DIM, font=self.f_body, anchor="nw")
        c.create_text(29, 88, text="请先启动游戏、读档，并让艾琳军师接入", fill=FAINT,
                      font=self.f_small, anchor="nw")
        c.create_rectangle(14, 212, 248, 428, fill=PANEL, outline=BORDER)
        c.create_text(131, 320, text="雷达待机", fill=FAINT, font=self.f_small, anchor="center")
        c.create_text(16, 436, text="✦ 地面重要物品", fill=GOLD, font=self.f_section, anchor="nw")
        c.create_text(18, 458, text="等待读取当前地图地面物品…", fill=DIM,
                      font=self.f_small, anchor="nw")
        ys = LOWER_SHIFT
        c.create_text(16, 437 + ys, text="✦ 行囊亮点", fill=GOLD, font=self.f_section, anchor="nw")
        c.create_text(18, 460 + ys, text="尚未读到行囊", fill=DIM, font=self.f_small, anchor="nw")
        c.create_text(16, 550 + ys, text="✦ 艾琳的判断", fill=GOLD, font=self.f_section, anchor="nw")
        c.create_rectangle(14, 569 + ys, W - 14, self._h - 14, fill=PANEL, outline=BORDER)
        c.create_text(29, 584 + ys, text=self._ai_text, fill=TEXT, font=self.f_body,
                      anchor="nw", width=W - 58)


def main():
    parser = argparse.ArgumentParser(description="艾琳 · 旅途 HUD（只读覆盖层）")
    parser.add_argument("--state-path", default=None, help="测试用：指定 state_latest.json 的替代路径")
    parser.add_argument("--no-ai", action="store_true", help="不请求模型；只用本地规则短讯")
    parser.add_argument("--no-voice", action="store_true", help="不播放预录提示音")
    parser.add_argument("--reset-position", action="store_true", help="忽略上次窗口位置")
    args = parser.parse_args()
    RUNTIME.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    try:
        ElonaHud(root, args)
    except Exception:
        hud_log("hud start error " + traceback.format_exc())
        try:
            root.destroy()
        except Exception:
            pass
        raise
    root.mainloop()


if __name__ == "__main__":
    main()
