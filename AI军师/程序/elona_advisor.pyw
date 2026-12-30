# -*- coding: utf-8 -*-
"""艾琳 · ElonaPlus AI 军师（桌面侧栏原型）。

运行方式：
    pythonw.exe elona_advisor.pyw
    python.exe  elona_advisor.pyw --demo-question "这个城市有什么历史？"
"""
from __future__ import annotations

import ctypes
import copy
import base64
from collections import deque
import json
import os
import queue
import re
import subprocess
import sys
import json
import threading
import time
import traceback
import webbrowser
from pathlib import Path

try:
    import winsound
except ImportError:  # 非 Windows 环境下只保留文字功能
    winsound = None

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import tkinter as tk  # noqa: E402
from tkinter import font as tkfont  # noqa: E402

import engine  # noqa: E402
import ai_backend  # noqa: E402
import ai_config  # noqa: E402
import language_reply  # noqa: E402
import speech_show  # noqa: E402
import voice_tts  # noqa: E402
import voice_output  # noqa: E402
import game_autostart  # noqa: E402
import memory_agent  # noqa: E402
import memory_store  # noqa: E402
import memory_semantic  # noqa: E402
import mood  # noqa: E402
import personality  # noqa: E402
import save_slots  # noqa: E402
import usage_stats  # noqa: E402
import layout_board  # noqa: E402
import card_ui  # noqa: E402
import font_setup  # noqa: E402
import live2d_link  # noqa: E402
import live2d_director  # noqa: E402
import live2d_skin_manager  # noqa: E402
import live2d_pet  # noqa: E402
import pet_speech  # noqa: E402
import settings_ui as settings_ui_mod  # noqa: E402
import memory_ui as memory_ui_mod  # noqa: E402
import personality_ui as personality_ui_mod  # noqa: E402
import world_map  # noqa: E402
import map_window  # noqa: E402
import map_api  # noqa: E402
import clothing_state  # noqa: E402
import clothing_ui  # noqa: E402
import mobile_server  # noqa: E402
from settings_ui import SettingsDialog  # noqa: E402
from memory_ui import MemoryDialog  # noqa: E402
from personality_ui import PersonalityDialog  # noqa: E402

APP_TITLE = "艾琳 · ElonaPlus AI 军师"
# 配色取自顶部绘卷：黄昏森林的墨青石墨底 + 灯笼暖金，低饱和、层次靠明度拉开。
BG = "#0d1413"
PANEL = "#17211f"
PANEL2 = "#1e2a28"
PANEL3 = "#273533"
LINE = "#384a46"
LINE_SOFT = "#2a3836"
GOLD = "#e8c07c"
GOLD_SOFT = "#c9a86c"
TEXT = "#e9efec"
MUTED = "#9aaba7"
DIM = "#70837f"
TEAL = "#74d6c1"
ROSE = "#ef8f9c"
BLUE = "#84c3dc"
GREEN = "#7ed8b4"
BAR_EMPTY = "#243230"
FONT = "Microsoft YaHei UI"       # 正文：启动时解析成思源黑体
FONT_T = "Microsoft YaHei UI"     # 标题 / 展示：启动时解析成鸿蒙黑体
FONT_FALLBACK = "Microsoft YaHei"
ROOT = HERE.parent                 # AI军师/
RUNTIME = ROOT / "runtime"
RUNTIME.mkdir(exist_ok=True)

# 顶部绘卷横幅：默认用这张艾琳主题画，可以右键换成自己的图。
BANNER_H = 96
SUB_TEXT = "ELONA AI 军师"
BANNER_DIR = ROOT / "素材" / "界面"
BANNER_DEFAULT = BANNER_DIR / "绘卷_艾琳.png"

# 表情差分：文件名就是情绪名（素材/表情/害羞.png）。缺图或缺 Pillow 时自动退回占位框。
# 像素风试行：FACE_MODE 决定读哪一套——
#   "粗" = 素材/表情/像素化_粗/（64×85 网格，面板尺寸下才看得出像素块）
#   "细" = 素材/表情/像素化/（96×128 网格，与 像素小人方案A 同颗粒，原尺寸看更像像素画）
#   "原图" = 素材/表情/（恢复原图）
# 只在主目录里挑文件，缺的（比如 像素、画风）自动退回原图。
FACE_DIR_ORIG = ROOT / "素材" / "表情"
FACE_PIXEL_FINE = FACE_DIR_ORIG / "像素化"
FACE_PIXEL_COARSE = FACE_DIR_ORIG / "像素化_粗"
FACE_MODE = "细"
FACE_PIXEL_DIRS = {"粗": FACE_PIXEL_COARSE, "细": FACE_PIXEL_FINE}
FACE_DIR = FACE_PIXEL_DIRS.get(FACE_MODE, FACE_DIR_ORIG)
FACE_PIXEL_STYLE = FACE_MODE in FACE_PIXEL_DIRS
# 动态表情：素材/像素/表情动2/128/<情绪>/ 下有一整套逐帧图，立绘位就循环播动画；
# 缺目录或读不出来时才退回 FACE_DIR 里的静态 PNG，界面逻辑不变。
FACE_ANIM_DIR = ROOT / "素材" / "像素" / "表情动2" / "128"
# 立绘位优先用 256 档原帧：128 档是 256 的 2:1 降采样，细小边缘会被削掉一层，
# 再被整数放大画上屏就成了毛边。256 档按 1:1 画出来正合立绘框，也最保真。
FACE_ANIM_DIR_HI = ROOT / "素材" / "像素" / "表情动2" / "256"
FACE_ANIM_MS = 42              # 24fps，和像素素材本来的节奏一致
FACE_ANIM_RAW_KEEP = 3         # 原帧只留最近这几种情绪，19 套全挂着太吃内存
FACE_ANIM_PHOTO_KEEP = 2       # 按尺寸缩放后的 PhotoImage 只留两版（当前尺寸 + 上一版）
FACE_ORDER = ("平静", "高兴", "大笑", "生气", "惊讶", "担心", "得意",
              "无奈", "困惑", "嫌弃", "委屈", "期待", "认真",
              "疲惫", "吃醋", "思考", "害羞", "害羞支吾", "恼羞",
              "像素", "画风")
# 桌宠启动/重连期间先替 AI 的表演留一小段时间。超时仍未连上就丢掉，
# 避免很久以后重连时突然补做一句旧回答的动作。
L2D_PENDING_TTL = 30.0
# 顶栏头像：优先用像素版（JRPG 头像框那种），没有再退回 Q 版圆章。
SEAL_FILE = ROOT / "素材" / "头像" / "艾琳头像.png"
SEAL_PIXEL = ROOT / "素材" / "头像" / "艾琳_像素.png"
# 顶栏三块小牌（记忆 / 性格 / 置顶）用的像素小艾琳，各一个动作
CHIP_PIXEL = ROOT / "素材" / "头像" / "像素_小.png"
# 弹出菜单右下角的水印：像素小人本体（在 AI军师 的上一层目录里）
MENU_WATERMARK = (ROOT.parent / "艾琳皮肤_Live2D设计" / "像素小人"
                  / "艾琳_像素小人_方案A_透明底.png")
CHIP_ICONS = {
    "记忆": ROOT / "素材" / "头像" / "小牌_记忆.png",
    "性格": ROOT / "素材" / "头像" / "小牌_性格.png",
    "置顶": ROOT / "素材" / "头像" / "小牌_置顶.png",
    "地图": ROOT / "素材" / "头像" / "小牌_地图.png",
    "布局": ROOT / "素材" / "头像" / "小牌_布局.png",
    "菜单": ROOT / "素材" / "头像" / "小牌_菜单.png",
}
# 大卡片的背景插画：状态卡是森林古道回头招手，故事卡是夜里旅馆读书
CARD_ART = {
    "state": ROOT / "素材" / "界面" / "卡面_状态.png",
    "story": ROOT / "素材" / "界面" / "卡面_故事.png",
}
# 对话区的背景插画：艾琳双手背在身后、弯腰把脸凑到镜头前笑
CHAT_ART = ROOT / "素材" / "界面" / "对话_艾琳.png"
# 输入框顶上那条像素绘本：像素小艾琳追着一只史莱姆跑
INPUT_ART = ROOT / "素材" / "界面" / "输入_像素.png"
# 「看图片」按钮左边那个像素小艾琳（举放大镜）
LOOK_ICON = ROOT / "素材" / "头像" / "小牌_看图片_26.png"
# 每张插画的「看点」在原图里的位置（比例），裁切时以它为中心，免得把脸切掉
CARD_FOCUS = {
    "state": (0.50, 0.50),
    "story": (0.50, 0.50),
}

# 像素风装饰：卡片四角括号、标题下的点阵细线、分段式属性条
PX_GOLD = "#c9a86c"
PX_DIM = "#2f4a45"
PX_SPARK = "#7d6a44"
# 输入区那条像素画底下的「路面」色：输入框直接坐在这块纯色上，和画无缝
ROAD = "#151916"
ROAD2 = "#20261f"
try:
    from PIL import Image, ImageTk, ImageEnhance
    _PIL_OK = True
except Exception:                  # 没装 Pillow 也要能正常聊天
    Image = None
    ImageTk = None
    _PIL_OK = False

WELCOME = ("旅人，我在。你尽管去探索——我会在这边守着你的状态，"
           "也会替你读那些转瞬即逝的旁白与故事。想听韦尔尼斯的旧事，"
           "或者只是累了想听个小故事，都可以问我。")

# 现实在线时钟的防空转：游戏状态一整分钟没有变化就暂停走表，
# 直到读到下一次真实状态变化（回合/位置/属性/行囊等）。
PLAY_CLOCK_IDLE_LIMIT = 60.0


def log_line(msg):
    try:
        with open(RUNTIME / "ui.log", "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def parse_answer_directives(raw_answer, state=None, director=None):
    """先剥离后台指令再展示：返回 (干净正文, 表演结果, 地图指令, 衣物事件)。

    地图、Live2D、衣物标记都只认回复末尾的指令段；地图和 Live2D 各只有一条，
    衣物可以多条（每条独占一行）。从尾部反复拆掉当前最靠后的那一种，直到
    末尾全是正文：这样三种标记无论谁在前谁在后都能生效，正文只显示一次。
    正文中间提到或举例的衣物标记不执行、也不删除，按普通正文保留。
    所有错误都在这里降级成清洗，不让一条坏标记拖垮正常回答。
    """
    if isinstance(raw_answer, str):
        text = raw_answer
    else:
        text = "" if raw_answer is None else str(raw_answer)
    try:
        region_id = world_map.region_for_state(state)
    except Exception:
        log_line("world map region error: " + traceback.format_exc())
        region_id = None
    map_command = None
    # 从右往左拆：最末尾可能是衣物、地图或 Live2D。每拆掉一层就重试，
    # 所以“衣物→地图→表演→衣物”这种交错顺序也都能读到，且衣物事件
    # 最后按原文从上到下的顺序拼回，不会因从尾部拆而倒序执行。
    cloth_chunks = []
    cloth_failed = False
    map_failed = False
    live_done = False
    performance = live2d_director.ParsedPerformance(text.strip())
    while True:
        if not cloth_failed:
            try:
                new_text, events = clothing_state.parse_reply(
                    text, max_events=clothing_state.MAX_EVENTS_PER_REPLY)
                if events:
                    cloth_chunks.append(events)
                if new_text != text:
                    text = new_text
                    continue
            except Exception:
                log_line("clothing parse error: " + traceback.format_exc())
                cloth_failed = True
                try:
                    new_text = clothing_state.strip_marker_spans(text)
                except Exception:
                    new_text = text
                if new_text != text:
                    text = new_text
                    continue
        if not map_failed:
            try:
                reply = world_map.parse_reply(text, region_id=region_id, state=state)
                if map_command is None and reply.command is not None:
                    map_command = reply.command
                if reply.text != text:
                    text = reply.text
                    continue
            except Exception:
                log_line("world map parse error: " + traceback.format_exc())
                map_failed = True
                try:
                    new_text = world_map.strip_marker_spans(text)
                except Exception:
                    new_text = text
                if new_text != text:
                    text = new_text
                    continue
        if not live_done:
            live_done = True
            try:
                parser = director if director is not None else live2d_director
                performance = parser.parse_reply(text)
                new_text = performance.text
            except Exception:
                log_line("live2d parse error: " + traceback.format_exc())
                try:
                    new_text = live2d_director.strip_marker_spans(text)
                except Exception:
                    new_text = text
                performance = live2d_director.ParsedPerformance(new_text.strip())
            if new_text != text:
                text = new_text
                continue
        break
    cloth_events = [event for chunk in reversed(cloth_chunks) for event in chunk]
    cloth_events = cloth_events[:clothing_state.MAX_EVENTS_PER_REPLY]
    try:
        text = world_map.strip_marker_spans(text)
    except Exception:
        log_line("world map cleanup error: " + traceback.format_exc())
    return text, performance, map_command, cloth_events


class PixelRule(tk.Canvas):
    """标题下面的一条点阵细线：2×2 小方块按疏密排开，像老 RPG 的分栏线。"""

    def __init__(self, parent, bg=None, fg=None, dim=None, height=4):
        bgc = bg or parent.cget("bg")
        super().__init__(parent, height=height, bg=bgc, highlightthickness=0,
                         bd=0, takefocus=0)
        self._fg = fg or PX_GOLD
        self._dim = dim or PX_DIM
        self.bind("<Configure>", self._draw)

    def _draw(self, _event=None):
        c = self
        c.delete("pixrule")
        w = c.winfo_width()
        if w <= 2:
            return
        step = 6
        i = 0
        x = 0
        while x < w - 3:
            # 每第 4 块换成暗色，形成疏密节奏，不做成一整条死线
            color = self._fg if (i % 4) else self._dim
            c.create_rectangle(x, 1, x + 3, 3, fill=color, outline="", tags="pixrule")
            x += step
            i += 1


def pixel_corners(parent, bg=None, gold=None, dim=None, arm=11, thick=2):
    """在方框四角贴像素括号（阶梯状 L + 一颗游离像素），给平面卡片一点游戏 UI 的边角装饰。

    用 place 浮在四角，不占布局空间，也不改内容排版。
    """
    bgc = bg or parent.cget("bg")
    gold = gold or PX_GOLD
    dim = dim or PX_DIM
    size = arm + 3
    spots = {
        "nw": ({"x": 1, "y": 1}, {"x": 1, "y": 1}),
        "ne": ({"relx": 1.0, "y": 1, "anchor": "ne", "x": -1}, None),
        "sw": ({"rely": 1.0, "x": 1, "anchor": "sw", "y": -1}, None),
        "se": ({"relx": 1.0, "rely": 1.0, "anchor": "se", "x": -1, "y": -1}, None),
    }
    out = []
    for corner, (place_kw, _unused) in spots.items():
        c = tk.Canvas(parent, width=size, height=size, bg=bgc,
                      highlightthickness=0, bd=0, takefocus=0)
        color = gold if corner in ("nw", "se") else dim
        # 横向臂 + 纵向臂
        if corner == "nw":
            c.create_rectangle(0, 0, arm, thick, fill=color, outline="")
            c.create_rectangle(0, 0, thick, arm, fill=color, outline="")
            c.create_rectangle(arm - 3, arm - 3, arm - 1, arm - 1,
                               fill=PX_SPARK, outline="")
        elif corner == "ne":
            c.create_rectangle(0, 0, arm, thick, fill=color, outline="")
            c.create_rectangle(size - thick, 0, size, arm, fill=color, outline="")
        elif corner == "sw":
            c.create_rectangle(0, size - thick, arm, size, fill=color, outline="")
            c.create_rectangle(0, size - arm, thick, size, fill=color, outline="")
        else:
            c.create_rectangle(0, size - thick, arm, size, fill=color, outline="")
            c.create_rectangle(size - thick, size - arm, size, size,
                               fill=color, outline="")
            c.create_rectangle(3, 3, 5, 5, fill=PX_SPARK, outline="")
        c.place(**place_kw)
        # Canvas 的 lift 被 tag_raise 覆盖了，这里要抬的是控件本身
        tk.Misc.lift(c)
        out.append(c)
    return out


class PixelChip(tk.Canvas):
    """顶栏上的一块像素小牌：像素艾琳头像 + 一行小字。

    悬停时边框点亮、四角铆钉转金；点下去执行命令。`toggle=True` 的牌子
    按「开关」用——亮边表示开着（比如置顶），右端还留一颗小灯。
    """

    H = 34
    ICON = 30

    def __init__(self, parent, text="", photo=None, command=None,
                 toggle=False, active=False):
        super().__init__(parent, height=self.H, width=10, bg=PANEL2,
                         highlightthickness=0, bd=0, takefocus=0, cursor="hand2")
        self._text = text
        self._photo = photo
        self._command = command
        self._toggle = bool(toggle)
        self.active = bool(active)
        self._hover = False
        self._cw = 10
        self._font = (FONT, 9)
        try:
            self._fnt = tkfont.Font(root=parent, font=self._font)
        except Exception:
            self._fnt = None
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self._resize()

    # ---------------------------------------------------------------- 交互
    def _on_enter(self, _e=None):
        self._hover = True
        self._draw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._draw()

    def _on_click(self, _e=None):
        if self._toggle:
            self.active = not self.active
            self._draw()
        if callable(self._command):
            self._command()

    # ---------------------------------------------------------------- 状态
    def set_text(self, text):
        if text == self._text:
            return
        self._text = text
        self._resize()

    def set_active(self, on):
        if bool(on) == self.active:
            return
        self.active = bool(on)
        self._draw()

    def configure(self, **kw):
        """兼容旧按钮写法：接 text / active；其余参数（width 等）转发给原生 Canvas。

        padx / pady 是旧 tk.Button 的紧凑写法，这里没有内边距概念，直接吞掉，
        免得窄窗切换时 configure(padx=...) 抛 TclError。
        """
        if "text" in kw:
            self.set_text(kw.pop("text"))
        if "active" in kw:
            self.set_active(kw.pop("active"))
        kw.pop("padx", None)
        kw.pop("pady", None)
        if kw:
            super().configure(**kw)

    def _measure(self):
        if self._fnt is not None:
            try:
                return self._fnt.measure(self._text)
            except Exception:
                pass
        return len(self._text) * 11

    def _resize(self):
        tx = 4 + self.ICON + 6 if self._photo is not None else 7
        tail = 15 if self._toggle else 6   # 开关态的牌子右端要给小灯留位
        self._cw = tx + self._measure() + tail
        try:
            self.configure(width=self._cw)
        except tk.TclError:
            pass
        self._draw()

    # ---------------------------------------------------------------- 绘制
    def _draw(self):
        c = self
        try:
            c.delete("all")
        except tk.TclError:
            return
        w, h = self._cw, self.H
        lit = self.active or self._hover
        c.create_rectangle(0, 0, w, h, fill=PANEL3 if self._hover else PANEL2, outline="")
        c.create_rectangle(0, 0, w - 1, h - 1, outline="#070d0c")
        c.create_rectangle(1, 1, w - 2, h - 2, outline=PX_GOLD if lit else PX_DIM)
        rivet = PX_GOLD if lit else PX_SPARK
        for cx, cy in ((1, 1), (w - 4, 1), (1, h - 4), (w - 4, h - 4)):
            c.create_rectangle(cx, cy, cx + 3, cy + 3, fill=rivet, outline="")
        y = (h - self.ICON) // 2
        if self._photo is not None:
            c.create_image(4, y, image=self._photo, anchor="nw")
            tx = 4 + self.ICON + 6
        else:
            tx = 7
        if self._toggle and not self.active:
            fg = MUTED
        elif self.active:
            fg = PX_GOLD
        else:
            fg = TEXT
        c.create_text(tx, h // 2, anchor="w", text=self._text, fill=fg,
                      font=self._font)
        # 开关态：右端一颗小灯，亮着=开着
        if self._toggle:
            lx, ly = w - 9, h // 2 - 3
            if self.active:
                c.create_rectangle(lx, ly, lx + 4, ly + 5, fill=PX_GOLD, outline="")
            else:
                c.create_rectangle(lx, ly, lx + 4, ly + 5, outline=PX_DIM)


class StatusChip(tk.Canvas):
    """顶栏右端的状态小牌：一颗像素小灯 + 一行粗体小字。

    和 PixelChip 同高（34）、同一套边框语言——外黑描边、内层暗金细线、
    四角铆钉，只是不能点。灯色就是链路状态：接入=青、等待=灰、重连=暖金。
    """

    H = 34
    DOT = 7

    def __init__(self, parent, text="等待游戏", tone=MUTED):
        super().__init__(parent, height=self.H, width=10, bg=PANEL2,
                         highlightthickness=0, bd=0, takefocus=0)
        self._text = self._clean(text)
        self._tone = tone
        self._font = (FONT, 9, "bold")
        try:
            self._fnt = tkfont.Font(root=parent, font=self._font)
        except Exception:
            self._fnt = None
        self._cw = 10
        self._resize()

    @staticmethod
    def _clean(text):
        # 旧写法把状态灯写在文字里（"● 已接入"），现在灯是画出来的，去掉圆点
        return str(text).replace("●", "").strip()

    # ------------------------------------------------------------ 对外接口
    def set(self, text=None, tone=None):
        if text is not None:
            self._text = self._clean(text)
        if tone is not None:
            self._tone = tone
        self._resize()

    def cget(self, key):
        if key == "text":
            return self._text
        if key in ("fg", "tone"):
            return self._tone
        return super().cget(key)

    def configure(self, **kw):
        text = kw.pop("text", None)
        tone = kw.pop("fg", None) or kw.pop("tone", None)
        kw.pop("padx", None)
        kw.pop("pady", None)
        if kw:
            super().configure(**kw)
        if text is not None or tone is not None:
            self.set(text, tone)

    # ---------------------------------------------------------------- 绘制
    def _measure(self):
        if self._fnt is not None:
            try:
                return self._fnt.measure(self._text)
            except Exception:
                pass
        return len(self._text) * 11

    def _resize(self):
        self._cw = 11 + self.DOT + 6 + self._measure() + 11
        try:
            self.configure(width=self._cw)
        except tk.TclError:
            return
        self._draw()

    def _draw(self):
        c = self
        try:
            c.delete("all")
        except tk.TclError:
            return
        w, h = self._cw, self.H
        c.create_rectangle(0, 0, w, h, fill=PANEL2, outline="")
        c.create_rectangle(0, 0, w - 1, h - 1, outline="#070d0c")
        c.create_rectangle(1, 1, w - 2, h - 2, outline=PX_DIM)
        for cx, cy in ((1, 1), (w - 4, 1), (1, h - 4), (w - 4, h - 4)):
            c.create_rectangle(cx, cy, cx + 3, cy + 3, fill=PX_SPARK, outline="")
        # 像素小灯：一圈黑描边包着灯体，比直接画个圆点更像像素件
        lx, ly = 13, h // 2 - self.DOT // 2
        c.create_rectangle(lx - 1, ly - 1, lx + self.DOT, ly + self.DOT,
                           fill="#070d0c", outline="")
        c.create_rectangle(lx, ly, lx + self.DOT - 1, ly + self.DOT - 1,
                           fill=self._tone, outline="")
        c.create_rectangle(lx + 1, ly + 1, lx + 2, ly + 2,
                           fill="#f2fbf7", outline="")
        if self._tone == TEAL:
            fg = TEXT
        elif self._tone in (GOLD_SOFT, GOLD):
            fg = GOLD_SOFT
        else:
            fg = MUTED
        c.create_text(lx + self.DOT + 6, h // 2, anchor="w", text=self._text,
                      fill=fg, font=self._font)


def _is_chip(w):
    """这个顶栏控件是不是自绘小牌（PixelChip）：高亮走 set_active，不是 bg/fg。"""
    return isinstance(w, PixelChip)


class DarkScrollbar(tk.Canvas):
    """深色细滚动条。

    Windows 原生 Scrollbar 会无视 bg/troughcolor，依旧是一条亮灰条。
    这里用 Canvas 画一条圆角细轨：静态是低对比蓝灰，悬停时变成暖金。
    """

    def __init__(self, parent, command=None, **kw):
        super().__init__(parent, width=12, bg=BG, highlightthickness=0, bd=0,
                         takefocus=0, **kw)
        self._command = command
        self._first, self._last = 0.0, 1.0
        self._drag_off = None
        self._hover = False
        self.bind("<Configure>", lambda _e: self._redraw())
        self.bind("<Button-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<MouseWheel>", self._on_wheel)

    def set(self, first, last):
        try:
            self._first = max(0.0, min(1.0, float(first)))
            self._last = max(self._first, min(1.0, float(last)))
        except (TypeError, ValueError):
            return
        self._redraw()

    def _metrics(self):
        w, h = max(1, self.winfo_width()), max(1, self.winfo_height())
        span = max(0.0, self._last - self._first)
        thumb = min(float(h), max(24.0, span * h))
        top = max(0.0, min(self._first * h, h - thumb))
        return w, h, span, top, thumb

    def _redraw(self):
        self.delete("all")
        w, h, span, top, thumb = self._metrics()
        if w < 4 or h < 8 or span >= 0.999:
            return
        x = w / 2.0
        self.create_line(x, 4, x, h - 4, width=3, capstyle="round",
                         fill="#17283d")
        color = GOLD_SOFT if self._hover else "#47698f"
        self.create_line(x, top + 4, x, top + thumb - 4, width=6,
                         capstyle="round", fill=color)

    def _on_press(self, event):
        w, h, span, top, thumb = self._metrics()
        if span >= 0.999 or not self._command:
            return "break"
        if top <= event.y <= top + thumb:
            self._drag_off = event.y - top
        else:
            self._command("scroll", -1 if event.y < top else 1, "pages")
        return "break"

    def _on_drag(self, event):
        if self._drag_off is None or not self._command:
            return "break"
        w, h, span, top, thumb = self._metrics()
        new_top = max(0.0, min(h - thumb, event.y - self._drag_off))
        self._command("moveto", new_top / float(h))
        return "break"

    def _on_release(self, _event):
        self._drag_off = None
        return "break"

    def _on_enter(self, _event):
        self._hover = True
        self._redraw()

    def _on_leave(self, _event):
        self._hover = False
        self._drag_off = None
        self._redraw()

    def _on_wheel(self, event):
        if self._command and event.delta:
            steps = int(-event.delta / 120) * 3
            if steps:
                self._command("scroll", steps, "units")
        return "break"


def dark_scrollbar(parent, command):
    return DarkScrollbar(parent, command=command)


def map_prompt_for_request(state, cfg):
    """「地图跳转」开着时才附带本轮的地图资料与标记用法；关掉返回空串。"""
    if not ai_config.map_jump_enabled(cfg):
        return ""
    return world_map.build_ai_prompt(state)


def map_jump_skip_reason(question, command, cfg, proactive=False):
    """自动开图的最后一道本地校验：返回空串才执行 MAP 标记，否则返回跳过原因。"""
    if not ai_config.map_jump_enabled(cfg):
        return "设置里已关闭地图跳转"
    if not world_map.map_request_allowed(question or "", command, proactive=proactive):
        return "旅人本轮没有明确问路或要求看地图"
    return ""


class AdvisorApp:
    def __init__(self, root: tk.Tk, demo_question=None):
        self.root = root
        self.engine = engine.AdvisorEngine()
        self.config = ai_config.load_config()
        # 独立的 Live2D 连接配置（默认关闭）。没有这个模块的桌宠也不影响原功能。
        _l2d_cfg = live2d_link.load_config()
        self.l2d = live2d_director.Live2DDirector(_l2d_cfg)
        # 皮肤列表与“保存过选择、连接后自动同步”在独立小状态机里；只走本机 API。
        self.l2d_skins = live2d_skin_manager.Live2DSkinManager(self.l2d)
        # 桌宠本体与连接层分开管理：开关负责启停，连接层只负责在线时的表演。
        self._l2d_pet = live2d_pet.LocalPetManager()
        self._l2d_switch_on = bool(_l2d_cfg.get("enabled"))
        self._l2d_pet_busy = False
        self._l2d_pet_action = None
        self._l2d_pet_note = ""
        self._l2d_pet_switch = None
        self._l2d_pet_switch_shown = None
        self._l2d_status_shown = None
        self._settings_win = None
        self._memory_win = None
        self._personality_win = None
        self._map_win = None
        self._clothing_win = None
        self._hud_win = None
        # 衣物三层状态：wardrobe / baseline 落盘，temporary_overrides 只在本进程内存里。
        try:
            self.clothing = clothing_state.ClothingState()
        except Exception:
            self.clothing = None
            log_line("clothing init error: " + traceback.format_exc())
        # 接入游戏并识别出存档槽之后才创建；每个角色存档单独一份记忆/性格。
        self.memory_store = None
        self.personality_store = None
        self.mood_store = None
        self.active_slot = None
        self._memory_jobs = 0
        self._memory_generation = 0
        self._memory_turns = 0
        self._memory_backfill_stop = False
        self._pending_exchange = None
        # 回答回来时桌宠可能还在启动：暂存最新一次 AI 表演，连上后补发。
        self._pending_l2d_performance = None
        # 看图片改成「先截图、再自己写话」：截图只驻留内存，绝不自动发送。
        self._pending_shot_b64 = None
        # 主动搭话用的微型回合日志：只记真实读到的地点/剧情，供她按触发回合找话头。
        self._turn_journal = []
        self._last_question = ""
        self.state = None
        self.story = ""
        self.story_kind = ""
        self.history = []
        self.busy = False
        self.ui_q = queue.Queue()
        # 本地日语语音：只有配置里 voice.enabled 且回复语言是日语时才会真正排队合成。
        self.voice = voice_tts.VoiceSpeaker(
            self.config, notify=lambda ev: self.ui_q.put(("voice", ev)))
        # 本地朗读单独选路：电脑音响（默认）或蓝牙耳机；蓝牙不可用自动回退音响。
        self.voice_output = voice_output.VoiceOutputPlayer(
            notify=lambda ev: self.ui_q.put(("voice_output", ev)), log=log_line)
        self._voice_output_started = {}
        # 语音合成完成后优先交给桌宠：它负责气泡、播放和嘴型；未启用/失败则本机播放。
        self.pet_speech = pet_speech.PetSpeechBridge(
            lambda: self.l2d.config,
            notify=lambda ev: self.ui_q.put(("pet_speech", ev)),
            log=log_line)
        self._voice_seq = -1
        self._voice_answer_footer = ""
        self._voice_display_text = ""
        self._pet_speech_pending = None
        # 第二阶段：一条回答拆成几句依次朗读。没有计划时完全走原来的整段语音。
        self._voice_show = None
        self._voice_show_token = 0
        self._voice_show_timer = None
        # 气泡与语音分开之后：只开气泡、不朗读时，也有独立的逐句计划与计时器。
        self._bubble_show = None
        self._bubble_show_token = 0
        self._bubble_show_timer = None
        self._bubble_seq = 0
        # 第三阶段：桌宠上的点按/抚摸/拖动由主进程记录，军师按间隔阈值接话。
        self._interaction_timer = None
        self._interaction_pending = None
        self._interaction_last_mono = 0.0
        self.model_ready = False
        self.model_checked = False
        self._last_turn = None
        # 现实时钟：只在 engine.game_alive 为真时按 monotonic 增量累计在线秒数。
        self._clock_mono = time.monotonic()
        self._play_saved_at = 0.0
        # 游戏操作检测：以去掉读取时间后的状态指纹变化近似「刚操作过」。
        self._activity_sig = None
        self._activity_mono = None
        # 主动搭话：anchored at the game turn when the last exchange ended;
        # stage 0/1/2 means wait N/2N/4N turns if she spoke but got no reply.
        self._proactive_anchor_turn = None
        self._proactive_stage = 0
        self._pulse_job = None
        self._pending_demo = demo_question
        self._demo_started = False
        self._closing = False
        self.topmost = True
        # 响应式布局状态：窄窗收紧顶栏/快捷条，矮窗自动收起立绘，把空间让给聊天。
        self._compact = None
        self._short = None
        self._chat_last = 1.0   # 聊天区当前滚到了哪里；缩放时据此决定是否继续贴底
        # 表情差分状态：当前情绪、解码后的 PIL 图缓存、按尺寸缓存的 PhotoImage
        self.emotion = "平静"
        self._face_photo = None
        self._face_cache = {}
        self._face_pixel = {}      # 该情绪用的是不是像素版（决定缩小时怎么重采样）
        self._photo_cache = {}
        # 动态表情：逐帧循环播在立绘位上。同一条动画在同一个尺寸上正播时不重启，
        # 否则 <Configure> 一触发就永远停在第 0 帧，看着像没在动。
        self._face_anim_job = None
        self._face_anim_item = None
        self._face_anim_photos = []
        self._face_anim_index = 0
        self._face_anim_key = None            # (情绪, 宽, 高)：正在播的这一版
        self._face_anim_raw = {}              # 情绪 → 128 档原帧（PIL）
        self._face_anim_raw_order = []
        self._face_anim_photo_cache = {}      # (情绪, 宽, 高) → PhotoImage 列表
        self._face_anim_photo_order = []
        # token 用量：本次会话计数（累计值在 runtime/usage_stats.json）
        self._session_tokens = 0
        self._session_calls = 0
        self._usage_win = None
        self._build_window()
        self._build_ui()
        self._refresh_l2d_status()
        self._set_emotion(self.emotion)
        self._reset_live_panels()
        self._append_ai(WELCOME, meta="旅人的军师 · 就在你身边", startup=True)
        self._refresh_memory_badge()
        self.engine.start()
        self.l2d.start()
        # 地图对外接口（map_api.openMap）通过这个回调真正弹窗，逻辑层不依赖 Tkinter。
        try:
            map_api.register_opener(self._open_world_map)
        except Exception:
            log_line("map opener register error: " + traceback.format_exc())
        self.root.after(120, self._drain)
        self.root.after(260, self._auto_connect_l2d_pet)
        self.root.after(100, self._probe_model_async)
        # 提前把本地声线加载进显存并缓存一句短音频；真正的回答朗读仍由
        # 各回答自己的序号决定，预热结果不会在启动时突然朗读。
        self.root.after(300, self._prewarm_voice)
        # 维护“游戏启动后自动打开军师”的后台值班器和登录自愈任务。
        self.root.after(1200, self._ensure_game_autostart)
        # 手机聊天（第一步只开本机回环地址）：服务活在军师进程里，
        # 共用这份游戏状态、记忆和配置；服务起不来只记日志，不影响军师。
        self.mobile_chat = None
        self._mobile_job = None
        self._deferred_desktop = deque()
        try:
            self.mobile_chat = mobile_server.MobileChatServer(self)
            self.mobile_chat.start()
        except Exception:
            log_line("mobile chat start error: " + traceback.format_exc())

    # ------------------------------------------------------------------ window
    def _build_window(self):
        r = self.root
        r.title(APP_TITLE)
        r.configure(bg=BG)
        r.attributes("-topmost", True)
        r.protocol("WM_DELETE_WINDOW", self._on_close)
        sw, sh = r.winfo_screenwidth(), r.winfo_screenheight()
        w = min(730, max(660, sw - 1180)) if sw >= 1700 else min(730, sw - 24)
        h = min(968, sh - 34)
        # 优先贴在游戏窗口右侧（游戏窗口 0..1168 x 0..903）
        if sw >= 1168 + w + 24:
            x = sw - w - 14
        else:
            x = max(8, sw - w - 8)
        y = max(8, (sh - h) // 2)
        r.geometry(f"{w}x{h}+{x}+{y}")
        r.minsize(650, 760)
        # 有开屏在的时候主窗先别亮：等开屏收尾再显示，主页从一开始就被完全盖住。
        # 由后台启动器重新拉起时，确保窗口以正常状态显示而不是缩在任务栏。
        if not globals().get("_SPLASH_HOLD"):
            r.deiconify()
            r.state("normal")
        try:
            r.iconbitmap(default="")
        except Exception:
            pass

    # --------------------------------------------------------------------- UI
    def _apply_fonts(self):
        """解析本机字体：正文思源黑体、标题鸿蒙黑体；对话框模块共用同一套。"""
        global FONT, FONT_T
        FONT, FONT_T = font_setup.resolve(self.root)
        font_setup.zoom(self.root)
        for mod in (settings_ui_mod, memory_ui_mod, personality_ui_mod):
            try:
                mod.FONT, mod.FONT_T = FONT, FONT_T
            except Exception:
                pass
        log_line("fonts: body=%s display=%s" % (FONT, FONT_T))

    def _build_ui(self):
        self._apply_fonts()
        root = self.root
        outer = tk.Frame(root, bg=BG)
        outer.pack(fill="both", expand=True, padx=16, pady=12)

        # ---------------- header：艾琳绘卷横幅
        # 整条顶栏换成一张可替换的绘卷图（Elona 风格的黄昏森林）：
        # 左侧压暗放头像和标题，右侧压暗放按钮，右键可以换成自己的图。
        self._load_theme()
        self.banner = tk.Canvas(outer, height=BANNER_H, bg=BG, highlightthickness=0,
                                bd=0, takefocus=0)
        self.banner.pack(fill="x")
        self._banner_item = self.banner.create_image(0, 0, anchor="nw")
        self._banner_photo = None
        self._banner_src = None
        self._banner_job = None
        self._reset_visible = False

        self._seal_photo = self._load_seal_avatar(self.banner, x=18, y=20, size=54)
        if self._seal_photo is None:
            self.banner.create_oval(18, 20, 72, 74, fill=GOLD, outline="#fff1cc", width=1)
            self.banner.create_text(45, 47, text="艾", fill="#142138", font=(FONT_T, 20, "bold"))
        self.banner.create_text(88, 29, text="艾琳", anchor="w", fill=GOLD,
                                font=(FONT_T, 21, "bold"))
        self._subtitle_item = self.banner.create_text(
            89, 62, anchor="w", fill=MUTED, font=(FONT, 9),
            text=SUB_TEXT)
        self.banner.create_line(0, BANNER_H - 1, 4000, BANNER_H - 1, fill=LINE)
        self.banner.bind("<Configure>", self._on_banner_configure)
        self.banner.bind("<Button-3>", self._banner_menu)
        self.root.after(60, self._draw_banner_stitch)

        # 按钮直接“浮”在画上（不套一层实色框，免得挡住绘卷）。
        # 状态灯也做成同款像素小牌（不能点，只显示链路状态），跟右边几块牌同高同框。
        self.badge = StatusChip(self.banner, "等待游戏", MUTED)
        # 地图 / 旅途 / 布局合并成一块「功能」小牌，点开弹出菜单，避免顶栏一排小牌挤住标题。
        self.func_chip = PixelChip(self.banner, "功能", self._load_chip_icon("功能"),
                                  command=self._open_func_menu)
        self.layout_reset_btn = tk.Button(self.banner, text="复位", command=self._reset_layout,
                                          bg=PANEL2, fg=GOLD_SOFT, activebackground=PANEL3,
                                          activeforeground=GOLD, relief="flat", bd=0,
                                          padx=8, pady=3, font=(FONT, 8), cursor="hand2")
        # 其余功能收进「菜单」小牌：顶栏只留 记忆·衣柜·置顶 三块小牌 + 功能 / 菜单 / 状态灯，
        # 免得一排小按钮把绘卷切得七零八落。性格并入记忆簿，布局/地图/旅途收进功能牌。
        # 菜单和它们一样是自绘小牌（卷轴清单图标、悬停亮边、打开时保亮）。
        self.more_btn = PixelChip(self.banner, "菜单", self._load_chip_icon("菜单"),
                                  command=self._more_menu)

        # 天天要点的（记忆 / 衣柜 / 置顶）做成三块像素小牌：
        # 每块配一个不同动作的像素艾琳（抱书看 / 托腮打量 / 举钉得意），悬停亮边、点下即用。
        self.mem_chip = PixelChip(self.banner, "记忆", self._load_chip_icon("记忆"),
                                  command=self._open_memory)
        self.cloth_chip = PixelChip(self.banner, "衣柜", self._load_chip_icon("衣柜"),
                                    command=self._open_clothing)
        self.pin_chip = PixelChip(self.banner, "置顶", self._load_chip_icon("置顶"),
                                  command=self._toggle_topmost, toggle=True,
                                  active=bool(getattr(self, "topmost", True)))
        self.header_chips = [self.mem_chip, self.cloth_chip, self.pin_chip]
        # 功能牌、菜单牌同样是自绘小牌，跟右侧三块同高、同悬停样式
        self.header_chip_widgets = [self.func_chip, self.more_btn]

        self.header_btns = []          # 顶栏已全部换成自绘小牌，不再有普通按钮要调 padx

        # ---------------- 区块看板：每个区块都能自己拖位置、改大小
        self.board = layout_board.Board(
            outer, path=RUNTIME / "ui_layout.json", bg=BG,
            handle_bg=PANEL3, handle_fg=GOLD, edit_ring="#456a60", font=(FONT, 8))
        self.board.pack(fill="both", expand=True, pady=(6, 0))

        # ---------------- live state card
        # 整块卡就是画布：森林古道上的艾琳铺满，地点/回合/三条属性/行囊都压在画上。
        holder = self.board.holder("state", "实时状态", minw=300, minh=96, bg=BG, fix_h=True)
        self.state_card = card_ui.StateCard(
            holder, CARD_ART["state"], CARD_FOCUS["state"], self._card_colors())
        self.state_card.pack(fill="both", expand=True)
        self.state_card.on_more = self._show_inventory_details
        self.state_note = self.state_card.note
        self.loc_label = self.state_card.loc
        self.sub_label = self.state_card.sub
        self.turn_label = self.state_card.turn
        self.date_label = self.state_card.date
        self.meta_label = self.state_card.meta
        self.hp, self.mp, self.sp = self.state_card.bars
        self._render_inventory(None)

        # ---------------- story card
        # 同样是画布：夜里旅馆桌边看书的艾琳铺满，故事正文直接压在画上。
        holder = self.board.holder("story", "正在读到的故事", minw=300, minh=64, bg=BG, fix_h=True)
        self.story_card = card_ui.StoryCard(
            holder, CARD_ART["story"], CARD_FOCUS["story"], self._card_colors(),
            on_ask=self._ask_story)
        self.story_card.pack(fill="both", expand=True)
        self.story_meta = self.story_card.meta
        self.story_text = card_ui.TextProxy(self.story_card)
        self.story_btn = None

        # 底部的快捷提问、输入框和页脚，现在是看板里可以自己挪的一块。
        self.bottom = self.board.holder("input", "输入区", minw=320, minh=84, bg=BG, fix_h=True)

        # ---------------- chat + 表情立绘
        # 聊天区和立绘各是一块，能各自拖走、各自改宽高。
        portrait_holder = self.board.holder("portrait", "表情差分", minw=200, minh=170, bg=BG,
                                            fix_w=True)
        self.portrait_panel = tk.Frame(
            portrait_holder, bg=PANEL, width=250, highlightthickness=1,
            highlightbackground=LINE, highlightcolor=LINE)
        self.portrait_panel.pack(fill="both", expand=True)
        self.portrait_panel.pack_propagate(False)
        pixel_corners(self.portrait_panel, bg=PANEL)
        phdr = tk.Frame(self.portrait_panel, bg=PANEL)
        phdr.pack(fill="x", padx=9, pady=(8, 0))
        tk.Label(phdr, text="✦ 艾琳 · 表情差分", bg=PANEL, fg=GOLD,
                 font=(FONT_T, 8, "bold")).pack(side="left")
        PixelRule(self.portrait_panel, bg=PANEL).pack(fill="x", padx=9, pady=(3, 0))
        # 只占一行：左边是独立桌宠状态，右边是真正的总开关（开=启动并连接，关=退出桌宠）。
        self.l2d_status_row = tk.Frame(self.portrait_panel, bg=PANEL)
        self.l2d_status_row.pack(fill="x", padx=4, pady=(2, 0))
        self._l2d_pet_switch = tk.Canvas(
            self.l2d_status_row, width=54, height=24, bg=PANEL,
            highlightthickness=0, bd=0, cursor="hand2", takefocus=1)
        self._l2d_pet_switch.pack(side="right", padx=(3, 0))
        self._l2d_pet_switch.bind("<Button-1>", self._toggle_l2d_pet)
        self._l2d_pet_switch.bind("<space>", self._toggle_l2d_pet)
        self._l2d_pet_switch.bind("<Return>", self._toggle_l2d_pet)
        self.l2d_status = tk.Label(
            self.l2d_status_row, text="Live2D：未启用", bg=PANEL, fg=DIM,
            font=(FONT, 8), anchor="w")
        self.l2d_status.pack(side="left", fill="x", expand=True)
        # 先占住底部说明，再让画布占用剩余高度（否则 pack 会让画布把说明挤出窗口）。
        self.portrait_note = tk.Label(
            self.portrait_panel, text="预留图片位 · 等待立绘", bg=PANEL,
            fg=DIM, font=(FONT, 8), anchor="center")
        self.portrait_note.pack(side="bottom", fill="x", padx=4, pady=(0, 7))
        self.portrait_slot = tk.Canvas(
            self.portrait_panel, width=230, height=360, bg=PANEL2,
            highlightthickness=0, bd=0, cursor="hand2")
        self.portrait_slot.pack(fill="both", expand=True, padx=8, pady=(6, 5))
        self.portrait_slot.bind("<Configure>", lambda _e: self._draw_portrait_slot())
        self.portrait_slot.bind("<Button-1>", lambda _e: self._next_emotion())
        self.portrait_slot.bind("<Button-3>", self._show_emotion_menu)
        self.portrait_slot.bind("<Enter>", lambda _e: self.portrait_note.configure(fg=GOLD_SOFT))
        self.portrait_slot.bind("<Leave>", lambda _e: self.portrait_note.configure(fg=MUTED))
        self.root.after(200, self._draw_portrait_slot)

        chat_holder = self.board.holder("chat", "对话", minw=240, minh=140, bg=BG)
        chatarea = tk.Frame(chat_holder, bg=BG)
        self.chatarea = chatarea
        chatarea.pack(fill="both", expand=True)
        self.chat = card_ui.ChatCanvas(chatarea, CHAT_ART, (0.5, 0.5),
                                       self._card_colors())
        self.scroll = dark_scrollbar(chatarea, self.chat.yview)
        self.chat.configure(yscrollcommand=self._on_chat_yscroll)
        self.scroll.pack(side="right", fill="y")
        self.chat.pack(side="left", fill="both", expand=True, pady=(2, 8))
        self.chat.tag_configure("user_head", foreground=TEAL, font=(FONT_T, 9, "bold"),
                                spacing1=10, spacing3=1)
        self.chat.tag_configure("user_body", foreground=TEXT, font=(FONT, 10),
                                lmargin1=12, lmargin2=12, rmargin=14, spacing3=4)
        self.chat.tag_configure("ai_head", foreground=GOLD, font=(FONT_T, 9, "bold"),
                                spacing1=11, spacing3=1)
        self.chat.tag_configure("ai_body", foreground="#f2f6ff", font=(FONT, 10),
                                lmargin1=12, lmargin2=12, rmargin=14, spacing1=2,
                                spacing3=5)
        self.chat.tag_configure("ai_meta", foreground=MUTED, font=(FONT, 8))
        self.chat.tag_configure("user_meta", foreground=MUTED, font=(FONT, 8))
        self.chat.tag_configure("ai_zh_head", foreground=MUTED,
                                font=(FONT_T, 8, "bold"),
                                lmargin1=12, lmargin2=12, spacing1=7, spacing3=1)
        self.chat.tag_configure("ai_zh", foreground="#bfd1cf", font=(FONT, 9),
                                lmargin1=12, lmargin2=12, rmargin=22,
                                spacing1=1, spacing3=3)
        self.chat.tag_configure("gap", font=(FONT, 2))
        self.chat.tag_configure("note", foreground=DIM, font=(FONT, 9),
                                justify="center", spacing1=8, spacing3=8)
        self.chat.tag_configure("error", foreground=ROSE, font=(FONT, 9),
                                lmargin1=12, lmargin2=12, spacing1=4, spacing3=6)
        self.chat.configure(state="disabled")

        # ---------------- quick chips
        chead = tk.Frame(self.bottom, bg=BG)
        chead.pack(fill="x")
        self.quick_label = tk.Label(chead, text="可以这样问", bg=BG, fg=DIM,
                                    font=(FONT, 8))
        self.quick_label.pack(side="left", padx=(2, 8))
        self.quick_btns = []
        for q in ("这座城有什么历史？", "讲个矿镇小故事", "刚才剧情讲了什么？", "现在该做什么？", "看看我的背包和装备"):
            b = tk.Button(chead, text=q, command=lambda q=q: self._preset(q),
                          bg=PANEL2, fg=GOLD_SOFT, activebackground=PANEL3,
                          activeforeground=GOLD, relief="flat", bd=0,
                          padx=8, pady=2, font=(FONT, 8), cursor="hand2")
            b.pack(side="left", padx=(0, 5))
            self.quick_btns.append(b)

        # ---------------- input：整块就是那张像素画，输入行直接坐在画的下沿
        incard = tk.Frame(self.bottom, bg=ROAD, highlightthickness=1,
                          highlightbackground=LINE, highlightcolor=GOLD_SOFT)
        incard.pack(fill="x", pady=(2, 0))
        self.in_strip = card_ui.ArtStrip(incard, INPUT_ART, self._card_colors(),
                                         h=60, focus=(0.42, 0.53), dim=1.0,
                                         scrim=None, keep_top=0.156)
        self.in_strip.pack(fill="x")
        inrow = tk.Frame(incard, bg=ROAD, height=24)
        inrow.place(relx=0.0, rely=1.0, anchor="sw", relwidth=1.0, height=24)
        self._inrow = inrow

        self._look_photo = None
        try:
            from PIL import Image as _PI, ImageTk as _PT
            if LOOK_ICON.is_file():
                _ic = _PI.open(str(LOOK_ICON)).convert("RGBA")
                self._look_photo = _PT.PhotoImage(_ic)
        except Exception:
            self._look_photo = None
        vkw = dict(command=self._ask_screenshot, bg=ROAD, fg=DIM,
                   disabledforeground=DIM, activebackground=ROAD2,
                   activeforeground=TEAL, relief="flat", bd=0, padx=6, pady=1,
                   font=(FONT, 8), cursor="hand2", state="disabled")
        if self._look_photo is not None:
            vkw.update(text=" 看图片", image=self._look_photo, compound="left")
        else:
            vkw.update(text="📷 看图片")
        self.vision_btn = tk.Button(inrow, **vkw)
        self.vision_btn.pack(side="left", padx=(6, 4))
        # 竖着的一道隔离：看图片 | 输入框
        self.vinline = tk.Frame(inrow, bg=LINE, width=1, height=16)
        self.vinline.pack(side="left", pady=4)
        self.entry = tk.Entry(inrow, bg=ROAD, fg=TEXT, insertbackground=GOLD,
                              relief="flat", bd=0, font=(FONT, 11),
                              highlightthickness=0)
        self.entry.pack(side="left", fill="x", expand=True, padx=(10, 8), pady=1)
        self.entry.bind("<Return>", self._on_enter)
        self.entry.bind("<FocusIn>", lambda e: incard.configure(highlightbackground=GOLD_SOFT))
        self.entry.bind("<FocusOut>", lambda e: incard.configure(highlightbackground=LINE))
        self.send_btn = tk.Button(inrow, text="发送  ↵", command=self._on_send,
                                  bg=GOLD, fg="#142138", activebackground="#ffe4a6",
                                  activeforeground="#142138", relief="flat", bd=0,
                                  padx=14, pady=1, font=(FONT_T, 10, "bold"),
                                  cursor="hand2")
        self.send_btn.pack(side="right", padx=(0, 2), pady=1)
        self.bottom.bind("<Configure>", self._fit_input_area)

        self.footer = tk.Label(self.bottom, text="模型接入：正在确认…   ·   只读游戏数据，不改存档",
                               bg=BG, fg=DIM, font=(FONT, 8), anchor="w")
        self.footer.pack(fill="x", pady=(4, 0))
        self._refresh_vision_gate()
        # 先把上次拖好的布局读回来；没有就等窗口尺寸出来后再算一份默认布局。
        try:
            self.board.load()
        except Exception:
            log_line("layout load error: " + traceback.format_exc())
        self.root.bind("<Configure>", self._on_root_configure, add="+")

    # ------------------------------------------------------------ 顶部绘卷
    def _load_theme(self):
        """读上次用过的横幅图；没有就用自带的艾琳绘卷。"""
        self._theme = {}
        try:
            p = RUNTIME / "ui_theme.json"
            if p.is_file():
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    self._theme = data
        except Exception:
            self._theme = {}
        if "banner" not in self._theme:
            self._theme["banner"] = str(BANNER_DEFAULT) if BANNER_DEFAULT.is_file() else None

    def _save_theme(self):
        try:
            (RUNTIME / "ui_theme.json").write_text(
                json.dumps(self._theme, ensure_ascii=False, indent=1), encoding="utf-8")
        except Exception:
            log_line("theme save error: " + traceback.format_exc())

    def _set_subtitle(self, text):
        try:
            self.banner.itemconfigure(self._subtitle_item, text=text)
        except Exception:
            pass

    def _on_banner_configure(self, _event=None):
        self._layout_chips()
        if self._banner_job:
            try:
                self.banner.after_cancel(self._banner_job)
            except Exception:
                pass
        self._banner_job = self.banner.after(60, self._render_banner)

    def _fit_input_area(self, _event=None):
        """输入区被压矮（老布局 / 手拖过）时先试着把排版撑开，撑不动就把像素画压扁。"""
        strip = getattr(self, "in_strip", None)
        if strip is None:
            return
        try:
            short = self.bottom.winfo_height() < 112
            if short and not getattr(self, "_healing", False):
                self._healing = True
                healed = self._heal_input_height()
                self._healing = False
                if healed:
                    return
            h = 60 if not short else 44
            if int(strip.cget("height")) != h:
                strip.configure(height=h)
        except tk.TclError:
            pass

    def _heal_input_height(self):
        """老布局里输入区只有 120，装不下绘本条：从对话区借一点高度补上。"""
        b = getattr(self, "board", None)
        if b is None:
            return False
        try:
            g = b._geom.get("input")
            c = b._geom.get("chat")
            p = b._geom.get("portrait")
            if not (g and c):
                return False
            need = 120
            deficit = need - int(g[3])
            if deficit <= 0 or int(c[3]) - deficit < 190:
                return False
            c[3] = int(c[3]) - deficit
            if p:
                p[3] = min(int(p[3]), int(c[3]))
            g[3] = need
            g[1] = int(c[1]) + int(c[3]) + 6
            bh = b._size()[1]
            if int(g[1]) + need > bh:
                g[1] = max(0, bh - need)
            for n in ("chat", "portrait", "input"):
                b._apply(n)
                b._set_ratio(n)
            return True
        except Exception:
            return False

    def _layout_chips(self):
        """横幅右上一行：状态灯 / 布局 / 地图 / 旅途 / ⋯ / 置顶 · 性格 · 记忆（编辑时多一个 复位）。

        三块小牌挨紧排成一组（间距 3px），跟右边三个控件之间留 7px 的缝。
        """
        if not hasattr(self, "more_btn"):
            return                     # 还在建界面的早期间隔，按钮没造完先跳过
        c = self.banner
        try:
            W = c.winfo_width()
        except tk.TclError:
            return
        if W <= 2:
            return
        row = [self.badge, self.func_chip, self.more_btn]
        if getattr(self, "_reset_visible", False):
            row.append(self.layout_reset_btn)
        chips = [w for w in getattr(self, "header_chips", []) if w is not None]
        extra = [w for w in getattr(self, "header_chip_widgets", []) if w is not None]
        chip_set = set(chips) | set(extra)   # 所有自绘小牌：同高、同悬停、挨紧排列
        row.extend(reversed(chips))    # 从右往左摆，所以倒过来接
        x = W - 12
        prev = None
        for w in row:
            try:
                ww = w.winfo_reqwidth()
            except tk.TclError:
                continue
            tight = (prev in chip_set) and (w in chip_set)
            tall = (w in chip_set) or isinstance(w, StatusChip)
            y = 28 if tall else 32      # 小牌高 34，跟高 26 的按钮对齐中线
            w.place(x=max(0, x - ww), y=y)
            x -= ww + (3 if tight else 7)
            prev = w

        # 窗口拉窄时，小牌会压到副标题上：装不下就把副标题收起来
        try:
            sub_bb = self.banner.bbox(self._subtitle_item)
            f = tkfont.Font(root=self.banner,
                            font=self.banner.itemcget(self._subtitle_item, "font"))
            sub_w = f.measure(SUB_TEXT)
            if sub_bb:
                if x - 8 < sub_bb[0] + sub_w:
                    self._set_subtitle("")
                elif not self.banner.itemcget(self._subtitle_item, "text"):
                    self._set_subtitle(SUB_TEXT)
        except Exception:
            pass

    def _banner_scrim(self, pic, w, h):
        """左侧压暗放标题、右侧压暗放按钮、底部一条渐隐，保证压字清楚。"""
        mw, mh = 128, 48
        mask = Image.new("L", (mw, mh), 0)
        px = mask.load()
        for x in range(mw):
            fx = x / (mw - 1.0)
            if fx < 0.30:
                a = 210
            elif fx < 0.55:
                a = int(210 * (1 - (fx - 0.30) / 0.25))
            elif fx < 0.62:
                a = 0
            else:
                a = int(190 * min(1.0, (fx - 0.62) / 0.38))
            for y in range(mh):
                fy = y / (mh - 1.0)
                b = int(96 * max(0.0, (fy - 0.66) / 0.34))
                px[x, y] = max(a, b)
        mask = mask.resize((w, h), Image.BILINEAR)
        return Image.composite(Image.new("RGB", (w, h), BG), pic, mask)

    def _draw_banner_stitch(self):
        """横幅底边压一条点阵缝合线：小方块疏密排开，替代原来那条死板的直线。"""
        c = self.banner
        try:
            c.delete("stitch")
            w = max(2, c.winfo_width())
        except tk.TclError:
            return
        y = BANNER_H - 3
        i = 0
        x = 0
        while x < w:
            color = PX_GOLD if i % 6 == 0 else PX_DIM
            c.create_rectangle(x, y, x + 4, y + 2, fill=color, outline="",
                               tags="stitch")
            x += 7
            i += 1
        c.tag_raise("stitch", self._banner_item)

    def _render_banner(self):
        self._banner_job = None
        c = self.banner
        try:
            w, h = c.winfo_width(), BANNER_H
        except tk.TclError:
            return
        if w <= 2:
            return
        path = self._theme.get("banner")
        if not (_PIL_OK and path and Path(path).is_file()):
            try:
                c.configure(bg=BG)
                c.itemconfigure(self._banner_item, image="")
            except Exception:
                pass
            self._draw_banner_stitch()
            return
        try:
            if self._banner_src is None or self._banner_src[0] != path:
                im = Image.open(path).convert("RGB")
                if im.width > 1800:
                    im = im.resize((1800, max(1, int(im.height * 1800 / im.width))),
                                   Image.LANCZOS)
                try:
                    im = ImageEnhance.Brightness(im).enhance(1.20)
                    im = ImageEnhance.Color(im).enhance(1.14)
                    im = ImageEnhance.Contrast(im).enhance(1.05)
                except Exception:
                    pass
                self._banner_src = (path, im)
            im = self._banner_src[1]
            scale = max(w / float(im.width), h / float(im.height))
            size = (max(w, int(im.width * scale + 0.5)),
                    max(h, int(im.height * scale + 0.5)))
            pic = im.resize(size, Image.BILINEAR)
            ox = max(0, (pic.width - w) // 2)
            oy = max(0, int((pic.height - h) * 0.38))
            pic = pic.crop((ox, oy, ox + w, oy + h))
            photo = ImageTk.PhotoImage(self._banner_scrim(pic, w, h))
            self._banner_photo = photo
            c.itemconfigure(self._banner_item, image=photo)
        except Exception:
            log_line("banner render error: " + traceback.format_exc())
        self._draw_banner_stitch()

    def _pixel_menu(self, title="艾琳 · 军师"):
        """军师风格的弹出菜单（像素水印 + 括号角 + 点阵分栏 + 小艾琳头像）。"""
        return card_ui.PixelMenu(self.root, self._card_colors(),
                                 art=CARD_ART["story"], mascot=CHIP_PIXEL,
                                 watermark=MENU_WATERMARK, title=title)

    def _wire_menu_trigger(self, menu, trigger, kind):
        """让触发按钮在菜单打开时保持高亮，并记下关闭后焦点该还给谁。

        FakeMenu（旧验证脚本替身）没有这两个可选接口时静默跳过，不影响原测试。
        """
        set_trigger = getattr(menu, "set_trigger", None)
        set_on_close = getattr(menu, "set_on_close", None)
        if not (callable(set_trigger) and callable(set_on_close)):
            return

        def reset():
            try:
                if _is_chip(trigger):
                    trigger.set_active(False)
                else:
                    trigger.configure(bg=PANEL2, fg=TEXT)
            except tk.TclError:
                pass

        set_trigger(trigger)
        set_on_close(reset)
        try:
            if _is_chip(trigger):
                trigger.set_active(True)
            else:
                trigger.configure(bg=PANEL3, fg=GOLD)
        except tk.TclError:
            pass

    def _more_menu(self, event=None):
        """右上「菜单」：按用途分组，清空对话单独放底部并二次确认。"""
        m = self._pixel_menu("军师 · 菜单")
        self._wire_menu_trigger(m, self.more_btn, "more")
        m.add_command(label="— 绘卷外观 —", state="disabled",
                      foreground=GOLD_SOFT)
        m.add_command(label="换一张绘卷图…", command=self._choose_banner)
        m.add_command(label="恢复艾琳绘卷", command=self._use_default_banner)
        m.add_command(label="用纯色横幅", command=self._use_solid_banner)
        m.add_separator()
        m.add_command(label="— 记录与维护 —", state="disabled",
                      foreground=GOLD_SOFT)
        m.add_command(label="Token 用量", command=self._open_usage,
                      icon=CHIP_ICONS["记忆"])
        m.add_command(label="设置…", command=self._open_settings)
        m.add_separator()
        m.add_command(label="清空对话…", command=self._clear_chat_confirm,
                      foreground=ROSE)
        if event is not None:
            m.tk_popup(event.x_root, event.y_root)
        else:
            m.tk_popup(self.more_btn.winfo_rootx(),
                       self.more_btn.winfo_rooty() + self.more_btn.winfo_height() + 2)

    # -------------------------------------------------------------- 功能牌菜单
    def _hud_visible(self):
        win = getattr(self, "_hud_win", None)
        try:
            return bool(win is not None and win.is_visible())
        except Exception:
            return False

    def _open_func_menu(self, event=None):
        """功能牌弹出菜单：世界地图、旅途 HUD、布局编辑都收在这里，给顶栏让位。"""
        m = self._pixel_menu("军师 · 工具")
        self._wire_menu_trigger(m, self.func_chip, "func")
        m.add_command(label="世界地图", command=self._toggle_world_map,
                      icon=CHIP_ICONS["地图"])
        hud_label = f"旅途 HUD（{'收起' if self._hud_visible() else '展开'}）"
        m.add_command(label=hud_label, command=self._toggle_hud)
        m.add_command(label="手机连接…", command=self._open_mobile_card)
        m.add_separator()
        m.add_command(label="布局编辑…", command=self._toggle_layout_edit,
                      icon=CHIP_ICONS["布局"])
        m.add_command(label="恢复默认布局", command=self._reset_layout)
        if event is not None:
            m.tk_popup(event.x_root, event.y_root)
        else:
            m.tk_popup(self.func_chip.winfo_rootx(),
                       self.func_chip.winfo_rooty() + self.func_chip.winfo_height() + 2)

    # -------------------------------------------------------------- 世界地图
    def _ensure_world_map(self):
        """懒创建地图；复用同一个只读窗口，关闭后可再次打开。"""
        try:
            win = getattr(self, "_map_win", None)
            if win is not None and win.winfo_exists():
                return win
        except Exception:
            pass
        try:
            self._map_win = map_window.WorldMapWindow(
                self.root, state=self.state, fonts=(FONT, FONT_T))
            return self._map_win
        except Exception:
            self._map_win = None
            log_line("world map open error: " + traceback.format_exc())
            try:
                self.footer.configure(text="世界地图暂时打不开；聊天不受影响。", fg=ROSE)
            except Exception:
                pass
            return None

    def _toggle_world_map(self):
        """主页「地图」小牌：平时收起，点一下展开，再点一下收起。"""
        win = getattr(self, "_map_win", None)
        try:
            visible = win is not None and win.winfo_exists() and win.is_visible()
        except Exception:
            visible = False
        if visible:
            try:
                win.hide()
            except Exception:
                log_line("world map hide error: " + traceback.format_exc())
            self.footer.configure(text="地图已收起；再点「地图」小牌就会展开。", fg=DIM)
            return
        self._open_world_map()

    # ------------------------------------------------------------- 旅途 HUD
    def _set_hud_chip_active(self, visible):
        chip = getattr(self, "hud_chip", None)
        if chip is not None:
            try:
                chip.set_active(bool(visible))
            except tk.TclError:
                pass

    def _on_hud_visibility(self, visible):
        """HUD 内部按 × / Esc 收起时同步页脚提示。"""
        self._set_hud_chip_active(visible)
        try:
            if visible:
                self.footer.configure(text="旅途 HUD 已展开；再点「功能」→「旅途 HUD」可收起。", fg=DIM)
            else:
                self.footer.configure(text="旅途 HUD 已收起；再点「功能」→「旅途 HUD」就会展开。", fg=DIM)
        except Exception:
            pass

    def _toggle_hud(self):
        """同进程唤起 / 收起旅途 HUD（入口：顶栏「功能」→「旅途 HUD」），不另起 pythonw。"""
        if getattr(self, "_closing", False):
            return
        win = getattr(self, "_hud_win", None)
        alive = False
        if win is not None:
            try:
                alive = bool(win.root.winfo_exists())
            except Exception:
                alive = False
        if win is not None and not alive:
            self._hud_win = win = None
        if win is not None:
            try:
                if win.is_visible():
                    win.hide()
                    self._set_hud_chip_active(False)
                    self.footer.configure(text="旅途 HUD 已收起；再点「功能」→「旅途 HUD」就会展开。", fg=DIM)
                else:
                    win.show()
                    self._set_hud_chip_active(win.is_visible())
                    self.footer.configure(text="旅途 HUD 已展开；再点「功能」→「旅途 HUD」可收起。", fg=DIM)
            except Exception:
                log_line("hud toggle error: " + traceback.format_exc())
                self._set_hud_chip_active(False)
            return
        child = None
        try:
            import hud_window
            child = tk.Toplevel(self.root)
            child.withdraw()
            win = hud_window.ElonaHud(child, hud_window.default_args(), embedded=True,
                                      on_visibility=self._on_hud_visibility)
            self._hud_win = win
            self._set_hud_chip_active(win.is_visible())
            self.footer.configure(text="旅途 HUD 已展开；再点「功能」→「旅途 HUD」可收起。", fg=DIM)
        except Exception:
            log_line("hud open error: " + traceback.format_exc())
            try:
                if child is not None:
                    child.destroy()
            except Exception:
                pass
            self._hud_win = None
            self._set_hud_chip_active(False)
            try:
                self.footer.configure(text="旅途 HUD 暂时打不开；聊天和其他功能不受影响。", fg=ROSE)
            except Exception:
                pass

    def _dispose_hud(self):
        win = getattr(self, "_hud_win", None)
        self._hud_win = None
        if win is not None:
            try:
                win.dispose()
            except Exception:
                log_line("hud close error: " + traceback.format_exc())

    def _open_world_map(self, command=None, state=None):
        """打开/抬起地图；AI 传入目的地时只做定位和高亮，不导航、不改游戏。"""
        if getattr(self, "_closing", False):
            return
        win = self._ensure_world_map()
        if win is None:
            return
        try:
            st = state if state is not None else self.state
            if st is not None:
                win.update_state(st)
            win.open(command=command, state=st)
        except Exception:
            log_line("world map open error: " + traceback.format_exc())
            try:
                self.footer.configure(text="世界地图暂时打不开；聊天不受影响。", fg=ROSE)
            except Exception:
                pass

    def _open_clothing(self):
        """艾琳的衣柜窗口：已开着就抬起来，不重复建。"""
        win = getattr(self, "_clothing_win", None)
        if self.clothing is None:
            self.footer.configure(text="衣物模块没加载起来；先看 runtime\\log 里的 clothing init error。", fg=ROSE)
            return
        try:
            if win is not None and win.winfo_exists():
                win.deiconify()
                win.lift()
                win.refresh()
                return
        except Exception:
            pass
        try:
            self._clothing_win = clothing_ui.ClothingWindow(self)
        except Exception:
            log_line("clothing window error: " + traceback.format_exc())
            self.footer.configure(text="衣柜窗口打不开；聊天不受影响。", fg=ROSE)

    def _apply_clothing_events(self, events, state=None):
        """把回复里的 [[CLOTH:…]] 落到唯一状态入口；被拒的事件只留日志。"""
        if not events or self.clothing is None or not self.clothing.enabled:
            return []
        results = []
        for event in events:
            try:
                results.append(self.clothing.apply_event(event, source="ai", state=state))
            except Exception:
                log_line("clothing apply error: " + traceback.format_exc())
        done = [r for r in results if r.get("ok")]
        rejected = [r for r in results if not r.get("ok")]
        if done:
            try:
                self.footer.configure(text="衣物：" + "；".join(str(r.get("message")) for r in done),
                                      fg=TEAL)
            except Exception:
                pass
        elif rejected:
            try:
                failed_to_save = any(r.get("status") == "save_failed" for r in rejected)
                self.footer.configure(text="衣物：" + "；".join(str(r.get("message")) for r in rejected),
                                      fg=ROSE if failed_to_save else GOLD_SOFT)
            except Exception:
                pass
        if results:
            self.on_clothing_changed(refresh_window=True, silent=True)
        return results

    def _clothing_prompt_for_ai(self):
        """总开关关闭时不把衣物摘要和标记规则发给模型。"""
        clothing = getattr(self, "clothing", None)
        if clothing is None or not clothing.enabled:
            return ""
        try:
            return clothing.prompt_block()
        except Exception:
            log_line("clothing prompt error: " + traceback.format_exc())
            return ""

    def on_clothing_changed(self, refresh_window=False, silent=False):
        """界面或对话改过衣物后的统一回调：同步开着的衣柜窗口，不动状态本身。"""
        win = getattr(self, "_clothing_win", None)
        if refresh_window and win is not None:
            try:
                if win.winfo_exists():
                    win.refresh()
            except Exception:
                pass
        if not silent:
            try:
                self.footer.configure(text=self.clothing.brief().replace("\n", " "), fg=MUTED)
            except Exception:
                pass

    def _on_clothing_reset(self, result):
        """临时状态回退（超时/移动/跨场景/话题中断）：提示一句，不打扰对话。"""
        msg = str((result or {}).get("message") or "")
        if not msg:
            return
        reason = str((result or {}).get("reason") or "")
        try:
            self.footer.configure(text=f"{msg}（{reason}）", fg=GOLD_SOFT)
        except Exception:
            pass
        self.on_clothing_changed(refresh_window=True, silent=True)

    def _banner_menu(self, event=None):
        m = self._pixel_menu("绘卷")
        m.add_command(label="换一张绘制图…", command=self._choose_banner)
        m.add_command(label="恢复艾琳绘卷", command=self._use_default_banner)
        m.add_separator()
        m.add_command(label="用纯色横幅", command=self._use_solid_banner)
        if event is not None:
            m.tk_popup(event.x_root, event.y_root)
        else:
            m.tk_popup(self.banner.winfo_rootx() + 40,
                       self.banner.winfo_rooty() + 40)

    def _choose_banner(self):
        from tkinter import filedialog
        p = filedialog.askopenfilename(
            parent=self.root, title="选一张横幅图",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.webp *.bmp"), ("所有文件", "*.*")])
        if not p:
            return
        self._theme["banner"] = p
        self._banner_src = None
        self._save_theme()
        self._render_banner()

    def _use_default_banner(self):
        self._theme["banner"] = str(BANNER_DEFAULT) if BANNER_DEFAULT.is_file() else None
        self._banner_src = None
        self._save_theme()
        self._render_banner()

    def _use_solid_banner(self):
        self._theme["banner"] = None
        self._banner_src = None
        self._save_theme()
        self._render_banner()

    # ------------------------------------------------------------ 自由布局
    def _toggle_layout_edit(self):
        try:
            on = self.board.toggle()
        except Exception:
            log_line("layout toggle error: " + traceback.format_exc())
            return
        try:
            lb = getattr(self, "layout_btn", None)
            if lb is not None:
                lb.set_text("完成" if on else "布局")
                lb.set_active(on)
            if on:
                self._footer_backup = (self.footer.cget("text"), self.footer.cget("fg"))
                self.footer.configure(text="布局模式：拖区块左上角 ⣿ 移动，拖右下角 ◢ 改大小；点「完成」保存", fg=GOLD_SOFT)
            else:
                txt, fg = getattr(self, "_footer_backup", ("", DIM))
                self.footer.configure(text=txt, fg=fg)
            self._reset_visible = bool(on)
            if not on:
                self.layout_reset_btn.place_forget()
            self._layout_chips()
        except Exception:
            pass

    def _reset_layout(self):
        try:
            self.board.reset()
            self._footer_backup = ("默认布局已恢复：状态卡在上、输入区在底，右侧立绘 250 宽。", GOLD_SOFT)
            self.footer.configure(text=self._footer_backup[0], fg=GOLD_SOFT)
        except Exception:
            log_line("layout reset error: " + traceback.format_exc())

    def _on_root_configure(self, event):
        if event.widget is not self.root:
            return
        # 0.90 而不是 1.0：首帧还没完全排版完时 yview 常停在 0.93～0.99，
        # 这同样属于「正在看最新一条」，缩放后应继续贴底。
        was_bottom = self._chat_last >= 0.90
        self._apply_layout(event.width, event.height)
        if was_bottom:
            # 拖窄/拖矮窗口会让文字重新折行；如果刚才正在看最新一条，继续贴底。
            # after_idle 只等一帧；实测 Text 的折行要稍后才完成，单次 see("end")
            # 会在旧版面上执行、随后又被新折行顶回顶部。多补几拍，等折行稳定。
            self.root.after_idle(lambda: self._pin_chat_bottom(3))

    def _pin_chat_bottom(self, attempts=1):
        if not self.chat.winfo_exists():
            return
        self.chat.see("end")
        if attempts > 0:
            self.root.after(90, lambda: self._pin_chat_bottom(attempts - 1))

    def _on_chat_yscroll(self, first, last):
        try:
            self._chat_last = float(last)
        except (TypeError, ValueError):
            pass
        self.scroll.set(first, last)

    def _apply_layout(self, width, height):
        """窄窗轻量收紧顶栏/快捷条；矮窗收起立绘，把宽度和高度都让给聊天。"""
        compact = width < 730
        short = height < 860
        if compact == self._compact and short == self._short:
            return
        width_changed = compact != self._compact
        self._compact = compact
        self._short = short
        try:
            if compact:
                self._set_subtitle(SUB_TEXT)
                for b in self.header_btns:
                    b.configure(padx=5)
                self.quick_label.configure(text="可以问")
                for b in self.quick_btns:
                    b.configure(padx=6)
            else:
                self._set_subtitle(SUB_TEXT)
                for b in self.header_btns:
                    b.configure(padx=8)
                self.quick_label.configure(text="可以这样问")
                for b in self.quick_btns:
                    b.configure(padx=8)
            # 按钮宽窄变了，横幅上的按钮要重新贴靠右边缘。
            self._layout_chips()
            # 自由布局下立绘由用户自己摆、自己改大小，不再按窗口高度自动收起。
            if not short:
                self._draw_portrait_slot()
            if width_changed:
                self._inv_sig = None
                self._render_inventory(self.state)
        except Exception:
            log_line("layout error: " + traceback.format_exc())

    # ----------------------------------------------------------------- helpers
    # ----------------------------------------------------------------- 表情差分
    def _face_file(self, emotion):
        p = FACE_DIR / f"{emotion}.png"
        if not p.is_file():
            q = FACE_DIR_ORIG / f"{emotion}.png"
            if q.is_file():
                return q
        return p

    def _face_anim_dir(self, emotion):
        """该情绪的逐帧目录；没有整套帧就返回 None（界面退回静态 PNG）。

        先找 256 档（原帧，1:1 画上屏最干净），没有再退 128 档。
        """
        for root in (FACE_ANIM_DIR_HI, FACE_ANIM_DIR):
            p = root / emotion
            try:
                if p.is_dir() and any(p.glob("*.png")):
                    return p
            except OSError:
                continue
        return None

    def _stop_face_anim(self):
        """停掉正在播的逐帧循环，并把画布上的动画图元交回重画流程。"""
        job, self._face_anim_job = self._face_anim_job, None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._face_anim_item = None
        self._face_anim_photos = []
        self._face_anim_index = 0
        self._face_anim_key = None

    def _face_anim_raw_frames(self, emotion):
        """读一整套 128 档原帧。整套帧共用一个裁剪框，播放时小人不会上下抖。"""
        raw = self._face_anim_raw.get(emotion)
        if raw is not None:
            return raw
        d = self._face_anim_dir(emotion)
        if d is None or not _PIL_OK:
            return []
        try:
            raw = [Image.open(p).convert("RGBA") for p in sorted(d.glob("*.png"))]
        except Exception:
            log_line("face anim load error: " + traceback.format_exc())
            return []
        self._face_anim_raw[emotion] = raw
        self._face_anim_raw_order.append(emotion)
        while len(self._face_anim_raw_order) > FACE_ANIM_RAW_KEEP:
            old = self._face_anim_raw_order.pop(0)
            if old != emotion:
                self._face_anim_raw.pop(old, None)
        return raw

    def _face_anim_frames(self, emotion, w, h):
        """把整套帧缩进立绘框，缓存在 (情绪, 宽, 高) 上；同一尺寸重画不用重算。"""
        key = (emotion, w, h)
        cached = self._face_anim_photo_cache.get(key)
        if cached is not None:
            return cached
        raw = self._face_anim_raw_frames(emotion)
        if not raw:
            return []
        boxes = [im.getbbox() for im in raw]
        boxes = [b for b in boxes if b]
        if not boxes:
            return []
        left = min(b[0] for b in boxes)
        top = min(b[1] for b in boxes)
        right = max(b[2] for b in boxes)
        bottom = max(b[3] for b in boxes)
        box_w, box_h = max(1, right - left), max(1, bottom - top)
        # 立绘框留 6px 边，和静态图的 _fit_face 一致
        fit_w, fit_h = max(w - 6, 40), max(h - 6, 40)
        scale = min(fit_w / box_w, fit_h / box_h)
        if scale >= 1:
            # 只按整数倍放大：1 倍就是原帧 1:1 上屏（像素块正好压在屏幕像素上），
            # 宁可两边留空，也不做 1.22 倍这种非整数缩放——那会把硬边插值成毛边。
            zoom = max(1, int(scale))
            size = (box_w * zoom, box_h * zoom)
        else:
            # 原帧比立绘框还大时只能缩：按整数分母取样，尽量少糊。
            div = int(1 / scale) + 1
            zoom = 0
            size = (max(1, box_w // div), max(1, box_h // div))
        log_line(f"face anim fit: {emotion} slot={w}x{h} box={box_w}x{box_h} zoom={zoom} out={size}")
        photos = []
        for im in raw:
            tile = im.crop((left, top, right, bottom))
            if tile.size != size:
                tile = tile.resize(size, Image.NEAREST)
            photos.append(ImageTk.PhotoImage(tile))
        self._face_anim_photo_cache[key] = photos
        self._face_anim_photo_order.append(key)
        while len(self._face_anim_photo_order) > FACE_ANIM_PHOTO_KEEP:
            old = self._face_anim_photo_order.pop(0)
            if old != key:
                self._face_anim_photo_cache.pop(old, None)
        return photos

    def _play_face_anim(self, emotion, w, h):
        """在立绘画布上循环播这套表情的逐帧动画；一帧都没有时返回 False。"""
        photos = self._face_anim_frames(emotion, w, h)
        if not photos:
            return False
        c = self.portrait_slot
        self._face_anim_photos = photos
        self._face_anim_index = 0
        self._face_anim_key = (emotion, w, h)
        self._face_anim_item = c.create_image(
            w // 2, h // 2, image=photos[0], anchor="center", tags="face_anim")

        def _tick():
            self._face_anim_job = None
            if not self._face_anim_photos or self._face_anim_item is None:
                return
            try:
                if not c.winfo_exists():
                    return
                c.itemconfigure(self._face_anim_item,
                                image=self._face_anim_photos[self._face_anim_index])
            except tk.TclError:
                return
            self._face_anim_index = (self._face_anim_index + 1) % len(self._face_anim_photos)
            self._face_anim_job = self.root.after(FACE_ANIM_MS, _tick)

        self._face_anim_job = self.root.after(FACE_ANIM_MS, _tick)
        return True

    def _emotion_from_reply(self, text):
        """从艾琳自己的回答里判断情绪，用来换立绘。规则很轻，判错了下一句就换回来。"""
        t = (text or "").replace(" ", "").replace("\n", "")
        if not t:
            return "平静"

        def hit(*words):
            return any(w in t for w in words)

        if hit("色狼", "坏心眼", "流氓", "你这笨蛋", "讨厌啦", "别再说", "不许再问"):
            return "恼羞"
        if t.count("……") >= 3 or hit("那个……", "你、你", "别问", "说不出口"):
            return "害羞支吾"
        if hit("脸红", "害羞", "害臊", "脸热", "不好意思", "红到耳"):
            return "害羞"
        if hit("哼", "气死", "可恶", "闭嘴", "生气", "你再说"):
            return "生气"
        if hit("哈哈", "笑死", "噗嗤"):
            return "大笑"
        if hit("太好了", "好耶", "不错吧", "开心", "真好"):
            return "高兴"
        if hit("咦", "欸", "竟然", "没想到", "真的？", "什么？"):
            return "惊讶"
        if hit("小心", "当心", "别乱来", "危险", "担心", "可别"):
            return "担心"
        if hit("早说过", "看我的", "厉害吧", "这算什么"):
            return "得意"
        if hit("累", "歇一歇", "困", "乏", "喘口气"):
            return "疲惫"
        if hit("随你", "别人的姑娘", "吃醋", "那位小姐"):
            return "吃醋"
        if hit("让我想想", "我想想", "大概", "也许", "说不定"):
            return "思考"
        if hit("无奈", "没办法", "只好", "随他吧", "摊手", "算了算了"):
            return "无奈"
        if hit("奇怪", "怎么会", "不太懂", "没道理", "难道", "对不上"):
            return "困惑"
        if hit("委屈", "明明", "不公平", "凭什么", "冤枉"):
            return "委屈"
        if hit("嫌弃", "什么品味", "别闹了", "看不上", "俗"):
            return "嫌弃"
        if hit("期待", "想去", "试试看", "一起去", "等着看", "好想看"):
            return "期待"
        if hit("听我说", "先别动", "正经", "按计划", "必须", "说清楚"):
            return "认真"
        return "平静"

    def _load_face(self, emotion):
        """读一张表情图（带缓存）；文件不存在返回 None，界面照旧用占位框。"""
        if emotion in self._face_cache:
            return self._face_cache[emotion]
        if not _PIL_OK:
            return None
        path = self._face_file(emotion)
        if not path.is_file():
            return None
        try:
            im = Image.open(path).convert("RGBA")
        except Exception:
            log_line("face load error: " + traceback.format_exc())
            return None
        self._face_cache[emotion] = im
        try:
            self._face_pixel[emotion] = FACE_PIXEL_STYLE and path.parent in (FACE_PIXEL_FINE, FACE_PIXEL_COARSE)
        except Exception:
            pass
        return im

    def _load_seal_avatar(self, canvas, x=18, y=20, size=54):
        """顶栏头像：优先像素版并套一层像素头像框；缺图或缺 Pillow 时返回 None。"""
        if not _PIL_OK:
            return None
        path = SEAL_PIXEL if SEAL_PIXEL.is_file() else SEAL_FILE
        if not path.is_file():
            return None
        try:
            im = Image.open(path).convert("RGBA").resize((size, size), Image.LANCZOS)
            photo = ImageTk.PhotoImage(im)
            canvas.create_image(x + size / 2, y + size / 2, image=photo)
            # 像素头像框：一道暖金细线 + 四角 4×4 亮块，像老 RPG 的立绘窗
            bx0, by0 = x - 3, y - 3
            bx1, by1 = x + size + 2, y + size + 2
            canvas.create_rectangle(bx0, by0, bx1, by1, outline=PX_GOLD, width=1)
            for cx, cy in ((bx0, by0), (bx1 - 3, by0), (bx0, by1 - 3), (bx1 - 3, by1 - 3)):
                canvas.create_rectangle(cx, cy, cx + 4, cy + 4, fill=PX_GOLD, outline="")
            return photo
        except Exception:
            log_line("seal avatar error: " + traceback.format_exc())
            return None

    def _load_chip_icon(self, name, size=30):
        """顶栏小牌的像素小艾琳：按用途挑不同动作的立绘，缺图就退回纯文字牌。"""
        if not _PIL_OK or Image is None:
            return None
        path = CHIP_ICONS.get(name)
        if path is None:
            path = CHIP_PIXEL
        if not path.is_file():
            path = CHIP_PIXEL
        if not path.is_file():
            return None
        try:
            im = Image.open(path).convert("RGBA")
            w, h = im.size
            side = max(w, h)
            box = Image.new("RGBA", (side, side), (0, 0, 0, 0))
            box.paste(im, ((side - w) // 2, (side - h) // 2), im)
            im = box.resize((size, size), Image.LANCZOS)
            ph = ImageTk.PhotoImage(im)
            self._chip_photos = getattr(self, "_chip_photos", {})
            self._chip_photos[id(ph)] = ph   # Tk 不保留引用会画成空白
            return ph
        except Exception:
            log_line("chip icon error: " + traceback.format_exc())
            return None

    def _fit_face(self, emotion, im, w, h):
        """等比缩放进画布，并缓存 PhotoImage（Tk 不保留引用会画成空白）。"""
        key = (emotion, w, h)
        if key in self._photo_cache:
            return self._photo_cache[key]
        box_w, box_h = max(w - 6, 40), max(h - 6, 40)
        scale = min(box_w / im.width, box_h / im.height)
        size = (max(1, int(im.width * scale)), max(1, int(im.height * scale)))
        if self._face_pixel.get(emotion):
            # 像素图用 NEAREST 缩小，保住硬边，别被 LANCZOS 糊成一片
            shown = im.resize(size, Image.NEAREST)
        else:
            shown = im.resize(size, Image.LANCZOS)
        photo = ImageTk.PhotoImage(shown)
        self._photo_cache[key] = photo
        return photo

    def _set_emotion(self, emotion):
        """切换表情并重画立绘。"""
        if emotion not in FACE_ORDER:
            emotion = "平静"
        if emotion != "平静" and self._load_face(emotion) is None \
                and self._face_anim_dir(emotion) is None:
            emotion = "平静"
        self.emotion = emotion
        self._draw_portrait_slot()
        try:
            self.portrait_note.configure(
                text=f"{emotion} · 点切换 / 右键自选", fg=MUTED)
        except Exception:
            pass

    # ---------------------------------------------------------- Live2D 桌宠
    def _draw_l2d_pet_switch(self):
        """画一个能一眼看懂的拨动开关：亮青=开，灰=关，金色=正在切换。"""
        canvas = getattr(self, "_l2d_pet_switch", None)
        if canvas is None:
            return
        on = bool(self._l2d_switch_on)
        busy = bool(self._l2d_pet_busy)
        shown = (on, busy)
        if shown == self._l2d_pet_switch_shown:
            return
        self._l2d_pet_switch_shown = shown
        try:
            canvas.delete("all")
            if busy:
                track, knob, ink, label = "#806b43", GOLD, GOLD_SOFT, "…"
            elif on:
                track, knob, ink = "#2f7c72", "#e4fff6", "#effffb"
                label = "开"
            else:
                track, knob, ink, label = "#3b4c48", "#a9bbb5", "#b9c9c4", "关"
            # 圆角胶囊：两个圆 + 中间矩形，只用 Tk 原生图元。
            for box in ((3, 3, 23, 21), (31, 3, 51, 21)):
                canvas.create_oval(*box, fill=track, outline=track)
            canvas.create_rectangle(13, 3, 41, 21, fill=track, outline=track)
            knob_box = (32, 5, 48, 21) if on else (6, 5, 22, 21)
            canvas.create_oval(*knob_box, fill=knob, outline=knob)
            canvas.create_text(15 if on else 39, 12, text=label, fill=ink,
                               font=(FONT, 7, "bold"))
        except Exception:
            pass

    def _refresh_l2d_status(self):
        """把独立桌宠的简短状态放回表情区；不弹窗、不展示 token。"""
        label = getattr(self, "l2d_status", None)
        if label is None:
            return
        try:
            snap = self.l2d.snapshot()
            if self._l2d_pet_busy:
                text = ("Live2D：正在关闭桌宠…" if self._l2d_pet_action == "stopping"
                        else "Live2D：正在启动桌宠…")
                fg = GOLD
            elif self._l2d_pet_note:
                text, fg = self._l2d_pet_note, ROSE
            else:
                text = snap.get("status_text") or "Live2D：未连接"
                if snap.get("connected"):
                    fg = TEAL
                elif snap.get("enabled"):
                    fg = GOLD_SOFT
                else:
                    fg = DIM
            self._draw_l2d_pet_switch()
            shown = (text, fg)
            if shown == self._l2d_status_shown:
                return
            self._l2d_status_shown = shown
            label.configure(text=text, fg=fg)
        except Exception:
            # 窗口正在销毁或 Tcl 已关闭时，状态刷新静默略过。
            pass

    def _auto_connect_l2d_pet(self):
        """军师启动后：上次开着桌宠就直接连上；首次则启动并自动配对。"""
        if self._closing or self._l2d_pet_busy:
            return
        try:
            cfg = live2d_link.load_config()
            self._l2d_switch_on = bool(cfg.get("enabled"))
            if self._l2d_switch_on:
                self._start_l2d_pet()
            else:
                self._refresh_l2d_status()
        except Exception:
            log_line("live2d auto connect error: " + traceback.format_exc())

    def _toggle_l2d_pet(self, _event=None):
        """表情区小开关：开→启动（已运行则仅连接）并配对；关→退出桌宠。"""
        if self._l2d_pet_busy or self._closing:
            return "break"
        try:
            cfg = live2d_link.load_config()
            if cfg.get("enabled"):
                old = dict(cfg)
                off = dict(cfg)
                off["enabled"] = False
                saved = live2d_link.save_config(off)
                self._l2d_switch_on = False
                self.l2d.reload(saved)
                self._stop_l2d_pet(old)
            else:
                wanted = dict(cfg)
                wanted["enabled"] = True
                live2d_link.save_config(wanted)
                self._l2d_switch_on = True
                self._start_l2d_pet()
        except Exception:
            log_line("live2d pet toggle error: " + traceback.format_exc())
        return "break"

    def _start_l2d_pet(self):
        if self._closing or self._l2d_pet_busy:
            return
        self._l2d_pet_busy = True
        self._l2d_pet_action = "starting"
        self._l2d_pet_note = ""
        self._l2d_switch_on = True
        self._refresh_l2d_status()
        threading.Thread(target=self._l2d_pet_start_worker,
                         name="live2d-pet-start", daemon=True).start()

    def _l2d_pet_start_worker(self):
        cfg = live2d_link.load_config()
        try:
            result = self._l2d_pet.start_or_pair(cfg)
            if not result.get("ok"):
                # 失败就回到关闭态；已经配对成功的令牌仍保留，下次直接重试。
                failed = dict(live2d_link.load_config())
                failed["enabled"] = False
                live2d_link.save_config(failed)
                msg = str((result.get("error") or {}).get("message") or "桌宠启动失败。")
                self.ui_q.put(("l2d_pet", {"action": "starting", "ok": False,
                                             "message": live2d_link.redact(msg, cfg.get("token", ""))}))
                return
            paired = result["config"]
            latest = live2d_link.load_config()
            if not latest.get("enabled"):
                # 启动期间用户又在设置里关掉了：以最后一次选择为准，停止刚启动的桌宠。
                stopped = self._l2d_pet.stop(paired)
                if stopped.get("ok"):
                    canceled = dict(paired)
                    canceled["enabled"] = False
                    live2d_link.save_config(canceled)
                    self.ui_q.put(("l2d_pet", {"action": "starting", "ok": False,
                                                 "cancelled": True}))
                else:
                    # 没能停下就如实保持开启，让用户看到并再次关闭，不假装关成功。
                    live2d_link.save_config(paired)
                    self.ui_q.put(("l2d_pet", {"action": "starting", "ok": True}))
                return
            live2d_link.save_config(paired)
            self.ui_q.put(("l2d_pet", {"action": "starting", "ok": True}))
        except Exception as error:
            try:
                failed = dict(live2d_link.load_config())
                failed["enabled"] = False
                live2d_link.save_config(failed)
            except Exception:
                pass
            self.ui_q.put(("l2d_pet", {"action": "starting", "ok": False,
                                         "message": live2d_link.redact("桌宠启动异常：" + str(error),
                                                                      cfg.get("token", ""))}))

    def _stop_l2d_pet(self, old_cfg):
        if self._closing or self._l2d_pet_busy:
            return
        self._l2d_pet_busy = True
        self._l2d_pet_action = "stopping"
        self._l2d_pet_note = ""
        self._l2d_switch_on = False
        self._refresh_l2d_status()
        threading.Thread(target=self._l2d_pet_stop_worker, args=(old_cfg,),
                         name="live2d-pet-stop", daemon=True).start()

    def _l2d_pet_stop_worker(self, old_cfg):
        try:
            result = self._l2d_pet.stop(old_cfg)
            if result.get("ok"):
                self.ui_q.put(("l2d_pet", {"action": "stopping", "ok": True}))
            else:
                # 关闭失败：桌宠仍可能在运行，把配置恢复为“开”，下一次点开关才会重试关闭。
                try:
                    latest = live2d_link.load_config()
                    if not latest.get("enabled"):
                        latest["enabled"] = True
                        live2d_link.save_config(latest)
                except Exception:
                    pass
                msg = str((result.get("error") or {}).get("message") or "桌宠关闭失败。")
                self.ui_q.put(("l2d_pet", {"action": "stopping", "ok": False,
                                             "message": live2d_link.redact(msg, old_cfg.get("token", ""))}))
        except Exception as error:
            try:
                latest = live2d_link.load_config()
                if not latest.get("enabled"):
                    latest["enabled"] = True
                    live2d_link.save_config(latest)
            except Exception:
                pass
            self.ui_q.put(("l2d_pet", {"action": "stopping", "ok": False,
                                         "message": live2d_link.redact("桌宠关闭异常：" + str(error),
                                                                      old_cfg.get("token", ""))}))

    def _handle_l2d_pet_event(self, payload):
        """主线程收尾开关操作：成功才显示为已开，失败保留明确可重试提示。"""
        if not isinstance(payload, dict):
            return
        action = payload.get("action")
        ok = bool(payload.get("ok"))
        cancelled = bool(payload.get("cancelled"))
        self._l2d_pet_busy = False
        self._l2d_pet_action = None
        latest = live2d_link.load_config()
        self._l2d_switch_on = bool(latest.get("enabled"))
        if cancelled:
            self._l2d_pet_note = ""
            self.l2d.reload(latest)
            log_line("live2d pet start cancelled by updated setting")
        elif ok:
            self._l2d_pet_note = ""
            if action == "starting":
                self.l2d.reload(latest)
                log_line("live2d pet started/connected")
            else:
                self.l2d.reload(latest)
                if latest.get("enabled"):
                    # 关闭期间用户又把开关/设置打开了：以最新意图为准，自动重新拉起。
                    self._start_l2d_pet()
                    return
                log_line("live2d pet stopped")
        else:
            if action == "starting":
                self.l2d.reload(latest)
                self._pending_l2d_performance = None
                self._l2d_pet_note = "Live2D：启动失败 · 请点开关重试"
            else:
                self.l2d.reload(latest)
                self._l2d_pet_note = "Live2D：关闭失败 · 请点开关重试"
            log_line("live2d pet error: " + str(payload.get("message") or "unknown"))
        self._refresh_l2d_status()

    def _apply_l2d_static_fallback(self, names):
        """桌宠不可用时的降级：只接受与现有静态表情同名的显示名，没有就保持现状。"""
        for name in names or ():
            if not isinstance(name, str):
                continue
            name = name.strip()
            if name not in FACE_ORDER:
                continue
            try:
                if self._load_face(name) is None:
                    continue
                self._set_emotion(name)
                return True
            except Exception:
                log_line("live2d static fallback error: " + traceback.format_exc())
        return False

    def _handle_l2d_events(self, events):
        """主线程处理动作回执事件；AI 动作未执行时按显示名切静态图。

        失败的 AI 票只有在仍属于当前人工代号时才降级：用户已经手选或重置、
        或能力刷新作废了旧票时，旧回执不能反过来改掉当前的 PNG 表情。
        """
        for ev in events or ():
            if isinstance(ev, dict) and ev.get("type") == "interaction":
                try:
                    self._on_pet_interaction(ev.get("event"))
                except Exception:
                    log_line("pet interaction event error: " + traceback.format_exc())
                continue
            if not isinstance(ev, dict) or ev.get("type") != "action":
                continue
            ticket = ev.get("ticket")
            if not isinstance(ticket, dict):
                continue
            if (ticket.get("origin") == "ai" and ticket.get("status") == "failed"
                    and ticket.get("epoch") == self.l2d.action_epoch()):
                try:
                    self._apply_l2d_static_fallback([ticket.get("label")])
                except Exception:
                    log_line("live2d fallback event error: " + traceback.format_exc())

    def _cancel_pet_interaction(self):
        timer = getattr(self, "_interaction_timer", None)
        self._interaction_timer = None
        if timer is not None:
            try:
                self.root.after_cancel(timer)
            except Exception:
                pass
        # 新回答/停止/设置变更会让两种逐句演出都作废；旧小计划不能继续冒泡。
        reset_bubble = getattr(self, "_reset_bubble_show", None)
        if callable(reset_bubble):
            reset_bubble()

    def _on_pet_interaction(self, event):
        """把一串快速点按合并成一次；真的点/拖是她听见了，才由主模型自然接话。"""
        if self._closing or self.busy or not isinstance(event, dict):
            return
        self._interaction_pending = dict(event)
        self._cancel_pet_interaction()
        self._interaction_timer = self.root.after(650, self._flush_pet_interaction)

    def _flush_pet_interaction(self):
        self._interaction_timer = None
        event = self._interaction_pending
        self._interaction_pending = None
        if self._closing or self.busy or event is None or self.state is None:
            return
        now = time.monotonic()
        if now - getattr(self, "_interaction_last_mono", 0.0) < 6.0:
            return
        self._interaction_last_mono = now
        try:
            max_chars = ai_config.interaction_settings(self.config).get("max_chars", 30)
            nudge = engine.pet_interaction_nudge(event, max_chars=max_chars)
        except Exception:
            log_line("pet interaction nudge error: " + traceback.format_exc())
            return
        self.ask(nudge, proactive=True, proactive_gap=0, proactive_kind="interaction")

    def _queue_l2d_performance(self, performance, epoch=None):
        """桌宠未就绪时暂存最新 AI 表演；只在已启用但尚未连上时暂存。"""
        if isinstance(performance, dict):
            expression = performance.get("expression")
            motion = performance.get("motion")
        else:
            expression = getattr(performance, "expression", None)
            motion = getattr(performance, "motion", None)
        if expression is None and motion is None:
            return False
        try:
            if self._closing or not bool(self.l2d.config.get("enabled")):
                return False
            if self.l2d.is_connected():
                return False
        except Exception:
            return False
        self._pending_l2d_performance = {
            "expression": expression, "motion": motion,
            "epoch": epoch, "created": time.monotonic(),
        }
        return True

    def _flush_pending_l2d_performance(self):
        """连上桌宠后补发暂存的表演；被人工操作作废或超时则丢弃。"""
        pending = getattr(self, "_pending_l2d_performance", None)
        if not pending:
            return 0
        try:
            if self._closing or not bool(self.l2d.config.get("enabled")):
                self._pending_l2d_performance = None
                return 0
            if not self.l2d.is_connected():
                if time.monotonic() - float(pending.get("created") or 0.0) > L2D_PENDING_TTL:
                    self._pending_l2d_performance = None
                return 0
            epoch = pending.get("epoch")
            if epoch is not None and epoch != self.l2d.action_epoch():
                self._pending_l2d_performance = None
                return 0
            self._pending_l2d_performance = None
            return int(self.l2d.submit_ai_performance(
                {"expression": pending.get("expression"), "motion": pending.get("motion")},
                epoch=epoch) or 0)
        except Exception:
            log_line("live2d flush performance error: " + traceback.format_exc())
            return 0

    def _manual_l2d(self, kind, target=None):
        """右键菜单的人工表演指令；由连接层在后台线程发送，不阻塞界面。"""
        try:
            self.l2d.human_action(kind, target)
        except Exception:
            log_line("live2d manual action error: " + traceback.format_exc())
        self._refresh_l2d_status()

    def _manual_static_emotion(self, name):
        """断开时的人工静态选择也作废旧 AI 表演票，避免旧回答回来抢表情。"""
        try:
            self.l2d.interrupt()
        except Exception:
            pass
        self._set_emotion(name)

    def _show_l2d_menu(self, event):
        snap = self.l2d.snapshot()
        menu = self._pixel_menu("桌宠 · 表演")
        expressions = snap.get("expressions") or []
        motions = snap.get("motions") or []
        current_expr = snap.get("current_expression")
        current_motion = snap.get("current_motion")
        if expressions:
            menu.add_command(label="表情", state="disabled", foreground=GOLD_SOFT)
            for item in expressions:
                name, ident = item.get("name"), item.get("id")
                mark = "●  " if name == current_expr else "    "
                menu.add_command(label=mark + str(name),
                                 command=lambda i=ident: self._manual_l2d("expression", i))
        if motions:
            if expressions:
                menu.add_separator()
            menu.add_command(label="动作（点一次）", state="disabled", foreground=GOLD_SOFT)
            for item in motions:
                name, ident = item.get("name"), item.get("id")
                mark = "●  " if name == current_motion else "    "
                menu.add_command(label=mark + str(name),
                                 command=lambda i=ident: self._manual_l2d("motion", i))
        if not expressions and not motions:
            menu.add_command(label="桌宠没有报告可用的表情或动作", state="disabled")
        menu.add_separator()
        menu.add_command(label="↺ 重置桌宠", command=lambda: self._manual_l2d("reset"))
        self._emotion_menu = menu   # 留引用，避免右键菜单被回收
        menu.tk_popup(int(event.x_root), int(event.y_root))

    def _next_emotion(self):
        """点一下立绘手动切表情，自动判断判错时用。"""
        # 连接成功后由独立桌宠接管左键：只切它真实报告的表演项。
        try:
            if self.l2d.is_connected():
                self.l2d.cycle_human()
                self._refresh_l2d_status()
                return
            self.l2d.interrupt()
        except Exception:
            log_line("live2d cycle error: " + traceback.format_exc())
        i = FACE_ORDER.index(self.emotion) if self.emotion in FACE_ORDER else 0
        self._set_emotion(FACE_ORDER[(i + 1) % len(FACE_ORDER)])

    def _show_emotion_menu(self, event):
        """右键立绘：直接从全部表情里选一个，不用一个个点过去。"""
        try:
            if self.l2d.is_connected():
                self._show_l2d_menu(event)
                return
            menu = self._pixel_menu("表情差分")
            for name in FACE_ORDER:
                mark = "●  " if name == self.emotion else "    "
                menu.add_command(label=mark + name,
                                 command=lambda n=name: self._manual_static_emotion(n))
            self._emotion_menu = menu   # 留引用，避免右键菜单被回收
            menu.tk_popup(int(event.x_root), int(event.y_root))
        except Exception:
            log_line("emotion menu error: " + traceback.format_exc())

    def _draw_portrait_slot(self):
        """有逐帧素材就播动态表情；没有就画静态图；再没有就画虚线占位框。"""
        c = self.portrait_slot
        try:
            c.update_idletasks()
            w, h = max(c.winfo_width(), 40), max(c.winfo_height(), 40)
        except Exception:
            w, h = 230, 360
        # 同一条动画在同一个尺寸上正播：只把图元挪到新的中心，别打断播放。
        # <Configure> 缩放时会频繁调到这里，一重画就永远停在第 0 帧。
        if self._face_anim_job is not None and self._face_anim_key == (self.emotion, w, h):
            try:
                if c.winfo_exists() and self._face_anim_item is not None:
                    c.coords(self._face_anim_item, w // 2, h // 2)
                    return
            except Exception:
                pass
        self._stop_face_anim()
        c.delete("all")
        try:
            if self._play_face_anim(self.emotion, w, h):
                return
        except Exception:
            log_line("portrait anim error: " + traceback.format_exc())
            self._stop_face_anim()
            c.delete("all")
        im = self._load_face(self.emotion)
        if im is not None:
            try:
                photo = self._fit_face(self.emotion, im, w, h)
                self._face_photo = photo          # 必须留引用，否则图片会被回收
                c.create_image(w // 2, h // 2, image=photo, anchor="center")
                return
            except Exception:
                log_line("portrait draw error: " + traceback.format_exc())
        c.create_rectangle(5, 5, w - 5, h - 5, outline=GOLD_SOFT,
                           dash=(5, 4), width=1)
        c.create_text(w // 2, int(h * 0.25), text="艾 琳",
                      fill=GOLD, font=(FONT_T, 17, "bold"))
        c.create_text(w // 2, int(h * 0.45), text="表情差分预留位",
                      fill=GOLD_SOFT, font=(FONT_T, 10, "bold"))
        c.create_text(w // 2, int(h * 0.64),
                      text=f"把 {FACE_ORDER[0]}.png 等表情图\n放到 素材\\表情\\ 里", fill=MUTED,
                      font=(FONT, 8), justify="center")
        c.create_text(w // 2, h - 18, text="竖版 3:4 · PNG",
                      fill=DIM, font=(FONT, 8))

    def _toggle_topmost(self):
        self.topmost = not self.topmost
        self.root.attributes("-topmost", self.topmost)
        try:
            self.pin_chip.set_active(self.topmost)
        except Exception:
            pass
        # 置顶开关只改按钮高亮，不再改状态灯颜色（灯只表示游戏是否接入）
        self._set_badge(self.badge.cget("text"), self.badge.cget("fg"))

    def _set_badge(self, text, fg):
        self.badge.configure(text=text, fg=fg)
        # 文字一变牌宽就变，重排一次顶栏，免得跟左边的牌留缝或挤住
        try:
            self.root.after_idle(self._layout_chips)
        except Exception:
            pass

    def _chat_on(self):
        self.chat.configure(state="normal")

    def _chat_off(self):
        self.chat.configure(state="disabled")
        self.chat.see("end")

    def _chat_insert(self, text, tag):
        self._chat_on()
        self.chat.insert("end", text, tag)
        self._chat_off()

    def _chat_body(self, text, tag):
        """按段落写入正文：段间只留一条细缝，别让模型输出的空行把聊天区撑散。"""
        parts = [p.strip() for p in re.split(r"\n\s*\n+", (text or "").strip()) if p.strip()]
        if not parts:
            return
        self._chat_on()
        for i, part in enumerate(parts):
            if i:
                self.chat.insert("end", "\n", "gap")
            self.chat.insert("end", part, tag)
            self.chat.insert("end", "\n", tag)
        self._chat_off()

    def _append_user(self, text, via=""):
        now = time.strftime("%H:%M")
        self._chat_on()
        self.chat.insert("end", "旅人（手机）" if via == "手机" else "旅人", "user_head")
        self.chat.insert("end", f"  ·  {now}", ("user_head", "user_meta"))
        self.chat.insert("end", "\n", "user_head")
        self._chat_off()
        self._chat_body(text, "user_body")

    def _append_ai(self, text, meta="艾琳 · 军师", startup=False):
        self._chat_on()
        self.chat.insert("end", "艾琳", "ai_head")
        if meta:
            self.chat.insert("end", f"  ·  {meta}", ("ai_head", "ai_meta"))
        self.chat.insert("end", "\n", "ai_head")
        self._chat_off()
        self._chat_body(text, "ai_body")

    def _append_error(self, text):
        self._chat_insert("艾琳暂时没能回答：" + text + "\n", "error")

    def _reset_live_panels(self):
        self.state = None
        self.story = ""
        self.story_kind = ""
        self._last_turn = None
        self._proactive_anchor_turn = None
        self._proactive_stage = 0
        self._pending_shot_b64 = None
        self._turn_journal = []
        self.loc_label.configure(text="等待旅人入梦…")
        self.sub_label.configure(text="")
        self.turn_label.configure(text="回合 —")
        self.date_label.configure(text="等待读取日期")
        self.hp.set(0, 0)
        self.mp.set(0, 0)
        self.sp.set(0, 0)
        self.meta_label.configure(text="")
        self._render_inventory(None)
        self.story_meta.configure(text="等待剧情出现", fg=DIM)
        self.story_text.configure(state="normal")
        self.story_text.delete("1.0", "end")
        self.story_text.insert("end", "游戏里出现剧情、对白或旁白时，我会自动读到这里。", "placeholder")
        self.story_text.configure(state="disabled")
        self._refresh_vision_gate()

    def _set_story_placeholder(self):
        self.story_text.configure(state="normal")
        self.story_text.delete("1.0", "end")
        self.story_text.insert("end", "游戏里出现剧情、对白或旁白时，我会自动读到这里。", "placeholder")
        self.story_text.configure(state="disabled")
        self.story_meta.configure(text="等待剧情出现", fg=DIM)

    # ------------------------------------------------------------- background
    def _probe_model_async(self):
        cfg = copy.deepcopy(self.config)
        providers = cfg.get("providers") or []
        # 只探测队列里第一条配置完整的 API；真正提问时会按队列自动切换。
        p = next((x for x in providers if not ai_backend.config_problem(x)), None)
        if p is None:
            self.ui_q.put(("model", {"ok": False, "provider_id": None,
                                     "message": "队列里还没有填完整的 API，请点「设置」添加。",
                                     "queue_total": len(providers)}))
            return
        pid = p.get("id")

        def run():
            res = ai_backend.probe(p, timeout=5.0)
            res["provider_id"] = pid
            res["queue_total"] = len(providers)
            self.ui_q.put(("model", res))
        threading.Thread(target=run, daemon=True).start()

    def _on_model_result(self, res):
        self.model_checked = True
        self.model_ready = False
        cfg = self.config
        if res.get("provider_id") is None:
            self._refresh_vision_gate()
            self.footer.configure(text=res.get("message", "队列里还没有可用的 API。"), fg=ROSE)
            return
        p = next((x for x in (cfg.get("providers") or []) if x.get("id") == res.get("provider_id")), None)
        if p is None:
            self._refresh_vision_gate()
            return
        self.model_ready = bool(res.get("ok"))
        self._refresh_vision_gate()
        total = int(res.get("queue_total") or len(cfg.get("providers") or []))
        if self.model_ready:
            desc = f"{p.get('name', '')} · {p.get('model', '')}"
            tail = "会把启用的资料发到云端" if ai_backend.is_local(p) is False else "本地推理，全程本地"
            self.footer.configure(text=f"{desc} 就绪   ·   API 队列 {total} 条   ·   {tail}   ·   只读游戏数据，不改存档", fg=DIM)
        else:
            self.footer.configure(
                text=f"队首 {p.get('name', '')} 未就绪：{res.get('message', '')}（提问时仍会按队列尝试后面的 API）",
                fg=ROSE)

    def _vision_head_provider(self):
        for p in (self.config.get("providers") or []):
            if not ai_backend.config_problem(p):
                return p
        return None

    def _refresh_vision_gate(self):
        """只有当前队首可用模型被标记为支持图片输入时，「看图片」按钮才可点。"""
        if not hasattr(self, "vision_btn"):
            return False
        p = self._vision_head_provider()
        ok = bool(p and self.model_checked and self.model_ready
                  and ai_config.provider_supports_vision(p))
        if not ok:
            # 换到不会看图的模型、断线重连或设置保存时，不应留着旧截图误发给下一条消息。
            self._pending_shot_b64 = None
            self.vision_btn.configure(state="disabled", bg=ROAD, fg=DIM, text=" 看图片")
        elif getattr(self, "_pending_shot_b64", None):
            self.vision_btn.configure(state="normal", bg=ROAD2, fg=GOLD,
                                      text=" 已截图 · 取消")
        else:
            self.vision_btn.configure(state="normal", bg=ROAD, fg=TEAL, text=" 看图片")
        return ok

    def _open_settings(self):
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            return
        self._settings_win = SettingsDialog(self)

    def _refresh_memory_badge(self):
        # 顶栏「记忆」小牌上直接带条数，不用再翻菜单。
        try:
            n = 0
            if self.memory_store is not None:
                n = int(self.memory_store.stats().get("memories", 0))
            chip = getattr(self, "mem_chip", None)
            if chip is not None:
                chip.set_text("记忆 %d" % n if n else "记忆")
                self._layout_chips()   # 字数变了，宽度跟着变，重新贴右边缘
        except Exception:
            pass
        # 记忆与性格表联动：记忆簿里确认/改分级/暂不提/删除后，已打开的性格窗口
        # 必须同步看到新的影响和阈值提示。此前各按钮只刷新了记忆簿，性格窗要
        # 关掉重开才更新（2026-12-19 反馈的“板块没有连接”）。
        try:
            pwin = getattr(self, "_personality_win", None)
            if pwin is not None and pwin.winfo_exists():
                pwin.refresh()
        except Exception:
            pass

    def _archive_forgotten(self, st):
        """到期即把已遗忘记忆从活跃库迁到独立归档（失败只记日志，不丢记忆）。"""
        if self.memory_store is None:
            return 0
        try:
            moved = self.memory_store.archive_forgotten(st)
        except Exception:
            log_line("memory archive error: " + traceback.format_exc())
            return 0
        if moved:
            log_line(f"memory archive: moved {moved} forgotten memories to {self.memory_store.archive_path.name}")
            self._refresh_memory_badge()
            win = getattr(self, "_memory_win", None)
            if win is not None and win.winfo_exists():
                try:
                    win.refresh()
                except Exception:
                    pass
        return moved

    def _switch_memory_slot(self, save_id):
        """识别到当前读的存档后才挂上那个角色自己的记忆和性格表。"""
        sid = str(save_id or "").strip() or None
        old_slot = self.active_slot
        if sid == old_slot and (sid is None or self.memory_store is not None):
            return
        if self.memory_store is not None and sid != old_slot:
            try:
                self.memory_store.save()   # 切槽前把旧角色已累计的在线秒数落盘
            except Exception:
                pass
        if self.mood_store is not None and sid != old_slot:
            try:
                self.mood_store.save()
            except Exception:
                pass
        self.active_slot = sid
        self._proactive_anchor_turn = None
        self._proactive_stage = 0
        self._pending_shot_b64 = None
        self._turn_journal = []
        # 换档/重连时重新等待第一帧状态，不能沿用上一个角色/上一段连接的“刚操作”时间。
        self._activity_sig = None
        self._activity_mono = None
        self._refresh_vision_gate()
        self._memory_generation += 1
        self._memory_jobs = 0
        self._memory_backfill_stop = False
        if not sid:
            self.memory_store = None
            self.personality_store = None
            self.mood_store = None
        else:
            try:
                mem_cfg = memory_agent.settings(self.config)
                self.memory_store = memory_store.open_for_slot(
                    sid, keep_turns=int(mem_cfg.get("keep_turns", 30)))
                self.personality_store = personality.PersonalityStore(save_slots.memory_dir_for(sid))
                self.mood_store = mood.MoodStore(save_slots.memory_dir_for(sid))
                self.mood_store.save()   # 首次接入也落盘一份基线，便于备份和检查
                # bge-m3 首次冷加载可能要几十秒：只有本机 Ollama 记忆模式才后台预热。
                # 云端/非本机记忆模型只做本地关键词召回，不去占用本机 GPU 或 Ollama。
                retrieval = memory_agent.retrieval_policy(self.config)
                if retrieval.get("use_semantic"):
                    threading.Thread(
                        target=memory_semantic.prepare_cache,
                        args=(self.memory_store, str(mem_cfg.get("embed_model") or "bge-m3:latest")),
                        kwargs={"timeout": float(mem_cfg.get("semantic_timeout", 45.0))},
                        daemon=True).start()
            except Exception:
                log_line("switch memory slot error: " + traceback.format_exc())
                self.memory_store = None
                self.personality_store = None
                self.mood_store = None
        # 打开着的旧角色窗口必须关掉，否则它会继续读写上一个槽的记忆。
        for attr in ("_memory_win", "_personality_win"):
            win = getattr(self, attr, None)
            if win is not None and win.winfo_exists():
                try:
                    win.destroy()
                except Exception:
                    pass
            setattr(self, attr, None)
        self._refresh_memory_badge()
        if self.active_slot and self.active_slot != old_slot:
            n = len(self.memory_store.all_memories()) if self.memory_store is not None else 0
            self.footer.configure(
                text=f"当前存档「{self.active_slot}」· 这个角色的独立记忆 {n} 条；换存档会换一份记忆和性格表",
                fg=TEAL)

    def _open_memory(self):
        try:
            if self.memory_store is None:
                self.footer.configure(text="还没接入精确的存档槽。先启动游戏并读档，记忆才会按角色分开。", fg=GOLD_SOFT)
                return
            if self._memory_win is not None and self._memory_win.winfo_exists():
                self._memory_win.refresh()
                self._memory_win.lift()
                return
            self._memory_win = MemoryDialog(self)
        except Exception:
            log_line("open memory window error: " + traceback.format_exc())
            self.footer.configure(text="打开记忆簿失败，详见 runtime/ui.log", fg=ROSE)

    def _open_personality(self):
        try:
            if self.personality_store is None:
                self.footer.configure(text="还没接入精确的存档槽。先启动游戏并读档，才能看到这个角色的性格表。", fg=GOLD_SOFT)
                return
            if self._personality_win is not None and self._personality_win.winfo_exists():
                self._personality_win.refresh()
                self._personality_win.lift()
                return
            self._personality_win = PersonalityDialog(self)
        except Exception:
            log_line("open personality window error: " + traceback.format_exc())
            self.footer.configure(text="打开性格表失败，详见 runtime/ui.log", fg=ROSE)

    def _open_usage(self):
        """token 用量明细：本次会话 / 今天 / 累计 / 按服务。"""
        try:
            if getattr(self, "_usage_win", None) is not None and self._usage_win.winfo_exists():
                self._usage_win.destroy()
        except Exception:
            pass
        snap = usage_stats.snapshot()
        win = tk.Toplevel(self.root)
        self._usage_win = win
        win.title("艾琳 · token 用量")
        win.configure(bg=BG)
        win.transient(self.root)
        try:
            win.geometry("+%d+%d" % (self.root.winfo_rootx() + 70,
                                     self.root.winfo_rooty() + 110))
        except Exception:
            pass
        wrap = tk.Frame(win, bg=BG, padx=18, pady=14)
        wrap.pack(fill="both", expand=True)
        tk.Label(wrap, text="TOKEN 用量", bg=BG, fg=GOLD,
                 font=(FONT_T, 13, "bold")).pack(anchor="w")
        tk.Label(wrap, text="包含对话、记忆整理、看图片在内的所有真实调用",
                 bg=BG, fg=MUTED, font=(FONT, 8)).pack(anchor="w", pady=(2, 12))

        def fmt(b):
            return (f"{int(b.get('calls', 0))} 次 · {int(b.get('total', 0)):,} tokens"
                    f"（提示 {int(b.get('prompt', 0)):,} / 生成 {int(b.get('completion', 0)):,}）")

        def row(label, text, fg=TEXT, bold=False):
            r = tk.Frame(wrap, bg=BG)
            r.pack(fill="x", pady=1)
            tk.Label(r, text=label, bg=BG, fg=MUTED, font=(FONT, 9),
                     width=10, anchor="w").pack(side="left")
            tk.Label(r, text=text, bg=BG, fg=fg,
                     font=(FONT, 9, "bold" if bold else "normal"),
                     anchor="w").pack(side="left")

        row("本次会话", f"{self._session_calls} 次 · {self._session_tokens:,} tokens")
        row("今天", fmt(snap["today"]))
        row("累计", fmt(snap["total"]), GOLD, bold=True)

        if snap["providers"]:
            tk.Frame(wrap, bg=LINE, height=1).pack(fill="x", pady=(12, 8))
            tk.Label(wrap, text="按服务", bg=BG, fg=GOLD_SOFT,
                     font=(FONT_T, 9, "bold")).pack(anchor="w", pady=(0, 4))
            for pid, b in snap["providers"]:
                nm = b.get("name") or pid
                md = b.get("model") or ""
                row(str(nm)[:10], f"{md}  ·  {fmt(b)}")

        tk.Frame(wrap, bg=LINE, height=1).pack(fill="x", pady=(12, 8))
        head = tk.Frame(wrap, bg=BG)
        head.pack(fill="x")
        tk.Label(head, text="最近 7 天", bg=BG, fg=GOLD_SOFT,
                 font=(FONT_T, 9, "bold")).pack(side="left")
        tk.Label(head, text="单位 tokens · 金色=今天", bg=BG, fg=DIM,
                 font=(FONT, 7)).pack(side="right")

        cw, ch = 380, 146
        cv = tk.Canvas(wrap, width=cw, height=ch, bg=PANEL,
                       highlightthickness=0, bd=0)
        cv.pack(pady=(6, 0))

        def short_tok(v):
            v = int(v or 0)
            if v >= 1000000:
                return f"{v / 1000000:.1f}M"
            if v >= 1000:
                return f"{v / 1000:.1f}k"
            return str(v)

        week = snap["days7"]
        vals = [int(b.get("total") or 0) for _, b in week]
        vmax = max(vals) if vals else 0
        base = ch - 32
        top = 20
        slot = cw / 7.0
        bw = 24
        cv.create_line(8, base, cw - 8, base, fill=LINE)
        today_key = week[-1][0] if week else ""
        for i, (day, b) in enumerate(week):
            v = int(b.get("total") or 0)
            cx = slot * (i + 0.5)
            is_today = day == today_key
            color = GOLD if is_today else TEAL
            if vmax > 0 and v > 0:
                h = max(3, int((base - top) * v / vmax))
                cv.create_rectangle(cx - bw / 2, base - h, cx + bw / 2, base,
                                    fill=color, outline="")
                cv.create_text(cx, base - h - 8, text=short_tok(v), fill=color,
                               font=(FONT, 7))
            else:
                cv.create_line(cx - bw / 2, base, cx + bw / 2, base,
                               fill=LINE, width=2)
                cv.create_text(cx, base - 10, text="0", fill=DIM, font=(FONT, 7))
            cv.create_text(cx, base + 12, text=day[5:].replace("-", "/"),
                           fill=GOLD_SOFT if is_today else MUTED,
                           font=(FONT, 7))
            cv.create_text(cx, base + 24, text=f"{int(b.get('calls') or 0)}次",
                           fill=DIM, font=(FONT, 6))

        btns = tk.Frame(wrap, bg=BG)
        btns.pack(fill="x", pady=(14, 0))
        tk.Button(btns, text="刷新", command=self._open_usage,
                  bg=PANEL2, fg=TEAL, activebackground=PANEL3, activeforeground=GOLD,
                  relief="flat", bd=0, padx=12, pady=3,
                  font=(FONT, 9), cursor="hand2").pack(side="left")
        tk.Button(btns, text="关闭", command=win.destroy,
                  bg=PANEL2, fg=MUTED, activebackground=PANEL3, activeforeground=GOLD,
                  relief="flat", bd=0, padx=12, pady=3,
                  font=(FONT, 9), cursor="hand2").pack(side="left", padx=(8, 0))
        tk.Label(wrap, text=f"数据文件：{snap['file']}", bg=BG, fg=DIM,
                 font=(FONT, 7), wraplength=380, justify="left").pack(anchor="w", pady=(10, 0))

    def start_memory_extract(self, turn, state=None, story=None, manual=False):
        """后台记忆管理员：只调用 ai_backend，不改对话 AI 的当前回答。"""
        if self._memory_jobs >= 1:
            return False, "记忆管理员还在整理上一条，稍等一下。"
        store = self.memory_store
        if store is None:
            return False, "还没有接入存档记忆，先启动游戏并读档。"
        gen = self._memory_generation
        cfg = copy.deepcopy(self.config)
        if state is None:
            state = self.state
        if story is None:
            story = self.story
        self._memory_jobs += 1
        if manual:
            self.footer.configure(text="记忆管理员正在整理最近一轮，稍候…", fg=GOLD_SOFT)

        def run():
            try:
                res = memory_agent.extract_memories(cfg, store, turn,
                                                    state=state, story=story)
            except Exception as e:
                res = {"ok": False, "added": 0, "merged": 0, "error": str(e)[:500]}
            res["_gen"] = gen
            self.ui_q.put(("memory", res))

        threading.Thread(target=run, daemon=True).start()
        return True, "已交给记忆管理员整理；不影响继续对话。"

    def start_memory_backfill(self, limit=3):
        """按从早到晚的顺序分批整理未整理的旧问答。成功一轮才推进水位；
        每轮之间检查暂停标记，上一轮结果不会丢，重复点击也不会重复收费。"""
        if self._memory_jobs >= 1:
            return False, "记忆管理员还在整理，稍等这一批结束再继续。"
        store = self.memory_store
        if store is None:
            return False, "还没有接入存档记忆，先启动游戏并读档。"
        try:
            pending = store.next_pending_turns(int(limit or 3))
        except Exception as e:
            return False, "读取待整理问答失败：" + str(e)[:100]
        if not pending:
            return False, "没有待整理的旧问答；当前保留的问答都已整理过。"
        gen = self._memory_generation
        cfg = copy.deepcopy(self.config)
        self._memory_jobs += 1
        self._memory_backfill_stop = False
        self.footer.configure(
            text=f"记忆管理员正在按时间顺序回填 {len(pending)} 轮旧问答；每轮成功才推进水位…",
            fg=GOLD_SOFT)

        def run():
            okn = added = merged = done = 0
            errs = []
            stopped = False
            for t in pending:
                if getattr(self, "_memory_backfill_stop", False):
                    stopped = True
                    break
                gt = t.get("game_turn")
                hint = None
                if gt is not None:
                    player = {}
                    if t.get("hp") is not None:
                        player["hp"] = t.get("hp")
                    if t.get("max_hp") is not None:
                        player["max_hp"] = t.get("max_hp")
                    hint = {"turn": gt, "area_name": t.get("area") or "", "player": player}
                try:
                    r = memory_agent.extract_memories(cfg, store, t, state=hint,
                                                       story=t.get("story") or "")
                except Exception as e:
                    r = {"ok": False, "error": str(e)[:300]}
                done += 1
                if r.get("ok"):
                    okn += 1
                    added += int(r.get("added") or 0)
                    merged += int(r.get("merged") or 0)
                else:
                    errs.append(str(r.get("error") or "未知错误")[:120])
            try:
                remaining = len(store.next_pending_turns(10000))
            except Exception:
                remaining = -1
            res = {"ok": done > 0 and okn == done, "added": added, "merged": merged,
                   "_backfill": True, "batch_total": len(pending), "batch_done": done,
                   "batch_ok": okn, "remaining": remaining, "stopped": stopped,
                   "error": "；".join(errs)[:500] or None, "_gen": gen}
            self.ui_q.put(("memory", res))

        threading.Thread(target=run, daemon=True).start()
        return True, f"开始回填 {len(pending)} 轮旧问答；点“暂停回填”会在当前这轮完成后停下。"

    def pause_memory_backfill(self):
        if self._memory_jobs < 1:
            return False
        self._memory_backfill_stop = True
        self.footer.configure(text="回填会在当前这一轮整理完成后停下；已完成的水位已保存。", fg=GOLD_SOFT)
        return True

    def _on_memory_result(self, res):
        if res.get("_gen") is not None and res.get("_gen") != self._memory_generation:
            return  # 上一个存档的记忆管理员结果回来了，不能写进当前角色的界面
        self._memory_jobs = max(0, self._memory_jobs - 1)
        self._refresh_memory_badge()
        if self._memory_win is not None and self._memory_win.winfo_exists():
            try:
                self._memory_win.on_memory_result(res)
            except Exception:
                pass
        if self._personality_win is not None and self._personality_win.winfo_exists():
            try:
                self._personality_win.refresh()
            except Exception:
                pass
        if res.get("_backfill"):
            done = int(res.get("batch_done") or 0)
            total = int(res.get("batch_total") or 0)
            okn = int(res.get("batch_ok") or 0)
            remaining = int(res.get("remaining", -1) or -1)
            if res.get("ok"):
                self.footer.configure(
                    text=f"记忆回填完成：本批 {okn}/{done} 轮成功，新增 {res.get('added', 0)} 条、合并 {res.get('merged', 0)} 条；还剩 {remaining} 轮待整理。",
                    fg=TEAL)
            else:
                self.footer.configure(
                    text=f"记忆回填：本批完成 {done}/{total} 轮，成功 {okn} 轮；还剩 {remaining} 轮。"
                         + ("已暂停。" if res.get("stopped") else "")
                         + (f" 上次错误：{str(res.get('error') or '')[:90]}" if res.get("error") else ""),
                    fg=ROSE)
                log_line("memory backfill error: " + str(res.get("error") or "")[:300])
            return
        if res.get("ok"):
            added = int(res.get("added", 0))
            merged = int(res.get("merged", 0))
            if added or merged:
                note = f"记忆已整理：新增 {added} 条" + (f"，合并 {merged} 条" if merged else "")
                self.footer.configure(text=note + f" · {res.get('provider', '')} / {res.get('model', '')}", fg=TEAL)
            else:
                self.footer.configure(text="记忆已整理：本轮没有新的长期记忆。", fg=DIM)
        else:
            log_line("memory extract error: " + str(res.get("error"))[:300])

    def _record_memory_turn(self, question, answer, state=None, story=""):
        """每个成功回答存一轮原始问答；按配置把整理交给独立的后台记忆 AI。"""
        if not question or not answer:
            return
        mem_cfg = memory_agent.settings(self.config)
        if not mem_cfg.get("enabled"):
            return
        if self.memory_store is None:
            return
        try:
            self.memory_store.keep_turns = int(mem_cfg.get("keep_turns", 30))
            turn = self.memory_store.add_turn(question, answer, state, story or "")
            self._refresh_memory_badge()
            self._memory_turns += 1
            every = max(1, int(mem_cfg.get("extract_every", 1)))
            if mem_cfg.get("auto_extract") and (self._memory_turns % every == 0):
                self.start_memory_extract(turn, state=state, story=story or "")
            if self._memory_win is not None and self._memory_win.winfo_exists():
                self._memory_win.refresh()
        except Exception:
            log_line("record memory turn error: " + traceback.format_exc())

    def on_settings_saved(self, new_cfg):
        old_comp = ai_config.proactive_settings(self.config)
        new_comp = ai_config.proactive_settings(new_cfg)
        self.config = new_cfg
        try:
            self.voice.config = new_cfg
            _lang = ai_config.language_settings(new_cfg)
            _voice = ai_config.voice_settings(new_cfg)
            if not _voice.get("enabled") or _lang.get("reply_language") != "ja":
                self._voice_seq = -1
                self._stop_voice_playback()
        except Exception:
            log_line("voice settings apply error: " + traceback.format_exc())
        try:
            if self.memory_store is not None:
                self.memory_store.keep_turns = int(memory_agent.settings(new_cfg).get("keep_turns", 30))
            self._refresh_memory_badge()
        except Exception:
            pass
        self.model_checked = False
        self.model_ready = False
        self._refresh_vision_gate()
        if old_comp != new_comp:
            self._proactive_anchor_turn = (self._turn_of(self.state)
                                           if new_comp.get("proactive_enabled") else None)
            self._proactive_stage = 0
        count = len(new_cfg.get("providers") or [])
        self.footer.configure(
            text=f"设置已保存 · API 队列 {count} 条 · 正在确认队首可用的 API…",
            fg=GOLD_SOFT)
        self._probe_model_async()
        self._prewarm_voice()
        self._ensure_game_autostart()
        self._reload_l2d_config()

    def _ensure_game_autostart(self):
        """后台确保 watcher 在值班、登录任务用当前目录。失败不影响主界面。"""
        if self._closing:
            return
        def work():
            try:
                game_autostart.ensure_background_autostart()
            except Exception:
                log_line("game autostart maintenance error: " + traceback.format_exc())
        try:
            threading.Thread(target=work, name="game-autostart-maint", daemon=True).start()
        except Exception:
            log_line("game autostart maintenance error: " + traceback.format_exc())

    def _prewarm_voice(self):
        """后台预加载本地声线；只由 VoiceSpeaker 的 warm 作业执行，不抢真实朗读。"""
        try:
            if self._closing:
                return None
            return self.voice.prewarm()
        except Exception:
            log_line("voice prewarm error: " + traceback.format_exc())
            return None

    def _reload_l2d_config(self):
        """设置保存后重读小配置，并把桌宠的启停/重连同步到实际状态。"""
        try:
            old_cfg = dict(self.l2d.config)
            old_enabled = bool(old_cfg.get("enabled"))
            new_cfg = live2d_link.load_config()
            self.l2d.reload(new_cfg)
            if self._closing:
                return
            new_enabled = bool(new_cfg.get("enabled"))
            self._l2d_switch_on = new_enabled
            if self._l2d_pet_busy:
                # 启动/停止尚未结束；收尾事件会重新核对磁盘上的目标状态。
                self._refresh_l2d_status()
                return
            if new_enabled:
                self._start_l2d_pet()
            elif old_enabled:
                self._stop_l2d_pet(old_cfg)
            else:
                self._refresh_l2d_status()
        except Exception:
            log_line("live2d reload error: " + traceback.format_exc())

    # ------------------------------------------------------------- 主动搭话
    @staticmethod
    def _turn_of(st):
        if not isinstance(st, dict):
            return None
        try:
            return int(st.get("turn"))
        except (TypeError, ValueError):
            return None

    def _arm_proactive_after_reply(self):
        """一轮回答结束后，从当前游戏回合重新开始计算沉默。"""
        self._proactive_anchor_turn = self._turn_of(self.state)
        self._proactive_stage = 0

    def _proactive_after_attempt(self, pending):
        """主动开口已处理（说话、沉默或失败）；若旅人没接话，下一次等更久。"""
        try:
            stage = int(pending.get("proactive_stage", self._proactive_stage) or 0)
        except (TypeError, ValueError):
            stage = 0
        self._proactive_stage = min(2, stage + 1)
        self._proactive_anchor_turn = self._turn_of(self.state)

    def _maybe_proactive(self):
        """每次读到新状态时调用；只用游戏回合计时，触发一次后交给 ask() 占位。

        游戏暂停/挂机（turn 不前进）不会触发；接入、重连或换档从当前回合计时。
        旅人已经写了一半草稿时不打断；她主动开口后若无回应，等待按 2×/4× 拉长。
        """
        comp = ai_config.proactive_settings(self.config)
        if not comp.get("proactive_enabled") or self.busy or self._closing:
            return
        turn = self._turn_of(self.state)
        if turn is None:
            return
        if self._proactive_anchor_turn is None or turn < self._proactive_anchor_turn:
            self._proactive_anchor_turn = turn
            self._proactive_stage = 0
            return
        gap = turn - self._proactive_anchor_turn
        wait = int(comp.get("proactive_turns", 30)) * (2 ** min(self._proactive_stage, 2))
        if gap < wait:
            return
        try:
            if self.entry.get().strip():
                return      # 旅人已经写了一半，别打断；清空或发送后再判断
        except tk.TclError:
            return
        notes = self._proactive_turn_notes(self._proactive_anchor_turn, turn)
        self.ask(engine.proactive_nudge(gap, turn=turn, turn_notes=notes),
                 proactive=True, proactive_gap=gap)

    def _remember_turn(self, st):
        """记下每个游戏回合最后一次读到的地点，供主动搭话时按回合找话头。"""
        turn = self._turn_of(st)
        if turn is None:
            return
        journal = getattr(self, "_turn_journal", None)
        if journal is None:
            journal = self._turn_journal = []
        area = str(st.get("area_name") or "").strip()
        if journal and journal[-1].get("turn") == turn:
            if area:
                journal[-1]["area"] = area
            return
        if journal and turn < journal[-1].get("turn", turn):
            journal.clear()
        journal.append({"turn": turn, "area": area, "story": ""})
        del journal[:-80]

    def _remember_turn_story(self, text):
        """把刚读到的剧情/旁白归到当前触发回合；同一回合只留最新一段。"""
        turn = self._turn_of(self.state)
        body = str(text or "").strip()
        if turn is None or not body:
            return
        journal = getattr(self, "_turn_journal", None)
        if journal is None:
            journal = self._turn_journal = []
        if journal and journal[-1].get("turn") == turn:
            journal[-1]["story"] = body
            return
        area = str((self.state or {}).get("area_name") or "").strip()
        journal.append({"turn": turn, "area": area, "story": body})
        del journal[:-80]

    def _proactive_turn_notes(self, anchor, turn):
        """把上次回话后到触发回合之间的真实见闻压成几行，不编造未出现的剧情。"""
        if anchor is None or turn is None:
            return ""
        lines = []
        last_area = None
        last_story = None
        for entry in getattr(self, "_turn_journal", []) or []:
            try:
                t = int(entry.get("turn"))
            except (TypeError, ValueError):
                continue
            if t <= anchor or t > turn:
                continue
            area = str(entry.get("area") or "").strip()
            story = " ".join(str(entry.get("story") or "").split())
            bits = []
            if area and area != last_area:
                bits.append("到了 " + area)
            if area:
                last_area = area
            if story and story != last_story:
                bits.append("画面：" + story[:120])
                last_story = story
            if bits:
                lines.append(f"第{t}回合：" + "；".join(bits))
        while len(lines) > 1 and len("\n".join(lines)) > 900:
            lines.pop(0)
        return "\n".join(lines[-8:])[:900]

    # ------------------------------------------------------------------ drain
    def _handle_l2d_skin_events(self, events):
        """皮肤切换结果回到 Tk 主线程：成功才把真实 id 写进 current_skin。"""
        for event in events or []:
            if not isinstance(event, dict):
                continue
            kind = event.get("type")
            if kind == "switched":
                model_id = live2d_link.normalize_current_skin(
                    str(event.get("model_id") or ""))
                if not model_id:
                    continue
                try:
                    cfg = live2d_link.load_config()
                    if cfg.get("current_skin") != model_id:
                        cfg["current_skin"] = model_id
                        live2d_link.save_config(cfg)
                    if isinstance(getattr(self.l2d, "config", None), dict):
                        self.l2d.config["current_skin"] = model_id
                    name = str(event.get("model_name") or model_id)[:40]
                    self.footer.configure(text=f"皮肤已切换为「{name}」。", fg=TEAL)
                except Exception:
                    log_line("live2d skin save error: " + traceback.format_exc())
                    try:
                        self.footer.configure(text="皮肤已切换，但保存 current_skin 失败；详见日志。", fg=ROSE)
                    except Exception:
                        pass
            elif kind == "switch_failed":
                message = str(event.get("message") or "皮肤切换失败。")
                try:
                    self.footer.configure(
                        text=("皮肤切换失败：" + message)[:180], fg=ROSE)
                except Exception:
                    pass

    def _drain(self):
        if self._closing:
            return
        self._tick_play_clock()
        try:
            events = self.l2d.tick()
            if events:
                self._handle_l2d_events(events)
            self._flush_pending_l2d_performance()
            self.l2d_skins.tick()
            self._handle_l2d_skin_events(self.l2d_skins.take_events())
            self._refresh_l2d_status()
        except Exception:
            log_line("live2d drain error: " + traceback.format_exc())
        try:
            for _ in range(60):
                try:
                    ev = self.engine.q.get_nowait()
                except queue.Empty:
                    break
                self._handle_engine_event(ev)
            for _ in range(10):
                try:
                    kind, payload = self.ui_q.get_nowait()
                except queue.Empty:
                    break
                if kind == "model":
                    self._on_model_result(payload)
                elif kind == "answer":
                    self._on_answer(payload)
                elif kind == "error":
                    self._on_answer_error(payload)
                elif kind == "memory":
                    self._on_memory_result(payload)
                elif kind == "l2d_pet":
                    self._handle_l2d_pet_event(payload)
                elif kind == "voice":
                    self._on_voice_event(payload)
                elif kind == "pet_speech":
                    self._on_pet_speech_event(payload)
                elif kind == "voice_output":
                    self._on_voice_output_event(payload)
        except Exception:
            log_line("drain exception: " + traceback.format_exc())
        try:
            self._pump_chat_queue()
        except Exception:
            log_line("chat queue pump error: " + traceback.format_exc())
        self.root.after(120, self._drain)

    @staticmethod
    def _game_activity_signature(st):
        """游戏状态的指纹：不把读取时间/累计秒/调试基址算作操作。"""
        if not isinstance(st, dict):
            return None
        try:
            return json.dumps(
                {k: v for k, v in st.items() if k not in ("read_at", "play_seconds", "debug")},
                sort_keys=True, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return None

    def _note_game_activity(self, st, now=None):
        """状态指纹一变就算刚刚操作过，重新给「1 分钟无操作暂停」计时。"""
        sig = self._game_activity_signature(st)
        if sig is None:
            return
        if sig != self._activity_sig:
            self._activity_sig = sig
            self._activity_mono = time.monotonic() if now is None else float(now)

    def _tick_play_clock(self):
        """现实在线时钟：只在游戏在线、军师运行、且一分钟内有游戏操作时走表。

        操作 = 游戏状态指纹变化（回合、位置、HP/MP/金钱、行囊等；读取时间戳不算）。
        最后一次操作后的 1 分钟内照常计时，满 1 分钟没有新操作就暂停；下一次状态
        变化立即恢复。卡顿/系统睡眠造成的单次超长间隔最多记 2 秒。累计值保存在
        当前角色的 <slot>/memories.json 的 play_clock.seconds 里；每 5 秒、切存档
        和关闭窗口时落盘。它不影响游戏存档本身。
        """
        now = time.monotonic()
        last = self._clock_mono
        self._clock_mono = now
        store = self.memory_store
        if store is None or not getattr(self.engine, "game_alive", False):
            # 断线/关游戏后不沿用旧的“刚操作”时间；重连的第一帧状态会重新点亮。
            self._activity_sig = None
            self._activity_mono = None
            return
        activity = self._activity_mono
        if activity is None:
            return
        # 只计 [max(上次tick, 最近操作), now] 与「操作后60秒窗口」的交集：
        # 既不把操作之前的长睡眠算进来，也不会在暂停后继续加秒。
        start = max(last, activity)
        end = min(now, activity + PLAY_CLOCK_IDLE_LIMIT)
        dt = min(max(0.0, end - start), 2.0)
        if dt <= 0:
            return
        try:
            sec = store.add_play_seconds(dt)
        except Exception:
            return
        if isinstance(self.state, dict):
            self.state["play_seconds"] = sec
        if now - self._play_saved_at >= 5.0:
            try:
                store.save()
            except Exception:
                log_line("play clock save error: " + traceback.format_exc())
            self._play_saved_at = now

    def _handle_engine_event(self, ev):
        t = ev.get("type")
        if t == "status":
            st = ev.get("state")
            if st == "waiting":
                self._set_badge("● 等待游戏", MUTED)
                self.state_note.configure(text="等待 ElonaPlus 启动…")
                if self.state is not None or self._last_turn is not None:
                    self._reset_live_panels()
            elif st == "connecting":
                self._set_badge("● 正在接入", GOLD_SOFT)
                self.state_note.configure(text="检测到游戏，正在寻找角色数据…")
            elif st == "reconnect":
                self._set_badge("● 正在重连", GOLD_SOFT)
                self.state_note.configure(text="正在重新连接游戏内存…")
        elif t == "connected":
            self._set_badge("● 已接入 · 实时", TEAL)
            self.state_note.configure(text="已接入进程，正在读取第一帧状态…")
            self._switch_memory_slot(ev.get("save_id"))
        elif t == "state":
            self._apply_state(ev["state"])
            if self._pending_demo and not self._demo_started:
                self._demo_started = True
                q = self._pending_demo
                self._pending_demo = None
                self.root.after(800, lambda: self._preset(q))
        elif t == "story":
            self._apply_story(ev["text"], ev["kind"], ev["at"])
        elif t == "story_error":
            log_line("story OCR error: " + str(ev.get("message"))[:300])

    def _inventory_signature(self, st):
        """行囊/装备的指纹：内容没变就不重建控件，否则每帧销毁重建会一直闪。"""
        if not st:
            return ("waiting",)
        inv = st.get("inventory")
        if not isinstance(inv, list) or not inv:
            return ("text", tuple(st.get("inventory_summary") or ()))
        equip, bag = [], []
        for it in inv:
            if not isinstance(it, dict):
                continue
            nm = str(it.get("name") or "?")
            if it.get("equip_slot"):
                equip.append((str(it.get("equip_slot") or "装"), nm))
                continue
            try:
                cnt = int(it.get("count") or 0)
            except (TypeError, ValueError):
                cnt = 0
            bag.append((nm, max(1, cnt)))
        return ("items", tuple(sorted(equip)), tuple(sorted(bag)), len(inv))

    def _card_colors(self):
        """把整套配色和字体交给 card_ui，卡片画布不直接依赖这里的全局变量。"""
        return dict(BG=BG, PANEL=PANEL, PANEL2=PANEL2, PANEL3=PANEL3, LINE=LINE,
                    GOLD=GOLD, GOLD_SOFT=GOLD_SOFT, TEXT=TEXT, MUTED=MUTED,
                    DIM=DIM, TEAL=TEAL, ROSE=ROSE, BLUE=BLUE, GREEN=GREEN,
                    BAR_EMPTY=BAR_EMPTY, PX_GOLD=PX_GOLD, PX_DIM=PX_DIM,
                    FONT=FONT, FONT_T=FONT_T)

    def _render_inventory(self, st):
        """把装备/行囊整理成几行小标签的数据，交给状态卡画在画布上。"""
        card = getattr(self, "state_card", None)
        if card is None:
            return
        sig = self._inventory_signature(st)
        if sig == getattr(self, "_inv_sig", None):
            return      # 状态每 0.4 秒推一帧；行囊没变就不动画布
        self._inv_sig = sig
        if not st:
            card.set_inventory({"hint": "装备与行囊：等待接入游戏…", "hint_fg": DIM})
            return
        inv = st.get("inventory")
        inv_lines = st.get("inventory_summary")
        if not isinstance(inv, list) or not inv:
            if inv_lines:
                card.set_inventory({"lines": [str(x) for x in inv_lines]})
            else:
                card.set_inventory({"hint": "装备与行囊：本次未读到（仍可正常聊天）",
                                    "hint_fg": GOLD_SOFT})
            return

        items = [x for x in inv if isinstance(x, dict)]
        eq = [x for x in items if x.get("equip_slot")]
        eq_limit = 6 if self._compact else 8
        equip = [f"{str(it.get('equip_slot') or '装')} {str(it.get('name') or '?')}"
                 for it in eq[:eq_limit]]
        # 行囊只显示按数量排序的前几个小标签；完整清单在「全部 ▸」里。
        counts, first_pos = {}, {}
        for idx, it in enumerate(items):
            if it.get("equip_slot"):
                continue   # 已经在上面的装备条里
            nm = str(it.get("name") or "?")
            try:
                cnt = int(it.get("count") or 0)
            except (TypeError, ValueError):
                cnt = 0
            counts[nm] = counts.get(nm, 0) + max(1, cnt)
            first_pos.setdefault(nm, idx)
        names = sorted(counts, key=lambda n: (-counts[n], first_pos[n]))
        bag_limit = 3 if self._compact else 5
        bag = [(f"{nm}×{counts[nm]}" if counts[nm] > 1 else nm)
               for nm in names[:bag_limit]]
        card.set_inventory({
            "equip": equip,
            "equip_extra": max(0, len(eq) - eq_limit),
            "bag": bag,
            "bag_extra": max(0, len(names) - bag_limit),
            "total": len(items),
        })

    def _show_inventory_details(self):
        st = self.state or {}
        lines = st.get("inventory_summary") or []
        if not lines:
            self.footer.configure(text="这次没有读到完整的行囊明细。", fg=GOLD_SOFT)
            return
        top = tk.Toplevel(self.root)
        top.title("行囊与装备 · 完整清单")
        top.configure(bg=BG)
        top.geometry("800x480")
        top.transient(self.root)
        top.attributes("-topmost", True)
        tk.Label(top, text="行囊与装备 · 完整清单", bg=BG, fg=GOLD,
                 font=(FONT_T, 12, "bold")).pack(anchor="w", padx=16, pady=(12, 2))
        tk.Label(top, text="只读内存数据 · 完整资料仍会按「上下文过滤器」的开关决定是否发给模型。",
                 bg=BG, fg=DIM, font=(FONT, 8)).pack(anchor="w", padx=16, pady=(0, 8))
        body = tk.Frame(top, bg=BG)
        body.pack(fill="both", expand=True, padx=16)
        text = tk.Text(body, wrap="word", bg=PANEL, fg=TEXT, relief="flat",
                       bd=0, font=(FONT, 10), padx=12, pady=10,
                       selectbackground="#2e4a70")
        sb = dark_scrollbar(body, text.yview)
        text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        text.pack(side="left", fill="both", expand=True)
        text.insert("end", "\n\n".join(lines))
        text.configure(state="disabled")
        tk.Button(top, text="关闭", command=top.destroy, bg=PANEL2, fg=TEXT,
                  activebackground=PANEL3, activeforeground=GOLD, relief="flat",
                  bd=0, padx=14, pady=4, font=(FONT, 9),
                  cursor="hand2").pack(anchor="e", padx=16, pady=10)

    def _apply_state(self, st):
        if st.get("save_id") and st.get("save_id") != self.active_slot:
            self._switch_memory_slot(st.get("save_id"))
        self._note_game_activity(st)
        if self.memory_store is not None:
            try:
                st["play_seconds"] = self.memory_store.play_seconds()
            except Exception:
                pass
        self.state = st
        # 衣物临时状态只在游戏内时间推进时计时；暂停/菜单/不操作时时钟不动就不累计。
        if getattr(self, "clothing", None) is not None:
            try:
                res = self.clothing.tick(st)
                if res.get("reset"):
                    self._on_clothing_reset(res)
            except Exception:
                log_line("clothing tick error: " + traceback.format_exc())
        if self.mood_store is not None:
            try:
                self.mood_store.observe_state(st)
            except Exception:
                log_line("mood state error: " + traceback.format_exc())
        self._archive_forgotten(st)
        self._remember_turn(st)
        p = st["player"]
        self.loc_label.configure(text=st["area_name"])
        self.sub_label.configure(text=f"地图第 {st['map_level']} 层  ·  坐标 {p['x']},{p['y']}")
        self.turn_label.configure(text=f"回合 {st['turn']}")
        self.date_label.configure(text=f"{st['date']}  ·  {st['clock']}")
        self.hp.set(p["hp"], p["max_hp"])
        self.mp.set(p["mp"], p["max_mp"])
        self.sp.set(p["sp"], p["max_sp"])
        burden = round(100 * p["inventory_weight"] / p["carry_limit"]) if p.get("carry_limit") else 0
        self.meta_label.configure(
            text=(f"Lv {p['level']}   ·   经验 {p['exp']} / {p['exp_to_next']}   ·   "
                  f"金币 {p['gold']:,} gp   ·   白金币 {p['platinum']} pp   ·   "
                  f"速度 {p['speed']}   ·   负重约 {burden}%"))
        self._render_inventory(st)
        if self._last_turn is None:
            self.state_note.configure(text=f"内存已同步 · {st['read_at'][-8:]}")
        elif st["turn"] != self._last_turn:
            delta = st["turn"] - self._last_turn
            self.state_note.configure(text=f"↻ 回合已刷新（{delta:+d}） · {st['read_at'][-8:]}", fg=TEAL)
            if self._pulse_job:
                try:
                    self.root.after_cancel(self._pulse_job)
                except Exception:
                    pass
            self._pulse_job = self.root.after(1600, self._end_pulse)
        else:
            self.state_note.configure(text=f"内存已同步 · {st['read_at'][-8:]}", fg=DIM)
        shop = st.get("shop") or {}
        if shop.get("active") and shop.get("item_count"):
            # 只给一个不占布局的状态提示；详细的货名/价格由艾琳按上下文回答。
            self.state_note.configure(
                text=f"商店货架 {shop['item_count']} 种已读入 · {st['read_at'][-8:]}",
                fg=GOLD)
        self._last_turn = st["turn"]
        try:
            mw = getattr(self, "_map_win", None)
            if mw is not None and mw.winfo_exists():
                mw.update_state(st)
        except Exception:
            log_line("world map refresh error: " + traceback.format_exc())
        self._maybe_proactive()

    def _end_pulse(self):
        self._pulse_job = None
        if self.state:
            shop = self.state.get("shop") or {}
            if shop.get("active") and shop.get("item_count"):
                self.state_note.configure(
                    text=f"商店货架 {shop['item_count']} 种已读入 · {self.state['read_at'][-8:]}",
                    fg=GOLD)
            else:
                self.state_note.configure(text=f"内存已同步 · {self.state['read_at'][-8:]}", fg=DIM)

    def _apply_story(self, text, kind, at):
        label = {"dialog": "羊皮纸对话", "narration": "旁白"}.get(kind, "画面文字")
        self.story = text
        self.story_kind = kind
        self.story_text.configure(state="normal")
        self.story_text.delete("1.0", "end")
        self.story_text.insert("end", text)
        self.story_text.configure(state="disabled")
        self.story_meta.configure(text=f"{at}  ·  {label}", fg=TEAL)
        self._remember_turn_story(text)

    # -------------------------------------------------------------------- chat
    def _preset(self, q):
        if self.busy and not self._mobile_in_flight():
            return
        self.ask(q)

    def _ask_story(self):
        if not self.story:
            self.footer.configure(text="暂未识别到剧情或对白。等游戏出现文字后再点我。", fg=GOLD_SOFT)
            return
        self._preset("刚才读到的这段剧情或对白，你怎么看？")

    def _on_enter(self, _event=None):
        self._on_send()
        return "break"

    def _on_send(self):
        if self.busy and not self._mobile_in_flight():
            return
        q = self.entry.get().strip()
        if not q:
            if self._pending_shot_b64 is not None:
                self.footer.configure(text="截图已就绪。写下你想问的话，再点「发送」，就会带着这张图一起问艾琳。", fg=GOLD_SOFT)
                self.entry.focus_set()
            else:
                self.footer.configure(text="先写下想问的话，旅人。", fg=GOLD_SOFT)
            return
        if self.state is None:
            self.footer.configure(text="还没接入游戏数据。请先启动游戏并读档，等状态卡显示“已接入 · 实时”再问我。", fg=GOLD_SOFT)
            return
        self.entry.delete(0, "end")
        self.ask(q)

    def _ask_screenshot(self):
        """只抓一次当前游戏窗口并暂存；旅人自己写话、点发送时才附上。

        再点一次按钮（或切换模型、换档、断线）会取消这份暂存，绝不自动发送默认话术。
        """
        if self.busy:
            return
        if self._pending_shot_b64 is not None:
            self._pending_shot_b64 = None
            self._refresh_vision_gate()
            self.footer.configure(text="已取消待发送的截图。", fg=DIM)
            return
        if self.state is None:
            self.footer.configure(text="还没接入游戏数据。请先启动游戏并读档，等状态卡显示“已接入 · 实时”再问我。", fg=GOLD_SOFT)
            return
        p = self._vision_head_provider()
        if not (p and ai_config.provider_supports_vision(p)):
            self.footer.configure(text="当前队首模型没有标记「支持图片输入」，看图片按钮不可用。请到 ⚙ 设置里换视觉模型并勾选该模型的能力。", fg=GOLD_SOFT)
            return
        try:
            pid = engine.find_game_pid()
            hwnd = engine.find_game_window(pid) if pid else None
            img, rect = engine.grab_game_window(hwnd) if hwnd else (None, None)
            if img is None:
                self.footer.configure(text="现在抓不到游戏窗口，请确认游戏在运行、已读档并且窗口没有最小化。", fg=ROSE)
                return
            shot_path = RUNTIME / "last_screenshot.png"
            img.save(str(shot_path), "PNG")
            b64 = base64.b64encode(shot_path.read_bytes()).decode("ascii")
        except Exception as e:
            self.footer.configure(text="截图失败：" + str(e)[:120], fg=ROSE)
            return
        self._pending_shot_b64 = b64
        self._refresh_vision_gate()
        if self.entry.get().strip():
            self.footer.configure(text="已截好当前游戏画面。你写的话会带着这张图，点「发送」一起发出；不想附图再点一次按钮取消。", fg=GOLD_SOFT)
        else:
            self.footer.configure(text="已截好当前游戏画面。现在写下你想问的话，点「发送」时一起带上这张图；再点一次按钮可取消。", fg=GOLD_SOFT)
            self.entry.focus_set()

    # ---------------------------------------------------------------- 手机聊天
    def _mobile_in_flight(self):
        return self._mobile_job is not None

    def _mobile_card_state(self):
        srv = getattr(self, "mobile_chat", None)
        url = str(getattr(srv, "url", "") or "") if srv is not None else ""
        running = bool(srv is not None and url and getattr(srv, "_httpd", None) is not None)
        host = str(getattr(srv, "host", "") or "")
        loopback = bool(running and host in mobile_server.LOOPBACK_HOSTS)
        return srv, url, running, loopback

    def _refresh_mobile_card(self):
        fn = getattr(self, "_mobile_card_refresh", None)
        if fn is not None:
            try:
                fn()
            except Exception:
                pass

    def _open_mobile_card(self, event=None):
        """功能牌里的轻量管理卡：只看状态、复制/打开链接；不改配置。"""
        win = getattr(self, "_mobile_card_win", None)
        try:
            if win is not None and win.winfo_exists():
                self._refresh_mobile_card()
                win.deiconify()
                win.lift()
                win.focus_force()
                return
        except Exception:
            pass
        win = tk.Toplevel(self.root)
        self._mobile_card_win = win
        win.title("手机连接 · 军师")
        win.configure(bg=BG)
        win.resizable(False, False)
        win.transient(self.root)
        win.attributes("-topmost", True)
        pad = tk.Frame(win, bg=BG, padx=22, pady=18)
        pad.pack(fill="both", expand=True)
        tk.Label(pad, text="手机连接 · 局域网", font=(FONT_T, 13, "bold"), bg=BG, fg=GOLD,
                 anchor="w").pack(fill="x")
        status_lbl = tk.Label(pad, text="", font=(FONT, 10, "bold"), bg=BG, fg=TEXT, anchor="w")
        status_lbl.pack(fill="x", pady=(10, 2))
        note_lbl = tk.Label(pad, text="", font=(FONT, 9), bg=BG, fg=DIM, anchor="w", justify="left")
        note_lbl.pack(fill="x")
        tk.Label(pad, text="手机打开用的链接（含口令，别发给别人）：", font=(FONT, 9), bg=BG,
                 fg=GOLD_SOFT, anchor="w").pack(fill="x", pady=(12, 3))
        url_var = tk.StringVar(value="")
        url_entry = tk.Entry(pad, textvariable=url_var, font=(FONT, 9), bg=PANEL2, fg=TEXT,
                             readonlybackground=PANEL2, relief="flat", bd=0, width=60,
                             highlightthickness=1, highlightbackground=PANEL3, highlightcolor=GOLD)
        url_entry.pack(fill="x", ipady=5)
        msg_lbl = tk.Label(pad, text="", font=(FONT, 9), bg=BG, fg=TEAL, anchor="w")
        msg_lbl.pack(fill="x", pady=(8, 0))
        btns = tk.Frame(pad, bg=BG)
        btns.pack(fill="x", pady=(12, 0))

        def say(text, fg=TEAL):
            try:
                msg_lbl.configure(text=text, fg=fg)
            except Exception:
                pass

        def copy_link():
            _srv, url, running, _lb = self._mobile_card_state()
            if not running or not url:
                say("服务没在运行，没有可复制的链接。", ROSE)
                return
            try:
                win.clipboard_clear()
                win.clipboard_append(url)
                win.update_idletasks()
                say("已复制链接到剪贴板，可以直接粘贴到手机浏览器。", TEAL)
            except Exception as e:
                say("复制失败：" + str(e)[:60], ROSE)

        def open_link():
            _srv, url, running, _lb = self._mobile_card_state()
            if not running or not url:
                say("服务没在运行，打不开页面。", ROSE)
                return
            try:
                if not webbrowser.open(url):
                    raise RuntimeError("没有可用的浏览器")
                say("已在电脑的浏览器里打开（同一个链接也能在手机上用）。", TEAL)
            except Exception as e:
                say("打开失败：" + str(e)[:60], ROSE)

        def refresh():
            srv, url, running, loopback = self._mobile_card_state()
            if running:
                status_lbl.configure(text="● 运行中", fg=TEAL)
                if loopback:
                    note_lbl.configure(
                        text="现在只绑定了本机地址，同一 Wi-Fi 的手机还连不上；请检查 配置/手机聊天.json 里的 host 和 enabled。")
                else:
                    note_lbl.configure(
                        text="同一 Wi-Fi（同一局域网）下的手机，用浏览器打开下面的链接，输入口令后就能聊天和看图。")
            elif srv is not None and not bool(getattr(srv, "enabled", False)):
                status_lbl.configure(text="○ 未启动（配置里关掉了）", fg=ROSE)
                note_lbl.configure(text="在 配置/手机聊天.json 里把 enabled 改回 true，再重启军师即可。")
            else:
                status_lbl.configure(text="○ 未启动", fg=ROSE)
                note_lbl.configure(text="服务没有跑起来（可能是端口被占用，或还没启动），详情看 runtime/mobile_chat.log。")
            url_var.set(url if running else "")
            if not running:
                say("服务运行后这里会显示链接。", DIM)

        def close():
            if getattr(self, "_mobile_card_win", None) is win:
                self._mobile_card_win = None
            try:
                win.destroy()
            except Exception:
                pass

        def make_btn(text, command):
            return tk.Button(btns, text=text, command=command, bg=PANEL2, fg=TEXT,
                             activebackground=PANEL3, activeforeground=GOLD, relief="flat",
                             bd=0, padx=14, pady=4, font=(FONT, 9), cursor="hand2")

        make_btn("复制链接", copy_link).pack(side="left")
        make_btn("在电脑上打开", open_link).pack(side="left", padx=(8, 0))
        make_btn("刷新状态", refresh).pack(side="left", padx=(8, 0))
        make_btn("关闭", close).pack(side="right")
        self._mobile_card_refresh = refresh
        win.protocol("WM_DELETE_WINDOW", close)
        refresh()
        win.update_idletasks()
        w = max(win.winfo_reqwidth(), 640)
        h = win.winfo_reqheight()
        try:
            x = self.root.winfo_rootx() + (self.root.winfo_width() - w) // 2
            y = self.root.winfo_rooty() + (self.root.winfo_height() - h) // 2
        except Exception:
            x = y = 120
        win.geometry("%dx%d+%d+%d" % (w, h, max(0, x), max(0, y)))
        win.lift()

    def _pump_chat_queue(self):
        """空闲时派下一问：电脑的待答问题永远排在手机队列前面。"""
        if self.busy or self._closing or not getattr(self, "mobile_chat", None):
            return
        if self._deferred_desktop:
            item = self._deferred_desktop.popleft()
            # 用提问当时的画面上屏和文字，不偷偷换成此刻的另一张。
            self.ask(item.get("question") or "",
                     screenshot_b64=item.get("screenshot_b64"), origin="desktop")
            return
        job = self.mobile_chat.take_next_job()
        if job is None:
            return
        if self.state is None:
            self.mobile_chat.finish_job(job.get("id"), error="游戏还没接入（先在电脑上启动 ElonaPlus 并读档）。")
            return
        self._mobile_job = job
        question = job.get("text") or ""
        shot_b64 = None
        if job.get("image_file"):
            try:
                with open(job.get("image_file"), "rb") as f:
                    raw = f.read()
                shot_b64 = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
            except OSError:
                self._mobile_job = None
                self.mobile_chat.finish_job(job.get("id"), error="那张图片读取失败，请重新发一次。")
                return
        started = self.ask(question, screenshot_b64=shot_b64, origin="mobile")
        if not started:
            self._mobile_job = None
            self.mobile_chat.finish_job(job.get("id"), error="军师正在忙，请稍后再试。")

    def ask(self, question: str, screenshot_b64: str | None = None,
            proactive: bool = False, proactive_gap: int = 0, proactive_kind: str = "",
            origin: str = "desktop"):
        quiet = (origin == "mobile")
        if self.busy:
            if origin == "desktop" and not proactive and self._mobile_job is not None:
                # 问答很短的窗口：手机问题还在答时，电脑这边的话先记下来，答完手机马上轮到电脑。
                deferred = (question or "").strip()
                if deferred:
                    self._deferred_desktop.append({"question": deferred,
                                                   "screenshot_b64": screenshot_b64})
                    self.footer.configure(text="手机那边的问题还在回答，你的问题已经排在最前面。", fg=GOLD_SOFT)
            return False
        q = (question or "").strip()
        if not q:
            return False
        # 没有实时状态时宁可不说，也不能让模型凭空编背包、HP 和位置。
        if self.state is None:
            if not quiet:
                self.footer.configure(text="还没接入游戏数据。请先启动游戏并读档，等状态卡显示“已接入 · 实时”再问我。", fg=GOLD_SOFT)
            return False
        if not proactive and not quiet:
            # 先截图、后写话：只有真正由旅人提交的提问才消费暂存截图。
            if screenshot_b64 is None and self._pending_shot_b64 is not None:
                screenshot_b64 = self._pending_shot_b64
            if self._pending_shot_b64 is not None:
                self._pending_shot_b64 = None
                self._refresh_vision_gate()
        self.busy = True
        if not quiet:
            self._stop_voice_playback()
            self.send_btn.configure(state="disabled", bg="#56657e")
            for b in self.quick_btns:
                b.configure(state="disabled")
        if quiet:
            self._append_user(q, via="手机")
        elif not proactive:
            self._arm_proactive_after_reply()
            self._append_user(q)
        image_used = bool(screenshot_b64)
        if proactive:
            self.footer.configure(
                text="艾琳感受到了你的触碰，正想着怎么回应…" if proactive_kind == "interaction"
                else "艾琳见你安静地走了一段路，正想着怎么先开口…", fg=GOLD_SOFT)
        elif not quiet:
            self.footer.configure(
                text="艾琳正在看当前游戏画面并翻书，稍等…" if image_used else "艾琳正在翻书、看天色，稍等…",
                fg=GOLD_SOFT)
        previous_history = list(self.history[-40:])
        if not proactive:
            # 主动搭话的“指令”不是旅人说的话，不能塞进对话历史；她真开口后只把回答记入历史。
            self.history.append({"role": "user", "content": q})
            # 连续对话计数：超过 N 轮没有衣物事件就按“话题中断”回退临时穿脱。
            if getattr(self, "clothing", None) is not None:
                try:
                    res = self.clothing.note_round(self.state)
                    if res.get("reset"):
                        self._on_clothing_reset(res)
                except Exception:
                    log_line("clothing round error: " + traceback.format_exc())
        st = self.state
        story = self.story
        cfg = copy.deepcopy(self.config)
        # 日语语音模式：同一回复要先写中文正文，再写隐藏的 [[JA]] 日语朗读稿
        # （还可能带表演标记）。实测 1500 token 的上限会在正文中途截断，模型
        # 来不及写 [[JA]]，于是只剩文字没有声音。只放大本次请求的副本，不改存档配置。
        if ai_config.language_settings(cfg).get("reply_language") == "ja":
            for _p in cfg.get("providers", []) or []:
                if not isinstance(_p, dict):
                    continue
                try:
                    _mt = int(_p.get("max_tokens") or 0)
                except (TypeError, ValueError):
                    _mt = 0
                _p["max_tokens"] = max(_mt, 4096)
        memory_text = ""
        memory_ids = []
        personality_used = False
        mood_used = False
        try:
            mem_cfg = memory_agent.settings(cfg)
            if mem_cfg.get("enabled") and self.memory_store is not None:
                self._archive_forgotten(st)
                recall_q = q
                if proactive:
                    # 不拿“主动搭话”的内部指令去检索；用所在地点 + 当前画面文字找相关旧事。
                    recall_q = " ".join(x for x in (
                        str(st.get("area_name") or "").strip(),
                        str(story or "").strip()[:120]) if x).strip()
                retrieval = memory_agent.retrieval_policy(cfg)
                recalled, sem_info = memory_semantic.recall(
                    self.memory_store, recall_q, st,
                    limit=int(mem_cfg.get("max_inject", 5)),
                    max_chars=int(mem_cfg.get("max_chars", 1000)),
                    update_hits=not proactive, mention_ok=not proactive,
                    enabled=bool(retrieval.get("use_semantic")),
                    embed_model=str(mem_cfg.get("embed_model") or "bge-m3:latest"),
                    min_sim=float(mem_cfg.get("semantic_min_sim", 0.46)),
                    timeout=float(mem_cfg.get("semantic_timeout", 45.0)))
                if sem_info.get("error"):
                    log_line("semantic recall fallback: " + str(sem_info.get("error"))[:200])
                memory_text = self.memory_store.format_for_prompt(recalled)
                memory_ids = [m.get("id") for m in recalled if m.get("id")]
            if (mem_cfg.get("enabled") and mem_cfg.get("personality_enabled", True)
                    and self.personality_store is not None and self.memory_store is not None):
                # 已遗忘的记忆不参与性格倾向，否则它会通过语气继续影响对话。
                alive_memories = memory_store.ai_visible_memories(
                    self.memory_store.all_memories(), st)
                prof = self.personality_store.profile(alive_memories)
                ptext = personality.format_prompt(prof, anchors=self.personality_store.anchors())
                if ptext:
                    memory_text = (memory_text + "\n\n" + ptext).strip()
                    personality_used = True
            if mem_cfg.get("enabled") and self.mood_store is not None:
                mtext = self.mood_store.format_prompt()
                if mtext:
                    memory_text = (memory_text + "\n\n" + mtext).strip()
                    mood_used = True
        except Exception:
            log_line("memory recall error: " + traceback.format_exc())
            memory_text, memory_ids = "", []
            personality_used = False
            mood_used = False
        _lang_cfg = ai_config.language_settings(cfg)
        self._pending_exchange = {"question": q, "state": st, "story": story,
                                  "slot": self.active_slot, "personality_used": personality_used,
                                  "mood_used": mood_used,
                                  "origin": origin,
                                  "image_used": image_used, "proactive": bool(proactive),
                                  "proactive_kind": str(proactive_kind or ("proactive" if proactive else "")),
                                  "reply_language": _lang_cfg.get("reply_language", "zh"),
                                  "proactive_gap": int(proactive_gap or 0),
                                  "proactive_stage": int(self._proactive_stage),
                                  "l2d_epoch": self.l2d.action_epoch()}
        if not proactive:
            self._last_question = q
        threading.Thread(target=self._ask_worker,
                         args=(q, previous_history, st, story, cfg, memory_text, memory_ids,
                               screenshot_b64, quiet),
                         daemon=True).start()
        return True

    def _ask_worker(self, q, previous_history, st, story, cfg, memory_text="", memory_ids=None,
                    screenshot_b64=None, quiet=False):
        try:
            live2d_prompt = ""
            map_prompt = ""
            clothing_prompt = ""
            if not quiet:
                # 手机问的不带桌宠表演、地图、换装这些桌面专属指令，省得模型写了又被丢掉。
                try:
                    live2d_prompt = self.l2d.prompt_for_ai()
                except Exception:
                    log_line("live2d prompt error: " + traceback.format_exc())
                try:
                    # 设置里关掉「地图跳转」后，本次请求不再附带地图资料与标记用法。
                    map_prompt = map_prompt_for_request(st, cfg)
                except Exception:
                    log_line("world map prompt error: " + traceback.format_exc())
                try:
                    clothing_prompt = self._clothing_prompt_for_ai()
                except Exception:
                    log_line("clothing prompt error: " + traceback.format_exc())
            msgs = engine.build_messages(st, story, q, history=previous_history, config=cfg,
                                         memory_text=memory_text, live2d_prompt=live2d_prompt,
                                         map_prompt=map_prompt, clothing_prompt=clothing_prompt)
            res = (ai_backend.ask(msgs, cfg, images=[screenshot_b64]) if screenshot_b64
                   else ai_backend.ask(msgs, cfg))
            res["memory_used"] = len(memory_ids or [])
            res["memory_ids"] = list(memory_ids or [])
            res["memory_chars"] = len(memory_text or "")
            res["image_used"] = bool(screenshot_b64)
            self.ui_q.put(("answer", res))
        except Exception as e:
            self.ui_q.put(("error", str(e)))

    def _busy_done(self):
        self.busy = False
        self.send_btn.configure(state="normal", bg=GOLD)
        for b in self.quick_btns:
            b.configure(state="normal")
        self._refresh_vision_gate()

    def _on_answer(self, res):
        pending = self._pending_exchange or {}
        if pending.get("origin") == "mobile":
            self._on_mobile_answer(res, pending)
            return
        self._busy_done()
        # 新回答到来时，上一条还没播完的逐句小演出立即作废（不止靠语音序号过滤）。
        reset_show = getattr(self, "_reset_voice_show", None)
        if callable(reset_show):
            reset_show()
        pending = self._pending_exchange or {}
        # 后台指令只可能出现在 AI 原始回复的末尾。先解析/清洗，再让正文进入
        # 任何可见或持久的位置：聊天、self.history、last_answer.json 和记忆。
        raw_answer = res.get("answer")
        if not isinstance(raw_answer, str):
            raw_answer = "" if raw_answer is None else str(raw_answer)
        clean_answer, performance, map_command, cloth_events = parse_answer_directives(
            raw_answer, pending.get("state"), self.l2d)
        # 标记已从正文清理。这里只决定要不要真的弹地图：设置关闭、主动搭话、
        # 或旅人本轮原话并没有明确问路/要求看地图时，一律不自动打开（手动点「地图」照常）。
        if map_command is not None:
            map_gate_reason = ""
            try:
                map_gate_reason = map_jump_skip_reason(
                    pending.get("question") or "", map_command,
                    getattr(self, "config", None),
                    proactive=bool(pending.get("proactive")))
            except Exception:
                map_gate_reason = "校验异常"
                log_line("world map gate error: " + traceback.format_exc())
            if map_gate_reason:
                try:
                    log_line("world map auto-open skipped: %s (destination=%r)" % (
                        map_gate_reason, map_command.get("destination")))
                except Exception:
                    pass
                map_command = None
        # 衣物事件在这里落库：被拒的（例如“已经脱下来了”）不算状态变化，只在日志里留痕。
        cloth_apply = getattr(self, "_apply_clothing_events", None)
        if cloth_apply is not None:
            try:
                cloth_apply(cloth_events, pending.get("state"))
            except Exception:
                log_line("clothing apply dispatch error: " + traceback.format_exc())
        res = dict(res)
        reply_lang = pending.get("reply_language") or ai_config.language_settings(
            getattr(self, "config", None) or {}).get("reply_language", "zh")
        ans = clean_answer.strip()
        voice_text = ""
        if reply_lang == "ja":
            # 聊天区只显示中文回复；[[JA]] 后的日语朗读稿仅交给桌宠朗读，绝不显示。
            display_text, voice_text = language_reply.split_spoken(clean_answer)
            if display_text:
                ans = display_text
        if pending.get("proactive_kind") == "interaction":
            # 触碰回应和主动搭话拆开：只受这里的字数上限约束，不受主动搭话开关影响。
            try:
                _limit = int(ai_config.interaction_settings(self.config).get("max_chars", 30))
            except (TypeError, ValueError):
                _limit = 30
            ans = engine.clip_interaction_reply(ans, _limit)
            if voice_text:
                voice_text = engine.clip_interaction_reply(voice_text, _limit)
            res["interaction_max_chars"] = _limit
        res["answer"] = ans
        res["reply_language"] = reply_lang
        res["voice_text"] = voice_text
        if pending.get("proactive") and (not ans or engine.is_proactive_pass(ans)):
            # 她选择不开口：不写进聊天、历史或长期记忆；但仍算一次模型调用。
            self._pending_exchange = None
            try:
                tok_total = int(res.get("total_tokens") or 0)
            except (TypeError, ValueError):
                tok_total = 0
            self._session_calls += 1
            self._session_tokens += tok_total
            if pending.get("slot") == self.active_slot and pending.get("proactive_kind") != "interaction":
                self._proactive_after_attempt(pending)
            log_line(f"proactive pass ({'empty' if not ans else 'SILENCE'}, {tok_total} tokens)")
            self.footer.configure(
                text="艾琳想了想，决定先不打扰你。" if ans else "艾琳刚才想开口，但没想好说什么，先安静陪着你。",
                fg=DIM)
            return
        if not ans:
            self._on_answer_error("本地模型返回了空回答。")
            return
        self._pending_exchange = None
        tps = res.get("tokens_per_sec")
        label = res.get("provider_label", "本地")
        is_proactive = bool(pending.get("proactive"))
        attempts = res.get("attempts") or []
        failed = [a for a in attempts if not a.get("ok")]
        if failed:
            shown = []
            for a in failed[:2]:
                reason = a.get("error_label") or ai_backend.error_kind_label(a.get("error_kind"))
                shown.append(f"{a.get('name') or a.get('id')}（{reason}）")
            if len(failed) > 2:
                shown.append(f"另 {len(failed) - 2} 条")
            meta = "已自动切换：" + "、".join(shown) + f" → {res.get('provider', '')} · {res.get('model', '')}"
        else:
            meta = f"{res.get('provider', '')} · {res.get('model', '')}"
        if tps:
            meta += f" · {res.get('seconds', 0):.1f}s · {tps} tok/s"
        try:
            tok_total = int(res.get("total_tokens") or 0)
        except (TypeError, ValueError):
            tok_total = 0
        if tok_total:
            meta += f" · {tok_total:,} tokens"
        self._session_calls += 1
        self._session_tokens += tok_total
        if res.get("memory_used"):
            meta += f" · 回忆 {int(res.get('memory_used', 0))} 条记忆"
        if pending.get("personality_used"):
            meta += " · 性格表已生效"
        if pending.get("mood_used"):
            meta += " · 短期心情"
        if pending.get("image_used"):
            meta += " · 已附游戏画面截图"
        if is_proactive:
            if pending.get("proactive_kind") == "interaction":
                meta = "桌宠互动 · " + meta
            else:
                meta = f"主动搭话（沉默 {int(pending.get('proactive_gap') or 0)} 回合） · " + meta
        self._append_ai(ans, meta=meta)
        if map_command is not None:
            try:
                self.root.after(
                    0, lambda cmd=map_command, st=pending.get("state"):
                    self._open_world_map(cmd, st))
            except Exception:
                log_line("world map schedule error: " + traceback.format_exc())
        # 桌宠气泡与日语语音各管各的：气泡可以单独冒（含普通中文模式、关声音），
        # 语音也可以单独念（不冒泡）。两者都开时仍沿用原来的逐句同步小演出。
        _voice_on = False
        _bubble_on = True
        try:
            _vcfg = ai_config.voice_settings(self.config)
            _voice_on = bool(_vcfg.get("enabled"))
            _bubble_on = bool(_vcfg.get("bubble_enabled", True))
        except Exception:
            log_line("voice/bubble settings read error: " + traceback.format_exc())
        voice_active = (reply_lang == "ja" and _voice_on and bool(voice_text.strip()))
        show_plan = None
        try:
            _pet_connected = self.pet_speech.available() and self.l2d.is_connected()
            if _pet_connected and (voice_active or _bubble_on):
                if voice_text.strip():
                    show_plan = speech_show.make_show_plan(ans, voice_text, performance)
                if show_plan is None and _bubble_on and not voice_active:
                    # 没有日语朗读稿（或语音关闭）时，只按中文句子排气泡表演。
                    show_plan = speech_show.make_bubble_plan(ans, performance)
        except Exception:
            log_line("voice show plan error: " + traceback.format_exc())
            show_plan = None
        # 独立桌宠由 AI 的表演标记驱动；静态 PNG 仍是默认和降级路径。
        perf_epoch = pending.get("l2d_epoch")
        superseded = (perf_epoch is not None and perf_epoch != self.l2d.action_epoch())
        if show_plan is not None and superseded:
            show_plan = None
        if show_plan is None:
            scheduled = 0
            try:
                if not superseded:
                    scheduled = self.l2d.submit_ai_performance(performance, epoch=perf_epoch)
            except Exception:
                log_line("live2d submit error: " + traceback.format_exc())
            if not superseded and scheduled == 0:
                # 桌宠刚启动/正在重连时 submit 会返回 0；先留最新一次表演，连上后补发。
                try:
                    self._queue_l2d_performance(performance, epoch=perf_epoch)
                except Exception:
                    log_line("live2d queue error: " + traceback.format_exc())
            if not superseded:
                try:
                    if scheduled:
                        # 已交给桌宠。即使另一个动作稍后失败，也不重复切静态图。
                        pass
                    elif performance.expression is not None or performance.motion is not None:
                        # 有合法名字但桌宠不可用/能力已变化：只按显示名找同名静态图。
                        self._apply_l2d_static_fallback((performance.expression, performance.motion))
                    else:
                        _emotion_text = ans
                        self._set_emotion(self._emotion_from_reply(_emotion_text))
                except Exception:
                    log_line("emotion switch error: " + traceback.format_exc())
        self.history.append({"role": "assistant", "content": ans})
        if len(self.history) > 40:
            self.history = self.history[-40:]
        _footer_text = (f"已回答 · {res.get('seconds', 0):.1f} 秒 · {tps or '—'} tok/s · "
                        f"{tok_total:,} tokens（本次累计 {self._session_tokens:,}） · "
                        f"{res.get('provider', '')} / {res.get('model', '')} · 只读")
        self._voice_answer_footer = _footer_text
        self.footer.configure(text=_footer_text, fg=DIM)
        try:
            if voice_active:
                if show_plan is not None:
                    if not self._start_voice_show(show_plan, perf_epoch):
                        log_line("voice show unavailable; falling back to full reply")
                if show_plan is None or self._voice_show is None:
                    self._voice_display_text = voice_tts.clean_for_speech(ans)[:600]
                    _vseq = self.voice.speak(voice_text)
                    if _vseq is not None:
                        self._voice_seq = _vseq
            elif reply_lang == "ja" and _voice_on and not voice_text.strip():
                log_line("voice skipped: reply has no [[JA]] reading script")
            if not voice_active and _bubble_on:
                _bubble_started = False
                if show_plan is not None:
                    _bubble_started = self._start_bubble_show(show_plan, perf_epoch)
                if not _bubble_started:
                    self._send_single_bubble(ans)
        except Exception:
            log_line("voice speak error: " + traceback.format_exc())
        try:
            with open(RUNTIME / "last_answer.json", "w", encoding="utf-8") as f:
                import json
                json.dump(res, f, ensure_ascii=False, indent=1)
        except OSError:
            pass
        # 如果答案回来之前已经读了另一个档，不能把上一档的对话写进新角色的记忆。
        if pending.get("slot") == self.active_slot:
            if is_proactive:
                if pending.get("proactive_kind") != "interaction":
                    self._proactive_after_attempt(pending)
            else:
                # 记忆/心情只使用聊天区显示的中文正文；隐藏的日语朗读稿不进入长期记忆。
                self._record_memory_turn(pending.get("question") or self._last_question, ans,
                                         pending.get("state"), pending.get("story", ""))
                if getattr(self, "mood_store", None) is not None:
                    try:
                        self.mood_store.observe_turn(
                            pending.get("question") or self._last_question, ans)
                    except Exception:
                        log_line("mood turn error: " + traceback.format_exc())
                self._arm_proactive_after_reply()

    def _reset_voice_show(self):
        """让当前逐句演出失效并取消下一句的定时器（不碰音频/网络）。"""
        self._voice_show = None
        self._voice_show_token = getattr(self, "_voice_show_token", 0) + 1
        timer = getattr(self, "_voice_show_timer", None)
        self._voice_show_timer = None
        if timer is not None:
            try:
                self.root.after_cancel(timer)
            except Exception:
                pass

    def _start_voice_show(self, beats, epoch=None):
        """启动逐句演出；返回 True 表示第一句已被语音合成器受理。"""
        self._reset_voice_show()
        show = {"token": self._voice_show_token, "beats": tuple(beats),
                "index": -1, "epoch": epoch, "seq": None}
        self._voice_show = show
        return self._advance_voice_show(show["token"])

    def _advance_voice_show(self, token):
        """开始当前计划的下一句：先换表情/动作，再把这一句日语交给 TTS。"""
        self._voice_show_timer = None
        show = getattr(self, "_voice_show", None)
        if not show or show.get("token") != token:
            return False
        try:
            _voice = ai_config.voice_settings(self.config)
            _lang = ai_config.language_settings(self.config)
            if not _voice.get("enabled") or _lang.get("reply_language") != "ja":
                self._reset_voice_show()
                return False
        except Exception:
            log_line("voice show settings error: " + traceback.format_exc())
            self._reset_voice_show()
            return False
        idx = show.get("index", -1) + 1
        beats = show["beats"]
        if idx >= len(beats):
            self._voice_show = None
            self._voice_show_token = token + 1
            return False
        show["index"] = idx
        beat = beats[idx]
        try:
            self.l2d.submit_ai_performance(
                live2d_director.ParsedPerformance(
                    text="", expression=beat.expression, motion=beat.motion),
                epoch=show.get("epoch"))
        except Exception:
            log_line("voice show l2d error: " + traceback.format_exc())
        bubble = voice_tts.clean_for_speech(beat.zh)[:600] or str(beat.zh)[:600]
        self._voice_display_text = bubble
        try:
            seq = self.voice.speak(beat.ja)
        except Exception:
            log_line("voice show speak error: " + traceback.format_exc())
            seq = None
        if seq is None:
            log_line("voice show: segment %d was not accepted by TTS" % (idx + 1))
            self._reset_voice_show()
            return False
        self._voice_seq = seq
        show["seq"] = seq
        return True

    def _schedule_next_voice_show(self, duration_s):
        """这一句开始读后，按音频时长约好下一句；序号变了就自动失约作废。"""
        show = getattr(self, "_voice_show", None)
        if not show or show.get("seq") != self._voice_seq:
            return
        try:
            duration = float(duration_s)
        except (TypeError, ValueError):
            duration = 0.0
        if duration != duration or duration < 0:
            duration = 0.0
        delay_ms = int(max(0.35, duration + 0.25) * 1000)
        token = show["token"]

        def fire(t=token):
            self._voice_show_timer = None
            self._advance_voice_show(t)

        self._voice_show_timer = self.root.after(delay_ms, fire)

    def _reset_bubble_show(self):
        """取消“只显示气泡、不朗读”的逐句计划和下一句计时器。"""
        self._bubble_show = None
        self._bubble_show_token = getattr(self, "_bubble_show_token", 0) + 1
        timer = getattr(self, "_bubble_show_timer", None)
        self._bubble_show_timer = None
        if timer is not None:
            try:
                self.root.after_cancel(timer)
            except Exception:
                pass

    def _send_single_bubble(self, text):
        """没有逐句计划时的保底：把整条中文回复作为一个安静的桌宠气泡。"""
        try:
            bubble = voice_tts.clean_for_speech(text)[:600] or str(text)[:600]
            if not bubble.strip():
                return False
            self._bubble_seq = getattr(self, "_bubble_seq", 0) + 1
            sent = self.pet_speech.bubble(self._bubble_seq, bubble)
            if sent:
                log_line("bubble show: single bubble sent")
            else:
                log_line("bubble show unavailable: pet bridge not ready")
            return bool(sent)
        except Exception:
            log_line("bubble show error: " + traceback.format_exc())
            return False

    def _start_bubble_show(self, beats, epoch=None):
        """启动只显示气泡（无朗读）的逐句计划。"""
        self._reset_bubble_show()
        show = {"token": self._bubble_show_token, "beats": tuple(beats),
                "index": -1, "epoch": epoch}
        self._bubble_show = show
        return self._advance_bubble_show(show["token"])

    def _advance_bubble_show(self, token):
        """显示计划中的下一句：换表情/动作，请桌宠冒泡，按阅读时间排下句。"""
        self._bubble_show_timer = None
        show = getattr(self, "_bubble_show", None)
        if not show or show.get("token") != token:
            return False
        try:
            if not ai_config.voice_settings(self.config).get("bubble_enabled", True):
                self._reset_bubble_show()
                return False
        except Exception:
            log_line("bubble show settings error: " + traceback.format_exc())
            self._reset_bubble_show()
            return False
        idx = show.get("index", -1) + 1
        beats = show["beats"]
        if idx >= len(beats):
            self._bubble_show = None
            self._bubble_show_token = token + 1
            return False
        show["index"] = idx
        beat = beats[idx]
        try:
            self.l2d.submit_ai_performance(
                live2d_director.ParsedPerformance(
                    text="", expression=beat.expression, motion=beat.motion),
                epoch=show.get("epoch"))
        except Exception:
            log_line("bubble show l2d error: " + traceback.format_exc())
        bubble = voice_tts.clean_for_speech(beat.zh)[:600] or str(beat.zh)[:600]
        try:
            self._bubble_seq = getattr(self, "_bubble_seq", 0) + 1
            sent = self.pet_speech.bubble(self._bubble_seq, bubble)
        except Exception:
            log_line("bubble show send error: " + traceback.format_exc())
            sent = False
        if not sent:
            log_line("bubble show: segment %d was not accepted" % (idx + 1))
            self._reset_bubble_show()
            return False
        show["seq"] = self._bubble_seq
        # 与桌宠的无声气泡时长用同一个估算，保证最后一句也能完整看完。
        delay_ms = max(2200, min(14000, int(round(1400 + len(bubble) * 150))))
        current_token = show["token"]

        def fire(t=current_token):
            self._bubble_show_timer = None
            self._advance_bubble_show(t)

        self._bubble_show_timer = self.root.after(delay_ms, fire)
        return True

    def _on_mobile_answer(self, res, pending):
        """手机问的安静回答：只进对话、历史与记忆；不弹地图、不换装、不摆桌宠、不语音。"""
        self._busy_done()
        job = self._mobile_job
        self._mobile_job = None
        self._pending_exchange = None
        raw_answer = res.get("answer")
        if not isinstance(raw_answer, str):
            raw_answer = "" if raw_answer is None else str(raw_answer)
        # 只用来把指令从正文里清掉；地图、换装指令一律丢弃，不落到游戏或桌宠上。
        clean_answer, _performance, _map_command, _cloth_events = parse_answer_directives(
            raw_answer, pending.get("state"), getattr(self, "l2d", None))
        ans = clean_answer.strip()
        if (pending.get("reply_language") or "zh") == "ja":
            display_text, _voice_text = language_reply.split_spoken(clean_answer)
            if display_text.strip():
                ans = display_text.strip()
        if not ans:
            message = "本地模型返回了空回答。"
            self._append_error(message)
            self.footer.configure(text="模型回答失败：" + message, fg=ROSE)
            if self.mobile_chat is not None and job is not None:
                self.mobile_chat.finish_job(job.get("id"), error=message)
            return
        try:
            tok_total = int(res.get("total_tokens") or 0)
        except (TypeError, ValueError):
            tok_total = 0
        self._session_calls += 1
        self._session_tokens += tok_total
        tps = res.get("tokens_per_sec")
        meta = "手机 · " + f"{res.get('provider', '')} · {res.get('model', '')}"
        if tps:
            try:
                meta += f" · {res.get('seconds', 0):.1f}s · {tps} tok/s"
            except (TypeError, ValueError):
                pass
        if res.get("memory_used"):
            try:
                meta += f" · 回忆 {int(res.get('memory_used', 0))} 条记忆"
            except (TypeError, ValueError):
                pass
        if pending.get("image_used"):
            meta += " · 看图"
        self._append_ai(ans, meta=meta)
        self.history.append({"role": "assistant", "content": ans})
        if len(self.history) > 40:
            self.history = self.history[-40:]
        try:
            self.footer.configure(text=f"已回答手机上的问题 · {res.get('provider', '')} / {res.get('model', '')} · 只读", fg=DIM)
        except Exception:
            pass
        try:
            with open(RUNTIME / "last_answer.json", "w", encoding="utf-8") as f:
                json.dump(res, f, ensure_ascii=False, indent=1)
        except OSError:
            pass
        # 答案回来前若已切了档，就不把上一档的对话写进新角色的记忆；手机端照样给这条回答。
        if pending.get("slot") == self.active_slot:
            try:
                self._record_memory_turn(pending.get("question") or "", ans,
                                         pending.get("state"), pending.get("story", ""))
                if getattr(self, "mood_store", None) is not None:
                    try:
                        self.mood_store.observe_turn(pending.get("question") or "", ans)
                    except Exception:
                        log_line("mood turn error: " + traceback.format_exc())
            except Exception:
                log_line("mobile memory record error: " + traceback.format_exc())
        if self.mobile_chat is not None and job is not None:
            self.mobile_chat.finish_job(job.get("id"), text=ans, meta=meta)

    def _on_answer_error(self, message):
        pending = self._pending_exchange or {}
        if pending.get("origin") == "mobile":
            self._pending_exchange = None
            self._busy_done()
            job = self._mobile_job
            self._mobile_job = None
            if self.mobile_chat is not None and job is not None:
                self.mobile_chat.finish_job(job.get("id"), error=str(message)[:300])
            log_line("mobile ask error: " + str(message)[:300])
            return
        self._pending_exchange = None
        self._busy_done()
        if pending.get("proactive"):
            if pending.get("slot") == self.active_slot and pending.get("proactive_kind") != "interaction":
                self._proactive_after_attempt(pending)
            log_line("proactive ask error: " + str(message)[:300])
            self.footer.configure(text="艾琳刚才想主动开口，但模型没能应答，已先安静下来。", fg=ROSE)
            return
        if pending.get("slot") == self.active_slot:
            self._arm_proactive_after_reply()
        self._append_error(message[:220])
        self.footer.configure(text="模型回答失败：" + message[:120], fg=ROSE)

    def _stop_local_voice(self):
        """只停本机播放（电脑音响/蓝牙耳机），不打断桌宠那条通道。"""
        try:
            self.voice_output.stop()
        except Exception:
            log_line("voice output stop error: " + traceback.format_exc())
        try:
            if winsound is not None:
                winsound.PlaySound(None, 0)
        except Exception:
            pass

    def _stop_voice_playback(self):
        reset_show = getattr(self, "_reset_voice_show", None)
        if callable(reset_show):
            reset_show()
        self._stop_local_voice()
        bridge = getattr(self, "pet_speech", None)
        if bridge is not None:
            try:
                bridge.stop()
            except Exception:
                log_line("pet speech stop error: " + traceback.format_exc())
        self._pet_speech_pending = None

    def _play_voice_locally(self, ev, base):
        """桌宠未启用、回执失败或超时时的本地播放：按设置选电脑音响或蓝牙耳机。"""
        wav = ev.get("wav")
        if not wav or not Path(wav).is_file():
            self.footer.configure(text=base + " · 语音没播出来（仍可看文字）", fg=ROSE)
            return
        mode = ai_config.voice_settings(self.config).get("output", "speakers")
        meta = {"seq": ev.get("seq"), "base": base, "audio_s": ev.get("audio_s"),
                "cached": bool(ev.get("cached"))}
        try:
            target = self.voice_output.play(wav, mode, meta)
        except Exception:
            log_line("voice output start error: " + traceback.format_exc())
            target = {"ok": False, "note": "播放器没能启动"}
        if not target.get("ok"):
            self.footer.configure(
                text=base + " · 语音没播出来：" + str(target.get("note") or "找不到播放设备")[:100],
                fg=ROSE)
            return
        used = "蓝牙耳机" if target.get("actual") == "bluetooth" else "电脑音响"
        audio_s = ev.get("audio_s")
        suffix = f"（音频 {float(audio_s):.1f} 秒）" if audio_s else ""
        if ev.get("cached"):
            suffix += " · 缓存"
        note = str(target.get("note") or "")
        text = base + f" · 语音：正在用{used}播放" + suffix
        if note:
            text += "（" + note + "）"
        self.footer.configure(text=text, fg=GOLD_SOFT if note else DIM)

    def _on_voice_output_event(self, ev):
        """本地播放结束回执：蓝牙掉线时这里会给出已自动改用电脑音响的结果。"""
        if not isinstance(ev, dict):
            return
        seq = ev.get("seq")
        if seq is not None and seq != self._voice_seq:
            return
        try:
            _lang = ai_config.language_settings(self.config)
            _voice = ai_config.voice_settings(self.config)
            if not _voice.get("enabled") or _lang.get("reply_language") != "ja":
                return
            base = ev.get("base") or getattr(self, "_voice_answer_footer", "") or self.footer.cget("text")
            if ev.get("type") == "played":
                used = "蓝牙耳机" if ev.get("used") == "bluetooth" else "电脑音响"
                suffix = f"（音频 {float(ev['audio_s']):.1f} 秒）" if ev.get("audio_s") else ""
                if ev.get("cached"):
                    suffix += " · 缓存"
                note = str(ev.get("note") or "")
                text = base + f" · 语音已通过{used}播放" + suffix
                if note:
                    text += "（" + note + "）"
                self.footer.configure(text=text, fg=GOLD_SOFT if note else DIM)
            elif ev.get("type") == "failed":
                msg = str(ev.get("message") or "未知播放错误").replace("\n", " ")[:140]
                self.footer.configure(text=base + " · 语音没播出来：" + msg, fg=ROSE)
        except Exception:
            log_line("voice output event error: " + traceback.format_exc())

    def _on_pet_speech_event(self, ev):
        """桌宠收到朗读请求（或失败）的回执；失败回退到本机播放。"""
        if not isinstance(ev, dict) or ev.get("type") != "result":
            return
        pending = getattr(self, "_pet_speech_pending", None)
        if not isinstance(pending, dict) or pending.get("seq") != ev.get("seq"):
            return
        self._pet_speech_pending = None
        if ev.get("seq") != self._voice_seq:
            return
        try:
            _lang = ai_config.language_settings(self.config)
            _voice = ai_config.voice_settings(self.config)
            if not _voice.get("enabled") or _lang.get("reply_language") != "ja":
                return
            base = pending.get("base") or getattr(self, "_voice_answer_footer", "") or self.footer.cget("text")
            if ev.get("ok"):
                duration = ev.get("duration_s")
                suffix = ""
                if isinstance(duration, (int, float)) and not isinstance(duration, bool) and duration > 0:
                    suffix = f"（音频 {float(duration):.1f} 秒）"
                self.footer.configure(text=base + " · 语音：桌宠正在朗读" + suffix, fg=DIM)
                self._schedule_next_voice_show(duration)
            else:
                err = ev.get("error") if isinstance(ev.get("error"), dict) else {}
                code = str(err.get("code") or "speech_failed")
                log_line("pet speech unavailable, falling back locally: " + code)
                pending_ev = pending.get("ev") or {}
                self._play_voice_locally(pending_ev, base)
                if getattr(self, "_voice_show", None) is not None:
                    self._schedule_next_voice_show(pending_ev.get("audio_s"))
        except Exception:
            log_line("pet speech event error: " + traceback.format_exc())

    def _on_voice_event(self, ev):
        """子进程语音事件回主线程：只显示状态并播放最新一条回答的音频。"""
        if not isinstance(ev, dict):
            return
        seq = ev.get("seq")
        if seq is not None and seq != self._voice_seq:
            return
        typ = ev.get("type")
        base = getattr(self, "_voice_answer_footer", "") or self.footer.cget("text")
        try:
            if typ == "stage":
                stage = ev.get("stage")
                if stage == "loading":
                    note = "语音：正在加载本地日语声线（首次可能要等一两分钟）…"
                elif stage == "queued":
                    note = "语音：已排队，正在准备本地声线并合成…"
                elif stage == "synthesizing":
                    note = "语音：本地模型正在合成这一句…"
                else:
                    note = "语音：正在准备…"
                self.footer.configure(text=base + " · " + note, fg=GOLD_SOFT)
            elif typ == "ready":
                load_s = ev.get("load_s")
                if isinstance(load_s, (int, float)):
                    note = f"语音：模型已加载（{load_s:.1f} 秒），正在合成这一句…"
                else:
                    note = "语音：模型已加载，正在合成这一句…"
                self.footer.configure(text=base + " · " + note, fg=GOLD_SOFT)
            elif typ == "audio":
                _lang = ai_config.language_settings(self.config)
                _voice = ai_config.voice_settings(self.config)
                if not _voice.get("enabled") or _lang.get("reply_language") != "ja":
                    return
                wav = ev.get("wav")
                self._pet_speech_pending = None
                bridge = getattr(self, "pet_speech", None)
                bubble = getattr(self, "_voice_display_text", "") or ""
                _show_bubble = bool(_voice.get("bubble_enabled", True))
                sent = False
                if bridge is not None and bubble and wav and Path(wav).is_file():
                    try:
                        if _show_bubble:
                            sent = bool(bridge.speak(seq, bubble, wav))
                        else:
                            # 只开语音、不冒泡：仍把正文交给新版桌宠做记录，但不画气泡。
                            sent = bool(bridge.speak(seq, bubble, wav, show_bubble=False))
                    except Exception:
                        log_line("pet speech dispatch error: " + traceback.format_exc())
                if sent:
                    self._pet_speech_pending = {"seq": seq, "ev": dict(ev), "base": base}
                    # 若上一条还在用本机输出，就先停掉，别和桌宠的声音叠在一起。
                    self._stop_local_voice()
                    audio_s = ev.get("audio_s")
                    suffix = f"（音频 {float(audio_s):.1f} 秒）" if audio_s else ""
                    if ev.get("cached"):
                        suffix += " · 缓存"
                    self.footer.configure(text=base + " · 语音合成完成，正在交给桌宠朗读" + suffix, fg=GOLD_SOFT)
                    return
                self._play_voice_locally(ev, base)
                if getattr(self, "_voice_show", None) is not None:
                    self._schedule_next_voice_show(ev.get("audio_s"))
            elif typ == "error":
                msg = str(ev.get("message") or "未知错误").replace("\n", " ")[:120]
                self.footer.configure(text=base + " · 语音失败：" + msg, fg=ROSE)
                if getattr(self, "_voice_show", None) is not None:
                    self._reset_voice_show()
        except Exception:
            log_line("voice event error: " + traceback.format_exc())

    def _clear_chat_confirm(self):
        """危险操作二次确认：只清屏幕上的对话，不动长期记忆和存档。"""
        if self.busy:
            try:
                self.footer.configure(
                    text="艾琳还在回应这一句，等它说完再清空对话。", fg=GOLD_SOFT)
            except tk.TclError:
                pass
            return
        from tkinter import messagebox
        try:
            ok = messagebox.askyesno(
                "清空当前对话",
                "确定清空屏幕上这一整段对话吗？\n\n"
                "清空后无法从界面找回；艾琳的长期记忆和游戏存档不受影响。",
                icon="warning", parent=self.root)
        except tk.TclError:
            return
        if ok:
            self._clear_chat()

    def _clear_chat(self):
        if self.busy:
            return
        self._voice_seq = -1
        self._pending_l2d_performance = None
        self._stop_voice_playback()
        self.history = []
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self._append_ai(WELCOME, meta="旅人的军师 · 新的对话", startup=True)
        self._arm_proactive_after_reply()
        p = ai_config.get_provider(self.config)
        self.footer.configure(text=f"对话已清空（长期记忆仍保留，可在「记忆」里管理）   ·   {ai_backend.provider_label(p)} {p.get('name', '')} / {p.get('model', '')}   ·   只读游戏数据，不改存档",
                              fg=DIM)

    def _on_close(self):
        try:
            self._tick_play_clock()
        except Exception:
            pass
        self._closing = True
        try:
            if getattr(self, "mobile_chat", None) is not None:
                self.mobile_chat.stop()
        except Exception:
            log_line("mobile chat stop error: " + traceback.format_exc())
        self._cancel_pet_interaction()
        self._dispose_hud()
        self._stop_voice_playback()
        try:
            self.voice.close()
        except Exception:
            pass
        for store in (self.memory_store, self.personality_store, self.mood_store):
            if store is not None:
                try:
                    store.save()
                except Exception:
                    pass
        try:
            self.engine.stop()
        except Exception:
            pass
        try:
            self.l2d_skins.close()
        except Exception:
            pass
        try:
            self.l2d.close()
        except Exception:
            pass
        try:
            mw = getattr(self, "_map_win", None)
            if mw is not None:
                mw.close()
            self._map_win = None
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


def acquire_ui_mutex():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    k32.CreateMutexW.restype = ctypes.c_void_p
    h = k32.CreateMutexW(None, False, "Local\\ElonaAdvisorUI")
    return h if ctypes.get_last_error() != 183 else None


def _dark_class_brush(root, color="#0d1413"):
    """把 Tk 顶层窗口类的擦除背景画刷换成深色。

    Windows 在窗口第一次显示时会先用窗口类的 background brush 擦一遍客户区，
    Tk 默认那块是白的——开屏淡出、主窗刚映射的那几十毫秒于是闪一下白。
    换成墨绿之后，同样的瞬间只是"深色的空窗"，肉眼几乎看不出跳变。
    """
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        g = ctypes.windll.gdi32
        u.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
        u.GetAncestor.restype = wintypes.HWND
        hwnd = u.GetAncestor(root.winfo_id(), 2)      # GA_ROOT：往上找到顶层窗口
        if not hwnd:
            return
        r = int(color[1:3], 16)
        gg = int(color[3:5], 16)
        b = int(color[5:7], 16)
        brush = g.CreateSolidBrush(r | (gg << 8) | (b << 16))
        if not brush:
            return
        try:
            fn = u.SetClassLongPtrW
        except AttributeError:
            fn = u.SetClassLongW
        fn.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
        fn.restype = ctypes.c_void_p
        fn(hwnd, -10, brush)                          # GCLP_HBRBACKGROUND
    except Exception:
        pass


def _paint_dark_now(root, color="#0d1413"):
    """窗口刚映射、控件还没画上去的那一小会儿，客户区是白的（Tk 不擦背景）。

    这里直接往窗口自己的 DC 刷一层墨绿，把"白板"换成"深色板"；
    随后 Tk 的重绘会把真正的界面盖上去。用户看不到那块刺眼的白。
    """
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        g = ctypes.windll.gdi32
        u.GetAncestor.argtypes = [wintypes.HWND, ctypes.c_uint]
        u.GetAncestor.restype = wintypes.HWND
        u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.GetDC.argtypes = [wintypes.HWND]
        u.GetDC.restype = wintypes.HDC
        u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        g.FillRect.argtypes = [wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                               wintypes.HBRUSH]
        g.FillRect.restype = ctypes.c_int
        g.CreateSolidBrush.restype = wintypes.HBRUSH
        hwnd = u.GetAncestor(root.winfo_id(), 2)
        if not hwnd:
            return
        r = wintypes.RECT()
        u.GetClientRect(hwnd, ctypes.byref(r))
        if r.right <= 0 or r.bottom <= 0:
            return
        col = (int(color[1:3], 16) | (int(color[3:5], 16) << 8)
               | (int(color[5:7], 16) << 16))
        brush = g.CreateSolidBrush(col)
        hdc = u.GetDC(hwnd)
        if hdc:
            g.FillRect(hdc, ctypes.byref(r), brush)
            u.ReleaseDC(hwnd, hdc)
        g.DeleteObject(brush)
    except Exception:
        pass


def main():
    args = sys.argv[1:]
    demo = None
    if "--demo-question" in args:
        i = args.index("--demo-question")
        if i + 1 < len(args):
            demo = args[i + 1]
    mutex = acquire_ui_mutex()
    if mutex is None:
        # 已经在运行：不再开第二个窗口
        try:
            ctypes.windll.user32.MessageBoxW(None, "艾琳的军师窗口已经在运行中啦。", APP_TITLE, 0x40)
        except Exception:
            pass
        return
    for fname in ("tkwindow", "tk", "msyh"):
        pass
    try:
        root = tk.Tk()
    except tk.TclError as e:
        log_line("Tk init failed: " + str(e))
        return
    try:
        # 顶层窗口自己的底色也钉成墨绿：deiconify 那一瞬还没铺控件时，
        # 露出的是 root 的 bg，默认是系统浅灰——那就是"闪白"的来源。
        root.configure(bg=globals().get("BG", "#0d1413"))
    except Exception:
        pass
    try:
        # 更要紧的一步：Tk 顶层窗口类的"擦除背景"默认是一块白刷，
        # 窗口第一次映射、控件还没画上去的那几十毫秒就是它在闪。
        # 把类画刷换成墨绿，这块过渡就变成深色的空白，不再刺眼。
        _dark_class_brush(root, globals().get("BG", "#0d1413"))
    except Exception:
        log_line("class brush error: " + traceback.format_exc())
    try:
        font_names = set(tkfont.families(root))
        global FONT
        if FONT not in font_names and FONT_FALLBACK in font_names:
            FONT = FONT_FALLBACK
    except Exception:
        pass
    # 开屏动画：主窗先藏着，开屏按主窗将要占的位置整块铺上去——一开始就把主页
    # 完全盖住，用户先看到的是点灯画面；构造完再贴齐主窗真实边框、亮主窗
    # （仍被盖着），最后播灯笼条、淡出露主页。
    splash = None
    try:
        import splash_ui
        if splash_ui.enabled():
            globals()["_SPLASH_HOLD"] = True      # 主窗先别自己亮
            root.withdraw()
            splash = splash_ui.show(root, autostart=False,
                                    box=splash_ui.expected_box(root))
        else:
            # 关掉开屏时也先藏着：构造完再用一次"低透明度立窗 + 刷深底"，
            # 免得第一次映射那几十毫秒的白板闪一下。
            globals()["_SPLASH_HOLD"] = True
            root.withdraw()
    except Exception:
        splash = None
        globals()["_SPLASH_HOLD"] = False
        log_line("splash error: " + traceback.format_exc())
        try:
            root.deiconify()
        except Exception:
            pass
    app = AdvisorApp(root, demo_question=demo)
    log_line("UI started")
    # 后台进程用隐藏/分离方式拉起 Tk 时，窗口可能在映射后仍被设为最小化。
    # 等窗口真正映射后再恢复一次，确保用户能看到军师界面。
    def _ensure_window_shown():
        try:
            if root.state() != "normal":
                root.deiconify()
                root.state("normal")
            root.lift()
        except Exception:
            pass
    if splash is not None:
        def _reveal():
            """开屏收尾：放开主窗，按原设置恢复置顶，主页这才亮出来。"""
            globals()["_SPLASH_HOLD"] = False
            try:
                root.attributes("-alpha", 1.0)
            except Exception:
                pass
            _ensure_window_shown()
            root.after(400, _ensure_window_shown)

        def _pre_reveal():
            """灯笼亮满、开始淡出之前，先让主窗在开屏底下把自己画完。

            两个要点：一是开屏先透一丝光（1.5%，肉眼看不出来）——被整块盖住的
            窗口 Windows 根本不给重绘，主窗会一直停在没画的样子；二是主窗这时
            才 deiconify，它画的这段时间始终被开屏压着，用户看不到。"""
            globals()["_SPLASH_HOLD"] = False
            try:
                splash.set_dim(0.985)
            except Exception:
                pass
            try:
                # 几乎看不见地立起来：透明度 2%，白板这一瞬根本不可见
                root.attributes("-alpha", 0.02)
            except Exception:
                pass
            _ensure_window_shown()
            try:
                # 立起来之后先把客户区刷成墨绿，再推回不透明
                _paint_dark_now(root, globals().get("BG", "#0d1413"))
            except Exception:
                pass
            try:
                root.update_idletasks()
            except Exception:
                pass
            try:
                root.attributes("-alpha", 1.0)
            except Exception:
                pass
            try:
                splash.raise_top()
            except Exception:
                pass

        def _cover_then_play():
            """贴齐主窗边框 → 播灯笼条 → 亮满后放开主窗 → 淡出露主页。"""
            try:
                splash.fit_to_root()
            except Exception:
                log_line("splash fit error: " + traceback.format_exc())
            splash.raise_top()
            root.after(160, lambda: splash.start(_reveal, on_full=_pre_reveal))

        root.after(200, _cover_then_play)
    else:
        def _show_without_splash():
            """没开屏时的启动：低透明度立起来、把客户区刷成墨绿，再推回不透明。"""
            globals()["_SPLASH_HOLD"] = False
            try:
                root.attributes("-alpha", 0.02)
            except Exception:
                pass
            _ensure_window_shown()
            try:
                _paint_dark_now(root, globals().get("BG", "#0d1413"))
            except Exception:
                pass
            try:
                root.update_idletasks()
            except Exception:
                pass
            try:
                root.attributes("-alpha", 1.0)
            except Exception:
                pass

        root.after(150, _show_without_splash)
        root.after(1200, _ensure_window_shown)
    root.mainloop()
    log_line("UI closed")


if __name__ == "__main__":
    main()
