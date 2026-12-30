# -*- coding: utf-8 -*-
"""可自由拖拽 / 缩放的区块看板。

用法：
    board = Board(parent, path=runtime/ui_layout.json, bg=BG)
    board.pack(fill="both", expand=True)
    holder = board.holder("state", "实时状态", minw=280, minh=90)
    tk.Frame(holder, ...).pack(fill="both", expand=True)

编辑模式（set_edit(True)）下每个区块左上角浮出 ⣿ 小手柄、右下角浮出 ◢
缩放角标，都不占布局空间；退出编辑模式时把布局写进 JSON。

坐标以「占看板尺寸的比例」为真身：拖动 / 缩放时同时记下比例，
窗口放大缩小时所有区块按比例跟着走，不会只在左上角挤成一团。
"""
from __future__ import annotations

import json
import tkinter as tk
import traceback
from pathlib import Path


class Board(tk.Frame):
    HANDLE_H = 16
    GAP = 6
    def __init__(self, master, path=None, bg="#091120", handle_bg="#1b3051",
                 handle_fg="#f2ce83", edit_ring="#3a5a86",
                 font=("Microsoft YaHei UI", 8)):
        super().__init__(master, bg=bg)
        self._bg = bg
        self._hbg = handle_bg
        self._hfg = handle_fg
        self._ring = edit_ring
        self._font = font
        self._path = Path(path) if path else None
        self._panels = {}
        self._geom = {}
        self._ratio = {}
        self._base = None          # 上一次排版时看板的 (宽, 高)
        self._edit = False
        self._drag = None
        self._grip = None
        self.bind("<Configure>", self._on_configure)

    # ------------------------------------------------------------------ 构建
    def holder(self, name, title="", minw=180, minh=60, bg=None,
               fix_w=False, fix_h=False):
        """返回一个内容 Frame，把区块内容 pack 进去即可。

        fix_w / fix_h：窗口放大缩小时这一维保持像素不变（内容固定的卡片用它，
        免得被拉高后裁掉文字；立绘用 fix_w 保持图片原比例）。
        """
        if name in self._panels:
            return self._panels[name]["content"]

        wrap = tk.Frame(self, bg=self._bg, highlightthickness=0)
        content = tk.Frame(wrap, bg=bg or self._bg)
        content.pack(fill="both", expand=True)
        # 编辑态左上角的小手柄：浮在区块上，不占布局高度，也就不会把内容挤掉。
        handle = tk.Label(wrap, text="⣿", bg=self._hbg, fg=self._hfg,
                          font=self._font, cursor="fleur", padx=2, pady=0)
        grip = tk.Label(wrap, text="◢", bg=self._hbg, fg=self._hfg,
                        font=self._font, cursor="size_nw_se", padx=1, pady=0)

        handle.bind("<ButtonPress-1>", lambda e, n=name: self._drag_start(e, n))
        handle.bind("<B1-Motion>", self._drag_move)
        handle.bind("<ButtonRelease-1>", self._drag_end)
        wrap.bind("<ButtonPress-1>", lambda e, n=name: self._drag_start(e, n))
        wrap.bind("<B1-Motion>", self._drag_move)
        wrap.bind("<ButtonRelease-1>", self._drag_end)
        grip.bind("<ButtonPress-1>", lambda e, n=name: self._grip_start(e, n))
        grip.bind("<B1-Motion>", self._grip_move)
        grip.bind("<ButtonRelease-1>", self._grip_end)

        self._panels[name] = {"wrap": wrap, "handle": handle, "label": handle,
                              "content": content, "grip": grip,
                              "minw": int(minw), "minh": int(minh),
                              "fix_w": bool(fix_w), "fix_h": bool(fix_h),
                              "fw": 0, "fh": 0}
        wrap.place(x=0, y=0, width=max(minw, 220), height=max(minh, 80))
        return content

    # ------------------------------------------------------------------ 尺寸 / 比例
    def _size(self):
        return max(1, self.winfo_width()), max(1, self.winfo_height())

    def _mapped(self):
        w, h = self._size()
        return w > 2 and h > 2

    def _snapshot(self):
        bw, bh = self._size()
        if bw <= 2 or bh <= 2:
            return
        self._base = (bw, bh)
        self._ratio = {}
        for name, g in self._geom.items():
            if name in self._panels:
                self._ratio[name] = [g[0] / bw, g[1] / bh, g[2] / bw, g[3] / bh]

    def _set_ratio(self, name):
        bw, bh = self._size()
        g = self._geom.get(name)
        if not g or bw <= 2 or bh <= 2:
            return
        self._ratio[name] = [g[0] / bw, g[1] / bh, g[2] / bw, g[3] / bh]

    def _layout_from_ratio(self):
        bw, bh = self._size()
        if not self._ratio:
            self._snapshot()
        for name, r in list(self._ratio.items()):
            p = self._panels.get(name)
            if not p:
                continue
            if p["fix_w"] and p["fw"]:
                w = max(p["minw"], min(bw, p["fw"]))
            else:
                w = max(p["minw"], min(bw, int(round(r[2] * bw))))
            if p["fix_h"] and p["fh"]:
                h = max(p["minh"], min(bh, p["fh"]))
            else:
                h = max(p["minh"], min(bh, int(round(r[3] * bh))))
            x = max(0, min(max(0, bw - 40), int(round(r[0] * bw))))
            y = max(0, min(max(0, bh - 24), int(round(r[1] * bh))))
            self._geom[name] = [x, y, w, h]
            self._apply(name)
        self._base = (bw, bh)

    def _rect(self, name):
        g = self._geom.get(name)
        if g:
            return list(g)
        p = self._panels[name]
        wrap = p["wrap"]
        return [wrap.winfo_x(), wrap.winfo_y(),
                max(p["minw"], wrap.winfo_width()),
                max(p["minh"], wrap.winfo_height())]

    def _apply(self, name):
        g = self._geom.get(name)
        if not g:
            return
        p = self._panels[name]
        if p["fix_w"]:
            p["fw"] = int(g[2])
        if p["fix_h"]:
            p["fh"] = int(g[3])
        p["wrap"].place(x=int(g[0]), y=int(g[1]),
                        width=int(g[2]), height=int(g[3]))

    # ------------------------------------------------------------------ 拖动
    def _drag_start(self, event, name):
        if not self._edit:
            return
        self._panels[name]["wrap"].lift()
        self._drag = (name, event.x_root, event.y_root, self._rect(name))

    def _drag_move(self, event):
        if not self._edit or not self._drag:
            return
        name, sx, sy, g0 = self._drag
        dx, dy = event.x_root - sx, event.y_root - sy
        bw, bh = self._size()
        nx = max(0, min(bw - 60, g0[0] + dx))
        ny = max(0, min(bh - 28, g0[1] + dy))
        self._geom[name] = [nx, ny, g0[2], g0[3]]
        self._apply(name)
        self._set_ratio(name)

    def _drag_end(self, _event=None):
        self._drag = None

    # ------------------------------------------------------------------ 缩放
    def _grip_start(self, event, name):
        if not self._edit:
            return
        self._panels[name]["wrap"].lift()
        self._grip = (name, event.x_root, event.y_root, self._rect(name))

    def _grip_move(self, event):
        if not self._edit or not self._grip:
            return
        name, sx, sy, g0 = self._grip
        p = self._panels[name]
        dx, dy = event.x_root - sx, event.y_root - sy
        bw, bh = self._size()
        w = max(p["minw"], min(bw - g0[0], g0[2] + dx))
        h = max(p["minh"], min(bh - g0[1], g0[3] + dy))
        self._geom[name] = [g0[0], g0[1], w, h]
        self._apply(name)
        self._set_ratio(name)

    def _grip_end(self, _event=None):
        self._grip = None

    # ------------------------------------------------------------------ 布局
    def default_layout(self):
        bw = max(360, self.winfo_width())
        bh = max(360, self.winfo_height())

        def req(name, fallback):
            p = self._panels.get(name)
            if not p:
                return fallback
            return max(1, p["content"].winfo_reqheight())

        h_state = max(96, min(220, req("state", 108)))
        h_story = max(64, min(150, req("story", 84)))
        h_input = max(76, min(220, req("input", 96)))
        pw = 250
        lay, top = {}, 0
        if "state" in self._panels:
            lay["state"] = [0, top, bw, h_state]
            top += h_state + self.GAP
        if "story" in self._panels:
            lay["story"] = [0, top, bw, h_story]
            top += h_story + self.GAP
        rest = max(120, bh - top - h_input - self.GAP)
        if "chat" in self._panels:
            lay["chat"] = [0, top, max(240, bw - pw - 10), rest]
        if "portrait" in self._panels:
            lay["portrait"] = [max(0, bw - pw), top, pw, rest]
        if "input" in self._panels:
            lay["input"] = [0, bh - h_input, bw, h_input]
        if not lay:
            lay["_"] = [0, 0, bw, bh]
        return lay

    def apply_default(self, save=True):
        self._geom = self.default_layout()
        for name in self._geom:
            if name in self._panels:
                self._apply(name)
        self._snapshot()
        if save:
            self.save()

    def _on_configure(self, _event=None):
        if not self._panels or not self._mapped():
            return
        if not self._geom:
            self.apply_default(save=False)
            return
        bw, bh = self._size()
        if self._base == (bw, bh):
            return
        if not self._ratio:
            self._snapshot()
            if not self._ratio:
                return
        self._layout_from_ratio()

    # ------------------------------------------------------------------ 存取
    def load(self):
        if not self._path or not self._path.exists():
            return False
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            lay = data.get("panels") or {}
            geom = {}
            for name, rect in lay.items():
                if name in self._panels and isinstance(rect, (list, tuple)) and len(rect) == 4:
                    geom[name] = [int(v) for v in rect]
            if not geom:
                return False
            self._geom = geom
            bs = data.get("board")
            if (isinstance(bs, (list, tuple)) and len(bs) == 2
                    and float(bs[0]) > 50 and float(bs[1]) > 50):
                bw, bh = float(bs[0]), float(bs[1])
            else:
                bw, bh = self._size()
            if bw <= 2 or bh <= 2:
                for name in geom:
                    self._apply(name)
                return True
            self._ratio = {n: [g[0] / bw, g[1] / bh, g[2] / bw, g[3] / bh]
                           for n, g in geom.items()}
            if self._mapped() and self._size() != (bw, bh):
                self._layout_from_ratio()
            else:
                self._base = (bw, bh)
                for name in geom:
                    self._apply(name)
            return True
        except Exception:
            traceback.print_exc()
            return False

    def save(self):
        if not self._path:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"version": 2,
                       "board": list(self._size()),
                       "panels": {k: [int(x) for x in v] for k, v in self._geom.items()}}
            self._path.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                                  encoding="utf-8")
        except Exception:
            traceback.print_exc()

    def reset(self):
        if self._path:
            try:
                self._path.unlink()
            except Exception:
                pass
        self._geom = {}
        self._ratio = {}
        self.apply_default(save=True)

    # ------------------------------------------------------------------ 编辑模式
    def set_edit(self, on):
        self._edit = bool(on)
        for p in self._panels.values():
            if self._edit:
                # 手柄和角标都浮在区块上，不占用布局高度，进编辑模式不会挤内容、也不会顶到别的块。
                p["handle"].place(x=2, y=2, width=18, height=16)
                p["handle"].lift()
                p["grip"].place(relx=1.0, rely=1.0, anchor="se")
                p["grip"].lift()
                p["wrap"].configure(highlightthickness=1, highlightbackground=self._ring)
                p["wrap"].lift()
            else:
                p["handle"].place_forget()
                p["grip"].place_forget()
                p["wrap"].configure(highlightthickness=0)
        if not self._edit:
            self.save()

    def bind_edit_toggle(self, widget, cmd):
        """双击手柄切换编辑模式（可选）。"""
        for p in self._panels.values():
            p["handle"].bind("<Double-Button-1>", lambda e: cmd(), add="+")

    @property
    def editing(self):
        return self._edit

    def toggle(self):
        self.set_edit(not self._edit)
        return self._edit
