# -*- coding: utf-8 -*-
"""艾琳的“记忆簿”管理窗口：查看/固定/删除/手动新增、记忆 AI 配置、原始回合时间线。"""
from __future__ import annotations

import font_setup

import copy
import queue
import re
import threading
import tkinter as tk
from pathlib import Path
from tkinter import font as tkfont
from tkinter import messagebox, simpledialog
from tkinter import ttk

import ai_config
import ai_backend
import memory_agent
import memory_diary
import memory_store

# 配色与军师主窗口、衣柜窗口同一套：黄昏森林的墨青石墨底 + 灯笼暖金，靠明度分层。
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
PX_GOLD = "#c9a86c"
PX_DIM = "#2f4a45"
PX_SPARK = "#7d6a44"
FONT = "Microsoft YaHei UI"      # 正文：主程序启动时改成思源黑体
FONT_T = "Microsoft YaHei UI"    # 标题/展示：改成鸿蒙黑体


def _dotted_line(parent, bg=None, height=4, padx=0):
    """标题下面那条金色点阵细线：颗粒和军师主界面卡片一致，随宽度重绘。"""
    bgc = bg or parent.cget("bg")
    cvs = tk.Canvas(parent, bg=bgc, bd=0, highlightthickness=0, height=height, takefocus=0)

    def _redraw(_event=None):
        w = cvs.winfo_width()
        if w <= 2:
            return
        cvs.delete("all")
        x, i = padx, 0
        while x < w - padx - 3:
            cvs.create_rectangle(x, 1, x + 3, height - 1,
                                 fill=PX_GOLD if i % 4 == 0 else PX_DIM, outline="")
            x += 6
            i += 1

    cvs.bind("<Configure>", _redraw)
    cvs.after(60, _redraw)
    return cvs


def pixel_corners(parent, bg=None, arm=10, thick=2):
    """四角贴像素括号，让平面卡片有游戏 UI 的边角；place 浮着不占布局。"""
    bgc = bg or parent.cget("bg")
    size = arm + 3
    out = []
    for corner in ("nw", "ne", "sw", "se"):
        c = tk.Canvas(parent, width=size, height=size, bg=bgc,
                      highlightthickness=0, bd=0, takefocus=0)
        color = PX_GOLD if corner in ("nw", "se") else PX_DIM
        if corner in ("nw", "ne"):
            c.create_rectangle(0, 0, arm, thick, fill=color, outline="")
        else:
            c.create_rectangle(0, size - thick, arm, size, fill=color, outline="")
        if corner in ("nw", "sw"):
            c.create_rectangle(0, 0, thick, arm, fill=color, outline="")
        else:
            c.create_rectangle(size - thick, 0, size, arm, fill=color, outline="")
        if corner == "nw":
            c.create_rectangle(arm - 4, arm - 4, arm - 2, arm - 2, fill=PX_SPARK, outline="")
        place_kw = {"x": 1, "y": 1}
        if corner in ("ne", "se"):
            place_kw = {"relx": 1.0, "x": -1, "y": 1}
        if corner in ("sw", "se"):
            place_kw["rely"] = 1.0
            place_kw["y"] = -1
        if corner in ("sw", "se"):
            place_kw["anchor"] = "sw" if corner == "sw" else "se"
        c.place(**place_kw)
        tk.Misc.lift(c)
        out.append(c)
    return out


class PixButton(tk.Canvas):
    """像素小牌按钮：双层描边 + 四角铆钉，悬停亮金；accent 版是实心金底。

    与顶栏 PixelChip 同一画法，只是更矮一号，适合对话框里的操作带。
    兼容旧写法：configure(text=…) / configure(state=…) 都能用。
    """

    H = 26

    def __init__(self, parent, text="", command=None, accent=False, fg=None,
                 state="normal", width=None):
        bgc = parent.cget("bg")
        super().__init__(parent, height=self.H, width=width or 10, bg=bgc,
                         highlightthickness=0, bd=0, takefocus=0, cursor="hand2")
        self._text = str(text)
        self._cmd = command
        self._accent = bool(accent)
        self._fg = fg
        self._state = state
        self._hover = False
        self._cw = width or 10
        self._font = (FONT, 9)
        try:
            self._fnt = tkfont.Font(root=self, font=self._font)
        except Exception:
            self._fnt = None
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self._resize()

    def _measure(self, text=None):
        text = self._text if text is None else text
        if self._fnt is not None:
            try:
                return self._fnt.measure(text)
            except Exception:
                pass
        return len(text) * 11

    def _resize(self):
        self._cw = self._measure() + 22
        try:
            self.configure(width=self._cw)
        except tk.TclError:
            pass
        self._draw()

    def _on_enter(self, _e=None):
        self._hover = True
        self._draw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._draw()

    def _on_click(self, _e=None):
        if self._state == "disabled":
            return "break"
        if callable(self._cmd):
            self._cmd()
        return "break"

    def set_accent(self, on):
        """页签式用法：切换实心金底的高亮态（地图大陆页签在用）。"""
        on = bool(on)
        if on != self._accent:
            self._accent = on
            self._draw()

    # 兼容 tk.Button 的旧调用
    def configure(self, **kw):
        if "text" in kw:
            self._text = str(kw.pop("text"))
            self._resize()
        if "state" in kw:
            self._state = kw.pop("state")
            self._draw()
        if "fg" in kw:
            self._fg = kw.pop("fg")
            self._draw()
        kw.pop("padx", None)
        kw.pop("pady", None)
        kw.pop("font", None)
        if kw:
            super().configure(**kw)

    config = configure

    def _draw(self):
        try:
            self.delete("all")
        except tk.TclError:
            return
        w, h = self._cw, self.H
        off = self._state == "disabled"
        lit = self._hover and not off
        if self._accent:
            fill = "#f0d49a" if lit else (GOLD_SOFT if off else GOLD)
        else:
            fill = PANEL3 if lit else PANEL2
        self.create_rectangle(0, 0, w, h, fill=fill, outline="")
        self.create_rectangle(0, 0, w - 1, h - 1, outline="#070d0c")
        edge = "#f7e6c4" if self._accent else (PX_GOLD if lit else PX_DIM)
        self.create_rectangle(1, 1, w - 2, h - 2, outline=edge)
        rivet = "#f7e6c4" if self._accent else (PX_GOLD if lit else PX_SPARK)
        for cx, cy in ((1, 1), (w - 4, 1), (1, h - 4), (w - 4, h - 4)):
            self.create_rectangle(cx, cy, cx + 3, cy + 3, fill=rivet, outline="")
        if off:
            fg = DIM
        elif self._accent:
            fg = BG
        elif self._fg:
            fg = self._fg
        elif lit:
            fg = GOLD
        else:
            fg = TEXT
        self.create_text(w // 2, h // 2 + 1, text=self._text, fill=fg,
                         font=self._font, anchor="center")


def _btn(parent, text, command, accent=False, fg=None, width=None):
    return PixButton(parent, text=text, command=command, accent=accent, fg=fg, width=width)


class PixCheck(tk.Canvas):
    """自绘像素勾选：方框 + 阶梯勾，选中转金；整块（含文字）都能点。"""

    H = 22

    def __init__(self, parent, text, var, command=None):
        bgc = parent.cget("bg")
        self._var = var
        self._text = str(text)
        self._cmd = command
        self._hover = False
        self._font = (FONT, 9)
        try:
            self._fnt = tkfont.Font(root=parent, font=self._font)
        except Exception:
            self._fnt = None
        tw = self._fnt.measure(self._text) if self._fnt is not None else len(self._text) * 11
        self._cw = 22 + tw + 2
        super().__init__(parent, height=self.H, width=self._cw, bg=bgc,
                         highlightthickness=0, bd=0, takefocus=0, cursor="hand2")
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self._draw()

    def _on_enter(self, _e=None):
        self._hover = True
        self._draw()

    def _on_leave(self, _e=None):
        self._hover = False
        self._draw()

    def _on_click(self, _e=None):
        try:
            self._var.set(not bool(self._var.get()))
        except Exception:
            return "break"
        self._draw()
        if callable(self._cmd):
            self._cmd()
        return "break"

    def sync(self):
        self._draw()

    def _draw(self):
        try:
            self.delete("all")
        except tk.TclError:
            return
        on = bool(self._var.get())
        lit = self._hover
        x0, y0 = 2, (self.H - 13) // 2
        self.create_rectangle(x0, y0, x0 + 13, y0 + 13, fill=PANEL2,
                              outline="")
        self.create_rectangle(x0, y0, x0 + 13, y0 + 13,
                              outline=PX_GOLD if (on or lit) else PX_DIM)
        if on:
            # 3 像素阶梯勾，像老 RPG 的勾选框
            for dx, dy in ((3, 6), (4, 7), (5, 8), (6, 7), (7, 6), (8, 5), (9, 4), (10, 3)):
                self.create_rectangle(x0 + dx, y0 + dy, x0 + dx + 2, y0 + dy + 2,
                                      fill=GOLD, outline="")
        self.create_text(22, self.H // 2 + 1, text=self._text, anchor="w",
                         font=self._font,
                         fill=(GOLD if lit else (TEXT if on else MUTED)))


def pix_entry(parent, var=None, width=20, size=9):
    """1px 描边的深色输入框；返回 (外框, 内层 Entry)。"""
    box = tk.Frame(parent, bg=LINE, padx=1, pady=1)
    ent = tk.Entry(box, textvariable=var, bg=PANEL2, fg=TEXT, insertbackground=GOLD,
                   relief="flat", bd=0, highlightthickness=0, font=(FONT, size), width=width)
    ent.pack(fill="both", expand=True, ipady=2)
    return box, ent


class PixSpin(tk.Frame):
    """深色 Spinbox：外面包一条描边，和输入框同一副面孔。"""

    def __init__(self, parent, var, lo, hi, width=3, inc=1):
        super().__init__(parent, bg=LINE, padx=1, pady=1)
        self.spin = tk.Spinbox(self, from_=lo, to=hi, increment=inc, width=width,
                               textvariable=var, bg=PANEL2, fg=TEXT, relief="flat", bd=0,
                               highlightthickness=0, buttonbackground=PANEL3,
                               insertbackground=GOLD, font=(FONT, 8))
        self.spin.pack(fill="both", expand=True)


class DarkScroll(tk.Canvas):
    """深色细滚动条：Windows 原生滚动条无视配色，这里自己画一条墨绿细轨。"""

    def __init__(self, parent, command=None, bg=None):
        super().__init__(parent, width=12, height=1, bg=bg or PANEL, highlightthickness=0,
                         bd=0, takefocus=0)
        self._command = command
        self._first, self._last = 0.0, 1.0
        self._drag = None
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
        thumb = min(float(h), max(26.0, span * h))
        top = max(0.0, min(self._first * h, h - thumb))
        return w, h, span, top, thumb

    def _redraw(self):
        try:
            self.delete("all")
        except tk.TclError:
            return
        w, h, span, top, thumb = self._metrics()
        if w < 4 or h < 8 or span >= 0.999:
            return
        x = w / 2.0
        self.create_line(x, 4, x, h - 4, width=3, capstyle="round", fill=LINE_SOFT)
        self.create_line(x, top + 4, x, top + thumb - 4, width=6, capstyle="round",
                         fill=GOLD_SOFT if self._hover else LINE)

    def _on_press(self, event):
        w, h, span, top, thumb = self._metrics()
        if span >= 0.999 or not self._command:
            return "break"
        if top <= event.y <= top + thumb:
            self._drag = event.y - top
        else:
            self._command("scroll", -1 if event.y < top else 1, "pages")
        return "break"

    def _on_drag(self, event):
        if self._drag is None or not self._command:
            return "break"
        w, h, span, top, thumb = self._metrics()
        new_top = max(0.0, min(h - thumb, event.y - self._drag))
        self._command("moveto", new_top / float(h))
        return "break"

    def _on_release(self, _event):
        self._drag = None
        return "break"

    def _on_enter(self, _event):
        self._hover = True
        self._redraw()

    def _on_leave(self, _event):
        self._hover = False
        self._drag = None
        self._redraw()

    def _on_wheel(self, event):
        if self._command and event.delta:
            steps = int(-event.delta / 120) * 3
            if steps:
                self._command("scroll", steps, "units")
        return "break"


class MemList(tk.Canvas):
    """记忆列表：每条一行小卡片，左端一根状态色条，标题金、正文灰。

    只给可视范围内的行建控件（窗口化渲染）——归档动辄两三百条，
    全量建 Frame 会把窗口卡住十几秒；这里随滚动替换可见的那十几行。
    """

    ROW_H = 48

    def __init__(self, parent, on_pick=None):
        super().__init__(parent, bg=PANEL, bd=0, highlightthickness=0, width=1, height=140,
                         yscrollincrement=self.ROW_H, takefocus=1)
        self._on_pick = on_pick
        self._data = []
        self._sel = None
        self._rendered = {}
        self._first_frac = 0.0
        self._scroll_cb = None
        self._wrap = tk.Frame(self, bg=PANEL)
        self._win = self.create_window((0, 0), window=self._wrap, anchor="nw")
        self.bind("<Configure>", self._on_cfg)
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<Up>", lambda _e: self._move(-1))
        self.bind("<Down>", lambda _e: self._move(1))
        self.configure(yscrollcommand=self._on_yscroll)

    def bind_scroll(self, callback):
        self._scroll_cb = callback

    # ---------------------------------------------------------- 滚动
    def _on_yscroll(self, first, last):
        try:
            self._first_frac = float(first)
        except (TypeError, ValueError):
            self._first_frac = 0.0
        if self._scroll_cb:
            self._scroll_cb(first, last)
        self._sync()

    def _on_cfg(self, event):
        try:
            self.itemconfigure(self._win, width=event.width,
                               height=max(1, len(self._data) * self.ROW_H))
        except tk.TclError:
            pass
        self._sync()

    def _on_wheel(self, event):
        if getattr(event, "delta", 0):
            self.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _move(self, step):
        if not self._data:
            return "break"
        idx = 0 if self._sel is None else max(0, min(len(self._data) - 1, self._sel + step))
        self.select(idx, notify=True)
        return "break"

    # ---------------------------------------------------------- 数据
    def clear(self):
        self._data = []
        self._sel = None
        self._first_frac = 0.0
        for child in self._wrap.winfo_children():
            child.destroy()
        self._rendered = {}
        try:
            self.configure(scrollregion=(0, 0, 1, 1))
            self.yview_moveto(0)
        except tk.TclError:
            pass

    def add(self, star, badge, title, body, tone):
        self._data.append((star, badge, title, body, tone))

    def flush(self):
        """行数据装完统一排版：设总高度，只渲染可视窗口内的行。"""
        total_h = max(1, len(self._data) * self.ROW_H)
        try:
            self.configure(scrollregion=(0, 0, max(1, self.winfo_width()), total_h))
            self.itemconfigure(self._win, height=total_h)
        except tk.TclError:
            pass
        self._sync(force=True)

    # ---------------------------------------------------------- 渲染
    def _visible_span(self):
        h = max(1, self.winfo_height())
        return max(1, h // self.ROW_H + 2)

    def _sync(self, force=False):
        total = len(self._data)
        if not total:
            for child in self._wrap.winfo_children():
                child.destroy()
            self._rendered = {}
            return
        span = self._visible_span()
        first = int(round(self._first_frac * total))
        first = max(0, min(first, max(0, total - span)))
        need = set(range(first, min(total, first + span)))
        have = set(self._rendered)
        if not force and need == have:
            return
        for idx in have - need:
            row, _widgets = self._rendered.pop(idx)
            row.destroy()
        for idx in sorted(need - have):
            self._rendered[idx] = self._build_row(idx)
        self._paint_all()

    def _build_row(self, idx):
        star, badge, title, body, tone = self._data[idx]
        row = tk.Frame(self._wrap, bg=PANEL, height=self.ROW_H)
        row.place(x=0, y=idx * self.ROW_H, relwidth=1.0, height=self.ROW_H)
        bar = tk.Frame(row, bg=tone, width=4)
        bar.pack(side="left", fill="y")
        mark = tk.Label(row, text=star, bg=PANEL, fg=tone, font=(FONT_T, 11, "bold"),
                        width=2, anchor="center")
        mark.pack(side="left", padx=(6, 2))
        box = tk.Frame(row, bg=PANEL)
        box.pack(side="left", fill="both", expand=True)
        # 标题+副标题装进 inner 再按行高垂直居中，避免整块贴在行顶、下面留一大截空白
        inner = tk.Frame(box, bg=PANEL)
        inner.place(x=0, rely=0.5, anchor="w", relwidth=1.0)
        head = tk.Frame(inner, bg=PANEL)
        head.pack(fill="x")
        badge_lbl = tk.Label(head, text=badge, bg=PANEL, fg=GOLD_SOFT, font=(FONT, 8),
                             anchor="w", bd=0, pady=0)
        badge_lbl.pack(side="left")
        title_lbl = tk.Label(head, text=title, bg=PANEL, fg=TEXT, font=(FONT, 9, "bold"),
                             anchor="w", bd=0, pady=0)
        title_lbl.pack(side="left", padx=(6, 0))
        body_lbl = tk.Label(inner, text=body, bg=PANEL, fg=MUTED, font=(FONT, 8), anchor="w",
                            bd=0, pady=0)
        body_lbl.pack(fill="x", pady=(1, 0))
        widgets = [row, mark, box, head, badge_lbl, title_lbl, body_lbl, inner]
        for w in widgets:
            w.bind("<Button-1>", lambda _e, i=idx: self.select(i, notify=True))
            w.bind("<Enter>", lambda _e, i=idx: self._paint(i, hover=True))
            w.bind("<Leave>", lambda _e, i=idx: self._paint(i, hover=False))
        return row, widgets

    def _paint(self, idx, hover=None):
        item = self._rendered.get(idx)
        if not item:
            return
        _row, widgets = item
        if self._sel == idx:
            bgc = PANEL3
        elif hover:
            bgc = PANEL2
        else:
            bgc = PANEL
        for w in widgets:
            try:
                w.configure(bg=bgc)
            except tk.TclError:
                pass
        # 选中行的标题转金，扫一眼就知道详情看的是哪条
        try:
            widgets[5].configure(fg=GOLD if self._sel == idx else TEXT)
        except (tk.TclError, IndexError):
            pass

    def _paint_all(self):
        for idx in list(self._rendered):
            self._paint(idx)

    def select(self, idx, notify=False):
        if not (0 <= idx < len(self._data)):
            return
        self._sel = idx
        total = len(self._data)
        span = self._visible_span()
        first = int(round(self._first_frac * total))
        if idx < first or idx >= first + span:
            denom = max(1, total - span)
            try:
                self.yview_moveto(max(0.0, min(1.0, idx / denom)))
            except tk.TclError:
                pass
        else:
            self._paint_all()
        if notify and callable(self._on_pick):
            self._on_pick(idx)


class MemoryDialog(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.store = app.memory_store
        self.selected_id = None
        self._row_ids = []
        self.archive_view = False
        self._diary_win = None
        self._diary_busy = False
        slot = getattr(app, "active_slot", None) or "未接入"
        self.title(f"艾琳的记忆簿 · 本地长期记忆 · 存档 {slot}")
        self.configure(bg=BG)
        self.geometry(font_setup.geom(self, 1180, 880))
        self.minsize(1040, 720)
        self.transient(app.root)
        self._build()
        self.refresh()
        self.bind("<Escape>", lambda _e: self.destroy())

    # ------------------------------------------------------------------ build
    def _style_ttk(self):
        """下拉框、滚动条统一走 clam 主题，才能压成深色；否则 Windows 给亮灰底。"""
        try:
            style = ttk.Style(self)
            style.theme_use("clam")
            style.configure("Mem.TCombobox", fieldbackground=PANEL2, background=PANEL2,
                            foreground=TEXT, arrowcolor=GOLD_SOFT, bordercolor=LINE,
                            lightcolor=PANEL2, darkcolor=PANEL2,
                            selectbackground=PANEL3, selectforeground=GOLD, padding=3)
            style.map("Mem.TCombobox",
                      fieldbackground=[("readonly", PANEL2)],
                      foreground=[("readonly", TEXT)],
                      bordercolor=[("focus", PX_GOLD)],
                      arrowcolor=[("disabled", DIM), ("", GOLD_SOFT)])
            self.option_add("*TCombobox*Listbox.background", PANEL2)
            self.option_add("*TCombobox*Listbox.foreground", TEXT)
            self.option_add("*TCombobox*Listbox.selectBackground", PANEL3)
            self.option_add("*TCombobox*Listbox.selectForeground", GOLD)
            self.option_add("*TCombobox*Listbox.font", (FONT, 8))
        except tk.TclError:
            pass

    def _card(self, parent, title, sub=None, button=None, pad=12):
        """一张深色卡片：✦ 金标题 + 副题 + 可选右上按钮 + 点阵线 + 四角像素括号。"""
        card = tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=LINE)
        head = tk.Frame(card, bg=PANEL)
        head.pack(fill="x", padx=pad, pady=(8, 0))
        tk.Label(head, text="✦", bg=PANEL, fg=PX_SPARK,
                 font=(FONT, 10, "bold")).pack(side="left")
        title_label = tk.Label(head, text=title, bg=PANEL, fg=GOLD,
                               font=(FONT_T, 10, "bold"))
        title_label.pack(side="left", padx=(6, 0))
        if sub:
            tk.Label(head, text="  " + sub, bg=PANEL, fg=MUTED,
                     font=(FONT, 8)).pack(side="left", padx=(4, 0))
        btn = None
        if button:
            btn = _btn(head, button["text"], button["command"],
                       accent=button.get("accent", False), fg=button.get("fg"))
            btn.pack(side="right")
        _dotted_line(card, bg=PANEL).pack(fill="x", padx=pad, pady=(5, 0))
        body = tk.Frame(card, bg=PANEL)
        body.pack(fill="both", expand=True, padx=pad, pady=(8, 9))
        pixel_corners(card, bg=PANEL)
        return card, head, body, title_label, btn

    def _build(self):
        self._style_ttk()
        # ---------------- 标题行：✦ + 书名 + 副题 + 关闭，底下一道点阵线
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=16, pady=(12, 0))
        self._head_icon = None
        try:
            icon_path = Path(__file__).resolve().parent.parent / "素材" / "头像" / "小牌_记忆.png"
            if icon_path.is_file():
                self._head_icon = tk.PhotoImage(file=str(icon_path))
                tk.Label(head, image=self._head_icon, bg=BG, bd=0).pack(side="left",
                                                                       padx=(0, 9), pady=(6, 0))
        except tk.TclError:
            self._head_icon = None
        tk.Label(head, text="✦ 艾琳的记忆簿", bg=BG, fg=GOLD,
                 font=(FONT_T, 15, "bold")).pack(side="left")
        tk.Label(head, text="对话 AI 负责聊天  ·  记忆管理员在后台整理  ·  状态简报由程序确定性地读",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(side="left", padx=(12, 0), pady=(6, 0))
        _btn(head, "关闭", self.destroy).pack(side="right")
        _dotted_line(head, bg=BG).pack(side="bottom", fill="x", pady=(8, 6))

        mem = memory_agent.settings(self.app.config)
        self.enabled_var = tk.BooleanVar(value=bool(mem.get("enabled", True)))
        self.auto_var = tk.BooleanVar(value=bool(mem.get("auto_extract", True)))
        self.inject_var = tk.StringVar(value=str(mem.get("max_inject", 5)))
        self.chars_var = tk.StringVar(value=str(mem.get("max_chars", 1000)))
        self.provider_display = tk.StringVar()
        # 记忆管理员可使用任意已配置的对话模型：本机 Ollama 或用户自己的云端 API。
        self._provider_map = {}
        options = []
        for p in self.app.config.get("providers", []) or []:
            pid = str(p.get("id") or "").strip()
            if not pid:
                continue
            local_ok = False
            if p.get("kind") == "ollama" and ai_backend.is_local(p):
                local_ok = True
            route = "本机·本地语义" if local_ok else "云端/非本机·仅关键词"
            label = f"{p.get('name') or p.get('id')}  [{p.get('id')} · {p.get('model') or '未填模型'} · {route}]"
            self._provider_map[label] = pid
            options.append(label)
        if not options:
            options = ["（未配置任何模型，请先去设置添加）"]
            self._provider_map[options[0]] = ""
        cur_pid = str(mem.get("provider_id") or "ollama")
        cur_label = next((k for k, v in self._provider_map.items() if v == cur_pid), None)
        if cur_label is None:
            cur_label = f"{cur_pid}（未在模型列表中，请重新选择）"
            self._provider_map[cur_label] = ""
            options.append(cur_label)
        self.provider_display.set(cur_label)
        self._provider_options = options

        # ---------------- ① 记忆设置
        card, chead, body, _title, _btn_save = self._card(
            self, "记忆设置", sub="整理在后台跑；注入条数与字数决定写进提示词的上限",
            button={"text": "保存记忆设置", "command": self._save_settings, "accent": True})
        card.pack(fill="x", padx=16, pady=(0, 8))
        row1 = tk.Frame(body, bg=PANEL)
        row1.pack(fill="x")
        PixCheck(row1, "启用记忆", self.enabled_var).pack(side="left")
        PixCheck(row1, "每轮自动整理", self.auto_var).pack(side="left", padx=(16, 0))
        tk.Label(row1, text="记忆 AI：", bg=PANEL, fg=MUTED,
                 font=(FONT, 9)).pack(side="left", padx=(18, 2))
        cb = ttk.Combobox(row1, textvariable=self.provider_display, values=self._provider_options,
                          state="readonly", width=33, font=(FONT, 8), style="Mem.TCombobox")
        cb.pack(side="left")
        tk.Label(row1, text="注入最多", bg=PANEL, fg=MUTED,
                 font=(FONT, 8)).pack(side="left", padx=(14, 3))
        PixSpin(row1, self.inject_var, 1, 10, width=3).pack(side="left")
        tk.Label(row1, text="条 /", bg=PANEL, fg=MUTED,
                 font=(FONT, 8)).pack(side="left", padx=(4, 3))
        PixSpin(row1, self.chars_var, 300, 2500, width=5, inc=100).pack(side="left")
        tk.Label(row1, text="字", bg=PANEL, fg=MUTED,
                 font=(FONT, 8)).pack(side="left", padx=(3, 0))

        row2 = tk.Frame(body, bg=PANEL)
        row2.pack(fill="x", pady=(7, 0))
        self.review_var = tk.BooleanVar(value=bool(mem.get("review_enabled", True)))
        self.review_model_var = tk.StringVar(value=str(mem.get("review_model") or "deepseek-r1:7b"))
        self.diary_model_var = tk.StringVar(value=str(mem.get("diary_model") or "deepseek-r1:7b"))
        PixCheck(row2, "重要约定 / 冲突用 R1 复核", self.review_var).pack(side="left")
        tk.Label(row2, text="复核模型：", bg=PANEL, fg=MUTED,
                 font=(FONT, 8)).pack(side="left", padx=(14, 2))
        box_r, _e_r = pix_entry(row2, self.review_model_var, width=15, size=8)
        box_r.pack(side="left", padx=(0, 10))
        tk.Label(row2, text="日记模型：", bg=PANEL, fg=MUTED,
                 font=(FONT, 8)).pack(side="left")
        box_d, _e_d = pix_entry(row2, self.diary_model_var, width=15, size=8)
        box_d.pack(side="left", padx=(2, 10))
        self.provider_route_label = tk.Label(row2, text="", bg=PANEL, fg=DIM,
                                             font=(FONT, 8), anchor="w")
        self.provider_route_label.pack(side="left", fill="x", expand=True)
        cb.bind("<<ComboboxSelected>>", lambda _e: self._update_provider_hint())
        self._update_provider_hint()

        # ---------------- 状态简报：青色是正常，玫红是上次整理失败
        self.summary_label = tk.Label(self, text="", bg=BG, fg=TEAL, font=(FONT, 8),
                                      anchor="w", justify="left")
        self.summary_label.pack(fill="x", padx=16, pady=(0, 6))
        self.bind("<Configure>", lambda _e: self._rewrap_summary(), add="+")

        # ---------------- ② 整理后的记忆 + 列表
        card, chead, body, self.list_header, _ = self._card(
            self, "整理后的记忆",
            sub="◆ 长期约定 · ★ 固定 · 核心 / 主线长存；一般 / 支线 / 闲谈会变淡",
            button={"text": "刷新", "command": self.refresh})
        self.archive_btn = _btn(chead, "查看已遗忘 (0)", self._toggle_archive, fg=TEAL)
        self.archive_btn.pack(side="right", padx=(0, 6))
        list_card = card
        card.pack(fill="both", expand=True, padx=16, pady=(0, 8))

        fbar = tk.Frame(body, bg=PANEL)
        fbar.pack(fill="x", pady=(0, 7))
        tk.Label(fbar, text="档案检索", bg=PANEL, fg=GOLD_SOFT,
                 font=(FONT, 8, "bold")).pack(side="left")
        self.search_var = tk.StringVar()
        box_s, self.search_entry = pix_entry(fbar, self.search_var, width=28, size=9)
        box_s.pack(side="left", padx=(8, 6))
        self.search_entry.bind("<Return>", lambda _e: self._find())
        _btn(fbar, "检索 / 筛选", self._find).pack(side="left")
        _btn(fbar, "清空", self._clear_find).pack(side="left", padx=(5, 0))
        tk.Label(fbar, text="标题 / 人物 / 地点 / 关键词 / 游戏日 · 只搜当前视图", bg=PANEL,
                 fg=DIM, font=(FONT, 8)).pack(side="left", padx=(10, 0))

        lf = tk.Frame(body, bg=PANEL)
        lf.pack(fill="both", expand=True)
        self.mem_list = MemList(lf, on_pick=self._on_pick)
        self._mem_scroll = DarkScroll(lf, command=self.mem_list.yview)
        self.mem_list.bind_scroll(self._mem_scroll.set)
        self._mem_scroll.pack(side="right", fill="y", padx=(6, 0))
        self.mem_list.pack(side="left", fill="both", expand=True)

        _dotted_line(body, bg=PANEL).pack(fill="x", pady=(7, 5))
        acts = tk.Frame(body, bg=PANEL)
        acts.pack(fill="x")
        _btn(acts, "固定 / 取消固定", self._toggle_pin).pack(side="left")
        _btn(acts, "删除选中", self._delete_selected, fg=ROSE).pack(side="left", padx=(5, 0))
        _btn(acts, "手动新增", self._add_manual).pack(side="left", padx=(5, 0))
        _btn(acts, "按需日记", self._open_diary, fg=GOLD_SOFT).pack(side="left", padx=(5, 0))
        _btn(acts, "性格表", self._open_personality, fg=GOLD_SOFT).pack(side="left", padx=(5, 0))
        _btn(acts, "立即整理最近一轮", self._extract_latest, accent=True).pack(side="left", padx=(5, 0))
        _btn(acts, "原始问答时间线", self._show_raw).pack(side="left", padx=(5, 0))
        _btn(acts, "清空全部整理记忆", self._clear_all, fg=ROSE).pack(side="left", padx=(5, 0))

        # ---------------- ③ 选中记忆详情 + 记忆健康
        card2, chead2, body2, _t2, _b2 = self._card(
            self, "选中记忆详情", sub="固定、确认记得对、误记反馈、暂不提都在下面这一条带里")
        card2.pack(side="bottom", fill="x", padx=16, pady=(0, 8), before=list_card)
        dt_wrap = tk.Frame(body2, bg=PANEL)
        dt_wrap.pack(fill="both", expand=True)
        self.detail_text = tk.Text(dt_wrap, bg=PANEL2, fg=TEXT, relief="flat", wrap="word",
                                   font=(FONT, 9), height=6, width=1, padx=10, pady=8,
                                   insertbackground=GOLD, state="disabled",
                                   highlightthickness=1, highlightbackground=LINE_SOFT)
        self.detail_scroll = DarkScroll(dt_wrap, command=self.detail_text.yview)
        self.detail_text.configure(yscrollcommand=self.detail_scroll.set)
        self.detail_scroll.pack(side="right", fill="y", padx=(6, 0))
        self.detail_text.pack(side="left", fill="both", expand=True)
        health = tk.Frame(body2, bg=PANEL)
        health.pack(fill="x", pady=(8, 0))
        _btn(health, "✓ 记得对", self._confirm_selected, fg=TEAL).pack(side="left")
        _btn(health, "✎ 误记反馈…", self._flag_selected, fg=GOLD_SOFT).pack(side="left", padx=(5, 0))
        _btn(health, "⏸ 暂不提 / 恢复提示", self._toggle_mute).pack(side="left", padx=(5, 0))
        _btn(health, "撤销长期约定", self._revoke_standing, fg=ROSE).pack(side="left", padx=(5, 0))
        back = tk.Frame(body2, bg=PANEL)
        back.pack(fill="x", pady=(5, 0))
        _btn(back, "回填待处理 (最多3轮)", self._backfill, accent=True).pack(side="left")
        _btn(back, "暂停回填", self._pause_backfill).pack(side="left", padx=(5, 0))

        foot = tk.Label(self, text="记忆按存档槽隔离：活跃库 数据\\记忆\\存档槽\\memories.json，已遗忘归档 memories.forgotten.json；"
                                   "分别镜像到 save\\存档槽\\艾琳记忆.json 与 艾琳记忆_已遗忘.json。\n"
                                   "只写艾琳自己的独立记忆文件，不改游戏的 .s1 存档。记忆 AI 默认用本地 Ollama。",
                        bg=BG, fg=DIM, font=(FONT, 8), anchor="w", justify="left")
        # 页脚和详情卡先从底部占位，列表卡再吃剩下的高度，否则窗口一矮就把详情挤没了
        foot.pack(side="bottom", fill="x", padx=16, pady=(0, 8), before=card2)

    # ---------------------------------------------------------------- refresh
    def _rewrap_summary(self):
        """状态简报按窗口真实宽度换行：窄窗不撑宽，宽窗不折碎。"""
        try:
            w = self.winfo_width()
            if w > 240 and hasattr(self, "summary_label"):
                self.summary_label.configure(wraplength=w - 44)
        except tk.TclError:
            pass

    def refresh(self):
        if not self.winfo_exists():
            return
        state = getattr(self.app, "state", None) or {}
        try:
            # 打开面板/刷新时也兜底迁出；正常运行时 _apply_state 每回合已自动处理。
            self.store.archive_forgotten(state)
        except Exception:
            pass
        st = self.store.stats(state)
        lc = st.get("lifecycle") or {}
        tr = st.get("tiers") or {}
        archived_n = int(st.get("archived", 0) or 0)
        last = st.get("last_extract_at") or "尚未整理"
        text = (f"活跃记忆 {st.get('memories', 0)} 条 · 已遗忘归档 {archived_n} 条（独立文件，不进提示词） · "
                f"固定 {st.get('pinned', 0)} 条 · 长期约定 {st.get('standing', 0)} 条 · "
                f"原始问答 {st.get('turns', 0)} 轮 · 整理 {st.get('extractions', 0)} 次 · 上次：{last}")
        if st.get("last_extract_at"):
            text += f"（+{st.get('last_added', 0)} 条）"
        if st.get("last_error"):
            text += "  ⚠ 上次整理失败：" + str(st.get("last_error"))[:110]
        text += (f"\n活跃库状态：长存 {lc.get('kept', 0)} · 活跃 {lc.get('active', 0)} · 待提起 {lc.get('dormant', 0)}"
                 f"    ｜分级：核心 {tr.get('核心', 0)} · 主线 {tr.get('主线', 0)} · 支线 {tr.get('支线', 0)} · 一般 {tr.get('一般', 0)} · 闲谈 {tr.get('闲谈', 0)}"
                 f"    ｜现实在线时钟：已累计 {memory_store.format_play_seconds(st.get('play_seconds') or 0)}"
                 "（只计游戏在线且军师运行的时间；约1分钟没有游戏操作会暂停，下一次操作恢复；"
                 "核心/主线长存，闲谈30分钟→待提起、2小时→已遗忘；"
                 "支线14小时24分→待提起、3天→已遗忘；一般2小时/10小时。关游戏或离线同样暂停计时）")
        ap = st.get("archive_status") or {}
        pending_n = int(ap.get("pending_count") or 0)
        mark_tid = ap.get("last_extracted_turn_id") or 0
        mark = f"问答 #{mark_tid}" if mark_tid else "尚无水位记录"
        prog = (f"\n档案回填：最远已整理 {mark} · 上次成功 {(ap.get('last_extracted_at') or '—')}"
                f" · 待处理 {pending_n} 轮")
        if pending_n:
            prog += (f"（最早未整理 #{ap.get('oldest_pending_turn_id')}；现存原始问答 "
                     f"#{ap.get('earliest_turn_id')}–#{ap.get('latest_turn_id')}，更早已被滚动裁掉无法回填）")
        if ap.get("failures"):
            prog += f" · 连续失败 {ap.get('failures')} 次：{str(ap.get('last_error') or '')[:80]}"
        if st.get("muted") or st.get("flagged"):
            prog += f"    ｜ 暂不提 {st.get('muted', 0)} 条 · 误记反馈 {st.get('flagged', 0)} 条"
        text += prog
        self.summary_label.configure(text=text, fg=ROSE if st.get("last_error") else TEAL)
        if self.archive_view:
            self.list_header.configure(text="已遗忘归档")
            self.archive_btn.configure(text=f"返回活跃记忆 ({st.get('memories', 0)})")
        else:
            self.list_header.configure(text="整理后的记忆")
            self.archive_btn.configure(text=f"查看已遗忘 ({archived_n})")
        keep = self.selected_id
        if self.archive_view:
            rows = self.store.archived_memories()
            rows.sort(key=lambda m: (str(m.get("archived_at") or ""), str(m.get("updated_at") or "")), reverse=True)
        else:
            rows = self.store.all_memories()
            rows.sort(key=lambda m: str(m.get("updated_at") or ""), reverse=True)
            rows.sort(key=lambda m: 0 if m.get("standing") else (1 if m.get("pinned") else 2))
        find_text = self.search_var.get().strip() if hasattr(self, "search_var") else ""
        if find_text:
            rows = [m for m in rows if self._search_hit(m, find_text)]
        self.mem_list.clear()
        self._row_ids = []
        for m in rows:
            title = str(m.get("title") or "（无标题）")
            body = str(m.get("text") or "").replace("\n", " ")[:76]
            tier = memory_store.effective_tier(m)
            if self.archive_view:
                star, tone = "·", DIM
                badge = f"{tier}·已遗忘归档"
            else:
                if m.get("standing"):
                    star, tone = "◆", GOLD
                    badge = "长期约定"
                elif m.get("flagged_at"):
                    star, tone = "⚠", ROSE
                    badge = f"{tier}·误记待核"
                elif m.get("pinned"):
                    star, tone = "★", GOLD_SOFT
                    badge = f"{tier}·{memory_store.STAGE_LABELS.get(memory_store.lifecycle_stage(m, state), '')}"
                else:
                    star, tone = "·", "#3f5a54"
                    stage = memory_store.lifecycle_stage(m, state)
                    badge = f"{tier}·{memory_store.STAGE_LABELS.get(stage, stage)}"
                if m.get("muted") and not m.get("flagged_at"):
                    badge += "·暂不提"
            self.mem_list.add(star, badge, title, body, tone)
            self._row_ids.append(m.get("id"))
        self.mem_list.flush()
        if not self._row_ids:
            self.selected_id = None
            if self.archive_view:
                self._set_detail("还没有已遗忘的归档记忆。\n\n"
                                 "当一般、支线或闲谈记忆淡到“已遗忘”，会自动从活跃库迁到这里；\n"
                                 "归档不参与召回，也不进入任何模型输入。")
            else:
                if find_text:
                    self._set_detail(f"当前筛选「{find_text}」没有命中记忆。\n\n"
                                     "检索范围是当前视图的标题、正文、标签（人物）、地点、游戏日、原话；\n"
                                     "按回车或点“清空”可回到全部列表。")
                else:
                    self._set_detail("还没有整理好的记忆。\n\n"
                                     "和艾琳聊几句，后台的“记忆管理员 AI”会从对话里提炼值得记住的事；\n"
                                     "也可以点“手动新增”，或点“立即整理最近一轮”。")
        else:
            idx = 0
            if keep in self._row_ids:
                idx = self._row_ids.index(keep)
            self.mem_list.select(idx)
            self._show_idx(idx)
        self._rewrap_summary()

    def _set_detail(self, text):
        self.detail_text.configure(state="normal")
        self.detail_text.delete("1.0", "end")
        self.detail_text.insert("1.0", text)
        self.detail_text.configure(state="disabled")

    @staticmethod
    def _search_hit(m, query):
        hay = " ".join([str(m.get("title") or ""), str(m.get("text") or ""),
                        " ".join(m.get("tags") or []), str(m.get("area") or ""),
                        str(m.get("game_day") or ""), str(m.get("source_quote") or "")]).lower()
        q = query.lower()
        if all(part in hay for part in q.split()):
            return True
        qd, dd = re.sub(r"\D", "", q), re.sub(r"\D", "", str(m.get("game_day") or ""))
        return bool(len(dd) >= 4 and (dd in qd or (len(qd) >= 3 and dd.endswith(qd))))

    def _find(self):
        self.refresh()

    def _clear_find(self):
        self.search_var.set("")
        self.refresh()

    def _show_idx(self, idx):
        if not (0 <= idx < len(self._row_ids)):
            self.selected_id = None
            return
        mid = self._row_ids[idx]
        m = (self.store.get_archived(mid) if self.archive_view else self.store.get(mid)) or {}
        self.selected_id = mid
        tags = "、".join(m.get("tags") or []) or "无"
        state = getattr(self.app, "state", None) or {}
        tier = memory_store.effective_tier(m)
        stage = memory_store.lifecycle_stage(m, state)
        avoid = "、".join(memory_store.standing_avoid_topics(m)) or "—"
        touch_at = m.get("last_touch_at") or "未记录"
        touch_play = memory_store.format_play_seconds(m.get("last_touch_play") or 0)
        age = memory_store.memory_age(m, state)
        age_text = ("；距今在线已过 " + memory_store.format_play_seconds(age)) if isinstance(age, float) else ""
        archive_play = m.get("archived_play_seconds")
        archive_online = memory_store.format_play_seconds(archive_play) if archive_play is not None else "—"
        if self.archive_view:
            self._set_detail(
                f"[{m.get('id')}]  {m.get('title', '')}   类型：{m.get('kind', '其他')}   "
                f"重要度 {m.get('importance', 0.5):.2f}\n"
                f"状态：已遗忘归档（{tier} · {memory_store.lifecycle_description(tier)}）\n"
                f"归档于现实时间 {m.get('archived_at', '—')}（当时游戏在线累计 {archive_online}）"
                f"   上次想起：{touch_at}（当时累计 {touch_play}）   长期约定：{'是' if m.get('standing') else '否'}   不要主动提：{avoid}\n"
                f"{m.get('text', '')}\n"
                f"标签：{tags}\n"
                f"来源：{m.get('source', '')}   地点：{m.get('area') or '—'}   游戏回合：{m.get('game_turn') or '—'}   "
                f"已召回 {m.get('hits', 0)} 次\n"
                f"游戏内日期：{m.get('game_day') or '未记录（旧记忆）'}   来源回合：{m.get('source_turn') or m.get('game_turn') or '—'}   "
                f"依据：{m.get('basis') or '未标注'}   旅人原话：{('“' + str(m.get('source_quote')) + '”') if m.get('source_quote') else '—'}\n"
                f"创建 {m.get('created_at', '')}   更新 {m.get('updated_at', '')}\n"
                f"此条已从活跃库移出，不参与召回、人格或任何模型输入；仅在归档里供旅人查看。"
            )
        else:
            self._set_detail(
                f"[{m.get('id')}]  {m.get('title', '')}   类型：{m.get('kind', '其他')}   "
                f"重要度 {m.get('importance', 0.5):.2f}  {'★ 已固定' if m.get('pinned') else '未固定'}\n"
                f"分级：{tier} · {memory_store.STAGE_LABELS.get(stage, stage)}（{memory_store.lifecycle_description(tier)}）"
                f"   长期约定：{'是' if m.get('standing') else '否'}   不要主动提：{avoid}   暂不提：{'是（不进入提示词）' if m.get('muted') else '否'}\n"
                f"{m.get('text', '')}\n"
                f"标签：{tags}\n"
                f"来源：{m.get('source', '')}   地点：{m.get('area') or '—'}   游戏回合：{m.get('game_turn') or '—'}   "
                f"上次想起（现实时间）：{touch_at}（当时游戏在线累计 {touch_play}{age_text}）   已召回 {m.get('hits', 0)} 次\n"
                f"游戏内日期：{m.get('game_day') or '未记录（旧记忆）'}   来源回合：{m.get('source_turn') or m.get('game_turn') or '—'}   "
                f"依据：{m.get('basis') or '未标注'}   旅人原话：{('“' + str(m.get('source_quote')) + '”') if m.get('source_quote') else '—'}\n"
                f"回访：{('上次确认 ' + str(m.get('last_confirmed_at'))) if m.get('last_confirmed_at') else '尚未人工确认'}"
                f"   累计确认 {int(m.get('confirm_count') or 0)} 次   误记反馈：{m.get('feedback') or '—'}"
                f"{('（' + str(m.get('flagged_at')) + ' 标记，已暂不提）') if m.get('flagged_at') else ''}\n"
                f"创建 {m.get('created_at', '')}   更新 {m.get('updated_at', '')}"
            )
        # 兼容：如果 app 的队列有更新，不影响当前选择。
        self.app._refresh_memory_badge()

    def _on_pick(self, idx):
        """自绘列表点了某一行：把这一行交给详情区。"""
        self._show_idx(int(idx))

    def _toggle_archive(self):
        self.archive_view = not self.archive_view
        self.selected_id = None
        self.refresh()

    # ------------------------------------------------------------- memory edit
    def _toggle_pin(self):
        if not self.selected_id:
            return
        if self.archive_view:
            messagebox.showinfo("已遗忘归档", "归档记忆是只读的历史记录，不能重新固定或召回。", parent=self)
            return
        m = self.store.get(self.selected_id)
        if m:
            self.store.update(self.selected_id, pinned=not bool(m.get("pinned")))
            self.refresh()
            self.app._refresh_memory_badge()

    def _confirm_selected(self):
        if not self.selected_id:
            return
        if self.archive_view:
            messagebox.showinfo("已遗忘归档", "归档记忆是只读历史记录，不能确认或恢复。", parent=self)
            return
        try:
            m = self.store.confirm(self.selected_id, getattr(self.app, "state", None))
            if not m:
                return
            self.refresh()
            self.summary_label.configure(
                text=f"已确认 {m.get('id')} 记得对：上次确认现实时间 {m.get('last_confirmed_at', '—')}，"
                     f"累计 {m.get('confirm_count')} 次；这条记忆的淡忘计时已推到当前在线时刻。", fg=TEAL)
        except Exception as e:
            self.summary_label.configure(text="确认失败：" + str(e)[:160], fg=ROSE)

    def _flag_selected(self):
        if not self.selected_id:
            return
        if self.archive_view:
            messagebox.showinfo("已遗忘归档", "归档记忆已经不进任何提示词，无需再标误记。", parent=self)
            return
        m = self.store.get(self.selected_id)
        if not m:
            return
        note = simpledialog.askstring(
            "误记反馈", "这条哪里记错了？（可留空；会留下反馈并把这条立刻标为暂不提，不再进提示词）",
            parent=self)
        if note is None:
            return
        try:
            got = self.store.flag_memory(self.selected_id, note, getattr(self.app, "state", None))
            if not got:
                return
            self.refresh()
            self.summary_label.configure(
                text=f"已把 {got.get('id')} 标为误记并暂不提；原文还留着，核对后可点“暂不提 / 恢复提示”或删除。",
                fg=GOLD_SOFT)
        except Exception as e:
            self.summary_label.configure(text="误记反馈失败：" + str(e)[:160], fg=ROSE)

    def _toggle_mute(self):
        if not self.selected_id:
            return
        if self.archive_view:
            messagebox.showinfo("已遗忘归档", "归档记忆已不参与召回，不用再设置暂不提。", parent=self)
            return
        m = self.store.get(self.selected_id)
        if not m:
            return
        try:
            new_val = not bool(m.get("muted"))
            got = self.store.mute(self.selected_id, new_val)
            if not got:
                return
            self.refresh()
            self.summary_label.configure(
                text=(f"{got.get('id')} 已设为“暂不提”：不再进任何提示词；长期约定的不要主动提主题仍会拦截旧催促。"
                      if new_val else f"{got.get('id')} 已恢复提示：可以去参加接下来的召回。"),
                fg=GOLD_SOFT if new_val else TEAL)
        except Exception as e:
            self.summary_label.configure(text="切换暂不提失败：" + str(e)[:160], fg=ROSE)

    def _revoke_standing(self):
        if not self.selected_id:
            return
        if self.archive_view:
            return
        m = self.store.get(self.selected_id)
        if not m:
            return
        if not m.get("standing"):
            messagebox.showinfo("撤销长期约定", "选中的不是长期约定（◆ 标记）。", parent=self)
            return
        if not messagebox.askyesno(
                "撤销长期约定",
                f"确定撤销 {self.selected_id}「{m.get('title', '')}」的长期约定？\n"
                "撤销后不再永远优先，也不再屏蔽对应主题；会降为一般记忆，仍按普通生命周期淡忘。",
                parent=self):
            return
        try:
            got = self.store.revoke_standing(self.selected_id, getattr(self.app, "state", None))
            if not got:
                return
            self.refresh()
            self.summary_label.configure(
                text=f"已撤销 {got.get('id')} 的长期约定；不再是核心、不再主动屏蔽主题，保留为普通记忆。", fg=GOLD_SOFT)
            self.app._refresh_memory_badge()
        except Exception as e:
            self.summary_label.configure(text="撤销长期约定失败：" + str(e)[:160], fg=ROSE)

    def _backfill(self):
        try:
            ok, msg = self.app.start_memory_backfill(limit=3)
        except Exception as e:
            ok, msg = False, str(e)[:200]
        if ok:
            self.archive_view = False
            self.refresh()
        self.summary_label.configure(text=msg, fg=GOLD_SOFT if ok else ROSE)

    def _pause_backfill(self):
        try:
            ok = self.app.pause_memory_backfill()
        except Exception:
            ok = False
        if ok:
            self.summary_label.configure(text="已请求暂停：当前这一轮整理结束后停下，已完成的水位和记忆都会落盘。", fg=GOLD_SOFT)
        else:
            self.summary_label.configure(text="当前没有正在运行的回填。", fg=DIM)

    def _delete_selected(self):
        if not self.selected_id:
            return
        if self.archive_view:
            if not messagebox.askyesno("永久删除归档", f"确定从归档里永久删除 {self.selected_id}？此操作不能恢复。", parent=self):
                return
            self.store.delete_archived(self.selected_id)
            self.selected_id = None
            self.refresh()
            return
        if not messagebox.askyesno("删除记忆", f"确定删除 {self.selected_id} 这条记忆？", parent=self):
            return
        self.store.delete(self.selected_id)
        self.selected_id = None
        self.refresh()
        self.app._refresh_memory_badge()

    def _clear_all(self):
        if not messagebox.askyesno("清空记忆", "确定清空所有活跃记忆和已遗忘归档？此操作不能恢复，原始问答时间线保留。", parent=self):
            return
        self.store.clear()
        self.selected_id = None
        self.archive_view = False
        self.refresh()
        self.app._refresh_memory_badge()

    def _add_manual(self):
        title = simpledialog.askstring("手动新增记忆", "短标题（可留空）：", parent=self)
        if title is None:
            return
        body = simpledialog.askstring("手动新增记忆", "记忆正文：", parent=self)
        if not body or not body.strip():
            return
        kind = simpledialog.askstring("手动新增记忆", "类别（事件/人物/地点/偏好/任务/其他）：",
                                      initialvalue="事件", parent=self) or "其他"
        tags = simpledialog.askstring("手动新增记忆", "标签（逗号分隔，可留空）：", parent=self) or ""
        tier_raw = simpledialog.askstring("手动新增记忆", "分级（核心/主线/支线/一般/闲谈；留空自动）：",
                                          initialvalue="一般", parent=self)
        if tier_raw is None:
            return
        tier = memory_store.normalize_tier(tier_raw)
        if tier_raw.strip() and not tier:
            messagebox.showerror("新增记忆失败", "分级只能是 核心/主线/支线/一般/闲谈。", parent=self)
            return
        standing = messagebox.askyesno("手动新增记忆", "这是旅人明确要求的长期约定（以后会一直记得、不主动提）吗？", parent=self)
        avoid_topics = ""
        if standing:
            tier = "核心"
            avoid_topics = simpledialog.askstring("手动新增记忆", "艾琳以后不要主动提的主题词（逗号分隔，可留空）：", parent=self) or ""
        try:
            m, _new = self.store.add(title=title, text=body, kind=kind.strip(), tags=tags,
                                     source="manual", importance=(0.95 if standing else 0.6),
                                     tier=tier or None, standing=standing, avoid_topics=avoid_topics)
            self.selected_id = m.get("id")
            self.archive_view = False
            self.refresh()
            self.app._refresh_memory_badge()
        except Exception as e:
            messagebox.showerror("新增记忆失败", str(e), parent=self)

    def _extract_latest(self):
        turns = self.store.recent_turns(1)
        if not turns:
            messagebox.showinfo("暂无原始问答", "记忆簿里还没有对话回合。先和艾琳聊一轮再试。", parent=self)
            return
        ok, msg = self.app.start_memory_extract(turns[-1], manual=True)
        self.summary_label.configure(text=msg, fg=GOLD_SOFT if ok else ROSE)

    def _open_personality(self):
        """性格表并入记忆簿入口：打开主程序的性格表窗口。"""
        try:
            self.app._open_personality()
        except Exception:
            pass

    def _open_diary(self):
        """按需日记：只给旅人看，不写 memories、不参与任何提示词。"""
        if self._diary_win is not None:
            try:
                if self._diary_win.winfo_exists():
                    self._diary_win.lift()
                    self._diary_win.focus_set()
                    return
            except tk.TclError:
                pass
        state = getattr(self.app, "state", None) or {}
        day = str(state.get("date") or "").strip() or "（还没读到日期）"
        win = tk.Toplevel(self)
        self._diary_win = win
        win.title(f"艾琳的日记 · {day} · 只给你看")
        win.configure(bg=BG)
        win.geometry(font_setup.geom(self, 720, 560))
        win.minsize(560, 420)
        win.transient(self)
        head = tk.Frame(win, bg=BG)
        head.pack(fill="x", padx=16, pady=(12, 0))
        tk.Label(head, text="✦ 艾琳的页边日记", bg=BG, fg=GOLD,
                 font=(FONT_T, 15, "bold")).pack(side="left")
        tk.Label(head, text=f"{day} · 只给你看", bg=BG, fg=MUTED,
                 font=(FONT, 9)).pack(side="left", padx=(12, 0), pady=(6, 0))
        _dotted_line(head, bg=BG).pack(side="bottom", fill="x", pady=(8, 6))
        tk.Label(win, text="按游戏日整理；点开才生成 / 读缓存。只用当日本机记忆，绝不写回记忆库，也不进入聊天、人格或提示词。",
                 bg=BG, fg=MUTED, font=(FONT, 8), anchor="w", justify="left").pack(fill="x", padx=16, pady=(0, 6))
        btns = tk.Frame(win, bg=BG)
        btns.pack(side="bottom", fill="x", padx=16, pady=(0, 10))
        status = tk.Label(win, text="", bg=BG, fg=TEAL, font=(FONT, 8), anchor="w", justify="left")
        status.pack(side="bottom", fill="x", padx=16, pady=(6, 4))
        card, chead, body, _t, _b = self._card(win, "今日页边",
                                               sub="只用当日本机记忆，不写回任何提示词")
        card.pack(fill="both", expand=True, padx=16, pady=(0, 8))
        wrap = tk.Frame(body, bg=PANEL)
        wrap.pack(fill="both", expand=True)
        txt = tk.Text(wrap, bg=PANEL2, fg=TEXT, relief="flat", wrap="word", font=(FONT, 10),
                      padx=14, pady=12, width=1, height=8, insertbackground=GOLD,
                      state="disabled", highlightthickness=1, highlightbackground=LINE_SOFT)
        sc = DarkScroll(wrap, command=txt.yview)
        txt.configure(yscrollcommand=sc.set)
        sc.pack(side="right", fill="y", padx=(6, 0))
        txt.pack(side="left", fill="both", expand=True)

        def show_text(text):
            txt.configure(state="normal")
            txt.delete("1.0", "end")
            txt.insert("1.0", text)
            txt.configure(state="disabled")

        def set_status(text, color=TEAL):
            status.configure(text=text, fg=color)

        def run(force=False):
            if self._diary_busy:
                return
            self._diary_busy = True
            go_btn.configure(state="disabled")
            set_status("正在整理今天的日记…（本地模型只在需要时调用；没有当天记忆就直接写一句）", GOLD_SOFT)
            box = queue.Queue()

            def worker():
                try:
                    box.put(memory_diary.generate_diary(getattr(self.app, "config", None), self.store, state, force=force))
                except Exception as e:
                    box.put({"ok": False, "error": str(e)[:300]})

            threading.Thread(target=worker, daemon=True).start()

            def poll():
                try:
                    if not win.winfo_exists():
                        self._diary_busy = False
                        return
                except tk.TclError:
                    self._diary_busy = False
                    return
                try:
                    result = box.get_nowait()
                except queue.Empty:
                    win.after(100, poll)
                    return
                self._diary_busy = False
                go_btn.configure(state="normal")
                if not result.get("ok"):
                    set_status("日记没有写成：" + str(result.get("error", "未知错误"))[:220], ROSE)
                    return
                entry = result.get("entry") or {}
                show_text(str(entry.get("text") or ""))
                if result.get("cached"):
                    set_status("已读当天缓存 —— 当天记忆没变，没有重跑模型。", TEAL)
                elif result.get("template"):
                    set_status("当天没有可写的记忆（或都还没整理出来）：写了固定一句，未调用任何模型。", GOLD_SOFT)
                else:
                    set_status(f"由本地 {result.get('model', entry.get('model', ''))} 生成（{result.get('seconds', '—')} 秒）。"
                               "仅保存在本存档的 diaries 里，只给你看。", TEAL)

            win.after(100, poll)

        go_btn = _btn(btns, "重新生成（忽略缓存）", lambda: run(True))
        go_btn.pack(side="left")
        _btn(btns, "关闭", win.destroy).pack(side="right")

        def on_close():
            self._diary_busy = False
            self._diary_win = None
            win.destroy()

        win.protocol("WM_DELETE_WINDOW", on_close)
        win.bind("<Escape>", lambda _e: on_close())
        existing = self.store.diary_entry(state.get("date")) if state.get("date") else None
        if existing:
            show_text(str(existing.get("text") or ""))
        # 每次点开都先核对签名：一样就直接读缓存（零模型调用），变了才用本地模型重写。
        run(False)

    def _show_raw(self):
        turns = self.store.recent_turns(12)
        win = tk.Toplevel(self)
        win.title("原始问答时间线 · 最近 12 轮")
        win.configure(bg=BG)
        win.geometry(font_setup.geom(self, 980, 680))
        win.minsize(760, 480)
        head = tk.Frame(win, bg=BG)
        head.pack(fill="x", padx=16, pady=(12, 0))
        tk.Label(head, text="✦ 原始问答时间线", bg=BG, fg=GOLD,
                 font=(FONT_T, 15, "bold")).pack(side="left")
        tk.Label(head, text="最近 12 轮 · 记忆管理员就是从这些回合里提炼记忆的",
                 bg=BG, fg=MUTED, font=(FONT, 9)).pack(side="left", padx=(12, 0), pady=(6, 0))
        _btn(head, "关闭", win.destroy).pack(side="right")
        _dotted_line(head, bg=BG).pack(side="bottom", fill="x", pady=(8, 6))
        card, chead, body, _t, _b = self._card(
            win, "回合流水", sub="只读：原文不会被改写，删记忆也不动这里")
        card.pack(fill="both", expand=True, padx=16, pady=(0, 10))
        wrap = tk.Frame(body, bg=PANEL)
        wrap.pack(fill="both", expand=True)
        txt = tk.Text(wrap, bg=PANEL2, fg=TEXT, relief="flat", wrap="word",
                      font=(FONT, 9), padx=12, pady=10, width=1, height=8,
                      highlightthickness=1, highlightbackground=LINE_SOFT)
        sc = DarkScroll(wrap, command=txt.yview)
        txt.configure(yscrollcommand=sc.set)
        sc.pack(side="right", fill="y", padx=(6, 0))
        txt.pack(side="left", fill="both", expand=True)
        if not turns:
            txt.insert("end", "还没有原始问答。")
        for t in reversed(turns):
            txt.insert("end", f"━━━ 第 {t.get('id')} 轮 · {t.get('at', '')} · {t.get('area', '')} · 回合 {t.get('game_turn') or '—'} · "
                              f"{'已整理' if t.get('extracted') else '未整理'} ━━━\n")
            txt.insert("end", f"旅人：{t.get('user', '')}\n\n艾琳：{t.get('assistant', '')}\n\n")
        txt.configure(state="disabled")

    # ------------------------------------------------------------- settings/save
    def _update_provider_hint(self):
        """在记忆 AI 下拉框旁说明：本地模型走本地语义，云端模型只用关键词并提示数据外发。"""
        if not hasattr(self, "provider_route_label"):
            return
        pid = self._provider_map.get(self.provider_display.get(), "")
        try:
            local = bool(pid) and memory_agent.memory_provider_is_local(self.app.config, pid)
        except Exception:
            local = False
        if not pid:
            text = "未选择模型：整理不会启动；请先去模型设置配置本地 Ollama 或自己的云端 API。"
        elif local:
            text = "本机 Ollama：整理/复核/按需日记使用所选记忆模型；检索自动走本地语义 bge-m3。"
        else:
            text = "云端/非本机：检索只用本地关键词；整理时本轮对话与记忆摘录会发往该服务，可能收费。"
        self.provider_route_label.configure(text=text, fg=DIM if not pid else (TEAL if local else GOLD_SOFT))

    def _save_settings(self):
        cfg = copy.deepcopy(self.app.config)
        mem = memory_agent.settings(cfg)
        mem["enabled"] = bool(self.enabled_var.get())
        mem["auto_extract"] = bool(self.auto_var.get())
        chosen_pid = self._provider_map.get(self.provider_display.get(), "")
        chosen_p = next((p for p in (cfg.get("providers") or []) if p.get("id") == chosen_pid), None)
        if not chosen_p:
            self.summary_label.configure(text="请选择一个已配置的模型；记忆设置尚未保存。", fg=ROSE)
            return
        problem = ai_backend.config_problem(chosen_p)
        if problem:
            self.summary_label.configure(text=f"所选记忆模型配置不完整：{problem}。请先去模型设置补全。", fg=ROSE)
            return
        old_pid = str(memory_agent.settings(self.app.config).get("provider_id") or "ollama")
        if chosen_pid != old_pid and not memory_agent.memory_provider_is_local(cfg, chosen_pid):
            notice = memory_agent.memory_provider_notice(cfg, chosen_pid)
            if not messagebox.askokcancel("确认使用云端记忆模型", notice, icon="warning", parent=self):
                self.summary_label.configure(text="已取消：记忆模型保持原来的选择，设置未保存。", fg=GOLD_SOFT)
                return
        mem["provider_id"] = chosen_pid
        mem["review_enabled"] = bool(self.review_var.get())
        mem["review_model"] = self.review_model_var.get().strip() or "deepseek-r1:7b"
        mem["diary_model"] = self.diary_model_var.get().strip() or "deepseek-r1:7b"
        try:
            mem["max_inject"] = max(1, min(10, int(float(self.inject_var.get()))))
            mem["max_chars"] = max(300, min(2500, int(float(self.chars_var.get()))))
        except (TypeError, ValueError):
            self.summary_label.configure(text="注入条数/最多字数不是有效数字。", fg=ROSE)
            return
        cfg["memory"] = mem
        try:
            ai_config.save_config(cfg)
        except OSError as e:
            messagebox.showerror("保存失败", str(e), parent=self)
            return
        self.app.config = cfg
        self.app._refresh_memory_badge()
        self.summary_label.configure(text="记忆设置已保存。", fg=TEAL)

    def on_memory_result(self, result):
        if self.winfo_exists():
            self.refresh()
            if result and result.get("_backfill"):
                self.summary_label.configure(
                    text=(f"批量回填：本批完成 {result.get('batch_ok', 0)}/{result.get('batch_done', 0)} 轮成功，"
                          f"新增 {result.get('added', 0)} 条、合并 {result.get('merged', 0)} 条，还剩 {result.get('remaining', '—')} 轮待整理。"
                          + (" 已暂停。" if result.get("stopped") else "")
                          + (f" 上次错误：{str(result.get('error') or '')[:120]}" if result.get("error") else "")),
                    fg=TEAL if result.get("ok") else ROSE)
            elif result and result.get("ok"):
                self.summary_label.configure(
                    text=f"记忆整理完成：新增 {result.get('added', 0)} 条，合并 {result.get('merged', 0)} 条"
                         f"（{result.get('provider', '')} / {result.get('model', '')}）。", fg=TEAL)
            elif result:
                self.summary_label.configure(text="记忆整理未成功：" + str(result.get("error", ""))[:160], fg=ROSE)
